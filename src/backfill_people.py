"""回填已有文献的作者与单位信息（PubMed efetch XML）。
用法:
    python src/backfill_people.py          # 仅补齐缺作者/单位的文献
    python src/backfill_people.py --force  # 全部重新抓取作者与单位
"""
import argparse
import time

from common import ensure_db
from fetch_pubmed import efetch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="重新抓取全部文献的作者与单位")
    ap.add_argument("--batch", type=int, default=80)
    args = ap.parse_args()

    con = ensure_db()
    if args.force:
        rows = con.execute("SELECT pmid FROM articles ORDER BY pmid").fetchall()
    else:
        rows = con.execute(
            "SELECT pmid FROM articles WHERE authors_json IS NULL OR authors_json IN ('', '[]') "
            "OR affiliations_json IS NULL OR affiliations_json IN ('', '[]') ORDER BY pmid"
        ).fetchall()
    pmids = [r[0] for r in rows]
    print(f"[people] 待回填 {len(pmids)} 篇")
    if not pmids:
        return

    done = 0
    for i in range(0, len(pmids), args.batch):
        chunk = pmids[i:i + args.batch]
        arts = efetch(chunk)
        for a in arts:
            con.execute(
                "UPDATE articles SET authors_json=?, affiliations_json=? WHERE pmid=?",
                (a.get("authors_json"), a.get("affiliations_json"), a["pmid"]),
            )
            done += 1
        con.commit()
        print(f"  batch {i // args.batch + 1}: fetch {len(arts)} / {len(chunk)}")
        time.sleep(0.5)

    miss_a = con.execute("SELECT COUNT(*) FROM articles WHERE authors_json IS NULL OR authors_json IN ('', '[]')").fetchone()[0]
    miss_u = con.execute("SELECT COUNT(*) FROM articles WHERE affiliations_json IS NULL OR affiliations_json IN ('', '[]')").fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"[people] 已更新 {done} 篇；全库 {total} 篇，无作者 {miss_a} 篇，无单位 {miss_u} 篇")


if __name__ == "__main__":
    main()
