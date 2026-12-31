"""把文献简报中的条目推送到本机 Zotero 10+（官方本地 API：http://127.0.0.1:23119/api/）。

流程：
  1) 读取 Zotero Server ID（GET /api/ 响应头 Zotero-Server-ID）；
  2) 首次写入调用 POST /api/local/authorize 申请本地 API key —— Zotero 弹窗，用户点 Always Allow 后长期复用；
  3) 在 Zotero 文库中确保集合 LitAssistant / <课题> 或 LitAssistant / <课题>/<主题> 存在
     （保留 LitAssistant 根集合，按主题归档，不再按期号分集合；期号写入 extra）；
  4) 按 DOI / PMID 查重后创建 journalArticle（标题、作者、期刊、日期、DOI、ISSN、摘要、PMID、标签、
     AI 一句话），并把 PMID → itemKey 记入 data/zotero_map.json。

主题来源：优先取 push(pmids, section=...) 的显式参数，否则取 config.json 中该课题的 zotero_section；
两者皆空时直接归入 LitAssistant / <课题> 二级集合。来源标签仍写 LitAssistant，便于筛选。

所有写入串行执行（全局锁），避免并发触发多次授权弹窗。
"""
import json
import re
import sqlite3
import threading
import time
import traceback

import requests

from common import BASE, DATA, DB_PATH, load_config, load_people

ZOT_BASE = "http://127.0.0.1:23119"
AUTH_FILE = DATA / "zotero_auth.json"
MAP_FILE = DATA / "zotero_map.json"
LOGS = BASE / "logs"
ROOT_COLLECTION = "拾微"
SOURCE_TAG = "拾微"
APP_NAME = "拾微 文献简报"
MAX_PUSH = 200

_lock = threading.Lock()


class ZoteroDown(Exception):
    pass


class ZoteroAuthError(Exception):
    pass


class ZoteroWriteError(Exception):
    pass


# ---------------- 文件读写 ----------------
def _atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _load_auth():
    d = _read_json(AUTH_FILE, {})
    return d if isinstance(d, dict) else {}


def _load_map():
    d = _read_json(MAP_FILE, {})
    if not isinstance(d, dict):
        d = {}
    if not isinstance(d.get("items"), dict):
        d["items"] = {}
    if not isinstance(d.get("collections"), dict):
        d["collections"] = {}
    return d


def _log(msg):
    try:
        LOGS.mkdir(exist_ok=True)
        with open(LOGS / "zotero.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


# ---------------- Zotero 状态 ----------------
def _server_info(timeout=2.5):
    """返回 None（未运行）或 {running, local_api, version, server_id}。"""
    try:
        r = requests.get(ZOT_BASE + "/api/", timeout=timeout)
    except requests.RequestException:
        return None
    if r.status_code == 403:
        # 本地 API 未启用；connector 端口仍在监听
        return {"running": True, "local_api": False, "version": r.headers.get("X-Zotero-Version"), "server_id": None}
    if r.status_code != 200:
        return None
    return {
        "running": True,
        "local_api": True,
        "version": r.headers.get("X-Zotero-Version"),
        "server_id": r.headers.get("Zotero-Server-ID"),
    }


def status(pmids=None):
    out = {"running": False, "local_api": False, "authorized": False, "pushed": [],
           "collection_scheme": "拾微 / 课题 [/ 主题]",
           "root_collection": ROOT_COLLECTION}
    try:
        info = _server_info()
        if not info:
            return out
        out.update(info)
        auth = _load_auth()
        out["authorized"] = bool(
            auth.get("key") and auth.get("remember") and auth.get("server_id") == info.get("server_id")
        )
        m = _load_map()
        items = m.get("items") or {}
        out["pushed"] = [p for p in (pmids or []) if isinstance(items.get(p), dict) and items[p].get("itemKey")]
    except Exception as e:  # 状态查询永不抛错
        out["error"] = str(e)
    return out


# ---------------- 授权与写入 ----------------
def _authorize(server_id):
    """请求本地 API key；Zotero 会弹窗等待用户点击（Allow / Always Allow / Deny）。"""
    try:
        r = requests.post(
            ZOT_BASE + "/api/local/authorize",
            json={"appName": APP_NAME},
            headers={"Zotero-Server-ID": server_id},
            timeout=(3, 300),
        )
    except requests.RequestException as e:
        raise ZoteroDown(f"与 Zotero 通信失败：{e}")
    if r.status_code == 200:
        try:
            d = r.json()
        except ValueError:
            d = {}
        key = d.get("key")
        if not key:
            raise ZoteroAuthError("Zotero 授权响应异常（未返回 key）")
        remember = bool(d.get("remember"))
        _atomic_json(AUTH_FILE, {
            "server_id": server_id,
            "key": key,
            "remember": remember,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        })
        _log(f"authorized ok remember={remember}")
        return key
    if r.status_code == 403:
        try:
            denied = (r.json() or {}).get("denied")
        except ValueError:
            denied = None
        if denied:
            raise ZoteroAuthError("已拒绝授权：请点击“推送到 Zotero”重试，并在 Zotero 弹窗中选 Always Allow")
        raise ZoteroAuthError("Zotero 本地 API 未启用或拒绝写入：请在 Zotero 设置 → 高级 中勾选允许其他应用与 Zotero 通信")
    if r.status_code == 429:
        raise ZoteroAuthError("授权弹窗过于频繁，请约 1 分钟后重试")
    raise ZoteroAuthError(f"Zotero 授权失败（HTTP {r.status_code}）：{r.text[:120]}")


def _write(method, path, payload, server_id):
    """带本地 API key 的写请求；key 失效（401/403）时自动重新申请一次。"""
    auth = _load_auth()
    key = auth.get("key") if auth.get("server_id") == server_id else None
    last = None
    for _ in range(3):
        if not key:
            key = _authorize(server_id)
        try:
            r = requests.request(
                method, ZOT_BASE + path, json=payload, timeout=60,
                headers={"Zotero-API-Key": key, "Zotero-Server-ID": server_id, "Content-Type": "application/json"},
            )
        except requests.RequestException as e:
            raise ZoteroDown(f"与 Zotero 通信失败：{e}")
        if r.status_code in (401, 403):
            last = r
            key = None
            continue
        return r
    return last


# ---------------- 集合与查重 ----------------
def _collections_index():
    r = requests.get(ZOT_BASE + "/api/users/0/collections", timeout=20)
    r.raise_for_status()
    out = {}
    for c in r.json() or []:
        d = c.get("data") or {}
        name = (d.get("name") or "").strip()
        parent = d.get("parentCollection") or False
        if name and c.get("key"):
            out[(parent, name)] = c.get("key")
    return out


def _create_collection(name, parent_key):
    payload = {"name": name}
    if parent_key:
        payload["parentCollection"] = parent_key
    r = _write("POST", "/api/users/0/collections", [payload], _server_id())
    if r is None or r.status_code != 200:
        raise ZoteroWriteError(f"创建集合「{name}」失败：HTTP {getattr(r, 'status_code', '?')} {getattr(r, 'text', '')[:140]}")
    body = r.json() or {}
    key = (body.get("success") or {}).get("0")
    if not key:
        fail = (body.get("failed") or {}).get("0") or {}
        raise ZoteroWriteError(f"创建集合「{name}」失败：{fail.get('message') or fail or body}")
    return key


def _ensure_topic_collection(topic_label, section_label, cache):
    """确保 LitAssistant / <课题> [/ <主题>] 存在，返回 (collection_key, path)。"""
    x = cache["index"]
    root = x.get((False, ROOT_COLLECTION)) or cache.get("root")
    if not root:
        root = _create_collection(ROOT_COLLECTION, None)
        x[(False, ROOT_COLLECTION)] = root
        cache["root"] = root
    tk = x.get((root, topic_label)) or cache["topic"].get(topic_label)
    if not tk:
        tk = _create_collection(topic_label, root)
        x[(root, topic_label)] = tk
        cache["topic"][topic_label] = tk
    if not section_label:
        return tk, f"{ROOT_COLLECTION} / {topic_label}"
    sk = x.get((tk, section_label)) or cache["section"].get((topic_label, section_label))
    if not sk:
        sk = _create_collection(section_label, tk)
        x[(tk, section_label)] = sk
        cache["section"][(topic_label, section_label)] = sk
    return sk, f"{ROOT_COLLECTION} / {topic_label} / {section_label}"


_sid_ctx = {"sid": None}


def _server_id():
    return _sid_ctx.get("sid")


def _library_index():
    """扫描 Zotero 文库的期刊条目，返回 {"doi": {doi_lower: key}, "pmid": {pmid: key}, "keys": set()}。"""
    r = requests.get(ZOT_BASE + "/api/users/0/items/top?format=json&itemType=journalArticle", timeout=40)
    r.raise_for_status()
    out = {"doi": {}, "pmid": {}, "keys": set()}
    for it in r.json() or []:
        key = it.get("key")
        d = it.get("data") or {}
        if not key:
            continue
        out["keys"].add(key)
        doi = _norm_doi(d.get("DOI"))
        if doi and doi not in out["doi"]:
            out["doi"][doi] = key
        m = re.search(r"PMID:?\s*(\d{6,9})", d.get("extra") or "")
        if m and m.group(1) not in out["pmid"]:
            out["pmid"][m.group(1)] = key
    return out


def _item_exists(key):
    try:
        r = requests.get(f"{ZOT_BASE}/api/users/0/items/{key}", timeout=10)
        return r.status_code == 200
    except requests.RequestException:
        return False


# ---------------- 字段转换 ----------------
def _norm_doi(doi):
    if not doi:
        return ""
    s = str(doi).strip().lower()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s.strip()


_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def _norm_date(s):
    s = (s or "").strip()
    m = re.match(r"^(\d{4})\s+([A-Z][a-z]{2})\s+(\d{1,2})$", s)
    if m and m.group(2) in _MONTHS:
        return f"{m.group(1)}-{_MONTHS[m.group(2)]:02d}-{int(m.group(3)):02d}"
    m = re.match(r"^(\d{4})\s+([A-Z][a-z]{2})$", s)
    if m and m.group(2) in _MONTHS:
        return f"{m.group(1)}-{_MONTHS[m.group(2)]:02d}"
    return s


def _creators(authors_json):
    authors, _ = load_people(authors_json, None)
    out = []
    for a in authors:
        nm = (a.get("name") or "").strip()
        if not nm:
            continue
        parts = nm.split()
        # PubMed 形式：“Last FM” / “van der Berg JA” → lastName + firstName
        if len(parts) >= 2 and re.fullmatch(r"[A-Z]{1,4}", parts[-1]):
            out.append({
                "creatorType": "author",
                "lastName": " ".join(parts[:-1]),
                "firstName": " ".join(list(parts[-1])),
            })
        else:
            # 集体作者或无法拆分时用单字段姓名
            out.append({"creatorType": "author", "name": nm})
    return out


def _build_item(row, topic_label, collection_key):
    pm = row["pmid"]
    doi = (row["doi"] or "").strip()
    title = (row["title"] or "").strip().rstrip(".")
    tier = row["tier"] or ""
    rel = row["relevance"]
    try:
        sj = json.loads(row["summary_json"]) if row["summary_json"] else {}
    except (TypeError, ValueError):
        sj = {}
    extra_lines = [f"PMID: {pm}"]
    try:
        if row["fetched_at"]:
            extra_lines.append(f"LitAssistant 期号: {str(row['fetched_at'])[:10]}")
    except Exception:
        pass
    extra_lines.append("LitAssistant 分组: " + ("主要解读" if tier == "main" else "补充阅读"))
    if rel is not None:
        extra_lines.append(f"AI 相关性: {rel:g}/5")
    if sj.get("one_liner"):
        extra_lines.append("AI 一句话: " + str(sj["one_liner"]))
    if sj.get("relevance_reason"):
        extra_lines.append("AI 相关性理由: " + str(sj["relevance_reason"]))
    tags = [{"tag": SOURCE_TAG}, {"tag": topic_label or "未分类"},
            {"tag": "主要解读" if tier == "main" else "补充阅读"}]
    data = {
        "itemType": "journalArticle",
        "title": title,
        "creators": _creators(row["authors_json"]),
        "publicationTitle": row["journal"] or "",
        "date": _norm_date(row["pub_date"]),
        "url": ("https://doi.org/" + doi) if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pm}/",
        "extra": "\n".join(extra_lines),
        "tags": tags,
        "collections": [collection_key],
    }
    if doi:
        data["DOI"] = doi
    issn = (row["issn"] or "").strip()
    if issn:
        data["ISSN"] = issn
    if row["abstract"]:
        data["abstractNote"] = row["abstract"]
    return data


# ---------------- 数据读取 ----------------
def _load_articles(pmids):
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        marks = ",".join("?" for _ in pmids)
        rows = con.execute(
            "SELECT pmid,doi,title,abstract,journal,issn,pub_date,authors_json,topic,tier,"
            f"summary_json,relevance,fetched_at FROM articles WHERE pmid IN ({marks})",
            pmids,
        ).fetchall()
        return {r["pmid"]: r for r in rows}
    finally:
        con.close()


def _topic_labels():
    try:
        cfg = load_config()
        return {t["name"]: (t.get("label") or t.get("section_tag") or t["name"]) for t in cfg.get("topics", [])}
    except Exception:
        return {}


def _topic_sections():
    """config.json 中每个课题可选的 zotero_section，作为默认二级主题集合名。"""
    try:
        cfg = load_config()
        return {t["name"]: str(t.get("zotero_section") or "").strip()
                for t in cfg.get("topics", []) if t.get("name")}
    except Exception:
        return {}


# ---------------- 主入口 ----------------
def push(pmids, section=None):
    """把指定 PMID 推送到 Zotero；section 可显式指定二级主题集合名。
    返回 {ok, results:[...], summary:{...}} 或 {ok:False, code, error}。"""
    if not isinstance(pmids, (list, tuple)):
        return {"ok": False, "error": "pmids 需为数组"}
    clean = []
    for p in pmids:
        s = str(p).strip()
        if re.fullmatch(r"\d{1,20}", s) and s not in clean:
            clean.append(s)
    if not clean:
        return {"ok": False, "error": "未指定要推送的文献（PMID 为空）"}
    if len(clean) > MAX_PUSH:
        return {"ok": False, "error": f"单次最多推送 {MAX_PUSH} 篇"}

    if not _lock.acquire(timeout=10):
        return {"ok": False, "error": "已有推送任务在进行中，请稍候再试"}
    try:
        info = _server_info()
        if not info or not info.get("running"):
            return {"ok": False, "code": "zotero_down",
                    "error": "未检测到 Zotero：请先打开 Zotero 桌面端（127.0.0.1:23119 无响应）"}
        if not info.get("local_api"):
            return {"ok": False, "code": "local_api_off",
                    "error": "Zotero 本地 API 未启用：请在 Zotero 设置 → 高级 中勾选“允许其他应用程序与本机 Zotero 通信”"}
        sid = info.get("server_id")
        if not sid:
            return {"ok": False, "error": "未能读取 Zotero Server ID（请更新 Zotero 10+）"}
        _sid_ctx["sid"] = sid

        arts = _load_articles(clean)
        labels = _topic_labels()
        sections = _topic_sections()
        zmap = _load_map()
        items_map = zmap["items"]
        lib = _library_index()
        cache = {"index": _collections_index(), "root": None, "topic": {}, "section": {}}
        explicit_section = str(section or "").strip()

        results = []
        for pm in clean:
            row = arts.get(pm)
            if row is None:
                results.append({"pmid": pm, "status": "failed", "error": "数据库中没有该 PMID"})
                continue
            topic_label = labels.get(row["topic"], row["topic"] or "未分类")
            try:
                old = items_map.get(pm)
                if isinstance(old, dict) and old.get("itemKey"):
                    if _item_exists(old["itemKey"]):
                        results.append({"pmid": pm, "status": "duplicate", "itemKey": old["itemKey"],
                                        "collection": old.get("collection"),
                                        "message": "已在 Zotero 文献库中，跳过重复推送"})
                        continue
                    items_map.pop(pm, None)

                doi = _norm_doi(row["doi"])
                hit = (lib["doi"].get(doi) if doi else None) or lib["pmid"].get(pm)
                if hit:
                    items_map[pm] = {"itemKey": hit, "title": row["title"], "topic": topic_label,
                                     "pushed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "via": "dedupe"}
                    _atomic_json(MAP_FILE, zmap)
                    results.append({"pmid": pm, "status": "duplicate", "itemKey": hit,
                                    "message": "Zotero 文库已有同一篇文献（DOI/PMID 匹配），未重复创建"})
                    continue

                sec_label = explicit_section or sections.get(row["topic"], "")
                collection_key, path = _ensure_topic_collection(topic_label, sec_label, cache)
                item = _build_item(row, topic_label, collection_key)
                r = _write("POST", "/api/users/0/items", [item], sid)
                if r is None:
                    raise ZoteroWriteError("Zotero 无响应")
                if r.status_code != 200:
                    raise ZoteroWriteError(f"HTTP {r.status_code}：{r.text[:160]}")
                body = r.json() or {}
                key = (body.get("success") or {}).get("0")
                if not key:
                    fail = (body.get("failed") or {}).get("0") or {}
                    raise ZoteroWriteError(str(fail.get("message") or fail or "Zotero 未返回条目 key"))
                items_map[pm] = {"itemKey": key, "title": row["title"], "topic": topic_label,
                                 "collection": collection_key, "collection_path": path,
                                 "pushed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
                zmap["server_id"] = sid
                _atomic_json(MAP_FILE, zmap)
                _log(f"created pmid={pm} itemKey={key} collection={path}")
                results.append({"pmid": pm, "status": "created", "itemKey": key,
                                "collection": collection_key, "collection_path": path,
                                "message": f"已推送到 Zotero：{path}"})
            except ZoteroAuthError:
                raise
            except ZoteroDown:
                raise
            except Exception as e:
                _log(f"failed pmid={pm}: {e}\n{traceback.format_exc(limit=3)}")
                results.append({"pmid": pm, "status": "failed", "error": str(e)[:200]})

        zmap["server_id"] = sid
        _atomic_json(MAP_FILE, zmap)
        summary = {"created": sum(1 for x in results if x["status"] == "created"),
                   "duplicate": sum(1 for x in results if x["status"] == "duplicate"),
                   "failed": sum(1 for x in results if x["status"] == "failed")}
        return {"ok": True, "results": results, "summary": summary}
    except ZoteroAuthError as e:
        _log(f"auth error: {e}")
        return {"ok": False, "code": "auth", "error": str(e)}
    except ZoteroDown as e:
        _log(f"zotero down: {e}")
        return {"ok": False, "code": "zotero_down", "error": str(e)}
    except Exception as e:
        _log(f"push error: {e}\n{traceback.format_exc(limit=4)}")
        return {"ok": False, "error": f"推送失败：{e}"}
    finally:
        _sid_ctx["sid"] = None
        _lock.release()


if __name__ == "__main__":
    import sys
    print(json.dumps(status(sys.argv[1:]), ensure_ascii=False, indent=1))
    if len(sys.argv) > 1 and "--push" in sys.argv:
        ids = [a for a in sys.argv[1:] if a.isdigit()]
        print(json.dumps(push(ids), ensure_ascii=False, indent=1))
