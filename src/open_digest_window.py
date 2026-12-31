"""以独立桌面应用窗口打开最新一期 HTML 简报（Edge/Chrome --app 模式：无地址栏、无标签页、独立任务栏窗口）。
用法:
    python src/open_digest_window.py                  # 打开 reports 下最新一期
    python src/open_digest_window.py --file path.html # 指定文件
    python src/open_digest_window.py --print-path     # 仅打印将要打开的文件路径
"""
import argparse
import subprocess
import sys
from pathlib import Path

from common import BASE, load_config

CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
# 独立窗口使用单独配置目录：主题、收藏、窗口状态与日常浏览器互不影响
PROFILE_DIR = BASE / "data" / "window-profile"


def latest_html(reports_dir):
    files = sorted(reports_dir.glob("digest_*.html"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return files[0] if files else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None, help="指定要打开的 HTML，缺省为 reports 下最新一期")
    ap.add_argument("--size", default="1320,940", help="窗口尺寸 宽,高")
    ap.add_argument("--print-path", action="store_true", help="仅输出将要打开的 HTML 路径")
    args = ap.parse_args()

    cfg = load_config()
    reports_dir = BASE / cfg.get("delivery", {}).get("digest_dir", "reports")
    html = Path(args.file) if args.file else latest_html(reports_dir)
    if not html or not html.exists():
        print(f"[window] 未找到简报 HTML（{reports_dir}）", file=sys.stderr)
        return 1
    html = html.resolve()
    if args.print_path:
        print(str(html))
        return 0

    exe = next((p for p in CANDIDATES if Path(p).exists()), None)
    if not exe:
        print("[window] 未找到 Edge/Chrome，无法以独立窗口打开；可用浏览器手动打开该 HTML", file=sys.stderr)
        return 1
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        f"--app={html.as_uri()}",
        f"--user-data-dir={PROFILE_DIR}",
        f"--window-size={args.size}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
        "--hide-crash-restore-bubble",
    ]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    print(f"[window] open {html.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
