"""备份 LitAssistant 的关键数据（lit.db / 标记 / 配置 / 凭据映射）到 data/backups/snap_YYYYMMDD-HHMMSS/。

用法:
    python src/backup_data.py            # 执行一次备份并清理旧快照
    python src/backup_data.py --keep 12  # 指定保留快照数（默认 8）
    python src/backup_data.py --list     # 只列出已有快照

备份使用 sqlite3 在线 backup API 复制 lit.db，Zotero/服务运行中也安全。
"""
import argparse
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from common import BASE, DATA

BACKUP_ROOT = DATA / "backups"
DB_FILE = DATA / "lit.db"
KEEP_DEFAULT = 8
SNAP_PREFIX = "snap_"

# 这些文件逐份复制（存在才复制）；settings.json 里的 API Key 为 DPAPI 加密，可安全备份
COPY_FILES = [
    "marks.json",
    "settings.json",
    "zotero_map.json",
    "zotero_auth.json",
    "journal_metrics.csv",
    "jc_index.json",
    "last_run.json",
]
# 项目根下的配置单独处理（config.json 在根目录，不在 data 下）
BASE_CONFIG = BASE / "config.json"


def snapshots():
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    return sorted([p for p in BACKUP_ROOT.iterdir() if p.is_dir() and p.name.startswith(SNAP_PREFIX)],
                  key=lambda p: p.name)


def run_backup(keep=KEEP_DEFAULT, log=print):
    """创建一份新快照，返回快照目录；失败抛异常。"""
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_ROOT / (SNAP_PREFIX + stamp)
    n = 1
    while dest.exists():
        n += 1
        dest = BACKUP_ROOT / (SNAP_PREFIX + stamp + f"-{n}")
    dest.mkdir(parents=True)
    copied = []
    if DB_FILE.exists():
        # 在线备份，避免复制到写入中的半成品数据库
        src = sqlite3.connect(str(DB_FILE))
        dst = sqlite3.connect(str(dest / "lit.db"))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        copied.append("lit.db")
    for name in COPY_FILES:
        src = DATA / name
        if src.exists():
            try:
                shutil.copy2(src, dest / name)
                copied.append(name)
            except OSError as e:
                log(f"[backup] 跳过 {name}: {e}")
    if BASE_CONFIG.exists():
        try:
            shutil.copy2(BASE_CONFIG, dest / "config.json")
            copied.append("config.json")
        except OSError as e:
            log(f"[backup] 跳过 config.json: {e}")
    (dest / "manifest.txt").write_text(
        "LitAssistant 数据快照 " + time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + "\n".join(copied) + "\n",
        encoding="utf-8")
    # 清理旧快照
    snaps = snapshots()
    removed = 0
    while len(snaps) > max(1, int(keep)):
        old = snaps.pop(0)
        shutil.rmtree(old, ignore_errors=True)
        removed += 1
    log(f"[backup] 已备份 {len(copied)} 个文件 -> {dest.name}（保留 {len(snapshots())} 份，清理 {removed} 份旧快照）")
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=int, default=KEEP_DEFAULT)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for p in snapshots():
            files = sorted(x.name for x in p.iterdir())
            print(p.name, "|", ", ".join(files))
        return 0
    run_backup(args.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
