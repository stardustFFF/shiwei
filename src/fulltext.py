"""界面内全文阅读：服务端代理抓取出版商页面正文 + 阅读标注的本地持久化。

设计约束：
- 代理 URL 只由本地 lit.db 中的 PMID/DOI 推导，不接受客户端传入的任意 URL（避免 SSRF）。
- 出版商常以 X-Frame-Options / CSP 禁止 iframe，因此这里抓 HTML 后提取正文，交给前端渲染，
  而不是在页面里嵌 iframe；抓不到（付费墙 / 反爬 / 登录）时明确返回错误与原文链接。
- 提取结果缓存 7 天；失败缓存 1 小时。data/fulltext_cache/<pmid>.json
- 标注存 data/reading.json，按标注 id + 毫秒时间戳 LWW 合并，供电脑 / 手机共用。
"""
import json
import os
import re
import threading
import time
import urllib.parse

import requests
from lxml import etree as lxml_etree
from lxml import html as lhtml

from common import BASE, DATA, ensure_db

CACHE_DIR = DATA / "fulltext_cache"
READING_FILE = DATA / "reading.json"
CACHE_TTL = 7 * 24 * 3600
ERROR_TTL = 3600
MAX_TEXT = 120000
MAX_NOTES = 3000
MAX_BODY = 512 * 1024

_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
_cache_lock = threading.Lock()
_reading_lock = threading.Lock()

_BLOCK_PAT = re.compile(
    r"access denied|forbidden|captcha|just a moment|are you a robot|verify you are human|"
    r"enable javascript|log in to (?:view|read|continue)|sign in to (?:view|read|continue)|"
    r"subscription (?:required|access)|subscribe to (?:read|continue)|paywall|"
    r"请登录|需要订阅|访问控制|人机验证", re.I)


def article_meta(pmid):
    """从本地库取标题/期刊，供独立阅读页显示。"""
    pid = str(pmid or "").strip()
    if not pid.isdigit():
        return {"title": "", "journal": ""}
    try:
        row = ensure_db().execute("SELECT title, journal FROM articles WHERE pmid=?", (pid,)).fetchone()
    except Exception:
        row = None
    return {"title": str(row[0] or "") if row else "", "journal": str(row[1] or "") if row else ""}


def article_url(pmid):
    """从本地库推导原文 URL：DOI 优先，其次 PubMed。"""
    pid = str(pmid or "").strip()
    if not pid.isdigit():
        return ""
    try:
        con = ensure_db()
        row = con.execute("SELECT doi FROM articles WHERE pmid=?", (pid,)).fetchone()
    except Exception:
        row = None
    doi = str(row[0] if row else "").strip()
    if doi:
        return "https://doi.org/" + urllib.parse.quote(doi, safe="/")
    return "https://pubmed.ncbi.nlm.nih.gov/" + pid + "/"


def _cache_path(pmid):
    return CACHE_DIR / (str(pmid) + ".json")


def _read_cache(pmid):
    try:
        p = _cache_path(pmid)
        if not p.exists():
            return None
        obj = json.loads(p.read_text(encoding="utf-8"))
        age = time.time() - float(obj.get("fetched_at") or 0)
        ttl = ERROR_TTL if not obj.get("ok") else CACHE_TTL
        if age > ttl:
            return None
        return obj
    except Exception:
        return None


def _write_cache(pmid, obj):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        p = _cache_path(pmid)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _clean_text(text):
    text = text.replace("\xa0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    lines = [ln.strip() for ln in text.split("\n")]
    return "\n".join(lines).strip()


def extract_text(raw, base_url=""):
    """从 HTML 中挑正文容器并转成保留段落的纯文本。"""
    if not raw:
        return "", ""
    doc = lhtml.fromstring(raw)
    for bad in doc.xpath("//script|//style|//noscript|//nav|//header|//footer|//aside|//form|//svg|//iframe|//button"):
        parent = bad.getparent()
        if parent is not None:
            parent.remove(bad)
    title = ""
    for t in doc.xpath("//h1|//title"):
        title = " ".join(t.text_content().split())
        if title:
            break

    best, best_score = None, 0
    for node in doc.xpath("//article|//main|//section|//div|//*[@role='main']"):
        txt = node.text_content() or ""
        if len(txt) < 400:
            continue
        meta = ((node.get("class") or "") + " " + (node.get("id") or "")).lower()
        penalty = any(k in meta for k in (
            "nav", "menu", "header", "footer", "sidebar", "related", "recommend",
            "cookie", "breadcrumb", "meta", "comment", "advert", "promo", "modal"))
        score = min(len(txt), 60000) - (20000 if penalty else 0)
        if score > best_score:
            best, best_score = node, score
    if best is None:
        best = doc

    for el in best.xpath(".//p|.//h1|.//h2|.//h3|.//h4|.//h5|.//h6|.//li|.//br|.//div|.//section|.//figcaption"):
        if el.tag == "br":
            el.tail = "\n" + (el.tail or "")
        else:
            el.tail = "\n\n" + (el.tail or "")
    text = _clean_text(best.text_content() or "")
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n\n（正文过长，已截断；请到原文页面阅读全文）"
    return text, title


def _oa_fallback(pmid):
    """出版商抓不到时，自动查 Europe PMC 开放全文 XML（仍是服务端代理，不暴露任意 URL）。"""
    try:
        r = requests.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                         params={"query": "EXT_ID:%s AND SRC:MED" % pmid, "format": "json",
                                 "resultType": "core"}, timeout=(8, 15))
        if r.status_code != 200:
            return None
        results = ((r.json() or {}).get("resultList") or {}).get("result") or []
        if not results:
            return None
        pmcid = str(results[0].get("pmcid") or "").strip()
        if not pmcid.upper().startswith("PMC"):
            return None
        xml_url = "https://www.ebi.ac.uk/europepmc/webservices/rest/%s/fullTextXML" % pmcid
        x = requests.get(xml_url, headers={"User-Agent": _ua}, timeout=(8, 20))
        if x.status_code != 200:
            return None
        root = lxml_etree.fromstring(x.content)
        parts = []
        for node in root.iter():
            tag = str(node.tag).split("}")[-1].lower()
            if tag in ("title", "sec-title"):
                txt = " ".join(node.itertext()).strip()
                if txt:
                    parts.append("\n\n" + txt + "\n\n")
            elif tag in ("p", "list-item", "caption", "abstract"):
                txt = " ".join(node.itertext()).strip()
                if txt:
                    parts.append(txt + "\n\n")
        text = _clean_text("".join(parts))
        if len(text) < 400:
            return None
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + "\n\n（正文过长，已截断）"
        return {"ok": True, "pmid": pmid, "url": "https://europepmc.org/article/MED/" + pmid,
                "host": "europepmc.org", "source": "Europe PMC 开放全文",
                "title": "", "text": text, "cached": False, "partial": False,
                "fetched_at": int(time.time()), "status": 200, "error": ""}
    except Exception:  # noqa: BLE001
        return None


def _fetch_publisher(pid, url, host):
    out = {"ok": False, "pmid": pid, "url": url, "host": host, "title": "", "text": "",
           "cached": False, "fetched_at": int(time.time()), "status": None, "error": "",
           "source": "", "partial": False}
    try:
        r = requests.get(url, headers={
            "User-Agent": _ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
        }, timeout=(10, 25), allow_redirects=True)
        out["status"] = r.status_code
        out["url"] = r.url or url
        out["host"] = urllib.parse.urlsplit(out["url"]).netloc or host
        if r.status_code != 200:
            out["error"] = "出版商返回 HTTP %s，可能需要登录或订阅。" % r.status_code
            return out
        ctype = (r.headers.get("Content-Type") or "").lower()
        if "html" not in ctype and "xml" not in ctype:
            out["error"] = "原文不是网页（%s）。" % (ctype or "未知类型")
            return out
        if _BLOCK_PAT.search(r.text[:4000] or ""):
            out["error"] = "该站点拒绝自动访问或要求登录/订阅。"
            return out
        text, title = extract_text(r.content, out["url"])
        out["title"] = title
        out["source"] = host
        if len(text) < 400:
            out["error"] = "页面正文过短（可能为摘要页或需要登录）。"
            return out
        out["text"] = text
        low = text.lower()
        if len(text) < 4000 or ("abstract" in low and not any(
                k in low for k in ("methods", "results", "discussion", "introduction"))):
            out["partial"] = True   # 多为摘要页 / 预览：可用但不冒充全文
        out["ok"] = True
    except Exception as e:  # noqa: BLE001 网络/证书/超时
        out["error"] = "抓取原文失败：%s。" % str(e)[:160]
    return out


def fetch_article(pmid, refresh=False):
    """返回 {ok, pmid, url, host, title, text, source, cached, fetched_at, status, error}。"""
    pid = str(pmid or "").strip()
    if not pid.isdigit():
        return {"ok": False, "pmid": pid, "error": "PMID 无效"}
    url = article_url(pid)
    if not url:
        return {"ok": False, "pmid": pid, "error": "库中找不到这篇文献"}
    meta = article_meta(pid)
    if not refresh:
        hit = _read_cache(pid)
        if hit is not None:
            hit.setdefault("article_title", meta.get("title", ""))
            hit.setdefault("journal", meta.get("journal", ""))
            if "partial" not in hit:   # 兼容补丁前写入的缓存
                txt = (hit.get("text") or "").lower()
                hit["partial"] = len(txt) < 4000 or ("abstract" in txt and not any(
                    k in txt for k in ("methods", "results", "discussion", "introduction")))
            return dict(hit, cached=True)
    out = _fetch_publisher(pid, url, urllib.parse.urlsplit(url).netloc)
    out["article_title"] = meta.get("title", "")
    out["journal"] = meta.get("journal", "")
    if not out["ok"]:
        oa = _oa_fallback(pid)
        if oa and oa.get("ok"):
            out = oa
        else:
            out["error"] = (out.get("error") or "无法提取正文") +                 " 已尝试开放获取源，仍未找到可用全文；请在新标签页打开原文。"
    _write_cache(pid, out)
    return out


# ---------------------------------------------------------------- 阅读标注
def _read_notes():
    try:
        st = json.loads(READING_FILE.read_text(encoding="utf-8"))
        if not isinstance(st.get("items"), dict):
            st["items"] = {}
        return st
    except Exception:
        return {"rev": 0, "updated_at": "", "items": {}}


def _write_notes(st):
    READING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = READING_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, READING_FILE)


def _clean_note(n):
    if not isinstance(n, dict):
        return None
    nid = str(n.get("id") or "").strip()
    pid = str(n.get("pmid") or "").strip()
    if not nid or len(nid) > 80 or not pid.isdigit():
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
        return None
    return {"id": nid, "pmid": pid, "ts": ts, "start": start, "end": end,
            "quote": str(n.get("quote") or "")[:2000],
            "note": str(n.get("note") or "")[:4000],
            "deleted": bool(n.get("deleted"))}


def reading_get(pmid=None):
    with _reading_lock:
        st = _read_notes()
    items = [dict(v) for v in st["items"].values()
             if not pmid or v.get("pmid") == str(pmid)]
    items.sort(key=lambda x: (x.get("start") or 0, x.get("ts") or 0))
    return {"ok": True, "rev": int(st.get("rev") or 0),
            "updated_at": st.get("updated_at") or "", "notes": items}


def reading_merge(incoming):
    notes = incoming if isinstance(incoming, list) else []
    if len(notes) > MAX_NOTES:
        notes = notes[-MAX_NOTES:]
    with _reading_lock:
        st = _read_notes()
        changed = False
        for raw in notes:
            n = _clean_note(raw)
            if not n:
                continue
            old = st["items"].get(n["id"])
            if old and int(old.get("ts") or 0) >= n["ts"]:
                continue
            st["items"][n["id"]] = n
            changed = True
        if changed:
            if len(st["items"]) > MAX_NOTES:
                keep = sorted(st["items"].values(), key=lambda x: x.get("ts") or 0)[-MAX_NOTES:]
                st["items"] = {x["id"]: x for x in keep}
            st["rev"] = int(st.get("rev") or 0) + 1
            st["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            _write_notes(st)
        return {"ok": True, "rev": int(st.get("rev") or 0),
                "updated_at": st.get("updated_at") or ""}
