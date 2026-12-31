"""用系统自带 Edge 无头模式把当日 HTML 简报导出为 A4 PDF（无 Edge 时尝试 Chrome）。
导出时读取 data/marks.json 中已保存的手动标记（收藏 / 已读 / 值得读 / 不相关 / 我的评分），
把快照注入 HTML 的临时打印副本：PDF 中各条目标题旁会带上对应徽标，页首附「阅读标记」汇总。
用法: python src/export_pdf.py [--date YYYYMMDD]
"""
import argparse
import json
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from common import BASE, load_config

CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

MARK_KINDS = ("fav", "read", "worth", "irrelevant")


def load_mark_seed():
    """读取 data/marks.json，返回页面可识别的快照 {key: {v, t}}（只保留生效的标记）。
    键为 fav/read/worth/irrelevant + ':' + PMID（v=1）与 score:PMID（v=1–5）。"""
    path = BASE / "data" / "marks.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict):
        return {}
    out = {}
    for key, entry in keys.items():
        if not isinstance(key, str) or ":" not in key or not isinstance(entry, dict):
            continue
        kind = key.split(":", 1)[0]
        if kind not in MARK_KINDS and kind != "score":
            continue
        try:
            val = int(entry.get("v", 0) or 0)
            ts = int(float(entry.get("t", 0) or 0))
        except (TypeError, ValueError):
            continue
        if kind == "score":
            if val <= 0:
                continue
            val = min(5, val)
        else:
            if val <= 0:
                continue
            val = 1
        out[key] = {"v": val, "t": ts}
    return out


def build_print_html(html_text, seed):
    """把标记快照注入 HTML：放在 </head> 之前，页面主脚本执行时即可读到 window.__LIT_SEED__；
    noSync=True 让打印副本不请求同步服务（也不把快照回写）。"""
    payload = json.dumps({"noSync": True, "keys": seed}, ensure_ascii=False).replace("</", "<\\/")
    inject = '<script>window.__LIT_SEED__=' + payload + ';</script>\n'
    if "</head>" in html_text:
        return html_text.replace("</head>", inject + "</head>", 1)
    return html_text.replace("<body", inject + "<body", 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    args = ap.parse_args()
    cfg = load_config()
    out_dir = BASE / cfg.get("delivery", {}).get("digest_dir", "reports")
    html = out_dir / f"digest_{args.date}.html"
    pdf = out_dir / f"digest_{args.date}.pdf"
    if not html.exists():
        print(f"[pdf] 缺少 {html}，跳过")
        return
    exe = next((p for p in CANDIDATES if Path(p).exists()), None)
    if not exe:
        print("[pdf] 未找到 Edge/Chrome，跳过（HTML 仍可手动打印为 PDF）")
        return
    seed = load_mark_seed()
    n_marks = len(seed)
    if pdf.exists():
        try:
            pdf.unlink()
        except OSError:
            pass
    with tempfile.TemporaryDirectory(prefix="litprint_") as td:
        tmp = Path(td) / f"digest_{args.date}_print.html"
        tmp.write_text(build_print_html(html.read_text(encoding="utf-8"), seed), encoding="utf-8")
        url = tmp.resolve().as_uri()
        r = subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={pdf}", url],
                           capture_output=True, timeout=180)
    if pdf.exists():
        print(f"[pdf] {pdf} ({pdf.stat().st_size // 1024} KB，含手动标记 {n_marks} 条)")
    else:
        print(f"[pdf] 导出失败 rc={r.returncode}")


if __name__ == "__main__":
    main()
