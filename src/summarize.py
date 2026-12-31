import argparse
import json
import re

from common import PROMPTS, load_config, ensure_db
import ai_assistant


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except Exception:
            return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--model", default=None)
    ap.add_argument("--force", action="store_true", help="重跑已有摘要的条目")
    ap.add_argument("--tier", choices=["main", "supplement", "excluded", "all"], default="main",
                    help="要处理的期刊层级，默认 main（主要解读）")
    ap.add_argument("--role", choices=["primary", "secondary", "all"], default="all")
    ap.add_argument("--template", choices=["full", "brief"], default="full",
                    help="full=完整结构化摘要（主要解读用）；brief=仅一句话（补充阅读用）")
    args = ap.parse_args()

    # 未配置 AI 接口（或 Ollama 不可用）时直接跳过摘要，不阻断后续的简报生成
    try:
        st = ai_assistant.ai_status()
    except Exception:  # noqa: BLE001
        st = {"ok": True, "detail": ""}
    if not st.get("ok"):
        print(f"[skip] {st.get('detail') or '未配置 AI 接口'}；跳过摘要生成（仅保留文献列表）")
        return 0

    cfg = load_config()
    oc = cfg["ollama"]
    model = args.model or oc["model_chat"]
    template = (PROMPTS / ("summarize.txt" if args.template == "full" else "brief.txt")).read_text(encoding="utf-8")
    topics = {t["name"]: t for t in cfg.get("topics", [])}
    default_topic = next(iter(topics.values()), {})

    where = ["abstract IS NOT NULL", "length(abstract) > 50"]
    params = []
    if args.tier != "all":
        where.append("tier = ?")
        params.append(args.tier)
    if args.role != "all":
        where.append("role = ?")
        params.append(args.role)
    if not args.force:
        where.append("summary_json IS NULL")
    sql = (
        "SELECT pmid,title,abstract,journal,pub_date,tier,topic,role,impact_factor,jcr_quartile,cas_zone "
        f"FROM articles WHERE {' AND '.join(where)} "
        "ORDER BY CASE WHEN role='primary' THEN 0 ELSE 1 END, pub_date DESC LIMIT ?"
    )
    params.append(args.limit)
    con = ensure_db()
    rows = con.execute(sql, params).fetchall()
    print(f"[model] {model} template={args.template} tier={args.tier} role={args.role} pending={len(rows)}")
    ok = 0
    for pmid, title, abstract, journal, pub_date, tier, topic, role, iff, jq, cz in rows:
        t = topics.get(topic, default_topic)
        prompt = (
            template.replace("{{TITLE}}", title)
            .replace("{{JOURNAL}}", journal or "")
            .replace("{{PUB_DATE}}", pub_date or "")
            .replace("{{ABSTRACT}}", abstract)
            .replace("{{FOCUS}}", t.get("focus", ""))
            .replace("{{TOPIC_LABEL}}", t.get("label", topic or ""))
        )
        msg = [{"role": "user", "content": prompt}]
        data = None
        ai_failed = ""
        for attempt in range(2):
            try:
                raw = ai_assistant.pipeline_chat(msg, temperature=0.1, num_ctx=8192, model_override=args.model)
            except Exception as e:  # noqa: BLE001
                ai_failed = str(e)
                break
            data = parse_json(raw)
            if data is not None:
                break
            msg.append({"role": "assistant", "content": raw})
            msg.append({"role": "user", "content": "上次输出不是合法 JSON。请只输出 JSON 对象，不要任何其他文字。"})
        if ai_failed:
            # AI 接口在运行中不可用：停止继续摘要，已生成的保留，后面仍可生成简报
            print(f"[warn] AI 调用失败，停止剩余摘要：{ai_failed}")
            break
        if data is None:
            print(f"  ! [{pmid}] 解析失败")
            continue
        con.execute(
            "UPDATE articles SET summary_json=?, relevance=?, status='summarized' WHERE pmid=?",
            (json.dumps(data, ensure_ascii=False), float(data.get("relevance", 0) or 0), pmid),
        )
        con.commit()
        ok += 1
        print(f"  [{pmid}] {role}/{tier} rel={data.get('relevance')} | {data.get('one_liner', '')}")
    print(f"[done] summarized={ok}/{len(rows)}")


if __name__ == "__main__":
    main()
