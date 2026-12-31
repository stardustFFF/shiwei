"""周报到期检查与登录后补跑。

规则：reports 下最新一期 digest_YYYYMMDD.html 距今天超过 6 天（或从未生成）即视为“到期”。
服务（LitAssistant-Mobile，登录自启）启动后会后台调用 auto_catchup()：
到期且没有流水线在运行，就自动补跑一次 run_pipeline.py；因此即使周一 07:30 电脑没开机错过计划任务，
下次登录也会自动补上。

用法：
    python src/weekly_check.py            # 打印最新简报日期与是否到期
    python src/weekly_check.py --run      # 到期则立即补跑（否则退出）
"""
import argparse
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from common import BASE, DATA, load_config, pipeline_cmd, pipeline_script_ok

LOGS = BASE / "logs"

DIGEST_RE = re.compile(r"^digest_(\d{8})\.html$")
MAX_AGE_DAYS = 6


def reports_dir():
    cfg = load_config()
    d = BASE / cfg.get("delivery", {}).get("digest_dir", "reports")
    return d


def latest_digest_date(d=None):
    d = d or reports_dir()
    dates = []
    try:
        for p in d.glob("digest_*.html"):
            m = DIGEST_RE.match(p.name)
            if m:
                dates.append(m.group(1))
    except OSError:
        pass
    return max(dates) if dates else ""


def age_days(today=None):
    latest = latest_digest_date()
    if not latest:
        return None
    try:
        d = datetime.strptime(latest, "%Y%m%d").date()
    except ValueError:
        return None
    return ((today or date.today()) - d).days


def is_due(today=None, max_age=MAX_AGE_DAYS):
    a = age_days(today)
    return a is None or a > max_age


def _log(msg):
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "pipeline.log", "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [weekly] {msg}\n")
    except Exception:
        pass


def _pipeline_running():
    # 与 run_pipeline.pipeline_running 同规则：锁存在、未超 4 小时，并且锁里的 pid 仍存活才算运行中；
    # 进程异常退出（崩溃/被杀）留下的陈旧锁会被自动清理，避免界面一直卡在「正在收集文献…」最长 4 小时。
    try:
        import run_pipeline
        return bool(run_pipeline.pipeline_running())
    except Exception:  # noqa: BLE001
        pass
    lock = LOGS / "pipeline.lock"
    if not lock.exists():
        return False
    try:
        if time.time() - lock.stat().st_mtime > 4 * 3600:
            lock.unlink(missing_ok=True)
            return False
    except OSError:
        return False
    return True


def run_if_due(source="catchup"):
    """到期且无流水线在跑时，以独立进程后台启动 run_pipeline.py；返回是否已启动。"""
    try:
        import cloud_sync
        if cloud_sync.is_mirror():
            _log("当前为云同步副本（笔记本），跳过自动补跑（等待主电脑生成后同步）")
            return False
    except Exception:
        pass
    try:
        if not (load_config().get("topics") or []):
            _log("当前还没有课题，跳过自动补跑（添加课题后恢复）")
            return False
    except Exception:  # noqa: BLE001
        pass
    if not is_due():
        _log(f"未到期（最新简报 {latest_digest_date()}，{age_days()} 天前），不补跑")
        return False
    if _pipeline_running():
        _log("流水线已在运行，跳过补跑")
        return False
    if not pipeline_script_ok():
        _log("未找到流水线脚本 src/run_pipeline.py，跳过自动补跑")
        return False
    env_kwargs = {}
    if sys.platform == "win32":
        env_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = dict(os.environ)
    env["LITASSISTANT_BASE"] = str(BASE)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    _log(f"已到期（最新简报 {latest_digest_date() or '无'}），后台启动补跑")
    try:
        subprocess.Popen(pipeline_cmd(["--if-due", "--source", source]),
                         cwd=str(BASE), env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **env_kwargs)
        return True
    except Exception as e:  # noqa: BLE001
        _log(f"补跑启动失败：{e}")
        return False


def auto_catchup(delay=25):
    """供服务启动线程调用：稍等片刻（让服务先可用），再检查并补跑。"""
    time.sleep(delay)
    try:
        return run_if_due("catchup")
    except Exception as e:  # noqa: BLE001
        _log(f"auto_catchup 异常：{e}")
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="到期时立即后台补跑")
    args = ap.parse_args(argv)
    print(f"最新简报: {latest_digest_date() or '（无）'} | 距今天数: {age_days()} | 到期: {is_due()}")
    if args.run:
        started = run_if_due("manual-check")
        print("已启动补跑" if started else "未启动（未到期或已在运行）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
