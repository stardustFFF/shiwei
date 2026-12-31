import json
import os
import sqlite3
import sys
from pathlib import Path

import requests

# 打包后的 exe 用环境变量指向实际安装目录（data/reports 仍放在外部）
BASE = Path(os.environ.get("LITASSISTANT_BASE") or Path(__file__).resolve().parents[1])
DATA = BASE / "data"
PROMPTS = BASE / "prompts"
DB_PATH = DATA / "lit.db"
DEFAULT_HOST = "http://127.0.0.1:11434"


def pipeline_python():
    """运行 src/*.py 流水线所需的 Python 解释器。

    冻结后的 LitAssistant.exe 不能直接当解释器执行 .py 脚本，因此桌面版服务
    必须改用项目 venv（或系统 Python）来后台启动 run_pipeline.py / 周报补跑。
    """
    cands = []
    if not getattr(sys, "frozen", False) and sys.executable:
        cands.append(Path(sys.executable))
    cands += [
        BASE / "venv" / "Scripts" / "pythonw.exe",
        BASE / "venv" / "Scripts" / "python.exe",
        BASE / "venv" / "bin" / "python3",
        BASE / "venv" / "bin" / "python",
    ]
    for c in cands:
        try:
            if c and Path(c).is_file():
                return str(c)
        except OSError:
            pass
    return sys.executable or "python"

def pipeline_cmd(args):
    """构造运行 run_pipeline 的命令行。

    源码版：<venv python> src/run_pipeline.py <args>；
    冻结版：LitAssistant.exe --pipeline <args>（同进程内依次执行各步骤，无需系统 Python）。
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--pipeline"] + list(args)
    return [pipeline_python(), str(BASE / "src" / "run_pipeline.py")] + list(args)


def pipeline_script_ok():
    """冻结版脚本内置在 exe 中，无需检查 src/run_pipeline.py 是否存在。"""
    if getattr(sys, "frozen", False):
        return True
    return (BASE / "src" / "run_pipeline.py").is_file()


# 旧库缺列时自动补齐
_EXTRA_COLUMNS = {
    "issn": "TEXT",
    "eissn": "TEXT",
    "tier": "TEXT",
    "tier_reason": "TEXT",
    "role": "TEXT",
    "topic": "TEXT",
    "impact_factor": "REAL",
    "jcr_quartile": "TEXT",
    "cas_zone": "TEXT",
    "cas_top": "TEXT",
    "metrics_json": "TEXT",
    "authors_json": "TEXT",
    "affiliations_json": "TEXT",
    "pub_types": "TEXT",
}

# PubMed PublicationTypeList → 简报中展示的文献类型（按优先级从具体到宽泛匹配）
PUB_TYPE_RULES = [
    ("Preprint", "预印本"),
    ("Retracted Publication", "撤稿"),
    ("Retraction of Publication", "撤稿声明"),
    ("Published Erratum", "勘误"),
    ("Meta-Analysis", "Meta 分析"),
    ("Systematic Review", "系统综述"),
    ("Review", "综述"),
    ("Randomized Controlled Trial", "随机对照试验"),
    ("Clinical Trial Protocol", "试验方案"),
    ("Clinical Trial", "临床试验"),
    ("Case Reports", "病例报告"),
    ("Practice Guideline", "指南"),
    ("Guideline", "指南"),
    ("Editorial", "述评"),
    ("Comment", "评论"),
    ("Letter", "读者来信"),
    ("News", "资讯"),
    ("Journal Article", "论著"),
]


def parse_pub_types(val):
    """解析数据库里的 pub_types（JSON 数组或逗号分隔字符串），返回 PubMed 原始类型列表。"""
    if not val:
        return []
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    try:
        arr = json.loads(val)
        if isinstance(arr, list):
            return [str(x).strip() for x in arr if str(x).strip()]
    except (TypeError, ValueError):
        pass
    return [x.strip() for x in str(val).split(",") if x.strip()]


def pub_type_label(val):
    """返回 (中文类型标签, 原始类型列表)。无数据或无法识别时标签为空串。"""
    raw = parse_pub_types(val)
    if not raw:
        return "", []
    low = {x.lower() for x in raw}
    for en, cn in PUB_TYPE_RULES:
        if en.lower() in low:
            return cn, raw
    return raw[0], raw


# 文献类型归组：供“只看综述 / 只看论著”筛选使用（按展示标签归并）。
# 预印本、试验方案、读者来信、指南、述评等不归组，只在“全部类型”中显示。
PUB_TYPE_GROUPS = {
    "review": ("综述", "系统综述", "Meta 分析"),
    "article": ("论著", "随机对照试验", "临床试验"),
}


def pub_type_group(val):
    """返回文献类型所属筛选组：'review'（综述类）、'article'（论著类）或 ''（不归组/无类型）。"""
    label, _ = pub_type_label(val)
    for group, labels in PUB_TYPE_GROUPS.items():
        if label in labels:
            return group
    return ""


def load_people(authors_json, affiliations_json):
    """解析 authors_json / affiliations_json，返回 (authors, affiliations)。
    authors: [{"name": str, "aff": [index, ...]}]；affiliations: [str, ...]。旧数据或空值返回空列表。"""
    try:
        raw = json.loads(authors_json) if authors_json else []
    except (TypeError, ValueError):
        raw = []
    authors = []
    if isinstance(raw, list):
        for a in raw:
            if isinstance(a, dict) and a.get("name"):
                aff = a.get("aff") if isinstance(a.get("aff"), list) else []
                authors.append({"name": str(a["name"]).strip(), "aff": aff})
            elif isinstance(a, str) and a.strip():
                authors.append({"name": a.strip(), "aff": []})
    try:
        raw_aff = json.loads(affiliations_json) if affiliations_json else []
    except (TypeError, ValueError):
        raw_aff = []
    affs = [str(x).strip() for x in raw_aff if str(x).strip()] if isinstance(raw_aff, list) else []
    return authors, affs


def machine_override():
    """本机专属覆盖项（data/machine.json，不同步到其他电脑）。

    目前支持 {"ollama_host": "http://100.x.x.x:11434"}：笔记本用主电脑的 Ollama 时，
    不必改 config.json（会被云同步覆盖），只在本机 machine.json 里覆盖即可。
    """
    try:
        p = DATA / "machine.json"
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def load_config():
    with open(BASE / "config.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)
    ov = machine_override()
    host = str(ov.get("ollama_host") or "").strip()
    if host:
        if not isinstance(cfg.get("ollama"), dict):
            cfg["ollama"] = {}
        cfg["ollama"]["host"] = host.rstrip("/")
    return cfg


def ensure_db():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS articles (
            pmid TEXT PRIMARY KEY,
            doi TEXT,
            title TEXT,
            abstract TEXT,
            journal TEXT,
            pub_date TEXT,
            authors TEXT,
            fetched_at TEXT,
            summary_json TEXT,
            relevance REAL,
            status TEXT DEFAULT 'fetched'
        )
        """
    )
    have = {r[1] for r in con.execute("PRAGMA table_info(articles)")}
    for col, typ in _EXTRA_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE articles ADD COLUMN {col} {typ}")
    con.commit()
    return con


def ollama_chat(messages, model, temperature=0.2, num_ctx=8192, think=False,
                host=DEFAULT_HOST, timeout=600):
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": think,
        "options": {"temperature": temperature, "num_ctx": num_ctx},
    }
    r = requests.post(f"{host}/api/chat", json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json()["message"]["content"]
