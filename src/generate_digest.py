import argparse
import json
from datetime import date

from common import BASE, ensure_db, load_config, load_people, pub_type_label


def people_lines(authors_json, affiliations_json):
    """返回 (作者文本, 单位文本)；无数据时对应为 None。"""
    authors, affs = load_people(authors_json, affiliations_json)
    names = [a["name"] for a in authors]
    a_line = (", ".join(names) + (f"（共 {len(names)} 人）" if len(names) > 1 else "")) if names else None
    u_line = "；".join(f"{i}. {x.rstrip('.')}" for i, x in enumerate(affs, 1)) if affs else None
    return a_line, u_line


def jmeta(iff, jq, cz, top):
    if not iff:
        return "期刊指标未收录"
    s = f"IF {iff:g} · JCR {jq or '?'} · 中科院{cz or '?'}区"
    if top == "是":
        s += " · Top"
    return s


def full_block(i, r):
    pmid, doi, title, journal, pub_date, sj, rel, iff, jq, cz, top = r[:11]
    abstract = (r[12] if len(r) > 12 and r[12] else "").strip()
    a_line, u_line = people_lines(r[13] if len(r) > 13 else None, r[14] if len(r) > 14 else None)
    ptype = pub_type_label(r[15] if len(r) > 15 else None)[0]
    d = json.loads(sj) if sj else {}
    lines = [
        f"### {i}. {title.strip()}",
        f"- 期刊：{journal or '—'}（{jmeta(iff, jq, cz, top)}）" + (f"｜类型：{ptype}" if ptype else "") + f"｜{pub_date or '—'}｜PMID：{pmid}｜相关性：{rel:g}/5" if rel is not None else
        f"- 期刊：{journal or '—'}（{jmeta(iff, jq, cz, top)}）" + (f"｜类型：{ptype}" if ptype else "") + f"｜{pub_date or '—'}｜PMID：{pmid}",
        f"- 作者：{a_line or '—'}",
        f"- 单位：{u_line or '—'}",
        f"- 原文直达：{('https://doi.org/' + doi) if doi else f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'}（PubMed：https://pubmed.ncbi.nlm.nih.gov/{pmid}/）",
        f"- **一句话**：{d.get('one_liner') or '（未生成摘要）'}",
    ]
    if d.get("question"):
        lines.append(f"- 研究问题：{d.get('question', '—')}")
    if d.get("methods"):
        lines.append(f"- 方法：{d.get('methods', '—')}")
    if d.get("findings"):
        lines.append("- 主要发现：" + "；".join(d.get("findings", []) or ["—"]))
    if d.get("limitations"):
        lines.append(f"- 局限：{d.get('limitations', '—')}")
    if d.get("relevance_reason"):
        lines.append(f"- 相关性理由：{d.get('relevance_reason', '—')}")
    if abstract:
        lines.append(f"- **原文摘要（PubMed）**：{abstract}")
    lines.append("")
    return lines


def brief_block(i, r):
    pmid, doi, title, journal, pub_date, sj, rel, iff, jq, cz, top, reason, abstract, authors_json, affiliations_json = r[:15]
    ptype = pub_type_label(r[15] if len(r) > 15 else None)[0]
    d = json.loads(sj) if sj else {}
    one = d.get("one_liner") or "（未生成摘要）"
    authors, affs = load_people(authors_json, affiliations_json)
    names = [a["name"] for a in authors]
    a_line = (", ".join(names[:3]) + f" 等（共 {len(names)} 人）") if len(names) > 3 else (", ".join(names) if names else None)
    u_line = (affs[0] + f" 等（共 {len(affs)} 个单位）") if len(affs) > 1 else (affs[0] if affs else None)
    people_txt = "｜".join(x for x in (f"作者：{a_line}" if a_line else "", f"单位：{u_line}" if u_line else "") if x)
    return (
        f"{i}. **{title.strip()}**\n"
        f"   - {journal or '—'}（{jmeta(iff, jq, cz, top)}）" + (f"｜类型：{ptype}" if ptype else "") + f"｜{pub_date or '—'}｜PMID：{pmid}"
        + (f"｜相关性：{rel:g}/5" if rel is not None else "")
        + f"｜{reason or ''}\n"
        + (f"   - {people_txt}\n" if people_txt else "")
        + f"   - {one}\n"
        f"   - 原文直达：{('https://doi.org/' + doi) if doi else f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'}"
        + (f"\n   - 原文摘要（PubMed）：{abstract.strip()}" if abstract else "")
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40, help="每个分区最多列出篇数")
    ap.add_argument("--date", default=None, help="YYYYMMDD，默认今天")
    args = ap.parse_args()
    cfg = load_config()
    out_dir = BASE / cfg.get("delivery", {}).get("digest_dir", "reports")
    out_dir.mkdir(exist_ok=True)
    con = ensure_db()
    topics = cfg.get("topics", [])
    delivery = cfg.get("delivery", {})
    min_rel = float(delivery.get("min_relevance", 3) or 0)
    window_days = int(delivery.get("window_days", 0) or 0)
    since = f"-{window_days} days" if window_days > 0 else None
    f = cfg.get("filters", {})

    def q(topic_name, tier):
        sql = (
            "SELECT pmid,doi,title,journal,pub_date,summary_json,relevance,impact_factor,jcr_quartile,"
            "cas_zone,cas_top,tier_reason,abstract,authors_json,affiliations_json,pub_types FROM articles "
            "WHERE topic=? AND tier=?"
        )
        params = [topic_name, tier]
        if since:
            sql += " AND fetched_at >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)"
            params.append(since)
        sql += " ORDER BY COALESCE(relevance,0) DESC, pub_date DESC LIMIT ?"
        params.append(args.top)
        return con.execute(sql, params).fetchall()

    n_excl = con.execute("SELECT COUNT(*) FROM articles WHERE tier='excluded'").fetchone()[0]
    today = args.date or date.today().strftime("%Y%m%d")
    primary_label = next((t.get("label", t["name"]) for t in topics if t.get("role", "primary") == "primary"),
                         topics[0].get("label", topics[0]["name"]) if topics else "尚未设置课题")
    window_txt = f"仅收录近 {window_days} 天入库的文献。" if window_days > 0 else ""
    try:
        import ai_assistant as _ai
        _ai_ok = bool(_ai.ai_status().get("ok"))
    except Exception:  # noqa: BLE001
        _ai_ok = True
    ai_note = ("摘要由 AI 模型生成，数字请回原文核对。" if _ai_ok else
               "未配置可用的 AI 模型：本期仅收录文献列表与 PubMed 原文摘要，未生成 AI 摘要与相关性评分。")
    lines = [
        f"# 文献简报 {today}",
        "",
        f"> 关注课题：{primary_label}。",
        f"> 筛选口径：主要解读 = 影响因子 ≥ {f.get('min_impact_factor')}、JCR {'/'.join(f.get('jcr_quartiles') or [])}、"
        f"中科院{'/'.join(z.replace('区', '') for z in (f.get('cas_zones') or []))}区；补充阅读 = 未达主档但 IF ≥ {f.get('supplement_min_if')} 或指标未收录。"
        f"{window_txt}本期另有 {n_excl} 篇因 IF 低于阈值或排除期刊未列出。",
        f"> 期刊指标来自期刊网站（LetPub/Clarivate 2026-06、中科院 2025 升级版），正式引用前请以官方为准；{ai_note}",
        "",
    ]
    cn = "一二三四五六七八九十"
    k = 0
    total_main = total_sup = 0
    for t in topics:
        name = t["name"]
        tag = t.get("section_tag") or t.get("label", name)
        is_primary = t.get("role", "primary") == "primary"
        m_all = q(name, "main")
        m_ok = [r for r in m_all if r[6] is None or r[6] >= min_rel]
        m_low = [r for r in m_all if r[6] is not None and r[6] < min_rel]
        sup = q(name, "supplement")
        total_main += len(m_ok)
        total_sup += len(sup)
        k += 1
        title = f"{cn[k-1]}、主要解读（{len(m_ok)} 篇）" if is_primary else f"{cn[k-1]}、{tag} · 主要解读（{len(m_ok)} 篇）"
        lines += [f"## {title}", ""]
        if is_primary:
            if m_ok:
                for i, r in enumerate(m_ok, 1):
                    lines += full_block(i, r)
            else:
                lines += ["（本期无符合条件的文章）", ""]
        else:
            if t.get("section_note"):
                lines += [f"> {t['section_note']}", ""]
            if m_ok:
                for i, r in enumerate(m_ok, 1):
                    lines += full_block(i, r)
            else:
                lines += ["（本期无符合条件的文章）", ""]
        if sup or is_primary:
            k += 1
            if k <= len(cn):
                title2 = f"{cn[k-1]}、补充阅读（{len(sup)} 篇）" if is_primary else f"{cn[k-1]}、{tag} · 补充阅读（{len(sup)} 篇）"
                lines += [f"## {title2}", ""]
            else:
                lines += [f"### {tag} · 补充阅读（{len(sup)} 篇）", ""]
            if sup:
                for i, r in enumerate(sup, 1):
                    lines.append(brief_block(i, r))
                    lines.append("")
            else:
                lines += ["（无）", ""]
        if is_primary and m_low:
            lines += [f"### 附：主档中相关性偏低（<{min_rel:g} 分）的条目（{len(m_low)} 篇，附原文摘要）", ""]
            for r in m_low:
                ptype = pub_type_label(r[15] if len(r) > 15 else None)[0]
                lines.append(f"- [{r[6]:g}/5] {r[2].strip()} — {r[3]}（{jmeta(r[7], r[8], r[9], r[10])}）"
                             + (f"｜{ptype}" if ptype else "") + f"｜PMID：{r[0]}")
                authors, affs = load_people(r[13] if len(r) > 13 else None, r[14] if len(r) > 14 else None)
                names = [a["name"] for a in authors]
                a_line = (", ".join(names[:3]) + f" 等（共 {len(names)} 人）") if len(names) > 3 else ", ".join(names)
                u_line = (affs[0] + f" 等（共 {len(affs)} 个单位）") if len(affs) > 1 else (affs[0] if affs else "")
                if a_line or u_line:
                    lines.append("  - " + "｜".join(x for x in (f"作者：{a_line}" if a_line else "", f"单位：{u_line}" if u_line else "") if x))
                if len(r) > 12 and r[12]:
                    lines.append(f"  - 原文摘要（PubMed）：{r[12].strip()}")
            lines.append("")
    path = out_dir / f"digest_{today}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[digest] main={total_main} supplement={total_sup} excluded={n_excl} -> {path}")


if __name__ == "__main__":
    main()
