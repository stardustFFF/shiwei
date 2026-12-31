import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

from common import load_config, ensure_db
from journal_metrics import get_metrics, classify, norm_issn, norm_title

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def esearch(term, retmax, reldate=None):
    params = {
        "db": "pubmed",
        "term": term,
        "retmax": retmax,
        "sort": "pub_date",
        "retmode": "json",
        "tool": "LitAssistant",
    }
    if reldate:
        params["reldate"] = reldate
        params["datetype"] = "edat"
    for attempt in range(5):
        r = requests.get(f"{EUTILS}/esearch.fcgi", params=params, timeout=30)
        if r.status_code == 429:
            wait = 4 * (attempt + 1)
            print(f"[retry] NCBI 429, wait {wait}s ...")
            time.sleep(wait)
            continue
        r.raise_for_status()
        return r.json()["esearchresult"].get("idlist", [])
    r.raise_for_status()


def _text(el):
    return "".join(el.itertext()).strip() if el is not None else ""


def efetch(pmids):
    r = None
    for attempt in range(5):
        r = requests.post(
            f"{EUTILS}/efetch.fcgi",
            data={"db": "pubmed", "id": ",".join(pmids), "rettype": "abstract", "retmode": "xml", "tool": "LitAssistant"},
            timeout=90,
        )
        if r.status_code == 429:
            wait = 5 * (attempt + 1)
            print(f"[retry] efetch 429, wait {wait}s ...")
            time.sleep(wait)
            continue
        r.raise_for_status()
        break
    else:
        r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//MedlineCitation/PMID") or ""
        title = _text(art.find(".//ArticleTitle"))
        parts = []
        for ab in art.findall(".//Abstract/AbstractText"):
            label = ab.get("Label")
            txt = _text(ab)
            if txt:
                parts.append(f"{label}: {txt}" if label else txt)
        abstract = "\n".join(parts)
        journal = art.findtext(".//Journal/ISOAbbreviation") or art.findtext(".//Journal/Title") or ""
        journal_full = art.findtext(".//Journal/Title") or journal
        issn_print = issn_e = issn_link = ""
        for el in art.findall(".//Journal/ISSN"):
            v = (el.text or "").strip()
            if el.get("IssnType") == "Electronic":
                issn_e = v
            else:
                issn_print = v
        link = art.find(".//MedlineJournalInfo/ISSNLinking")
        if link is not None:
            issn_link = (link.text or "").strip()
        # PubMed 文献类型（PublicationTypeList）：Review / Journal Article / Meta-Analysis 等
        pub_types = []
        for pt in art.findall(".//PublicationTypeList/PublicationType"):
            t = (pt.text or "").strip()
            if t and t not in pub_types:
                pub_types.append(t)
        doi = ""
        for aid in art.findall("./PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = (aid.text or "").strip()
        # 全部作者 + 每个作者的单位（按首次出现顺序去重）；authors 字段沿用前 6 位缩写作者
        authors = []
        people = []
        affiliations = []
        aff_idx = {}
        for a in art.findall(".//AuthorList/Author"):
            ln = (a.findtext("LastName") or "").strip()
            ini = (a.findtext("Initials") or "").strip()
            coll = (a.findtext("CollectiveName") or "").strip()
            if ln:
                name = f"{ln} {ini}".strip()
            elif coll:
                name = coll
            else:
                continue
            idxs = []
            for ai in a.findall("./AffiliationInfo/Affiliation"):
                t = re.sub(r"\s+", " ", _text(ai)).strip()
                # 去掉 PubMed 单位字段夹带的邮箱（Electronic address: ...），只保留机构信息
                t = re.sub(r"\s*Electronic address:\s*\S+@\S+\.?", "", t, flags=re.I)
                t = re.sub(r"\s*[\w.+-]+@[\w-]+\.[\w.-]+", "", t)
                t = re.sub(r"\s+", " ", t).strip(" ;,.")
                if not t:
                    continue
                if t not in aff_idx:
                    aff_idx[t] = len(affiliations)
                    affiliations.append(t)
                if aff_idx[t] not in idxs:
                    idxs.append(aff_idx[t])
            people.append({"name": name, "aff": idxs})
            if len(authors) < 6:
                authors.append(name)
        pub = art.find(".//PubDate")
        date = ""
        if pub is not None:
            date = " ".join(x for x in [pub.findtext("Year"), pub.findtext("Month"), pub.findtext("Day")] if x)
        out.append(
            dict(pmid=pmid, doi=doi, title=title, abstract=abstract, journal=journal, journal_full=journal_full,
                 issn=issn_print or issn_link, eissn=issn_e, pub_date=date, authors=", ".join(authors),
                 authors_json=json.dumps(people, ensure_ascii=False) if people else None,
                 affiliations_json=json.dumps(affiliations, ensure_ascii=False) if affiliations else None,
                 pub_types=json.dumps(pub_types, ensure_ascii=False) if pub_types else None)
        )
    return out


def enrich(a, filters, memo):
    """给单篇补期刊指标与 tier。memo: 本进程内按刊名缓存，避免同刊重复请求。"""
    jkey = norm_title(a["journal_full"] or a["journal"])
    if jkey not in memo:
        memo[jkey] = get_metrics(a["journal_full"] or a["journal"], [a["issn"], a["eissn"]])
    m = memo[jkey]
    tier, reason = classify(m, filters)
    return m, tier, reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default=None, help="config.json 中的 topic 名称，缺省跑全部")
    ap.add_argument("--query", default=None)
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--max", type=int, default=None)
    ap.add_argument("--no-metrics", action="store_true", help="跳过期刊指标查询（仅调试）")
    args = ap.parse_args()

    cfg = load_config()
    filters = cfg.get("filters", {})
    topics = cfg.get("topics", [])
    if args.topic:
        topics = [t for t in topics if t["name"] == args.topic] or topics[:1]
    con = ensure_db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    memo = {}

    for topic in topics:
        query = args.query or topic.get("query", "single-cell RNA sequencing")
        if args.days is not None:
            days = args.days
        elif args.query:
            days = topic.get("pubmed_reldate_days", 14)
        else:
            days = topic.get("pubmed_reldate_days", 14)
        retmax = args.max if args.max is not None else topic.get("max_results", 20)
        label = topic.get("label", topic.get("name", ""))
        print(f"\n=== [{label}] role={topic.get('role', 'primary')} days={days} max={retmax} ===")
        pmids = esearch(query, retmax=retmax, reldate=days)
        print(f"[search] query={query[:110]}... -> {len(pmids)} hits")
        if not pmids:
            continue
        time.sleep(0.4)
        arts = efetch(pmids)
        stats = {"main": 0, "supplement": 0, "excluded": 0, "new": 0}
        for a in arts:
            if args.no_metrics:
                m, tier, reason = None, "supplement", "跳过指标"
            else:
                m, tier, reason = enrich(a, filters, memo)
            mjson = json.dumps(
                {k: (m or {}).get(k, "") for k in ("name", "issn", "eissn", "impact_factor", "jcr_quartile", "jcr_category",
                                                     "cas_field", "cas_zone", "cas_top", "cas_subzones", "if_year")},
                ensure_ascii=False,
            )
            cur = con.execute(
                """
                INSERT INTO articles(pmid,doi,title,abstract,journal,issn,eissn,pub_date,authors,fetched_at,
                                     topic,role,tier,tier_reason,impact_factor,jcr_quartile,cas_zone,cas_top,metrics_json,
                                     authors_json,affiliations_json,pub_types)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(pmid) DO UPDATE SET
                    abstract=CASE WHEN length(excluded.abstract) > length(COALESCE(articles.abstract,''))
                                  THEN excluded.abstract ELSE articles.abstract END,
                    journal=excluded.journal,
                    issn=COALESCE(NULLIF(excluded.issn,''), articles.issn),
                    eissn=COALESCE(NULLIF(excluded.eissn,''), articles.eissn),
                    authors_json=COALESCE(NULLIF(excluded.authors_json,'[]'), articles.authors_json),
                    affiliations_json=COALESCE(NULLIF(excluded.affiliations_json,'[]'), articles.affiliations_json),
                    pub_types=COALESCE(NULLIF(excluded.pub_types,''), articles.pub_types),
                    tier=excluded.tier, tier_reason=excluded.tier_reason,
                    impact_factor=excluded.impact_factor, jcr_quartile=excluded.jcr_quartile,
                    cas_zone=excluded.cas_zone, cas_top=excluded.cas_top, metrics_json=excluded.metrics_json,
                    role=CASE WHEN articles.role='primary' OR excluded.role='primary' THEN 'primary' ELSE excluded.role END,
                    topic=CASE WHEN excluded.role='primary' THEN excluded.topic
                               WHEN COALESCE(articles.topic,'') IN ('', excluded.topic) THEN excluded.topic
                               ELSE articles.topic END
                """,
                (
                    a["pmid"], a["doi"], a["title"], a["abstract"], a["journal"], a["issn"], a["eissn"],
                    a["pub_date"], a["authors"], now, topic["name"], topic.get("role", "primary"),
                    tier, reason,
                    float(m["impact_factor"]) if m and m.get("impact_factor") else None,
                    (m or {}).get("jcr_quartile") or None,
                    (m or {}).get("cas_zone") or None,
                    (m or {}).get("cas_top") or None,
                    mjson,
                    a.get("authors_json"), a.get("affiliations_json"), a.get("pub_types"),
                ),
            )
            is_new = cur.lastrowid is not None
            stats[tier] = stats.get(tier, 0) + 1
            if m and m.get("impact_factor"):
                jdesc = f"IF {m['impact_factor']}·JCR {m['jcr_quartile']}·中科院{m.get('cas_zone') or '?'}区"
            else:
                jdesc = "指标未收录"
            flag = "+" if is_new else "·"
            print(f"  {flag} [{tier:10s}] [{a['pmid']}] {a['journal']} ({jdesc}) | {a['title'][:70]}")
        con.commit()
        print(f"[done] {label}: main={stats.get('main',0)} supplement={stats.get('supplement',0)} excluded={stats.get('excluded',0)}")


if __name__ == "__main__":
    main()
