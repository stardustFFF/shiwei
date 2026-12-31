"""产品化基础设施：应用标识、引导配置（%APPDATA%\\Shiwei\\bootstrap.json）、数据根解析与首次种子初始化。

设计要点
- 程序文件（安装目录 / _internal）与用户数据（数据根）分离：
  安装目录只放 exe 与依赖；配置、数据库、简报、标注、同步状态全部放在「数据根」。
- 数据根默认 %LOCALAPPDATA%\\ShiweiData，可在首次向导或「设置」里改到任意可写目录（例如同步盘或 U 盘）。
- 引导文件放在 %APPDATA%\\Shiwei\\bootstrap.json（不随数据根移动），记录 data_root / wizard_done 等。
- 首次运行（数据根为空）时从内置 seed 目录补齐示例 config.json、prompts、示例简报与期刊指标缓存，不覆盖已有文件。
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

APP_ID = "Shiwei"
APP_ZH = "拾微"
APP_TITLE = "拾微 · 文献助手"
VERSION = "1.5.2"
SYNC_DIR_NAME = "ShiweiSync"


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def _appdata_dir():
    base = os.environ.get("APPDATA")
    root = Path(base) if base else (Path.home() / ".config")
    return root / APP_ID


def bootstrap_path():
    return _appdata_dir() / "bootstrap.json"


def read_bootstrap():
    try:
        p = bootstrap_path()
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def write_bootstrap(data):
    p = bootstrap_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return data


def update_bootstrap(**kw):
    d = read_bootstrap()
    d.update(kw)
    d.setdefault("app", APP_ID)
    d["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return write_bootstrap(d)


def default_data_root():
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home()
    return root / (APP_ID + "Data")


def project_root():
    return Path(__file__).resolve().parents[1]


def seed_dir():
    """内置示例资源目录：冻结版在 sys._MEIPASS/seed，源码运行在项目根/seed。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)) / "seed"
    return project_root() / "seed"


def resolve_data_root():
    """数据根解析顺序：环境变量 > bootstrap.data_root > 默认位置（冻结版 %LOCALAPPDATA%\\ShiweiData / 源码为项目根）。"""
    env = (os.environ.get("LITASSISTANT_BASE") or "").strip()
    if env:
        return Path(env)
    if not is_frozen():
        return project_root()
    root = str(read_bootstrap().get("data_root") or "").strip()
    if root:
        return Path(root)
    return default_data_root()


def _copy_if_missing(src, dst):
    try:
        if src.is_file() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            return True
    except OSError:
        pass
    return False


def ensure_data_root(base):
    """补齐数据根目录结构；首次运行时写入示例资源（不覆盖已有文件）。返回本次补齐的文件数。"""
    base = Path(base)
    for sub in ("data", "data/backups", "reports", "prompts", "logs"):
        try:
            (base / sub).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    sd = seed_dir()
    if not sd.is_dir():
        return 0
    n = 0
    if _copy_if_missing(sd / "config.json", base / "config.json"):
        n += 1
    for p in sorted((sd / "prompts").glob("*.txt")):
        if _copy_if_missing(p, base / "prompts" / p.name):
            n += 1
    for p in sorted((sd / "data").glob("*")):
        if _copy_if_missing(p, base / "data" / p.name):
            n += 1
    try:
        has_report = any((base / "reports").glob("digest_*.html"))
    except OSError:
        has_report = False
    if not has_report:
        for p in sorted((sd / "reports").glob("digest_*.html")):
            if _copy_if_missing(p, base / "reports" / p.name):
                n += 1
    return n


# ---------------------------------------------------------------- 重启信号（切换数据根后由服务通知桌面端重启）
def restart_flag():
    return _appdata_dir() / "restart.flag"


def request_restart(reason=""):
    p = restart_flag()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": time.time(), "reason": reason}, ensure_ascii=False), encoding="utf-8")


def restart_requested():
    try:
        return restart_flag().is_file()
    except OSError:
        return False


def consume_restart_flag():
    p = restart_flag()
    try:
        if p.is_file():
            p.unlink()
            return True
    except OSError:
        pass
    return False


def wizard_done():
    """源码运行（未安装）默认视为已完成引导，避免每次开发启动都弹向导；可用环境变量强制开启。"""
    if os.environ.get("LITASSISTANT_WIZARD") == "1":
        return False
    if not is_frozen():
        return True
    return bool(read_bootstrap().get("wizard_done"))

# ---------------------------------------------------------------- 清空用户数据（安装器 / 卸载器选项用）
# 只清理应用自己管理的条目：课题配置、文献库与标注数据、简报、提示词、日志、配置备份；
# 不触碰数据根中可能同时存在的源码、安装文件、模型、下载等其它内容。
USER_DATA_ITEMS = ("config.json", "data", "reports", "prompts", "logs", "backups")


def reset_user_data():
    """清空当前数据根中的应用数据，并删除引导配置（bootstrap.json 与重启标记）。

    供桌面程序 `--reset-data` 参数调用（安装器「清空旧数据」、卸载器「同时删除配置」）。
    返回 {"data_root": str, "removed": [路径...], "errors": [说明...]}。
    """
    root = resolve_data_root()
    removed, errors = [], []
    try:
        if is_frozen() and root.resolve() == Path(sys.executable).resolve().parent:
            return {"data_root": str(root), "removed": removed,
                    "errors": ["数据目录与安装目录相同，已跳过清空"]}
    except OSError:
        pass
    for name in USER_DATA_ITEMS:
        p = root / name
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
                removed.append(str(p))
            elif p.exists() or p.is_symlink():
                p.unlink()
                removed.append(str(p))
        except OSError as e:
            errors.append("%s: %s" % (p, e))
    appdir = _appdata_dir()
    for name in ("bootstrap.json", "restart.flag"):
        p = appdir / name
        try:
            if p.exists():
                p.unlink()
                removed.append(str(p))
        except OSError as e:
            errors.append("%s: %s" % (p, e))
    return {"data_root": str(root), "removed": removed, "errors": errors}
