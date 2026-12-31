"""周报流水线编排器（失败即停 / 统一日志 / 运行状态 / 自动备份）。

由 scripts/run_pipeline.bat 调用；也可手动运行：
    python src/run_pipeline.py              # 完整跑一遍
    python src/run_pipeline.py --if-due     # 仅当距最新简报超过 6 天（或从未生成）时才跑
    python src/run_pipeline.py --no-backup  # 跳过开头的自动备份
    python src/run_pipeline.py --no-toast   # 失败时不弹系统通知

每一步依次执行：备份 -> 确保 Ollama -> 抓取 PubMed -> 主档摘要 -> 补充档一句话 -> Markdown -> HTML -> PDF。
任一步返回非零立即停止，把失败步骤写入 data/last_run.json（可在页面顶部提示），并尽可能弹系统通知。
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from common import BASE, DATA

LOGS = BASE / "logs"
import backup_data
import weekly_check

LOG_FILE = LOGS / "pipeline.log"
LOCK_FILE = LOGS / "pipeline.lock"
CANCEL_FILE = LOGS / "pipeline.cancel"
STATE_FILE = DATA / "last_run.json"
LOCK_STALE_SECONDS = 4 * 3600

STEPS = [
    ("ensure_ollama", ["ensure_ollama.py"]),
    ("fetch_pubmed", ["fetch_pubmed.py"]),
    ("summarize_main", ["summarize.py", "--tier", "main", "--template", "full", "--limit", "60"]),
    ("summarize_supplement", ["summarize.py", "--tier", "supplement", "--template", "brief", "--limit", "80"]),
    ("generate_digest", ["generate_digest.py"]),
    ("generate_html", ["generate_html.py"]),
    ("export_pdf", ["export_pdf.py"]),
]
STEP_LABELS = {
    "ensure_ollama": "启动 Ollama",
    "fetch_pubmed": "抓取 PubMed",
    "summarize_main": "主要解读摘要",
    "summarize_supplement": "补充阅读一句话",
    "generate_digest": "生成 Markdown 简报",
    "generate_html": "生成交互 HTML",
    "export_pdf": "导出 PDF",
}

_log_fp = None


def build_steps(topic=None, use_ai=None):
    """按当前配置组装本次要执行的步骤，返回 (steps, use_ai)。

    未配置 / 不可用的 AI 接口时跳过 ensure_ollama 与两步摘要，只做
    抓取 PubMed → Markdown 简报 → 交互 HTML → PDF；topic 非空时只抓取该课题。
    """
    if use_ai is None:
        try:
            import ai_assistant
            use_ai = bool(ai_assistant.ai_status().get("ok"))
        except Exception:  # noqa: BLE001
            use_ai = False
    topic = str(topic or "").strip()
    fetch_args = ["fetch_pubmed.py"] + (["--topic", topic] if topic else [])
    steps = []
    if use_ai:
        steps.append(("ensure_ollama", ["ensure_ollama.py"]))
    steps.append(("fetch_pubmed", fetch_args))
    if use_ai:
        steps.append(("summarize_main", ["summarize.py", "--tier", "main", "--template", "full", "--limit", "60"]))
        steps.append(("summarize_supplement", ["summarize.py", "--tier", "supplement", "--template", "brief", "--limit", "80"]))
    steps += [
        ("generate_digest", ["generate_digest.py"]),
        ("generate_html", ["generate_html.py"]),
        ("export_pdf", ["export_pdf.py"]),
    ]
    return steps, use_ai


def _now():
    return datetime.now().isoformat(timespec="seconds")


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    global _log_fp
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        if _log_fp is None:
            _log_fp = open(LOG_FILE, "a", encoding="utf-8")
        _log_fp.write(line + "\n")
        _log_fp.flush()
    except Exception:
        pass
    try:
        out = sys.stdout
        # 进程内步骤执行时 stdout 被重定向为 _LogStream：此时只写文件，不能再回显，
        # 否则 print -> _LogStream.write -> log -> print 会无限递归。
        if out is not None and not isinstance(out, _LogStream):
            print(line, file=out, flush=True)
    except Exception:
        pass


def write_state(state):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def read_state():
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _pid_alive(pid):
    try:
        import ctypes
        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not h:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(h, 0) != 0
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return None


def pipeline_running():
    """检查锁文件：存在且对应进程仍在（或无法判断但未超过 4 小时）时视为运行中。"""
    if not LOCK_FILE.exists():
        return False
    try:
        info = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    except Exception:
        info = {}
    age = time.time() - LOCK_FILE.stat().st_mtime
    if age > LOCK_STALE_SECONDS:
        try:
            LOCK_FILE.unlink()
        except OSError:
            pass
        return False
    pid = info.get("pid") if isinstance(info, dict) else None
    if isinstance(pid, int) and pid != os.getpid():
        alive = _pid_alive(pid)
        if alive is False:
            try:
                LOCK_FILE.unlink()
            except OSError:
                pass
            return False
    return True


def acquire_lock(source):
    LOGS.mkdir(parents=True, exist_ok=True)
    if pipeline_running():
        return False
    clear_cancel()
    try:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "started": _now(), "source": source}, f)
        return True
    except FileExistsError:
        return False


def release_lock():
    try:
        LOCK_FILE.unlink()
    except OSError:
        pass


def clear_cancel():
    """清除取消标记（每次开始运行前调用，避免上一次的中止请求影响到下一次）。"""
    try:
        CANCEL_FILE.unlink()
    except OSError:
        pass


def request_cancel():
    """写下取消标记：正在运行的流水线在当前步骤结束后停止（用于无法直接结束进程的进程内线程）。"""
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        CANCEL_FILE.write_text(json.dumps({"at": _now()}, ensure_ascii=False), encoding="utf-8")
        return True
    except OSError:
        return False


def cancel_requested():
    return CANCEL_FILE.exists()


def notify(title, message):
    """尽力弹一条 Windows 系统通知；失败静默忽略，不影响流水线结果。"""
    if os.name != "nt":
        return
    ps = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$texts = $tpl.GetElementsByTagName('text')
$texts.Item(0).AppendChild($tpl.CreateTextNode($env:LIT_TOAST_TITLE)) | Out-Null
$texts.Item(1).AppendChild($tpl.CreateTextNode($env:LIT_TOAST_MSG)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe').Show($toast)
"""
    path = LOGS / "_toast.ps1"
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        path.write_text(ps, encoding="utf-8-sig")
        env = dict(os.environ)
        env["LIT_TOAST_TITLE"] = str(title)[:120]
        env["LIT_TOAST_MSG"] = str(message)[:200]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
                       env=env, timeout=12, creationflags=flags,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


class _LogStream:
    """进程内执行步骤时把 print 输出逐行转发到统一日志（并回显到原 stdout）。"""

    def __init__(self, out=None):
        self._out = out

    def write(self, s):
        for line in str(s).splitlines():
            line = line.rstrip()
            if line:
                log("    " + line)
                if self._out is not None:
                    try:
                        self._out.write(line + "\n")
                        self._out.flush()
                    except Exception:
                        pass
        return len(s) if s is not None else 0

    def flush(self):
        pass

    def isatty(self):
        return False


def _run_step_inproc(name, args):
    """冻结版：没有可用的系统 Python，直接在进程内 import 步骤模块并调用 main()。"""
    import contextlib
    import importlib
    modname = args[0][:-3] if args[0].endswith(".py") else args[0]
    t0 = time.time()
    log(f"==> [{name}] {STEP_LABELS.get(name, name)}（进程内）")
    rc = 0
    try:
        mod = importlib.import_module(modname)
        old_argv = sys.argv
        sys.argv = [args[0]] + list(args[1:])
        outer = sys.stdout
        try:
            with contextlib.redirect_stdout(_LogStream(outer)), contextlib.redirect_stderr(_LogStream(outer)):
                ret = mod.main(list(args[1:])) if _accepts_argv(mod.main) else mod.main()
        finally:
            sys.argv = old_argv
        if isinstance(ret, int):
            rc = ret
        elif ret is False:
            rc = 1
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:  # noqa: BLE001
        import traceback
        log("    !! 步骤异常：" + traceback.format_exc().replace("\n", "\n    "))
        rc = 1
    dur = round(time.time() - t0, 1)
    log(f"<== [{name}] {'完成' if rc == 0 else '失败'}（{dur}s，退出码 {rc}）")
    return rc, dur, "" if rc == 0 else f"{STEP_LABELS.get(name, name)} 失败（退出码 {rc}）"


def _accepts_argv(fn):
    try:
        import inspect
        return "argv" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def run_step(name, args):
    if getattr(sys, "frozen", False):
        return _run_step_inproc(name, args)
    cmd = [sys.executable, str(Path(__file__).resolve().parent / args[0])] + args[1:]
    t0 = time.time()
    log(f"==> [{name}] {STEP_LABELS.get(name, name)}")
    try:
        # 输出逐行转发到统一日志；PYTHONIOENCODING 防止子进程中文编码报错
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        proc = subprocess.Popen(cmd, cwd=str(BASE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env)
        assert proc.stdout is not None
        cancelled_mid = False
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            if line:
                log("    " + line)
            if cancel_requested():
                cancelled_mid = True
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
                break
        rc = proc.wait()
        if cancelled_mid:
            log(f"    !! 步骤 {name} 因用户中止被终止")
            return 130, round(time.time() - t0, 1), "已由用户中止"
    except Exception as e:  # noqa: BLE001
        log(f"    !! 启动失败：{e}")
        return 1, round(time.time() - t0, 1), str(e)
    dur = round(time.time() - t0, 1)
    log(f"<== [{name}] {'完成' if rc == 0 else '失败'}（{dur}s，退出码 {rc}）")
    return rc, dur, ""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--if-due", action="store_true", help="仅当距最新简报超过 6 天或从未生成时运行")
    ap.add_argument("--source", default="manual", choices=["manual", "weekly", "catchup"])
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--no-toast", action="store_true")
    ap.add_argument("--topic", default="", help="只抓取 config.json 中指定 name 的课题（缺省抓取全部课题）")
    ap.add_argument("--no-ai", action="store_true", help="跳过 AI 摘要步骤，仅抓取文献并生成简报")
    args = ap.parse_args(argv)

    try:
        from common import load_config as _load_cfg
        _no_topics = not (_load_cfg().get("topics") or [])
    except Exception:  # noqa: BLE001
        _no_topics = False
    if _no_topics:
        log("[pipeline] 当前还没有课题，跳过本次运行（请先在「课题助手」里新增课题）")
        return 0

    if args.if_due and not weekly_check.is_due():
        log(f"[pipeline] 未到期（最新简报 {weekly_check.latest_digest_date()}），跳过")
        return 0

    if not acquire_lock(args.source):
        log("[pipeline] 已有流水线在运行，跳过本次触发")
        return 0

    topic = str(args.topic or "").strip()
    steps, use_ai = build_steps(topic, use_ai=False if args.no_ai else None)
    if topic:
        # 校验课题存在，避免拼写错误导致抓错课题
        try:
            from common import load_config
            names = [t.get("name") for t in load_config().get("topics", [])]
            if topic not in names:
                log(f"[pipeline] 课题 {topic} 不在 config.json 中，改为抓取全部课题")
                topic = ""
                steps, use_ai = build_steps("", use_ai=False if args.no_ai else None)
        except Exception:
            pass
    started = _now()
    state = {"status": "running", "source": args.source, "started_at": started,
             "finished_at": None, "failed_step": None, "error": "", "current_step": None, "steps": [],
             "steps_total": len(steps), "ai": use_ai, "topic": topic}
    write_state(state)
    log("=" * 20 + f" 流水线开始（{args.source}）" + "=" * 20)
    log(f"[pipeline] 模式：{'AI 摘要 + 简报' if use_ai else '无 AI（仅抓取文献并生成简报）'}"
        + (f"；课题：{topic}" if topic else "；课题：全部"))
    code = 0
    cancelled = False
    try:
        if not args.no_backup:
            try:
                backup_data.run_backup(log=log)
                state["backup_ok"] = True
            except Exception as e:  # noqa: BLE001
                log(f"[backup] 备份失败（不阻断流水线）：{e}")
                state["backup_ok"] = False
        for name, sargs in steps:
            if cancel_requested():
                cancelled = True
                break
            state["current_step"] = name
            write_state(state)
            rc, dur, err = run_step(name, sargs)
            state["steps"].append({"name": name, "rc": rc, "seconds": dur})
            state["current_step"] = None
            if cancel_requested():
                # 用户在步骤运行期间点了「中止」：不再继续后续步骤，本次记为已中止
                cancelled = True
                break
            if rc != 0:
                code = rc
                state["status"] = "failed"
                state["failed_step"] = name
                state["error"] = err or f"{STEP_LABELS.get(name, name)} 失败（退出码 {rc}）"
                log(f"!! 流水线中止：步骤 {name} 失败（退出码 {rc}）")
                if not args.no_toast:
                    notify("文献简报流水线失败",
                           f"{STEP_LABELS.get(name, name)} 失败（退出码 {rc}）；详情见 logs\\pipeline.log")
                break
            write_state(state)
        if cancelled:
            code = 130
            state["status"] = "cancelled"
            state["failed_step"] = "cancelled"
            state["error"] = "已由用户中止"
            state["current_step"] = None
            log("!! 流水线已由用户中止（不再继续后续步骤）")
            if not args.no_toast:
                notify("文献简报流水线已中止", "已由用户中止本次文献收集与简报刷新")
        elif code == 0:
            state["status"] = "ok"
            log("流水线完成：" + " / ".join(s["name"] for s in state["steps"]))
        state["finished_at"] = _now()
        write_state(state)
        return code
    except Exception as e:  # noqa: BLE001
        log(f"!! 流水线异常：{e}")
        state["status"] = "failed"
        state["failed_step"] = state.get("failed_step") or "internal"
        state["error"] = str(e)
        state["finished_at"] = _now()
        write_state(state)
        if not args.no_toast:
            notify("文献简报流水线失败", f"发生未预期错误：{e}")
        return 1
    finally:
        release_lock()
        clear_cancel()


if __name__ == "__main__":
    sys.exit(main())
