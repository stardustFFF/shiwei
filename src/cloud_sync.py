# -*- coding: utf-8 -*-
"""LitAssistant 云同步（坚果云 / 华为云盘 / OneDrive 等网盘同步目录）。

定位：用网盘自带的文件同步做「多台电脑之间」的数据搬运，不依赖公网服务器、不需要两台电脑同时开机。

数据分两类：
1) 主机快照（只由主电脑写入、笔记本单向拉取）：快照写入 <cloud_dir>/snapshot/，
   包含 config.json、prompts/、reports/、data/lit.db、data/journal_metrics.csv、data/jc_index.json；
   同目录 manifest.json 记录每个文件的 sha1 与主电脑主机名，拉取端先校验 sha1 再原子替换本地文件。
2) 标记 / 评分 / 全文标注（双向合并）：每台设备只写 <cloud_dir>/devices/<device>/marks.json
   与 reading.json（自己的文件），同步时把云端所有设备文件与本机按时间戳 LWW 合并
   （同 serve_digest / fulltext 的合并规则：每条取较新时间戳，值得读与不相关互斥），
   因此两台电脑同时改标记也不会产生网盘冲突副本。

角色判定：
- 主电脑（master）：有 data/cloud_sync.json 且 role=master，或 manifest.json 的 master_host 等于本机主机名；
- 笔记本（mirror）：其余能找到云端目录的情况。笔记本无需任何本地配置，网盘同步下
  LitAssistantSync 目录后会自动发现（常见网盘目录 / 环境变量 LITASSISTANT_CLOUD_DIR）。

用法（开发机或带 venv 的机器）：
    python src/cloud_sync.py init --cloud-dir "C:\\Users\\me\\Nutstore\\1\\我的坚果云\\LitAssistantSync" --role master
    python src/cloud_sync.py status
    python src/cloud_sync.py sync
    python src/cloud_sync.py loop      # 前台循环
桌面版启动时会自动做一次 startup_sync，8766 服务启动后由后台线程按 interval 周期同步。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import sys
import threading
import time
import traceback
from pathlib import Path

try:
    import msvcrt
except ImportError:  # pragma: no cover - 非 Windows 仅用于开发调试
    msvcrt = None

import requests

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from common import BASE, DATA, DB_PATH  # noqa: E402

SYNC_DIR_NAME = "ShiweiSync"
CONFIG_FILE = DATA / "cloud_sync.json"
STATUS_FILE = DATA / "cloud_sync_status.json"
LOG_FILE = BASE / "logs" / "cloud_sync.log"
LOCK_FILE = DATA / ".cloud_sync.lock"
BACKUP_DIR = DATA / "cloud_backup"
MARKS_FILE = DATA / "marks.json"
READING_FILE = DATA / "reading.json"
TOKEN_FILE = DATA / "token.txt"
SERVICE_URL = (os.environ.get("LITASSISTANT_LOCAL_SERVICE") or "http://127.0.0.1:8766").rstrip("/")
MANIFEST_NAME = "manifest.json"
SNAPSHOT_DATA_FILES = ("data/lit.db", "data/journal_metrics.csv", "data/jc_index.json")
MARKS_CHANGES_MAX = 3000
MAX_TEXT = 120000

_thread_lock = threading.Lock()
_lock_fh = None


# ---------------------------------------------------------------- 基础工具
def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _log(msg):
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 512 * 1024:
            LOG_FILE.write_text("", encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def _read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _atomic_write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _sha1_path(path, bufsize=1 << 20):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(bufsize)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _write_status(res):
    try:
        _atomic_write_json(STATUS_FILE, res if isinstance(res, dict) else {"ok": False})
    except Exception:
        pass


def _acquire_lock():
    global _lock_fh
    if _lock_fh is not None:
        return True
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        fh = open(LOCK_FILE, "a+b")
        if fh.tell() == 0:
            fh.write(b"0")
            fh.flush()
        fh.seek(0)
        if msvcrt is not None:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                fh.close()
                return False
        _lock_fh = fh
        return True
    except Exception:
        return False


def _release_lock():
    global _lock_fh
    fh = _lock_fh
    _lock_fh = None
    if fh is None:
        return
    try:
        if msvcrt is not None:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except Exception:
        pass
    try:
        fh.close()
    except Exception:
        pass


# ---------------------------------------------------------------- 配置 / 发现
def load_sync_config():
    d = _read_json(CONFIG_FILE, {})
    return d if isinstance(d, dict) else {}


def _clean_device_name(name):
    s = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(name or "").strip()).strip("-.")
    s = s[:40]
    if s:
        return s
    return "pc-" + hashlib.sha1(socket.gethostname().encode("utf-8")).hexdigest()[:8]


def current_device(cfg=None):
    cfg = cfg if cfg is not None else load_sync_config()
    return _clean_device_name(cfg.get("device") or socket.gethostname())


def _candidate_cloud_roots():
    home = Path.home()
    roots = []
    for name in ("我的坚果云", "坚果云", "华为云盘", "HuaweiDrive", "Huawei Cloud", "HUAWEI Cloud",
                 "OneDrive", "BaiduNetdisk", "百度网盘"):
        roots.append(home / name)
    roots.extend([home / "Nutstore" / "1" / "我的坚果云", home / "Nutstore" / "我的坚果云", home / "Nutstore"])
    try:
        for p in home.glob("OneDrive *"):
            roots.append(p)
    except OSError:
        pass
    for drive in "DEFGHIJ":
        base = Path("%s:/" % drive)
        try:
            if not base.is_dir():
                continue
        except OSError:
            continue
        for name in ("我的坚果云", "坚果云", "华为云盘", "OneDrive", SYNC_DIR_NAME):
            roots.append(base / name)
    seen = set()
    out = []
    for r in roots:
        key = str(r).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if r.is_dir():
                out.append(r)
        except OSError:
            pass
    return out


def _is_cloud_marker(folder):
    try:
        return (folder / MANIFEST_NAME).is_file() or (folder / "cloud.json").is_file()
    except OSError:
        return False


def find_cloud_dir():
    """定位云同步根目录（ShiweiSync）：环境变量 > 本地配置 > 自动发现常见网盘目录。"""
    env = (os.environ.get("LITASSISTANT_CLOUD_DIR") or "").strip().strip('"')
    if env:
        p = Path(env)
        if p.is_dir():
            return p
    cfg = load_sync_config()
    cd = str(cfg.get("cloud_dir") or "").strip().strip('"')
    if cd:
        p = Path(cd)
        try:
            if p.is_dir():
                return p
        except OSError:
            pass
        # 主电脑首次初始化时允许目录尚未创建
        if str(cfg.get("role") or "").strip().lower() == "master" and cfg.get("enabled") is not False:
            return p
        return None
    for root in _candidate_cloud_roots():
        direct = root / SYNC_DIR_NAME
        if _is_cloud_marker(direct):
            return direct
        if root.name == SYNC_DIR_NAME and _is_cloud_marker(root):
            return root
        try:
            for cur, dirs, files in os.walk(root):
                p = Path(cur)
                rel = p.relative_to(root)
                depth = 0 if str(rel) == "." else len(rel.parts)
                if depth >= 4:
                    dirs[:] = []
                if p.name == SYNC_DIR_NAME and (MANIFEST_NAME in files or "cloud.json" in files):
                    return p
                dirs[:] = [d for d in dirs if d not in ("$RECYCLE.BIN", "System Volume Information",
                                                        ".git", "node_modules", "__pycache__")][:80]
        except OSError:
            continue
    return None


def _manifest_master(cloud):
    m = _read_json(Path(cloud) / MANIFEST_NAME, {})
    if isinstance(m, dict):
        return str(m.get("master_host") or "")
    return ""


def current_role(cloud=None, cfg=None):
    cfg = cfg if cfg is not None else load_sync_config()
    r = str(cfg.get("role") or "").strip().lower()
    if r in ("master", "mirror"):
        return r
    cloud = cloud if cloud is not None else find_cloud_dir()
    if cloud:
        mh = _manifest_master(cloud)
        if mh:
            return "master" if mh.lower() == socket.gethostname().lower() else "mirror"
    return "master"


def is_mirror():
    try:
        cloud = find_cloud_dir()
        if not cloud:
            return False
        return current_role(cloud) == "mirror"
    except Exception:
        return False


# ---------------------------------------------------------------- 标记 / 评分合并
def _clean_keys_map(d):
    out = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        try:
            vv = int(v.get("v", 0))
            tt = int(v.get("t", 0))
        except (TypeError, ValueError):
            continue
        if not k or ":" not in k:
            continue
        out[k] = {"v": vv, "t": tt}
    return out


def _merge_keys(*maps):
    merged = {}
    for mp in maps:
        for k, v in _clean_keys_map(mp).items():
            cur = merged.get(k)
            if cur is None or v["t"] > cur["t"] or (v["t"] == cur["t"] and v["v"] > cur["v"]):
                merged[k] = v
    ids = set()
    for k, v in merged.items():
        kind, _, pid = k.partition(":")
        if kind in ("worth", "irrelevant") and v.get("v"):
            ids.add(pid)
    for pid in ids:
        w = merged.get("worth:" + pid)
        r = merged.get("irrelevant:" + pid)
        if w and r and w.get("v") and r.get("v"):
            if w["t"] > r["t"]:
                merged["irrelevant:" + pid] = {"v": 0, "t": w["t"]}
            else:
                merged["worth:" + pid] = {"v": 0, "t": max(w["t"], r["t"])}
    return merged


# ---------------------------------------------------------------- 全文标注合并
def _clean_note(n):
    if not isinstance(n, dict):
        return None
    nid = str(n.get("id") or "").strip()
    pid = str(n.get("pmid") or "").strip()
    if not nid or not pid:
        return None
    try:
        ts = int(n.get("ts") or 0)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    try:
        start = max(0, min(int(n.get("start") or 0), MAX_TEXT))
        end = max(start, min(int(n.get("end") or 0), MAX_TEXT))
    except (TypeError, ValueError):
        start, end = 0, 0
    return {"id": nid, "pmid": pid, "ts": ts, "start": start, "end": end,
            "quote": str(n.get("quote") or "")[:2000],
            "note": str(n.get("note") or "")[:4000],
            "deleted": bool(n.get("deleted"))}


def _merge_notes(*lists):
    out = {}
    for lst in lists:
        if isinstance(lst, dict):
            lst = list(lst.values())
        if not isinstance(lst, list):
            continue
        for raw in lst:
            n = _clean_note(raw)
            if not n:
                continue
            old = out.get(n["id"])
            if old and int(old.get("ts") or 0) >= n["ts"]:
                continue
            out[n["id"]] = n
    return sorted(out.values(), key=lambda x: (x.get("start") or 0, x.get("ts") or 0))


def _notes_sig(notes):
    return sorted((n.get("id"), n.get("pmid"), int(n.get("ts") or 0), int(n.get("start") or 0),
                   int(n.get("end") or 0), n.get("quote") or "", n.get("note") or "",
                   bool(n.get("deleted"))) for n in (notes or []) if isinstance(n, dict))


# ---------------------------------------------------------------- 本机服务 / 文件读写
class _LocalSvc:
    def __init__(self):
        self.alive = False
        self.token = ""
        try:
            r = requests.get(SERVICE_URL + "/api/ping", timeout=1.5)
            self.alive = r.status_code == 200 and (r.json() or {}).get("app") == "litassistant-digest"
        except Exception:
            self.alive = False
        if self.alive:
            try:
                t = TOKEN_FILE.read_text(encoding="utf-8").strip()
            except OSError:
                t = ""
            if not t:
                try:
                    t = (requests.get(SERVICE_URL + "/api/token", timeout=2).json() or {}).get("token", "")
                except Exception:
                    t = ""
            self.token = t
            if not t:
                self.alive = False

    def headers(self):
        return {"X-Lit-Token": self.token}


def _local_marks_get(svc):
    if svc.alive:
        try:
            r = requests.get(SERVICE_URL + "/api/marks", headers=svc.headers(), timeout=8)
            if r.ok:
                d = r.json() or {}
                return _clean_keys_map(d.get("keys") or {})
        except Exception:
            pass
    d = _read_json(MARKS_FILE, {})
    return _clean_keys_map(d.get("keys") if isinstance(d, dict) else {})


def _local_marks_apply(svc, keys):
    if svc.alive:
        try:
            r = requests.post(SERVICE_URL + "/api/marks", headers=svc.headers(),
                              json={"keys": keys}, timeout=10)
            if r.ok:
                d = r.json() or {}
                if isinstance(d.get("keys"), dict):
                    return _clean_keys_map(d["keys"])
        except Exception:
            pass
    st = _read_json(MARKS_FILE, {})
    if not isinstance(st, dict):
        st = {}
    cur = _clean_keys_map(st.get("keys") or {})
    merged = _merge_keys(cur, keys)
    changed = {k: v for k, v in merged.items() if cur.get(k) != v}
    if changed or not MARKS_FILE.is_file():
        rev = int(st.get("rev") or 0) + (1 if changed else 0)
        changes = st.get("changes") if isinstance(st.get("changes"), list) else []
        for k, v in changed.items():
            changes.append({"r": rev, "k": k, "v": v["v"], "t": v["t"]})
        _atomic_write_json(MARKS_FILE, {"rev": rev, "updated_at": _now(), "keys": merged,
                                        "changes": changes[-MARKS_CHANGES_MAX:]})
    return merged


def _local_reading_get(svc):
    if svc.alive:
        try:
            r = requests.get(SERVICE_URL + "/api/reading", headers=svc.headers(), timeout=8)
            if r.ok:
                d = r.json() or {}
                return d.get("notes") or []
        except Exception:
            pass
    d = _read_json(READING_FILE, {})
    items = d.get("items") if isinstance(d, dict) else None
    if isinstance(items, dict):
        return list(items.values())
    return []


def _local_reading_apply(svc, notes):
    if svc.alive:
        try:
            r = requests.post(SERVICE_URL + "/api/reading", headers=svc.headers(),
                              json={"notes": notes}, timeout=12)
            if r.ok:
                return _local_reading_get(svc)
        except Exception:
            pass
    st = _read_json(READING_FILE, {})
    if not isinstance(st, dict):
        st = {}
    items = st.get("items") if isinstance(st.get("items"), dict) else {}
    cur = [n for n in (_clean_note(x) for x in items.values()) if n]
    merged = _merge_notes(cur, notes)
    if _notes_sig(merged) != _notes_sig(cur):
        new_items = {n["id"]: n for n in merged}
        _atomic_write_json(READING_FILE, {"rev": int(st.get("rev") or 0) + 1, "updated_at": _now(),
                                          "items": new_items})
    return merged


# ---------------------------------------------------------------- 云端设备状态
def _read_cloud_devices(cloud):
    marks_maps = []
    note_lists = []
    devdir = Path(cloud) / "devices"
    if not devdir.is_dir():
        return marks_maps, note_lists
    try:
        entries = sorted(p for p in devdir.iterdir() if p.is_dir())
    except OSError:
        return marks_maps, note_lists
    for d in entries:
        mp = d / "marks.json"
        if mp.is_file():
            j = _read_json(mp, {})
            if isinstance(j, dict):
                marks_maps.append(_clean_keys_map(j.get("keys") if isinstance(j.get("keys"), dict) else j))
        rp = d / "reading.json"
        if rp.is_file():
            j = _read_json(rp, {})
            if isinstance(j, dict):
                if isinstance(j.get("notes"), list):
                    note_lists.append(j["notes"])
                elif isinstance(j.get("items"), dict):
                    note_lists.append(list(j["items"].values()))
            elif isinstance(j, list):
                note_lists.append(j)
    return marks_maps, note_lists


def _write_device_state(path, core):
    """只在内容变化时写自己的设备文件，避免每轮都触发网盘上传。"""
    old = _read_json(path, {})
    if isinstance(old, dict):
        if "keys" in core and old.get("keys") == core.get("keys"):
            return False
        if "notes" in core and old.get("notes") == core.get("notes"):
            return False
    payload = dict(core)
    payload["updated_at"] = _now()
    _atomic_write_json(path, payload)
    return True


# ---------------------------------------------------------------- 快照（主电脑 → 笔记本）
def _allowed_rel(rel):
    if not isinstance(rel, str) or not rel:
        return False
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or ":" in rel or ".." in rel.split("/"):
        return False
    if rel == "config.json":
        return True
    if rel.startswith("prompts/") or rel.startswith("reports/"):
        return True
    return rel in SNAPSHOT_DATA_FILES


def _collect_snapshot_sources():
    items = []
    cfg_path = BASE / "config.json"
    if cfg_path.is_file():
        items.append(("config.json", cfg_path, False))
    pdir = BASE / "prompts"
    if pdir.is_dir():
        for p in sorted(pdir.rglob("*")):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() not in (".tmp", ".part"):
                items.append((p.relative_to(BASE).as_posix(), p, False))
    rdir = BASE / "reports"
    if rdir.is_dir():
        for p in sorted(rdir.iterdir()):
            if p.is_file() and not p.name.startswith((".", "~")) and not p.name.lower().endswith(
                    (".tmp", ".part", ".bak")):
                items.append((p.relative_to(BASE).as_posix(), p, False))
    for rel in SNAPSHOT_DATA_FILES:
        p = BASE / rel
        if p.is_file():
            items.append((rel, p, rel.endswith("lit.db")))
    return items


def _sqlite_backup(dst_path):
    src = sqlite3.connect(str(DB_PATH), timeout=15)
    try:
        dst = sqlite3.connect(str(dst_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _latest_digest_name():
    rdir = BASE / "reports"
    try:
        files = sorted(rdir.glob("digest_*.html"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    except OSError:
        return ""
    return files[0].name if files else ""


def push_snapshot(cloud, cfg):
    cloud = Path(cloud)
    snap = cloud / "snapshot"
    snap.mkdir(parents=True, exist_ok=True)
    old = _read_json(cloud / MANIFEST_NAME, {})
    if not isinstance(old, dict):
        old = {}
    old_files = old.get("files") if isinstance(old.get("files"), dict) else {}
    files_meta = {}
    changed = []
    for rel, src, need_backup in _collect_snapshot_sources():
        use = src
        if need_backup:
            tmpdb = DATA / ".cloud_db.tmp"
            try:
                _sqlite_backup(tmpdb)
                use = tmpdb
            except Exception as e:
                _log("快照备份 lit.db 失败：%s" % e)
                continue
        try:
            lh = _sha1_path(use)
            size = use.stat().st_size
            dst = snap / Path(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            cloud_hash = ""
            if dst.is_file():
                try:
                    cloud_hash = _sha1_path(dst)
                except OSError:
                    cloud_hash = ""
            if cloud_hash != lh:
                tmp = dst.with_name(dst.name + ".part")
                shutil.copyfile(use, tmp)
                os.replace(tmp, dst)
                changed.append(rel)
            files_meta[rel] = {"sha1": lh, "size": size}
        except Exception as e:
            _log("快照写入失败 %s：%s" % (rel, e))
        finally:
            if need_backup:
                try:
                    use.unlink()
                except OSError:
                    pass
    manifest = {
        "format": 1,
        "master_host": socket.gethostname(),
        "master_device": current_device(cfg),
        "files": files_meta,
        "digest": _latest_digest_name(),
    }
    if str(cfg.get("remote_ollama") or "").strip():
        manifest["remote_ollama"] = str(cfg["remote_ollama"]).strip().rstrip("/")

    def core(m):
        return {k: v for k, v in m.items() if k != "updated_at"}

    old_core = core(old) if isinstance(old, dict) else {}
    wrote = False
    if old_core != core(manifest):
        manifest["updated_at"] = _now()
        _atomic_write_json(cloud / MANIFEST_NAME, manifest)
        wrote = True
    return {"changed": changed, "manifest_written": wrote, "digest": manifest["digest"],
            "files": len(files_meta)}


def pull_snapshot(cloud):
    cloud = Path(cloud)
    mpath = cloud / MANIFEST_NAME
    if not mpath.is_file():
        return {"ok": False, "error": "云端清单不存在（请先在主电脑执行一次同步）", "applied": []}
    manifest = _read_json(mpath, None)
    if not isinstance(manifest, dict):
        return {"ok": False, "error": "云端清单损坏", "applied": []}
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    applied = []
    skipped = []
    errors = []
    for rel, meta in files.items():
        if not _allowed_rel(rel) or not isinstance(meta, dict):
            continue
        sha = str(meta.get("sha1") or "")
        src = cloud / "snapshot" / Path(rel)
        if not src.is_file():
            skipped.append({"rel": rel, "why": "云端文件缺失"})
            continue
        try:
            if sha and _sha1_path(src) != sha:
                skipped.append({"rel": rel, "why": "云端文件尚未同步完成"})
                continue
            local = BASE / Path(rel)
            if local.is_file() and sha and _sha1_path(local) == sha:
                continue
            if local.is_file():
                bak = BACKUP_DIR / "last" / Path(rel)
                try:
                    bak.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(local, bak)
                except OSError:
                    pass
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_name(local.name + ".cloudtmp")
            shutil.copyfile(src, tmp)
            if sha and _sha1_path(tmp) != sha:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                skipped.append({"rel": rel, "why": "复制校验失败"})
                continue
            last_err = None
            for _ in range(12):
                try:
                    os.replace(tmp, local)
                    last_err = None
                    break
                except OSError as e:
                    last_err = e
                    time.sleep(0.25)
            if last_err is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                errors.append({"rel": rel, "why": "替换失败：%s" % last_err})
                continue
            applied.append(rel)
            if rel == "data/lit.db":
                for suf in ("-wal", "-shm"):
                    p = local.with_name(local.name + suf)
                    try:
                        if p.exists() and p.stat().st_size == 0:
                            p.unlink()
                    except OSError:
                        pass
        except Exception as e:
            errors.append({"rel": rel, "why": str(e)[:160]})
    # 主机在清单里声明了远程 Ollama 地址时，笔记本自动写入 data/machine.json 覆盖本机 Ollama 地址
    room = str(manifest.get("remote_ollama") or "").strip().rstrip("/")
    if room:
        try:
            mp = DATA / "machine.json"
            cur = _read_json(mp, {})
            if not isinstance(cur, dict):
                cur = {}
            if (not str(cur.get("ollama_host") or "").strip() or cur.get("ollama_auto") is True) \
                    and str(cur.get("ollama_host") or "").strip() != room:
                cur["ollama_host"] = room
                cur["ollama_auto"] = True
                _atomic_write_json(mp, cur)
                applied.append("data/machine.json")
        except Exception as e:
            errors.append({"rel": "data/machine.json", "why": str(e)[:160]})
    return {"ok": not errors, "applied": applied, "skipped": skipped, "errors": errors,
            "digest": manifest.get("digest") or "", "master_host": manifest.get("master_host") or ""}


# ---------------------------------------------------------------- 一次同步
def sync_once(trigger="auto"):
    global _thread_lock
    if not _thread_lock.acquire(blocking=False):
        return {"ok": False, "busy": True, "error": "同步正在进行中"}
    try:
        if not _acquire_lock():
            return {"ok": False, "busy": True, "error": "另一个进程正在同步"}
        cfg = load_sync_config()
        if cfg.get("enabled") is False:
            res = {"ok": False, "enabled": False, "error": "云同步已关闭", "at": _now(), "trigger": trigger}
            return res
        cloud = find_cloud_dir()
        if cloud is None:
            res = {"ok": False, "configured": False,
                   "error": "未找到云同步目录（请在 data\\cloud_sync.json 配置 cloud_dir，或确认网盘已同步 ShiweiSync 文件夹）",
                   "at": _now(), "trigger": trigger}
            _write_status(res)
            return res
        role = current_role(cloud, cfg)
        if role == "master":
            try:
                cloud.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                res = {"ok": False, "error": "无法创建云端目录：%s" % e, "at": _now(), "trigger": trigger}
                _write_status(res)
                return res
        elif not cloud.is_dir():
            res = {"ok": False, "error": "云端目录不存在：%s" % cloud, "at": _now(), "trigger": trigger}
            _write_status(res)
            return res

        device = current_device(cfg)
        svc = _LocalSvc()

        # 1) 标记 / 评分：本机 + 所有云端设备按时间戳合并
        cloud_marks, cloud_notes = _read_cloud_devices(cloud)
        local_marks = _local_marks_get(svc)
        merged_marks = _merge_keys(local_marks, *cloud_marks)
        if merged_marks != local_marks:
            final_marks = _merge_keys(_local_marks_apply(svc, merged_marks), merged_marks)
        else:
            final_marks = local_marks

        # 2) 全文标注：本机 + 云端所有设备按 ts 合并
        local_notes = _local_reading_get(svc)
        merged_notes = _merge_notes(local_notes, *cloud_notes)
        if _notes_sig(merged_notes) != _notes_sig(local_notes):
            final_notes = _merge_notes(_local_reading_apply(svc, merged_notes), merged_notes)
        else:
            final_notes = merged_notes

        ddir = cloud / "devices" / device
        uploaded_marks = _write_device_state(ddir / "marks.json", {"keys": final_marks})
        uploaded_notes = _write_device_state(ddir / "reading.json", {"notes": final_notes})

        # 3) 快照：主电脑推送，笔记本拉取
        if role == "master":
            snap_res = push_snapshot(cloud, cfg)
        else:
            snap_res = pull_snapshot(cloud)

        res = {
            "ok": bool(snap_res.get("ok", True)),
            "role": role,
            "device": device,
            "cloud_dir": str(cloud),
            "at": _now(),
            "trigger": trigger,
            "marks": {"local": len(local_marks), "merged": len(final_marks), "uploaded": uploaded_marks},
            "reading": {"local": len(local_notes), "merged": len(final_notes), "uploaded": uploaded_notes},
            "snapshot": snap_res,
        }
        if not res["ok"] and snap_res.get("error"):
            res["error"] = snap_res["error"]
        _write_status(res)
        summary = "trigger=%s role=%s snap_changed=%s applied=%s marks_up=%s notes_up=%s" % (
            trigger, role,
            len(snap_res.get("changed") or []) if role == "master" else len(snap_res.get("applied") or []),
            len(snap_res.get("applied") or []) if role != "master" else len(snap_res.get("changed") or []),
            uploaded_marks, uploaded_notes)
        if trigger != "auto" or (role == "master" and snap_res.get("changed")) or \
                (role != "master" and snap_res.get("applied")) or uploaded_marks or uploaded_notes or not res["ok"]:
            _log(summary + ("" if res["ok"] else " error=%s" % res.get("error", "")))
        return res
    except Exception as e:
        res = {"ok": False, "error": str(e), "at": _now(), "trigger": trigger}
        _log("同步异常：%s" % traceback.format_exc())
        _write_status(res)
        return res
    finally:
        _release_lock()
        try:
            _thread_lock.release()
        except RuntimeError:
            pass


def startup_sync():
    """桌面程序启动时调用（早于本地服务与窗口）：配置了/发现了云目录才同步。"""
    try:
        if find_cloud_dir() is None:
            return {"ok": False, "configured": False}
        return sync_once(trigger="startup")
    except Exception:
        return {"ok": False}


def service_loop():
    """8766 服务后台线程：按 interval 周期同步（含云盘上其他设备的标记/标注与主机新简报）。"""
    time.sleep(2.5)
    while True:
        try:
            if find_cloud_dir() is not None:
                cfg = load_sync_config()
                if cfg.get("enabled") is not False:
                    sync_once(trigger="auto")
        except Exception:
            _log("后台同步异常：%s" % traceback.format_exc())
        try:
            iv = int(load_sync_config().get("interval") or 30)
        except (TypeError, ValueError):
            iv = 30
        time.sleep(max(15, min(3600, iv)))


def api_status():
    cloud = find_cloud_dir()
    cfg = load_sync_config()
    last = _read_json(STATUS_FILE, {})
    role = current_role(cloud, cfg) if cloud else ("master" if cfg.get("role") == "master" else None)
    return {
        "ok": True,
        "configured": cloud is not None,
        "enabled": cfg.get("enabled") is not False,
        "cloud_dir": str(cloud) if cloud else (cfg.get("cloud_dir") or ""),
        "role": role,
        "mirror": role == "mirror",
        "remote_ollama": str(cfg.get("remote_ollama") or ""),
        "device": current_device(cfg),
        "interval": cfg.get("interval") or 30,
        "last": last if isinstance(last, dict) else {},
    }


# ---------------------------------------------------------------- CLI
def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="cloud_sync.py", description="LitAssistant 云同步（坚果云/华为云盘/OneDrive 等）")
    sub = ap.add_subparsers(dest="cmd")
    p_init = sub.add_parser("init", help="写入本机云同步配置")
    p_init.add_argument("--cloud-dir", required=True, help="网盘同步目录中的 LitAssistantSync 路径")
    p_init.add_argument("--role", choices=["master", "mirror"], default=None)
    p_init.add_argument("--device", default=None)
    p_init.add_argument("--interval", type=int, default=30)
    p_init.add_argument("--remote-ollama", default=None,
                        help="写进云端清单的远程 Ollama 地址（如 http://192.168.1.10:11434），笔记本会自动改用它")
    p_init.add_argument("--disable", action="store_true")
    sub.add_parser("sync", help="立即执行一次同步")
    sub.add_parser("status", help="查看配置与最近一次同步结果")
    sub.add_parser("loop", help="前台循环同步（调试用）")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        exist = load_sync_config()
        cfg = {"enabled": not args.disable,
               "cloud_dir": str(Path(args.cloud_dir).expanduser()),
               "interval": max(15, min(3600, int(args.interval or 30))),
               "device": args.device or exist.get("device") or _clean_device_name(socket.gethostname()),
               "role": args.role or exist.get("role") or "master"}
        room = args.remote_ollama if args.remote_ollama is not None else exist.get("remote_ollama")
        if str(room or "").strip():
            cfg["remote_ollama"] = str(room).strip().rstrip("/")
        DATA.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(CONFIG_FILE, cfg)
        print("已写入 %s" % CONFIG_FILE)
        print(json.dumps(cfg, ensure_ascii=False, indent=1))
        if cfg["enabled"]:
            res = sync_once(trigger="init")
            print(json.dumps(res, ensure_ascii=False, indent=1))
            return 0 if res.get("ok") else 1
        return 0
    if args.cmd == "sync":
        res = sync_once(trigger="manual")
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res.get("ok") else 1
    if args.cmd == "status":
        cloud = find_cloud_dir()
        cfg = load_sync_config()
        print(json.dumps({"config_file": str(CONFIG_FILE), "config": cfg,
                          "cloud_dir": str(cloud) if cloud else None,
                          "role": current_role(cloud, cfg) if cloud else None,
                          "device": current_device(cfg),
                          "last": _read_json(STATUS_FILE, {})}, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "loop":
        print("云同步循环启动（Ctrl+C 停止）")
        try:
            while True:
                print(json.dumps(sync_once(trigger="loop"), ensure_ascii=False))
                time.sleep(max(15, int(load_sync_config().get("interval") or 30)))
        except KeyboardInterrupt:
            return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(cli())
