"""文献简报的手机访问服务（本地 HTTP，默认 0.0.0.0:8766）。

手机与电脑连接同一 Wi-Fi，或手机与电脑登录同一 Tailscale 账号后，
用手机浏览器打开下面打印的地址（或扫描二维码），即可阅读 reports 下最新一期简报；
交互（搜索、筛选、标记已读/值得读/不相关、原文摘要、详情返回）与桌面完全一致。
标记同步：页面通过 /api/marks 把收藏与阅读标记（带时间戳）与 data/marks.json 双向合并，
电脑独立窗口（file://）与手机（HTTP）因此共用同一份标记。

用法:
    python src/serve_digest.py                # 启动服务，打印访问地址与二维码
    python src/serve_digest.py --show         # 只打印访问地址与二维码，不启动
    python src/serve_digest.py --open-qr      # 启动后用默认浏览器打开二维码页；服务已在运行时直接打开
    python src/serve_digest.py --port 9000    # 换端口
"""
import argparse
import gzip
import hmac
import html
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import BASE, load_config, pipeline_cmd, pipeline_script_ok
import product
import zotero_sync
import ai_assistant
import fulltext
import weekly_check
import cloud_sync

try:
    import segno
except ImportError:  # 二维码库缺失时仍可纯文本访问
    segno = None

APP_ID = "litassistant-digest"
DEFAULT_PORT = 8766
DATA = BASE / "data"
LOGS = BASE / "logs"
REPORTS = BASE / "reports"
STATIC = Path(__file__).resolve().parent / "static"
SERVICE_INPROC = False   # True：8766 服务以守护线程托管在桌面进程内（重启由桌面端负责）
q = html.escape

# 简报 HTML 的 gzip 缓存（按文件 mtime/size 失效）：718KB 的整页压缩后约 170KB，
# 手机经 Tailscale 中继或外网访问时加载快得多
_gzip_cache = {}
_gzip_lock = threading.Lock()


def gzip_html(path, data):
    """返回 (gzip 后的字节, 缓存键)；文件更新后自动重新压缩并清掉旧键。"""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    hit = _gzip_cache.get(key)
    if hit is not None:
        return hit
    gz = gzip.compress(data, compresslevel=6)
    with _gzip_lock:
        for k in [k for k in _gzip_cache if k[0] == key[0] and k != key]:
            _gzip_cache.pop(k, None)
        _gzip_cache[key] = gz
    return gz


def manifest_obj():
    """PWA manifest：手机“添加到主屏幕”后以独立窗口（standalone）打开，像 App 一样使用。"""
    return {
        "name": "拾微 · 文献简报",
        "short_name": "文献简报",
        "description": "本机文献助手生成的每周文献简报：待办、收藏、已读多端同步，支持 AI 问答。",
        "lang": "zh-CN",
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "portrait-primary",
        "background_color": "#0b171b",
        "theme_color": "#0f2f2d",
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }


def reports_dir():
    cfg = load_config()
    d = BASE / cfg.get("delivery", {}).get("digest_dir", "reports")
    d.mkdir(parents=True, exist_ok=True)
    return d


def latest_html(d):
    files = sorted(d.glob("digest_*.html"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return files[0] if files else None


# ---------------- 访问令牌（data/token.txt） ----------------
# 手机/局域网访问需要令牌：扫码（QR 已内嵌 ?k=令牌）或手动输入一次，服务会写入长期 Cookie；
# 电脑桌面独立窗口（file://）只能从本机回环地址 /api/token 取令牌并在请求头 X-Lit-Token 中携带。
TOKEN_FILE = DATA / "token.txt"
_token_lock = threading.Lock()
COOKIE_NAME = "lit_token"


def get_token():
    with _token_lock:
        try:
            t = TOKEN_FILE.read_text(encoding="utf-8").strip()
            if len(t) >= 16:
                return t
        except OSError:
            pass
        t = secrets.token_urlsafe(18)
        DATA.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(t, encoding="utf-8")
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except OSError:
            pass
        return t


def scan_url(base_url):
    """在访问地址后附加令牌参数，供二维码使用（打开即自动授权当前设备）。"""
    sep = "&" if "?" in base_url else "?"
    return base_url + sep + "k=" + urllib.parse.quote(get_token())


def gate_page_html(bad_token=False):
    msg = "令牌不正确或已失效，请重新扫描电脑上的二维码。" if bad_token else "此设备还没有访问授权。"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>文献简报 · 需要访问令牌</title>
<style>
  *{{box-sizing:border-box}} body{{margin:0;font-family:"Microsoft YaHei","PingFang SC","Segoe UI",system-ui,sans-serif;
    background:#f3f6f5;color:#16211f;line-height:1.65;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}}
  .card{{width:min(460px,100%);background:#fff;border:1px solid #dbe3e0;border-radius:18px;padding:26px 24px;box-shadow:0 12px 32px rgba(13,58,66,.1)}}
  h1{{margin:0 0 6px;font-size:20px}} p{{margin:0 0 12px;font-size:13.5px;color:#4d5b57}}
  .msg{{color:#a23b3b;font-size:13px;margin-bottom:10px}}
  input{{width:100%;height:42px;border:1px solid #cbd8d4;border-radius:11px;padding:0 12px;font-size:15px;outline:none;margin-bottom:10px}}
  input:focus{{border-color:#0e6f64;box-shadow:0 0 0 3px rgba(14,111,100,.18)}}
  button{{width:100%;height:42px;border:none;border-radius:11px;background:#0e6f64;color:#fff;font-size:15px;font-weight:650;cursor:pointer}}
  .hint{{margin-top:14px;font-size:12.5px;color:#6b7a76;line-height:1.7}}
</style></head><body>
<div class="card">
  <h1>文献简报 · 需要访问令牌</h1>
  <p>{html.escape(msg)}</p>
  <div class="msg">{"令牌无效，请重试。" if bad_token else ""}</div>
  <form action="/" method="get">
    <input name="k" type="text" placeholder="输入访问令牌" autocomplete="off" autocapitalize="off" spellcheck="false" autofocus>
    <button type="submit">进入文献简报</button>
  </form>
  <div class="hint">最省事的方式：在电脑上双击桌面「手机访问简报」，用手机重新扫描二维码（扫码会自动授权并记住本设备，以后直接打开即可）。<br>
  令牌保存在电脑的 <code>{html.escape(str(DATA / "token.txt"))}</code>，也可手动输入。<br>
  授权仅针对当前浏览器，长期有效；更换浏览器或清除站点数据后需重新扫码。</div>
</div>
</body></html>"""


def read_last_run():
    try:
        d = json.loads((DATA / "last_run.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _spawn_log(msg):
    """记录流水线子进程启动尝试（logs/pipeline_spawn.log），便于排查启动失败。"""
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "pipeline_spawn.log", "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def start_pipeline(source="manual", topic=""):
    """在后台启动「收集文献 → 摘要 → 生成简报」流水线（run_pipeline.py）。

    优先用项目 venv 的 Python（冻结后的 exe --service 不能直接执行 .py）；
    已在运行时拒绝重复启动；等锁与运行状态写入后再返回，前端可立即轮询 /api/status。
    topic 非空时只抓取 config.json 中该课题；未配置 AI 接口时流水线自动跳过摘要步骤。
    """
    if cloud_sync.is_mirror():
        return {"ok": False, "running": False,
                "error": "当前是云同步副本（笔记本）：文献收集与刷新请在主电脑上执行，完成后新一期简报会自动同步到本机"}
    if weekly_check._pipeline_running():
        return {"ok": False, "running": True,
                "error": "已有一次文献收集正在进行：可等它完成，或点「中止收集」后再重试"}
    try:
        import run_pipeline as _rp_pre
        _rp_pre.clear_cancel()
    except Exception:  # noqa: BLE001
        pass
    # 先判断课题：源码运行时拿不到流水线子进程，但用户更该看到的是「还没有课题」的引导
    topic = str(topic or "").strip()
    try:
        names = [t.get("name") for t in load_config().get("topics", [])]
    except Exception:  # noqa: BLE001
        names = []
    if not names:
        return {"ok": False, "running": False,
                "error": "还没有课题：请先在「✦ AI 助手 → 课题助手」里点「＋ 新增课题」保存一个课题，再点「立即收集文献并刷新简报」"}
    if topic and topic not in names:
        return {"ok": False, "running": False, "error": f"课题「{topic}」已不存在，请刷新页面后重新选择"}
    if not pipeline_script_ok():
        return {"ok": False, "running": False, "error": "未找到收集文献的程序文件，请重新安装软件"}
    try:
        import ai_assistant as _ai
        ai_ok = _ai.ai_available()
    except Exception:  # noqa: BLE001
        ai_ok = True
    try:
        import run_pipeline as _rp
        steps_total = len(_rp.build_steps(topic, use_ai=ai_ok)[0])
    except Exception:  # noqa: BLE001
        steps_total = 7 if ai_ok else 5
    cmd_args = ["--source", source] + (["--topic", topic] if topic else [])
    env = dict(os.environ)
    env["LITASSISTANT_BASE"] = str(BASE)
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = pipeline_cmd(cmd_args)
    flags_no = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
    flags_det = 0
    for nm in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags_det |= int(getattr(subprocess, nm, 0) or 0)
    # 冻结版里由服务进程再拉起自身 exe 时，个别启动参数组合会让子进程一启动就退出
    # （Windows 上表现为退出码 5）；按经验顺序逐个尝试，直到子进程成功写入运行状态。
    strategies = [
        ("no_window", flags_no, env),
        ("detached", flags_det, env),
        ("reset_env", flags_no, dict(env, PYINSTALLER_RESET_ENVIRONMENT="1")),
        ("plain", 0, env),
    ]
    last_rc = None
    last_pid = None
    for tag, flags, env2 in strategies:
        t0 = time.time()
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(BASE), env=env2, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
            )
        except Exception as e:  # noqa: BLE001
            _spawn_log(f"[{tag}] 启动失败：{e}")
            continue
        last_pid = getattr(proc, "pid", None)
        deadline = time.time() + 6
        while time.time() < deadline:
            st = read_last_run()
            if weekly_check._pipeline_running() and st.get("status") == "running" and st.get("started_at"):
                _spawn_log(f"[{tag}] 已启动 pid={last_pid}")
                return {"ok": True, "started": True, "running": True, "pid": last_pid,
                        "started_at": st.get("started_at"), "steps_total": steps_total, "ai": ai_ok, "topic": topic}
            rc = proc.poll()
            if rc is not None:
                if weekly_check._pipeline_running():
                    st = read_last_run()
                    _spawn_log(f"[{tag}] 子进程先退出（rc={rc}）但流水线已在运行 pid={last_pid}")
                    return {"ok": True, "started": True, "running": True, "pid": last_pid,
                            "started_at": st.get("started_at", ""), "steps_total": steps_total, "ai": ai_ok, "topic": topic}
                last_rc = rc
                _spawn_log(f"[{tag}] 子进程立即退出 rc={rc} pid={last_pid}（{round(time.time() - t0, 2)}s）")
                break
            time.sleep(0.15)
        else:
            # 进程还活着但状态文件尚未刷新（罕见）：按已启动处理，前端有启动宽限期
            _spawn_log(f"[{tag}] 已拉起 pid={last_pid}（状态文件尚未刷新）")
            return {"ok": True, "started": True, "running": True, "pid": last_pid,
                    "started_at": "", "steps_total": steps_total, "ai": ai_ok, "topic": topic}
    # 子进程方式都失败：冻结版退回到服务进程内后台线程直接运行流水线（不依赖再拉起 exe）
    if getattr(sys, "frozen", False):
        _spawn_log(f"子进程方式均失败（rc={last_rc}），改为服务进程内后台线程运行流水线")
        try:
            import threading as _th

            def _worker():
                try:
                    import run_pipeline
                    run_pipeline.main(cmd_args)
                except Exception:  # noqa: BLE001
                    import traceback
                    try:
                        LOGS.mkdir(parents=True, exist_ok=True)
                        with open(LOGS / "pipeline_console.log", "a", encoding="utf-8") as f:
                            f.write("[inproc] " + traceback.format_exc() + "\n")
                    except Exception:  # noqa: BLE001
                        pass

            _th.Thread(target=_worker, daemon=True, name="pipeline-inproc").start()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "running": False, "error": "启动收集程序失败，请稍后重试；如仍失败，请重启软件"}
        deadline = time.time() + 8
        while time.time() < deadline:
            st = read_last_run()
            if weekly_check._pipeline_running() and st.get("status") == "running" and st.get("started_at"):
                _spawn_log("已在服务进程内后台线程启动流水线")
                return {"ok": True, "started": True, "running": True, "pid": None, "inproc": True,
                        "started_at": st.get("started_at"), "steps_total": steps_total, "ai": ai_ok, "topic": topic}
            time.sleep(0.15)
        return {"ok": False, "running": False,
                "error": "收集程序未能在后台启动，请稍后重试；如仍失败，请重启软件"}
    return {"ok": False, "running": False,
            "error": "收集程序未能启动，请稍后重试；如仍失败，请重启软件"}


def _now_text():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _kill_pid_tree(pid):
    """结束流水线子进程（连同它拉起的步骤子进程）；返回是否已发出结束命令。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 4 or pid == os.getpid():
        return False
    if sys.platform == "win32":
        try:
            flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
            r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, creationflags=flags)
            return r.returncode == 0
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


def _write_cancelled_state(error="已由用户中止"):
    """把 last_run.json 收尾为「已中止」，避免前端一直显示运行中。"""
    try:
        import run_pipeline as _rp
    except Exception:  # noqa: BLE001
        return {}
    st = read_last_run()
    st = dict(st) if isinstance(st, dict) else {}
    st["status"] = "cancelled"
    st["failed_step"] = "cancelled"
    st["error"] = error
    st["current_step"] = None
    st["finished_at"] = _now_text()
    try:
        _rp.write_state(st)
    except Exception:  # noqa: BLE001
        return {}
    return st


def _stale_run_check(running, last):
    """已不在运行、但 last_run.json 仍停在 running（上次进程异常退出未收尾）时改为「中断」，避免界面卡在运行中。"""
    if running or not isinstance(last, dict) or last.get("status") != "running":
        return last
    st = dict(last)
    st["status"] = "failed"
    st["failed_step"] = st.get("failed_step") or "interrupted"
    st["error"] = st.get("error") or "上次收集异常中断（程序意外退出，未生成新简报）"
    st["current_step"] = None
    st["finished_at"] = st.get("finished_at") or _now_text()
    try:
        import run_pipeline as _rp
        _rp.write_state(st)
        _rp.log("[pipeline] 检测到上次收集未正常收尾（进程已不在），已标记为中断")
    except Exception:  # noqa: BLE001
        pass
    return st


def cancel_pipeline():
    """中止正在进行的「收集文献并刷新简报」，或清理残留的运行状态。

    - 子进程方式（exe --pipeline / python run_pipeline.py）：结束进程树、清锁、状态记为已中止；
    - 服务进程内线程方式（不能杀自己进程）：写取消标记，当前步骤结束后自动停止；
    - 没有任务但状态仍停在 running（上次异常退出）：直接收尾为中断。
    """
    import run_pipeline as _rp
    if cloud_sync.is_mirror():
        return {"ok": False, "cancelled": False, "running": False,
                "error": "当前是云同步副本（笔记本），不需要中止"}
    running = weekly_check._pipeline_running()
    last = read_last_run()
    if not running:
        _rp.clear_cancel()
        if isinstance(last, dict) and last.get("status") == "running":
            _stale_run_check(False, last)
            return {"ok": True, "cancelled": False, "running": False,
                    "message": "上次收集已异常中断，已清理运行状态，可重新开始"}
        return {"ok": True, "cancelled": False, "running": False,
                "message": "当前没有正在进行的文献收集"}
    info = {}
    try:
        info = json.loads(_rp.LOCK_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        info = {}
    pid = info.get("pid") if isinstance(info, dict) else None
    if isinstance(pid, int) and pid == os.getpid():
        # 服务进程内后台线程：不能杀进程，靠取消标记在当前步骤结束后停止
        _rp.request_cancel()
        _spawn_log("用户中止：已写入取消标记（服务进程内线程），等待当前步骤结束")
        deadline = time.time() + 8
        while time.time() < deadline:
            if not weekly_check._pipeline_running():
                break
            time.sleep(0.2)
        if not weekly_check._pipeline_running():
            _write_cancelled_state()
            return {"ok": True, "cancelled": True, "running": False, "message": "已中止"}
        return {"ok": True, "cancelled": False, "running": True,
                "message": "已发出中止请求：当前步骤结束后会自动停止；若长时间没停止，请退出并重新打开软件"}
    killed = _kill_pid_tree(pid) if pid else False
    deadline = time.time() + 6
    while time.time() < deadline:
        if not weekly_check._pipeline_running():
            break
        time.sleep(0.15)
    still = weekly_check._pipeline_running()
    try:
        _rp.LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(_rp.LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [cancel] 用户中止流水线 pid={pid}"
                    f" killed={killed}{'（结束超时，已清锁）' if still else ''}\n")
    except Exception:  # noqa: BLE001
        pass
    _spawn_log(f"用户中止流水线 pid={pid} killed={killed} still={still}")
    _write_cancelled_state("已由用户中止" + ("（未能结束后台进程，已清除运行状态）" if still else ""))
    return {"ok": True, "cancelled": True, "running": False,
            "message": "已中止" if not still else "已中止（后台进程未能结束，已清除运行状态）"}


# ---------------- 标记同步存储（data/marks.json） ----------------
# 结构: {"rev": n, "updated_at": "...", "keys": {"fav:123": {"v": 1, "t": 1766...}},
#        "changes": [{"r": n, "k": "fav:123", "v": 1, "t": 1766...}, ...]}
# 每个标记一条记录：fav/read/worth/irrelevant 的 v=1 存在 / 0 已取消；
# score（我的相关性评分）的 v=0–5（0 = 未评或取消，5 最高）。t=最后一次修改的毫秒时间戳（由客户端给出）。
# 合并规则：逐条按 t 取较新（LWW）；同一条文献的“值得读”与“不相关”互斥，较晚者生效（相同时“不相关”优先）。
# changes 是变更日志：每次有改动 rev 加 1 并把变化的条目记入日志；客户端带 base_rev/since 只拉取
# rev 之后的差异（增量同步），日志不足覆盖时自动退回全量 keys。旧客户端不带参数仍拿到全量 keys。
MARKS_FILE = DATA / "marks.json"
MARK_KINDS = ("fav", "read", "worth", "irrelevant", "score")
KEY_RE = re.compile(r"^(fav|read|worth|irrelevant|score):([A-Za-z0-9_.-]{1,64})$")
SCORE_MAX = 5
MARKS_MAX_KEYS = 50000
MARKS_MAX_BODY = 2 * 1024 * 1024
MARKS_CHANGES_MAX = 3000
_marks_lock = threading.Lock()


def _norm_mark_val(key, raw):
    """标记取值规范化：score（我的相关性评分）为 0–5 的整数（0 = 未评/取消）；fav/read/worth/irrelevant 为 0|1。"""
    try:
        v = int(float(raw))
    except (TypeError, ValueError):
        return 0
    if key.startswith("score:"):
        return 0 if v < 1 else (SCORE_MAX if v > SCORE_MAX else v)
    return 1 if v else 0


def _clean_keys(obj):
    """校验并规范化客户端传来的 {key: {v, t}}，丢弃非法项。"""
    out = {}
    if not isinstance(obj, dict):
        return out
    for k, v in obj.items():
        if len(out) >= MARKS_MAX_KEYS:
            break
        if not isinstance(k, str) or not KEY_RE.match(k) or not isinstance(v, dict):
            continue
        try:
            vv = _norm_mark_val(k, v.get("v", 0))
            tt = float(v.get("t", 0) or 0)
        except (TypeError, ValueError):
            continue
        if tt < 0:
            continue
        ts = int(min(tt, 4102444800000))  # 上限：2100-01-01
        prev = out.get(k)
        if prev is None or ts > prev["t"]:
            out[k] = {"v": vv, "t": ts}
    return out


def _clean_changes(obj):
    """校验变更日志 [{r,k,v,t}]，丢弃非法项并限制长度（只保留最近 MARKS_CHANGES_MAX 条）。"""
    out = []
    if not isinstance(obj, list):
        return out
    for c in obj[-MARKS_CHANGES_MAX:]:
        if not isinstance(c, dict):
            continue
        k = c.get("k")
        if not isinstance(k, str) or not KEY_RE.match(k):
            continue
        try:
            r = int(c.get("r", 0) or 0)
            vv = _norm_mark_val(k, c.get("v", 0))
            tt = float(c.get("t", 0) or 0)
        except (TypeError, ValueError):
            continue
        if r <= 0 or tt < 0:
            continue
        out.append({"r": r, "k": k, "v": vv, "t": int(min(tt, 4102444800000))})
    return out[-MARKS_CHANGES_MAX:]


def _merge_keys(stored, incoming):
    """把 incoming 按 LWW 合入 stored（并处理“值得读/不相关”互斥）；返回发生变化的 key -> 最终值。"""
    diff = {}
    for k, v in incoming.items():
        cur = stored.get(k)
        if cur is None or v["t"] > cur["t"] or (v["t"] == cur["t"] and v["v"] > cur["v"]):
            stored[k] = {"v": v["v"], "t": v["t"]}
            diff[k] = {"v": v["v"], "t": v["t"]}
    # “值得读”与“不相关”互斥
    ids = set()
    for k, v in stored.items():
        kind, _, pid = k.partition(":")
        if kind in ("worth", "irrelevant") and v.get("v"):
            ids.add(pid)
    for pid in ids:
        w, r = stored.get("worth:" + pid), stored.get("irrelevant:" + pid)
        if w and r and w.get("v") and r.get("v"):
            if w["t"] > r["t"]:
                stored["irrelevant:" + pid] = {"v": 0, "t": w["t"]}
                diff["irrelevant:" + pid] = {"v": 0, "t": w["t"]}
            else:
                stored["worth:" + pid] = {"v": 0, "t": max(w["t"], r["t"])}
                diff["worth:" + pid] = {"v": 0, "t": max(w["t"], r["t"])}
    return diff


def _read_marks_file():
    try:
        data = json.loads(MARKS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("bad marks file")
        return {
            "rev": int(data.get("rev") or 0),
            "updated_at": str(data.get("updated_at") or ""),
            "keys": _clean_keys(data.get("keys") or {}),
            "changes": _clean_changes(data.get("changes") or []),
        }
    except Exception:
        return {"rev": 0, "updated_at": "", "keys": {}, "changes": []}


def _write_marks_file(st):
    MARKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MARKS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, MARKS_FILE)


def marks_get():
    with _marks_lock:
        return _read_marks_file()


def marks_merge(incoming):
    with _marks_lock:
        st = _read_marks_file()
        diff = _merge_keys(st["keys"], _clean_keys(incoming))
        if diff:
            st["rev"] += 1
            st["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            ch = st.get("changes") or []
            for k, v in diff.items():
                ch.append({"r": st["rev"], "k": k, "v": v["v"], "t": v["t"]})
            st["changes"] = ch[-MARKS_CHANGES_MAX:]
            _write_marks_file(st)
        return st


def _marks_since(st, since):
    """自 since 版之后的增量变更；日志不足以覆盖时返回 None（调用方退回全量 keys）。"""
    rev = int(st.get("rev") or 0)
    changes = st.get("changes") or []
    try:
        since = int(since)
    except (TypeError, ValueError):
        return None
    if since < 0 or since > rev:
        return None
    if since == rev:
        return []
    if since == 0:
        return None  # 新设备没有本地基线：直接给全量
    if not changes or changes[0]["r"] > since + 1:
        return None
    return [c for c in changes if c["r"] > since]


def marks_payload(st, since=None, delta=False, base_rev=None):
    """构造 /api/marks 响应。delta=True 时尝试只回差异（changes），否则回全量 keys。

    全量响应（旧客户端/新设备/日志不足）字段：{ok, rev, updated_at, full:true, keys, server_time}
    增量响应字段：{ok, rev, updated_at, full:false, changes:[{r,k,v,t}], server_time}
    """
    rev = int(st.get("rev") or 0)
    out = {"ok": True, "rev": rev, "updated_at": st.get("updated_at") or "",
           "server_time": int(time.time() * 1000)}
    if delta:
        base = base_rev if base_rev is not None else since
        ch = _marks_since(st, base)
        if ch is not None:
            out["full"] = False
            out["changes"] = ch
            return out
    out["full"] = True
    out["keys"] = st.get("keys") or {}
    return out


def _dbg(msg):
    """二维码地址检测的诊断日志（只记录异常情况，写入 logs/qr_debug.log）。"""
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        p = LOGS / "qr_debug.log"
        if p.exists() and p.stat().st_size > 200_000:
            p.write_text("", encoding="utf-8")
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _is_tailscale_ip(ip):
    """是否属于 Tailscale 使用的 100.64.0.0/10（CGNAT）地址段。"""
    try:
        a, b = (int(x) for x in ip.split(".")[:2])
        return a == 100 and 64 <= b <= 127
    except Exception:
        return False


def detect_tailscale():
    """返回本机 Tailscale IPv4（100.x），未安装或未登录时返回空串。

    先查本机网卡/地址表（不依赖 tailscale CLI 的权限上下文——服务以计划任务或
    wscript 后台启动时，CLI 可能连不上 tailscaled 而返回非零退出码）；
    都取不到时再退回 tailscale CLI。
    """
    # 1) 网卡名包含 Tailscale 的适配器
    try:
        import psutil
        for name, addrs in psutil.net_if_addrs().items():
            if "tailscale" not in str(name).lower():
                continue
            for a in addrs:
                ip = getattr(a, "address", "") or ""
                if getattr(a, "family", None) == socket.AF_INET and _is_tailscale_ip(ip):
                    return ip
    except Exception:
        pass
    # 2) 主机名解析出的本机 IPv4 地址中找 100.64/10
    try:
        found = sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                        if _is_tailscale_ip(info[4][0])})
        if found:
            return found[0]
    except OSError:
        pass
    # 3) 退回 tailscale CLI
    exe = None
    fails = []
    for cand in ("tailscale", r"C:\Program Files\Tailscale\tailscale.exe"):
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = subprocess.run([cand, "ip", "-4"], capture_output=True, text=True, timeout=4,
                                 creationflags=flags, stdin=subprocess.DEVNULL)
            if out.returncode == 0 and (out.stdout or "").strip():
                exe = (out.stdout or "").strip().splitlines()[0].strip()
                break
            fails.append(f"{cand}: rc={out.returncode} {(out.stderr or '').strip()[:160]}")
        except Exception as e:
            fails.append(f"{cand}: {type(e).__name__}: {e}")
    if exe and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", exe) and not exe.startswith("127."):
        return exe
    if fails:
        _dbg("detect_tailscale failed (no adapter/address hit; CLI: " + " | ".join(fails) + ")")
    return ""


def detect_lan_ip():
    """返回默认出口网卡的局域网 IPv4（如 192.168.x.x）。"""
    ip = ""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except OSError:
        ip = ""
    finally:
        s.close()
    if not ip or ip.startswith(("127.", "169.254.")):
        ip = ""
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                cand = info[4][0]
                if not cand.startswith(("127.", "169.254.", "172.19.")):
                    ip = cand
                    break
        except OSError:
            pass
    return ip


def access_points(port):
    """返回可用的访问入口，Tailscale 排在前面（任意网络可用，最稳定）。"""
    pts = []
    ts = detect_tailscale()
    if ts:
        pts.append({
            "kind": "tailscale", "badge": "推荐",
            "title": "Tailscale 远程访问",
            "url": f"http://{ts}:{port}/",
            "note": "手机安装 Tailscale 并登录同一账号后，任意网络（流量 / 其他 Wi-Fi）都能打开；地址固定不变。",
        })
    lan = detect_lan_ip()
    if lan and lan != ts:
        pts.append({
            "kind": "lan", "badge": "同一 Wi-Fi",
            "title": "局域网访问",
            "url": f"http://{lan}:{port}/",
            "note": "手机与电脑连同一个 Wi-Fi。若打不开，通常是 Windows 防火墙（该 Wi-Fi 需为“专用网络”）或 Wi-Fi 的客户端隔离所致，见 README。",
        })
    return pts


def qr_png(url, scale=12, border=4):
    if not segno or not url:
        return b""
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=scale, border=border)
    return buf.getvalue()


def qr_page_html(port):
    pts = access_points(port)
    cards = []
    for p in pts:
        cards.append(f"""
    <section class="card">
      <span class="badge {'rec' if p['kind'] == 'tailscale' else ''}">{q(p['badge'])}</span>
      <h2>{q(p['title'])}</h2>
      <img src="/qr.png?k={q(p['kind'])}" alt="扫码访问 {q(p['url'])}" width="248" height="248">
      <div class="url">{q(p['url'])}</div>
      <p class="note">扫码会自动携带访问令牌并记住本设备，之后直接打开地址即可。{q(p['note'])}</p>
    </section>""")
    if not cards:
        cards.append('<section class="card"><h2>未检测到可用地址</h2><p class="note">请检查电脑是否已联网 / Tailscale 是否已登录。</p></section>')
    h = latest_html(REPORTS)
    cur = h.name if h else "（reports 下还没有 digest_*.html）"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>手机访问文献简报</title>
<style>
  *{{box-sizing:border-box}}
  body{{margin:0;font-family:"Microsoft YaHei","PingFang SC","Segoe UI",system-ui,sans-serif;background:#f3f6f5;color:#16211f;line-height:1.65}}
  .wrap{{max-width:920px;margin:0 auto;padding:26px 18px 36px}}
  .hero{{background:linear-gradient(135deg,#0d3a42,#168072);color:#f2fbf8;border-radius:18px;padding:22px 26px}}
  .hero h1{{margin:0;font-size:26px;letter-spacing:.02em}}
  .hero p{{margin:8px 0 0;font-size:13.5px;color:#c9ebe3}}
  .cur{{display:inline-block;margin-top:10px;font-size:12px;padding:2px 10px;border-radius:999px;background:rgba(255,255,255,.14)}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin-top:18px}}
  .card{{background:#fff;border:1px solid #dbe3e0;border-radius:16px;padding:20px 18px 16px;text-align:center;box-shadow:0 8px 24px rgba(13,58,66,.07)}}
  .badge{{display:inline-block;font-size:11.5px;padding:1px 9px;border-radius:999px;background:#eef2f1;color:#54615d}}
  .badge.rec{{background:#e3f3ec;color:#11684a;font-weight:700}}
  .card h2{{margin:8px 0 10px;font-size:17px}}
  .card img{{display:block;margin:0 auto;border:1px solid #e3e8e6;border-radius:10px;background:#fff}}
  .url{{margin-top:10px;font-family:Consolas,"Courier New",monospace;font-size:14.5px;font-weight:700;color:#0d4f57;word-break:break-all}}
  .note{{margin:8px 0 0;font-size:12.5px;color:#5b6864;text-align:left}}
  .steps{{background:#fff;border:1px solid #dbe3e0;border-radius:16px;padding:18px 22px;margin-top:16px}}
  .steps h3{{margin:0 0 8px;font-size:15px}}
  .steps ol{{margin:0;padding-left:20px;font-size:13.5px;color:#33413e}}
  .steps li{{margin:5px 0}}
  .foot{{margin-top:14px;font-size:12px;color:#7b8884;text-align:center}}
  a{{color:#11735f}}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <h1>手机访问文献简报</h1>
    <p>用手机扫描下面的二维码，或直接在手机浏览器输入地址；打开后始终是最新一期，交互与桌面窗口一致，标记（已读 / 值得读 / 不相关 / 收藏）在手机与电脑之间自动同步。</p>
    <span class="cur">当前最新：{q(cur)}</span>
  </header>
  <div class="grid">{''.join(cards)}</div>
  <section class="steps">
    <h3>使用说明</h3>
    <ol>
      <li><b>Tailscale（推荐）</b>：手机安装 Tailscale App，登录与电脑相同的账号，扫码即用；在外面用流量也能看，地址固定。需要先在电脑上启动本服务。</li>
      <li><b>同一 Wi-Fi</b>：电脑接的是需要认证的校园/单位 Wi-Fi 时，常会拦截设备互访或防火墙拦截 8766 端口；此路不通时请用 Tailscale 或“离线文件”方式（见 README）。</li>
      <li>打开后可把页面“添加到主屏幕”，以后像 App 一样打开；周报更新后刷新即可看到新一期，标记按文献自动延续。</li>
      <li><b>标记自动同步</b>：手机上的收藏、已读 / 值得读 / 不相关标记会通过本服务与电脑端自动合并（服务运行期间每 12 秒左右同步一次，改动后立即同步）；电脑端桌面窗口需保持本服务在运行。离线时仍保存在各自浏览器，恢复连接后自动补同步。工具栏右侧胶囊显示“已同步 / 仅本机”。</li>
      <li>本服务仅在本机、局域网或你的 Tailscale 网络内可见，不对外网公开；现在所有访问都需要令牌：扫码会自动授权并写入本设备 Cookie，手动输入地址时首次需扫码或输入 <code>data\\token.txt</code> 里的令牌。二维码页本身只在电脑本机可打开。</li>
    </ol>
  </section>
  <div class="foot">拾微 · 关闭本页不影响服务；停止服务请运行 scripts\\stop_server.bat 或注销/关机</div>
</div>
</body>
</html>"""


class Handler(SimpleHTTPRequestHandler):
    server_version = "LitAssistantDigest/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(REPORTS), **kwargs)

    def log_message(self, fmt, *args):  # 不刷控制台，写入 logs/server.log
        try:
            LOGS.mkdir(exist_ok=True)
            with open(LOGS / "server.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {self.address_string()} {fmt % args}\n")
        except Exception:
            pass

    # ---------- 鉴权辅助 ----------
    def _origin(self):
        return (self.headers.get("Origin") or "").strip()

    def _allowed_origin(self, origin):
        """只允许桌面独立窗口（file:// → Origin: null）与本机回环页面跨源访问。"""
        if not origin:
            return False
        if origin in ("null", "file://"):  # 桌面独立窗口（file://）的跨源请求
            return True
        port = self.server.server_address[1]
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}")

    def _cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME:
                return urllib.parse.unquote(v.strip())
        return ""

    def _token_value(self, qs=None):
        t = (self.headers.get("X-Lit-Token") or "").strip()
        if not t and qs:
            t = (qs.get("k") or [""])[0].strip()
        if not t:
            t = self._cookie_token().strip()
        return t

    def _token_ok(self, qs=None):
        t = self._token_value(qs)
        try:
            return bool(t) and hmac.compare_digest(t, get_token())
        except Exception:
            return False

    def _is_loopback(self):
        ip = self.client_address[0] or ""
        return ip.startswith("127.") or ip in ("::1",) or ip.startswith("::ffff:127.")

    def _grant_cookie_and_redirect(self):
        tok = urllib.parse.quote(get_token())
        self.send_response(302)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", f"{COOKIE_NAME}={tok}; Path=/; Max-Age=31536000; SameSite=Lax")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def end_headers(self):
        path = urllib.parse.urlsplit(self.path).path.lower()
        if not getattr(self, "_cache_set", False) and (
                path.endswith((".html", ".htm", ".json")) or path in ("/", "/latest", "/qr")):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # CORS 只对桌面独立窗口（Origin: null）与本机回环来源开放，不再使用通配 *
        origin = self._origin()
        if self._allowed_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Lit-Token")
            self.send_header("Access-Control-Max-Age", "600")
            if origin in ("null", "file://"):
                self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()

    def _send(self, code, ctype, body, extra=None, cache=None):
        """cache 为空时按默认 no-store；传入其他 Cache-Control 值时不再自动追加 no-store。"""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache or "no-store")
        self._cache_set = bool(cache) and cache != "no-store"
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _serve_app_asset(self, path):
        """公开的 PWA 静态资源（manifest、主屏幕图标、favicon），不含任何数据，无需令牌。"""
        if path == "/manifest.webmanifest":
            body = json.dumps(manifest_obj(), ensure_ascii=False).encode("utf-8")
            return self._send(200, "application/manifest+json; charset=utf-8", body,
                              cache="public, max-age=3600")
        name = path.lstrip("/")
        f = STATIC / name
        if not f.is_file():
            return self._send(404, "text/plain; charset=utf-8", b"not found", cache="public, max-age=60")
        try:
            data = f.read_bytes()
        except OSError:
            return self._send(404, "text/plain; charset=utf-8", b"not found", cache="public, max-age=60")
        ctype = "image/x-icon" if f.suffix.lower() == ".ico" else "image/png"
        cache = "public, max-age=86400"
        if f.suffix.lower() == ".js":
            ctype = "application/javascript; charset=utf-8"
            cache = "no-cache"  # Service Worker 脚本必须每次校验，便于更新
        return self._send(200, ctype, data, cache=cache)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        return self._send(code, "application/json; charset=utf-8", body)

    def _json_body(self, max_bytes=256 * 1024):
        """读取并解析 JSON 请求体；失败时已回写错误响应并返回 None。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"empty body"}')
            return None
        if length > max_bytes:
            self._send(413, "application/json; charset=utf-8", b'{"ok":false,"error":"body too large"}')
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
        except Exception:
            self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"invalid json"}')
            return None
        if not isinstance(payload, dict):
            self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"json object required"}')
            return None
        return payload

    def _ai_chat(self, payload):
        """流式返回：每行一条 data: {...}，类型 delta / error / done。"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit(obj):
            try:
                self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        try:
            ai_assistant.chat_stream(payload, emit)
        except Exception as e:  # noqa: BLE001
            emit({"type": "error", "error": f"服务内部错误：{e}"})
            emit({"type": "done", "ok": False, "sources": []})

    def do_GET(self):
        self._cache_set = False
        parts = urllib.parse.urlsplit(self.path)
        path = parts.path
        qs = urllib.parse.parse_qs(parts.query)
        port = self.server.server_address[1]
        # 公开接口：仅存活探测（不含任何数据）
        if path == "/api/ping":
            h = latest_html(REPORTS)
            body = json.dumps({"app": APP_ID, "file": h.name if h else None, "port": port, "sync": True,
                               "auth": True}, ensure_ascii=False).encode("utf-8")
            return self._send(200, "application/json; charset=utf-8", body)
        # 公开的 PWA 资源：manifest / 主屏幕图标 / favicon / Service Worker（不含数据）
        if path in ("/manifest.webmanifest", "/favicon.ico", "/apple-touch-icon.png",
                    "/icon-192.png", "/icon-512.png", "/icon-512-maskable.png", "/sw.js"):
            return self._serve_app_asset(path)
        # 本机令牌下发：只给回环地址，且来源必须是桌面 file://（Origin: null）或本机页面
        if path == "/api/token":
            origin = self._origin()
            if self._is_loopback() and (origin in ("", "null", "file://") or self._allowed_origin(origin)):
                return self._json({"ok": True, "token": get_token()})
            return self._json({"ok": False, "error": "令牌仅可在电脑本机获取"}, 403)
        # 二维码页只在电脑本机可见（内含令牌参数）
        if path in ("/qr", "/qr.png"):
            if not self._is_loopback():
                return self._send(403, "text/plain; charset=utf-8", "二维码页仅限在电脑本机打开".encode("utf-8"))
            if path == "/qr":
                return self._send(200, "text/html; charset=utf-8", qr_page_html(port).encode("utf-8"))
            k = (qs.get("k") or ["tailscale"])[0]
            pts = access_points(port)
            url = next((p["url"] for p in pts if p["kind"] == k), pts[0]["url"] if pts else "")
            png = qr_png(scan_url(url)) if url else b""
            if not png:
                return self._send(404, "text/plain; charset=utf-8", b"qr unavailable")
            return self._send(200, "image/png", png)
        if path in ("/", "/latest", "/index.html"):
            # 通过 ?k=令牌 首次访问：校验通过后写入长期 Cookie 并跳转到干净的根地址
            if qs.get("k") and self._token_ok(qs):
                return self._grant_cookie_and_redirect()
            if not (self._token_ok(qs) or self._is_loopback()):
                return self._send(200, "text/html; charset=utf-8",
                                  gate_page_html(bool(qs.get("k"))).encode("utf-8"))
            # 直接在根路径返回最新一期内容：地址栏始终是根地址，刷新/从主屏幕打开永远是最新一期
            h = latest_html(REPORTS)
            if not h:
                return self._send(503, "text/plain; charset=utf-8", "还没有简报：请先运行 src/generate_html.py".encode("utf-8"))
            try:
                st = h.stat()
                etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
            except OSError:
                return self._send(503, "text/plain; charset=utf-8", "读取最新一期简报失败".encode("utf-8"))
            # 长缓存（30 天）：手机断网/电脑关机时也能直接打开缓存的这一期；页面脚本上线时
            # 会比对 /api/status 的 ver，发现新一期/新构建就自动刷新一次（ETag 让刷新走 304）
            cache = "private, max-age=2592000"
            if (self.headers.get("If-None-Match") or "").strip() == etag:
                self.send_response(304)
                self._cache_set = True
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", cache)
                self.send_header("Vary", "Accept-Encoding")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            try:
                data = h.read_bytes()
            except OSError:
                return self._send(503, "text/plain; charset=utf-8", "读取最新一期简报失败".encode("utf-8"))
            extra = {"ETag": etag, "Vary": "Accept-Encoding"}
            if "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
                gz = gzip_html(h, data)
                return self._send(200, "text/html; charset=utf-8", gz,
                                  extra=dict(extra, **{"Content-Encoding": "gzip"}), cache=cache)
            return self._send(200, "text/html; charset=utf-8", data, extra=extra, cache=cache)
        # 其余接口与静态文件一律需要令牌
        if not self._token_ok(qs):
            if path.startswith("/api/"):
                return self._json({"ok": False, "error": "unauthorized"}, 401)
            return self._send(401, "text/plain; charset=utf-8", "需要访问令牌：请重新扫码或输入令牌".encode("utf-8"))
        if path == "/api/status":
            h = latest_html(REPORTS)
            ver = ""
            if h:
                try:
                    ver = str(int(round(h.stat().st_mtime)))
                except OSError:
                    ver = ""
            try:
                _ai_st = ai_assistant.ai_status()
            except Exception:  # noqa: BLE001
                _ai_st = {"ok": True, "detail": ""}
            _running = weekly_check._pipeline_running()
            _last = _stale_run_check(_running, read_last_run())
            return self._json({"ok": True, "last": _last, "file": h.name if h else None, "ver": ver,
                               "digest_date": weekly_check.latest_digest_date(), "due": weekly_check.is_due(),
                               "running": _running,
                               "mirror": cloud_sync.is_mirror(),
                               "ai_ok": bool(_ai_st.get("ok")), "ai_detail": _ai_st.get("detail") or ""})
        if path == "/api/fs/list":
            if not self._is_loopback():
                return self._json({"ok": False, "error": "目录浏览仅限在电脑本机使用"}, 403)
            return self._json(fs_list((qs.get("path") or [""])[0]))
        if path == "/api/cloud/status":
            return self._json(cloud_sync.api_status())
        if path == "/api/zotero/status":
            plist = [x.strip() for x in (qs.get("pmids") or [""])[0].split(",") if x.strip()]
            body = json.dumps({"ok": True, **zotero_sync.status(plist)}, ensure_ascii=False).encode("utf-8")
            return self._send(200, "application/json; charset=utf-8", body)
        if path == "/api/marks":
            st = marks_get()
            q_since = (qs.get("since") or [None])[0]
            delta = q_since is not None
            since = None
            if delta:
                try:
                    since = max(0, int(q_since))
                except (TypeError, ValueError):
                    since = 0
            body = json.dumps(marks_payload(st, since=since, delta=delta),
                              ensure_ascii=False).encode("utf-8")
            return self._send(200, "application/json; charset=utf-8", body)
        if path == "/api/fulltext":
            pmid = (qs.get("pmid") or [""])[0].strip()
            refresh = (qs.get("refresh") or [""])[0] == "1"
            return self._json(fulltext.fetch_article(pmid, refresh))
        if path == "/api/reading":
            pmid = (qs.get("pmid") or [""])[0].strip() or None
            return self._json(fulltext.reading_get(pmid))
        if path == "/api/ai/settings":
            return self._json({"ok": True, "settings": ai_assistant.public_settings()})
        if path == "/api/setup/state":
            return self._json(setup_state())
        return super().do_GET()

    def do_OPTIONS(self):
        self._cache_set = False
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        self._cache_set = False
        parts = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parts.query)
        if not self._token_ok(qs):
            return self._json({"ok": False, "error": "unauthorized"}, 401)
        if parts.path == "/api/ai/translate":
            payload = self._json_body(64 * 1024)
            if payload is None:
                return
            return self._json(ai_assistant.translate_text(payload))
        if parts.path == "/api/ai/chat":
            payload = self._json_body(128 * 1024)
            if payload is None:
                return
            return self._ai_chat(payload)
        if parts.path == "/api/reading":
            payload = self._json_body(fulltext.MAX_BODY)
            if payload is None:
                return
            notes = payload.get("notes") if isinstance(payload, dict) else None
            return self._json(fulltext.reading_merge(notes))
        if parts.path in ("/api/ai/settings", "/api/ai/test"):
            payload = self._json_body(64 * 1024)
            if payload is None:
                return
            if parts.path == "/api/ai/settings":
                return self._json(ai_assistant.save_settings(payload))
            return self._json(ai_assistant.test_connection(payload))
        if parts.path in ("/api/ai/topic/propose", "/api/ai/topic/test", "/api/ai/topic/save",
                          "/api/ai/topic/list", "/api/ai/topic/delete", "/api/ai/topic/set-primary"):
            payload = self._json_body(64 * 1024)
            if payload is None:
                return
            if parts.path == "/api/ai/topic/propose":
                return self._json(ai_assistant.propose_topic(payload))
            if parts.path == "/api/ai/topic/test":
                return self._json(ai_assistant.test_topic_query(payload))
            if parts.path == "/api/ai/topic/list":
                return self._json(ai_assistant.list_topics())
            if parts.path == "/api/ai/topic/delete":
                return self._json(ai_assistant.delete_topic(payload))
            if parts.path == "/api/ai/topic/set-primary":
                return self._json(ai_assistant.set_primary_topic(payload))
            return self._json(ai_assistant.save_topic(payload))
        if parts.path == "/api/fs/mkdir":
            if not self._is_loopback():
                return self._json({"ok": False, "error": "新建目录仅限在电脑本机使用"}, 403)
            payload = self._json_body(16 * 1024)
            if payload is None:
                return
            return self._json(fs_mkdir(payload))
        if parts.path in ("/api/setup/data-root", "/api/setup/complete", "/api/setup/progress",
                          "/api/cloud/config", "/api/setup/topic-primary"):
            payload = self._json_body(16 * 1024)
            if payload is None:
                return
            if parts.path == "/api/setup/data-root":
                return self._json(setup_set_data_root(payload))
            if parts.path == "/api/setup/complete":
                return self._json(setup_complete(payload))
            if parts.path == "/api/setup/progress":
                return self._json(setup_progress(payload))
            if parts.path == "/api/setup/topic-primary":
                return self._json(ai_assistant.update_primary_topic(payload))
            return self._json(cloud_set_config(payload))
        if parts.path == "/api/pipeline/start":
            payload = self._json_body(8 * 1024)
            if payload is None:
                return
            topic = str((payload or {}).get("topic") or "").strip() if isinstance(payload, dict) else ""
            return self._json(start_pipeline("manual", topic))
        if parts.path == "/api/pipeline/cancel":
            payload = self._json_body(4 * 1024)
            if payload is None:
                return
            return self._json(cancel_pipeline())
        if parts.path == "/api/zotero/push":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"empty body"}')
            if length > 64 * 1024:
                return self._send(413, "application/json; charset=utf-8", b'{"ok":false,"error":"body too large"}')
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8", errors="replace"))
            except Exception:
                return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"invalid json"}')
            pmids = payload.get("pmids") if isinstance(payload, dict) else None
            if isinstance(pmids, str):
                pmids = [pmids]
            if not isinstance(pmids, list):
                return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"pmids required"}')
            section = payload.get("section") if isinstance(payload, dict) else None
            res = zotero_sync.push(pmids, section=section)
            body = json.dumps(res, ensure_ascii=False).encode("utf-8")
            return self._send(200, "application/json; charset=utf-8", body)
        if parts.path == "/api/cloud/sync":
            payload = self._json_body(4 * 1024)
            if payload is None:
                return
            return self._json(cloud_sync.sync_once(trigger="api"))
        if parts.path != "/api/marks":
            return self._send(404, "application/json; charset=utf-8", b'{"ok":false,"error":"not found"}')
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"empty body"}')
        if length > MARKS_MAX_BODY:
            return self._send(413, "application/json; charset=utf-8", b'{"ok":false,"error":"body too large"}')
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"invalid json"}')
        keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(keys, dict):
            return self._send(400, "application/json; charset=utf-8", b'{"ok":false,"error":"keys required"}')
        delta = bool(payload.get("delta"))
        base_rev = 0
        try:
            base_rev = max(0, int(payload.get("base_rev", 0) or 0))
        except (TypeError, ValueError):
            base_rev = 0
        st = marks_merge(keys)
        body = json.dumps(marks_payload(st, since=base_rev, delta=delta, base_rev=base_rev),
                          ensure_ascii=False).encode("utf-8")
        return self._send(200, "application/json; charset=utf-8", body)


def _out(*args, **kwargs):
    try:
        print(*args, **kwargs)
    except Exception:
        pass


def banner(port, show_qr=True):
    pts = access_points(port)
    h = latest_html(REPORTS)
    _out()
    _out("=" * 66)
    _out(" 文献简报 · 手机访问服务（只读；仅本机 / 局域网 / Tailscale 可见）")
    _out("=" * 66)
    _out(f" 最新一期：{h.name if h else '（暂无，请先运行 generate_html.py）'}")
    if not pts:
        _out(" 未检测到可用网络地址")
    for p in pts:
        _out(f" ● {p['title']}：{p['url']}")
        _out(f"   {p['note']}（首次打开需扫码授权，或输入 data\\token.txt 中的令牌）")
    _out(f" 二维码与说明页（电脑上先看这个）：http://127.0.0.1:{port}/qr")
    _out(f" 本机预览：http://127.0.0.1:{port}/")
    for p in pts:
        try:
            DATA.mkdir(exist_ok=True)
            (DATA / f"qr_{p['kind']}.png").write_bytes(qr_png(scan_url(p["url"])))
        except Exception:
            pass
    if show_qr and pts and segno is not None:
        primary = pts[0]
        _out()
        _out(f" 手机扫码（{primary['title']}）：{primary['url']}（扫码自动授权）")
        try:
            segno.make(scan_url(primary["url"]), error="m").terminal(compact=True, out=sys.stdout, border=2)
        except Exception:
            _out(" （终端二维码显示失败，请用浏览器打开 /qr 页扫描）")
    _out()
    _out(" 按 Ctrl+C 或关闭此窗口停止服务；后台运行可用 scripts\\start_server.vbs 或计划任务")
    _out()
    sys.stdout and sys.stdout.flush()


def ping_existing(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8"))
            return data.get("app") == APP_ID
    except Exception:
        return False


# ---------------- 产品化：首次向导 / 设置中心 ----------------
def _suggest_cloud_dir():
    home = Path.home()
    cands = [home / "OneDrive", home / "我的坚果云", home / "Nutstore" / "我的坚果云", home / "华为云盘"]
    try:
        cands += sorted(home.glob("OneDrive *"))
    except OSError:
        pass
    for d in cands:
        try:
            if d.is_dir():
                return str(d / product.SYNC_DIR_NAME)
        except OSError:
            continue
    return str(home / product.SYNC_DIR_NAME)


# ---------------- 目录浏览（存储路径图形化选择，仅限电脑本机） ----------------
def _win_drives():
    out = []
    if os.name == "nt":
        import string
        for ch in string.ascii_uppercase:
            root = f"{ch}:\\"
            try:
                if os.path.isdir(root):
                    out.append({"name": root, "path": root})
            except OSError:
                continue
    return out


def _skip_dir_name(name):
    return (not name or name.startswith("$") or name.startswith(".")
            or name in ("System Volume Information", "Config.Msi", "Recovery"))


def fs_list(raw_path=""):
    """列出磁盘根（path 为空）或某个目录下的子文件夹，供向导/设置里的「浏览…」使用。"""
    raw = str(raw_path or "").strip().strip('"')
    roots = _win_drives()
    if not raw:
        return {"ok": True, "path": "", "parent": "", "roots": roots, "dirs": [], "root_list": True}
    try:
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        p = p.resolve()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"路径无效：{e}", "path": raw, "roots": roots, "dirs": []}
    if not p.exists():
        anc = p.parent
        while anc != anc.parent and not anc.exists():
            anc = anc.parent
        if anc.exists() and anc.is_dir():
            res = fs_list(str(anc))
            if res.get("ok"):
                res["note"] = f"目录不存在（{p}），已定位到最近的上级文件夹"
            return res
        return {"ok": False, "error": f"目录不存在：{p}", "path": str(p), "roots": roots, "dirs": []}
    if not p.is_dir():
        return {"ok": False, "error": f"不是文件夹：{p}", "path": str(p), "roots": roots, "dirs": []}
    parent = "" if p.parent == p else str(p.parent)
    dirs = []
    try:
        with os.scandir(p) as it:
            entries = list(it)
        for e in sorted(entries, key=lambda x: x.name.lower()):
            try:
                if e.is_dir() and not _skip_dir_name(e.name):
                    dirs.append({"name": e.name, "path": e.path})
            except OSError:
                continue
    except PermissionError:
        return {"ok": False, "error": f"没有权限读取该目录：{p}", "path": str(p), "parent": parent,
                "roots": roots, "dirs": []}
    except OSError as e:  # noqa: BLE001
        return {"ok": False, "error": f"读取目录失败：{e}", "path": str(p), "parent": parent,
                "roots": roots, "dirs": []}
    return {"ok": True, "path": str(p), "parent": parent, "roots": roots, "dirs": dirs, "root_list": False}


def fs_mkdir(payload):
    """在指定目录下新建子文件夹（供目录选择器使用）。"""
    p = payload or {}
    base = str(p.get("path") or "").strip().strip('"')
    name = str(p.get("name") or "").strip()
    if not base:
        return {"ok": False, "error": "请先进入一个目录，再新建子文件夹"}
    if not name:
        return {"ok": False, "error": "请填写新文件夹名称"}
    if re.search(r'[\\/:*?"<>|]', name) or name in (".", "..") or name.startswith("."):
        return {"ok": False, "error": '文件夹名不能包含 \\ / : * ? " < > | 或以点开头'}
    try:
        target = Path(os.path.expandvars(os.path.expanduser(base))) / name
        target.mkdir(parents=False, exist_ok=True)
        return {"ok": True, "path": str(target), "name": name}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"新建文件夹失败：{e}"}


def _cloud_cfg_public():
    cs = cloud_sync.load_sync_config()
    cloud = cloud_sync.find_cloud_dir()
    return {
        "enabled": cs.get("enabled") is not False,
        "cloud_dir": str(cloud) if cloud else (cs.get("cloud_dir") or ""),
        "configured_dir": cs.get("cloud_dir") or "",
        "role": cloud_sync.current_role(cloud, cs) if cloud else (cs.get("role") or ""),
        "device": cloud_sync.current_device(cs),
        "sync_dir_name": product.SYNC_DIR_NAME,
        "suggest_dir": _suggest_cloud_dir(),
        "last": cloud_sync.api_status().get("last") or {},
    }


def setup_state():
    cfg = load_config()
    topics = []
    for i, t in enumerate(cfg.get("topics", [])):
        topics.append({"name": t.get("name", ""), "label": t.get("label") or t.get("name", ""),
                       "role": t.get("role") or ("primary" if i == 0 else "secondary"),
                       "focus": t.get("focus", ""),
                       "days": t.get("pubmed_reldate_days"), "max": t.get("max_results")})
    bs = product.read_bootstrap()
    return {
        "ok": True, "app": product.APP_ID, "app_zh": product.APP_ZH, "version": product.VERSION,
        "data_root": str(BASE), "default_data_root": str(product.default_data_root()),
        "bootstrap": str(product.bootstrap_path()), "frozen": product.is_frozen(),
        "wizard_done": product.wizard_done(),
        "wizard_step": int(bs.get("wizard_step") or 1),
        "topics": topics, "cloud": _cloud_cfg_public(), "zotero": zotero_sync.status([]),
    }


def setup_progress(payload):
    """向导进度持久化（切换数据根重启后可回到原步骤）。"""
    p = payload or {}
    bs = product.read_bootstrap()
    try:
        step = int(p.get("step") or 1)
    except (TypeError, ValueError):
        step = 1
    bs["wizard_step"] = max(1, min(5, step))
    bs.setdefault("app", product.APP_ID)
    bs["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    product.write_bootstrap(bs)
    return {"ok": True, "wizard_step": bs["wizard_step"]}


def setup_complete(payload):
    bs = product.read_bootstrap()
    bs.update({"app": product.APP_ID, "wizard_done": True, "wizard_step": 0, "version": product.VERSION,
               "completed_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    product.write_bootstrap(bs)
    return {"ok": True, "wizard_done": True}


def setup_set_data_root(payload):
    """切换数据根：建目录、补齐示例资源、写 bootstrap；需要时通知桌面端重启并让当前服务退出。"""
    raw = str((payload or {}).get("path") or "").strip().strip('"')
    if not raw:
        return {"ok": False, "error": "请填写数据目录"}
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not p.is_absolute():
        return {"ok": False, "error": "请填写绝对路径，例如 D:\\ShiweiData"}
    if product.is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        try:
            p.resolve().relative_to(exe_dir)
            return {"ok": False, "error": "数据目录不能放在安装目录内（升级或卸载会清除），请换一个位置"}
        except ValueError:
            pass
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"目录不可写：{e}"}
    product.ensure_data_root(p)
    bs = product.read_bootstrap()
    bs.update({"app": product.APP_ID, "data_root": str(p)})
    if not bs.get("wizard_done") and int(bs.get("wizard_step") or 1) == 1:
        bs["wizard_step"] = 2
    bs["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    product.write_bootstrap(bs)
    restart = str(p.resolve()).lower() != str(BASE.resolve()).lower()
    if restart:
        product.request_restart("data_root")
        if not SERVICE_INPROC:
            # 独立 --service 进程：稍后自行退出，让新桌面端拉起指向新数据根的服务
            threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"ok": True, "data_root": str(p), "restart_required": restart}


def cloud_set_config(payload):
    p = payload or {}
    cur = cloud_sync.load_sync_config()
    cfg = dict(cur)
    if "enabled" in p:
        cfg["enabled"] = bool(p.get("enabled"))
    if "cloud_dir" in p:
        raw = str(p.get("cloud_dir") or "").strip().strip('"')
        if raw:
            d = Path(os.path.expandvars(os.path.expanduser(raw)))
            if not d.is_absolute():
                return {"ok": False, "error": "请填写云同步目录的绝对路径"}
            try:
                d.mkdir(parents=True, exist_ok=True)
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"无法创建目录：{e}"}
            cfg["cloud_dir"] = str(d)
        else:
            cfg.pop("cloud_dir", None)
    if "interval" in p:
        try:
            cfg["interval"] = max(15, min(3600, int(p["interval"])))
        except (TypeError, ValueError):
            pass
    cfg.setdefault("device", cloud_sync.current_device(cfg))
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = cloud_sync.CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, cloud_sync.CONFIG_FILE)
    if cfg.get("enabled") is not False and cloud_sync.find_cloud_dir() is not None:
        threading.Thread(target=lambda: cloud_sync.sync_once(trigger="config"), daemon=True).start()
    return {"ok": True, "cloud": _cloud_cfg_public()}


def start_background(host="0.0.0.0", port=DEFAULT_PORT):
    """在当前进程内以守护线程启动 HTTP 服务并立即返回（桌面端独立 --service 子进程拉不起来时的兜底）。
    成功返回 httpd 对象，端口被占用等失败返回 None。"""
    global REPORTS, SERVICE_INPROC
    SERVICE_INPROC = True
    REPORTS = reports_dir()
    try:
        httpd = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        _out(f"[serve] 无法监听 {host}:{port}：{e}（端口被占用？）")
        return None
    httpd.daemon_threads = True
    for th in (
        threading.Thread(target=cloud_sync.service_loop, daemon=True, name="cloud-sync"),
        threading.Thread(target=weekly_check.auto_catchup, kwargs={"delay": 25},
                         daemon=True, name="weekly-catchup"),
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.5},
                         daemon=True, name="http-serve"),
    ):
        try:
            th.start()
        except Exception:
            pass
    return httpd


def main():
    global REPORTS
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--show", action="store_true", help="只打印访问地址与二维码，不启动服务")
    ap.add_argument("--open-qr", action="store_true", help="用默认浏览器打开二维码页（服务已在运行时直接打开）")
    ap.add_argument("--no-terminal-qr", action="store_true", help="不在终端打印二维码")
    args = ap.parse_args()

    # pythonw 下无控制台：挂到空设备，避免 print 报错
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    try:
        product.ensure_data_root(BASE)
    except Exception:
        pass
    REPORTS = reports_dir()
    qr_url = f"http://127.0.0.1:{args.port}/qr"

    if args.show:
        banner(args.port, show_qr=not args.no_terminal_qr)
        return 0

    if ping_existing(args.port):
        _out(f"[serve] 手机访问服务已在运行（端口 {args.port}）")
        banner(args.port, show_qr=not args.no_terminal_qr)
        if args.open_qr:
            webbrowser.open(qr_url)
        return 0

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        _out(f"[serve] 无法监听 {args.host}:{args.port}：{e}（端口被占用？可用 --port 换一个）")
        return 1
    httpd.daemon_threads = True

    # 云同步后台线程（坚果云/华为云盘等同步目录：主电脑推送快照 + 合并各设备标记/标注）
    try:
        threading.Thread(target=cloud_sync.service_loop, daemon=True, name="cloud-sync").start()
    except Exception:
        pass

    # 登录后补跑：若最新简报已超过 6 天（例如周一 07:30 电脑关机错过周报任务），稍后自动补跑一次
    try:
        threading.Thread(target=weekly_check.auto_catchup, kwargs={"delay": 25},
                         daemon=True, name="weekly-catchup").start()
    except Exception:
        pass

    banner(args.port, show_qr=not args.no_terminal_qr)
    if args.open_qr:
        threading.Timer(0.4, lambda: webbrowser.open(qr_url)).start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        _out("\n[serve] 已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
