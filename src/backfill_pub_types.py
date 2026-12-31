"""回填已有文献的 PubMed 文献类型（PublicationTypeList）。
用法:
    python src/backfill_pub_types.py          # 仅补齐缺类型的文献
    python src/backfill_pub_types.py --force  # 全部重新抓取
"""
import argparse
import time
from collections import Counter

from common import ensure_db, pub_type_label
from fetch_pubmed import efetch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="重新抓取全部文献的文献类型")
    ap.add_argument("--batch", type=int, default=80)
    args = ap.parse_args()

    con = ensure_db()
    if args.force:
        rows = con.execute("SELECT pmid FROM articles ORDER BY pmid").fetchall()
    else:
        rows = con.execute(
            "SELECT pmid FROM articles WHERE pub_types IS NULL OR pub_types IN ('', '[]') ORDER BY pmid"
        ).fetchall()
    pmids = [r[0] for r in rows]
    print(f"[pub_types] 待回填 {len(pmids)} 篇")
    if not pmids:
        return

    done = 0
    miss = []
    for i in range(0, len(pmids), args.batch):
        chunk = pmids[i:i + args.batch]
        arts = efetch(chunk)
        got = {a["pmid"]: a.get("pub_types") for a in arts}
        for pmid in chunk:
            val = got.get(pmid)
            if val:
                con.execute("UPDATE articles SET pub_types=? WHERE pmid=?", (val, pmid))
                done += 1
            else:
                miss.append(pmid)
        con.commit()
        print(f"  [{min(i + args.batch, len(pmids))}/{len(pmids)}] 已更新 {done} 篇")
        time.sleep(0.4)

    cnt = Counter()
    for (val,) in con.execute("SELECT pub_types FROM articles"):
        label, raw = pub_type_label(val)
        cnt[label or "（无类型）"] += 1
    print(f"[done] 回填 {done} 篇；未取到类型 {len(miss)} 篇")
    if miss:
        print("  missing:", ", ".join(miss[:20]))
    print("类型分布:", "；".join(f"{k} {v}" for k, v in cnt.most_common()))


if __name__ == "__main__":
    main()
