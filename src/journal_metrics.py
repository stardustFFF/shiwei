"""期刊指标查询：向 journalcompass.com（期刊罗盘，引用 LetPub/Clarivate 数据）按 ISSN 查
影响因子、JCR 分区、中科院分区（2025 升级版大类/小类、Top 期刊），结果缓存到 data/journal_metrics.csv。

缓存是纯文本 CSV，可直接手工编辑/替换；若某刊解析失败会写入 status=failed 并归入“指标未知”。
"""
import csv
import html as htmllib
import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests

from common import DATA

INDEX_PATH = DATA / "jc_index.json"
CACHE_PATH = DATA / "journal_metrics.csv"
SITEMAP_URLS = [f"https://journalcompass.com/sitemaps/journals-{i}.xml" for i in range(1, 6)]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
FIELDS = [
    "issn", "eissn", "name", "impact_factor", "jcr_quartile", "jcr_category", "jcr_rank",
    "cas_zone", "cas_field", "cas_top", "cas_review", "cas_subzones", "cas_edition", "if_year",
    "status", "source_url", "updated_at",
]
_INDEX = None
_CACHE = None


def norm_issn(s):
    s = re.sub(r"[^0-9xX]", "", str(s or "")).lower()
    return s if len(s) == 8 else ""


def norm_title(s):
    s = re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    if s.startswith("the "):
        s = s[4:]
    return s


def _build_index(force=False):
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    fresh = False
    if INDEX_PATH.exists() and not force:
        age = (datetime.now() - datetime.fromtimestamp(INDEX_PATH.stat().st_mtime)).days
        fresh = age < 14
    if fresh:
        _INDEX = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        return _INDEX
    by_issn, by_slug = {}, {}
    for url in SITEMAP_URLS:
        r = requests.get(url, headers=UA, timeout=40)
        r.raise_for_status()
        for u in re.findall(r"<loc>([^<]+)</loc>", r.text):
            m = re.search(r"/journals/(.+)-([0-9x]{8})\.html$", u)
            if not m:
                continue
            by_issn[m.group(2)] = u
            by_slug[m.group(1)] = u
    _INDEX = {"by_issn": by_issn, "by_slug": by_slug, "built": date.today().isoformat()}
    DATA.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(_INDEX, ensure_ascii=False), encoding="utf-8")
    return _INDEX


def _load_cache():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    _CACHE = []
    if CACHE_PATH.exists():
        with open(CACHE_PATH, "r", encoding="utf-8", newline="") as f:
            _CACHE = list(csv.DictReader(f))
    return _CACHE


def _save_cache():
    DATA.mkdir(parents=True, exist_ok=True)
    with open(CACHE_PATH, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(_CACHE)


def _text(html):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    t = htmllib.unescape(re.sub(r"<[^>]+>", " | ", t))
    t = re.sub(r"(\s*\|\s*)+", " | ", t)
    return re.sub(r"\s+", " ", t)


def parse_page(html, url=""):
    t = _text(html)
    m = {}
    # 影响因子：正文结构块 "影响因子 | 11.75 | LetPub 汇总的最新公布值"，FAQ 亦有 "影响因子为 11.75"
    mm = re.search(r"影响因子 \| ([\d.]+) \|", t) or re.search(r"影响因子为 ?([\d.]+)", t)
    m["impact_factor"] = mm.group(1) if mm else ""
    # ISSN / eISSN
    mm = re.search(r"ISSN (\d{4}-\d{3}[\dXx]) · eISSN (\d{4}-\d{3}[\dXx])", t)
    if mm:
        m["issn"], m["eissn"] = norm_issn(mm.group(1)), norm_issn(mm.group(2))
    else:
        mm = re.search(r"ISSN (\d{4}-\d{3}[\dXx])", t)
        m["issn"] = norm_issn(mm.group(1)) if mm else ""
        m["eissn"] = ""
    # 刊名：FAQ "《...》" 或 <title>
    mm = re.search(r"<title>([^：<|]+)", html)
    m["name"] = (mm.group(1).strip() if mm else "")
    # JCR 最佳分区："JCR 最佳分区为 Q1（CLINICAL NEUROLOGY，学科排名 4/296）"
    mm = re.search(r"JCR 最佳分区为 ?(Q[1-4])（([^，）]+)，学科排名 ([\d/]+)）", t)
    if not mm:
        mm = re.search(r"JCR 分区 \| (Q[1-4]) \| ([A-Z &,\-]+) · 排名 ([\d/]+)", t)
    if mm:
        m["jcr_quartile"], m["jcr_category"], m["jcr_rank"] = mm.group(1), mm.group(2).strip(), mm.group(3)
    else:
        m["jcr_quartile"] = m["jcr_category"] = m["jcr_rank"] = ""
    # 中科院 2025 升级版：优先解析页面“期刊分区表（2025年3月升级版）”结构块
    #   ... 期刊分区表（ 2025年3月升级版） | 医学 1 区 | 类别 | 学科 | 分区 | 大类 | 医学 | 1 区 | 小类 | 老年医学 | GERIATRICS & GERONTOLOGY | 1 区 | ... | Top 期刊：是 | 综述期刊：否 | 《新锐期刊分区表》...
    m["cas_field"] = m["cas_zone"] = m["cas_top"] = m["cas_subzones"] = m["cas_edition"] = ""
    m["cas_review"] = ""
    i = t.find("期刊分区表（ 2025年3月升级版）")
    if i < 0:
        i = t.find("期刊分区表（2025年3月升级版）")
    if i >= 0:
        j = t.find("新锐期刊分区表", i)
        seg = t[i:(j if j > i else i + 1200)]
        mm = re.search(r"升级版）\s*\| ([^|]+?) (\d)\s*区 \|", seg)
        if mm:
            m["cas_field"], m["cas_zone"] = mm.group(1).strip(), mm.group(2)
        subs = []
        for sm in re.finditer(r"小类 \| ([^|]+?) \| ([^|]+?) \| (\d)\s*区", seg):
            lab = f"{sm.group(1).strip()} {sm.group(3)}区"
            if lab not in subs:
                subs.append(lab)
        m["cas_subzones"] = "; ".join(subs)
        mt = re.search(r"Top 期刊：(是|否)", seg)
        mr = re.search(r"综述期刊：(是|否|未标注)", seg)
        m["cas_top"] = mt.group(1) if mt else ""
        m["cas_review"] = mr.group(1) if mr else ""
        if m["cas_zone"]:
            m["cas_edition"] = "2025升级版"
    if not m["cas_zone"]:
        # 退化：FAQ 句式 “2025 年升级版分区表中，X 为医学 1区，小类 ... 1 区，属于 Top 期刊。”
        mm = re.search(r"2025 年升级版分区表中，(?:[^。]*?)为 ?([^，。]+?区)，小类 ([^。]+?)，(属于 Top 期刊|不属于 Top 期刊)", t)
        if mm:
            big, sub, top = mm.group(1), mm.group(2), mm.group(3)
            field = re.sub(r"\s*\d+\s*区.*$", "", big).strip()
            zone = re.search(r"(\d)\s*区", big)
            m["cas_field"], m["cas_zone"] = field, (zone.group(1) if zone else "")
            m["cas_subzones"] = sub.replace("/", "; ")
            m["cas_top"] = "是" if top.startswith("属于") else "否"
            m["cas_edition"] = "2025升级版"
    # JCR 版本年份（页面注明数据版本）
    mm = re.search(r"Clarivate (\d{4}) 年 (\d{1,2}) 月版", t) or re.search(r"(\d{4}) 年 (\d{1,2}) 月版数据", t)
    m["if_year"] = f"{mm.group(1)}-{int(mm.group(2)):02d}" if mm else ""
    # 预警名单（仅当明确点名该刊被预警）
    m["status"] = "ok" if (m["impact_factor"] or m["cas_zone"]) else "parse_failed"
    m["source_url"] = url
    m["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return m


def _find_url(issn_list, title):
    idx = _build_index()
    for i in issn_list:
        if i in idx["by_issn"]:
            return idx["by_issn"][i]
    t = norm_title(title)
    if t:
        slug = t.replace(" ", "-")
        if slug in idx["by_slug"]:
            return idx["by_slug"][slug]
        # 刊名缩写/别名：前缀匹配（唯一命中才用）
        cands = [u for s, u in idx["by_slug"].items() if s == slug or s.startswith(slug + "-")]
        if len(cands) == 1:
            return cands[0]
    return None


def get_metrics(title, issn_list=(), use_cache=True):
    """返回指标 dict（含 status），查不到返回 None。结果写入 CSV 缓存。"""
    issns = [i for i in (norm_issn(x) for x in issn_list) if i]
    cache = _load_cache()
    for row in cache:
        if (row.get("issn") and row["issn"] in issns) or (row.get("eissn") and row["eissn"] in issns):
            return row if row.get("status") == "ok" else None
        if title and row.get("name") and norm_title(row["name"]) == norm_title(title):
            return row if row.get("status") == "ok" else None
    if not use_cache or not title and not issns:
        return None
    url = _find_url(issns, title)
    row = dict.fromkeys(FIELDS, "")
    row.update(issn=issns[0] if issns else "", name=title or "")
    if not url:
        row.update(status="not_found", updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        cache.append(row)
        return None
    try:
        r = requests.get(url, headers=UA, timeout=30)
        if r.status_code == 404:
            row.update(status="not_found", source_url=url, updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            cache.append(row)
            return None
        r.raise_for_status()
        m = parse_page(r.text, url)
    except Exception as e:  # 网络错误不写缓存，下次重试
        print(f"  [metrics] fetch failed {url}: {type(e).__name__}")
        return None
    m["issn"] = m.get("issn") or (issns[0] if issns else "")
    if not m.get("name"):
        m["name"] = title or ""
    # 若缓存已有同 ISSN 行则更新
    for i, old in enumerate(cache):
        if (old.get("issn") and old["issn"] in (m["issn"], m["eissn"])) or norm_title(old.get("name", "")) == norm_title(m["name"]):
            cache[i] = m
            break
    else:
        cache.append(m)
    _save_cache()
    time.sleep(0.3)
    return m if m.get("status") == "ok" else None


def _fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def classify(m, filters):
    """按 config.filters 判定 tier：main / supplement / excluded，返回 (tier, reason)。"""
    excl = {norm_title(x) for x in filters.get("exclude_journals", [])}
    if m is None:
        return ("supplement", "期刊指标未收录") if filters.get("unknown_journal_policy", "supplement") == "supplement" else ("excluded", "期刊指标未收录")
    if norm_title(m.get("name", "")) in excl:
        return ("excluded", "排除期刊")
    iff = _fnum(m.get("impact_factor"))
    min_if = _fnum(filters.get("min_impact_factor"))
    qs = set(filters.get("jcr_quartiles") or [])
    zones = {str(z).replace("区", "") for z in (filters.get("cas_zones") or [])}
    need_top = bool(filters.get("require_top", False))
    fails = []
    if min_if is not None and (iff is None or iff < min_if):
        fails.append(f"IF<{min_if:g}")
    if qs and (m.get("jcr_quartile") not in qs):
        fails.append(f"JCR {m.get('jcr_quartile') or '未知'}")
    if zones and (str(m.get("cas_zone") or "") not in zones):
        fails.append(f"中科院{m['cas_zone']}区" if m.get("cas_zone") else "中科院未分区")
    if need_top and m.get("cas_top") != "是":
        fails.append("非Top")
    if not fails:
        return ("main", f"IF {m.get('impact_factor')} · JCR {m.get('jcr_quartile')} · 中科院{m.get('cas_zone')}区" + (" Top" if m.get("cas_top") == "是" else ""))
    sup_min = _fnum(filters.get("supplement_min_if"))
    if sup_min is not None and (iff is None or iff < sup_min):
        return ("excluded", f"{'、'.join(fails)}；且 IF<{sup_min:g}")
    return ("supplement", "、".join(fails))


if __name__ == "__main__":
    import argparse
    from common import load_config
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-index", action="store_true")
    ap.add_argument("--probe", nargs="*", help="ISSN 或刊名，调试解析")
    args = ap.parse_args()
    if args.build_index:
        idx = _build_index(force=True)
        print("index built:", len(idx["by_issn"]), "issn,", len(idx["by_slug"]), "slug")
    if args.probe:
        cfg = load_config()
        for p in args.probe:
            issns = [p] if re.fullmatch(r"\d{4}-\d{3}[\dXx]|\d{8}", p) else []
            m = get_metrics(None if issns else p, issns)
            if not m:
                print(f"{p}: NOT FOUND")
                continue
            tier, reason = classify(m, cfg.get("filters", {}))
            print(f"{p}: {m['name']} | IF {m['impact_factor']} | JCR {m['jcr_quartile']} ({m['jcr_category']}) | 中科院 {m['cas_field']}{m['cas_zone']}区 Top={m['cas_top']} | 小类: {m['cas_subzones']} | 版本 {m['if_year']} | => {tier} ({reason})")
