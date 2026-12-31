"""把当天简报渲染为自包含的单文件 HTML（无外部依赖，可离线打开/打印为 PDF）。
界面交互：实时搜索、类型/课题筛选、排序、收藏、详情阅读视图（返回列表/上一篇/下一篇）、主题切换、返回顶部。
用法: python src/generate_html.py [--date YYYYMMDD]
"""
import argparse
import html
import json
import os
import time
from datetime import date, datetime

from common import BASE, ensure_db, load_config, load_people, pub_type_group, pub_type_label
import console_ui

CSS = r"""
:root{
  --bg:#f2f4f7; --bg-2:#e8edf2; --card:#ffffff; --ink:#101822; --ink-2:#455264; --ink-3:#778393;
  --line:#e0e5ec; --line-2:#ecf0f4; --accent:#0e6f64; --accent-2:#0a5a51; --accent-ink:#0b5f56; --accent-bg:#e4f3f0;
  --amber:#8a5a00; --amber-bg:#fdf1d9; --slate-bg:#edf0f5; --danger:#8f2d2d;
  --mark:#ffe58a; --mark-ink:#3a2a00; --ring:rgba(14,111,100,.22);
  --shadow:0 1px 2px rgba(15,23,32,.04), 0 8px 22px rgba(15,23,32,.06);
  --shadow-hover:0 2px 4px rgba(15,23,32,.05), 0 16px 36px rgba(15,23,32,.12);
  --radius:16px; --tb-h:58px; --ai-w:clamp(360px,30vw,440px);
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#0d1117; --bg-2:#121a24; --card:#151c25; --ink:#e8edf3; --ink-2:#a8b3c1; --ink-3:#7a8696;
    --line:#242e3a; --line-2:#1c2530; --accent:#57c7b6; --accent-2:#7ad8ca; --accent-ink:#86dfd1; --accent-bg:#11302c;
    --amber:#e9c17e; --amber-bg:#32281a; --slate-bg:#1c2531; --danger:#f0a0a0;
    --mark:#6b5a17; --mark-ink:#fff6d6; --ring:rgba(87,199,182,.25);
    --shadow:0 1px 2px rgba(0,0,0,.35), 0 10px 28px rgba(0,0,0,.38);
    --shadow-hover:0 2px 6px rgba(0,0,0,.4), 0 16px 40px rgba(0,0,0,.5);
  }
}
:root[data-theme="dark"]{
  --bg:#0d1117; --bg-2:#121a24; --card:#151c25; --ink:#e8edf3; --ink-2:#a8b3c1; --ink-3:#7a8696;
  --line:#242e3a; --line-2:#1c2530; --accent:#57c7b6; --accent-2:#7ad8ca; --accent-ink:#86dfd1; --accent-bg:#11302c;
  --amber:#e9c17e; --amber-bg:#32281a; --slate-bg:#1c2531; --danger:#f0a0a0;
  --mark:#6b5a17; --mark-ink:#fff6d6; --ring:rgba(87,199,182,.25);
  --shadow:0 1px 2px rgba(0,0,0,.35), 0 10px 28px rgba(0,0,0,.38);
  --shadow-hover:0 2px 6px rgba(0,0,0,.4), 0 16px 40px rgba(0,0,0,.5);
}
*{box-sizing:border-box}
[hidden]{display:none !important}
html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
html.reader-open{overflow:hidden}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;}
a{color:var(--accent-ink);text-decoration:none;border-bottom:1px solid transparent}
a:hover{border-bottom-color:currentColor}
button{font-family:inherit}
.wrap{max-width:1000px;margin:0 auto;padding:24px 20px 64px}
mark.hl{background:var(--mark);color:var(--mark-ink);border-radius:4px;padding:0 2px;box-shadow:0 0 0 1px color-mix(in srgb,var(--mark) 60%, transparent)}

/* ---------- 阅读进度条 ---------- */
.progress{position:fixed;top:0;left:0;right:0;height:3px;z-index:80;pointer-events:none;
  background:linear-gradient(90deg,var(--accent),#5cc8b8);transform:scaleX(0);transform-origin:0 50%;
  transition:transform .08s linear}

/* ---------- 顶部固定栏 ---------- */
.topbar{position:sticky;top:0;z-index:50;height:var(--tb-h);border-bottom:1px solid var(--line);
  background:color-mix(in srgb,var(--bg) 88%, transparent);
  -webkit-backdrop-filter:saturate(1.4) blur(12px);backdrop-filter:saturate(1.4) blur(12px)}
.tb-in{max-width:1000px;height:100%;margin:0 auto;padding:0 20px;display:flex;align-items:center;gap:12px}
.brand{display:flex;align-items:baseline;gap:8px;font-weight:680;font-size:15.5px;color:var(--ink);white-space:nowrap;
  border-bottom:none;letter-spacing:.01em}
.brand:hover{color:var(--accent-ink);border-bottom-color:transparent}
.brand-date{font-size:12px;font-weight:500;color:var(--ink-3);font-variant-numeric:tabular-nums}
.search{position:relative;flex:1 1 auto;max-width:520px;margin-left:auto}
.search input{width:100%;height:36px;padding:0 58px 0 34px;border-radius:999px;border:1px solid var(--line);
  background:var(--card);color:var(--ink);font:13.5px/1 inherit;outline:none;
  transition:border-color .15s, box-shadow .15s}
.search input::placeholder{color:var(--ink-3)}
.search input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.search::before{content:"";position:absolute;left:13px;top:50%;width:11px;height:11px;border:2px solid var(--ink-3);
  border-radius:50%;transform:translateY(-62%);pointer-events:none}
.search::after{content:"";position:absolute;left:23px;top:50%;width:6px;height:2px;border-radius:2px;background:var(--ink-3);
  transform:rotate(45deg) translateY(-1px);transform-origin:0 0;pointer-events:none}
.q-clear{position:absolute;right:6px;top:50%;transform:translateY(-50%);height:26px;padding:0 10px;border-radius:999px;
  border:none;background:var(--slate-bg);color:var(--ink-2);font-size:11.5px;line-height:1;cursor:pointer}
.q-clear:hover{color:var(--ink)}
.icon-btn{height:36px;padding:0 13px;border-radius:999px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12.5px;line-height:1;cursor:pointer;white-space:nowrap;flex:0 0 auto;
  transition:border-color .15s,color .15s}
.icon-btn:hover{border-color:var(--accent);color:var(--accent-ink)}

/* ---------- 头部 ---------- */
.hero{background:linear-gradient(135deg,#0c1a25 0%,#0f2f2d 60%,#16554c 100%);color:#eaf2f0;
  border-radius:20px;padding:32px 34px 28px;box-shadow:var(--shadow);position:relative;overflow:hidden}
.hero::after{content:"";position:absolute;right:-70px;top:-90px;width:320px;height:320px;border-radius:50%;
  background:radial-gradient(circle at 40% 40%, rgba(120,220,203,.24), rgba(120,220,203,0) 68%)}
.eyebrow{font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:#8fc7bc;margin:0 0 10px}
.hero h1{margin:0;font-size:30px;letter-spacing:.04em;font-weight:650;color:#f4faf8}
.hero .sub{margin:8px 0 0;color:#a9c6c0;font-size:13.5px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:18px;position:relative;z-index:1}
.chip{font-size:12px;padding:4px 11px;border-radius:999px;background:rgba(255,255,255,.09);
  border:1px solid rgba(255,255,255,.16);color:#d8eae6;white-space:nowrap}
.chip b{font-weight:600;color:#fff}
/* 口径标签可折叠：折叠后只留一行精简说明（关注课题 + 主要解读口径），其余口径点开即可查看 */
.hero-meta{margin-top:18px;position:relative;z-index:1}
.hero-meta .chips{margin-top:0}
.chips-brief{margin:0;font-size:12.5px;line-height:1.7;color:#b9d3cd;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer}
.chips-brief b{font-weight:600;color:#fff}
.hero-meta.chips-off .chips{display:none}
.hero-meta:not(.chips-off) .chips-brief{display:none}
.chips-toggle{margin-top:10px;display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 11px;border-radius:999px;
  border:1px solid rgba(255,255,255,.22);background:rgba(255,255,255,.07);color:#cfe4df;font-size:11.5px;line-height:1;cursor:pointer;
  transition:background .15s,border-color .15s,color .15s}
.chips-toggle:hover{background:rgba(255,255,255,.14);border-color:rgba(255,255,255,.4);color:#fff}
.chips-toggle:focus-visible{outline:2px solid #8fc7bc;outline-offset:2px}

/* ---------- 指标卡 ---------- */
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:15px 17px 13px;
  box-shadow:var(--shadow);position:relative;transition:transform .15s, box-shadow .15s, border-color .15s}
.stat .k{font-size:11.5px;letter-spacing:.06em;color:var(--ink-3);margin:0 0 2px}
.stat .v{font-size:26px;font-weight:680;line-height:1.2;font-variant-numeric:tabular-nums}
.stat .v small{font-size:12px;font-weight:500;color:var(--ink-3);margin-left:3px}
.stat .d{font-size:12px;color:var(--ink-2);margin-top:2px}
.stat.s1{border-top:3px solid var(--accent)}
.stat.s2{border-top:3px solid #6b7f95}
.stat.s3{border-top:3px solid #b08a4a}
.stat.s4{border-top:3px solid #c9ced6}
.stat[data-filter]{cursor:pointer}
.stat[data-filter]:hover{transform:translateY(-2px);box-shadow:var(--shadow-hover);
  border-color:color-mix(in srgb,var(--accent) 45%, var(--line))}
.stat[data-filter]:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.stat[data-filter].on{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring), var(--shadow)}
.stat[data-filter] .d::after{content:" · 点击筛选";color:var(--accent-ink)}
.stat[data-filter].on .d::after{content:" · 筛选中";font-weight:600}

/* ---------- 筛选工具栏 ---------- */
.toolbar{position:sticky;top:var(--tb-real, var(--tb-h));z-index:40;margin:16px 0 0;padding:10px 12px;
  background:var(--bg);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}
.tb-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tb-row + .tb-row{margin-top:8px;padding-top:8px;border-top:1px solid var(--line-2)}
.seg{display:inline-flex;padding:3px;border-radius:10px;background:var(--slate-bg);gap:2px}
.seg button{border:none;background:transparent;color:var(--ink-2);font-size:12.5px;line-height:1;padding:7px 12px;
  border-radius:8px;cursor:pointer;white-space:nowrap;transition:background .15s,color .15s}
.seg button:hover{color:var(--ink)}
.seg button.on{background:var(--card);color:var(--accent-ink);font-weight:640;box-shadow:0 1px 3px rgba(0,0,0,.14)}
.ctl{display:flex;align-items:center;gap:8px;margin-left:auto;flex-wrap:wrap}
.sel{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--ink-3);white-space:nowrap}
.sel select{height:32px;padding:0 26px 0 10px;border-radius:9px;border:1px solid var(--line);background:var(--card);
  color:var(--ink);font-size:12.5px;line-height:1;cursor:pointer;outline:none;appearance:none;-webkit-appearance:none;
  background-image:linear-gradient(45deg,transparent 50%,var(--ink-3) 50%),linear-gradient(135deg,var(--ink-3) 50%,transparent 50%);
  background-position:calc(100% - 14px) 14px,calc(100% - 10px) 14px;background-size:4px 4px,4px 4px;background-repeat:no-repeat}
.sel select:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.fav{display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 11px;border-radius:9px;border:1px solid var(--line);
  background:var(--card);font-size:12.5px;color:var(--ink-2);cursor:pointer;user-select:none;white-space:nowrap;
  transition:border-color .15s,color .15s,background .15s}
.fav input{accent-color:var(--accent);margin:0;width:14px;height:14px;cursor:pointer}
.fav b{font-size:11px;font-weight:650;min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--slate-bg);
  color:var(--ink-2);display:inline-grid;place-items:center;font-variant-numeric:tabular-nums}
.fav:has(input:checked){border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.markseg{display:inline-flex;flex-wrap:wrap;gap:6px}
.markseg button{display:inline-flex;align-items:center;gap:5px;height:30px;padding:0 11px;border-radius:999px;border:1px solid var(--line);
  background:var(--card);color:var(--ink-2);font-size:12.5px;line-height:1;cursor:pointer;white-space:nowrap;
  transition:border-color .15s,color .15s,background .15s}
.markseg button:hover{border-color:var(--accent);color:var(--accent-ink)}
.markseg button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.markseg button b{font-size:11px;font-weight:650;min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--slate-bg);
  color:var(--ink-2);display:inline-grid;place-items:center;font-variant-numeric:tabular-nums}
.markseg button.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:640}
.markseg button.on b{background:rgba(255,255,255,.24);color:#fff}
.markseg button[data-mark="worth"].on{background:#9a6a12;border-color:#9a6a12}
.markseg button[data-mark="irrelevant"].on{background:#a23b3b;border-color:#a23b3b}
.markseg button[data-mark="todo"]{border-color:color-mix(in srgb,#6b4bb8 40%,var(--line))}
.markseg button[data-mark="todo"].on{background:#6b4bb8;border-color:#6b4bb8;color:#fff}
.markseg button[data-mark="todo"].on b{background:rgba(255,255,255,.24);color:#fff}
.mark-io{margin-left:auto;display:flex;align-items:center;gap:6px}
/* 文献类型筛选行：只看综述 / 只看论著 */
.seg-lab{font-size:12px;color:var(--ink-3);white-space:nowrap;flex:0 0 auto}
.tb-ptype .seg button[data-pt="review"].on{background:var(--accent);color:#fff}
.tb-ptype .seg button[data-pt="article"].on{background:var(--accent);color:#fff}
.result{font-size:12.5px;color:var(--ink-2);font-variant-numeric:tabular-nums}
.reset{height:26px;padding:0 10px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font-size:11.5px;line-height:1;cursor:pointer}
.reset:hover{border-color:var(--accent);color:var(--accent-ink)}
.tb-toggle{display:inline-flex;align-items:center;gap:3px;flex:0 0 auto;white-space:nowrap}
.toolbar.tb-collapsed .tb-row:not(.tb-sub){display:none}
.toolbar.tb-collapsed .tb-sub{margin-top:0;padding-top:0;border-top:none}
.sync-pill{display:inline-flex;align-items:center;gap:6px;height:26px;padding:0 10px;border-radius:999px;
  border:1px solid var(--line);background:var(--card);color:var(--ink-3);font-size:11.5px;line-height:1;
  cursor:pointer;white-space:nowrap;margin-left:auto;flex:0 0 auto;transition:border-color .15s,color .15s}
.sync-pill:hover{border-color:var(--accent);color:var(--accent-ink)}
.sync-pill:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.sync-pill .dot{width:7px;height:7px;border-radius:50%;background:var(--ink-3);flex:none}
.sync-pill[data-state="ok"]{color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent) 35%,var(--line))}
.sync-pill[data-state="ok"] .dot{background:#2e9e6b}
.sync-pill[data-state="busy"] .dot{background:#d79a1e;animation:syncPulse 1s ease-in-out infinite}
.sync-pill[data-state="offline"] .dot{background:#b05555}
@keyframes syncPulse{0%,100%{opacity:1}50%{opacity:.3}}
.hint{font-size:11.5px;color:var(--ink-3);white-space:nowrap}
kbd{font:11px/1 ui-monospace,SFMono-Regular,Consolas,monospace;padding:2px 5px;border-radius:5px;border:1px solid var(--line);
  background:var(--slate-bg);color:var(--ink-2)}

.nav{display:flex;flex-wrap:wrap;gap:8px;margin:16px 2px 0}
.nav a{font-size:12.5px;padding:5px 12px;border-radius:999px;background:var(--card);border:1px solid var(--line);
  color:var(--ink-2);transition:border-color .15s,color .15s}
.nav a:hover{color:var(--accent-ink);border-color:var(--accent);border-bottom-color:var(--accent)}

/* ---------- 课题切换标签（吸顶：桌面在工具栏下方，手机端可收起为单行） ---------- */
.ttabs{position:sticky;top:var(--stick, 150px);z-index:39;display:flex;gap:6px;margin:8px 0 0;padding:4px;
  background:var(--slate-bg);border-radius:14px;box-shadow:0 2px 10px rgba(0,0,0,.06);
  overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none;-webkit-overflow-scrolling:touch}
.ttabs::-webkit-scrollbar{display:none}
.ttab{flex:0 0 auto;display:inline-flex;align-items:center;gap:8px;border:none;background:transparent;color:var(--ink-2);
  font-size:13.5px;font-weight:560;line-height:1;padding:10px 14px;border-radius:11px;cursor:pointer;white-space:nowrap;
  transition:background .15s,color .15s,box-shadow .15s,opacity .15s}
.ttab:hover{color:var(--ink);background:color-mix(in srgb,var(--card) 55%,transparent)}
.ttab:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.ttab.on{background:var(--card);color:var(--accent-ink);font-weight:660;box-shadow:0 1px 4px rgba(0,0,0,.14)}
.ttab .tt-b{font-size:11.5px;font-weight:640;line-height:1;padding:3px 7px;border-radius:999px;background:var(--card);
  color:var(--ink-2);font-variant-numeric:tabular-nums;min-width:24px;text-align:center;
  box-shadow:inset 0 0 0 1px var(--line)}
.ttab.on .tt-b{background:var(--accent-bg);color:var(--accent-ink);
  box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 35%,transparent)}
.ttab.is-dim{opacity:.45}
.ttab.has-hit:not(.on) .tt-b{background:var(--accent);color:#fff;box-shadow:none}
.ttab[data-topic="all"]{color:var(--accent-ink)}
.ttab[data-topic="all"]:not(.on){box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 26%,transparent)}
.tt-sel{display:none}
/* 手机端课题下拉（放在筛选工具栏的吸顶行内，桌面端隐藏） */
.tb-topic{display:none}

/* ---------- 章节 ---------- */
section{margin-top:34px;scroll-margin-top:calc(var(--stick-all, var(--stick, 190px)) + 14px)}
.sec-head{display:flex;align-items:baseline;gap:12px;padding-bottom:10px;border-bottom:2px solid var(--ink);margin-bottom:6px}
.sec-num{font-size:12px;font-weight:700;letter-spacing:.14em;color:var(--accent);font-variant-numeric:tabular-nums}
.sec-title{font-size:19px;font-weight:660;margin:0;letter-spacing:.01em}
.sec-topic{display:inline-flex;align-items:center;height:21px;padding:0 9px;margin-right:8px;border-radius:999px;
  background:var(--accent-bg);color:var(--accent-ink);font-size:11.5px;font-weight:640;letter-spacing:.02em;
  vertical-align:middle;white-space:nowrap}
.sec-count{margin-left:auto;font-size:12.5px;color:var(--ink-3);white-space:nowrap;font-variant-numeric:tabular-nums}
.sec-desc{font-size:12.5px;color:var(--ink-3);margin:6px 0 16px}
.empty{font-size:13px;color:var(--ink-3);padding:18px;border:1px dashed var(--line);border-radius:var(--radius);text-align:center}
/* 初始无课题时的「开始使用」说明卡（独立版首次运行示例简报） */
.setup-guide{margin-top:26px}
.setup-guide .guide-card{padding:18px 22px 16px;line-height:1.8}
.setup-guide .guide-h{display:block;font-size:13.5px;color:var(--ink);margin:14px 0 6px}
.setup-guide .guide-h:first-child{margin-top:0}
.setup-guide .guide-list{margin:0;padding-left:1.35em;font-size:13px;color:var(--ink-2)}
.setup-guide .guide-list li{margin:0 0 4px}
.setup-guide .guide-list li b{color:var(--ink);font-weight:620}
.setup-guide .guide-p{margin:0;font-size:13px;color:var(--ink-2)}
.no-results{margin-top:28px;padding:30px 18px;background:var(--card)}
.link-btn{border:none;background:none;padding:0;color:var(--accent-ink);font-size:inherit;cursor:pointer;border-bottom:1px solid currentColor}
.no-res-other{display:block;margin-top:8px;color:var(--accent-ink);font-size:12.5px}
.runwarn{margin:14px 0 0;padding:10px 14px;border-radius:12px;border:1px solid color-mix(in srgb,var(--danger) 45%,var(--line));
  background:color-mix(in srgb,var(--danger) 8%,var(--card));color:var(--ink);font-size:13px;line-height:1.6}
.runwarn b{color:var(--danger)}
.runwarn code{font-size:12px}
.verbar{margin:14px 0 0;display:flex;align-items:center;gap:8px;padding:9px 12px;border-radius:12px;
  border:1px solid color-mix(in srgb,var(--accent) 40%,var(--line));background:var(--accent-bg);
  color:var(--accent-ink);font-size:13px;line-height:1.5}
.verbar span{flex:1 1 auto;min-width:0}
.verbar button{flex:0 0 auto;height:28px;padding:0 12px;border-radius:999px;border:1px solid currentColor;
  background:transparent;color:inherit;font:600 12px/1 inherit;cursor:pointer}

/* ---------- 主要解读卡片 ---------- */
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:20px 22px 16px;
  margin:14px 0;box-shadow:var(--shadow);break-inside:avoid;page-break-inside:avoid;
  transition:transform .16s ease, box-shadow .16s ease, border-color .16s ease}
.card.item{cursor:pointer}
.card.item:hover{transform:translateY(-2px);box-shadow:var(--shadow-hover);
  border-color:color-mix(in srgb,var(--accent) 38%, var(--line))}
.card.item:active{transform:translateY(0)}
.card.item:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.card-top{display:flex;gap:12px;align-items:flex-start}
.idx{flex:0 0 auto;width:30px;height:30px;border-radius:9px;background:var(--slate-bg);color:var(--ink-2);
  display:grid;place-items:center;font-size:13px;font-weight:660;font-variant-numeric:tabular-nums;margin-top:1px}
.card h3{margin:0;font-size:16.5px;line-height:1.42;font-weight:640;letter-spacing:.005em;flex:1 1 auto}
.rel{flex:0 0 auto;font-size:11.5px;font-weight:640;padding:3px 9px;border-radius:999px;white-space:nowrap;margin-top:1px}
.rel-5{background:var(--accent);color:#fff}
.rel-4{background:var(--accent-bg);color:var(--accent-ink);border:1px solid color-mix(in srgb, var(--accent) 35%, transparent)}
.rel-3{background:var(--slate-bg);color:var(--ink-2);border:1px solid var(--line)}
.rel-low{background:transparent;color:var(--ink-3);border:1px dashed var(--line)}
.bm{flex:0 0 auto;width:28px;height:28px;border-radius:8px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-3);font-size:15px;line-height:1;cursor:pointer;display:inline-grid;place-items:center;padding:0;
  transition:color .15s,border-color .15s,background .15s,transform .12s}
.bm:hover{color:#b47a00;border-color:#e6c27a;background:var(--amber-bg);transform:scale(1.06)}
.bm.on{color:#b47a00;border-color:#e6c27a;background:var(--amber-bg)}
.bm:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
/* 阅读标记：已读 / 值得读 / 不相关 */
.marks{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:12px 0 0 44px}
.mk{display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 10px;border-radius:8px;border:1px solid var(--line);
  background:var(--card);color:var(--ink-2);font-size:11.5px;line-height:1;cursor:pointer;white-space:nowrap;
  transition:border-color .15s,color .15s,background .15s}
.mk:hover{border-color:var(--accent);color:var(--accent-ink)}
.mk:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.mk.on[data-mk="read"]{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 45%, transparent);color:var(--accent-ink);font-weight:640}
.mk.on[data-mk="worth"]{background:var(--amber-bg);border-color:color-mix(in srgb,var(--amber) 45%, var(--line));color:var(--amber);font-weight:640}
.mk.on[data-mk="irrelevant"]{background:color-mix(in srgb,var(--danger) 10%, var(--card));border-color:color-mix(in srgb,var(--danger) 45%, var(--line));color:var(--danger);font-weight:640}
/* 手动相关性评分（我的评分 1–5，5 分最高，再点一次取消；与模型相关性分开保存） */
.score{display:inline-flex;align-items:center;gap:3px;margin-left:2px;padding-left:8px;border-left:1px solid var(--line-2)}
.score-k{font-size:11.5px;color:var(--ink-3);margin-right:2px;white-space:nowrap}
.sc{display:inline-grid;place-items:center;min-width:24px;height:24px;padding:0 5px;border-radius:7px;border:1px solid var(--line);
  background:var(--card);color:var(--ink-2);font:600 12px/1 inherit;cursor:pointer;font-variant-numeric:tabular-nums;
  transition:border-color .15s,color .15s,background .15s}
.sc:hover{border-color:var(--amber);color:var(--amber)}
.sc:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.sc.on{background:var(--amber);border-color:var(--amber);color:var(--card);font-weight:700}
.mscore{flex:0 0 auto;display:inline-flex;align-items:center;gap:2px;font-size:11px;font-weight:600;line-height:1;
  padding:3px 8px;border-radius:999px;background:var(--amber-bg);color:var(--amber);
  border:1px solid color-mix(in srgb,var(--amber) 45%,var(--line));white-space:nowrap}
.mscore b{font-size:12px;font-weight:700;font-variant-numeric:tabular-nums}
.mscore[hidden]{display:none !important}
/* 打印 / 导出 PDF 专用：阅读标记徽标与汇总（屏幕上隐藏，由 JS 按手动标记填充，打印时显示） */
.imk{display:none}
.pmsum{display:none}
.reader-bar .score{border-left:none;margin-left:0;padding-left:0;gap:4px}
.reader-bar .sc{min-width:28px;height:30px;font-size:12.5px}
.reader-bar .score-k{font-size:12px}
.item.is-irrel{opacity:.6}
.item.is-irrel:hover{opacity:.9}
.item.is-irrel h3,.item.is-irrel .t,.item.is-irrel .s{text-decoration:line-through;text-decoration-thickness:1px;
  text-decoration-color:color-mix(in srgb,var(--danger) 55%, transparent)}
/* 已读条目：主界面精简展示——只留序号、标题、期刊/日期与一个“✓ 已读”开关（可取消已读恢复完整信息），
   把作者单位、一句话、要点表、摘要、相关性与评分等都收起，减少已读文献占用的篇幅（仅屏幕，打印保持完整） */
@media screen{
.item.is-read{background:color-mix(in srgb,var(--card) 82%,var(--bg))}
.item.is-read:hover{transform:none;box-shadow:var(--shadow)}
.item.is-read h3,.item.is-read .t{color:var(--ink-2);font-weight:600}
.item.is-read .people,
.item.is-read .one,
.item.is-read .grid,
.item.is-read .abs,
.item.is-read .abs-missing,
.item.is-read .s,
.item.is-read .why,
.item.is-read .mscore,
.item.is-read .rel,
.item.is-read .tag,
.item.is-read .score,
.item.is-read .bm,
.item.is-read .mk[data-mk="worth"],
.item.is-read .mk[data-mk="irrelevant"]{display:none}
.item.is-read .marks{margin-top:7px}
.item.is-read .marks .mk{height:22px;padding:0 8px;font-size:11px}
.item.is-read .card-foot,.item.is-read .l{margin-top:8px;padding-top:7px;font-size:12px}
}
.meta{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:center;margin:10px 0 0 44px;font-size:12.5px;color:var(--ink-2)}
.meta .j{font-weight:600;color:var(--ink)}
.tag{font-size:11.5px;padding:1.5px 8px;border-radius:6px;background:var(--slate-bg);color:var(--ink-2);white-space:nowrap;font-variant-numeric:tabular-nums}
.tag.if{background:var(--accent-bg);color:var(--accent-ink);font-weight:620}
.tag.top{background:var(--amber-bg);color:var(--amber);font-weight:620}
.tag.tp{background:transparent;color:var(--ink-2);font-weight:620;box-shadow:inset 0 0 0 1px var(--line)}
.meta .ids{color:var(--ink-3);margin-left:auto;font-variant-numeric:tabular-nums;white-space:nowrap}
/* 作者与单位：列表显示精简信息（前 3 位作者 + 第一单位），详情页与打印展开完整列表 */
.people{margin:10px 0 0 44px;font-size:12.8px;line-height:1.62;color:var(--ink-2)}
.people .pp{display:flex;gap:8px;align-items:flex-start}
.people .pp + .pp{margin-top:3px}
.people .pk{flex:none;font-size:11px;line-height:18px;padding:0 6px;margin-top:1px;border:1px solid var(--line);border-radius:5px;
  background:var(--slate-bg);color:var(--ink-3);white-space:nowrap}
.people .pv{min-width:0;overflow-wrap:anywhere}
.people .full{display:none}
.people.ppb{display:flex;flex-wrap:wrap;align-items:center;gap:2px 12px;margin:6px 0 0;font-size:12.4px;line-height:1.6}
.people.ppb .pgrp{display:flex;align-items:center;gap:6px;min-width:0;max-width:100%}
.people.ppb .pv{flex:0 1 auto;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.one{margin:14px 0 0 44px;padding:11px 14px;background:var(--accent-bg);border-left:3px solid var(--accent);
  border-radius:0 9px 9px 0;font-size:14.5px;color:var(--ink);font-weight:520;line-height:1.6}
.grid{display:grid;grid-template-columns:112px 1fr;gap:7px 14px;margin:14px 0 0 44px;font-size:13.6px}
.grid dt{color:var(--ink-3);font-size:12.5px;letter-spacing:.03em;padding-top:1px}
.grid dd{margin:0;color:var(--ink-2)}
.grid dd ul{margin:0;padding-left:16px}
.grid dd li{margin:0 0 2px}
.grid dd li::marker{color:var(--accent)}
/* 原文摘要（主要解读附带，屏幕端可折叠，打印与详情页始终展开） */
.abs{margin:14px 0 0 44px;border:1px solid var(--line);border-radius:10px;
  background:color-mix(in srgb,var(--slate-bg) 55%, var(--card));overflow:hidden}
.abs-head{display:flex;align-items:center;gap:8px;width:100%;padding:8px 12px;border:none;background:transparent;
  color:var(--ink-2);font-size:12.5px;line-height:1.4;cursor:pointer;text-align:left}
.abs-head:hover{background:color-mix(in srgb,var(--accent-bg) 40%, transparent)}
.abs-head:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.abs-title{font-weight:640;color:var(--ink);letter-spacing:.02em}
.abs-src{font-size:11px;padding:1px 6px;border-radius:5px;background:var(--slate-bg);color:var(--ink-3);border:1px solid var(--line)}
.abs-toggle-txt{margin-left:auto;font-size:12px;color:var(--accent-ink);font-weight:620;white-space:nowrap}
.abs-body{padding:0 14px 12px;border-top:1px dashed var(--line)}
.abs-body p{margin:10px 0 0;font-size:13px;line-height:1.72;color:var(--ink-2);white-space:pre-line;word-break:break-word}
.abs-missing{margin:12px 0 0 44px;font-size:12px;color:var(--ink-3)}
.card-foot{display:flex;gap:12px;align-items:center;margin:14px 0 0 44px;padding-top:10px;border-top:1px solid var(--line-2);font-size:12.5px;flex-wrap:wrap}
.card-foot .why{color:var(--ink-3);flex:1 1 220px;min-width:0}
.card-foot a{margin-left:0;white-space:nowrap}
.more{color:var(--accent-ink);font-weight:620;font-size:12px;white-space:nowrap}
.card.item:hover .more{text-decoration:underline}
.cats{display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap}
.go{display:inline-flex;align-items:center;gap:3px;padding:2px 11px;border-radius:999px;background:var(--accent);color:#fff !important;font-weight:600;font-size:12px;border-bottom:none !important}
.go:hover{filter:brightness(1.08)}
.go-l{font-weight:600}

/* ---------- 补充阅读列表 ---------- */
.briefs{border:1px solid var(--line);border-radius:var(--radius);background:var(--card);overflow:hidden;box-shadow:var(--shadow)}
.brief{display:grid;grid-template-columns:24px 1fr;gap:0 12px;padding:13px 18px;border-bottom:1px solid var(--line-2);
  transition:background .12s}
.brief:last-child{border-bottom:none}
.brief.item{cursor:pointer}
.brief.item:hover{background:color-mix(in srgb,var(--accent-bg) 55%, var(--card))}
.brief.item:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.brief>div{min-width:0}
.brief .n{font-size:12px;color:var(--ink-3);font-variant-numeric:tabular-nums;padding-top:2px;text-align:right}
.brief .t{font-size:14px;font-weight:600;line-height:1.45;color:var(--ink)}
.brief .m{display:flex;flex-wrap:wrap;gap:4px 7px;align-items:center;margin-top:5px;font-size:12px;color:var(--ink-2)}
.brief .m .j{font-weight:600}
.brief .m .bm{width:24px;height:24px;font-size:13px;border-radius:7px;margin-top:-2px}
.brief .s{margin-top:5px;font-size:13.2px;color:var(--ink-2)}
.brief .l{margin-top:4px;font-size:12px;color:var(--ink-2)}
.badge-why{font-size:11px;color:var(--ink-3);border:1px solid var(--line);border-radius:6px;padding:0 6px;white-space:nowrap}
.brief .marks{margin:7px 0 0}
.brief .abs{margin:8px 0 0;border-radius:9px}
.brief .abs-head{padding:6px 10px;font-size:12px}
.brief .abs-body{padding:0 12px 10px}
.brief .abs-body p{font-size:12.6px;line-height:1.68}
.brief .abs-missing{margin:7px 0 0}

/* ---------- 附录 ---------- */
.appx{font-size:13px;color:var(--ink-2)}
.appx li{margin:8px 0}
.appx .pm{color:var(--ink-3);font-variant-numeric:tabular-nums}
.appx .marks{display:inline-flex;margin:0 0 0 8px;vertical-align:middle}
.appx .abs{margin:8px 0 2px;border-radius:9px}
.appx .abs-head{padding:5px 10px;font-size:11.5px}
.appx .abs-body{padding:0 12px 9px}
.appx .abs-body p{font-size:12.4px;line-height:1.66}
.appx .abs-missing{margin:6px 0 2px}

/* ---------- 详情阅读视图 ---------- */
.reader{position:fixed;inset:0;z-index:70;background:var(--bg);overflow-y:auto;overscroll-behavior:contain}
.reader[hidden]{display:none}
.reader-bar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:10px;padding:10px 18px;
  background:color-mix(in srgb,var(--bg) 90%, transparent);-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);
  border-bottom:1px solid var(--line)}
.back{display:inline-flex;align-items:center;gap:6px;height:36px;padding:0 15px;border-radius:999px;border:1px solid var(--accent);
  background:var(--accent);color:#fff;font-size:13px;line-height:1;font-weight:640;cursor:pointer;white-space:nowrap;
  transition:filter .15s, transform .12s}
.back:hover{filter:brightness(1.08)}
.back:active{transform:scale(.97)}
.back:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.rb-title{font-size:13px;color:var(--ink-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:1;min-width:0}
.rbm{width:auto;height:32px;padding:0 12px;border-radius:999px;font-size:12.5px;display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.reader-bar .mk{height:32px;padding:0 12px;border-radius:999px;font-size:12.5px;flex:0 0 auto}
.zbtn{flex:0 0 auto;display:inline-flex;align-items:center;gap:5px;height:32px;padding:0 12px;border-radius:999px;
  border:1px solid var(--line);background:var(--card);color:var(--ink-2);font-size:12.5px;line-height:1;cursor:pointer;
  white-space:nowrap;transition:border-color .15s,color .15s,background .15s}
.zbtn:hover{border-color:var(--accent);color:var(--accent-ink)}
.zbtn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.zbtn:disabled{opacity:.55;cursor:default}
.zbtn.done{border-color:color-mix(in srgb,var(--accent) 40%,var(--line));color:var(--accent-ink);background:var(--accent-bg)}
.reader-body{max-width:820px;margin:0 auto;padding:30px 22px 44px}
.in-reader .more{display:none}
.reader-body .card{box-shadow:none;border:none;background:transparent;padding:0;margin:0;cursor:auto;transform:none !important}
.reader-body .card:hover{box-shadow:none}
.reader-body .card-top{gap:14px}
.reader-body .idx{width:34px;height:34px;font-size:14px;border-radius:10px}
.reader-body h3{font-size:25px;line-height:1.38;letter-spacing:.005em}
.reader-body .rel{font-size:12.5px;padding:4px 11px;margin-top:3px}
.reader-body .meta{margin:14px 0 0 48px;font-size:13.5px;gap:7px 9px}
.reader-body .people{margin:14px 0 0 48px;font-size:14px;line-height:1.75}
.reader-body .people .short{display:none}
.reader-body .people .full{display:inline}
.reader-body .people .pp + .pp{margin-top:6px}
.reader-body .people .pk{font-size:12px;line-height:20px;margin-top:2px}
.reader-body .people.ppb{display:block;margin:16px 0 0;font-size:13.5px}
.reader-body .people.ppb .pgrp{display:inline}
.reader-body .people.ppb .pv{display:inline;white-space:normal;overflow:visible}
.reader-body .people.ppb .pk{display:inline-block;margin:2px 5px 0 0;vertical-align:1px}
.reader-body .people.ppb .pgrp + .pgrp .pk{margin-left:4px}
.reader-body .one{margin:20px 0 0 48px;font-size:17px;padding:14px 18px;border-left-width:4px;line-height:1.7}
.reader-body .grid{margin:20px 0 0 48px;grid-template-columns:106px 1fr;gap:12px 18px;font-size:15px;line-height:1.75}
.reader-body .grid dt{font-size:13px;padding-top:2px}
.reader-body .card-foot{margin:22px 0 0 48px;padding-top:16px;font-size:13.5px}
.reader-body .card-foot .go{font-size:13px;padding:5px 15px}
.reader-body .abs{margin:22px 0 0 48px;border-radius:12px}
.reader-body .abs-head{padding:10px 14px;font-size:13.5px;cursor:default;pointer-events:none}
.reader-body .abs-body{padding:0 16px 15px}
.reader-body .abs-body p{font-size:14.6px;line-height:1.8;margin-top:12px}
.reader-body .abs-missing{margin:18px 0 0 48px;font-size:13px}
.reader-body .brief{display:block;padding:0;border:none;background:transparent;cursor:auto}
.reader-body .brief:hover{background:transparent}
.reader-body .brief .n{display:none}
.reader-body .brief .t{font-size:24px;line-height:1.4;font-weight:660}
.reader-body .brief .m{margin-top:14px;font-size:13.5px;gap:7px 9px}
.reader-body .brief .m .rel{margin-left:0 !important}
.reader-body .brief .s{margin-top:20px;font-size:17px;line-height:1.7;padding:14px 18px;background:var(--accent-bg);
  border-left:4px solid var(--accent);border-radius:0 10px 10px 0;color:var(--ink)}
.reader-body .brief .l{margin-top:20px;padding-top:16px;border-top:1px solid var(--line-2);font-size:13.5px}
.reader-body .brief .go-l{display:inline-flex;align-items:center;padding:4px 14px;border-radius:999px;background:var(--accent);
  color:#fff !important;font-weight:600;font-size:13px;border-bottom:none;margin-right:6px}
.reader-body .brief .abs{margin:22px 0 0;border-radius:12px}
.reader-body .brief .abs-head{padding:10px 14px;font-size:13.5px;cursor:default;pointer-events:none}
.reader-body .brief .abs-body{padding:0 16px 15px}
.reader-body .brief .abs-body p{font-size:14.6px;line-height:1.8;margin-top:12px}
.reader-body .brief .abs-missing{margin:20px 0 0;font-size:13px}
.reader-foot{max-width:820px;margin:0 auto;padding:4px 22px 60px;display:flex;align-items:center;justify-content:space-between;gap:10px}
.reader-foot button{height:36px;padding:0 14px;border-radius:999px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12.5px;line-height:1;cursor:pointer;white-space:nowrap;transition:border-color .15s,color .15s}
.reader-foot button:hover:not(:disabled){border-color:var(--accent);color:var(--accent-ink)}
.reader-foot button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.reader-foot button:disabled{opacity:.38;cursor:not-allowed}
.reader-foot .pos{font-size:12px;color:var(--ink-3);font-variant-numeric:tabular-nums}

/* ---------- 返回顶部 / 提示 ---------- */
.totop{position:fixed;right:22px;bottom:22px;z-index:45;display:inline-flex;align-items:center;gap:5px;height:40px;
  padding:0 15px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font-size:12.5px;line-height:1;font-weight:620;box-shadow:var(--shadow-hover);cursor:pointer;
  opacity:0;transform:translateY(10px);pointer-events:none;transition:opacity .2s,transform .2s,border-color .15s,color .15s}
.totop.show{opacity:1;transform:none;pointer-events:auto}
.totop:hover{border-color:var(--accent);color:var(--accent-ink)}
html.reader-open .totop{opacity:0 !important;pointer-events:none !important}
html.ft-open{overflow:hidden}
html.ft-open .totop{opacity:0 !important;pointer-events:none !important}
.toast{position:fixed;left:50%;bottom:26px;transform:translate(-50%,16px);background:var(--ink);color:var(--bg);
  font:13px/1.4 inherit;display:flex;align-items:center;gap:12px;padding:9px 16px;border-radius:999px;
  box-shadow:0 10px 30px rgba(0,0,0,.28);opacity:0;pointer-events:none;transition:opacity .2s,transform .2s;z-index:90;
  white-space:nowrap;max-width:88vw}
.toast.show{opacity:1;transform:translate(-50%,0)}
/* 宽屏侧栏停靠时：阅读器、进度条、返回顶部与提示条让出侧栏宽度 */
@media screen and (min-width:1000px){
  html.ai-open .reader{right:var(--ai-w)}
  /* 详情为右侧栏让出宽度后，顶栏按钮放不下时自动换行，避免出现横向滚动条 */
  html.ai-open .reader-bar{flex-wrap:wrap;row-gap:6px}
  html.ai-open .reader-bar .rb-title{flex:1 1 120px}
  html.ai-open .progress{right:var(--ai-w)}
  html.ai-open .totop{right:calc(var(--ai-w) + 22px)}
  html.ai-open .toast{left:calc(50% - var(--ai-w) / 2)}
  html.ai-open #aiBtn{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
  /* 宽屏停靠 AI 侧栏时：主界面与侧栏各自独立滚动（主列自己的滚动条在侧栏左侧，侧栏内部滚动条在最右） */
  html.ai-open{overflow:hidden}
  html.ai-open .shell{height:100vh;min-height:0;overflow:hidden}
  html.ai-open .main-col{height:100vh;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;scrollbar-gutter:stable}
  html.ai-open .ai{position:relative;top:auto}
}
/* 阅读页内嵌的原生网页窗口始终压在 HTML 之上：提示条移到右侧「我的标注」栏内显示，避免被遮挡 */
html.ft-open .toast{left:calc(100% - 160px);max-width:min(300px,88vw);white-space:normal;text-align:center;line-height:1.5}
@media screen and (min-width:1000px){
  html.ai-open.ft-open .toast{left:calc(100% - var(--ai-w) / 2);max-width:calc(var(--ai-w) - 32px)}
}
.toast.has-act{pointer-events:auto}
.toast>span{overflow:hidden;text-overflow:ellipsis;min-width:0}
.toast-act{border:none;background:transparent;color:inherit;font-weight:700;font-size:13px;line-height:1.4;padding:0;
  cursor:pointer;text-decoration:underline;text-underline-offset:3px;flex:0 0 auto}
.toast-act:focus-visible{outline:2px solid currentColor;outline-offset:2px;border-radius:4px}

footer{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);font-size:12px;color:var(--ink-3);line-height:1.75}
footer b{color:var(--ink-2);font-weight:600}

/* ---------- 页面骨架：主列 + 可停靠的 AI 侧栏 ---------- */
.shell{display:flex;align-items:flex-start;min-height:100vh}
.main-col{flex:1 1 auto;min-width:0}
/* AI 助手侧栏：宽屏时作为独立一列参与布局（主界面让出宽度，不遮挡）；窄屏退化为覆盖层 */
.ai{position:sticky;top:0;align-self:flex-start;flex:0 0 var(--ai-w);width:var(--ai-w);height:100vh;
  z-index:74;display:flex;flex-direction:column;
  background:var(--bg);border-left:1px solid var(--line)}
.ai[hidden]{display:none}
.ai-head{display:flex;align-items:center;gap:6px;padding:10px 12px;border-bottom:1px solid var(--line);flex:0 0 auto}
.ai-tabs{display:inline-flex;padding:3px;border-radius:10px;background:var(--slate-bg);gap:2px;margin-right:auto}
.ai-tabs button{border:none;background:transparent;color:var(--ink-2);font-size:13px;line-height:1;padding:7px 12px;border-radius:8px;cursor:pointer}
.ai-tabs button.on{background:var(--card);color:var(--accent-ink);font-weight:640;box-shadow:0 1px 3px rgba(0,0,0,.14)}
.ai-ico{width:32px;height:32px;border-radius:9px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font-size:14px;line-height:1;cursor:pointer;display:inline-grid;place-items:center;flex:0 0 auto;padding:0}
.ai-ico:hover{border-color:var(--accent);color:var(--accent-ink)}
.ai-pane{display:flex;flex-direction:column;flex:1;min-height:0;padding:10px 12px 12px;gap:8px}
.ai-pane[hidden]{display:none}
/* 课题助手内容较长：整个面板独立纵向滚动（聊天页仍由 .ai-log 独立滚动） */
#aiTopicPane{overflow-y:auto;overscroll-behavior:contain}
/* 子项按内容自然高度排列，避免被纵向 flex 压扁（textarea 曾因此缩成一行 22px） */
#aiTopicPane>*{flex:0 0 auto}
.ai-scope{display:inline-flex;padding:3px;border-radius:10px;background:var(--slate-bg);gap:2px;align-self:flex-start;flex:0 0 auto}
.ai-scope button{border:none;background:transparent;color:var(--ink-2);font-size:12.5px;line-height:1;padding:6px 11px;border-radius:8px;cursor:pointer}
.ai-scope button.on{background:var(--card);color:var(--accent-ink);font-weight:640;box-shadow:0 1px 3px rgba(0,0,0,.12)}
.ai-scope button:disabled{opacity:.45;cursor:default}
.ai-ctx{font-size:11.5px;color:var(--ink-3);line-height:1.5;padding:0 2px;overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;flex:0 0 auto}
.ai-log{flex:1;min-height:0;overflow-y:auto;display:flex;flex-direction:column;gap:10px;padding:4px 2px 6px;overscroll-behavior:contain}
.ai-empty{display:flex;flex-wrap:wrap;gap:8px;align-items:center;color:var(--ink-3);font-size:12.5px;padding:12px 2px}
.ai-empty b{width:100%;color:var(--ink-2);font-size:13px}
.ai-chip{border:1px solid var(--line);background:var(--card);color:var(--ink-2);border-radius:999px;padding:6px 12px;font-size:12.5px;cursor:pointer}
.ai-chip:hover{border-color:var(--accent);color:var(--accent-ink)}
.msg{max-width:94%;padding:9px 12px;border-radius:14px;font-size:13.5px;line-height:1.65;white-space:pre-wrap;word-break:break-word}
.msg.u{align-self:flex-end;background:var(--accent);color:#fff;border-bottom-right-radius:5px;white-space:pre-wrap}
.msg.a{align-self:flex-start;background:var(--card);border:1px solid var(--line);border-bottom-left-radius:5px;color:var(--ink)}
.msg.a.err{border-color:color-mix(in srgb,var(--danger) 45%,var(--line));color:var(--danger)}
.msg .meta{display:block;margin-top:6px;font-size:11px;color:var(--ink-3)}
.msg .src{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;padding-top:8px;border-top:1px dashed var(--line)}
.src-chip{border:1px solid var(--line);background:var(--slate-bg);color:var(--ink-2);border-radius:999px;padding:3px 9px;
  font-size:11.5px;cursor:pointer;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.src-chip:hover{border-color:var(--accent);color:var(--accent-ink)}
.pm-inline{border:none;background:var(--accent-bg);color:var(--accent-ink);border-radius:6px;padding:0 5px;font:inherit;
  font-size:.92em;cursor:pointer;line-height:1.5}
.pm-inline:hover{text-decoration:underline}
.ai-deep-row{display:inline-flex;align-items:center;gap:6px;align-self:flex-start;flex:0 0 auto;
  font-size:11.5px;color:var(--ink-2);cursor:pointer;line-height:1.4}
.ai-deep-row input{accent-color:var(--accent);width:14px;height:14px;margin:0}
.ai-form{display:flex;gap:8px;align-items:flex-end;flex:0 0 auto}
.ai-form textarea{flex:1;min-width:0;resize:none;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);
  font:13.5px/1.5 inherit;padding:9px 11px;outline:none;max-height:120px}
.ai-form textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-send,.ai-primary{height:38px;padding:0 16px;border-radius:11px;border:1px solid var(--accent);background:var(--accent);color:#fff;
  font-size:13px;font-weight:640;cursor:pointer;white-space:nowrap;flex:0 0 auto}
.ai-send:disabled,.ai-primary:disabled{opacity:.5;cursor:default}
.ai-note{font-size:11.5px;color:var(--ink-3);line-height:1.55;flex:0 0 auto}
.ai-topic-intro{font-size:12.5px;color:var(--ink-3);line-height:1.6}
.ai-lab{font-size:12.5px;color:var(--ink-2);font-weight:600}
#aiIdea{width:100%;resize:vertical;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);
  font:13.5px/1.6 inherit;padding:10px 12px;outline:none;flex:0 0 auto;min-height:120px}
#aiIdea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ai-mini{font-size:12px;color:var(--ink-3);line-height:1.5}
.ai-new-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;border:1px solid var(--line);border-radius:12px;padding:9px 10px;background:var(--card)}
.ai-new-row .ai-primary{height:34px;padding:0 14px;font-size:12.5px}
#aiProposeHint{font-size:12px;line-height:1.55;color:var(--amber);background:color-mix(in srgb,var(--amber) 10%,var(--card));
  border:1px solid color-mix(in srgb,var(--amber) 35%,var(--line));border-radius:10px;padding:7px 10px}
#aiProposeHint[hidden]{display:none}
.ai-proposal{display:flex;flex-direction:column;gap:9px;border-top:1px dashed var(--line);padding-top:10px}
.ai-proposal[hidden]{display:none}
.ai-field{display:flex;flex-direction:column;gap:3px}
.ai-field label{font-size:11.5px;color:var(--ink-3)}
.ai-field input,.ai-field textarea{width:100%;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);
  font:12.5px/1.55 inherit;padding:7px 9px;outline:none;resize:vertical}
.ai-field input:focus,.ai-field textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-field select{width:100%;height:34px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);
  font:12.5px/1.55 inherit;padding:0 8px;outline:none}
.ai-field select:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-field .ai-field-hint{font-size:11px;color:var(--ink-3);line-height:1.45}
/* 课题表单：中英转换控件 */
.tp-trans-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tp-trans-row>span{font-size:11px;color:var(--ink-3);white-space:nowrap}
.tp-trans-row select{height:26px;max-width:200px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink-2);
  font:11.5px/1.2 inherit;padding:0 6px;outline:none}
.tp-trans-row select:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.tp-trans-msg{font-size:11px;line-height:1.45;color:var(--ink-3)}
.tp-trans-msg.ok{color:var(--accent-ink)}
.tp-trans-msg.err{color:var(--danger)}
.tp-label-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tp-label-row label{flex:0 1 auto}
.tp-mini-btn{height:22px;padding:0 7px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font:11px/1 inherit;cursor:pointer;white-space:nowrap;line-height:1}
.tp-mini-btn:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.tp-mini-btn:active{transform:translateY(1px)}
.ai-opts{display:flex;flex-wrap:wrap;gap:6px 14px;padding:2px 0}
.ai-opts label{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ink-2);cursor:pointer;user-select:none}
.ai-opts input{accent-color:var(--accent);width:14px;height:14px;margin:0}
#tpBuiltHint{font-size:11.5px;line-height:1.5;color:var(--ink-3)}
#tpBuiltHint.err{color:var(--danger)}
.ai-adv{border:1px solid var(--line);border-radius:10px;padding:7px 10px;background:var(--card)}
.ai-adv summary{font-size:12px;color:var(--ink-2);cursor:pointer;font-weight:600;line-height:1.5}
.ai-adv[open] summary{margin-bottom:6px}
.ai-adv textarea{width:100%;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);
  font:12px/1.5 ui-monospace,Consolas,monospace;padding:7px 9px;outline:none;resize:vertical}
.ai-adv textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-adv .ai-mini{margin-top:4px}
.ai-grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ai-rationale{font-size:12.5px;color:var(--ink-2);line-height:1.6;background:var(--slate-bg);border-radius:10px;padding:9px 11px;white-space:pre-wrap}
.ai-testresult{font-size:12.5px;line-height:1.6;border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:var(--card)}
.ai-testresult[hidden]{display:none}
.ai-testresult .ok{color:var(--accent-ink);font-weight:640}
.ai-testresult .warn{color:var(--amber);margin-top:4px}
.ai-testresult ol{margin:8px 0 0;padding-left:18px}
.ai-testresult li{margin:5px 0}
.ai-testresult .tiny{font-size:11.5px;color:var(--ink-3)}
.ai-ok{height:38px;padding:0 16px;border-radius:11px;border:1px solid var(--accent);background:var(--card);color:var(--accent-ink);
  font-size:13px;font-weight:640;cursor:pointer}
.ai-ok:disabled{opacity:.45;cursor:default}
.ai-btn{color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent) 35%,var(--line))}
/* 课题助手：已有课题列表（可编辑 / 删除） */
.ai-topics{display:flex;flex-direction:column;gap:6px}
.ai-topics-head{display:flex;align-items:center;gap:8px}
.ai-topics-head b{font-size:12.5px;color:var(--ink);font-weight:660}
.ai-mini-btn{height:28px;padding:0 11px;border-radius:9px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font:12px/1 inherit;font-weight:600;cursor:pointer;white-space:nowrap;display:inline-flex;align-items:center;gap:3px}
.ai-mini-btn:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.ai-mini-btn:disabled{opacity:.5;cursor:default}
.ai-topic-list{display:flex;flex-direction:column;gap:6px}
.ai-topic-empty{font-size:12px;color:var(--ink-3);border:1px dashed var(--line);border-radius:10px;padding:10px;text-align:center}
.ai-topic-item{border:1px solid var(--line);border-radius:11px;padding:8px 10px;background:var(--card);display:flex;flex-direction:column;gap:5px}
.ai-topic-item.on{border-color:var(--accent);box-shadow:0 0 0 2px var(--ring);background:color-mix(in srgb,var(--accent-bg) 55%,var(--card))}
.ai-topic-head{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ai-topic-head b{font-size:13px;color:var(--ink);font-weight:660}
.ai-topic-head code{font-size:11px;color:var(--ink-3);word-break:break-all}
.ai-topic-tag{font-size:11px;line-height:1;padding:3px 7px;border-radius:999px;background:var(--slate-bg);color:var(--ink-2);white-space:nowrap}
.ai-topic-tag.pri{background:var(--accent-bg);color:var(--accent-ink)}
.ai-topic-focus{font-size:12px;color:var(--ink-2);line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ai-topic-acts{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ai-topic-acts button{height:26px;padding:0 10px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font:12px/1 inherit;font-weight:600;cursor:pointer}
.ai-topic-acts button:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.ai-topic-acts button.danger{color:var(--danger)}
.ai-topic-acts button.danger:hover{border-color:var(--danger);background:var(--danger);color:#fff}
.ai-topic-acts .ai-mini{font-size:11px}
.ai-edit-banner{font-size:12px;line-height:1.55;color:var(--accent-ink);background:var(--accent-bg);border:1px solid color-mix(in srgb,var(--accent) 30%,var(--line));
  border-radius:10px;padding:7px 10px}
.ai-edit-banner[hidden]{display:none}
/* 课题助手：列表视图与编辑子页面（编辑时整页切换到子页面，保存或返回后回到列表） */
.tp-view{display:flex;flex-direction:column;gap:8px;min-height:0}
.tp-view[hidden]{display:none}
#aiTopicPane .tp-view>*{flex:0 0 auto}
.tp-sub-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;position:sticky;top:0;z-index:3;
  margin:-10px -12px 0;padding:10px 12px 8px;background:var(--bg);border-bottom:1px solid var(--line)}
.tp-sub-head b{font-size:13px;color:var(--ink);font-weight:660;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tp-sub-head .ai-mini{margin-left:auto;text-align:right}
#tpEditView .ai-proposal{border-top:0;padding-top:0}
.ai-list-notice{font-size:12.5px;line-height:1.6;border:1px solid color-mix(in srgb,var(--accent) 30%,var(--line));
  border-radius:11px;padding:9px 11px;background:color-mix(in srgb,var(--accent-bg) 45%,var(--card))}
.ai-list-notice[hidden]{display:none}
.ai-list-notice .ok{color:var(--accent-ink);font-weight:640}
.ai-list-notice .tiny{font-size:11.5px;color:var(--ink-3);margin-top:4px}
.ai-field input[readonly]{background:var(--slate-bg);color:var(--ink-3)}
/* 立即收集文献并刷新简报 */
.ai-run{display:flex;flex-direction:column;gap:6px;border:1px solid var(--line);border-radius:12px;padding:10px;
  background:color-mix(in srgb,var(--accent-bg) 35%,var(--card));flex:0 0 auto}
.ai-run-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ai-run-head b{font-size:12.5px;color:var(--ink);font-weight:660}
.ai-run-head .ai-mini{margin-left:auto;text-align:right}
.ai-run-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ai-run-row .ai-primary{height:34px;padding:0 14px;font-size:12.5px}
.ai-run-row .ai-run-topic{height:34px;max-width:100%;padding:0 8px;border-radius:9px;border:1px solid var(--line);
  background:var(--card);color:var(--ink);font-size:12.5px;font-family:inherit}
.ai-run-hint{font-size:11.5px;line-height:1.55;color:var(--ink-3)}
.ai-run-ok{color:var(--accent-ink);font-weight:640}
.ai-run-err{color:var(--danger);font-weight:640}
.ai-run-cancel{border-color:var(--danger);color:var(--danger)}
.ai-run-cancel:hover{border-color:var(--danger);color:#fff;background:var(--danger)}
/* 云同步状态条（坚果云 / 华为云盘等网盘目录） */
.ai-cloud{display:flex;flex-direction:column;gap:5px;border:1px solid var(--line);border-radius:12px;padding:9px 11px;background:var(--card);flex:0 0 auto}
.ai-cloud[hidden]{display:none}
.ai-cloud-txt{font-size:12px;line-height:1.55;color:var(--ink-2)}
.ai-cloud-txt b{color:var(--ink);font-weight:660}
.ai-cloud-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ai-cloud-row .ai-mini{margin-right:auto}

/* ---------- 界面内全文阅读：主界面内嵌原网址 + 标注 ---------- */
/* .ft 是 <section>，必须显式 margin:0 抵消全局 section{margin-top:34px}，否则浮层整体下移露出下层详情工具栏 */
.ft{position:fixed;inset:0;z-index:72;margin:0;background:var(--bg);display:flex;flex-direction:column}
.ft[hidden]{display:none}
.ft-head{display:flex;align-items:center;gap:9px;flex-wrap:wrap;padding:10px 16px;border-bottom:1px solid var(--line);
  background:linear-gradient(180deg,var(--card),color-mix(in srgb,var(--card) 88%,var(--bg)));flex:0 0 auto}
.ft-head .ft-close{border-color:var(--line);font-weight:640}
.ft-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:auto}
.ft-actions .zbtn{height:30px;padding:0 11px;border-radius:999px;font-size:12px}
.ft-info{display:grid;grid-template-columns:auto 1fr;gap:6px 10px}
.ft-info b{color:var(--ink);font-weight:640}
.ft-title{font-size:15px;font-weight:680;letter-spacing:.01em;color:var(--ink);min-width:0;flex:1 1 220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ft-src{font-size:11px;color:var(--accent-ink);background:var(--accent-bg);border:1px solid var(--line);
  border-radius:999px;padding:3px 10px;flex:0 1 auto;max-width:34vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  font-family:inherit;line-height:1.3;cursor:pointer;appearance:none;-webkit-appearance:none;
  transition:border-color .15s,color .15s,background .15s}
.ft-src:hover{border-color:var(--accent);background:var(--card);color:var(--accent-ink)}
.ft-src:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.ft-src[hidden]{display:none}
.ft-head .zbtn{background:var(--card);color:var(--ink-2);border-color:var(--line);font-weight:600;transition:border-color .15s,color .15s,background .15s}
.ft-head .zbtn:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
/* 内嵌网页的浏览导航（后退 / 前进 / 刷新）放在顶栏内，始终位于原生网页窗之外，不会被遮挡 */
.ft-nav{display:inline-flex;align-items:center;gap:1px;padding:2px;border:1px solid var(--line);border-radius:999px;background:var(--card)}
.ft-nav button{height:24px;min-width:28px;padding:0 8px;border:none;border-radius:999px;background:transparent;color:var(--ink-2);
  font:600 12px/1 inherit;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:3px;transition:background .15s,color .15s}
.ft-nav button:hover{background:var(--accent-bg);color:var(--accent-ink)}
.ft-nav button:active{transform:scale(.96)}
.ft-nav button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
/* 原生内嵌网页窗顶部自带 30px 左右 Edge 自绘标题条（SetWindowRgn 无法裁掉它）：
   这里在顶栏与阅读区之间预留一条同色系「原生浏览器条带」，标题条正好落在条带内，
   不再上移压住顶栏按钮，也不会破坏阅读区与标注栏的边界 */
.ft-strip{display:none;flex:0 0 30px;height:30px;background:#f3f3f3}
.ft.embed-mode .ft-strip{display:block}
.ft.embed-mode.ft-clip .ft-strip{display:none}
@media screen and (min-width:1000px){
  html.ai-open .ft-strip{margin-right:var(--ai-w)}
}
.ft-status{font-size:12px;color:var(--ink-2);line-height:1.6;margin:8px 16px 0;padding:7px 11px;border:1px solid var(--line-2);
  border-radius:10px;background:var(--accent-bg);flex:0 0 auto}
.ft-status[hidden]{display:none}
.ft-tools{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:8px 18px 0;padding:6px 8px;border:1px solid var(--line-2);
  border-radius:10px;background:color-mix(in srgb,var(--card) 70%,var(--bg));flex:0 0 auto}
.ft-tools button.on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink)}
.ft-progress{height:3px;background:var(--line-2);flex:0 0 auto;overflow:hidden}
.ft-progress span{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--accent),#5cc8b8);transition:width .12s}
.ft-tools-label{font-size:11.5px;color:var(--ink-3);margin-right:4px;letter-spacing:.06em}
.ft-tools button{height:28px;padding:0 10px;border-radius:999px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font:12px/1 inherit;cursor:pointer;white-space:nowrap}
.ft-tools button:hover{border-color:var(--accent);color:var(--accent-ink)}
.ft-tools button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.ft-main{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 8px var(--ft-notes-w,320px)}
/* 网页区与标注栏之间的可拖动分割条（属于 HTML 层，位于原生网页窗之外，始终可点） */
.ft-split{position:relative;cursor:col-resize;background:var(--card);touch-action:none;outline:none}
.ft-split::before{content:"";position:absolute;left:3px;top:0;bottom:0;width:2px;border-radius:2px;background:var(--line-2);transition:background .15s}
.ft-split:hover::before,.ft-split.drag::before,.ft-split:focus-visible::before{background:var(--accent)}
.ft-col{position:relative;min-width:0;min-height:0;display:flex;flex-direction:column}
.ft-embed{flex:1 1 auto;min-height:200px;margin:10px 14px 14px 16px;border:1px solid var(--line);border-radius:14px;
  background:var(--card);overflow:hidden;box-shadow:0 8px 24px rgba(15,23,32,.05)}
.ft-embed[hidden]{display:none}
/* 内嵌原网页时：原生无边框网页窗贴合 #ftEmbed，这里去掉卡片留白/边框/圆角/阴影，
   让原网页直接铺满左栏、与顶栏和右侧标注栏齐边，不再呈现“浮在界面之上的卡片” */
.ft.embed-mode{background:var(--card)}
.ft.embed-mode .ft-embed{margin:0;border:none;border-radius:0;box-shadow:none;background:var(--bg)}
.ft.embed-mode .ft-embed-hint{visibility:hidden}
/* 自定义高度（拖动底部把手）：网页区按 --ft-embed-h 固定高度，下方留出同色空白区 */
.ft-custom-h .ft-embed{flex:0 0 auto;height:var(--ft-embed-h,auto);max-height:calc(100% - 9px)}
.ft-col-fill{display:none}
.ft-custom-h .ft-col-fill{display:block;flex:1 1 auto;min-height:0}
/* 网页区底部高度调整把手（始终位于网页窗矩形之下，不被遮挡） */
.ft-hgrip{display:none}
.ft.embed-mode .ft-hgrip{display:flex;flex:0 0 9px;height:9px;align-items:center;justify-content:center;cursor:row-resize;touch-action:none}
.ft-hgrip span{width:44px;height:3px;border-radius:3px;background:var(--line-2);transition:background .15s}
.ft-hgrip:hover span,.ft-hgrip.drag span{background:var(--accent)}
html.ft-drag-x,html.ft-drag-x *{cursor:col-resize !important;user-select:none !important}
html.ft-drag-y,html.ft-drag-y *{cursor:row-resize !important;user-select:none !important}
.ft-embed-hint{display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;
  padding:30px;text-align:center;color:var(--ink-3);font-size:13px;line-height:1.8}
.ft-embed-hint span{font-size:12px;color:var(--ink-3)}
.ft.hide-notes .ft-main{grid-template-columns:1fr}
.ft.hide-notes .ft-notes,.ft.hide-notes .ft-split{display:none}
.ft-text{overflow-y:auto;margin:10px 18px 18px;padding:30px clamp(20px,5vw,54px) 70px;
  white-space:pre-wrap;word-break:break-word;font-size:15px;line-height:1.85;
  color:var(--ink);outline:none;border-radius:14px;
  background:linear-gradient(180deg,color-mix(in srgb,var(--card) 96%,var(--accent-bg)),var(--card) 62%);
  box-shadow:inset 0 0 0 1px var(--line-2),0 8px 24px rgba(15,23,32,.04)}
.ft-text::selection{background:var(--accent);color:#fff}
.ft-mark{background:#fff0a8;color:inherit;border-bottom:2px solid #e0a500;border-radius:3px;cursor:pointer;padding:0 1px}
.ft-notes{border-left:none;background:linear-gradient(180deg,color-mix(in srgb,var(--card) 94%,var(--bg)),var(--card) 55%);
  overflow-y:auto;padding:14px 14px 22px;display:flex;flex-direction:column;gap:9px;min-height:0}
.ft-notes-head{font-size:13px;font-weight:650;color:var(--ink-2);display:flex;justify-content:space-between;align-items:center;
  padding:0 2px 8px;border-bottom:1px dashed var(--line)}
.ft-notes-head span:last-child{background:var(--accent-bg);color:var(--accent-ink);border-radius:999px;padding:2px 9px;font-size:11px;min-width:22px;text-align:center}
.ft-notes-sub{font-size:11.5px;color:var(--ink-3);line-height:1.55;padding:0 2px;margin-bottom:2px}
/* 阅读助手：内嵌原网页模式下固定在标注栏顶部（标注选中 / 问 AI / 翻译），内嵌页本身不再浮出面板与胶囊 */
.ft-assist{display:none;flex-direction:column;gap:7px;flex:0 0 auto;border:1px solid var(--line);border-radius:12px;padding:9px 10px;
  background:linear-gradient(180deg,color-mix(in srgb,var(--accent-bg) 55%,var(--card)),var(--card));
  position:sticky;top:0;z-index:2;box-shadow:0 4px 14px rgba(15,23,32,.06)}
.ft.embed-mode .ft-assist{display:flex}
.ft-assist[hidden]{display:none !important}
.ft-assist-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.ft-assist-head .t{font-size:12.5px;font-weight:700;color:var(--accent-ink);white-space:nowrap}
.ft-assist-head .hint{font-size:10.5px;color:var(--ink-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ft-assist-sel{font-size:11.5px;line-height:1.5;color:var(--ink-3);background:var(--bg);border:1px dashed var(--line-2);border-radius:8px;padding:5px 7px;max-height:56px;overflow:auto;word-break:break-word}
.ft-assist-sel.has{color:var(--ink-2);border-style:solid;border-color:color-mix(in srgb,var(--accent) 45%,var(--line));background:var(--card)}
.ft-assist-acts{display:flex;gap:5px;flex-wrap:wrap}
.ft-assist-acts button{height:26px;padding:0 9px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font-size:11.5px;font-weight:600;cursor:pointer;font-family:inherit}
.ft-assist-acts button:hover{border-color:var(--accent);color:var(--accent-ink)}
.ft-assist-acts button.primary{border-color:var(--accent);background:var(--accent);color:#fff}
.ft-assist-acts button.primary:hover{color:#fff;filter:brightness(1.06)}
.ft-assist-stat{font-size:11px;line-height:1.45;color:var(--ink-3);word-break:break-word}
.ft-assist-stat.warn{color:var(--danger)}
.ft-assist-stat[hidden]{display:none}
.ft-assist-box{display:flex;flex-direction:column;gap:5px}
.ft-assist-box[hidden]{display:none}
.ft-assist-box .q{font-size:11px;line-height:1.45;color:var(--ink-2);border-left:3px solid var(--accent);padding-left:6px;max-height:54px;overflow:auto;word-break:break-word}
.ft-assist-box textarea{width:100%;box-sizing:border-box;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);
  font:12px/1.5 inherit;padding:6px 8px;resize:vertical;outline:none}
.ft-assist-box textarea:focus{border-color:var(--accent)}
.ft-assist-box .acts{display:flex;justify-content:flex-end;gap:6px}
.ft-assist-box .acts button{height:26px;padding:0 10px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);
  font-size:11.5px;cursor:pointer;font-family:inherit}
.ft-assist-box .acts button.ok{border-color:var(--accent);background:var(--accent);color:#fff}
.ft-assist-box .acts button:disabled{opacity:.6;cursor:default}
.ft-assist-box .ans{font-size:11.5px;line-height:1.6;color:var(--ink);white-space:pre-wrap;max-height:220px;overflow:auto;
  border-top:1px dashed var(--line);padding-top:6px}
.ft-assist-box .ans[hidden]{display:none}
.ft-trans-bar{display:flex;align-items:center;gap:6px}
.ft-trans-bar label{font-size:11px;color:var(--ink-3);white-space:nowrap}
.ft-trans-bar select{flex:1 1 auto;min-width:0;height:26px;border:1px solid var(--line);border-radius:7px;background:var(--card);color:var(--ink-2);font:inherit;font-size:11.5px;padding:0 6px;outline:none}
.ft-trans-bar select:focus{border-color:var(--accent)}
.ft-note{border:1px solid var(--line);border-radius:12px;padding:10px 11px;font-size:12.5px;line-height:1.6;color:var(--ink-2);
  cursor:pointer;background:var(--card);transition:border-color .15s,box-shadow .15s,transform .15s}
.ft-note:hover{border-color:var(--accent);box-shadow:0 4px 14px rgba(15,23,32,.07)}
.ft-note .q{display:block;color:var(--ink);font-weight:600;margin-bottom:5px;font-style:normal;
  border-left:3px solid var(--accent);padding-left:8px;word-break:break-word}
.ft-note .m{display:flex;justify-content:flex-end;gap:9px;margin-top:7px;padding-top:6px;border-top:1px dashed var(--line-2)}
.ft-note .m button{border:none;background:transparent;color:var(--accent-ink);font-size:11.5px;cursor:pointer;padding:0}
.ft-note .m button:hover{text-decoration:underline}
.ft-empty{font-size:12.5px;color:var(--ink-3);line-height:1.7;border:1px dashed var(--line-2);border-radius:12px;padding:11px 12px;background:color-mix(in srgb,var(--card) 70%,transparent)}
.ft-selbar{position:absolute;z-index:2;display:flex;gap:6px;background:var(--ink);color:var(--bg);border-radius:999px;padding:5px 8px;box-shadow:0 8px 24px rgba(0,0,0,.25)}
.ft-selbar[hidden]{display:none}
.ft-selbar button{border:none;background:transparent;color:inherit;font-size:12px;font-weight:650;cursor:pointer;padding:2px 6px}
.ft-compose{position:absolute;z-index:3;right:336px;bottom:18px;width:min(420px,calc(100vw - 360px));background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:0 16px 40px rgba(0,0,0,.24);padding:12px;display:flex;flex-direction:column;gap:8px}
.ft-compose[hidden]{display:none}
.ft-compose b{font-size:12.5px;color:var(--ink-2)}
.ft-compose textarea{width:100%;min-height:70px;resize:vertical;border:1px solid var(--line);border-radius:9px;background:var(--bg);color:var(--ink);font:13px/1.5 inherit;padding:8px 10px;outline:none}
.ft-compose .acts{display:flex;justify-content:flex-end;gap:8px}
.ft-compose button{height:32px;padding:0 12px;border-radius:9px;border:1px solid var(--line);background:var(--card);color:var(--ink-2);font-size:12.5px;cursor:pointer}
.ft-compose .ok{border-color:var(--accent);background:var(--accent);color:#fff}
@media screen and (min-width:1000px){
  html.ai-open .ft-main{margin-right:var(--ai-w)}
  html.ai-open .ft-compose{right:calc(var(--ai-w) + 24px)}
}
@media screen and (max-width:999px){
  .ft-main{grid-template-columns:1fr}
  .ft-split{display:none}
  .ft-notes{display:none;border-top:1px solid var(--line);max-height:35vh}
  .ft.open-notes .ft-notes{display:flex}
  .ft-compose{right:12px;bottom:12px;width:calc(100vw - 24px)}
}
@media print{ .ft{display:none !important} }

/* ---------- AI 设置弹窗 ---------- */
.ai-set{position:fixed;inset:0;z-index:82;background:rgba(10,16,22,.45);display:flex;align-items:center;justify-content:center;padding:16px}
.ai-set[hidden]{display:none}
.ai-set-card{width:min(440px,100%);max-height:92vh;overflow-y:auto;background:var(--bg);border:1px solid var(--line);
  border-radius:16px;box-shadow:0 24px 60px rgba(0,0,0,.3);padding:14px 16px 16px;display:flex;flex-direction:column;gap:10px}
.ai-set-head{display:flex;align-items:center;justify-content:space-between;font-size:14.5px}
.ai-seg{display:flex;padding:3px;border-radius:10px;background:var(--slate-bg);gap:2px}
.ai-seg button{flex:1;border:none;background:transparent;color:var(--ink-2);font-size:12.5px;padding:7px 8px;border-radius:8px;cursor:pointer;line-height:1.2}
.ai-seg button.on{background:var(--card);color:var(--accent-ink);font-weight:640;box-shadow:0 1px 3px rgba(0,0,0,.12)}
.ai-set-card label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--ink-2)}
.ai-set-card input[type="text"],.ai-set-card input[type="password"],.ai-set-card input[type="number"]{width:100%;border:1px solid var(--line);
  border-radius:9px;background:var(--card);color:var(--ink);font:13px/1.4 inherit;padding:8px 10px;outline:none}
.ai-set-card input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.ai-set-card .ai-check{flex-direction:row;align-items:center;gap:6px}
.ai-set-card .ai-check input{accent-color:var(--accent);width:15px;height:15px}
.ai-set-actions{display:flex;gap:8px;justify-content:flex-end}
.ai-set-actions button:not(.ai-primary){height:38px;padding:0 14px;border-radius:11px;border:1px solid var(--line);
  background:var(--card);color:var(--ink-2);font-size:13px;cursor:pointer}
.ai-set-msg{font-size:12.5px;line-height:1.5}
.ai-set-msg.ok{color:var(--accent-ink)}
.ai-set-msg.err{color:var(--danger)}

/* ---------- 筛选隐藏（仅屏幕，打印时始终展示全部） ---------- */
@media screen{
  .is-hidden,.topic-off{display:none !important}
  .abs:not(.open) .abs-body{display:none}
  .in-reader .abs:not(.open) .abs-body{display:block}
  .in-reader .abs-toggle-txt{display:none}
}

/* 窄屏（平板/手机）：AI 侧栏退化为右侧覆盖层，不挤压主界面 */
@media screen and (max-width:999px){
  .ai{position:fixed;top:0;right:0;bottom:0;left:auto;height:auto;width:min(440px,100vw);flex:none;
    box-shadow:-12px 0 40px rgba(15,23,32,.18)}
}

/* 手机端不再有常驻底部快捷栏；顶部只保留搜索栏与筛选条件 */
.a2hs{display:none}
.a2hs[hidden]{display:none !important}

@media screen and (max-width:760px){
  html{-webkit-tap-highlight-color:transparent}
  body{font-size:15px}
  button,.item,.abs-head,.seg button,.markseg button{touch-action:manipulation}
  .wrap{padding:10px 14px calc(26px + env(safe-area-inset-bottom))}
  /* 手机端顶部只保留搜索栏与筛选条件：头图（口径标签）与大号统计卡在窄屏隐藏（打印与桌面端照常输出） */
  .hero,.stats{display:none}
  .card-top{flex-wrap:wrap;gap:8px 10px}
  .card-top .idx{order:1}
  .card h3{order:2;flex:1 1 calc(100% - 44px);min-width:0}
  .card-top .rel{order:3;margin-left:42px}
  .card-top .mscore{order:3;margin-left:0}
  .card-top .bm{order:4}
  .reader-body .card-top .rel{margin-left:0}
  .reader-body h3{flex:1 1 calc(100% - 50px)}
  .grid{grid-template-columns:1fr;gap:2px 0}
  .grid dt{margin-top:8px}
  .meta,.one,.grid,.card-foot,.marks,.abs-missing,.people{margin-left:0}
  .meta .ids{margin-left:0;width:100%}
  /* 添加到主屏幕提示条：浮在底部，不占文档流 */
  .a2hs{display:flex;align-items:center;gap:8px;position:fixed;left:10px;right:10px;
    bottom:calc(12px + env(safe-area-inset-bottom));z-index:56;margin:0;padding:8px 10px;border-radius:11px;
    background:var(--card);border:1px solid color-mix(in srgb,var(--accent) 38%,var(--line));
    box-shadow:var(--shadow);color:var(--accent-ink);font-size:12px;line-height:1.5}
  .a2hs span{flex:1 1 auto;min-width:0}
  .a2hs button{flex:0 0 auto;height:28px;padding:0 10px;border-radius:999px;border:1px solid currentColor;
    background:transparent;color:inherit;font:600 11.5px/1 inherit}

  /* 顶部栏：收成单行（品牌 + 搜索 + 主题），把纵向空间留给内容 */
  .topbar{height:auto;min-height:0}
  .tb-in{flex-wrap:nowrap;padding:6px 10px;gap:6px}
  .brand{flex:0 0 auto;font-size:15px;gap:4px}
  .brand-date{display:inline;font-size:10.5px;font-weight:500;letter-spacing:-.01em}
  .search{order:2;flex:1 1 auto;min-width:0;max-width:none;margin-left:0}
  .search input{height:34px;font-size:13px;padding:0 44px 0 32px}
  .q-clear{right:4px;height:24px;padding:0 8px;font-size:11px}
  .icon-btn{order:3;width:34px;height:34px;padding:0;font-size:14px;display:inline-grid;place-items:center}
  .icon-btn .th-t{display:none}

  /* 筛选工具栏：窄屏默认展开、随页面滚动（不常驻吸顶）；收起为单行时吸在顶栏下方，便于随时再展开。
     展开后：第一行栏目与排序、第二行文献类型、第三行标记与我的评分（类型与标记可横向滑动） */
  .toolbar{position:static;margin:8px -14px 0;padding:6px 14px 8px;border-radius:0;
    border-left:none;border-right:none;box-shadow:0 6px 18px rgba(15,23,32,.08)}
  .toolbar.tb-collapsed{position:sticky;top:var(--tb-real, 47px)}
  .tb-row{gap:6px}
  .tb-row + .tb-row{margin-top:6px;padding-top:6px}
  .seg{max-width:100%;overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none;-webkit-overflow-scrolling:touch}
  .seg button{flex:0 0 auto;padding:6px 10px;font-size:12.5px}
  /* 文献类型行：标签 + 三个按钮并排，整行不换行、可横向滑动 */
  .tb-ptype{flex-wrap:nowrap;gap:6px}
  .tb-ptype .seg{flex:1 1 auto;min-width:0}
  .sc{min-width:28px;height:28px;font-size:13px}
  .score-k{font-size:12px}
  /* 手机端标记与评分换行后，评分组前的分隔线会单独落在行首，直接去掉 */
  .marks .score{border-left:none;padding-left:0;margin-left:0}
  .markseg{width:100%;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none;-webkit-overflow-scrolling:touch;padding-bottom:1px;padding-right:18px;
    -webkit-mask-image:linear-gradient(to right,#000 calc(100% - 16px),transparent);mask-image:linear-gradient(to right,#000 calc(100% - 16px),transparent)}
  .seg::-webkit-scrollbar,.markseg::-webkit-scrollbar,.nav::-webkit-scrollbar{display:none}
  .markseg button{flex:0 0 auto;height:30px;padding:0 10px;font-size:12px}
  .ctl{margin-left:auto}
  /* 手机端隐藏导出/导入标记按钮（标记经服务自动同步，备份在桌面端操作），给顶部再省一行 */
  .mark-io{display:none}
  .toolbar:not(.tb-collapsed) .ctl .sel{flex:0 0 auto}
  .tb-sub{flex-wrap:nowrap;gap:5px}
  /* 手机端“清除筛选”收成 ✕ 小按钮，给结果计数留出宽度 */
  #resetBtn{flex:0 0 auto;width:26px;padding:0;font-size:0}
  #resetBtn::before{content:"✕";font-size:12px;line-height:1}
  .toolbar .tb-topic{display:block;flex:0 1 auto;min-width:0;width:auto;max-width:104px;height:26px;padding:0 18px 0 8px;
    border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font-size:12px;line-height:1;
    outline:none;appearance:none;-webkit-appearance:none;
    background-image:linear-gradient(45deg,transparent 50%,var(--ink-3) 50%),linear-gradient(135deg,var(--ink-3) 50%,transparent 50%);
    background-position:calc(100% - 11px) 11px,calc(100% - 7px) 11px;background-size:4px 4px,4px 4px;background-repeat:no-repeat}
  .result{flex:1 1 40px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11.5px}
  .reset{height:24px;padding:0 9px;font-size:11px}
  .tb-toggle{display:inline-flex}
  .sync-pill{height:24px;padding:0 9px;font-size:11px;gap:5px}
  .hint{display:none}
  /* 课题选择：窄屏并入筛选工具栏的吸顶行（#topicMobIn），原标签区整块隐藏，少占一行吸顶高度 */
  .ttabs{display:none}
  .ttab,.tt-sel{display:none !important}
  .nav{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none;-webkit-overflow-scrolling:touch;margin:10px -2px 0;padding:0 2px}
  .nav a{flex:0 0 auto}
  section{margin-top:24px}
  .sec-head{gap:8px}
  .sec-title{font-size:17px}
  .sec-desc{font-size:12px;margin:5px 0 10px}
  .card{padding:14px 14px 12px;margin:10px 0;border-radius:14px}
  .one{font-size:14px;padding:10px 12px;margin-top:12px}
  .marks{gap:6px;margin-top:10px}
  .mk{height:32px;padding:0 12px;font-size:12.5px;border-radius:9px}
  .brief{padding:11px 12px;gap:0 8px}
  .brief .t{font-size:14.5px}
  .brief .s{font-size:13.5px}
  .brief .marks .mk{height:30px;padding:0 10px;font-size:12px}
  .brief .l{line-height:1.7}
  .brief .l .go-l{padding:3px 11px}
  .appx .marks{display:flex;margin:6px 0 0}

  /* 详情阅读页 */
  .reader-bar{flex-wrap:wrap;padding:6px 10px;gap:6px}
  .rb-title{order:10;flex:1 1 100%;padding:0 2px;font-size:12px}
  .back{height:32px;padding:0 12px;font-size:12.5px}
  .reader-bar .mk,.reader-bar .rbm,.reader-bar .zbtn{height:30px;padding:0 10px;font-size:12px}
  .reader-body{padding:18px 14px 32px}
  .reader-body .meta,.reader-body .one,.reader-body .grid,.reader-body .card-foot,.reader-body .people{margin-left:0}
  .reader-body h3,.reader-body .brief .t{font-size:20px}
  .reader-body .one,.reader-body .brief .s{font-size:15px;padding:12px 14px}
  .reader-body .grid{grid-template-columns:1fr;gap:4px 0;font-size:13.5px}
  .reader-body .grid dt{margin-top:10px}
  .reader-body .abs{margin-left:0}
  .reader-foot{padding:4px 14px calc(40px + env(safe-area-inset-bottom))}
  .totop{right:12px;bottom:calc(16px + env(safe-area-inset-bottom))}
  .toast{bottom:calc(18px + env(safe-area-inset-bottom))}

  /* AI 助手：手机端全屏 */
  .ai{width:100vw;border-left:none}
  .ai-ico{width:36px;height:36px}
  .ai-send,.ai-primary,.ai-ok{height:40px}
  .msg{font-size:14px}
  .ai-form textarea{font-size:14px}
}
@media (prefers-reduced-motion: reduce){
  html{scroll-behavior:auto}
  *{transition:none !important;animation:none !important}
}
@page{size:A4;margin:11mm 10mm}
@media print{
  [hidden]{display:none !important}
  #content[hidden]{display:block !important}
  html.reader-open{overflow:visible}
  html{scroll-behavior:auto}
  body{background:#fff;font-size:10.5px;line-height:1.55}
  .wrap{max-width:none;padding:0}
  .topbar,.toolbar,.ttabs,.totop,.progress,.reader,.toast,.no-results,.nav,.bm,.more,.hint,.marks,.mk,.markseg,.mark-io,.ai,.ai-set,.runwarn,.mobbar,.a2hs,.verbar{display:none !important}
  /* 手动标记：条目标题旁的徽标 + 页首汇总（直接打印用浏览器里的标记，导出 PDF 用 data/marks.json 快照） */
  .imk{display:inline-flex;flex-wrap:wrap;align-items:center;gap:3px;margin-left:6px;vertical-align:middle}
  .ik{font-style:normal;font-size:8.5px;line-height:1.45;padding:1px 6px;border-radius:999px;border:1px solid #999;white-space:nowrap;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}
  .ik-fav{color:#5b3fa8;border-color:#c3b3ea;background:#f5f1fd}
  .ik-worth{color:#8a5a00;border-color:#e0b25a;background:#fff7e6}
  .ik-read{color:#1c6b49;border-color:#93cfb5;background:#eefaf3}
  .ik-irrel{color:#9c3a2d;border-color:#e3a79c;background:#fdf0ee}
  .ik-score{color:#8a5a00;border-color:#e0b25a;background:#fff7e6}
  .pmsum{display:block;margin:8px 0 2px;padding:6px 10px;border:1px solid #d9dee6;border-radius:8px;background:#f7f8fa !important;
    font-size:9px;line-height:1.5;color:#333;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .pmsum b{font-size:9.5px}
  .card-top .mscore,.brief .mscore,.appx .mscore{display:none !important}
  .stat[data-filter] .d::after{content:none !important}
  mark.hl{background:transparent !important;color:inherit !important;padding:0;box-shadow:none}
  .card.item{transform:none !important}
  .item.is-irrel{opacity:1 !important}
  .item.is-irrel h3,.item.is-irrel .t,.item.is-irrel .s{text-decoration:none !important}
  .hero{box-shadow:none;border-radius:0;padding:16px 18px 14px;margin-bottom:10px;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .hero h1{font-size:18px}
  .hero .sub{font-size:10px;margin-top:4px}
  .eyebrow{font-size:9px;margin-bottom:5px}
  .hero-meta{margin-top:9px}
  .hero-meta.chips-off .chips{display:flex !important}
  .chips-brief,.chips-toggle{display:none !important}
  .chips{margin-top:9px;gap:5px}
  .chip{font-size:9px;padding:2px 7px}
  .stats{gap:7px;margin:10px 0 2px}
  .stat{padding:8px 10px 7px}
  .stat .v{font-size:18px}
  .stat .k,.stat .d{font-size:9px}
  .card,.stat,.briefs{box-shadow:none}
  .card{padding:11px 14px 9px;margin:8px 0;page-break-inside:avoid;break-inside:avoid}
  .card h3{font-size:12.5px;line-height:1.35}
  .idx{width:22px;height:22px;font-size:10px;border-radius:6px}
  .rel{font-size:9px;padding:1.5px 6px}
  .meta,.brief .m{font-size:9.5px;margin-top:6px}
  .people{margin:5px 0 0 38px;font-size:8.8px;line-height:1.5}
  .people .pk{font-size:8px;line-height:13px;padding:0 4px}
  /* 打印：主要解读展开完整作者与单位；补充阅读/附录保留精简信息，避免 PDF 过长 */
  .people:not(.ppb) .short{display:none !important}
  .people:not(.ppb) .full{display:inline !important}
  .people.ppb{margin:3px 0 0;font-size:8.8px;gap:0 8px}
  .people.ppb .pv{white-space:normal;overflow:visible}
  .tag{font-size:9px;padding:1px 5px}
  .one{margin:8px 0 0 38px;padding:6px 9px;font-size:11px}
  .grid{margin:8px 0 0 38px;gap:3px 10px;font-size:10px;grid-template-columns:84px 1fr}
  .grid dt{font-size:9.5px}
  .card-foot{margin:8px 0 0 38px;padding-top:6px;font-size:9.5px}
  .go{font-size:9px;padding:1px 8px;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .abs{margin:8px 0 0 38px;border-radius:7px;border-color:#e1e5eb;background:#f7f8fa !important;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .abs-head{padding:4px 9px;font-size:9px;pointer-events:none}
  .abs-src{font-size:8px;padding:0 4px}
  .abs-toggle-txt{display:none !important}
  .abs-body{padding:0 9px 7px}
  .abs-body p{font-size:9.3px;line-height:1.5;margin-top:5px;color:#333}
  .abs-missing{font-size:9px;margin:4px 0 0 38px}
  .brief .abs-missing,.appx .abs-missing{margin-left:0;font-size:8.5px}
  section{margin-top:16px;scroll-margin-top:0}
  .sec-head{padding-bottom:5px;margin-bottom:4px}
  .sec-title{font-size:14px}
  .sec-desc{font-size:9.5px;margin:4px 0 8px}
  .brief{padding:7px 12px}
  .brief .t{font-size:10.8px}
  .brief .s{font-size:10px;margin-top:3px}
  .brief .l{font-size:9px;margin-top:2px}
  .brief .abs{margin:4px 0 0;border-radius:6px}
  .brief .abs-head{padding:3px 8px;font-size:8.5px}
  .brief .abs-src{display:none}
  .brief .abs-body{padding:0 8px 5px}
  .brief .abs-body p{font-size:8.7px;line-height:1.46;margin-top:3px}
  .briefs,.card{break-inside:auto}
  .brief{page-break-inside:auto;break-inside:auto}
  .appx{font-size:10px}
  .appx .abs{margin:4px 0 1px;border-radius:6px}
  .appx .abs-head{padding:3px 8px;font-size:8.5px}
  .appx .abs-body{padding:0 8px 5px}
  .appx .abs-body p{font-size:8.7px;line-height:1.46;margin-top:3px}
  footer{margin-top:18px;padding-top:8px;font-size:9px}
  a{color:inherit;border:none}
  .rel,.tag,.one,.chip{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""

JS = r"""
(function () {
  'use strict';

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.from((r || document).querySelectorAll(s)); };

  var content = $('#content');
  var reader = $('#reader');
  var readerBody = $('#readerBody');
  var qInput = $('#q');
  /* 手机端顶栏空间有限，占位提示收短 */
  if (window.matchMedia && window.matchMedia('(max-width:760px)').matches) {
    qInput.setAttribute('placeholder', '搜索文献…');
  }
  var qClear = $('#qClear');
  var kindSeg = $('#kindSeg');
  var ptypeSeg = $('#ptypeSeg');
  var tabsEl = $('#topicTabs');
  var topicTabs = tabsEl ? $$('.ttab', tabsEl) : [];
  var sortSel = $('#sortSel');
  var markSeg = $('#markSeg');
  var favCountEl = $('#favCount');
  var worthCountEl = $('#worthCount');
  var readCountEl = $('#readCount');
  var unreadCountEl = $('#unreadCount');
  var irrelCountEl = $('#irrelCount');
  var todoCountEl = $('#todoCount');
  var topCountEl = $('#topCount');
  var scoredCountEl = $('#scoredCount');
  var topicMob = $('#topicMob');
  var topicMobIn = $('#topicMobIn');
  var runWarnEl = $('#runWarn');
  var resultCountEl = $('#resultCount');
  var resetBtn = $('#resetBtn');
  var noResultsEl = $('#noResults');
  var noResOtherEl = $('#noResOther');
  var baseTitle = document.title;

  var items = $$('.item', content);
  var sections = $$('section.sec', content);

  /* 课题切换：每个课题一个标签 + 首个“全部课题”（跨课题汇总），一次只显示所选范围；上次选择记在本机 */
  var TAB_KEY = 'litassistant.topicTab.v1';
  var topicTotals = {};
  var topicLabels = { all: '全部课题' };
  var idTopics = {};   /* PMID -> { 课题: 1 }，用于按课题范围统计标记数量 */
  items.forEach(function (el) {
    var tp = el.dataset.topic || '';
    topicTotals[tp] = (topicTotals[tp] || 0) + 1;
    var id = el.dataset.id || '';
    if (id) { idTopics[id] = idTopics[id] || {}; idTopics[id][tp] = 1; }
  });
  topicTotals['all'] = items.length;
  topicTabs.forEach(function (b) {
    var tp = b.dataset.topic;
    if (tp) topicLabels[tp] = b.dataset.label || ($('.tt-l', b) ? $('.tt-l', b).textContent : tp);
  });
  var defaultTopic = 'all';
  if (topicTabs.length) {
    var onTab = topicTabs.filter(function (b) { return b.classList.contains('on'); })[0];
    defaultTopic = (onTab || topicTabs[0]).dataset.topic;
  }
  (function () {
    var saved = null;
    try { saved = localStorage.getItem(TAB_KEY); } catch (e) {}
    if (saved && topicTabs.some(function (b) { return b.dataset.topic === saved; })) defaultTopic = saved;
  })();

  var state = { kind: 'all', ptype: 'all', topic: defaultTopic, q: '', sort: 'default', mark: 'all' };

  /* ---------- 本地标记存储 ----------
     两套数据：favs / marks / scores 供界面即时使用；keyMap 是带时间戳的同步状态（按标记逐条 LWW），
     写入 localStorage 作为离线备份，并在服务可达时与电脑端自动双向合并。
     keyMap 的键为 "kind:id"：fav / read / worth / irrelevant 的 v 为 0|1；
     score（我的相关性评分）的 v 为 0–5（0 = 未评或已取消，5 分最高）。
     file:// 下 localStorage 不可用时降级为会话内存储，功能不受影响。 */
  var FAV_KEY = 'litassistant.favs.v1';
  var MARK_KEY = 'litassistant.marks.v1';
  var SYNC_KEY = 'litassistant.sync.v1';
  var MARKS = ['read', 'worth', 'irrelevant'];
  var SCORE_MAX = 5;
  var favs = new Set();
  var marks = { read: new Set(), worth: new Set(), irrelevant: new Set() };
  var scores = {};      /* PMID -> 1..5（未评的文献不在表中） */
  var keyMap = {};      /* "kind:id" -> { v: 0|1（score 为 0–5）, t: 毫秒时间戳 } */
  var syncSeq = 0;      /* 本地改动序号：用于识别同步请求发出后又发生的改动 */

  function keyKind(k) { var i = k.indexOf(':'); return i > 0 ? k.slice(0, i) : ''; }
  /* 规范化标记值：score 取 0–5 整数，其余取 0|1 */
  function normVal(kind, v) {
    var n = Math.round(Number(v) || 0);
    if (kind === 'score') return n < 1 ? 0 : (n > SCORE_MAX ? SCORE_MAX : n);
    return n ? 1 : 0;
  }

  function rebuildSets() {
    favs = new Set();
    marks = { read: new Set(), worth: new Set(), irrelevant: new Set() };
    scores = {};
    Object.keys(keyMap).forEach(function (k) {
      var e = keyMap[k];
      if (!e) return;
      var kind = keyKind(k);
      if (!kind) return;
      var id = k.slice(kind.length + 1);
      if (!id) return;
      if (kind === 'score') { if (e.v > 0) scores[id] = e.v; return; }
      if (!e.v) return;
      if (kind === 'fav') favs.add(id);
      else if (marks[kind]) marks[kind].add(id);
    });
  }
  function saveLocalState() {
    try {
      var out = {};
      MARKS.forEach(function (k) { out[k] = Array.from(marks[k]); });
      localStorage.setItem(FAV_KEY, JSON.stringify(Array.from(favs)));
      localStorage.setItem(MARK_KEY, JSON.stringify(out));
      localStorage.setItem(SYNC_KEY, JSON.stringify({ keys: keyMap }));
    } catch (e) {}
  }
  function loadLocalState() {
    try {
      var raw = JSON.parse(localStorage.getItem(SYNC_KEY) || 'null');
      if (raw && typeof raw === 'object' && raw.keys && typeof raw.keys === 'object') {
        Object.keys(raw.keys).forEach(function (k) {
          var e = raw.keys[k];
          if (!e || typeof e !== 'object') return;
          if (k.indexOf(':') < 0) return;
          keyMap[k] = { v: normVal(keyKind(k), e.v), t: Number(e.t) || 0 };
        });
      }
    } catch (e) {}
    /* 旧版本只存 favs / marks 两个集合：补种为 t=0，服务端较新的记录会覆盖它 */
    var seeded = false;
    try {
      var savedFavs = JSON.parse(localStorage.getItem(FAV_KEY) || '[]');
      if (Array.isArray(savedFavs)) savedFavs.map(String).forEach(function (id) {
        var k = 'fav:' + id;
        if (!keyMap[k]) { keyMap[k] = { v: 1, t: 0 }; seeded = true; }
      });
    } catch (e) {}
    try {
      var savedMarks = JSON.parse(localStorage.getItem(MARK_KEY) || '{}');
      if (savedMarks && typeof savedMarks === 'object') MARKS.forEach(function (kind) {
        if (Array.isArray(savedMarks[kind])) savedMarks[kind].map(String).forEach(function (id) {
          var k = kind + ':' + id;
          if (!keyMap[k]) { keyMap[k] = { v: 1, t: 0 }; seeded = true; }
        });
      });
    } catch (e) {}
    /* 导出 PDF 时由 export_pdf.py 注入 data/marks.json 快照（window.__LIT_SEED__），
       无浏览器本地标记的新环境（无头导出）据此显示手动标记；时间戳较新者优先 */
    try {
      var seed = window.__LIT_SEED__;
      if (seed && seed.keys && typeof seed.keys === 'object') {
        Object.keys(seed.keys).forEach(function (k) {
          var e = seed.keys[k];
          if (!e || typeof e !== 'object' || k.indexOf(':') < 0) return;
          var nv = normVal(keyKind(k), e.v), nt = Number(e.t) || 0;
          var cur = keyMap[k];
          if (!cur || nt > (Number(cur.t) || 0)) keyMap[k] = { v: nv, t: nt };
        });
      }
    } catch (e) {}
    rebuildSets();
    if (seeded) saveLocalState();
  }
  loadLocalState();

  function localChanged() {
    syncSeq++;
    saveLocalState();
    scheduleSync(450);
  }

  items.forEach(function (el, i) {
    el.dataset.ord = String(i);
    /* 搜索语料：包含标题、摘要、原文摘要，但不含按钮文字（如“展开”“不相关”） */
    var c = el.cloneNode(true);
    $$('.marks, .abs-head, .more', c).forEach(function (n) { n.remove(); });
    el._hay = (c.textContent || '').replace(/\s+/g, ' ').toLowerCase();
  });

  function toNum(v) {
    var n = parseFloat(v);
    return isNaN(n) ? -1 : n;
  }
  function byOrd(a, b) { return toNum(a.dataset.ord) - toNum(b.dataset.ord); }
  var sorters = {
    'default': byOrd,
    'rel': function (a, b) { return (toNum(b.dataset.rel) - toNum(a.dataset.rel)) || byOrd(a, b); },
    'date': function (a, b) { return String(b.dataset.date || '').localeCompare(String(a.dataset.date || '')) || byOrd(a, b); },
    'if': function (a, b) { return (toNum(b.dataset.if) - toNum(a.dataset.if)) || byOrd(a, b); },
    'mscore': function (a, b) { return (toNum(b.dataset.ms) - toNum(a.dataset.ms)) || byOrd(a, b); }
  };

  /* ---------- 搜索关键词高亮 ---------- */
  function unmark(m) {
    var p = m.parentNode;
    if (!p) return;
    p.replaceChild(document.createTextNode(m.textContent), m);
    p.normalize();
  }
  function stripMarks(root) {
    $$('mark.hl', root).forEach(unmark);
  }
  function markIn(root, term) {
    if (!root || !term) return;
    var re = new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        if (!n.nodeValue || !n.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
        var tag = n.parentNode && n.parentNode.nodeName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'MARK') return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    var nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(function (node) {
      var text = node.nodeValue;
      re.lastIndex = 0;
      var m, last = 0, frag = null;
      while ((m = re.exec(text))) {
        if (!m[0]) { re.lastIndex++; continue; }
        if (!frag) frag = document.createDocumentFragment();
        if (m.index > last) frag.appendChild(document.createTextNode(text.slice(last, m.index)));
        var mk = document.createElement('mark');
        mk.className = 'hl';
        mk.textContent = m[0];
        frag.appendChild(mk);
        last = m.index + m[0].length;
      }
      if (frag) {
        if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
        node.parentNode.replaceChild(frag, node);
      }
    });
  }

  /* ---------- 筛选 / 排序 / 渲染 ---------- */
  var MARK_LABEL = { todo: '待办', fav: '收藏', worth: '值得读', unread: '未读', read: '已读', irrelevant: '不相关', top: '我评≥4', scored: '已评分' };
  var PTYPE_LABEL = { review: '只看综述', article: '只看论著' };
  var PTYPE_SHORT = { review: '综述', article: '论著' };
  function markMatch(id) {
    switch (state.mark) {
      case 'fav': return favs.has(id);
      case 'worth': return marks.worth.has(id);
      case 'read': return marks.read.has(id);
      case 'unread': return !marks.read.has(id);
      case 'irrelevant': return marks.irrelevant.has(id);
      case 'todo': return marks.worth.has(id) && !marks.read.has(id);
      case 'scored': return (scores[id] || 0) > 0;
      case 'top': return (scores[id] || 0) >= 4;
      default: return true;
    }
  }
  function apply() {
    var q = state.q.trim().toLowerCase();
    var terms = q ? q.split(/\s+/).filter(Boolean) : [];
    var filtering = state.kind !== 'all' || state.ptype !== 'all' || q !== '' || state.mark !== 'all';
    /* 范围：课题栏选“全部课题”= 跨课题汇总；选某个课题 = 只看该课题（待办/收藏等标记筛选同样按此范围统计与显示） */
    var showAllTopics = state.topic === 'all';
    var shown = 0;
    var totalHit = 0;
    var topicHit = {};
    var secShown = new Map();

    items.forEach(function (el) {
      var d = el.dataset;
      var match = (state.kind === 'all' || d.kind === state.kind)
        && (state.ptype === 'all' || d.pt === state.ptype)
        && markMatch(d.id)
        && (!terms.length || terms.every(function (t) { return el._hay.indexOf(t) !== -1; }));
      /* 隐藏逻辑：标为“不相关”的条目默认不出现，只在“不相关”筛选中可见；
         详情页正打开的条目保持可见，返回列表后再隐藏 */
      if (state.mark === 'all' && marks.irrelevant.has(d.id)) match = false;
      /* 课题标签：非当前课题的条目标记 topic-off（仅屏幕上隐藏，打印时全部课题照常输出） */
      var inTopic = (showAllTopics || d.topic === state.topic);
      var ok = inTopic && match;
      if (readerOpen && d.id === currentId) ok = true;
      el.classList.toggle('topic-off', !inTopic);
      el.classList.toggle('is-hidden', inTopic && !ok);
      if (match) { topicHit[d.topic] = (topicHit[d.topic] || 0) + 1; totalHit++; }
      if (ok) {
        shown++;
        if (inTopic) {
          var sec = el.closest('section.sec');
          if (sec) secShown.set(sec, (secShown.get(sec) || 0) + 1);
        }
      }
    });

    sections.forEach(function (sec) {
      /* 无课题时的「开始使用」说明卡不属于任何课题，不参与按课题隐藏与计数 */
      if (sec.classList.contains('setup-guide')) return;
      var inTopic = (showAllTopics || sec.dataset.topic === state.topic);
      var n = secShown.get(sec) || 0;
      sec.classList.toggle('topic-off', !inTopic);
      sec.classList.toggle('is-hidden', inTopic && n === 0);
      var c = $('.sec-count', sec);
      if (c) {
        var total = c.dataset.total;
        c.textContent = (total && String(n) !== String(total)) ? n + ' / ' + total + ' 篇' : n + ' 篇';
      }
    });

    /* 排序：在每个父容器内按当前规则重排可见条目 */
    var cmp = sorters[state.sort] || sorters['default'];
    var parents = [];
    items.forEach(function (el) {
      if (el.classList.contains('is-hidden') || el.classList.contains('topic-off')) return;
      if (parents.indexOf(el.parentElement) === -1) parents.push(el.parentElement);
    });
    parents.forEach(function (p) {
      var kids = Array.from(p.children).filter(function (c) {
        return c.classList.contains('item') && !c.classList.contains('is-hidden');
      });
      kids.sort(cmp).forEach(function (c) { p.appendChild(c); });
    });

    /* 重新编号（附录低相关条目不编号） */
    sections.forEach(function (sec) {
      if (sec.classList.contains('is-hidden') || sec.classList.contains('topic-off')) return;
      var k = 0;
      $$('.item:not(.is-hidden)', sec).forEach(function (el) {
        if (el.dataset.kind === 'low') return;
        k++;
        var badge = $('.idx', el) || $('.n', el);
        if (badge) badge.textContent = k;
      });
    });

    /* 关键词高亮 */
    stripMarks(content);
    if (terms.length) {
      items.forEach(function (el) {
        if (el.classList.contains('is-hidden') || el.classList.contains('topic-off')) return;
        if (el.dataset.kind === 'low') {
          [$('a', el), $('.abs-body p', el)].forEach(function (r) {
            if (r) terms.forEach(function (t) { markIn(r, t); });
          });
          return;
        }
        var roots = el.dataset.kind === 'main'
          ? [$('h3', el), $('.one', el)].concat($$('.grid dd', el), [$('.why', el), $('.abs-body p', el)])
          : [$('.t', el), $('.s', el), $('.abs-body p', el)];
        roots.forEach(function (r) { if (r) terms.forEach(function (t) { markIn(r, t); }); });
      });
    }

    /* 计数、空状态、控件状态 */
    var scopeTotal = showAllTopics ? items.length : (topicTotals[state.topic] || 0);
    var scopeName = topicLabels[state.topic] || state.topic;
    var narrowUI = !!(window.matchMedia && window.matchMedia('(max-width:760px)').matches);
    var ptypeTxt = state.ptype === 'all' ? '' : (PTYPE_LABEL[state.ptype] + ' · ');
    var resTxt, resTitle;
    if (state.mark !== 'all') {
      resTxt = (narrowUI ? '' : scopeName + ' · ') + MARK_LABEL[state.mark] + ' ' + shown + ' 条';
      resTitle = scopeName + ' · ' + ptypeTxt + MARK_LABEL[state.mark] + ' ' + shown + ' 条';
    } else if (filtering) {
      /* 手机端课题范围已由下拉框显示，计数文案尽量短，避免在吸顶行被省略号截断 */
      resTxt = narrowUI
        ? ((state.ptype === 'all' ? '' : PTYPE_SHORT[state.ptype] + ' ') + shown + ' / ' + scopeTotal + ' 条')
        : (scopeName + ' · ' + ptypeTxt + '显示 ' + shown + ' / ' + scopeTotal + ' 条');
      resTitle = scopeName + ' · ' + ptypeTxt + shown + ' / ' + scopeTotal + ' 条';
    } else {
      resTxt = (narrowUI ? '共 ' : scopeName + ' · 共 ') + scopeTotal + ' 条';
      resTitle = scopeName + ' · ' + scopeTotal + ' 条';
    }
    if (state.mark === 'todo') { if (!narrowUI) resTxt += '（值得读且未读）'; resTitle += '（值得读且未读）'; }
    if (state.mark === 'top') { if (!narrowUI) resTxt += '（我的评分 4–5 分）'; resTitle += '（我的评分 4–5 分）'; }
    resultCountEl.textContent = resTxt;
    resultCountEl.title = resTitle;
    if (noResultsEl) noResultsEl.hidden = !items.length || shown !== 0;
    if (noResOtherEl) {
      var otherHits = 0;
      Object.keys(topicHit).forEach(function (tp) { if (tp !== state.topic) otherHits += topicHit[tp]; });
      noResOtherEl.textContent = (shown === 0 && filtering && otherHits > 0)
        ? '其他课题还有 ' + otherHits + ' 条匹配，切换上方课题即可查看。' : '';
    }
    if (resetBtn) resetBtn.hidden = !(state.kind !== 'all' || state.ptype !== 'all' || state.q.trim() !== '' || state.mark !== 'all');
    if (tbToggle && toolbarEl && toolbarEl.classList.contains('tb-collapsed')) {
      var nAct = tbActiveCount();
      tbToggle.textContent = '筛选 ▾' + (nAct ? ' · ' + nAct : '');
    }

    /* 课题标签状态：平时显示该课题总条数；有筛选/搜索时显示 “命中/总数”（“全部课题”= 跨课题汇总） */
    if (topicMob) topicMob.value = state.topic;
    if (topicMobIn) topicMobIn.value = state.topic;
    topicTabs.forEach(function (b) {
      var tp = b.dataset.topic;
      var on = tp === state.topic;
      var total = topicTotals[tp] || 0;
      var hit = tp === 'all' ? totalHit : (topicHit[tp] || 0);
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      var badge = $('.tt-b', b);
      if (badge) badge.textContent = filtering ? (hit + '/' + total) : String(total);
      b.classList.toggle('is-dim', filtering && !on && hit === 0);
      b.classList.toggle('has-hit', filtering && !on && hit > 0);
    });

    $$('button[data-kind]', kindSeg).forEach(function (b) {
      var on = b.dataset.kind === state.kind;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    if (ptypeSeg) $$('button[data-pt]', ptypeSeg).forEach(function (b) {
      var on = b.dataset.pt === state.ptype;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('button[data-mark]', markSeg).forEach(function (b) {
      var on = b.dataset.mark === state.mark;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('.stat[data-filter]').forEach(function (s) {
      s.classList.toggle('on', s.dataset.filter !== 'all' && s.dataset.filter === state.kind);
    });
    $$('.nav a', content).forEach(function (a) {
      var sec = document.querySelector(a.getAttribute('href'));
      if (sec) a.classList.toggle('is-hidden', sec.classList.contains('is-hidden') || sec.classList.contains('topic-off'));
    });
    /* 标记计数随课题范围（全部课题 / 单课题）更新 */
    syncCounts();
  }

  /* ---------- 控件事件 ---------- */
  var composing = false;
  var applyTimer = null;
  function onQuery() {
    state.q = qInput.value;
    qClear.hidden = qInput.value === '';
    clearTimeout(applyTimer);
    applyTimer = setTimeout(apply, 70);
  }
  qInput.addEventListener('compositionstart', function () { composing = true; });
  qInput.addEventListener('compositionend', function () { composing = false; onQuery(); });
  qInput.addEventListener('input', function () { if (!composing) onQuery(); });
  qClear.addEventListener('click', function () {
    qInput.value = ''; qClear.hidden = true; state.q = ''; apply(); qInput.focus();
  });

  kindSeg.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-kind]');
    if (!b) return;
    state.kind = b.dataset.kind;
    apply();
  });
  if (ptypeSeg) ptypeSeg.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-pt]');
    if (!b) return;
    state.ptype = b.dataset.pt;
    apply();
  });
  $$('.stat[data-filter]').forEach(function (s) {
    var go = function () { state.kind = s.dataset.filter; apply(); };
    s.addEventListener('click', go);
    s.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); }
    });
  });
  /* 课题标签：点击或左右方向键切换，选择记在本机；切换范围时保留当前标记筛选（单课题汇总）
     “全部课题”= 跨课题汇总，待办/收藏等标记筛选的计数与结果随之变化 */
  function setTopic(name) {
    if (!name || state.topic === name) return;
    state.topic = name;
    if (tabsEl) tabsEl.classList.remove('open');
    try { localStorage.setItem(TAB_KEY, name); } catch (e) {}
    apply();
    /* 标签栏较窄（如打开 AI 侧栏后）出现横向滚动时，把当前课题标签滚到可见位置 */
    var curTab = topicTabs.filter(function (b) { return b.dataset.topic === name; })[0];
    if (curTab && curTab.offsetParent !== null && curTab.scrollIntoView) { try { curTab.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (e) {} }
    onScroll();
  }
  /* 窄屏课题下拉栏（工具栏吸顶行内 / 旧版标签区内各有一个，二者同步）：可选“全部课题（跨课题）”或单个课题 */
  [topicMob, topicMobIn].forEach(function (sel) {
    if (sel) sel.addEventListener('change', function () { setTopic(sel.value); });
  });
  if (tabsEl) {
    tabsEl.addEventListener('click', function (e) {
      var b = e.target.closest('.ttab');
      if (!b) return;
      /* 手机端：收起状态下点当前课题 = 展开/收起全部课题；选其他课题后自动收起 */
      var mobile = window.matchMedia && window.matchMedia('(max-width:760px)').matches;
      if (mobile && b.dataset.topic === state.topic) {
        tabsEl.classList.toggle('open');
        if (tabsEl.classList.contains('open')) {
          try { b.scrollIntoView({ block: 'nearest', inline: 'start' }); } catch (err) {}
        }
        return;
      }
      tabsEl.classList.remove('open');
      setTopic(b.dataset.topic);
    });
    document.addEventListener('click', function (e) {
      if (tabsEl.classList.contains('open') && !e.target.closest('#topicTabs')) tabsEl.classList.remove('open');
    });
    tabsEl.addEventListener('keydown', function (e) {
      if (['ArrowRight', 'ArrowLeft', 'Home', 'End'].indexOf(e.key) === -1) return;
      var cur = topicTabs.indexOf(document.activeElement);
      if (cur < 0) {
        for (var i = 0; i < topicTabs.length; i++) if (topicTabs[i].dataset.topic === state.topic) { cur = i; break; }
      }
      if (cur < 0) cur = 0;
      var next = cur;
      if (e.key === 'ArrowRight') next = (cur + 1) % topicTabs.length;
      else if (e.key === 'ArrowLeft') next = (cur - 1 + topicTabs.length) % topicTabs.length;
      else if (e.key === 'Home') next = 0;
      else next = topicTabs.length - 1;
      e.preventDefault();
      topicTabs[next].focus();
      setTopic(topicTabs[next].dataset.topic);
    });
  }
  sortSel.addEventListener('change', function () { state.sort = sortSel.value; apply(); });
  markSeg.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-mark]');
    if (!b) return;
    state.mark = b.dataset.mark;
    apply();
  });
  function resetFilters() {
    state.kind = 'all'; state.ptype = 'all'; state.q = ''; state.sort = 'default'; state.mark = 'all';
    qInput.value = ''; qClear.hidden = true;
    sortSel.value = 'default';
    apply();
  }
  resetBtn.addEventListener('click', resetFilters);
  var noResReset = $('#noResReset');
  if (noResReset) noResReset.addEventListener('click', resetFilters);

  var themeBtn = $('#themeBtn');
  var THEMES = ['auto', 'light', 'dark'];
  var THEME_LABEL = { auto: ['◐', '自动'], light: ['☀', '浅色'], dark: ['☾', '深色'] };
  var THEME_TITLE = { auto: '主题：跟随系统（点击切换为浅色）', light: '主题：浅色（点击切换为深色）', dark: '主题：深色（点击切换为自动）' };
  var THEME_KEY = 'litassistant.theme.v1';
  var theme = 'auto';
  try { theme = localStorage.getItem(THEME_KEY) || 'auto'; } catch (e) {}
  if (THEMES.indexOf(theme) === -1) theme = 'auto';
  function applyTheme() {
    if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.dataset.theme = theme;
    var lab = THEME_LABEL[theme];
    var ti = $('.th-i', themeBtn), tt = $('.th-t', themeBtn);
    if (ti) ti.textContent = lab[0];
    if (tt) tt.textContent = lab[1];
    if (!ti) themeBtn.textContent = lab[0] + ' ' + lab[1];
    themeBtn.title = THEME_TITLE[theme];
    try { localStorage.setItem(THEME_KEY, theme); } catch (e) {}
  }
  themeBtn.addEventListener('click', function () {
    theme = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
    applyTheme();
  });
  applyTheme();

  /* 主界面刷新按钮：重新载入当前页面（服务端会把最新一期简报与最新数据一并带回来） */
  var refreshBtn = $('#refreshBtn');
  if (refreshBtn) refreshBtn.addEventListener('click', function () {
    if (refreshBtn.disabled) return;
    refreshBtn.disabled = true;
    location.reload();
  });

  /* ---------- 手机端应用化：经 HTTP(S) 访问时注入 PWA 清单与主屏幕图标（file:// 桌面窗口不需要），
     并在窄屏且非独立窗口时提示一次“添加到主屏幕” ---------- */
  (function () {
    if (!/^https?:$/.test(location.protocol)) return;
    var mk = function (tag, attrs) {
      var el = document.createElement(tag);
      for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) el.setAttribute(k, attrs[k]);
      document.head.appendChild(el);
    };
    mk('link', { rel: 'manifest', href: '/manifest.webmanifest' });
    mk('link', { rel: 'icon', type: 'image/png', href: '/icon-192.png' });
    mk('link', { rel: 'apple-touch-icon', href: '/apple-touch-icon.png' });
    var tip = $('#a2hsTip'), close = $('#a2hsClose');
    if (!tip) return;
    var narrow = !!(window.matchMedia && window.matchMedia('(max-width:760px)').matches);
    var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
    var dismissed = false;
    try { dismissed = localStorage.getItem('litassistant.a2hs.v1') === 'off'; } catch (e) {}
    if (narrow && !standalone && !dismissed) tip.hidden = false;
    if (close) close.addEventListener('click', function () {
      tip.hidden = true;
      try { localStorage.setItem('litassistant.a2hs.v1', 'off'); } catch (e) {}
    });
  })();

  /* ---------- 头部口径标签折叠（关注课题 / 主要解读 / 补充档 / 时间窗 / 来源 / 期刊指标） ----------
     折叠后只留一行精简说明（关注课题 + 主要解读口径），其余口径点「展开口径」查看；宽屏默认展开、窄屏默认折叠，选择记在本机 */
  var heroMeta = $('#heroMeta');
  var chipsToggle = $('#chipsToggle');
  var chipsBrief = $('#chipsBrief');
  var CHIPS_KEY = 'litassistant.heroChips.v1';
  function setChipsOpen(open, persist) {
    if (!heroMeta || !chipsToggle) return;
    heroMeta.classList.toggle('chips-off', !open);
    chipsToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    chipsToggle.textContent = open ? '收起口径 ▴' : '展开口径 ▾';
    chipsToggle.title = open ? '折叠筛选口径标签，只保留一行精简说明' : '展开全部筛选口径（关注课题、扩大阅读、主要解读、补充档、时间窗、来源、期刊指标）';
    if (persist) { try { localStorage.setItem(CHIPS_KEY, open ? 'open' : 'closed'); } catch (e) {} }
  }
  (function () {
    var saved = null;
    try { saved = localStorage.getItem(CHIPS_KEY); } catch (e) {}
    var narrowChips = !!(window.matchMedia && window.matchMedia('(max-width:760px)').matches);
    setChipsOpen(saved === 'open' ? true : (saved === 'closed' ? false : !narrowChips), false);
  })();
  if (chipsToggle) chipsToggle.addEventListener('click', function () {
    setChipsOpen(heroMeta.classList.contains('chips-off'), true);
  });
  if (chipsBrief) chipsBrief.addEventListener('click', function () { setChipsOpen(true, true); });

  /* ---------- 提示条（可带一个动作按钮，如“撤销”） ---------- */
  var toastEl = $('#toast');
  var toastTimer = null;
  function toast(msg, actLabel, actFn) {
    clearTimeout(toastTimer);
    toastEl.innerHTML = '';
    var span = document.createElement('span');
    span.textContent = msg;
    toastEl.appendChild(span);
    if (actLabel) {
      var tb = document.createElement('button');
      tb.type = 'button';
      tb.className = 'toast-act';
      tb.textContent = actLabel;
      tb.addEventListener('click', function () {
        toastEl.classList.remove('show', 'has-act');
        clearTimeout(toastTimer);
        if (actFn) actFn();
      });
      toastEl.appendChild(tb);
    }
    toastEl.classList.toggle('has-act', !!actLabel);
    toastEl.classList.add('show');
    toastTimer = setTimeout(function () { toastEl.classList.remove('show', 'has-act'); }, actLabel ? 4600 : 1700);
  }

  /* ---------- 收藏与阅读标记的界面同步 ---------- */
  function syncFavUI() {
    $$('.bm[data-bm]', content).forEach(function (b) {
      var on = favs.has(b.dataset.bm);
      b.classList.toggle('on', on);
      b.textContent = on ? '★' : '☆';
      b.title = on ? '取消收藏' : '收藏';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.setAttribute('aria-label', (on ? '取消收藏' : '收藏') + '这篇文献');
    });
    var rb = $('#readerBm');
    if (rb && currentId) {
      var onr = favs.has(currentId);
      rb.classList.toggle('on', onr);
      rb.textContent = onr ? '★ 已收藏' : '☆ 收藏';
      rb.setAttribute('aria-pressed', onr ? 'true' : 'false');
    }
  }
  function markText(kind, on) {
    if (kind === 'read') return on ? '✓ 已读' : '已读';
    if (kind === 'worth') return on ? '✓ 值得读' : '值得读';
    return on ? '✕ 不相关' : '不相关';
  }
  /* 打印 / 导出 PDF 用的标记徽标（屏幕上 .imk 隐藏；标题旁依次显示 收藏 / 值得读 / 已读 / 不相关 / 我评） */
  function imkHTML(id) {
    var out = '';
    if (favs.has(id)) out += '<i class="ik ik-fav">★ 收藏</i>';
    if (marks.worth.has(id)) out += '<i class="ik ik-worth">◆ 值得读</i>';
    if (marks.read.has(id)) out += '<i class="ik ik-read">✓ 已读</i>';
    if (marks.irrelevant.has(id)) out += '<i class="ik ik-irrel">✕ 不相关</i>';
    var sc = scores[id] || 0;
    if (sc > 0) out += '<i class="ik ik-score">我评 ' + sc + '/5</i>';
    return out;
  }
  function syncMarkUI() {
    $$('.item', content).forEach(function (el) {
      var id = el.dataset.id;
      el.classList.toggle('is-irrel', marks.irrelevant.has(id));
      el.classList.toggle('is-worth', marks.worth.has(id));
      el.classList.toggle('is-read', marks.read.has(id));
      var ib = $('.imk', el);
      if (ib) {
        var ih = imkHTML(id);
        if (ib._h !== ih) { ib.innerHTML = ih; ib._h = ih; }
      }
    });
    $$('.mk[data-mk]', content).forEach(function (b) {
      var host = b.closest('.item');
      if (!host) return;
      var kind = b.dataset.mk;
      var on = marks[kind].has(host.dataset.id);
      b.classList.toggle('on', on);
      b.textContent = markText(kind, on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      if (kind === 'read') b.title = on ? '已标为已读（条目已精简显示）；点击取消已读并恢复完整信息' : '标记为已读（条目将精简显示）';
    });
    $$('.reader-bar .mk[data-mk]').forEach(function (b) {
      var kind = b.dataset.mk;
      var on = currentId ? marks[kind].has(currentId) : false;
      b.classList.toggle('on', on);
      b.textContent = markText(kind, on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  /* 我的相关性评分：同步列表内每个条目的徽标 / 评分按钮，以及详情页顶栏的评分按钮 */
  function syncScoreUI() {
    $$('.item', content).forEach(function (el) {
      var id = el.dataset.id;
      var v = scores[id] || 0;
      el.dataset.ms = String(v);
      var badge = $('.mscore', el);
      if (badge) {
        badge.hidden = !v;
        var b = $('b', badge);
        if (b && v) b.textContent = String(v);
      }
      $$('.sc[data-sc]', el).forEach(function (s) {
        var on = Number(s.dataset.sc) === v;
        s.classList.toggle('on', on);
        s.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    });
    var cur = currentId ? (scores[currentId] || 0) : 0;
    $$('#readerScore .sc').forEach(function (s) {
      var on = Number(s.dataset.sc) === cur;
      s.classList.toggle('on', on);
      s.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    /* 详情页正文是列表条目的克隆，标题旁徽标也要跟着变 */
    var rbadge = $('#readerBody .mscore');
    if (rbadge) {
      rbadge.hidden = !cur;
      var rb = $('b', rbadge);
      if (rb && cur) rb.textContent = String(cur);
    }
  }
  function pageUniqueIds() {
    var seen = new Set();
    items.forEach(function (el) { seen.add(el.dataset.id); });
    return Array.from(seen);
  }
  /* 当前课题范围内的唯一 PMID：选“全部课题”= 全库跨课题，选某个课题 = 仅该课题 */
  function scopeIds() {
    var all = state.topic === 'all';
    return pageUniqueIds().filter(function (id) {
      if (all) return true;
      var ts = idTopics[id];
      return !!(ts && ts[state.topic]);
    });
  }
  function syncCounts() {
    var ids = scopeIds();
    var read = 0, worth = 0, irrel = 0, fav = 0, todo = 0, scored = 0, top = 0;
    ids.forEach(function (id) {
      if (marks.read.has(id)) read++;
      if (marks.worth.has(id)) worth++;
      if (marks.irrelevant.has(id)) irrel++;
      if (favs.has(id)) fav++;
      if (marks.worth.has(id) && !marks.read.has(id)) todo++;
      var sc = scores[id] || 0;
      if (sc > 0) { scored++; if (sc >= 4) top++; }
    });
    if (favCountEl) favCountEl.textContent = String(fav);
    if (worthCountEl) worthCountEl.textContent = String(worth);
    if (readCountEl) readCountEl.textContent = String(read);
    if (unreadCountEl) unreadCountEl.textContent = String(ids.length - read);
    if (irrelCountEl) irrelCountEl.textContent = String(irrel);
    if (todoCountEl) todoCountEl.textContent = String(todo);
    if (topCountEl) topCountEl.textContent = String(top);
    if (scoredCountEl) scoredCountEl.textContent = String(scored);
  }
  /* 打印 / 导出 PDF 的页首标记汇总（全库范围，与当前课题筛选无关） */
  function syncPrintSummary() {
    var el = $('#printMarks');
    if (!el) return;
    var ids = pageUniqueIds();
    var fav = 0, worth = 0, read = 0, irrel = 0, scored = 0, top = 0;
    ids.forEach(function (id) {
      if (favs.has(id)) fav++;
      if (marks.worth.has(id)) worth++;
      if (marks.read.has(id)) read++;
      if (marks.irrelevant.has(id)) irrel++;
      var sc = scores[id] || 0;
      if (sc > 0) { scored++; if (sc >= 4) top++; }
    });
    var total = fav + worth + read + irrel + scored;
    el.hidden = !total;
    if (!total) { el.innerHTML = ''; return; }
    el.innerHTML = '<b>阅读标记</b>　★ 收藏 ' + fav + '　·　◆ 值得读 ' + worth + '　·　✓ 已读 ' + read + '　·　✕ 不相关 ' + irrel +
      '　·　我评 ' + scored + ' 篇（4–5 分 ' + top + ' 篇）<span style="color:#666">　—— 标记显示在各条目标题旁；导出 PDF 为导出时的标记快照，浏览器直接打印为当前浏览器的标记</span>';
  }
  function syncUI() {
    syncFavUI();
    syncMarkUI();
    syncScoreUI();
    syncCounts();
    syncPrintSummary();
  }
  function toggleFav(id) {
    if (!id) return;
    var on = !favs.has(id);
    if (on) {
      favs.add(id);
      toast('已收藏，可在工具栏“收藏”筛选中集中查看');
    } else {
      favs.delete(id);
      toast('已取消收藏');
    }
    keyMap['fav:' + id] = { v: on ? 1 : 0, t: Date.now() };
    localChanged();
    syncUI();
    apply();
  }
  function toggleMark(kind, id) {
    if (!id || !marks[kind]) return;
    var set = marks[kind];
    var on = !set.has(id);
    var ts = Date.now();
    keyMap[kind + ':' + id] = { v: on ? 1 : 0, t: ts };
    if (on) {
      set.add(id);
      /* “值得读”与“不相关”互斥：同时把另一项记为已取消，时间戳略晚以确保同步后不被对方覆盖 */
      if (kind === 'worth') { marks.irrelevant.delete(id); keyMap['irrelevant:' + id] = { v: 0, t: ts + 1 }; }
      if (kind === 'irrelevant') { marks.worth.delete(id); keyMap['worth:' + id] = { v: 0, t: ts + 1 }; }
    } else {
      set.delete(id);
    }
    localChanged();
    syncUI();
    apply();
    if (readerOpen) updateReaderNav();
    if (kind === 'irrelevant' && on) {
      toast('已标为不相关并从列表隐藏', '撤销', function () {
        marks.irrelevant.delete(id);
        keyMap['irrelevant:' + id] = { v: 0, t: Date.now() };
        localChanged();
        syncUI();
        apply();
        if (readerOpen) updateReaderNav();
      });
    } else if (kind === 'irrelevant') {
      toast('已取消不相关标记，恢复显示');
    } else if (kind === 'worth') {
      toast(on ? '已加入待办（值得读且未读），可在工具栏“☑ 待办”集中查看（范围随课题栏：全部课题或单课题）' : '已取消值得读');
    } else {
      toast(on ? '已标记为已读' : '已取消已读');
    }
  }
  /* 我的相关性评分（1–5）：点数字打分，再点同一个数字取消；与模型相关性、标注“值得读/不相关”互不影响 */
  function setScore(val, id) {
    if (!id) return;
    val = Math.round(Number(val) || 0);
    if (val < 1 || val > SCORE_MAX) return;
    var cur = scores[id] || 0;
    var next = (val === cur) ? 0 : val;
    if (next) scores[id] = next; else delete scores[id];
    keyMap['score:' + id] = { v: next, t: Date.now() };
    localChanged();
    syncUI();
    apply();
    if (readerOpen) updateReaderNav();
    if (next) toast('已记下我的评分：' + next + '/5（再点一次取消）');
    else toast('已取消我的评分', '撤销', function () {
      scores[id] = val;
      keyMap['score:' + id] = { v: val, t: Date.now() };
      localChanged();
      syncUI();
      apply();
      if (readerOpen) updateReaderNav();
    });
  }

  /* ---------- 标记导出 / 导入（便于备份，或在预览与桌面窗口之间迁移） ---------- */
  function exportMarks() {
    var payload = {
      app: 'LitAssistant',
      exported_at: new Date().toISOString(),
      favs: Array.from(favs),
      marks: { read: Array.from(marks.read), worth: Array.from(marks.worth), irrelevant: Array.from(marks.irrelevant) },
      scores: scores
    };
    try {
      var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      var dd = new Date();
      var pad = function (n) { return (n < 10 ? '0' : '') + n; };
      a.href = url;
      a.download = 'litassistant-marks-' + dd.getFullYear() + pad(dd.getMonth() + 1) + pad(dd.getDate()) + '.json';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
      toast('已导出收藏与阅读标记');
    } catch (e) {
      toast('当前环境不支持导出，标记仍保存在本机浏览器');
    }
  }
  var importFile = $('#importFile');
  function importMarksFile(file) {
    if (!file) return;
    var fr = new FileReader();
    fr.onload = function () {
      try {
        var data = JSON.parse(String(fr.result));
        if (!data || typeof data !== 'object') throw new Error('bad');
        var n = 0, now = Date.now();
        if (Array.isArray(data.favs)) {
          data.favs.map(String).forEach(function (x) {
            if (!favs.has(x)) { favs.add(x); n++; }
            if (!keyMap['fav:' + x] || !keyMap['fav:' + x].v) keyMap['fav:' + x] = { v: 1, t: now };
          });
        }
        if (data.marks && typeof data.marks === 'object') {
          MARKS.forEach(function (k) {
            if (Array.isArray(data.marks[k])) {
              data.marks[k].map(String).forEach(function (x) {
                if (!marks[k].has(x)) { marks[k].add(x); n++; }
                if (!keyMap[k + ':' + x] || !keyMap[k + ':' + x].v) keyMap[k + ':' + x] = { v: 1, t: now };
              });
            }
          });
        }
        /* 互斥修正：既在“不相关”又在“值得读”时以“不相关”为准 */
        marks.irrelevant.forEach(function (x) {
          if (marks.worth.has(x)) { marks.worth.delete(x); keyMap['worth:' + x] = { v: 0, t: now + 1 }; }
        });
        /* 我的相关性评分：逐条合并（导入值覆盖本地，时间戳取当前） */
        if (data.scores && typeof data.scores === 'object') {
          Object.keys(data.scores).forEach(function (x) {
            var v = Math.round(Number(data.scores[x]) || 0);
            if (v < 1 || v > SCORE_MAX) return;
            if ((scores[x] || 0) !== v) n++;
            keyMap['score:' + x] = { v: v, t: now };
          });
        }
        rebuildSets();
        localChanged();
        syncUI();
        apply();
        if (readerOpen) updateReaderNav();
        toast('已导入 ' + n + ' 条新标记（合并，不覆盖现有标记）');
      } catch (e) {
        toast('导入失败：文件不是有效的标记 JSON');
      }
    };
    fr.onerror = function () { toast('读取文件失败'); };
    fr.readAsText(file, 'utf-8');
  }
  var exportBtn = $('#exportMarks');
  if (exportBtn) exportBtn.addEventListener('click', exportMarks);
  var importBtn = $('#importMarks');
  if (importBtn) importBtn.addEventListener('click', function () { if (importFile) importFile.click(); });
  if (importFile) importFile.addEventListener('change', function () {
    if (importFile.files && importFile.files[0]) importMarksFile(importFile.files[0]);
    importFile.value = '';
  });

  /* ---------- 电脑 / 手机标记自动同步 ----------
     服务端（serve_digest.py）把每个标记的最近一次修改存在 data/marks.json。
     桌面独立窗口以 file:// 打开时连 http://127.0.0.1:8766；手机经 HTTP 打开时走同源接口。
     每次同步把本地 keyMap 交给服务端按时间戳合并（LWW），再取回合并结果；
     服务未启动 / 离线时照常写入本地存储，连通后自动补同步。 */
  var SYNC_DEFAULT = 'http://127.0.0.1:8766';
  var CLIENT_ID = (function () {
    try {
      var c = localStorage.getItem('litassistant.client.v1');
      if (!c) {
        c = 'c' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        localStorage.setItem('litassistant.client.v1', c);
      }
      return c;
    } catch (e) { return 'anon'; }
  })();
  function resolveSyncBase() {
    /* 导出的静态打印副本（export_pdf.py 注入快照）不参与同步，避免把快照回写到服务端 */
    if (window.__LIT_SEED__ && window.__LIT_SEED__.noSync) return '';
    try {
      var qp = new URLSearchParams(location.search).get('sync');
      if (qp) return qp.replace(/\/+$/, '');
    } catch (e) {}
    if (location.protocol === 'http:' || location.protocol === 'https:') return location.origin;
    try {
      var saved = localStorage.getItem('litassistant.syncUrl.v1');
      if (saved) return saved.replace(/\/+$/, '');
    } catch (e) {}
    return SYNC_DEFAULT;
  }
  var syncBase = resolveSyncBase();
  /* 访问令牌：本机（桌面 file:// / 127.0.0.1）从 /api/token 取；手机 HTTP 页面依赖扫码写入的 Cookie */
  var AUTH_KEY = 'litassistant.token.v1';
  var authToken = '';
  try { authToken = localStorage.getItem(AUTH_KEY) || ''; } catch (e) {}
  var authReady = (function () {
    if (!syncBase || typeof fetch !== 'function') return Promise.resolve(authToken);
    /* 非本机地址（手机经 HTTP / Tailscale 打开）：令牌由扫码写入的同源 Cookie 携带，
       不再请求 /api/token（必然 403），少一次往返 */
    var host = '';
    try { host = new URL(syncBase).hostname; } catch (e) {}
    var loopback = host === '127.0.0.1' || host === 'localhost' || host === '::1';
    if (!loopback) {
      authToken = '';
      try { localStorage.removeItem(AUTH_KEY); } catch (e) {}
      return Promise.resolve('');
    }
    return fetch(syncBase + '/api/token', { cache: 'no-store' })
      .then(function (r) {
        if (r.ok) return r.json();
        return null;
      })
      .then(function (d) {
        if (d && d.ok && d.token) {
          authToken = d.token;
          try { localStorage.setItem(AUTH_KEY, d.token); } catch (e) {}
        }
        return authToken;
      })
      .catch(function () { return authToken; });
  })();
  function apiFetch(url, opts) {
    opts = opts || {};
    return authReady.then(function () {
      var h = {}, k;
      for (k in (opts.headers || {})) if (Object.prototype.hasOwnProperty.call(opts.headers, k)) h[k] = opts.headers[k];
      if (authToken) h['X-Lit-Token'] = authToken;
      opts.headers = h;
      return fetch(url, opts);
    });
  }
  var sync = { inflight: false, queued: false, ok: null, lastOk: 0, rev: 0, timer: null };

  /* ---------- 离线优先：本地持有数据，打开/联网时只同步差异 ----------
     keyMap 是手机本地的全部标记（带时间戳）；ackMap 是上次与服务端对齐后的快照，
     keyMap 与 ackMap 不同的条目就是“待同步差异”（outbox），随下一次同步上行；
     服务端按 rev 保存变更日志，页面带上 base_rev 后只回传 rev 之后的差异（日志不足时自动退回全量）。
     全部状态存在 localStorage：断网或电脑关机时照常使用，重新打开/联网后再交换差异。 */
  var SYNC_TRACK_KEY = 'litassistant.synctrack.v1';
  var ackMap = {};
  var outbox = {};
  function snapshotMap(m) {
    var o = {};
    for (var k in m) if (Object.prototype.hasOwnProperty.call(m, k)) o[k] = { v: normVal(keyKind(k), m[k].v), t: Number(m[k].t) || 0 };
    return o;
  }
  function recomputeOutbox() {
    outbox = {};
    for (var k in keyMap) if (Object.prototype.hasOwnProperty.call(keyMap, k)) {
      var cur = keyMap[k], a = ackMap[k];
      var cv = normVal(keyKind(k), cur.v), ct = Number(cur.t) || 0;
      if (!a || (a.v) !== cv || (Number(a.t) || 0) !== ct) {
        outbox[k] = { v: cv, t: ct };
      }
    }
  }
  function outboxCount() {
    var n = 0;
    for (var k in outbox) if (Object.prototype.hasOwnProperty.call(outbox, k)) n++;
    return n;
  }
  function saveSyncTrack() {
    try { localStorage.setItem(SYNC_TRACK_KEY, JSON.stringify({ rev: sync.rev, acked: ackMap })); } catch (e) {}
  }
  (function () {
    try {
      var raw = JSON.parse(localStorage.getItem(SYNC_TRACK_KEY) || 'null');
      if (raw && typeof raw === 'object') {
        sync.rev = Math.max(0, parseInt(raw.rev, 10) || 0);
        if (raw.acked && typeof raw.acked === 'object') {
          Object.keys(raw.acked).forEach(function (k) {
            var e = raw.acked[k];
            if (k.indexOf(':') > 0 && e && typeof e === 'object') ackMap[k] = { v: normVal(keyKind(k), e.v), t: Number(e.t) || 0 };
          });
        }
      }
    } catch (e) {}
    recomputeOutbox();
  })();
  var IS_HTTP = /^https?:$/.test(location.protocol);

  function mergeSyncMaps(a, b) {
    var out = {};
    var k;
    for (k in a) if (Object.prototype.hasOwnProperty.call(a, k)) out[k] = { v: normVal(keyKind(k), a[k].v), t: Number(a[k].t) || 0 };
    for (k in b) if (Object.prototype.hasOwnProperty.call(b, k)) {
      var eb = b[k];
      if (!eb) continue;
      var ebv = normVal(keyKind(k), eb.v), ebt = Number(eb.t) || 0;
      var cur = out[k];
      if (!cur || ebt > cur.t || (ebt === cur.t && ebv > cur.v)) out[k] = { v: ebv, t: ebt };
    }
    /* 互斥：同一条文献同时存在“值得读”和“不相关”时，以时间较晚者为准，时间相同以“不相关”为准 */
    var ids = {};
    for (k in out) {
      if (!Object.prototype.hasOwnProperty.call(out, k)) continue;
      var i = k.indexOf(':');
      if (i < 0) continue;
      var kind = k.slice(0, i);
      if ((kind === 'worth' || kind === 'irrelevant') && out[k].v) ids[k.slice(i + 1)] = 1;
    }
    for (var id in ids) {
      if (!Object.prototype.hasOwnProperty.call(ids, id)) continue;
      var w = out['worth:' + id], r = out['irrelevant:' + id];
      if (w && r && w.v && r.v) {
        if (w.t > r.t) out['irrelevant:' + id] = { v: 0, t: w.t };
        else out['worth:' + id] = { v: 0, t: Math.max(w.t, r.t) };
      }
    }
    return out;
  }
  function mapsEqual(a, b) {
    var ka = Object.keys(a), kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    for (var i = 0; i < ka.length; i++) {
      var x = a[ka[i]], y = b[ka[i]];
      if (!y || normVal(keyKind(ka[i]), x.v) !== normVal(keyKind(ka[i]), y.v) || (Number(x.t) || 0) !== (Number(y.t) || 0)) return false;
    }
    return true;
  }

  var syncBtn = $('#syncBtn');
  var syncTextEl = $('#syncText');
  var syncTitleBase = '收藏、阅读标记与我的评分保存在本机，打开或联网时与电脑/手机只同步差异（服务：' + syncBase + '）';
  function hhmmss(ms) {
    var d = new Date(ms);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }
  function setSyncUI(state, detail) {
    if (!syncBtn || !syncTextEl) return;
    syncBtn.dataset.state = state;
    if (state === 'busy') syncTextEl.textContent = '同步中…';
    else if (state === 'ok') syncTextEl.textContent = '已同步';
    else if (state === 'offline') syncTextEl.textContent = IS_HTTP ? '离线 · 本地' : '仅本机';
    else syncTextEl.textContent = '同步';
    syncBtn.title = detail || syncTitleBase;
    syncBtn.setAttribute('aria-label', '标记同步状态：' + syncTextEl.textContent + '，点击立即同步');
  }
  function syncNow() {
    if (window.__LIT_SEED__ && window.__LIT_SEED__.noSync) return;
    if (sync.inflight) { sync.queued = true; return; }
    if (typeof fetch !== 'function') {
      setSyncUI('offline', '当前浏览器不支持自动同步，标记已保存在本机');
      return;
    }
    sync.inflight = true;
    sync.queued = false;
    var sentSeq = syncSeq;
    var sentMap = snapshotMap(keyMap);
    recomputeOutbox();
    var sending = snapshotMap(outbox);
    var upCount = outboxCount();
    var ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
    var timeout = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, 10000) : null;
    setSyncUI('busy', '正在与同步服务交换差异…（' + syncBase + '）');
    apiFetch(syncBase + '/api/marks', {
      method: 'POST',
      cache: 'no-store',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
      body: JSON.stringify({ client: CLIENT_ID, keys: sending, delta: true, base_rev: sync.rev || 0 }),
      signal: ctrl ? ctrl.signal : undefined
    }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (data) {
      if (timeout) clearTimeout(timeout);
      if (!data || data.ok === false) throw new Error('bad response');
      var serverMap = null, down = 0;
      if (data.full && data.keys && typeof data.keys === 'object') {
        serverMap = {};
        Object.keys(data.keys).forEach(function (k) {
          var e = data.keys[k];
          if (e && typeof e === 'object') serverMap[k] = { v: normVal(keyKind(k), e.v), t: Number(e.t) || 0 };
        });
        down = Object.keys(serverMap).length;
      } else if (!data.full && Array.isArray(data.changes)) {
        serverMap = {};
        data.changes.forEach(function (c) {
          if (c && typeof c.k === 'string' && c.k.indexOf(':') > 0) {
            serverMap[c.k] = { v: normVal(keyKind(c.k), c.v), t: Number(c.t) || 0 };
          }
        });
        down = data.changes.length;
      } else {
        throw new Error('bad response');
      }
      /* acked = 发送时的本地快照 + 服务端差异（按 LWW 合成），代表服务端当前已确认的状态；
         再把 acked 并回 keyMap，保留同步期间又发生的本地新改动（时间戳更新者胜） */
      var acked = mergeSyncMaps(sentMap, serverMap);
      var merged = mergeSyncMaps(keyMap, acked);
      var changed = !mapsEqual(keyMap, merged);
      keyMap = merged;
      ackMap = acked;
      recomputeOutbox();
      rebuildSets();
      saveLocalState();
      sync.inflight = false;
      sync.ok = true;
      sync.lastOk = Date.now();
      sync.rev = Number(data.rev) || 0;
      saveSyncTrack();
      if (changed) {
        syncUI();
        apply();
        if (readerOpen) updateReaderNav();
      }
      var left = outboxCount();
      setSyncUI('ok', syncTitleBase + '\n上次同步 ' + hhmmss(sync.lastOk) + '（第 ' + sync.rev + ' 版）· 本次上行 ' + upCount +
        ' 项 / 返回差异 ' + down + ' 项' + (left ? ' · 还有 ' + left + ' 项本地改动待下一轮同步' : '') + ' · 点击立即同步');
      if (sentSeq !== syncSeq || left > 0) scheduleSync(350);
    }).catch(function () {
      if (timeout) clearTimeout(timeout);
      sync.inflight = false;
      sync.ok = false;
      recomputeOutbox();
      var n = outboxCount();
      setSyncUI('offline', '未连接到同步服务（' + syncBase + '）：标记已保存在本机' + (n ? '（' + n + ' 项改动待同步）' : '') +
        '，联网/服务恢复后自动同步差异 · 点击重试');
      if (sentSeq !== syncSeq) sync.queued = true;
      if (sync.queued) { sync.queued = false; scheduleSync(8000); }
    });
  }
  function scheduleSync(ms) {
    clearTimeout(sync.timer);
    sync.timer = setTimeout(function () { sync.timer = null; syncNow(); }, ms);
  }
  if (syncBtn) syncBtn.addEventListener('click', function () { syncNow(); });
  setInterval(function () {
    if (sync.inflight) return;
    if (document.visibilityState === 'hidden') return;
    syncNow();
  }, 12000);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') scheduleSync(300);
  });
  window.addEventListener('online', function () { scheduleSync(300); });
  window.addEventListener('focus', function () {
    if (!sync.inflight && Date.now() - sync.lastOk > 5000) scheduleSync(500);
  });

  /* ---------- 离线可用：打开时先显示手机上的副本，再检查有没有更新的一期 ----------
     页面由浏览器长缓存（HTTPS 下还会由 Service Worker 托管）保存；上线时用 /api/status 的 ver
     与页面内嵌的 __LIT_VER__ 比对，发现新一期/重新生成的新版就自动刷新一次（防循环） */
  function showVerBar(msg) {
    if (document.getElementById('verBar')) return;
    var host = document.getElementById('content');
    if (!host) return;
    var bar = document.createElement('div');
    bar.id = 'verBar';
    bar.className = 'verbar';
    var span = document.createElement('span');
    span.textContent = msg;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'verReload';
    btn.textContent = '刷新';
    btn.addEventListener('click', function () {
      try { sessionStorage.removeItem('litassistant.reloadFor'); } catch (e) {}
      location.reload();
    });
    bar.appendChild(span);
    bar.appendChild(btn);
    host.insertBefore(bar, host.firstChild);
  }
  var verCheckedAt = 0;
  function checkDigestVersion(force) {
    if (!IS_HTTP || typeof window.__LIT_VER__ === 'undefined') return;
    var now = Date.now();
    if (!force && now - verCheckedAt < 30000) return;
    verCheckedAt = now;
    apiFetch(syncBase + '/api/status', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) return;
        var curV = String(window.__LIT_VER__ || '');
        var curF = String(window.__LIT_FILE__ || '');
        var newV = String(d.ver || '');
        var newF = String(d.file || '');
        if (!newV || (newV === curV && (!newF || newF === curF))) return;
        var tag = newF + '@' + newV;
        var tried = '';
        try { tried = sessionStorage.getItem('litassistant.reloadFor') || ''; } catch (e) {}
        if (tried === tag) {
          showVerBar('简报已更新（' + (newF || '新一期') + '），本页是手机上保存的副本；点「刷新」查看最新内容。');
          return;
        }
        try { sessionStorage.setItem('litassistant.reloadFor', tag); } catch (e) {}
        location.reload();
      })
      .catch(function () { /* 离线或服务不可达：继续使用手机上的副本与本地标记 */ });
  }
  checkDigestVersion(true);
  window.addEventListener('online', function () { checkDigestVersion(true); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') checkDigestVersion(false);
  });

  /* Service Worker：仅在 HTTPS / localhost 等安全上下文注册（彻底离线启动）；
     HTTP 局域网/Tailscale 下浏览器不允许，自动跳过，由上面的长缓存兜底 */
  if ('serviceWorker' in navigator && window.isSecureContext && IS_HTTP) {
    try { navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {}); } catch (e) {}
  }

  /* ---------- 详情阅读视图与返回 ---------- */
  var readerOpen = false;
  var currentId = null;
  var savedY = 0;
  var lastFocus = null;

  function itemById(id) {
    for (var i = 0; i < items.length; i++) {
      if (items[i].dataset.id === id && items[i].dataset.kind !== 'low') return items[i];
    }
    return null;
  }
  function visibleNavItems() {
    return items.filter(function (el) {
      return !el.classList.contains('is-hidden') && !el.classList.contains('topic-off') && el.dataset.kind !== 'low';
    });
  }
  function renderReader(src) {
    var clone = src.cloneNode(true);
    $$('.bm, .marks', clone).forEach(function (n) { n.remove(); });
    clone.classList.remove('item', 'is-hidden', 'is-irrel', 'is-worth', 'is-read');
    stripMarks(clone);
    clone.classList.add('in-reader');
    clone.removeAttribute('tabindex');
    readerBody.innerHTML = '';
    readerBody.appendChild(clone);
    var head = clone.querySelector('h3, .t');
    var label = clone.dataset.kind === 'main' ? '主要解读' : '补充阅读';
    var rt = $('#readerTitle');
    if (rt) rt.textContent = label + ' · 文献详情';
    document.title = (head ? head.textContent.trim().slice(0, 48) : '文献详情') + ' · 文献简报';
  }
  function updateReaderNav() {
    var list = visibleNavItems();
    var idx = -1;
    for (var i = 0; i < list.length; i++) if (list[i].dataset.id === currentId) { idx = i; break; }
    var prev = $('#prevBtn'), next = $('#nextBtn'), pos = $('#readerPos');
    pos.textContent = idx >= 0 ? (idx + 1) + ' / ' + list.length : '';
    prev.disabled = idx <= 0;
    next.disabled = idx < 0 || idx >= list.length - 1;
  }
  function showReader(id) {
    var src = itemById(id);
    if (!src) return;
    var wasOpen = readerOpen;
    if (!wasOpen) {
      savedY = mainScrollTop();
      lastFocus = document.activeElement;
    }
    currentId = id;
    if (ftPanel && !ftPanel.hidden) closeFull();
    if (ai && aiPanel && !aiPanel.hidden && ai.scope === 'reader' && ai.readerPmid !== id) {
      ai.readerPmid = id; aiRenderConvo(); aiUpdateCtx();
    }
    renderReader(src);
    if (!wasOpen) {
      content.hidden = true;
      reader.hidden = false;
      document.documentElement.classList.add('reader-open');
      readerOpen = true;
    }
    reader.scrollTop = 0;
    syncUI();
    updateReaderNav();
    zotCheckState(id);
    if (!wasOpen) {
      var back = $('#backBtn');
      if (back) back.focus({ preventScroll: true });
    }
  }
  function openFromList(id) {
    if (!itemById(id)) return;
    /* 宽屏停靠模式下详情与 AI 侧栏并排显示；窄屏覆盖模式下先收起侧栏再进入详情 */
    if (aiPanel && !aiPanel.hidden && !aiDocked()) closeAi();
    try { history.pushState({ reader: id }, ''); } catch (e) { /* file:// 不支持时仍可用页面内返回 */ }
    showReader(id);
  }
  function closeReaderNow() {
    if (!readerOpen) return;
    closeFull();
    reader.hidden = true;
    content.hidden = false;
    document.documentElement.classList.remove('reader-open');
    readerOpen = false;
    currentId = null;
    if (ai && aiPanel && !aiPanel.hidden && ai.scope === 'reader') {
      ai.scope = 'library'; aiRenderConvo(); aiUpdateCtx();
    }
    document.title = baseTitle;
    apply();   /* 详情页中标为“不相关”的条目，返回列表后即隐藏 */
    var y = savedY;
    var f = lastFocus;
    requestAnimationFrame(function () {
      mainScrollTo(y, false);
      if (f && typeof f.focus === 'function' && document.contains(f)) {
        try { f.focus({ preventScroll: true }); } catch (e) {}
      }
    });
  }
  function goSibling(delta) {
    var list = visibleNavItems();
    var idx = -1;
    for (var i = 0; i < list.length; i++) if (list[i].dataset.id === currentId) { idx = i; break; }
    var j = idx + delta;
    if (idx < 0 || j < 0 || j >= list.length) return;
    var nextId = list[j].dataset.id;
    /* 翻篇覆盖当前历史记录：浏览器后退仍直接回到列表 */
    try { history.replaceState({ reader: nextId }, ''); } catch (e) {}
    showReader(nextId);
    apply();   /* 让上一篇文章重新按筛选规则决定是否隐藏 */
  }
  function closeViaBack() {
    if (history.state && history.state.reader) history.back();
    else closeReaderNow();
  }
  window.addEventListener('popstate', function () {
    if (ftPanel && !ftPanel.hidden && location.hash.indexOf('#read/') !== 0) closeFull();
    var st = history.state;
    if (st && st.reader) showReader(st.reader);
    else closeReaderNow();
  });

  $('#backBtn').addEventListener('click', closeViaBack);
  $('#prevBtn').addEventListener('click', function () { goSibling(-1); });
  $('#nextBtn').addEventListener('click', function () { goSibling(1); });
  $('#readerBm').addEventListener('click', function () { toggleFav(currentId); });
  $$('.reader-bar .mk[data-mk]').forEach(function (b) {
    b.addEventListener('click', function () { toggleMark(b.dataset.mk, currentId); });
  });
  $$('#readerScore .sc').forEach(function (b) {
    b.addEventListener('click', function () { setScore(b.dataset.sc, currentId); });
  });

  /* ---------- 界面内全文阅读：代理正文 + 标注 + 全文提问 ---------- */
  var ftPanel = $('#ftPanel'), ftText = $('#ftText'), ftStatus = $('#ftStatus');
  var ft = { pmid: null, text: '', url: '', title: '', notes: [], sel: null, loading: false };
  function ftEsc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function ftStatusMsg(msg, warn) {
    if (!ftStatus) return;
    ftStatus.hidden = !msg;
    ftStatus.textContent = msg || '';
    ftStatus.style.color = warn ? 'var(--danger)' : '';
  }
  function ftRenderNotes() {
    var list = $('#ftNoteList');
    if (!list) return;
    var live = ft.notes.filter(function (n) { return !n.deleted; });
    $('#ftNoteCount').textContent = live.length;
    if (!live.length) {
      list.innerHTML = '<div class="ft-empty">还没有标注。在上方原网页里选中文字，点标注栏顶部「阅读助手」的「标注选中」；保存后原文会彩色高亮，并实时列到这里（可编辑、删除或点击定位）。</div>';
      return;
    }
    list.innerHTML = live.map(function (n) {
      return '<div class="ft-note" data-note="' + ftEsc(n.id) + '"><span class="q">' + ftEsc(n.quote || '') + '</span>' +
        (n.note ? ftEsc(n.note) : '（无备注）') +
        '<span class="m"><button type="button" data-act="edit">编辑</button><button type="button" data-act="del">删除</button></span></div>';
    }).join('');
  }
  function ftRenderText() {
    if (!ftText) return;
    var marks = ft.notes.filter(function (n) { return !n.deleted && n.end > n.start; })
      .sort(function (a, b) { return (a.start || 0) - (b.start || 0); });
    var html = '', pos = 0;
    marks.forEach(function (n) {
      if (n.start < pos || n.end > ft.text.length) return;
      html += ftEsc(ft.text.slice(pos, n.start));
      html += '<mark class="ft-mark" data-note="' + ftEsc(n.id) + '" title="点击查看标注">' +
        ftEsc(ft.text.slice(n.start, n.end)) + '</mark>';
      pos = n.end;
    });
    html += ftEsc(ft.text.slice(pos));
    ftText.innerHTML = html;
  }
  function ftNotesSig(notes) {
    return JSON.stringify((notes || []).filter(function (n) { return !n.deleted; })
      .map(function (n) { return [n.id, n.ts || 0, n.note || '', n.quote || '']; }).sort());
  }
  var ftNotesLastSig = '';
  function ftApplyNotes(list) {
    var sig = ftNotesSig(list);
    if (sig === ftNotesLastSig) return false;
    ftNotesLastSig = sig;
    ft.notes = list || [];
    ftRenderText(); ftRenderNotes();
    return true;
  }
  function ftLoadNotes() {
    if (!ft.pmid || !syncBase) return Promise.resolve(null);
    var pmid = ft.pmid;
    return apiFetch(syncBase + '/api/reading?pmid=' + encodeURIComponent(pmid), { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.ok || ft.pmid !== pmid) return d;
        ftApplyNotes(d.notes || []);
        return d;
      }).catch(function () { return null; });
  }
  /* 内嵌原网页时，出版商页面浮层保存的标注经本机服务落盘；每 1.2s 轻量拉取一次让右侧「我的标注」实时同步 */
  setInterval(function () {
    if (ft.embed && ft.pmid && ftPanel && !ftPanel.hidden) ftLoadNotes();
  }, 1200);
  function ftLoad(refresh) {
    if (!ft.pmid || !syncBase) return;
    ft.loading = true;
    ftStatusMsg('正在打开原文页面…' + (refresh ? '（重新加载）' : ''));
    apiFetch(syncBase + '/api/fulltext?pmid=' + encodeURIComponent(ft.pmid) + (refresh ? '&refresh=1' : ''),
      { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        ft.loading = false;
        if (!d || !d.ok) {
          ft.text = ''; ftRenderText();
          ftStatusMsg((d && d.error) || '无法提取正文', true);
          return;
        }
        ft.text = d.text || ''; ft.url = d.url || ''; ft.title = d.title || '';
        $('#ftSrc').textContent = (d.source || d.host || '') + (d.partial ? ' · 仅摘要/预览' : '') + (d.cached ? ' · 缓存' : '');
        $('#ftTitle').textContent = (d.title || '原文全文').slice(0, 80);
        ftStatusMsg(d.partial
          ? '只提取到摘要或预览（可能受付费墙限制）；仍可标注，也可点「新标签 ↗」看原文。'
          : '正文已就绪：选中文字即可标注，或点「✦ 问这段」带着原文提问。', !!d.partial);
        ftRenderText(); ftRenderNotes();
        if ($('#ftProgressBar')) $('#ftProgressBar').style.width = '0%';
      })
      .catch(function (e) { ft.loading = false; ftStatusMsg('打开失败：' + e, true); });
    ftLoadNotes();
  }
  function openFull(pmid) {
    var id = pmid || currentId;
    if (!id) return;
    ft.pmid = id; ft.notes = []; ft.sel = null; ftNotesLastSig = '';
    ft.embed = true;
    ftPanel.hidden = false;
    ftPanel.classList.add('embed-mode');
    if ($('#ftEmbed')) $('#ftEmbed').hidden = false;
    var card = itemById(id), h = card && card.querySelector('h3, .t');
    if ($('#ftTitle')) $('#ftTitle').textContent = ((h && h.textContent.trim()) || '原文阅读').slice(0, 90);
    if ($('#ftSrc')) { $('#ftSrc').textContent = 'PMID ' + id + ' · PubMed'; $('#ftSrc').hidden = false; $('#ftSrc').title = '点击在内嵌窗口中打开 PubMed 页面（PMID ' + id + '）'; }
    document.documentElement.classList.add('ft-open');
    if (!pmid && ('#read/' + id) !== location.hash) {
      try { history.pushState({ ft: id }, '', '#read/' + id); } catch (e) {}
    }
    ftStatusMsg(''); ftRenderNotes(); ftSyncNotesBtn();
    ftaReset();
    ftLoadNotes();
    ftApplyLayout();
    /* 每次进入内嵌模式都强制重报矩形：此前若被独立窗口/正文模式清空过后端矩形，
       不重置缓存会导致后端拿不到 #ftEmbed 位置，新窗以默认大尺寸盖住主界面 */
    ftEmbedLast = '';
    ftWatchEmbed();
    /* 原生窗创建完成后后端才知道区域裁剪是否生效（Win11）：补报一两次以收起让位条带 */
    setTimeout(ftLayoutKick, 1100);
    setTimeout(ftLayoutKick, 2400);
  }
  function closeFull() {
    if (!ftPanel || ftPanel.hidden) return;
    if (ft.embed) {
      ftEmbedLast = '';
      var api1 = litApi();
      if (api1 && api1.report_embed_rect) api1.report_embed_rect({ hidden: true }).catch(function () {});
      if (litIsDesk() && api1 && api1.close_embedded) litCall('close_embedded', [ft.pmid]);
    }
    ft.embed = false;
    ftPanel.classList.remove('embed-mode');
    if ($('#ftEmbed')) $('#ftEmbed').hidden = true;
    ftPanel.hidden = true;
    document.documentElement.classList.remove('ft-open', 'open-notes');
    ftPanel.classList.remove('open-notes', 'hide-notes');
    ftSyncNotesBtn();
    if ($('#ftSelBar')) $('#ftSelBar').hidden = true;
    if ($('#ftCompose')) $('#ftCompose').hidden = true;
    ftaReset();
    if (location.hash.indexOf('#read/') === 0) {
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) {}
    }
  }
  function ftOffset(root, node, off) {
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), n, total = 0;
    while ((n = w.nextNode())) { if (n === node) return total + off; total += n.nodeValue.length; }
    return total;
  }
  function ftOnSelect() {
    if (!ftText || !ft.text) return;
    var s = window.getSelection();
    if (!s || s.isCollapsed || !s.rangeCount) return;
    var r = s.getRangeAt(0);
    if (!ftText.contains(r.commonAncestorContainer)) return;
    var a, b;
    try { a = ftOffset(ftText, r.startContainer, r.startOffset); b = ftOffset(ftText, r.endContainer, r.endOffset); }
    catch (e) { return; }
    if (b <= a) return;
    ft.sel = { start: a, end: b, quote: ft.text.slice(a, b) };
    var rect = r.getBoundingClientRect(), host = ftText.getBoundingClientRect(), bar = $('#ftSelBar');
    bar.hidden = false;
    bar.style.left = Math.max(8, Math.min(rect.left - host.left, host.width - 190)) + 'px';
    bar.style.top = Math.max(4, rect.top - host.top - 42) + 'px';
  }
  function ftCompose(n, editing) {
    var box = $('#ftCompose');
    box.hidden = false;
    box.dataset.mode = editing ? 'edit' : 'new';
    if (editing) box.dataset.id = n.id;
    $('#ftComposeQuote').textContent = (n.quote || '').slice(0, 240);
    $('#ftComposeNote').value = n.note || '';
    if (!editing && ft.sel) box.dataset.id = '';
  }
  function ftSaveNote(del) {
    var box = $('#ftCompose'), editing = box.dataset.mode === 'edit';
    var id = editing ? box.dataset.id : ('n' + Date.now() + Math.random().toString(36).slice(2, 6));
    var old = ft.notes.filter(function (x) { return x.id === id; })[0] || {};
    var note = { id: id, pmid: ft.pmid, ts: Date.now(),
      start: editing ? (old.start || 0) : (ft.sel ? ft.sel.start : 0),
      end: editing ? (old.end || 0) : (ft.sel ? ft.sel.end : 0),
      quote: editing ? (old.quote || '') : (ft.sel ? ft.sel.quote : ''),
      note: $('#ftComposeNote').value.trim(), deleted: !!del };
    if (!note.quote && !del) { toast('请先选中一段正文'); return; }
    ft.notes = ft.notes.filter(function (x) { return x.id !== id; });
    ft.notes.push(note);
    box.hidden = true; ft.sel = null;
    if ($('#ftSelBar')) $('#ftSelBar').hidden = true;
    ftRenderText(); ftRenderNotes();
    if (syncBase) {
      apiFetch(syncBase + '/api/reading', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes: [note] }) }).catch(function () {});
    }
    toast(del ? '标注已删除' : '标注已保存并同步');
  }
  function ftAsk() {
    if (ft.embed) { ftaOpenAsk(); return; }
    var quote = ft.sel ? ft.sel.quote : '';
    ai.ftQuote = quote; ai.ftPmid = ft.pmid;
    if (aiPanel && aiPanel.hidden) openAi({ tab: 'chat', scope: 'reader' });
    var scopeBtn = $('#aiScope') && $('#aiScope').querySelector('[data-scope="reader"]');
    if (scopeBtn) scopeBtn.click();
    var inp = $('#aiInput');
    /* 不再预填默认提示词：只聚焦输入框；已选中的原文段落仍经 ai.ftQuote 作为回答上下文 */
    inp.focus();
  }
  /* ---------- 标注栏顶部的「阅读助手」（内嵌原网页模式） ----------
     内嵌原网页本身不再浮出面板与胶囊；选区、标注、提问、翻译、定位都放在右侧标注栏顶部经过桥接
     /api/reader/page 与内嵌页交互（读取选区 / 正文上下文 / 触发重画 / 定位高亮）。 */
  var ftaSel = '', ftaSelBusy = false, ftaAskBusy = false, ftaTransBusy = false, ftaTransText = '', ftaTransQuoteText = '', ftaTransSeq = 0, ftaQuote = '', ftaEditId = '', ftaPdf = false, ftaMuted = '';
  function ftaPage(op, id) {
    var a = litApi();
    if (!a || typeof a.reader_page !== 'function' || !ft.pmid) {
      return Promise.resolve({ ok: false, error: '桌面桥接尚未就绪，请稍后重试' });
    }
    try {
      return Promise.resolve(a.reader_page(ft.pmid, op, id || '')).catch(function (e) {
        return { ok: false, error: String(e && e.message ? e.message : e) };
      });
    } catch (e) { return Promise.resolve({ ok: false, error: String(e) }); }
  }
  function ftaStat(msg, warn) {
    var s = $('#ftAStat');
    if (!s) return;
    s.hidden = !msg;
    s.textContent = msg || '';
    s.classList.toggle('warn', !!warn);
  }
  function ftaSetSel(q) {
    var box = $('#ftASel');
    if (!box) return;
    q = String(q || '').trim();
    box.classList.toggle('has', !!q);
    box.textContent = q
      ? ('已选中：' + (q.length > 150 ? q.slice(0, 150) + '…' : q))
      : (ftaPdf ? '未选中文字：在上方 PDF 里拖选一段' : '未选中文字：在上方原网页里拖选一段');
    var hint = document.querySelector('.ft-assist-head .hint');
    if (hint) hint.textContent = ftaPdf ? '在上方 PDF 里选中文字' : '在上方原网页里选中文字';
  }
  function ftaSelTip() {
    return ftaPdf ? '请先在上方 PDF 里拖选一段文字' : '请先在上方原网页里拖选一段文字';
  }
  function ftaReset() {
    ftaPdf = false; ftaMuted = '';
    ftaSel = ''; ftaQuote = ''; ftaEditId = ''; ftaAskBusy = false; ftaTransBusy = false; ftaTransText = ''; ftaTransQuoteText = '';
    ftaSetSel('');
    ftaStat('');
    ['#ftANoteBox', '#ftAAskBox', '#ftAAns', '#ftATransBox'].forEach(function (s) { if ($(s)) $(s).hidden = true; });
    if ($('#ftANoteText')) $('#ftANoteText').value = '';
    if ($('#ftAAskText')) $('#ftAAskText').value = '';
    if ($('#ftAAns')) $('#ftAAns').textContent = '';
    if ($('#ftATransAns')) $('#ftATransAns').textContent = '';
    if ($('#ftATransQuote')) $('#ftATransQuote').textContent = '';
    var b = $('#ftANoteSave'); if (b) { b.disabled = false; b.textContent = '保存标注'; }
    var s2 = $('#ftAAskSend'); if (s2) { s2.disabled = false; s2.textContent = '发送'; }
    var s3 = $('#ftATrans'); if (s3) { s3.disabled = false; s3.textContent = '翻译'; }
  }
  /* 轮询内嵌页当前选区（无选区时返回上次有效选区），标注栏隐藏 / 阅读区关闭时跳过 */
  function ftaPollSel() {
    if (!ft.embed || !ft.pmid || !ftPanel || ftPanel.hidden) return;
    var ns = $('#ftNotes');
    if (!ns || ns.offsetParent === null) return;
    if (ftaSelBusy) return;
    ftaSelBusy = true;
    ftaPage('sel').then(function (r) {
      ftaSelBusy = false;
      if (!ft.embed) return;
      if (!r || !r.ok) return;
      var wasPdf = ftaPdf;
      ftaPdf = !!r.pdf;
      var q = String(r.quote || '').trim();
      /* PDF 选区保存后无法像网页那样清掉选区：同一段选区短暂不再提示，避免刚保存又立刻回填并冲掉保存提示 */
      if (ftaMuted) { if (q === ftaMuted) q = ''; else ftaMuted = ''; }
      if (q !== ftaSel || ftaPdf !== wasPdf) {
        ftaSel = q;
        if (!ftaEditId) ftaSetSel(q);
        if (q) ftaStat('');
        /* 换了新选区：旧译文立即收起，避免把上一段的译文当成当前选区的结果 */
        if (q && !ftaTransBusy && $('#ftATransBox') && !$('#ftATransBox').hidden) {
          $('#ftATransBox').hidden = true;
          $('#ftATransAns').textContent = '';
          ftaTransText = '';
          ftaTransQuoteText = '';
        }
      }
    }).catch(function () { ftaSelBusy = false; });
  }
  function ftaOpenNote() {
    ftaPage('sel').then(function (r) {
      if (r && r.ok) ftaPdf = !!r.pdf;
      var q = (r && r.ok && r.quote) ? String(r.quote).trim() : ftaSel;
      if (q) { ftaSel = q; }
      if (!q) { ftaStat(ftaSelTip(), true); return; }
      ftaQuote = q; ftaEditId = '';
      ftaStat('');
      $('#ftAAskBox').hidden = true;
      $('#ftATransBox').hidden = true;
      $('#ftANoteBox').hidden = false;
      $('#ftANoteQuote').textContent = q.length > 260 ? q.slice(0, 260) + '…' : q;
      $('#ftANoteText').value = '';
      $('#ftANoteSave').textContent = '保存标注';
      ftaSetSel(q);
      $('#ftANoteText').focus();
    });
  }
  function ftaEdit(n) {
    if (!n) return;
    ftaQuote = n.quote || ''; ftaEditId = n.id || '';
    ftaStat('');
    $('#ftAAskBox').hidden = true;
    $('#ftANoteBox').hidden = false;
    $('#ftANoteQuote').textContent = (ftaQuote.length > 260 ? ftaQuote.slice(0, 260) + '…' : ftaQuote) || '（无原文引用）';
    $('#ftANoteText').value = n.note || '';
    $('#ftANoteSave').textContent = '保存修改';
    $('#ftANoteText').focus();
  }
  function ftaSaveNote() {
    var editing = !!ftaEditId;
    var old = editing ? (ft.notes.filter(function (x) { return x.id === ftaEditId; })[0] || {}) : {};
    var quote = ftaQuote || '';
    if (!quote && !editing) { ftaStat(ftaSelTip(), true); return; }
    var note = {
      id: editing ? ftaEditId : ('d' + Date.now() + Math.random().toString(36).slice(2, 6)),
      pmid: ft.pmid, ts: Date.now(),
      start: editing ? (old.start || 0) : 0,
      end: editing ? (old.end || 0) : 0,
      quote: quote, note: ($('#ftANoteText').value || '').trim(), deleted: false
    };
    var btn = $('#ftANoteSave'), api = litApi();
    if (!api || typeof api.save_notes !== 'function') { ftaStat('桌面桥接尚未就绪，无法保存', true); return; }
    btn.disabled = true;
    Promise.resolve(api.save_notes(ft.pmid, [note])).then(function (r) {
      if (!r || r.ok === false) throw new Error((r && r.error) || '服务端未接受');
      return ftaPage('sync');
    }).then(function () {
      $('#ftANoteBox').hidden = true;
      $('#ftANoteText').value = '';
      ftaEditId = ''; ftaQuote = '';
      ftaSel = '';
      if (ftaPdf) ftaMuted = quote;
      ftaSetSel('');
      ftaPage('clear');
      ftaStat(editing
        ? (ftaPdf ? '已修改：已同步到下方「我的标注」（PDF 原文暂不支持彩色高亮）' : '已修改：原文高亮与下方列表已同步')
        : (ftaPdf ? '已保存：已同步到下方「我的标注」（PDF 原文暂不支持彩色高亮）' : '已保存：原文已彩色高亮，并同步到下方「我的标注」'));
      ftLoadNotes();
    }).catch(function (e) {
      ftaStat('保存失败：' + (e && e.message ? e.message : e), true);
    }).then(function () { btn.disabled = false; });
  }
  function ftaDeleteNote(id) {
    var n0 = ft.notes.filter(function (x) { return x.id === id; })[0] || { id: id, pmid: ft.pmid };
    var dn = { id: n0.id || id, pmid: ft.pmid, ts: Date.now(), start: n0.start || 0, end: n0.end || 0,
      quote: n0.quote || '', note: n0.note || '', deleted: true };
    var api = litApi();
    if (!api || typeof api.save_notes !== 'function') { toast('桌面桥接尚未就绪，请稍后重试'); return; }
    Promise.resolve(api.save_notes(ft.pmid, [dn])).then(function (r) {
      if (!r || r.ok === false) throw new Error((r && r.error) || '删除失败');
      ftaStat('已删除：原文高亮与下方列表已同步');
      return ftaPage('sync');
    }).then(function () { ftLoadNotes(); }).catch(function (e) {
      toast('删除失败：' + (e && e.message ? e.message : e));
    });
  }
  function ftaLocate(id) {
    ftaPage('loc', id).then(function (r) {
      if (!r || !r.ok) { toast((r && r.error) || '内嵌原网页尚未就绪'); return; }
      if (r.pdf) { toast('PDF 原文暂不支持定位高亮，可在下方「我的标注」里查看对应引用'); return; }
      if (!r.found) toast('原文里暂时没找到这段标注（页面可能已重排或仍在加载）');
    });
  }
  /* ----- 翻译：把选中的段落交给 AI 译成中文（选中的是中文则译为英文） ----- */
  function ftaTransTarget(q) {
    var cjk = (q.match(/[\u3400-\u9fff\uf900-\ufaff]/g) || []).length;
    var lat = (q.match(/[A-Za-z]/g) || []).length;
    return cjk > lat ? 'en' : 'zh';
  }
  function ftaCopyFallback(txt) {
    try {
      var ta = document.createElement('textarea');
      ta.value = txt; ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
      document.body.appendChild(ta); ta.select();
      var ok = document.execCommand('copy'); ta.remove(); return !!ok;
    } catch (e) { return false; }
  }
  function ftaCopyText(txt) {
    txt = String(txt || '');
    if (!txt) return Promise.resolve(false);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(txt).then(function () { return true; })
        .catch(function () { return ftaCopyFallback(txt); });
    }
    return Promise.resolve(ftaCopyFallback(txt));
  }
  function ftaTransHide() {
    var box = $('#ftATransBox'), ans = $('#ftATransAns');
    if (box) box.hidden = true;
    if (ans) ans.textContent = '';
    if ($('#ftATransQuote')) $('#ftATransQuote').textContent = '';
    ftaTransText = '';
    ftaTransQuoteText = '';
  }
  function ftaOpenTrans() {
    if (!ft.embed || !ft.pmid) { ftaStat('请先打开原文阅读', true); return; }
    if (ftaTransBusy) return;
    ftaPage('sel').then(function (r) {
      if (r && r.ok) ftaPdf = !!r.pdf;
      var q = (r && r.ok && r.quote) ? String(r.quote).trim() : String(ftaSel || '').trim();
      if (!q) { ftaStat(ftaSelTip() + '，再点「翻译」', true); return; }
      ftaSel = q;
      ftaSendTrans(q);
    });
  }
  function ftaTransEngine() {
    var s = $('#ftATransEngine');
    var v = s ? String(s.value || 'microsoft') : 'microsoft';
    return v || 'microsoft';
  }
  function ftaTransEngineLabel(e) {
    var s = $('#ftATransEngine');
    if (s) { var o = s.querySelector('option[value="' + e + '"]'); if (o) return o.textContent; }
    return e;
  }
  function ftaInitTransEngine() {
    var s = $('#ftATransEngine');
    if (!s) return;
    try { var saved = localStorage.getItem('litTransEngine'); if (saved && s.querySelector('option[value="' + saved + '"]')) s.value = saved; } catch (e) {}
    if (!s.value) s.value = 'microsoft';
    s.addEventListener('change', function () {
      try { localStorage.setItem('litTransEngine', s.value); } catch (e) {}
      /* 换引擎后若翻译框仍开着，按同一段原文自动重译一次 */
      if (ftaTransQuoteText && !ftaTransBusy && $('#ftATransBox') && !$('#ftATransBox').hidden) {
        ftaSendTrans(ftaTransQuoteText);
      }
    });
  }
  function ftaSendTrans(q) {
    var api = litApi();
    if (!api || typeof api.ask !== 'function') { ftaStat('桌面桥接尚未就绪，无法翻译', true); return; }
    var pmid = ft.pmid, target = ftaTransTarget(q);
    var engine = ftaTransEngine(), elabel = ftaTransEngineLabel(engine);
    var box = $('#ftATransBox'), ans = $('#ftATransAns'), btn = $('#ftATrans');
    var seq = ++ftaTransSeq;
    ftaTransBusy = true; ftaTransText = ''; ftaTransQuoteText = q; ftaStat('');
    $('#ftANoteBox').hidden = true;
    $('#ftAAskBox').hidden = true;
    box.hidden = false;
    $('#ftATransQuote').textContent = q.length > 200 ? q.slice(0, 200) + '…' : q;
    ans.textContent = engine === 'ai' ? '正在翻译…（可能需要几十秒）' : ('正在用「' + elabel + '」翻译…');
    if (btn) { btn.disabled = true; btn.textContent = '翻译中…'; }
    var opts = { mode: 'translate', text: q, target: target };
    if (engine !== 'ai') opts.engine = engine;
    Promise.resolve(api.ask(pmid, '', '', [], opts)).then(function (r) {
      if (!r || r.ok === false) throw new Error((r && r.error) || (engine === 'ai' ? 'AI 没有返回结果' : elabel + ' 没有返回结果'));
      if (ft.pmid === pmid && seq === ftaTransSeq) {
        ftaTransText = String(r.answer || '').trim();
        ans.textContent = ftaTransText || '（没有返回内容）';
      }
    }).catch(function (e) {
      if (ft.pmid === pmid && seq === ftaTransSeq) {
        var msg = (e && e.message ? e.message : e);
        ans.textContent = '翻译失败：' + msg + (engine !== 'ai' ? '\n可改选其他翻译引擎，或切换为「AI 模型」重试。' : '');
      }
    }).then(function () {
      if (seq === ftaTransSeq) ftaTransBusy = false;
      if (btn) { btn.disabled = false; btn.textContent = '翻译'; }
    });
  }
  function ftaOpenAsk() {
    ftaStat('');
    $('#ftANoteBox').hidden = true;
    $('#ftATransBox').hidden = true;
    $('#ftAAskBox').hidden = false;
    $('#ftAAns').hidden = true;
    $('#ftAAns').textContent = '';
    var st = $('#ftAStat');
    if (st && ftaSel) ftaStat('已带入选中的段落作为提问重点');
    $('#ftAAskText').focus();
  }
  function ftaSendAsk() {
    if (ftaAskBusy) return;
    if (!ft.embed || !ft.pmid) { ftaStat('请先打开原文阅读', true); return; }
    var q = ($('#ftAAskText').value || '').trim();
    var sel = (ftaSel || '').trim();
    if (!q && !sel) { ftaStat('请输入问题，或先在上方' + (ftaPdf ? ' PDF ' : '原网页') + '里选中一段文字', true); $('#ftAAskText').focus(); return; }
    if (!q) q = '请结合论文原文解释我选中的这一段，说明它在这里的作用与意义。';
    var api = litApi();
    if (!api || typeof api.ask !== 'function') { ftaStat('桌面桥接尚未就绪，无法提问', true); return; }
    ftaAskBusy = true;
    var btn = $('#ftAAskSend'), ans = $('#ftAAns'), pmid = ft.pmid;
    btn.disabled = true; btn.textContent = '思考中…';
    ans.hidden = false;
    ans.textContent = '正在结合原文与选中段落思考，可能需要几十秒…';
    ftaPage('ctx').then(function (r) {
      var text = (r && r.ok && r.text) ? r.text : (ft.text || '');
      var qq = (sel ? ('【我在原文中选中的段落】' + sel + '\n\n') : '') + q;
      var notes = (ft.notes || []).filter(function (n) { return !n.deleted; });
      return api.ask(pmid, qq, text, notes);
    }).then(function (r) {
      if (!r || r.ok === false) throw new Error((r && r.error) || 'AI 没有返回结果');
      if (ft.pmid === pmid) ans.textContent = r.answer || '（没有返回内容）';
    }).catch(function (e) {
      if (ft.pmid === pmid) ans.textContent = '提问失败：' + (e && e.message ? e.message : e);
    }).then(function () {
      ftaAskBusy = false;
      btn.disabled = false; btn.textContent = '发送';
    });
  }
  ftaInitTransEngine();
  if ($('#ftANote')) $('#ftANote').addEventListener('click', ftaOpenNote);
  if ($('#ftAAsk')) $('#ftAAsk').addEventListener('click', ftaOpenAsk);
  if ($('#ftATrans')) $('#ftATrans').addEventListener('click', ftaOpenTrans);
  if ($('#ftATransClose')) $('#ftATransClose').addEventListener('click', ftaTransHide);
  if ($('#ftATransCopy')) $('#ftATransCopy').addEventListener('click', function () {
    if (!ftaTransText) { ftaStat('还没有可复制的译文', true); return; }
    Promise.resolve(ftaCopyText(ftaTransText)).then(function (ok) {
      toast(ok ? '译文已复制' : '复制失败，请手动选中译文复制');
    });
  });
  if ($('#ftANoteCancel')) $('#ftANoteCancel').addEventListener('click', function () {
    $('#ftANoteBox').hidden = true; ftaEditId = ''; ftaQuote = '';
    $('#ftANoteSave').textContent = '保存标注';
  });
  if ($('#ftANoteSave')) $('#ftANoteSave').addEventListener('click', ftaSaveNote);
  if ($('#ftAAskCancel')) $('#ftAAskCancel').addEventListener('click', function () { $('#ftAAskBox').hidden = true; });
  if ($('#ftAAskSend')) $('#ftAAskSend').addEventListener('click', ftaSendAsk);
  if ($('#ftAAskText')) $('#ftAAskText').addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ftaSendAsk(); }
  });
  setInterval(ftaPollSel, 550);
  var ftEmbedWatching = false, ftEmbedLast = '';
  /* 原生内嵌网页窗始终压在 HTML 之上：标注编辑框 / AI 设置弹窗打开时先临时隐藏网页窗，
     关闭后按当前矩形恢复，避免弹层被网页窗盖住看不见 */
  function ftEmbedBlocked() {
    var c = $('#ftCompose'), s = $('#aiSetDlg');
    return !!((c && !c.hidden) || (s && !s.hidden));
  }
  function ftReportEmbed() {
    var e = $('#ftEmbed');
    if (!e || !ftPanel || ftPanel.hidden) return;
    var hidden = !!(e.hidden || e.offsetParent === null || ftEmbedBlocked());
    var r = e.getBoundingClientRect();
    var d = { left: Math.round(r.left), top: Math.round(r.top),
      width: Math.round(r.width), height: Math.round(r.height),
      dpr: window.devicePixelRatio || 1, hidden: hidden,
      iw: window.innerWidth, ih: window.innerHeight,
      sx: window.screenX, sy: window.screenY + (window.outerHeight - window.innerHeight) };
    var key = JSON.stringify(d);
    if (key === ftEmbedLast) return;
    ftEmbedLast = key;
    var api = litApi();
    if (api && api.report_embed_rect) api.report_embed_rect(d).then(function (r) {
      /* 后端确认区域裁剪生效（Win11）时收起 30px 让位条带，网页紧贴工具栏下方；否则保留条带让位 */
      if (r && typeof r.clip === 'boolean' && ftPanel) {
        var clipped = ftPanel.classList.contains('ft-clip');
        if (clipped !== r.clip) {
          ftPanel.classList.toggle('ft-clip', r.clip);
          ftEmbedLast = '';
          requestAnimationFrame(ftReportEmbed);
        }
      }
    }).catch(function () {});
  }
  function ftWatchEmbed() {
    if (ftEmbedWatching) { ftReportEmbed(); return; }
    ftEmbedWatching = true;
    var pending = false;
    function schedule() {
      if (pending) return;
      pending = true;
      requestAnimationFrame(function () { pending = false; ftReportEmbed(); });
    }
    if (window.ResizeObserver) {
      new ResizeObserver(schedule).observe($('#ftEmbed'));
      new ResizeObserver(schedule).observe($('#ftNotes'));
    }
    window.addEventListener('resize', schedule);
    window.addEventListener('scroll', schedule, true);
    $('#ftNotesBtn').addEventListener('click', schedule);
    /* HTML 弹层开合（标注编辑框 / AI 设置弹窗）时重新上报 hidden，让原生内嵌窗让位/归位 */
    if (window.MutationObserver) {
      var mo = new MutationObserver(schedule);
      [$('#ftCompose'), $('#aiSetDlg')].forEach(function (n) {
        if (n) mo.observe(n, { attributes: true, attributeFilter: ['hidden'] });
      });
    }
    /* 主窗口被拖动时不会触发 resize，轮询比对 screenX/screenY（缓存命中不发请求） */
    setInterval(schedule, 400);
    schedule();
  }
  function ftSyncNotesBtn() {
    var b = $('#ftNotesBtn');
    if (!b || !ftPanel) return;
    var hidden = window.innerWidth <= 999 ? !ftPanel.classList.contains('open-notes') : ftPanel.classList.contains('hide-notes');
    b.textContent = hidden ? '显示标注栏' : '隐藏标注栏';
  }
  window.addEventListener('resize', ftSyncNotesBtn, false);
  /* ---------- 内嵌原网页的导航（后退 / 前进 / 刷新）与尺寸调整 ---------- */
  function ftNav(action) {
    if (!ft.pmid) return;
    var a = litApi();
    if (a && typeof a.embed_nav === 'function') {
      try {
        Promise.resolve(a.embed_nav(ft.pmid, action)).then(function (r) {
          if (r && r.ok === false && r.error) toast(r.error);
        }).catch(function (e) { toast('操作失败：' + (e && e.message ? e.message : e)); });
      } catch (e) { toast('操作失败：' + e); }
      return;
    }
    toast('内嵌网页导航仅在桌面程序中可用');
  }
  /* 内嵌网页区尺寸：中间分割条左右拖动调整网页区/标注栏宽度，底部把手上下拖动调整网页区高度；
     结果记在本机，重开仍然生效；双击恢复默认。改动经 ResizeObserver -> ftReportEmbed 实时传导到原生网页窗。 */
  var FT_LAYOUT_KEY = 'litassistant.ft.layout.v1';
  var ftLayout = { notesW: 320, embedH: 0 };   /* embedH 为 0 表示自动铺满 */
  (function () {
    try {
      var d = JSON.parse(localStorage.getItem(FT_LAYOUT_KEY) || 'null');
      if (d && d.notesW >= 220 && d.notesW <= 720) ftLayout.notesW = Math.round(d.notesW);
      if (d && d.embedH >= 200 && d.embedH <= 3000) ftLayout.embedH = Math.round(d.embedH);
    } catch (e) {}
  })();
  function ftSaveLayout() {
    try { localStorage.setItem(FT_LAYOUT_KEY, JSON.stringify(ftLayout)); } catch (e) {}
  }
  function ftLayoutKick() {
    if (!ftPanel || ftPanel.hidden) return;
    ftEmbedLast = '';
    requestAnimationFrame(ftReportEmbed);
  }
  function ftApplyLayout() {
    if (!ftPanel) return;
    ftPanel.style.setProperty('--ft-notes-w', ftLayout.notesW + 'px');
    if (ftLayout.embedH > 0) {
      ftPanel.classList.add('ft-custom-h');
      ftPanel.style.setProperty('--ft-embed-h', ftLayout.embedH + 'px');
    } else {
      ftPanel.classList.remove('ft-custom-h');
      ftPanel.style.removeProperty('--ft-embed-h');
    }
    ftLayoutKick();
  }
  function ftSetNotesW(w) {
    var main = document.querySelector('.ft-main');
    if (!main) return;
    var rect = main.getBoundingClientRect();
    if (!rect.width) return;
    var maxW = Math.max(220, rect.width - 8 - 420);
    var v = Math.round(Math.max(220, Math.min(maxW, w)));
    if (v === ftLayout.notesW) return;
    ftLayout.notesW = v;
    ftPanel.style.setProperty('--ft-notes-w', v + 'px');
    ftLayoutKick();
  }
  function ftSetEmbedH(h) {
    var col = $('#ftCol');
    if (!col || !ftPanel) return;
    var rect = col.getBoundingClientRect();
    if (!rect.height) return;
    var maxH = rect.height - 9;
    var v = Math.round(Math.max(200, Math.min(maxH, h)));
    if (v >= maxH - 2) v = 0;   /* 拖到底即恢复自动铺满 */
    if (v === ftLayout.embedH) return;
    ftLayout.embedH = v;
    if (v > 0) {
      ftPanel.classList.add('ft-custom-h');
      ftPanel.style.setProperty('--ft-embed-h', v + 'px');
    } else {
      ftPanel.classList.remove('ft-custom-h');
      ftPanel.style.removeProperty('--ft-embed-h');
    }
    ftLayoutKick();
  }
  function ftBeginDrag(el, cls, pid, move) {
    el.classList.add('drag');
    document.documentElement.classList.add(cls);
    try { el.setPointerCapture(pid); } catch (e) {}
    function onMove(ev) { move(ev); }
    function onUp(ev) {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerup', onUp);
      el.removeEventListener('pointercancel', onUp);
      el.classList.remove('drag');
      document.documentElement.classList.remove(cls);
      try { el.releasePointerCapture(ev.pointerId); } catch (e) {}
      ftSaveLayout();
    }
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerup', onUp);
    el.addEventListener('pointercancel', onUp);
  }
  if ($('#ftSplit')) {
    var splitEl = $('#ftSplit');
    splitEl.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || window.innerWidth <= 999) return;
      e.preventDefault();
      ftBeginDrag(splitEl, 'ft-drag-x', e.pointerId, function (ev) {
        var main = document.querySelector('.ft-main');
        if (main) ftSetNotesW(main.getBoundingClientRect().right - ev.clientX - 4);
      });
    });
    splitEl.addEventListener('dblclick', function () {
      ftLayout.notesW = 320; ftApplyLayout(); ftSaveLayout();
    });
    splitEl.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') { ftSetNotesW(ftLayout.notesW + 16); ftSaveLayout(); e.preventDefault(); }
      else if (e.key === 'ArrowRight') { ftSetNotesW(ftLayout.notesW - 16); ftSaveLayout(); e.preventDefault(); }
    });
  }
  if ($('#ftHGrip')) {
    var gripEl = $('#ftHGrip');
    gripEl.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      var top = $('#ftCol').getBoundingClientRect().top;
      ftBeginDrag(gripEl, 'ft-drag-y', e.pointerId, function (ev) { ftSetEmbedH(ev.clientY - top); });
    });
    gripEl.addEventListener('dblclick', function () {
      ftLayout.embedH = 0; ftApplyLayout(); ftSaveLayout();
    });
    gripEl.addEventListener('keydown', function (e) {
      var col = $('#ftCol');
      if (!col) return;
      var cur = ftLayout.embedH || (col.getBoundingClientRect().height - 9);
      if (e.key === 'ArrowUp') { ftSetEmbedH(cur - 16); ftSaveLayout(); e.preventDefault(); }
      else if (e.key === 'ArrowDown') { ftSetEmbedH(cur + 16); ftSaveLayout(); e.preventDefault(); }
    });
  }
  if (ftPanel) ftApplyLayout();
  /* 桌面程序：pywebview.api 可能晚于本脚本注入，必须在点击时动态检测 */
  function litApi() {
    return (window.__litDesk && window.__litApi) || (window.pywebview && window.pywebview.api) || null;
  }
  function litIsDesk() {
    var a = litApi();
    return !!(a && a.open_original);
  }
  function litCall(name, args, msg) {
    var a = litApi();
    if (!a || typeof a[name] !== 'function') { toast('桌面桥接未就绪，请稍后重试'); return; }
    if (msg) toast(msg);
    try {
      return Promise.resolve(a[name].apply(a, args || [])).catch(function (e) {
        toast('操作失败：' + (e && e.message ? e.message : e));
      });
    } catch (e) { toast('操作失败：' + e); }
  }
  function litApplyDeskUI() {
    if (!litIsDesk()) return false;
    var rFullBtn = $('#readerFull');
    if (rFullBtn) {
      rFullBtn.textContent = '全文阅读';
      rFullBtn.title = '在主界面阅读区内打开出版商原文网页（可批注、AI 提问、纳入 Zotero）';
    }
    var rNewBtn = $('#ftNewTab');
    if (rNewBtn) {
      rNewBtn.textContent = '独立窗口打开 ↗';
      rNewBtn.title = '在独立顶层窗口打开出版商原网址（带批注/AI 浮层，共享登录态；便于单独登录或通过验证）';
    }
    return true;
  }
  if (!litApplyDeskUI()) {
    window.addEventListener('pywebviewready', litApplyDeskUI);
    setTimeout(litApplyDeskUI, 300);
    setTimeout(litApplyDeskUI, 1200);
  }
  if ($('#readerFull')) $('#readerFull').addEventListener('click', function () {
    if (!currentId) return;
    if (litIsDesk()) {
      openFull(currentId);
      litCall('open_original', [currentId], '正在主界面内打开原网址…');
      return;
    }
    /* 浏览器直接打开简报时无法内嵌原网页：回退为新标签页打开出版商原文 */
    var a = $('#readerBody a.go');
    window.open((a && a.href) || ('https://pubmed.ncbi.nlm.nih.gov/' + currentId + '/'), '_blank', 'noopener');
  });
  if ($('#ftClose')) $('#ftClose').addEventListener('click', closeFull);
  if ($('#ftBack')) $('#ftBack').addEventListener('click', function () { ftNav('back'); });
  if ($('#ftFwd')) $('#ftFwd').addEventListener('click', function () { ftNav('forward'); });
  if ($('#ftRefresh')) $('#ftRefresh').addEventListener('click', function () {
    if (ft.embed && litIsDesk()) { ftNav('reload'); return; }
    ftLoad(true);
  });
  if ($('#ftAnnotate')) $('#ftAnnotate').addEventListener('click', function () {
    if (ft.sel) ftCompose(ft.sel, false);
  });
  if ($('#ftAsk')) $('#ftAsk').addEventListener('click', ftAsk);
  if ($('#ftSelAsk')) $('#ftSelAsk').addEventListener('click', ftAsk);
  if ($('#ftText')) {
    $('#ftText').addEventListener('mouseup', ftOnSelect);
    $('#ftText').addEventListener('keyup', ftOnSelect);
    $('#ftText').addEventListener('scroll', function () {
      var bar = $('#ftProgressBar');
      if (!bar) return;
      var max = ftText.scrollHeight - ftText.clientHeight;
      bar.style.width = (max > 0 ? Math.min(100, ftText.scrollTop / max * 100) : 0) + '%';
    });
  }
  if ($('#ftComposeSave')) $('#ftComposeSave').addEventListener('click', function () { ftSaveNote(false); });
  if ($('#ftComposeCancel')) $('#ftComposeCancel').addEventListener('click', function () { $('#ftCompose').hidden = true; });
  if ($('#ftComposeDel')) $('#ftComposeDel').addEventListener('click', function () { ftSaveNote(true); });
  if ($('#ftNotesBtn')) $('#ftNotesBtn').addEventListener('click', function () {
    ftPanel.classList.toggle(window.innerWidth <= 999 ? 'open-notes' : 'hide-notes');
    ftSyncNotesBtn();
  });
  if ($('#ftZot')) $('#ftZot').addEventListener('click', function () { if (ft.pmid) pushZotero(ft.pmid); });
  if ($('#ftSrc')) $('#ftSrc').addEventListener('click', function () {
    if (!ft.pmid) return;
    if (litIsDesk() && litApi() && typeof litApi().open_pubmed === 'function') {
      litCall('open_pubmed', [ft.pmid], '正在内嵌打开 PubMed 页面…');
      return;
    }
    window.open('https://pubmed.ncbi.nlm.nih.gov/' + encodeURIComponent(ft.pmid) + '/', '_blank', 'noopener');
  });
  if ($('#ftNewTab')) $('#ftNewTab').addEventListener('click', function () {
    if (!ft.pmid) return;
    if (litIsDesk() && litApi().open_standalone) {
      litCall('open_standalone', [ft.pmid], '正在独立窗口打开原网址…');
      return;
    }
    var a = $('#readerBody a.go');
    var u = ft.url || (a && a.href) ||
      ('https://pubmed.ncbi.nlm.nih.gov/' + ft.pmid + '/');
    if (u && u !== '#') window.open(u, '_blank', 'noopener');
    else toast('还没有可用的原文链接');
  });
  (function () {
    var m = /^#read\/(\d+)$/.exec(location.hash || '');
    if (m && itemById(m[1])) { showReader(m[1]); if (litIsDesk()) openFull(m[1]); return; }
    /* 主页面被刷新（调试或误触 Ctrl+R）后，若内嵌原网页窗仍在运行则恢复阅读区，
       避免原生窗脱离布局浮在主界面上方 */
    if (litIsDesk() && (!ftPanel || ftPanel.hidden)) {
      var tries = 0;
      (function pollState() {
        var a = litApi();
        if (!a || typeof a.embed_state !== 'function') {
          if (++tries < 15) setTimeout(pollState, 400);
          return;
        }
        Promise.resolve(a.embed_state()).then(function (r) {
          var it = r && r.ok && r.items && r.items[0];
          if (it && it.pmid && itemById(it.pmid) && (!ftPanel || ftPanel.hidden)) {
            showReader(it.pmid);
            openFull(it.pmid);
          }
        }).catch(function () {});
      })();
    }
  })();
  window.addEventListener('litEmbedClosed', function () {
    if (!ftPanel || ftPanel.hidden || !ft.embed) return;
    closeFull();
    toast('原网页窗口已关闭，已返回文献详情');
  });
  if ($('#ftNoteList')) $('#ftNoteList').addEventListener('click', function (e) {
    var card = e.target.closest && e.target.closest('[data-note]');
    if (!card) return;
    var id = card.dataset.note;
    var act = e.target.closest && e.target.closest('[data-act]');
    var n0 = ft.notes.filter(function (x) { return x.id === id; })[0];
    if (ft.embed) {
      /* 内嵌原网页模式：编辑 / 删除都改走标注栏顶部「阅读助手」里的内联表单，点击条目则让原文高亮定位并闪烁 */
      if (act && act.dataset.act === 'edit') { ftaEdit(n0); return; }
      if (act && act.dataset.act === 'del') { ftaDeleteNote(id); return; }
      ftaLocate(id);
      return;
    }
    if (act && act.dataset.act === 'edit') {
      if (n0) ftCompose(n0, true);
      return;
    }
    if (act && act.dataset.act === 'del') {
      if (n0) { ft.sel = { start: n0.start, end: n0.end, quote: n0.quote }; ftCompose(n0, true); ftSaveNote(true); }
      return;
    }
    var mk = ftText.querySelector('.ft-mark[data-note="' + id.replace(/"/g, '\\"') + '"]');
    if (mk) mk.scrollIntoView({ block: 'center' });
  });

  /* 阅读排版：字号 / 行距 / 字体 / 版宽，设置记在本机 */
  var FT_TYPO_KEY = 'litassistant.reading.v1';
  var ftTypo = { fs: 15, lh: 1.85, font: 'serif', width: 'normal' };
  (function () {
    try {
      var d = JSON.parse(localStorage.getItem(FT_TYPO_KEY) || 'null');
      if (d && d.fs >= 13 && d.fs <= 22) ftTypo.fs = d.fs;
      if (d && [1.6, 1.85, 2.1].indexOf(d.lh) >= 0) ftTypo.lh = d.lh;
      if (d && (d.font === 'serif' || d.font === 'sans')) ftTypo.font = d.font;
      if (d && (d.width === 'normal' || d.width === 'wide')) ftTypo.width = d.width;
    } catch (e) {}
  })();
  function ftApplyTypo() {
    if (!ftText) return;
    ftText.style.fontSize = ftTypo.fs + 'px';
    ftText.style.lineHeight = String(ftTypo.lh);
    ftText.style.fontFamily = ftTypo.font === 'serif'
      ? 'Georgia, "Songti SC", "Noto Serif SC", serif'
      : 'system-ui, -apple-system, "Microsoft YaHei", sans-serif';
    ftText.style.maxWidth = ftTypo.width === 'wide' ? '980px' : '760px';
    ftText.style.margin = '0 auto';
    var lhBtn = $('#ftTypoLh'), fontBtn = $('#ftTypoFont'), widthBtn = $('#ftTypoWidth');
    if (lhBtn) { lhBtn.textContent = '行距 ' + ({ 1.6: '紧凑', 1.85: '标准', 2.1: '宽松' }[ftTypo.lh] || '标准'); lhBtn.classList.toggle('on', ftTypo.lh !== 1.85); }
    if (fontBtn) { fontBtn.textContent = '字体 ' + (ftTypo.font === 'serif' ? '衬线' : '无衬线'); fontBtn.classList.toggle('on', ftTypo.font !== 'serif'); }
    if (widthBtn) { widthBtn.textContent = '版宽 ' + (ftTypo.width === 'wide' ? '宽' : '标准'); widthBtn.classList.toggle('on', ftTypo.width !== 'normal'); }
    try { localStorage.setItem(FT_TYPO_KEY, JSON.stringify(ftTypo)); } catch (e) {}
  }
  if ($('#ftTools')) $('#ftTools').addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-typo]');
    if (!b) return;
    var a = b.dataset.typo;
    if (a === 'fs-') ftTypo.fs = Math.max(13, ftTypo.fs - 1);
    else if (a === 'fs+') ftTypo.fs = Math.min(22, ftTypo.fs + 1);
    else if (a === 'lh') {
      var arr = [1.6, 1.85, 2.1];
      ftTypo.lh = arr[(arr.indexOf(ftTypo.lh) + 1) % arr.length];
    } else if (a === 'font') ftTypo.font = ftTypo.font === 'serif' ? 'sans' : 'serif';
    else if (a === 'width') ftTypo.width = ftTypo.width === 'wide' ? 'normal' : 'wide';
    else if (a === 'reset') ftTypo = { fs: 15, lh: 1.85, font: 'serif', width: 'normal' };
    ftApplyTypo();
  });
  ftApplyTypo();

  /* ---------- 推送到本机 Zotero（经同步服务代理调用 Zotero 10 本地 API） ---------- */
  var zotBusy = false, zotSeq = 0;
  function zotLabel(text, done) {
    var b = document.getElementById('readerZot');
    if (!b) return;
    b.textContent = text;
    b.classList.toggle('done', !!done);
  }
  function zotCheckState(id) {
    var b = document.getElementById('readerZot');
    if (!b || !id) return;
    var seq = ++zotSeq;
    zotLabel('推送到 Zotero', false);
    apiFetch(syncBase + '/api/zotero/status?pmids=' + encodeURIComponent(id), { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (seq !== zotSeq || zotBusy || currentId !== id) return;
        if (d && d.pushed && d.pushed.indexOf(id) !== -1) zotLabel('✓ 已在 Zotero', true);
        else zotLabel('推送到 Zotero', false);
      })
      .catch(function () {});
  }
  function pushZotero(id) {
    if (!id || zotBusy) return;
    if (!syncBase) { toast('未配置同步服务地址，无法推送'); return; }
    zotBusy = true;
    zotSeq++;
    var b = document.getElementById('readerZot');
    if (b) b.disabled = true;
    zotLabel('推送中…', false);
    toast('正在推送到 Zotero…若 Zotero 弹出授权框，请选择 Always Allow', '知道了', function () {});
    apiFetch(syncBase + '/api/zotero/push', {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain' },
      body: JSON.stringify({ pmids: [id] })
    })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        zotBusy = false;
        if (b) b.disabled = false;
        var res = d && d.results && d.results[0];
        if (d && d.ok && res && res.status === 'created') {
          zotLabel('✓ 已在 Zotero', true);
          toast('已推送到 Zotero：' + (res.collection_path || 'LitAssistant'));
        } else if (d && d.ok && res && res.status === 'duplicate') {
          zotLabel('✓ 已在 Zotero', true);
          toast(res.message || '该文献已在 Zotero 中，未重复推送');
        } else {
          zotLabel('推送到 Zotero', false);
          toast('推送失败：' + ((res && res.error) || (d && d.error) || '未知错误'));
        }
      })
      .catch(function () {
        zotBusy = false;
        if (b) b.disabled = false;
        zotLabel('推送到 Zotero', false);
        toast('推送失败：无法连接同步服务 ' + syncBase);
      });
  }
  $('#readerZot').addEventListener('click', function () { pushZotero(currentId); });

  /* 列表点击 / 键盘进入详情，标记、收藏与原文摘要按钮优先 */
  content.addEventListener('click', function (e) {
    var sc = e.target.closest('.sc');
    if (sc) {
      e.preventDefault();
      e.stopPropagation();
      var schost = sc.closest('.item');
      if (schost) setScore(sc.dataset.sc, schost.dataset.id);
      return;
    }
    var mk = e.target.closest('.mk');
    if (mk) {
      e.preventDefault();
      e.stopPropagation();
      var host = mk.closest('.item');
      if (host) toggleMark(mk.dataset.mk, host.dataset.id);
      return;
    }
    var ab = e.target.closest('.abs-head');
    if (ab) {
      e.preventDefault();
      e.stopPropagation();
      var box = ab.closest('.abs');
      if (!box) return;
      var opened = box.classList.toggle('open');
      ab.setAttribute('aria-expanded', opened ? 'true' : 'false');
      var tt = $('.abs-toggle-txt', ab);
      if (tt) tt.textContent = opened ? '收起 ▴' : '展开 ▾';
      return;
    }
    var bm = e.target.closest('.bm');
    if (bm) {
      e.preventDefault();
      e.stopPropagation();
      toggleFav(bm.dataset.bm);
      return;
    }
    var item = e.target.closest('.item');
    if (!item || item.dataset.kind === 'low') return;
    if (e.target.closest('a')) return;
    var sel = window.getSelection ? String(window.getSelection()).trim() : '';
    if (sel) return;
    openFromList(item.dataset.id);
  });
  content.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    var t = e.target;
    if (!t.classList || !t.classList.contains('item')) return;
    if (t.dataset.kind === 'low' || t.closest('a,button')) return;
    e.preventDefault();
    openFromList(t.dataset.id);
  });

  /* ---------- 快捷键 ---------- */
  document.addEventListener('keydown', function (e) {
    var tgt = e.target || {};
    var typing = tgt.tagName === 'INPUT' || tgt.tagName === 'TEXTAREA' || tgt.tagName === 'SELECT' || tgt.isContentEditable === true;
    if (e.key === 'Escape') {
      if (aiSetDlg && !aiSetDlg.hidden) { e.preventDefault(); aiSetDlg.hidden = true; return; }
      if (aiPanel && !aiPanel.hidden) { e.preventDefault(); closeAi(); return; }
      if (ftPanel && !ftPanel.hidden) { e.preventDefault(); closeFull(); return; }
      if (tabsEl && tabsEl.classList.contains('open')) { e.preventDefault(); tabsEl.classList.remove('open'); return; }
      if (readerOpen) { e.preventDefault(); closeViaBack(); return; }
      if (document.activeElement === qInput || qInput.value) {
        if (qInput.value) { qInput.value = ''; state.q = ''; qClear.hidden = true; apply(); }
        qInput.blur();
      }
      return;
    }
    if (typing) return;
    if (readerOpen) {
      if (e.key === 'ArrowLeft') { e.preventDefault(); goSibling(-1); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); goSibling(1); }
      return;
    }
    var tag = (document.activeElement && document.activeElement.tagName) || '';
    if ((e.key === '/' || e.key === 'Slash') && !/^(INPUT|TEXTAREA|SELECT)$/.test(tag) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      qInput.focus();
      qInput.select();
    }
  });

  /* ---------- 阅读进度条与返回顶部 ---------- */
  var progress = $('#progress');
  var totop = $('#totop');
  var ticking = false;
  function onScroll() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function () {
      ticking = false;
      if (readerOpen || content.hidden) return;
      var sc = (aiScrollDocked && mainColEl) ? mainColEl : null;
      var y = sc ? sc.scrollTop : window.scrollY;
      var max = sc ? (sc.scrollHeight - sc.clientHeight) : (document.documentElement.scrollHeight - window.innerHeight);
      var p = max > 0 ? Math.min(1, Math.max(0, y / max)) : 0;
      progress.style.transform = 'scaleX(' + p.toFixed(4) + ')';
      totop.classList.toggle('show', y > 700);
    });
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  totop.addEventListener('click', function () { mainScrollTo(0, true); });

  /* ---------- 吸顶高度测量（顶栏高度随视口变化）与筛选条件折叠 ---------- */
  var topbarEl = $('#topbar');
  var toolbarEl = $('#toolbar');
  var tbToggle = $('#tbToggle');
  var TB_KEY = 'litassistant.toolbar.v2';
  function measureSticky() {
    if (!topbarEl || !toolbarEl) return;
    var th = Math.round(topbarEl.getBoundingClientRect().height);
    var sh = Math.round(toolbarEl.getBoundingClientRect().height);
    var gh = tabsEl ? Math.round(tabsEl.getBoundingClientRect().height) : 0;
    if (th > 0) document.documentElement.style.setProperty('--tb-real', th + 'px');
    if (th > 0 && sh > 0) document.documentElement.style.setProperty('--stick', (th + sh) + 'px');
    if (th > 0 && sh > 0) document.documentElement.style.setProperty('--stick-all', (th + sh + gh + 8) + 'px');
  }
  if (typeof ResizeObserver === 'function' && topbarEl && toolbarEl) {
    try {
      var ro = new ResizeObserver(measureSticky);
      ro.observe(topbarEl);
      ro.observe(toolbarEl);
      if (tabsEl) ro.observe(tabsEl);
    } catch (e) {}
  }
  window.addEventListener('resize', measureSticky);
  if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
    try { document.fonts.ready.then(measureSticky); } catch (e) {}
  }
  /* 筛选条件折叠：折叠后只保留结果计数、清除筛选、筛选按钮与同步状态（吸顶更矮、内容区更大）；
     宽屏默认展开、窄屏默认折叠，手动选择记在本机；折叠时按钮显示生效中的条件数量 */
  function tbActiveCount() {
    var n = 0;
    if (state.kind !== 'all') n++;
    if (state.ptype !== 'all') n++;
    if (state.mark !== 'all') n++;
    if (state.sort !== 'default') n++;
    return n;
  }
  function setToolbarOpen(open, persist) {
    if (!toolbarEl || !tbToggle) return;
    toolbarEl.classList.toggle('tb-collapsed', !open);
    tbToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    var n = tbActiveCount();
    tbToggle.textContent = open ? '收起筛选 ▴' : ('筛选 ▾' + ((!open && n) ? ' · ' + n : ''));
    tbToggle.title = open ? '折叠筛选条件，只保留结果计数与同步状态' : '展开筛选条件（栏目、文献类型、排序、标记与我的评分、导入导出）';
    if (persist) { try { localStorage.setItem(TB_KEY, open ? 'open' : 'closed'); } catch (e) {} }
    measureSticky();
  }
  (function () {
    var saved = null;
    try { saved = localStorage.getItem(TB_KEY); } catch (e) {}
    /* 默认展开（窄屏也一样：顶部只保留搜索栏与筛选条件）；手动收起会记在本机 */
    var open = saved !== 'closed';
    setToolbarOpen(open, false);
  })();
  if (tbToggle && toolbarEl) {
    tbToggle.addEventListener('click', function () {
      setToolbarOpen(toolbarEl.classList.contains('tb-collapsed'), true);
    });
  }

  /* ---------- AI 助手：问文献（当前文献 / 全库）与课题共建 ---------- */
  var aiPanel = $('#aiPanel');
  var mainColEl = $('#mainCol');
  var aiBtn = $('#aiBtn');
  var aiCloseBtn = $('#aiCloseBtn');
  var aiSetBtn = $('#aiSetBtn');
  var aiSetDlg = $('#aiSetDlg');
  var aiSetClose = $('#aiSetClose');
  var aiTabs = $('#aiTabs');
  var aiChatPane = $('#aiChatPane');
  var aiTopicPane = $('#aiTopicPane');
  var aiScope = $('#aiScope');
  var aiCtx = $('#aiCtx');
  var aiLog = $('#aiLog');
  var aiEmpty = $('#aiEmpty');
  var aiForm = $('#aiForm');
  var aiInput = $('#aiInput');
  var aiSendBtn = $('#aiSend');
  var aiDeep = $('#aiDeep');
  var readerAsk = $('#readerAsk');

  /* 对话持久化：按会话保存（全库 library / 各文献 r:PMID），刷新或关闭页面后可继续 */
  var AI_STORE_KEY = 'litassistant.aiChat.v2';
  var aiStore = { library: [], reader: {} };
  (function () {
    try {
      var raw = JSON.parse(localStorage.getItem(AI_STORE_KEY) || 'null');
      var ok = function (m) { return m && (m.r === 'user' || m.r === 'assistant') && typeof m.text === 'string'; };
      if (raw && Array.isArray(raw.library)) aiStore.library = raw.library.filter(ok);
      if (raw && raw.reader && typeof raw.reader === 'object') {
        Object.keys(raw.reader).forEach(function (k) {
          if (Array.isArray(raw.reader[k])) aiStore.reader[k] = raw.reader[k].filter(ok);
        });
      }
    } catch (e) {}
  })();
  var ai = { tab: 'chat', scope: 'library', busy: false, ctrl: null, readerPmid: null };

  function aiConvoKey() {
    return ai.scope === 'reader' ? ('r:' + (ai.readerPmid || currentId || '')) : 'library';
  }
  function aiConvo() {
    var k = aiConvoKey();
    if (k === 'library') return aiStore.library;
    if (!aiStore.reader[k]) aiStore.reader[k] = [];
    return aiStore.reader[k];
  }
  function aiSaveStore() {
    try {
      var clip = function (m) {
        var t = String(m.text || '');
        if (t.length > 8000) t = t.slice(0, 8000) + '\n…（内容过长，已截断保存）';
        return { r: m.r, text: t, err: m.err || '', meta: m.meta || '', sources: m.sources || [] };
      };
      var lib = aiStore.library.slice(-40).map(clip);
      var keys = Object.keys(aiStore.reader);
      if (keys.length > 12) {
        keys.sort(function (a, b) {
          var la = aiStore.reader[a], lb = aiStore.reader[b];
          return (la[la.length - 1] && la[la.length - 1].ts || 0) - (lb[lb.length - 1] && lb[lb.length - 1].ts || 0);
        });
        keys.slice(0, keys.length - 12).forEach(function (k) { delete aiStore.reader[k]; });
      }
      var rd = {};
      Object.keys(aiStore.reader).forEach(function (k) { rd[k] = aiStore.reader[k].slice(-30).map(clip); });
      localStorage.setItem(AI_STORE_KEY, JSON.stringify({ library: lib, reader: rd }));
    } catch (e) {}
  }
  function aiHistoryForApi() {
    var recs = aiConvo(), out = [];
    for (var i = 0; i < recs.length; i++) {
      var m = recs[i];
      if (m.r === 'user') {
        var next = recs[i + 1];
        if (!next || next.r !== 'assistant' || next.err) continue;  /* 未得到回答或失败的提问不送入模型 */
        out.push({ role: 'user', content: m.text || '' });
      } else if (m.r === 'assistant' && !m.err) {
        out.push({ role: 'assistant', content: m.text || '' });
      }
    }
    return out.slice(-8);
  }
  function aiPaintMsg(m) {
    if (aiEmpty) aiEmpty.hidden = true;
    var d = document.createElement('div');
    d.className = 'msg ' + (m.r === 'user' ? 'u' : 'a');
    var body = document.createElement('span');
    body.className = 'body';
    if (m.r === 'user') body.textContent = m.text || '';
    else if (!m.text) body.textContent = m.err || '（没有返回内容）';
    else body.innerHTML = aiFormat(m.text);
    d.appendChild(body);
    if (m.r === 'assistant' && m.sources && m.sources.length) aiRenderSources(d, m.sources);
    if (m.meta || m.err) {
      var meta = document.createElement('span');
      meta.className = 'meta';
      meta.textContent = [m.meta, m.err].filter(Boolean).join(' · ');
      d.appendChild(meta);
    }
    if (m.r === 'assistant' && m.err && !m.text) d.classList.add('err');
    aiLog.appendChild(d);
    return d;
  }
  function aiRenderConvo() {
    $$('.msg', aiLog).forEach(function (m) { m.remove(); });
    var conv = aiConvo();
    if (aiEmpty) aiEmpty.hidden = conv.length > 0;
    conv.forEach(function (m) { aiPaintMsg(m); });
    aiLog.scrollTop = aiLog.scrollHeight;
  }

  function aiEsc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function aiFormat(text) {
    var h = aiEsc(text);
    h = h.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    h = h.replace(/^#{1,4}\s*(.+)$/gm, '<strong>$1</strong>');
    h = h.replace(/\[PMID:(\d+)\]/g, '<button type="button" class="pm-inline" data-pmid="$1">PMID:$1</button>');
    return h;
  }
  function aiUpdateCtx() {
    if (ai.scope === 'reader') {
      var it = currentId ? itemById(currentId) : null;
      var h = it ? ($('h3', it) || $('.t', it)) : null;
      var t = h ? h.textContent.trim() : '';
      aiCtx.textContent = currentId ? ('范围：当前文献 PMID ' + currentId + (t ? ' · ' + t.slice(0, 46) : '')) : '范围：当前文献（请先打开一篇文献详情）';
    } else {
      aiCtx.textContent = '范围：全库文献（按问题自动选最相关的 6 篇作依据，可跨课题）';
    }
    $$('button[data-scope]', aiScope).forEach(function (b) {
      var on = b.dataset.scope === ai.scope;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      if (b.dataset.scope === 'reader') b.disabled = !currentId;
    });
  }
  function aiSetTab(tab) {
    ai.tab = tab === 'topic' ? 'topic' : 'chat';
    $$('button[data-aitab]', aiTabs).forEach(function (b) {
      var on = b.dataset.aitab === ai.tab;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    aiChatPane.hidden = ai.tab !== 'chat';
    aiTopicPane.hidden = ai.tab !== 'topic';
    if (ai.tab === 'topic') {
      if (typeof tpResetForm === 'function') tpResetForm();
      if (aiTopicList && typeof aiLoadTopics === 'function') aiLoadTopics();
      if (typeof aiRunRefresh === 'function') aiRunRefresh();
    }
  }
  /* 宽屏停靠 AI 侧栏时：主界面改为 #mainCol 内部滚动（主列自己的滚动条），侧栏内部独立滚动；
     打开 / 关闭侧栏或跨 1000px 断点缩放窗口时迁移滚动位置，避免页面跳回顶部 */
  var aiScrollDocked = false;
  function aiSyncScrollMode(forceY) {
    if (!mainColEl) return;
    var docked = !!(aiPanel && !aiPanel.hidden && aiDocked());
    if (docked === aiScrollDocked) {
      if (typeof forceY === 'number' && docked) mainColEl.scrollTop = forceY;
      return;
    }
    var y = (typeof forceY === 'number') ? forceY : (aiScrollDocked ? mainColEl.scrollTop : window.scrollY);
    aiScrollDocked = docked;
    if (docked) {
      mainColEl.scrollTop = y;
      if (window.scrollY) window.scrollTo(0, 0);
    } else {
      mainColEl.scrollTop = 0;
      window.scrollTo(0, y);
    }
    onScroll();
  }
  function mainScrollTop() {
    return (aiScrollDocked && mainColEl) ? mainColEl.scrollTop : window.scrollY;
  }
  function mainScrollTo(y, smooth) {
    if (aiScrollDocked && mainColEl) {
      if (smooth && mainColEl.scrollTo) mainColEl.scrollTo({ top: y, behavior: 'smooth' });
      else mainColEl.scrollTop = y;
    } else if (smooth) {
      window.scrollTo({ top: y, behavior: 'smooth' });
    } else {
      window.scrollTo(0, y);
    }
  }
  if (mainColEl) mainColEl.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', function () { aiSyncScrollMode(); });

  function openAi(opts) {
    opts = opts || {};
    var wasHidden = aiPanel.hidden;
    var y0 = wasHidden ? window.scrollY : -1;
    if (opts.scope) {
      var pm = opts.scope === 'reader' ? currentId : null;
      if (ai.scope !== opts.scope || (opts.scope === 'reader' && ai.readerPmid !== pm)) {
        ai.scope = opts.scope;
        ai.readerPmid = pm;
      }
    }
    aiPanel.hidden = false;
    document.documentElement.classList.add('ai-open');
    aiSyncScrollMode(wasHidden && y0 >= 0 ? y0 : undefined);
    if (aiBtn) aiBtn.setAttribute('aria-expanded', 'true');
    if (opts.tab) aiSetTab(opts.tab);
    if (!ai.busy) aiRenderConvo();
    aiUpdateCtx();
    if (ai.tab === 'chat') {
      try { if (window.matchMedia('(min-width:761px)').matches) aiInput.focus(); } catch (e) {}
    }
  }
  function closeAi() {
    if (ai.ctrl) { try { ai.ctrl.abort(); } catch (e) {} }
    var wasOpen = !aiPanel.hidden;
    var y0 = (wasOpen && aiScrollDocked && mainColEl) ? mainColEl.scrollTop : -1;
    aiPanel.hidden = true;
    document.documentElement.classList.remove('ai-open');
    if (wasOpen) aiSyncScrollMode(y0 >= 0 ? y0 : undefined);
    if (aiBtn) aiBtn.setAttribute('aria-expanded', 'false');
  }
  function aiDocked() {
    try { return window.matchMedia('(min-width:1000px)').matches; } catch (e) { return window.innerWidth >= 1000; }
  }
  function aiAddMsg(role, text) {
    if (aiEmpty) aiEmpty.hidden = true;
    var d = document.createElement('div');
    d.className = 'msg ' + (role === 'user' ? 'u' : 'a');
    var body = document.createElement('span');
    body.className = 'body';
    body.textContent = text || '';
    d.appendChild(body);
    aiLog.appendChild(d);
    aiLog.scrollTop = aiLog.scrollHeight;
    return d;
  }
  function aiRenderSources(el, sources) {
    var box = document.createElement('div');
    box.className = 'src';
    sources.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'src-chip';
      b.dataset.pmid = s.pmid;
      b.title = (s.title || '') + '（点击打开）';
      b.textContent = 'PMID ' + s.pmid + (s.journal ? ' · ' + s.journal : '');
      box.appendChild(b);
    });
    el.appendChild(box);
  }
  function openCitation(pmid) {
    if (!pmid) return;
    var it = itemById(pmid);
    if (!it) {
      window.open('https://pubmed.ncbi.nlm.nih.gov/' + encodeURIComponent(pmid) + '/', '_blank', 'noopener');
      return;
    }
    /* 宽屏停靠模式：保留侧栏继续追问；窄屏覆盖模式：收起侧栏再打开文献 */
    if (!aiDocked()) closeAi();
    var tp = it.dataset.topic;
    if (tp && state.topic !== tp) setTopic(tp);
    if (readerOpen) {
      try { history.replaceState({ reader: pmid }, ''); } catch (e) {}
      showReader(pmid);
    } else {
      openFromList(pmid);
    }
  }
  aiLog.addEventListener('click', function (e) {
    var b = e.target.closest('.src-chip, .pm-inline');
    if (b) openCitation(b.dataset.pmid);
  });

  function aiSend() {
    var text = aiInput.value.trim();
    if (!text || ai.busy) return;
    if (ai.scope === 'reader' && !currentId) { toast('请先打开一篇文献，再问当前文献'); return; }
    if (!syncBase) { toast('未连接本机服务：请先启动手机访问服务（桌面「手机访问简报」）'); return; }
    aiInput.value = '';
    aiInput.style.height = '';
    var conv = aiConvo();
    conv.push({ r: 'user', text: text, ts: Date.now() });
    aiSaveStore();
    aiAddMsg('user', text);
    var deep = !!(aiDeep && aiDeep.checked);
    var aEl = aiAddMsg('assistant', '');
    var bodyEl = $('.body', aEl);
    bodyEl.innerHTML = '<span class="meta">' + (deep ? '正在深度思考（启用 qwen3 推理，通常需要 1–3 分钟）…' : '正在思考…') + '</span>';
    var full = '', errText = '', sources = [], done = false;
    var scopeKey = ai.scope;
    ai.busy = true;
    aiSendBtn.disabled = true;
    var payload = { mode: scopeKey === 'reader' ? 'reader' : 'library', question: text,
      history: aiHistoryForApi(), deep: deep };
    if (scopeKey === 'reader') {
      payload.pmid = currentId;
      if (ftPanel && !ftPanel.hidden && ft.pmid === currentId) {
        var quote = ai.ftQuote || '';
        var idx = quote ? ft.text.indexOf(quote.slice(0, 80)) : -1;
        payload.fulltext = idx >= 0
          ? ft.text.slice(Math.max(0, idx - 6000), Math.min(ft.text.length, idx + 6000))
          : ft.text.slice(0, 12000);
        payload.notes = ft.notes.slice(0, 30);
      }
    }
    ai.ftQuote = '';
    var ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
    ai.ctrl = ctrl;

    function finish(meta) {
      if (done) return;
      done = true;
      ai.busy = false;
      aiSendBtn.disabled = false;
      ai.ctrl = null;
      if (full) bodyEl.innerHTML = aiFormat(full);
      else bodyEl.textContent = errText || '（没有返回内容）';
      if (sources.length && scopeKey === 'library') aiRenderSources(aEl, sources);
      if (meta || errText) {
        var m = document.createElement('span');
        m.className = 'meta';
        m.textContent = [meta, errText].filter(Boolean).join(' · ');
        aEl.appendChild(m);
      }
      if (errText && !full) aEl.classList.add('err');
      conv.push({
        r: 'assistant', text: full || '', err: errText || '', meta: meta || '',
        sources: (sources.length && scopeKey === 'library') ? sources : [], ts: Date.now()
      });
      aiSaveStore();
      aiLog.scrollTop = aiLog.scrollHeight;
    }
    function handleChunk(chunk) {
      chunk.split('\n').forEach(function (line) {
        if (line.indexOf('data:') !== 0) return;
        var obj;
        try { obj = JSON.parse(line.slice(5).trim()); } catch (e) { return; }
        if (obj.type === 'delta') {
          full += obj.text || '';
          bodyEl.textContent = full;
          if (aiLog.scrollHeight - aiLog.scrollTop - aiLog.clientHeight < 140) aiLog.scrollTop = aiLog.scrollHeight;
        } else if (obj.type === 'error') {
          errText = obj.error || 'AI 请求失败';
        } else if (obj.type === 'done') {
          sources = obj.sources || [];
          var meta = obj.model ? (obj.model + (obj.elapsed != null ? ' · ' + obj.elapsed + 's' : '')) : '';
          finish(meta);
        }
      });
    }
    function pump(rd, dec, buf) {
      return rd.read().then(function (res) {
        if (res.done) {
          if (buf && buf.trim()) handleChunk(buf);
          if (!done) finish('');
          return;
        }
        buf += dec.decode(res.value, { stream: true });
        var idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          var chunk = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          handleChunk(chunk);
        }
        return pump(rd, dec, buf);
      });
    }
    apiFetch(syncBase + '/api/ai/chat', {
      method: 'POST', headers: { 'Content-Type': 'text/plain' },
      body: JSON.stringify(payload), cache: 'no-store', signal: ctrl ? ctrl.signal : undefined
    }).then(function (resp) {
      if (!resp.ok || !resp.body) throw new Error('服务返回 HTTP ' + resp.status);
      return pump(resp.body.getReader(), new TextDecoder('utf-8'), '');
    }).catch(function (err) {
      if (!errText) {
        if (err && err.name === 'AbortError') errText = '已取消';
        else errText = '无法连接本机服务：请确认「拾微」已打开并正在运行。';
      }
      finish('');
    });
  }

  aiForm.addEventListener('submit', function (e) { e.preventDefault(); aiSend(); });
  aiInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.isComposing) { e.preventDefault(); aiSend(); }
  });
  aiInput.addEventListener('input', function () {
    aiInput.style.height = 'auto';
    aiInput.style.height = Math.min(120, aiInput.scrollHeight) + 'px';
  });
  if (aiEmpty) {
    aiEmpty.addEventListener('click', function (e) {
      var c = e.target.closest('.ai-chip');
      if (!c) return;
      if (ai.scope === 'reader' && !currentId) { toast('请先打开一篇文献'); return; }
      aiInput.value = c.dataset.ask || '';
      aiSend();
    });
  }
  aiBtn.addEventListener('click', function () {
    if (aiPanel && !aiPanel.hidden) closeAi();
    else openAi({ tab: 'chat', scope: 'library' });
  });
  if (readerAsk) readerAsk.addEventListener('click', function () {
    openAi({ tab: 'chat', scope: 'reader' });
  });
  aiCloseBtn.addEventListener('click', closeAi);
  aiTabs.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-aitab]');
    if (b) aiSetTab(b.dataset.aitab);
  });
  aiScope.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-scope]');
    if (!b) return;
    var sc = b.dataset.scope;
    if (sc === ai.scope) return;
    if (sc === 'reader' && !currentId) { toast('请先打开一篇文献，再问当前文献'); return; }
    ai.scope = sc;
    ai.readerPmid = sc === 'reader' ? currentId : null;
    aiRenderConvo();
    aiUpdateCtx();
  });

  /* ---------- AI 接口设置（独立版：只支持在线模型 OpenAI 兼容接口，不提供本地模型选项） ---------- */
  var setBaseUrl = $('#setBaseUrl'), setModel = $('#setModel'), setKey = $('#setKey');
  var setTemp = $('#setTemp'), setCtx = $('#setCtx');
  var setOpenaiBox = $('#setOpenai');
  var aiSetMsg = $('#aiSetMsg'), aiTestConn = $('#aiTestConn'), aiSaveSet = $('#aiSaveSet');
  var setProvider = 'openai', setHasKey = false;

  function setMsg(text, cls) {
    aiSetMsg.textContent = text || '';
    aiSetMsg.className = 'ai-set-msg' + (cls ? ' ' + cls : '');
  }
  function setProviderUI() {
    setProvider = 'openai';
    if (setOpenaiBox) setOpenaiBox.hidden = false;
  }
  function aiFillSettings(s) {
    if (!s) return;
    setProviderUI();
    setBaseUrl.value = (s.openai && s.openai.base_url) || '';
    setModel.value = (s.openai && s.openai.model) || '';
    setHasKey = !!(s.openai && s.openai.has_key);
    setKey.value = '';
    setKey.placeholder = setHasKey ? ('已保存 ' + ((s.openai && s.openai.key_hint) || '') + '，留空沿用') : 'sk-...';
    setTemp.value = s.temperature != null ? s.temperature : 0.3;
    setCtx.value = s.num_ctx != null ? s.num_ctx : 16384;
  }
  function aiCollectSettings() {
    return {
      provider: 'openai',
      temperature: parseFloat(setTemp.value) || 0.3,
      num_ctx: parseInt(setCtx.value, 10) || 16384,
      openai: { base_url: setBaseUrl.value.trim(), model: setModel.value.trim(), api_key: setKey.value.trim() }
    };
  }
  function aiPostJson(path, body, opts) {
    if (!syncBase) return Promise.reject(new Error('未连接本机服务：请先打开「拾微」'));
    var ao = {
      method: 'POST', headers: { 'Content-Type': 'text/plain' }, body: JSON.stringify(body), cache: 'no-store'
    };
    if (opts && opts.signal) ao.signal = opts.signal;
    return apiFetch(syncBase + path, ao).then(function (r) {
      return r.json().catch(function () { throw new Error('服务返回异常（HTTP ' + r.status + '）'); });
    }).catch(function (e) {
      if (e && e.name === 'TypeError') throw new Error('无法连接本机服务：请先打开「拾微」');
      throw e;
    });
  }
  /* 带超时的 POST：超时自动中止请求，避免按钮长时间停在等待态 */
  function aiPostJsonTimeout(path, body, ms) {
    var ctl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = null;
    if (ctl && ms) timer = setTimeout(function () { try { ctl.abort(); } catch (e) {} }, ms);
    return aiPostJson(path, body, ctl ? { signal: ctl.signal } : null).then(function (d) {
      if (timer) clearTimeout(timer);
      return d;
    }, function (e) {
      if (timer) clearTimeout(timer);
      if (e && e.name === 'AbortError') throw new Error('请求超时（' + Math.round((ms || 0) / 1000) + ' 秒未响应）');
      throw e;
    });
  }
  function openAiSettings() {
    aiSetDlg.hidden = false;
    setMsg('正在读取设置…', '');
    apiFetch(syncBase + '/api/ai/settings', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) throw new Error('读取失败');
        aiFillSettings(d.settings);
        setMsg('', '');
      })
      .catch(function () { setMsg('无法读取设置：请确认「拾微」正在运行。', 'err'); });
  }
  aiSetBtn.addEventListener('click', openAiSettings);
  aiSetClose.addEventListener('click', function () { aiSetDlg.hidden = true; });
  aiSetDlg.addEventListener('click', function (e) { if (e.target === aiSetDlg) aiSetDlg.hidden = true; });
  aiTestConn.addEventListener('click', function () {
    setMsg('正在测试连接…', '');
    aiTestConn.disabled = true;
    aiPostJson('/api/ai/test', aiCollectSettings()).then(function (d) {
      aiTestConn.disabled = false;
      if (d && d.ok) setMsg(d.message || '连接正常', 'ok');
      else setMsg((d && d.error) || '连接失败', 'err');
    }).catch(function (e) {
      aiTestConn.disabled = false;
      setMsg(e.message || String(e), 'err');
    });
  });
  aiSaveSet.addEventListener('click', function () {
    setMsg('正在保存…', '');
    aiSaveSet.disabled = true;
    aiPostJson('/api/ai/settings', aiCollectSettings()).then(function (d) {
      aiSaveSet.disabled = false;
      if (d && d.ok) {
        aiFillSettings(d.settings);
        setMsg('已保存，之后的提问会立即使用新设置。', 'ok');
      } else setMsg((d && d.error) || '保存失败', 'err');
    }).catch(function (e) {
      aiSaveSet.disabled = false;
      setMsg(e.message || String(e), 'err');
    });
  });

  /* ---------- 课题助手 ---------- */
  var aiIdea = $('#aiIdea'), aiPropose = $('#aiPropose'), aiTopicStatus = $('#aiTopicStatus');
  var aiProposal = $('#aiProposal'), tpName = $('#tpName'), tpLabel = $('#tpLabel'), tpFocus = $('#tpFocus');
  var tpQuery = $('#tpQuery'), tpDays = $('#tpDays'), tpMax = $('#tpMax'), tpTag = $('#tpTag'), tpNote = $('#tpNote');
  var tpRationale = $('#tpRationale'), aiTest = $('#aiTest'), aiSave = $('#aiSave'), aiSaveHint = $('#aiSaveHint');
  var aiTestRes = $('#aiTestRes');
  var aiTopicList = $('#aiTopicList'), aiTopicsHint = $('#aiTopicsHint'), aiTopicsReload = $('#aiTopicsReload');
  var tpEditBanner = $('#tpEditBanner');
  var tpListView = $('#tpListView'), tpEditView = $('#tpEditView'), tpBackBtn = $('#tpBackBtn'), tpEditTitle = $('#tpEditTitle');
  var tpListNotice = $('#tpListNotice'), tpFormStatus = $('#tpFormStatus');
  var aiNewTopic = $('#aiNewTopic'), aiProposeHint = $('#aiProposeHint');
  var tpKeywords = $('#tpKeywords'), tpExtra = $('#tpExtra'), tpDocType = $('#tpDocType'), tpMeshSel = $('#tpMeshSel');
  var tpEnglish = $('#tpEnglish'), tpExcludeMisc = $('#tpExcludeMisc'), tpFree = $('#tpFree'), tpBuiltHint = $('#tpBuiltHint');
  var tpState = { key: '', mode: 'new', orig: '', origLabel: '', origPrimary: false, topics: [], pendingDel: '' };
  var tpAiOk = null;   /* /api/status 返回的 AI 可用性：null=未知，false=未配置可用模型（手动填写仍可用） */
  var tpLastBuilt = '';    /* 最近一次自动生成的检索式（用于区分用户是否手动改过高级检索式） */
  var tpQueryEdited = false;
  /* 常用中文医学词 → 英文（PubMed 只检索英文；这里只做整词对照，对照不到会提示改写成英文） */
  var TP_CN = {
    '胶质瘤': 'glioma', '胶质母细胞瘤': 'glioblastoma', '脑肿瘤': 'brain tumor', '脑瘤': 'brain tumor',
    '肿瘤': 'tumor', '癌症': 'cancer', '癌': 'cancer', '衰老': 'aging', '老化': 'aging', '抗衰老': 'anti-aging',
    '血管': 'vascular', '血管衰老': 'vascular aging', '内皮': 'endothelial', '内皮细胞': 'endothelial cells',
    '炎症': 'inflammation', '免疫': 'immune', '免疫衰老': 'immunosenescence', '微环境': 'microenvironment',
    '肿瘤微环境': 'tumor microenvironment', '免疫微环境': 'immune microenvironment', '细胞': 'cell',
    '干细胞': 'stem cell', '巨噬细胞': 'macrophage', '小胶质细胞': 'microglia', '神经元': 'neuron',
    '小鼠': 'mice', '代谢': 'metabolism', '线粒体': 'mitochondria', '自噬': 'autophagy', '凋亡': 'apoptosis',
    '铁死亡': 'ferroptosis', '表观遗传': 'epigenetics', '表观遗传学': 'epigenetics', '单细胞': 'single cell',
    '转录组': 'transcriptome', '蛋白': 'protein', '基因': 'gene', '信号通路': 'signaling pathway',
    '细胞因子': 'cytokine', '氧化应激': 'oxidative stress', '纤维化': 'fibrosis',
    '神经退行性疾病': 'neurodegenerative disease', '阿尔茨海默病': 'Alzheimer disease', '帕金森病': 'Parkinson disease',
    '心血管': 'cardiovascular', '动脉粥样硬化': 'atherosclerosis', '糖尿病': 'diabetes', '肥胖': 'obesity',
    '肠道': 'gut', '菌群': 'microbiota', '免疫治疗': 'immunotherapy', '化疗': 'chemotherapy', '放疗': 'radiotherapy',
    '耐药': 'drug resistance', '靶向治疗': 'targeted therapy', '预后': 'prognosis', '生物标志物': 'biomarker',
    '临床试验': 'clinical trial', '治疗': 'treatment', '疗法': 'therapy', '机制': 'mechanism',
    '修复': 'repair', '再生': 'regeneration', '衰老相关分泌表型': 'senescence-associated secretory phenotype',
    '卒中': 'stroke', '中风': 'stroke', '心肌': 'myocardial', '心脏': 'heart', '肝脏': 'liver', '肾脏': 'kidney',
    '肺': 'lung', '肠': 'intestine', '骨': 'bone', '肌肉': 'muscle', '视网膜': 'retina', '皮肤': 'skin',
    '感染': 'infection', '病毒': 'virus', '细菌': 'bacteria', '炎症因子': 'inflammatory cytokine',
    '活性氧': 'reactive oxygen species', 'DNA损伤': 'DNA damage', '端粒': 'telomere', '表型': 'phenotype',
    '群': 'cohort', '队列': 'cohort', '随机对照': 'randomized controlled', 'Meta分析': 'meta-analysis'
  };
  /* 把「主要内容」文本拆成关键词（英文短语内的空格保留，按逗号/分号/顿号/换行分隔） */
  function tpTokens(s) {
    return String(s || '').split(/[,，;；、\n\r]+/).map(function (x) {
      return x.replace(/^[\s"'()\[\]]+|[\s"'()\[\]]+$/g, '').replace(/[()\[\]"]/g, '').replace(/\s+/g, ' ').trim();
    }).filter(function (x) { return !!x; });
  }
  /* 一个关键词 → 一组 PubMed 条件（英文双引号短语 [tiab] + 可选 [Mesh]）；中文词先查对照表 */
  function tpTermGroup(tokens, useMesh) {
    var parts = [], bad = [], seen = {};
    tokens.forEach(function (tok) {
      var en = tok;
      if (/[\u3400-\u9fff]/.test(tok)) {
        en = TP_CN[tok.replace(/\s+/g, '')] || '';
        if (!en) { if (bad.indexOf(tok) < 0) bad.push(tok); return; }
      }
      var k = en.toLowerCase();
      if (seen[k]) return;
      seen[k] = 1;
      parts.push('"' + en + '"[tiab]');
      if (useMesh) parts.push('"' + en + '"[Mesh]');
    });
    return { parts: parts, bad: bad };
  }
  /* 纯函数：根据表单里的「主要内容 / 限定词 / 选项」生成 PubMed 检索式。
     返回 {query, spec, err, active}：active=用户填了关键词（此时以生成的检索式为准）；
     active=false 时 query 取高级框里原有的检索式（AI 生成、旧课题或用户手写）。 */
  function tpBuildQuery() {
    var kwTxt = tpKeywords ? tpKeywords.value.trim() : '';
    var exTxt = tpExtra ? tpExtra.value.trim() : '';
    var cur = tpQuery ? tpQuery.value.trim() : '';
    if (!kwTxt && !exTxt) return { query: cur, spec: null, err: '', active: false };
    var useMesh = tpMeshSel ? tpMeshSel.value !== '0' : true;
    var g1 = tpTermGroup(tpTokens(kwTxt), useMesh);
    var g2 = tpTermGroup(tpTokens(exTxt), useMesh);
    var bad = g1.bad.concat(g2.bad);
    if (bad.length) {
      return { query: '', spec: null, active: true,
        err: '还有中文没能转成英文：「' + bad.join('、') + '」。可点「中译英」重试（或在「中英转换引擎」里换一种翻译方式），也可以直接改写为英文关键词（英文单词或短语，逗号分隔）。' };
    }
    if (!g1.parts.length && g2.parts.length) { g1 = g2; g2 = { parts: [], bad: [] }; }
    if (!g1.parts.length) return { query: '', spec: null, err: '请填写「主要内容」的关键词（中文或英文均可，多个词用逗号分隔）', active: true };
    var dt = tpDocType ? tpDocType.value : 'any';
    var ands = [], nots = [];
    if (dt === 'review') ands.push('("review"[pt] OR "meta-analysis"[pt] OR "systematic review"[pt])');
    else if (dt === 'article') nots.push('("review"[pt] OR "meta-analysis"[pt] OR "systematic review"[pt] OR "editorial"[pt] OR "comment"[pt] OR "letter"[pt] OR "case reports"[pt])');
    else if (dt === 'clinical') ands.push('("clinical trial"[pt] OR "randomized controlled trial"[pt])');
    else if (dt === 'rct') ands.push('"randomized controlled trial"[pt]');
    if (tpEnglish && tpEnglish.checked) ands.push('English[lang]');
    if (tpFree && tpFree.checked) ands.push('"free full text"[sb]');
    if (tpExcludeMisc && tpExcludeMisc.checked) nots.push('("editorial"[pt] OR "comment"[pt] OR "letter"[pt] OR "published erratum"[pt] OR "retracted publication"[pt])');
    var q = '(' + g1.parts.join(' OR ') + ')';
    if (g2.parts.length) q += ' AND (' + g2.parts.join(' OR ') + ')';
    if (ands.length) q += ' AND ' + ands.join(' AND ');
    if (nots.length) q += ' NOT ' + nots.join(' OR ');
    var spec = {
      keywords: kwTxt, extra: exTxt, doc_type: dt, mesh: useMesh,
      english_only: !!(tpEnglish && tpEnglish.checked),
      exclude_misc: !!(tpExcludeMisc && tpExcludeMisc.checked),
      free_fulltext: !!(tpFree && tpFree.checked)
    };
    return { query: q, spec: spec, err: '', active: true };
  }
  /* 把生成结果写回高级框并更新提示；返回 tpBuildQuery() 的结果 */
  function tpApplyBuilt() {
    var b = tpBuildQuery();
    if (tpBuiltHint) {
      if (b.active && b.err && tpPendingCn()) {
        tpBuiltHint.classList.remove('err');
        tpBuiltHint.textContent = '关键词中有中文：离开输入框、点「中译英」，或直接点「搜索预览 / 保存」时会自动转成英文。';
      } else if (b.active && b.err) {
        tpBuiltHint.classList.add('err');
        tpBuiltHint.textContent = '⚠ ' + b.err;
      } else if (b.active) {
        tpBuiltHint.classList.remove('err');
        tpBuiltHint.textContent = '已根据关键词与选项自动生成检索式。一般不需要改动；想核对或微调可展开下方「高级」。';
      } else {
        tpBuiltHint.classList.remove('err');
        tpBuiltHint.textContent = b.query
          ? '当前使用已有检索式（AI 生成或之前保存的检索式）。如果改用「关键词 + 选项」生成，在「主要内容」里填英文关键词即可自动替换；不改也能直接保存。'
          : '填写英文关键词后，会自动生成检索式；文献类型等选项会进一步筛选。';
      }
    }
    if (b.active) {
      tpQueryEdited = false;
      if (b.err) { tpLastBuilt = ''; }
      else { tpQuery.value = b.query; tpLastBuilt = b.query; }
    }
    return b;
  }

  /* ---------- 课题表单中英转换 ----------
     主要内容 / 限定词：中文词先查内置对照表 TP_CN，查不到的逐词调用翻译引擎；英文词原样保留。
     离开输入框自动转换；点「中译英」或点搜索预览 / 保存时也会先自动转换。
     显示名称 / 关注点：「中英转换」按钮在中文与英文之间双向转换。
     课题代号：填了中文时按译文自动生成英文小写代号（也可以点「转英文代号」）。 */
  var tpTransEngineSel = $('#tpTransEngine'), tpTransMsg = $('#tpTransMsg');
  var TP_TRANS_KEY = 'litTopicTransEngine';
  var tpTransChain = Promise.resolve();
  function tpHasCjk(s) { return /[\u3400-\u9fff\uf900-\ufaff]/.test(String(s || '')); }
  function tpTransEngine() {
    return (tpTransEngineSel && tpTransEngineSel.value) || 'microsoft';
  }
  function tpTransEngineLabel(e) {
    if (tpTransEngineSel) {
      var o = tpTransEngineSel.querySelector('option[value="' + e + '"]');
      if (o) return String(o.textContent || '').replace(/（.*?）/g, '').trim();
    }
    return e;
  }
  function tpTransSetMsg(text, cls) {
    if (!tpTransMsg) return;
    tpTransMsg.textContent = text || '';
    tpTransMsg.className = 'tp-trans-msg' + (cls ? ' ' + cls : '');
  }
  (function () {
    if (!tpTransEngineSel) return;
    try {
      var sv = localStorage.getItem(TP_TRANS_KEY);
      if (sv && tpTransEngineSel.querySelector('option[value="' + sv + '"]')) tpTransEngineSel.value = sv;
    } catch (e) {}
    if (!tpTransEngineSel.value) tpTransEngineSel.value = 'microsoft';
    tpTransEngineSel.addEventListener('change', function () {
      try { localStorage.setItem(TP_TRANS_KEY, tpTransEngineSel.value); } catch (e) {}
    });
  })();
  function tpEnqueue(fn) {
    var p = tpTransChain.then(fn, fn);
    tpTransChain = p.then(function () {}, function () {});
    return p;
  }
  function tpTransErrText(e) {
    return (e && e.message) ? e.message : String(e || '未知错误');
  }
  function tpTranslate(text, target) {
    var eng = tpTransEngine();
    var body = { text: String(text || ''), target: target || '' };
    if (eng && eng !== 'ai') body.engine = eng;
    return aiPostJson('/api/ai/translate', body).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '翻译失败');
      var out = String(d.text || '').trim();
      if (!out) throw new Error('没有返回译文');
      return out;
    });
  }
  function tpCleanEn(s) {
    s = String(s || '').split(/\r?\n/)[0];
    s = s.replace(/^[\s"'“”‘’]+|[\s"'“”‘’]+$/g, '');
    s = s.replace(/[。.；;]+$/g, '').trim();
    return s;
  }
  function tpConvertTokens(raw) {
    var toks = tpTokens(raw);
    var unknown = [];
    toks.forEach(function (t) {
      if (!tpHasCjk(t)) return;
      if (TP_CN[t.replace(/\s+/g, '')]) return;
      if (unknown.indexOf(t) < 0) unknown.push(t);
    });
    if (!unknown.length) return Promise.resolve({ toks: toks, map: {} });
    var map = {};
    var chain = Promise.resolve();
    unknown.forEach(function (t) {
      chain = chain.then(function () {
        return tpTranslate(t, 'en').then(function (en) {
          en = tpCleanEn(en);
          if (!en || tpHasCjk(en)) throw new Error('「' + t + '」没有转成英文，请换一种写法或直接填英文');
          map[t] = en;
        });
      });
    });
    return chain.then(function () { return { toks: toks, map: map }; });
  }
  function tpApplyConverted(el, res) {
    var seen = {}, out = [];
    res.toks.forEach(function (t) {
      var en = t;
      if (tpHasCjk(t)) en = TP_CN[t.replace(/\s+/g, '')] || res.map[t] || '';
      en = tpCleanEn(en);
      if (!en) return;
      var k = en.toLowerCase();
      if (seen[k]) return;
      seen[k] = 1; out.push(en);
    });
    el.value = out.join(', ');
  }
  function tpConvertField(el) {
    if (!el) return Promise.resolve(true);
    var before = (el.value || '').trim();
    if (!before || !tpHasCjk(before)) return Promise.resolve(true);
    return tpEnqueue(function () {
      if ((el.value || '').trim() !== before) return true;
      tpTransSetMsg('正在用「' + tpTransEngineLabel(tpTransEngine()) + '」把中文转成英文…', '');
      return tpConvertTokens(before).then(function (res) {
        if ((el.value || '').trim() !== before) return true;
        tpApplyConverted(el, res);
        tpApplyBuilt();
        tpState.key = '';
        tpSyncSaveState();
        tpTransSetMsg('已把中文转成英文（' + tpTransEngineLabel(tpTransEngine()) + '）', 'ok');
        return true;
      }).catch(function (e) {
        tpTransSetMsg('中英转换失败：' + tpTransErrText(e), 'err');
        return false;
      });
    });
  }
  function tpEnsureKeywordsConverted() {
    var chain = Promise.resolve(true);
    [tpKeywords, tpExtra].forEach(function (el) {
      if (!el) return;
      chain = chain.then(function (ok) {
        if (!ok) return false;
        return tpConvertField(el);
      });
    });
    return chain;
  }
  function tpPendingCn() {
    var txt = (tpKeywords ? tpKeywords.value : '') + '\n' + (tpExtra ? tpExtra.value : '');
    return tpHasCjk(txt);
  }
  function tpSlugify(s) {
    var out = String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/_+/g, '_');
    if (!out) return '';
    if (!/^[a-z]/.test(out)) out = 't_' + out;
    out = out.slice(0, 40).replace(/_+$/g, '');
    return /^[a-z][a-z0-9_]{2,39}$/.test(out) ? out : '';
  }
  function tpSuggestCode(manual) {
    if (!tpName || tpName.readOnly) return Promise.resolve(false);
    var cur = tpName.value.trim();
    if (cur && !tpHasCjk(cur)) {
      if (manual) tpTransSetMsg('课题代号已是英文，无需转换', '');
      return Promise.resolve(false);
    }
    var src = cur || tpLabel.value.trim() || (tpKeywords ? tpKeywords.value.trim() : '');
    if (!src) {
      if (manual) tpTransSetMsg('请先填写显示名称或主要内容，再生成英文课题代号', '');
      return Promise.resolve(false);
    }
    if (!tpHasCjk(src)) return Promise.resolve(false);
    return tpEnqueue(function () {
      tpTransSetMsg('正在根据中文生成英文课题代号…', '');
      return tpTranslate(src, 'en').then(function (en) {
        var slug = tpSlugify(en);
        if (!slug) throw new Error('译文无法组成英文代号');
        if (!tpName.value.trim() || tpHasCjk(tpName.value)) {
          tpName.value = slug;
          tpState.key = '';
          tpSyncSaveState();
          tpTransSetMsg('已生成英文课题代号「' + slug + '」，可自行修改', 'ok');
        }
        return true;
      }).catch(function (e) {
        tpTransSetMsg('课题代号生成失败：' + tpTransErrText(e), 'err');
        return false;
      });
    });
  }
  function tpConvertFreeField(el, label) {
    if (!el) return Promise.resolve(false);
    var raw = (el.value || '').trim();
    if (!raw) { tpTransSetMsg('请先填写「' + label + '」，再点中英转换', ''); return Promise.resolve(false); }
    var cjk = (raw.match(/[\u3400-\u9fff\uf900-\ufaff]/g) || []).length;
    var lat = (raw.match(/[A-Za-z]/g) || []).length;
    var target = cjk >= lat ? 'en' : 'zh';
    var tgtTxt = target === 'en' ? '英文' : '中文';
    return tpEnqueue(function () {
      if ((el.value || '').trim() !== raw) return false;
      tpTransSetMsg('正在用「' + tpTransEngineLabel(tpTransEngine()) + '」把「' + label + '」转成' + tgtTxt + '…', '');
      return tpTranslate(raw, target).then(function (out) {
        if ((el.value || '').trim() !== raw) return false;
        if (target === 'en') out = tpCleanEn(out);
        el.value = out;
        try { el.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        tpState.key = '';
        tpSyncSaveState();
        tpTransSetMsg('已把「' + label + '」转成' + tgtTxt + '（再点一次可转回）', 'ok');
        return true;
      }).catch(function (e) {
        tpTransSetMsg('「' + label + '」中英转换失败：' + tpTransErrText(e), 'err');
        return false;
      });
    });
  }

  function topicKey() {
    return [tpName.value.trim(), tpLabel.value.trim(), tpFocus.value.trim(), tpQuery.value.trim(),
      tpKeywords ? tpKeywords.value.trim() : '', tpExtra ? tpExtra.value.trim() : '',
      tpDays.value, tpMax.value, tpTag.value.trim(), tpNote.value.trim()].join('\n');
  }
  function tpIsEdit() { return tpState.mode === 'edit'; }
  /* 与后端 save_topic 相同的必填校验：不依赖 AI / 搜索预览，填好即可保存 */
  function tpFormErrors() {
    var errs = [];
    var name = tpName.value.trim(), label = tpLabel.value.trim();
    var focus = tpFocus.value.trim();
    var b = tpBuildQuery();
    if (!/^[a-z][a-z0-9_]{2,39}$/.test(name)) errs.push('课题代号需为 3–40 位英文小写字母、数字或下划线，且以字母开头');
    if (label.length < 2) errs.push('显示名称至少 2 个字');
    if (focus.length < 5) errs.push('关注点至少 5 个字');
    if (b.err) {
      /* 中文关键词会在离开输入框 / 点搜索预览 / 点保存时自动转成英文，不因此禁用保存按钮 */
      if (!tpPendingCn()) errs.push(b.err);
    } else if ((b.query || '').length < 10) errs.push('请填写「主要内容」（关键词，中文或英文均可，多个词用逗号分隔）');
    return errs;
  }
  function tpSyncSaveState(okHint) {
    if (!aiProposal || aiProposal.hidden) { aiSave.disabled = true; return; }
    var errs = tpFormErrors();
    aiSave.disabled = errs.length > 0;
    if (errs.length) {
      aiSaveHint.textContent = (tpIsEdit() ? '还需补全：' : '保存前还需补全：') + errs.join('；');
    } else if (tpPendingCn()) {
      aiSaveHint.textContent = '中文关键词会自动转成英文：离开输入框、点「中译英」，或直接点「搜索预览 / 保存」即可';
    } else if (okHint) {
      aiSaveHint.textContent = okHint;
    } else {
      aiSaveHint.textContent = tpIsEdit()
        ? '可直接保存修改（保存前会自动备份）；也可先点「搜索预览」确认能搜到文献'
        : '必填项已填写，可直接保存；可先点「搜索预览」确认能搜到文献（可选）';
    }
  }
  function tpRefreshAiHint() {
    if (!syncBase || !aiProposeHint) return;
    apiFetch(syncBase + '/api/status', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        tpAiOk = d.ai_ok !== false;
        aiProposeHint.textContent = tpAiOk ? '' :
          '未配置可用的 AI 模型：请直接点上方「＋ 新增课题」手动填写（不需要 AI）；「生成课题方案」需先在「⚙ AI 模型设置」中配置可用模型。';
        aiProposeHint.hidden = tpAiOk;
      })
      .catch(function () {});
  }
  function tpRefreshRunTopics() {
    var sel = $('#aiRunTopic');
    if (!sel) return;
    var cur = sel.value || '';
    var ts = tpState.topics || [];
    var h = '<option value="">全部课题</option>';
    ts.forEach(function (t) {
      h += '<option value="' + aiEsc(t.name) + '">' + aiEsc(t.label || t.name) +
        (t.is_primary ? '（主课题）' : '') + '</option>';
    });
    sel.innerHTML = h;
    var keep = false;
    ts.forEach(function (t) { if (t.name === cur) keep = true; });
    sel.value = keep ? cur : '';
  }
  /* 列表视图与编辑子页面互斥显示：编辑 / 新增方案时整页切到子页面，保存或返回后回到列表 */
  function tpShowForm(title) {
    if (tpEditView) tpEditView.hidden = false;
    if (tpListView) tpListView.hidden = true;
    if (tpEditTitle && title) tpEditTitle.textContent = title;
    aiProposal.hidden = false;
    if (aiTopicPane) aiTopicPane.scrollTop = 0;
  }
  function tpShowList() {
    if (tpEditView) tpEditView.hidden = true;
    if (tpListView) tpListView.hidden = false;
    aiProposal.hidden = true;
    if (aiTopicPane) aiTopicPane.scrollTop = 0;
  }
  function tpListNoticeShow(html) {
    if (!tpListNotice) return;
    tpListNotice.innerHTML = html || '';
    tpListNotice.hidden = !html;
  }
  function tpSyncModeUI() {
    var edit = tpIsEdit();
    aiSave.textContent = edit ? '保存修改' : '保存课题';
    if (tpEditBanner) {
      if (edit) {
        tpEditBanner.textContent = '正在编辑课题「' + (tpState.origLabel || tpState.orig) + '」' +
          (tpState.origPrimary ? '（主课题的课题代号不可修改）' : '') + '。修改后点「保存修改」，保存成功会自动回到课题列表。';
        tpEditBanner.hidden = false;
      } else {
        tpEditBanner.hidden = true; tpEditBanner.textContent = '';
      }
    }
    tpName.readOnly = edit && tpState.origPrimary;
    tpName.title = (edit && tpState.origPrimary) ? '主课题的课题代号不可修改' : '';
  }
  function tpFill(t) {
    t = t || {};
    tpName.value = t.name || '';
    tpLabel.value = t.label || '';
    tpFocus.value = t.focus || '';
    var sp = (t.query_spec && typeof t.query_spec === 'object') ? t.query_spec : null;
    if (tpKeywords) {
      tpKeywords.value = sp ? (sp.keywords || '') : '';
      if (tpExtra) tpExtra.value = sp ? (sp.extra || '') : '';
      if (tpDocType) tpDocType.value = (sp && sp.doc_type) || 'any';
      if (tpMeshSel) tpMeshSel.value = (!sp || sp.mesh !== false) ? '1' : '0';
      if (tpEnglish) tpEnglish.checked = !sp || sp.english_only !== false;
      if (tpExcludeMisc) tpExcludeMisc.checked = !sp || sp.exclude_misc !== false;
      if (tpFree) tpFree.checked = !!(sp && sp.free_fulltext);
    }
    tpQuery.value = t.query || '';
    tpDays.value = t.pubmed_reldate_days || 14;
    tpMax.value = t.max_results || 40;
    tpTag.value = t.section_tag || '';
    tpNote.value = t.section_note || '';
    tpLastBuilt = ''; tpQueryEdited = false;
    if (tpBuiltHint) { tpBuiltHint.classList.remove('err'); tpBuiltHint.textContent = ''; }
    tpTransSetMsg('', '');
    tpApplyBuilt();
  }
  function tpResetForm() {
    tpFill({});
    tpState.mode = 'new'; tpState.orig = ''; tpState.origLabel = ''; tpState.origPrimary = false;
    tpState.key = ''; tpState.pendingDel = '';
    aiProposal.hidden = true; aiTestRes.hidden = true;
    aiTest.disabled = false; aiSave.disabled = true;
    aiSaveHint.textContent = '填写必填项后即可保存；「搜索预览」可先确认能搜到文献（可选）';
    tpRationale.textContent = ''; tpRationale.hidden = true;
    tpSyncModeUI();
    aiRenderTopics();
    tpShowList();
  }
  /* 手动新增课题：不需要 AI 模型，直接进入空白表单；必填项填好即可保存 */
  function tpNewManual() {
    tpResetForm();
    tpState.mode = 'new'; tpState.orig = ''; tpState.origLabel = ''; tpState.origPrimary = false;
    tpState.key = ''; tpState.pendingDel = '';
    tpFill({});
    tpDays.value = 14; tpMax.value = 40;
    tpRationale.textContent = '手动新增课题：不需要 AI 模型。填好课题代号（英文小写，填中文可自动转成英文代号）、显示名称、关注点，再填「主要内容」（关键词，中文或英文均可，中文会自动转成英文，同义词用逗号隔开）并选好文献类型等选项，系统会自动生成检索式；填好即可直接保存，「搜索预览」只用于提前确认能否搜到文献，搜不到或暂不预览也可以保存。';
    tpRationale.hidden = false;
    aiTestRes.hidden = true;
    aiTest.disabled = false;
    tpSyncModeUI();
    tpShowForm('新增课题（手动填写）');
    tpSyncSaveState();
    aiRenderTopics();
    topicStatus('');
    tpListNoticeShow('');
  }
  function aiRenderTopics() {
    if (!aiTopicList) return;
    var ts = tpState.topics || [];
    if (aiTopicsHint) aiTopicsHint.textContent = ts.length ? ('共 ' + ts.length + ' 个 · 主课题 1 + 补充 ' + Math.max(0, ts.length - 1)) : '';
    if (!ts.length) {
      aiTopicList.innerHTML = '<div class="ai-topic-empty">还没有课题，可点「＋ 新增课题」手动添加。</div>';
      return;
    }
    var h = '';
    ts.forEach(function (t) {
      var editing = tpIsEdit() && tpState.orig === t.name;
      var nm = aiEsc(t.name);
      h += '<div class="ai-topic-item' + (editing ? ' on' : '') + '" data-name="' + nm + '">' +
        '<div class="ai-topic-head"><b>' + aiEsc(t.label) + '</b>' +
        '<span class="ai-topic-tag' + (t.is_primary ? ' pri' : '') + '">' + (t.is_primary ? '主课题' : '补充课题') + '</span>' +
        '<code>' + nm + '</code></div>' +
        '<div class="ai-topic-focus">' + aiEsc(t.focus || '（未填写关注点）') + '</div>' +
        '<div class="ai-topic-acts">' +
        (tpState.pendingDel === t.name
          ? '<button type="button" class="danger" data-tact="delok" data-name="' + nm + '">确认删除</button>' +
            '<button type="button" data-tact="delcancel">取消</button>' +
            '<span class="ai-mini">' + (t.is_primary ? '删除主课题后，剩余列表中的第一个课题会自动设为主课题；' : '') + '删除前会自动备份原有设置</span>'
          : '<button type="button" data-tact="edit" data-name="' + nm + '">编辑</button>' +
            (t.is_primary ? '' : '<button type="button" data-tact="setpri" data-name="' + nm + '" title="把该课题设为主课题（决定简报重点与收集顺序）">设为主课题</button>') +
            (ts.length > 1
              ? '<button type="button" class="danger" data-tact="del" data-name="' + nm + '" title="删除该课题（删除前会自动备份）">删除</button>'
              : '<span class="ai-mini">至少保留一个课题</span>')) +
        '</div></div>';
    });
    aiTopicList.innerHTML = h;
  }
  function aiLoadTopics() {
    if (!aiTopicList) return Promise.resolve();
    if (aiTopicsHint) aiTopicsHint.textContent = '读取中…';
    return aiPostJson('/api/ai/topic/list', {}).then(function (d) {
      if (!d || !d.ok) { if (aiTopicsHint) aiTopicsHint.textContent = (d && d.error) || '读取失败'; return; }
      tpState.topics = d.topics || [];
      aiRenderTopics();
      tpRefreshRunTopics();
      tpRefreshAiHint();
    }).catch(function (e) {
      if (aiTopicsHint) aiTopicsHint.textContent = '读取失败：' + (e && e.message ? e.message : e);
    });
  }
  function tpSyncEditingFlags() {
    if (!tpIsEdit()) return;
    var cur = (tpState.topics || []).filter(function (x) { return x.name === tpState.orig; })[0];
    if (cur) { tpState.origPrimary = !!cur.is_primary; tpState.origLabel = cur.label; tpSyncModeUI(); }
  }
  function aiSetPrimary(name) {
    var t = (tpState.topics || []).filter(function (x) { return x.name === name; })[0];
    if (!t) return;
    aiPostJson('/api/ai/topic/set-primary', { name: name }).then(function (d) {
      if (!d || !d.ok) {
        aiRenderTopics();
        topicStatus((d && d.error) || '设置失败', 'err');
        return;
      }
      topicStatus(d.message || '已设为主课题', 'ok');
      toast(d.message || ('已设为主课题：' + t.label));
      aiLoadTopics().then(tpSyncEditingFlags);
    }).catch(function (e) {
      aiRenderTopics();
      topicStatus('设置失败：' + (e && e.message ? e.message : e), 'err');
    });
  }
  function aiDeleteTopic(name) {
    var t = (tpState.topics || []).filter(function (x) { return x.name === name; })[0];
    if (!t) return;
    aiPostJson('/api/ai/topic/delete', { name: name }).then(function (d) {
      tpState.pendingDel = '';
      if (!d || !d.ok) {
        aiRenderTopics();
        topicStatus((d && d.error) || '删除失败', 'err');
        return;
      }
      var wasEditing = tpIsEdit() && tpState.orig === name;
      if (wasEditing) tpResetForm();
      var extra = d.new_primary ? ('；「' + d.new_primary.label + '」已自动设为主课题') : '';
      topicStatus('已删除课题「' + d.label + '」' + extra + '，现在共 ' + d.topics_count + ' 个课题', 'ok');
      toast('已删除课题：' + d.label);
      tpListNoticeShow('<div class="ok">已删除课题「' + aiEsc(d.label) + '」' + aiEsc(extra) + '（原有设置已自动备份）。</div>' +
        '<div class="tiny">之后的文献收集不再包含该课题；已生成的简报不受影响。</div>');
      aiLoadTopics().then(tpSyncEditingFlags);
    }).catch(function (e) {
      tpState.pendingDel = '';
      aiRenderTopics();
      topicStatus('删除失败：' + (e && e.message ? e.message : e), 'err');
    });
  }
  if (aiTopicList) aiTopicList.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('button[data-tact]');
    if (!b) return;
    var act = b.dataset.tact, name = b.dataset.name || '';
    if (act === 'delcancel') { tpState.pendingDel = ''; aiRenderTopics(); return; }
    if (act === 'del') { tpState.pendingDel = name; aiRenderTopics(); return; }
    if (act === 'delok') { b.disabled = true; b.textContent = '删除中…'; aiDeleteTopic(name); return; }
    if (act === 'setpri') { b.disabled = true; aiSetPrimary(name); return; }
    if (act === 'edit') {
      var t = (tpState.topics || []).filter(function (x) { return x.name === name; })[0];
      if (!t) { toast('课题不存在，请刷新列表'); aiLoadTopics(); return; }
      tpEnterEdit(t);
    }
  });
  function tpEnterEdit(t) {
    if (!t) return;
    tpFill(t);
    tpState.mode = 'edit'; tpState.orig = t.name; tpState.origLabel = t.label;
    tpState.origPrimary = !!t.is_primary; tpState.pendingDel = '';
    tpState.key = topicKey();
    tpRationale.textContent = '正在编辑课题「' + t.label + '」（代号 ' + t.name + '）。修改后点「保存修改」；保存前会自动备份原有设置。';
    tpRationale.hidden = false;
    aiTestRes.hidden = true;
    aiTest.disabled = false;
    tpSyncModeUI(); aiRenderTopics();
    tpListNoticeShow('');
    topicStatus('');
    tpShowForm('编辑课题 · ' + (t.label || t.name));
    tpSyncSaveState('可直接保存修改（保存前会自动备份）；也可先点「搜索预览」确认能搜到文献');
  }
  function aiEditTopic(name) {
    var t = (tpState.topics || []).filter(function (x) { return x.name === name; })[0];
    if (t) { tpEnterEdit(t); return true; }
    aiLoadTopics().then(function () {
      var t2 = (tpState.topics || []).filter(function (x) { return x.name === name; })[0];
      if (t2) tpEnterEdit(t2);
    });
    return false;
  }
  if (aiTopicsReload) aiTopicsReload.addEventListener('click', aiLoadTopics);
  function tpLeaveForm() {
    var wasEdit = tpIsEdit();
    tpResetForm();
    tpListNoticeShow('');
    topicStatus(wasEdit ? '已取消编辑，未保存改动' : '', '');
  }
  if (tpBackBtn) tpBackBtn.addEventListener('click', tpLeaveForm);
  function topicInvalidate() {
    if (aiProposal.hidden) return;
    tpState.key = '';
    tpSyncSaveState();
  }
  ['input', 'change'].forEach(function (ev) {
    [tpName, tpLabel, tpFocus, tpDays, tpMax, tpTag, tpNote].forEach(function (el) {
      el.addEventListener(ev, topicInvalidate);
    });
  });
  /* 高级检索式框：手动改动后以手改内容为准（不再保存选项，下次编辑也不会覆盖手改结果） */
  tpQuery.addEventListener('input', function () {
    tpQueryEdited = tpQuery.value.trim() !== tpLastBuilt;
    topicInvalidate();
  });
  function tpOnBuilderChange() {
    tpApplyBuilt();
    tpState.key = '';
    tpSyncSaveState();
  }
  [tpKeywords, tpExtra].forEach(function (el) { if (el) el.addEventListener('input', tpOnBuilderChange); });
  /* 中英转换：中文关键词 / 限定词离开输入框自动转成英文；显示名称 / 课题代号填中文时自动生成英文代号 */
  [tpKeywords, tpExtra].forEach(function (el) {
    if (el) el.addEventListener('blur', function () { if (tpHasCjk(el.value)) tpConvertField(el); });
  });
  if (tpLabel) tpLabel.addEventListener('blur', function () {
    if (!tpName.value.trim() && tpHasCjk(tpLabel.value)) tpSuggestCode(false);
  });
  if (tpName) tpName.addEventListener('blur', function () { if (tpHasCjk(tpName.value)) tpSuggestCode(false); });
  if (aiProposal) aiProposal.addEventListener('click', function (e) {
    var b = e.target && e.target.closest ? e.target.closest('[data-tp-trans]') : null;
    if (!b) return;
    var which = b.getAttribute('data-tp-trans');
    if (which === 'label') tpConvertFreeField(tpLabel, '显示名称');
    else if (which === 'focus') tpConvertFreeField(tpFocus, '关注点');
    else if (which === 'name') tpSuggestCode(true);
    else if (which === 'keywords') tpConvertField(tpKeywords);
    else if (which === 'extra') tpConvertField(tpExtra);
  });
  [tpDocType, tpMeshSel].forEach(function (el) { if (el) el.addEventListener('change', tpOnBuilderChange); });
  [tpEnglish, tpExcludeMisc, tpFree].forEach(function (el) { if (el) el.addEventListener('change', tpOnBuilderChange); });
  function topicStatus(text, cls) {
    aiTopicStatus.textContent = text || '';
    aiTopicStatus.style.color = cls === 'err' ? 'var(--danger)' : (cls === 'ok' ? 'var(--accent-ink)' : '');
    if (tpFormStatus) {
      tpFormStatus.textContent = text || '';
      tpFormStatus.style.color = cls === 'err' ? 'var(--danger)' : (cls === 'ok' ? 'var(--accent-ink)' : '');
    }
  }
  if (aiNewTopic) aiNewTopic.addEventListener('click', function () { tpNewManual(); });
  aiPropose.addEventListener('click', function () {
    var idea = aiIdea.value.trim();
    if (idea.length < 2) { toast('请先描述你的课题想法'); aiIdea.focus(); return; }
    if (tpAiOk === false) {
      topicStatus('未配置可用的 AI 模型：请点「＋ 新增课题」手动填写（不需要 AI）', 'err');
      toast('未配置 AI 模型：请用「＋ 新增课题」手动填写');
      return;
    }
    if (aiPropose.disabled) return;
    aiPropose.disabled = true;
    topicStatus('正在生成方案：约需 30–90 秒，请稍候…');
    aiPostJson('/api/ai/topic/propose', { idea: idea }).then(function (d) {
      aiPropose.disabled = false;
      if (!d || !d.ok) {
        var msg = (d && d.error) || '生成失败';
        topicStatus(msg + (d && d.action === 'manual' ? '；请点「＋ 新增课题」手动填写' : ''), 'err');
        return;
      }
      var p = d.proposal || {};
      tpState.mode = 'new'; tpState.orig = ''; tpState.origLabel = ''; tpState.origPrimary = false; tpState.pendingDel = '';
      tpFill(p);
      var lines = [];
      if (p.rationale) lines.push('选题理由：' + p.rationale);
      if (p.query_note) lines.push('关键词说明：' + p.query_note);
      if (d.warnings && d.warnings.length) lines.push('提示：' + d.warnings.join('；'));
      tpRationale.textContent = lines.join('\n') || '（模型未给出理由说明）';
      tpRationale.hidden = !lines.length;
      aiTestRes.hidden = true;
      tpState.key = topicKey();
      aiTest.disabled = false;
      tpSyncModeUI(); aiRenderTopics();
      tpShowForm('新增课题方案');
      tpSyncSaveState('AI 方案已填入，可直接保存；可先点「搜索预览」确认能搜到文献（可选）');
      topicStatus('方案已生成（' + (d.model || 'AI') + '），检查修改后可直接保存，也可先点「搜索预览」', 'ok');
      tpListNoticeShow('');
    }).catch(function (e) {
      aiPropose.disabled = false;
      topicStatus(e.message || String(e), 'err');
    });
  });
  /* 搜索预览：请求期间「搜索预览」变为「中止搜索」，可随时中止；超过 3 分钟自动中止，保证按钮不会一直不可用 */
  var tpTestCtl = { on: false, ctl: null, timer: null };
  function tpTestFinish() {
    if (tpTestCtl.timer) { clearTimeout(tpTestCtl.timer); tpTestCtl.timer = null; }
    tpTestCtl.on = false;
    tpTestCtl.ctl = null;
    aiTest.disabled = false;
    aiTest.textContent = '搜索预览';
    aiTest.title = '';
  }
  function tpTestAbort(msg) {
    if (!tpTestCtl.on) return;
    var c = tpTestCtl.ctl;
    tpTestFinish();
    try { if (c) c.abort(); } catch (e) {}
    if (msg) {
      aiTestRes.hidden = false;
      aiTestRes.innerHTML = '<div class="warn">' + aiEsc(msg) + '（不影响保存：填好必填项仍可直接保存）</div>';
      tpSyncSaveState();
    }
  }
  aiTest.addEventListener('click', function () {
    if (tpTestCtl.on) { tpTestAbort('已中止搜索'); toast('已中止搜索预览'); return; }
    if (aiTest.disabled) return;
    aiTest.disabled = true;
    tpEnsureKeywordsConverted().then(function (ok) {
      if (!ok) {
        aiTest.disabled = false;
        toast((tpTransMsg && tpTransMsg.textContent) || '中英转换失败，请检查关键词');
        return;
      }
      var b = tpApplyBuilt();
      if (b.err) { aiTest.disabled = false; toast(b.err); return; }
      var q = tpQuery.value.trim();
      if (q.length < 3) { aiTest.disabled = false; toast('请先填写「主要内容」（关键词，多个词用逗号分隔）'); if (tpKeywords) tpKeywords.focus(); return; }
      aiTestRes.hidden = false;
      aiTestRes.innerHTML = '<span class="tiny">正在 PubMed 搜索（预览最新 5 篇）… 可点「中止搜索」取消</span>';
      var ctl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
      tpTestCtl.on = true;
      tpTestCtl.ctl = ctl;
      tpTestCtl.timer = setTimeout(function () {
        if (tpTestCtl.on) tpTestAbort('搜索超时（超过 3 分钟），已自动中止；请检查网络后重试');
      }, 180000);
      aiTest.disabled = false;
      aiTest.textContent = '中止搜索';
      aiTest.title = '正在搜索 PubMed：点击可中止（最长等待 3 分钟）';
      aiPostJson('/api/ai/topic/test', { query: q, days: parseInt(tpDays.value, 10) || 14 }, ctl ? { signal: ctl.signal } : null).then(function (d) {
        if (!tpTestCtl.on) return;
        tpTestFinish();
        if (!d || !d.ok) {
          aiTestRes.innerHTML = '<div class="warn">搜索失败：' + aiEsc((d && d.error) || '未知错误') +
            '（不影响保存：填好必填项仍可直接保存）</div>';
          tpSyncSaveState();
          return;
        }
        var h = '<div class="ok">近 ' + d.days + ' 天共搜到 ' + d.count + ' 篇</div>';
        (d.warnings || []).forEach(function (w) { h += '<div class="warn">⚠ ' + aiEsc(w) + '</div>'; });
        if (d.items && d.items.length) {
          h += '<ol>';
          d.items.forEach(function (it) {
            var tierTxt = { main: '主要解读', supplement: '补充阅读', excluded: '未列入简报' }[it.tier] || it.tier || '';
            var meta = [it.journal, it.impact_factor ? ('IF ' + it.impact_factor) : '指标未收录',
              it.jcr_quartile ? ('JCR ' + it.jcr_quartile) : '', it.cas_zone ? ('中科院' + it.cas_zone) : '', tierTxt,
              it.pub_date, 'PMID ' + it.pmid].filter(Boolean).join(' · ');
            h += '<li><b>' + aiEsc(it.title || '') + '</b><div class="tiny">' + aiEsc(meta) + '</div></li>';
          });
          h += '</ol><div class="tiny" style="margin-top:6px">以上是按发表日期最新的 5 篇预览；保存后每次会回看 ' + (parseInt(tpDays.value, 10) || 14) + ' 天、最多取 ' + (parseInt(tpMax.value, 10) || 40) + ' 篇。</div>';
        }
        aiTestRes.innerHTML = h;
        tpState.key = topicKey();
        tpSyncSaveState(d.count > 0
          ? (tpIsEdit() ? '能搜到文献，可以保存修改' : '能搜到文献，可以保存')
          : '近 ' + d.days + ' 天没有搜到文献：仍可保存（可放宽回看天数，或调整关键词/选项后再收集）');
      }).catch(function (e) {
        if (!tpTestCtl.on) return;
        tpTestFinish();
        aiTestRes.innerHTML = '<div class="warn">' + aiEsc(e.message || String(e)) + '（不影响保存：填好必填项仍可直接保存）</div>';
        tpSyncSaveState();
      });
    });
  });
  aiSave.addEventListener('click', function () {
    if (aiSave.disabled) return;
    aiSave.disabled = true;
    aiSaveHint.textContent = '正在保存…';
    tpEnsureKeywordsConverted().then(function (ok) {
      if (!ok) {
        tpSyncSaveState();
        toast((tpTransMsg && tpTransMsg.textContent) || '中英转换失败，请检查关键词');
        return;
      }
      var b = tpApplyBuilt();
      if (b.err) { toast(b.err); tpSyncSaveState(); return; }
      var body = {
        name: tpName.value.trim(), label: tpLabel.value.trim(), focus: tpFocus.value.trim(),
        query: (b.active && !b.err ? b.query : tpQuery.value.trim()), pubmed_reldate_days: parseInt(tpDays.value, 10) || 14,
        max_results: parseInt(tpMax.value, 10) || 40, section_tag: tpTag.value.trim(), section_note: tpNote.value.trim()
      };
      if (b.spec && !tpQueryEdited) body.query_spec = b.spec;
      var wasEdit = tpIsEdit();
      if (wasEdit) body.orig_name = tpState.orig;
      aiPostJson('/api/ai/topic/save', body).then(function (d) {
        if (!d || !d.ok) {
          aiSaveHint.textContent = '保存失败';
          aiSave.disabled = false;
          aiTestRes.hidden = false;
          aiTestRes.innerHTML = '<div class="warn">' + aiEsc((d && d.error) || '保存失败') + '</div>';
          return;
        }
        topicStatus(wasEdit ? '修改已保存' : '保存成功', 'ok');
        toast((wasEdit ? '已更新课题：' : '已保存新课题：') + d.label);
        /* 保存成功后回到课题列表，并在列表上方给出结果提示 */
        tpListNoticeShow('<div class="ok">' + (wasEdit ? '已更新课题' : '已保存课题') + '「' + aiEsc(d.label) + '」（代号 ' + aiEsc(d.name) + '），现在共 ' + d.topics_count +
          ' 个课题，原有设置已自动备份。</div><div class="tiny">想立即按新课题生成一期简报：点上方「立即收集文献并刷新简报」；之后每周的自动更新也会使用最新课题设置。</div>');
        tpState.mode = 'new'; tpState.orig = ''; tpState.origLabel = ''; tpState.origPrimary = false;
        tpState.key = ''; tpState.pendingDel = '';
        tpFill({});
        aiTestRes.hidden = true; tpRationale.textContent = ''; tpRationale.hidden = true;
        aiSave.disabled = true;
        aiSaveHint.textContent = '填写必填项后即可保存；「搜索预览」可先确认能搜到文献（可选）';
        tpSyncModeUI(); aiRenderTopics();
        tpShowList();
        aiLoadTopics();
      }).catch(function (e) {
        aiSave.disabled = false;
        aiSaveHint.textContent = '保存失败';
        aiTestRes.hidden = false;
        aiTestRes.innerHTML = '<div class="warn">' + aiEsc(e.message || String(e)) + '</div>';
      });
    });
  });

  /* ---------- 立即收集文献并刷新简报 ---------- */
  var aiRunBtn = $('#aiRunBtn'), aiRunState = $('#aiRunState'), aiRunHint = $('#aiRunHint'), aiReloadBtn = $('#aiReloadBtn'), aiRunCancel = $('#aiRunCancel');
  var runState = { timer: null, polling: false, startIso: '', startedAt: 0, pageVer: null, sawRunning: false, last: {}, failCount: 0, cancelling: false };
  function aiRunCancelPaint(running) {
    if (!aiRunCancel) return;
    if (!running) runState.cancelling = false;
    aiRunCancel.hidden = !running;
    aiRunCancel.disabled = !running || !!runState.cancelling;
    aiRunCancel.textContent = runState.cancelling ? '正在中止…' : '中止收集';
  }
  function runStepLabel(n) {
    return ({ ensure_ollama: '准备模型', fetch_pubmed: '收集文献', summarize_main: '生成主要解读',
      summarize_supplement: '生成补充阅读', generate_digest: '整理简报内容',
      generate_html: '生成简报页面', export_pdf: '导出 PDF' })[n] || n || '';
  }
  function runFmtTime(s) { return String(s || '').replace('T', ' ').replace(/\+.*$/, ''); }
  function aiRunPaint(d) {
    if (!aiRunBtn || !aiRunState) return;
    d = d || {};
    var running = !!d.running;
    var last = d.last || {};
    var ver = d.ver || '';
    if (runState.pageVer === null && ver) runState.pageVer = ver;
    if (d.mirror) {
      aiRunBtn.disabled = true;
      aiRunBtn.textContent = '云同步副本 · 请在主电脑刷新';
      aiRunBtn.title = '当前是云同步副本（笔记本）：文献收集与刷新请在主电脑上执行，完成后新简报会自动同步到本机';
      aiRunState.innerHTML = '<span class="ai-run-ok">云同步副本</span> · 简报自动同步';
      if (aiRunHint) aiRunHint.textContent = '这台电脑是云同步副本（笔记本）：文献收集、刷新简报与修改课题请在主电脑上执行；主电脑生成后新一期简报会自动同步到本机，标记与全文标注双向合并。';
      if (aiRunCancel) aiRunCancel.hidden = true;
      if (aiReloadBtn) aiReloadBtn.hidden = !(ver && runState.pageVer && ver !== runState.pageVer);
      return;
    }
    aiRunBtn.title = '';
    var noAi = d.ai_ok === false;
    if (running) {
      aiRunBtn.disabled = true;
      aiRunBtn.textContent = runState.cancelling ? '正在中止…' : '正在收集文献…';
      var step = last.current_step ? ('当前步骤：' + runStepLabel(last.current_step)) : (runState.cancelling ? '正在中止…' : '正在启动…');
      var done = (last.steps || []).length;
      var total = last.steps_total || (last.ai === false ? 5 : (noAi ? 5 : 7));
      aiRunState.innerHTML = '<span class="ai-run-ok">● 运行中</span> · ' + aiEsc(step) + (done ? ('（已完成 ' + done + ' / ' + total + ' 步）') : '');
      if (aiRunHint) aiRunHint.textContent = runState.cancelling
        ? '正在中止文献收集：后台任务结束后状态会更新；若长时间没有停止，可退出并重新打开软件。'
        : ((last.ai === false || noAi)
          ? '未配置可用的 AI 模型：正在收集文献并生成简报列表（不生成 AI 摘要与相关性评分），约需 1–2 分钟；完成后会在这里提示，并出现「载入最新简报」。'
          : '正在收集文献、生成摘要并整理新一期简报，通常需要几分钟；期间可以继续阅读，完成后会在这里提示，并出现「载入最新简报」。如出错或卡住，可点「中止收集」立即停止并恢复操作。');
      aiRunCancelPaint(true);
    } else {
      aiRunBtn.disabled = false;
      aiRunBtn.textContent = '立即收集文献并刷新简报';
      aiRunCancelPaint(false);
      if (last.status === 'ok') {
        aiRunState.innerHTML = '<span class="ai-run-ok">上次成功</span> · ' + aiEsc(runFmtTime(last.finished_at || last.started_at)) +
          (last.ai === false ? ' · 仅文献列表' : '');
        if (aiRunHint) aiRunHint.textContent = (last.ai === false || noAi)
          ? '上次未配置可用的 AI 模型：只收集了文献并生成简报列表。配置好模型后再点一次，即可补上摘要与相关性评分。'
          : '已按最新课题设置收集并生成。修改课题或想重新收集时，可再次点击。';
      } else if (last.status === 'cancelled') {
        aiRunState.innerHTML = '<span class="ai-run-err">已中止</span>' + (last.finished_at ? (' · ' + aiEsc(runFmtTime(last.finished_at))) : '');
        if (aiRunHint) aiRunHint.textContent = '上次文献收集已由用户中止：已抓取的文献、已生成的简报不受影响。可随时再次点击重新开始。';
      } else if (last.status === 'failed') {
        var fstep = last.failed_step === 'internal' ? '内部错误'
          : (last.failed_step === 'interrupted' ? '意外中断'
          : (last.failed_step === 'cancelled' ? '已中止' : (runStepLabel(last.failed_step) || '未知步骤')));
        aiRunState.innerHTML = '<span class="ai-run-err">上次未完成</span> · ' + aiEsc(fstep) + (last.finished_at ? ('（' + aiEsc(runFmtTime(last.finished_at)) + '）') : '');
        if (aiRunHint) aiRunHint.textContent = '未完成原因：' + (last.error || '未知') + '。可再次点击重试；仍不行时请查看运行日志。';
      } else {
        aiRunState.textContent = '尚未运行';
        if (aiRunHint) aiRunHint.textContent = noAi
          ? '未配置可用的 AI 模型：选择课题后点击，只会收集所选课题的文献并生成简报列表（不生成 AI 摘要与相关性评分）；之后在「设置 → AI 模型」中配置好即可补上摘要。'
          : '按当前课题设置收集文献 → 生成摘要 → 更新简报（会先自动备份数据，通常需几分钟，期间可继续阅读）。可在左侧选择只收集某个课题。';
      }
    }
    if (aiReloadBtn) aiReloadBtn.hidden = !(ver && runState.pageVer && ver !== runState.pageVer);
  }
  function runStatusFetch() {
    if (!syncBase) return Promise.resolve(null);
    return apiFetch(syncBase + '/api/status', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }
  function aiRunPollTick(delay) {
    if (runState.timer) clearTimeout(runState.timer);
    runState.timer = setTimeout(function () {
      runState.timer = null;
      if (!runState.polling) return;
      runStatusFetch().then(function (d) {
        if (!runState.polling) return;
        if (!d) {
          /* 服务暂时不可达（重启/抖动）：有限重试，约 20 秒仍读不到就停止轮询并恢复按钮，避免一直卡在禁用态 */
          runState.failCount = (runState.failCount || 0) + 1;
          if (runState.failCount < 8) { aiRunPollTick(2500); return; }
          runState.polling = false;
          runState.failCount = 0;
          runState.startedAt = 0; runState.startIso = '';
          runState.sawRunning = false;
          runState.cancelling = false;
          if (aiRunBtn) { aiRunBtn.disabled = false; aiRunBtn.textContent = '立即收集文献并刷新简报'; }
          if (aiRunCancel) aiRunCancel.hidden = true;
          if (aiRunState) aiRunState.innerHTML = '<span class="ai-run-err">状态未知</span> · 未能连接本机服务';
          if (aiRunHint) aiRunHint.textContent = '读取收集进度失败：本机服务可能正在重启或已关闭，按钮已恢复。可稍后重新打开页面或直接再点一次；若后台仍在收集，稍后刷新页面即可看到最新状态。';
          return;
        }
        runState.failCount = 0;
        runState.last = d;
        var last = d.last || {};
        if (d.running) { runState.sawRunning = true; aiRunPaint(d); aiRunPollTick(2000); return; }
        var mine = !!(runState.startIso && last.started_at && last.started_at >= runState.startIso);
        if (!mine && runState.startedAt && (Date.now() - runState.startedAt < 10000)) {
          if (aiRunState) aiRunState.textContent = '正在启动…';
          aiRunPollTick(1200); return;
        }
        runState.polling = false;
        runState.startedAt = 0; runState.startIso = '';
        var saw = runState.sawRunning; runState.sawRunning = false;
        runState.cancelling = false;
        aiRunPaint(d);
        if (mine && last.status === 'ok') toast('文献收集完成，简报已更新');
        else if (mine && last.status === 'failed') toast('文献收集失败：' + (last.error || runStepLabel(last.failed_step)));
        else if (mine && last.status === 'cancelled') toast('已中止文献收集');
        else if (!mine && saw && last.status === 'ok') toast('文献收集完成，简报已更新');
      });
    }, delay || 1500);
  }
  function aiRunStartPoll() {
    if (runState.polling) return;
    runState.polling = true;
    runState.failCount = 0;
    aiRunPollTick(1500);
  }
  function aiRunRefresh() {
    if (!aiRunBtn) return Promise.resolve(null);
    return runStatusFetch().then(function (d) {
      if (d) {
        runState.last = d;
        aiRunPaint(d);
        if (d.running) aiRunStartPoll();
      } else if (aiRunState && !runState.last.status) {
        aiRunState.textContent = '未连接服务';
      }
      return d;
    });
  }
  if (aiRunBtn) {
    aiRunBtn.addEventListener('click', function () {
      if (aiRunBtn.disabled) return;
      if (!syncBase) { if (aiRunHint) aiRunHint.textContent = '未连接本机服务，无法启动收集；请确认「拾微」已打开并正在运行'; return; }
      aiRunBtn.disabled = true;
      aiRunBtn.textContent = '正在启动…';
      var selTopic = $('#aiRunTopic');
      var topicVal = selTopic ? selTopic.value : '';
      var selLabel = (selTopic && selTopic.selectedOptions && selTopic.selectedOptions[0]) ? selTopic.selectedOptions[0].textContent : '全部课题';
      if (aiRunHint) aiRunHint.textContent = '正在启动文献收集（' + selLabel + '）与简报生成…';
      aiPostJsonTimeout('/api/pipeline/start', { topic: topicVal }, 60000).then(function (d) {
        if (!d || !d.ok) {
          var msg = (d && d.error) || '启动失败';
          aiRunBtn.disabled = false;
          aiRunBtn.textContent = '立即收集文献并刷新简报';
          if (aiRunHint) aiRunHint.textContent = msg + ((d && d.running) ? '' : '。可稍后重试。');
          toast(msg);
          /* 刷新运行状态会重绘提示文案：刷新后再把这次失败的说明写回，避免被默认说明覆盖 */
          aiRunRefresh().then(function () {
            if (aiRunHint) aiRunHint.textContent = msg + ((d && d.running) ? '' : '。可稍后重试。');
          });
          if (d && d.running) aiRunStartPoll();
          return;
        }
        runState.startIso = d.started_at || '';
        runState.startedAt = Date.now();
        runState.sawRunning = true;
        toast(d.ai === false ? '已开始收集文献（未配置 AI：仅生成文献列表简报）' : '已开始收集文献并生成新一期简报');
        aiRunStartPoll();
      }).catch(function (e) {
        aiRunBtn.disabled = false;
        aiRunBtn.textContent = '立即收集文献并刷新简报';
        var msg = (e && e.message) || String(e);
        if (aiRunHint) aiRunHint.textContent = '启动失败：' + msg;
        toast('启动失败：' + msg);
      });
    });
    if (aiReloadBtn) aiReloadBtn.addEventListener('click', function () { location.reload(); });
    if (aiRunCancel) aiRunCancel.addEventListener('click', function () {
      if (aiRunCancel.disabled) return;
      runState.cancelling = true;
      aiRunCancelPaint(true);
      if (aiRunBtn) aiRunBtn.textContent = '正在中止…';
      if (aiRunHint) aiRunHint.textContent = '正在中止文献收集…';
      aiPostJsonTimeout('/api/pipeline/cancel', {}, 20000).then(function (d) {
        if (!d || !d.ok) {
          runState.cancelling = false;
          aiRunCancelPaint(true);
          if (aiRunBtn) aiRunBtn.textContent = '正在收集文献…';
          toast('中止失败：' + ((d && d.error) || '未知错误'));
          return;
        }
        if (d.cancelled || !d.running) {
          runState.cancelling = false;
          runState.polling = false;
          if (runState.timer) { clearTimeout(runState.timer); runState.timer = null; }
          runState.startedAt = 0; runState.startIso = ''; runState.sawRunning = false;
          toast(d.message || '已中止文献收集');
          aiRunRefresh();
          return;
        }
        /* 仍在停止中（例如服务进程内线程需等当前步骤结束）：继续轮询，稍后状态会变成已中止 */
        toast(d.message || '已发出中止请求，正在停止…');
        aiRunStartPoll();
      }).catch(function (e) {
        runState.cancelling = false;
        var wasRunning = !!(runState.last && runState.last.running);
        aiRunCancelPaint(wasRunning);
        if (aiRunBtn) aiRunBtn.textContent = wasRunning ? '正在收集文献…' : '立即收集文献并刷新简报';
        toast('中止请求失败：' + ((e && e.message) || e) + '。可再点一次「中止收集」');
      });
    });
  }

  /* ---------- 云同步状态条（坚果云 / 华为云盘 / OneDrive 等网盘目录） ---------- */
  var aiCloudEl = $('#aiCloud');
  function aiCloudPaint(cs) {
    if (!aiCloudEl) return;
    cs = cs || {};
    if (!cs.configured) { aiCloudEl.hidden = true; return; }
    var last = (cs.last && typeof cs.last === 'object') ? cs.last : {};
    var txt = cs.mirror
      ? '<b>云同步副本（笔记本）</b>：简报、课题与文献库由主电脑单向同步到本机；标记与全文标注双向合并。收集与改课题请在主电脑操作。'
      : '<b>云同步主电脑</b>：每 ' + (parseInt(cs.interval, 10) || 30) + ' 秒推送快照，并把笔记本 / 手机端的标记与标注合并回来。';
    var when = '';
    if (last.ok) when = '最近同步 ' + String(last.at || '').replace('T', ' ').replace(/\+.*$/, '');
    else if (last.at) when = '最近同步失败：' + (last.error || '未知原因');
    else when = '尚未同步';
    aiCloudEl.innerHTML = '<div class="ai-cloud-txt">' + txt + '</div>' +
      '<div class="ai-cloud-row"><span class="ai-mini">' + aiEsc(when) + '</span>' +
      '<button type="button" class="ai-mini-btn" id="aiCloudSync">立即同步</button></div>';
    aiCloudEl.hidden = false;
    var b = $('#aiCloudSync');
    if (b) b.addEventListener('click', function () {
      if (b.disabled) return;
      b.disabled = true; b.textContent = '同步中…';
      aiPostJson('/api/cloud/sync', {}).then(function (r) {
        if (r && r.ok) toast('云同步完成');
        else toast('云同步：' + ((r && r.error) || '失败'));
        aiCloudRefresh(); aiRunRefresh();
      }).catch(function (e) {
        toast('云同步失败：' + ((e && e.message) || e));
        aiCloudRefresh();
      });
    });
  }
  function aiCloudRefresh() {
    if (!syncBase || !aiCloudEl) return Promise.resolve(null);
    return apiFetch(syncBase + '/api/cloud/status', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d) aiCloudPaint(d); return d; })
      .catch(function () { return null; });
  }
  /* ---------- 设置中心 / 首次向导可调用的内部能力 ---------- */
  window.__litConsole = {
    syncBase: syncBase, apiFetch: apiFetch, toast: toast,
    openAi: openAi, openAiSettings: openAiSettings, aiLoadTopics: aiLoadTopics, aiEditTopic: aiEditTopic
  };
  /* ---------- 初始化 ---------- */
  syncUI();
  apply();
  measureSticky();
  onScroll();
  aiCloudRefresh();
  aiRunRefresh();
  setSyncUI('idle', syncTitleBase);
  scheduleSync(350);
  /* 流水线运行状态：上次失败时在页面顶部提示（服务可达才有） */
  if (runWarnEl && syncBase) {
    apiFetch(syncBase + '/api/status', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var last = d && d.last;
        if (!last || last.status !== 'failed') return;
        var step = last.failed_step === 'internal' ? '内部错误' : (last.failed_step || '未知步骤');
        runWarnEl.innerHTML = '<b>⚠ 上次更新简报没有完成</b>（步骤：' + aiEsc(step) + '，' + aiEsc(last.finished_at || last.started_at || '') +
          (last.error ? '；' + aiEsc(last.error) : '') + '）。可在「AI 助手 → 课题助手」点「立即收集文献并刷新简报」重试。';
        runWarnEl.hidden = false;
      })
      .catch(function () {});
  }
})();
"""


def esc(s):
    return html.escape(str(s if s is not None else ""))


def dnum(v):
    if v is None or v == "":
        return ""
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return esc(v)


def iso_date(s):
    """把 PubMed 的 '2026 Dec 17' / '2027 Jan' 转成可排序的 YYYY-MM-DD。"""
    s = (s or "").strip()
    for fmt in ("%Y %b %d", "%Y %b", "%Y-%m-%d", "%Y/%m/%d", "%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def rel_class(rel):
    if rel is None:
        return "rel-low", "未评分"
    r = round(float(rel))
    if r >= 5:
        return "rel-5", f"相关性 {r}/5"
    if r == 4:
        return "rel-4", f"相关性 {r}/5"
    if r == 3:
        return "rel-3", f"相关性 {r}/5"
    return "rel-low", f"相关性 {r}/5"


def tags(iff, jq, cz, top):
    out = []
    if iff:
        out.append(f'<span class="tag if">IF {iff:g}</span>')
        out.append(f'<span class="tag">{esc(jq or "—")}</span>')
        out.append(f'<span class="tag">中科院 {esc(cz or "?")} 区</span>')
        if top == "是":
            out.append('<span class="tag top">Top</span>')
    else:
        out.append('<span class="tag">期刊指标未收录</span>')
    return "".join(out)


def ptype_tag(pub_types):
    """文献类型标签（取自 PubMed PublicationTypeList），如 综述 / 论著 / Meta 分析。"""
    label, raw = pub_type_label(pub_types)
    if not label:
        return ""
    tip = "PubMed 文献类型：" + "、".join(raw)
    return f'<span class="tag tp" title="{esc(tip)}">{esc(label)}</span>'


def orig_url(doi, pmid):
    if doi:
        return f"https://doi.org/{esc(doi)}"
    return f"https://pubmed.ncbi.nlm.nih.gov/{esc(pmid)}/"


def abs_block(abstract):
    """可折叠的 PubMed 原文摘要；打印与详情页自动展开。"""
    abstract = (abstract or "").strip()
    if not abstract:
        return '\n  <p class="abs-missing">PubMed 未提供原文摘要，可点“原文直达”查看出版商页面。</p>'
    return f"""
  <section class="abs">
    <button type="button" class="abs-head" aria-expanded="false" title="展开或收起 PubMed 原文摘要">
      <span class="abs-title">原文摘要</span><span class="abs-src">PubMed</span>
      <span class="abs-toggle-txt">展开 ▾</span>
    </button>
    <div class="abs-body"><p>{esc(abstract)}</p></div>
  </section>"""


def people_html(authors_json, affiliations_json, compact=False):
    """作者与单位。列表页只显示精简信息（前 3 位作者 + 第一单位），
    详情页与打印时由 CSS 切换为完整作者列表与全部单位。"""
    authors, affs = load_people(authors_json, affiliations_json)
    names = [a["name"] for a in authors]
    if not names and not affs:
        return ""
    if names:
        s_a = ", ".join(names[:3]) + (f" 等（共 {len(names)} 人）" if len(names) > 3 else "")
        f_a = ", ".join(names)
    else:
        s_a = f_a = "—"
    if affs:
        s_u = affs[0].rstrip(".") + (f" 等（共 {len(affs)} 个单位）" if len(affs) > 1 else "")
        f_u = "；".join(f"{i}. {x.rstrip('.')}" for i, x in enumerate(affs, 1))
    else:
        s_u = f_u = "—"
    short_a = f'<span class="short">{esc(s_a)}</span><span class="full">{esc(f_a)}</span>'
    short_u = f'<span class="short">{esc(s_u)}</span><span class="full">{esc(f_u)}</span>'
    if compact:
        return (f'\n  <div class="people ppb"><span class="pgrp"><span class="pk">作者</span><span class="pv">{short_a}</span></span>'
                f'<span class="pgrp"><span class="pk">单位</span><span class="pv">{short_u}</span></span></div>')
    return (f'\n  <div class="people">'
            f'<div class="pp"><span class="pk">作者</span><span class="pv">{short_a}</span></div>'
            f'<div class="pp"><span class="pk">单位</span><span class="pv">{short_u}</span></div>'
            f'</div>')


def marks_html():
    """已读 / 值得读 / 不相关 三个手动标记按钮 + 我的相关性评分（1–5，再点一次取消；状态由 JS 按本地存储同步）。"""
    sc = "".join(
        f'<button type="button" class="sc" data-sc="{n}" aria-pressed="false" '
        f'title="手动相关性评分 {n} 分（5 分最高，再点一次取消）">{n}</button>'
        for n in range(1, 6))
    return ('<div class="marks" role="group" aria-label="阅读标记与我的评分">'
            '<button type="button" class="mk" data-mk="read" aria-pressed="false" title="标记为已读">已读</button>'
            '<button type="button" class="mk" data-mk="worth" aria-pressed="false" title="标记为值得读，可筛选集中查看">值得读</button>'
            '<button type="button" class="mk" data-mk="irrelevant" aria-pressed="false" title="标记为不相关，并从默认列表中隐藏">不相关</button>'
            '<span class="score" role="group" aria-label="我的相关性评分（1–5 分，5 分最高）">'
            '<span class="score-k">我的评分</span>' + sc + '</span>'
            '</div>')


def mscore_html(pmid):
    """我的评分徽标（未评分时 hidden，由 JS 显示并填入分数）。"""
    return (f'<span class="mscore" data-mscore="{esc(pmid)}" hidden '
            f'title="我的相关性评分（手动打分，与模型相关性分开保存）"><span class="mscore-k">我评</span><b>0</b><span>/5</span></span>')


def card(i, r, topic):
    pmid, doi, title, journal, pub_date, sj, rel, iff, jq, cz, top = r[:11]
    abstract = (r[12] if len(r) > 12 and r[12] else "").strip()
    pub_types = r[15] if len(r) > 15 else None
    d = json.loads(sj) if sj else {}
    rc, rt = rel_class(rel)
    findings = d.get("findings") or []
    fl = "".join(f"<li>{esc(x)}</li>" for x in findings) or "<li>—</li>"
    abs_html = abs_block(abstract)
    people = people_html(r[13] if len(r) > 13 else None, r[14] if len(r) > 14 else None)
    return f"""
<article class="card item" tabindex="0" data-kind="main" data-topic="{esc(topic)}" data-pt="{pub_type_group(pub_types)}" data-id="{esc(pmid)}" data-rel="{dnum(rel)}" data-date="{esc(iso_date(pub_date))}" data-if="{dnum(iff)}">
  <div class="card-top">
    <div class="idx">{i}</div>
    <h3>{esc(title.strip())}</h3>
    <span class="rel {rc}">{rt}</span>{mscore_html(pmid)}<span class="imk" data-imk></span>
    <button type="button" class="bm" data-bm="{esc(pmid)}" aria-label="收藏这篇文献" aria-pressed="false" title="收藏">☆</button>
  </div>
  <div class="meta">
    <span class="j">{esc(journal or "—")}</span>{ptype_tag(pub_types)}{tags(iff, jq, cz, top)}
    <span>· {esc(pub_date or "—")}</span>
    <span class="ids">PMID {esc(pmid)}</span>
  </div>{people}
  <p class="one">{esc(d.get("one_liner", "—"))}</p>
  {marks_html()}
  <dl class="grid">
    <dt>研究问题</dt><dd>{esc(d.get("question", "—"))}</dd>
    <dt>数据与方法</dt><dd>{esc(d.get("methods", "—"))}</dd>
    <dt>主要发现</dt><dd><ul>{fl}</ul></dd>
    <dt>局限</dt><dd>{esc(d.get("limitations", "未提及"))}</dd>
  </dl>{abs_html}
  <div class="card-foot">
    <span class="why">相关性：{esc(d.get("relevance_reason", "—"))}</span>
    <span class="more" aria-hidden="true">详情 →</span>
    <a class="go" href="{orig_url(doi, pmid)}" target="_blank" rel="noopener">原文直达<span class="go-arr"> ↗</span></a>
    <a href="https://pubmed.ncbi.nlm.nih.gov/{esc(pmid)}/" target="_blank" rel="noopener">PubMed</a>
  </div>
</article>"""


def brief(i, r, topic):
    pmid, doi, title, journal, pub_date, sj, rel, iff, jq, cz, top, reason, abstract, authors_json, affiliations_json = r[:15]
    pub_types = r[15] if len(r) > 15 else None
    d = json.loads(sj) if sj else {}
    rc, rt = rel_class(rel)
    doi_txt = f" · DOI {esc(doi)}" if doi else ""
    abs_html = abs_block(abstract)
    people = people_html(authors_json, affiliations_json, compact=True)
    return f"""
<div class="brief item" tabindex="0" data-kind="supplement" data-topic="{esc(topic)}" data-pt="{pub_type_group(pub_types)}" data-id="{esc(pmid)}" data-rel="{dnum(rel)}" data-date="{esc(iso_date(pub_date))}" data-if="{dnum(iff)}">
  <div class="n">{i}</div>
  <div>
    <div class="t">{esc(title.strip())}</div>
    <div class="m"><span class="j">{esc(journal or "—")}</span>{ptype_tag(pub_types)}{tags(iff, jq, cz, top)}<span>· {esc(pub_date or "—")}</span>{mscore_html(pmid)}<span class="imk" data-imk></span>
      <span class="rel {rc}" style="margin-left:auto">{rt}</span>
      <button type="button" class="bm" data-bm="{esc(pmid)}" aria-label="收藏这篇文献" aria-pressed="false" title="收藏">☆</button></div>{people}
    <div class="s">{esc(d.get("one_liner", "（未生成摘要）"))}</div>{marks_html()}{abs_html}
    <div class="l"><a class="go-l" href="{orig_url(doi, pmid)}" target="_blank" rel="noopener">原文直达<span class="go-arr"> ↗</span></a> · <a href="https://pubmed.ncbi.nlm.nih.gov/{esc(pmid)}/" target="_blank" rel="noopener">PubMed</a> · PMID {esc(pmid)}{doi_txt} <span class="more" aria-hidden="true">· 详情 →</span></div>
  </div>
</div>"""


def section(num, title, count, desc, body, anchor, kind, topic, label=""):
    chip = f'<span class="sec-topic">{esc(label)}</span>' if label else ""
    return f"""
<section id="{anchor}" class="sec" data-kind="{esc(kind)}" data-topic="{esc(topic)}">
  <div class="sec-head"><span class="sec-num">{num}</span><h2 class="sec-title">{chip}{esc(title)}</h2>
    <span class="sec-count" data-total="{count}">{count} 篇</span></div>
  <p class="sec-desc">{desc}</p>
  {body}
</section>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="YYYYMMDD，默认今天")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()
    cfg = load_config()
    con = ensure_db()
    topics = cfg.get("topics", [])
    has_topics = bool(topics)
    primary = next((t for t in topics if t.get("role", "primary") == "primary"), topics[0] if topics else None)
    others = [t for t in topics if t is not primary]
    primary_label = (primary.get("label", primary["name"]) if primary else "尚未设置课题")
    f = cfg.get("filters", {})
    delivery = cfg.get("delivery", {})
    min_rel = float(delivery.get("min_relevance", 3) or 0)
    window_days = int(delivery.get("window_days", 0) or 0)

    since = f"-{window_days} days" if window_days > 0 else None

    def q(topic_name, tier):
        sql = ("SELECT pmid,doi,title,journal,pub_date,summary_json,relevance,impact_factor,jcr_quartile,"
               "cas_zone,cas_top,tier_reason,abstract,authors_json,affiliations_json,pub_types FROM articles "
               "WHERE topic=? AND tier=?")
        params = [topic_name, tier]
        if since:
            sql += " AND fetched_at >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)"
            params.append(since)
        sql += " ORDER BY COALESCE(relevance,0) DESC, pub_date DESC LIMIT ?"
        params.append(args.top)
        return con.execute(sql, params).fetchall()

    when_primary = primary.get("pubmed_reldate_days") if primary else None
    when_others = sorted({t.get("pubmed_reldate_days") for t in others if t.get("pubmed_reldate_days")})
    scope = (f"影响因子 ≥ {f.get('min_impact_factor')} · JCR {'/'.join(f.get('jcr_quartiles') or [])} · "
             f"中科院 {'/'.join(str(z).replace('区', '') for z in (f.get('cas_zones') or []))} 区 · "
             f"补充档 IF ≥ {f.get('supplement_min_if')}")

    main_rule = (f"IF ≥ {f.get('min_impact_factor')} · JCR {'/'.join(f.get('jcr_quartiles') or [])} · "
                 f"中科院 {'/'.join(str(z).replace('区', '') for z in (f.get('cas_zones') or []))} 区")
    if has_topics:
        chips = [
            f"<span class='chip'><b>关注课题</b> {esc(primary_label)}</span>",
            f"<span class='chip'><b>主要解读</b> {esc(main_rule)}</span>",
            f"<span class='chip'><b>补充档</b> IF ≥ {f.get('supplement_min_if')} 或指标未收录</span>",
            f"<span class='chip'><b>时间窗</b> 近 {when_primary} 天" + (f" · 扩大阅读近 {'/'.join(str(x) for x in when_others)} 天" if when_others else "") + "</span>",
        ]
        if others:
            chips.insert(1, f"<span class='chip'><b>扩大阅读</b> {esc(' · '.join(t.get('label', t['name']) for t in others))}</span>")
    else:
        chips = [
            "<span class='chip'><b>关注课题</b> 尚未设置课题</span>",
            f"<span class='chip'><b>主要解读</b> {esc(main_rule)}</span>",
            f"<span class='chip'><b>补充档</b> IF ≥ {f.get('supplement_min_if')} 或指标未收录</span>",
            "<span class='chip'><b>使用说明</b> 添加课题后，这里按课题展示最新文献</span>",
        ]
    chips += [
        "<span class='chip'><b>来源</b> PubMed（E-utilities）</span>",
        "<span class='chip'><b>期刊指标</b> LetPub / Clarivate 2026-06 · 中科院 2025 升级版</span>",
    ]

    # 逐主题取数
    blocks = []
    for t in topics:
        name = t["name"]
        tag = t.get("section_tag") or ("主要解读" if t is primary else t.get("label", name))
        is_primary = t is primary
        m_all = q(name, "main")
        m_ok = [r for r in m_all if r[6] is None or r[6] >= min_rel]
        m_low = [r for r in m_all if r[6] is not None and r[6] < min_rel]
        sup = q(name, "supplement")
        blocks.append(dict(topic=t, tag=tag, is_primary=is_primary, name=name,
                           main=m_ok, low=m_low, sup=sup))

    p_main = blocks[0]["main"] if blocks else []
    p_low = blocks[0]["low"] if blocks else []
    p_sup = blocks[0]["sup"] if blocks else []
    n_main = sum(len(b["main"]) for b in blocks)
    n_sup = sum(len(b["sup"]) for b in blocks)
    n_excl = con.execute("SELECT COUNT(*) FROM articles WHERE tier='excluded'").fetchone()[0]
    n_total = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    stats_html = f"""
<div class="stats">
  <div class="stat s1" data-filter="all" role="button" tabindex="0" title="点击显示全部条目"><div class="k">本期入库</div><div class="v">{n_total}<small>篇</small></div><div class="d">去重后总篇数</div></div>
  <div class="stat s2" data-filter="main" role="button" tabindex="0" title="点击只看主要解读"><div class="k">主要解读</div><div class="v">{n_main}<small>篇</small></div><div class="d">关注课题 {len(p_main)} · 扩大阅读 {n_main - len(p_main)}</div></div>
  <div class="stat s3" data-filter="supplement" role="button" tabindex="0" title="点击只看补充阅读"><div class="k">补充阅读</div><div class="v">{n_sup}<small>篇</small></div><div class="d">关注课题 {len(p_sup)} · 扩大阅读 {n_sup - len(p_sup)}</div></div>
  <div class="stat s4"><div class="k">未列出</div><div class="v">{n_excl}<small>篇</small></div><div class="d">IF 低于阈值或排除期刊</div></div>
</div>"""

    body = []
    nav = []
    anchor_i = 0
    for b in blocks:
        t = b["topic"]
        tag = b["tag"]
        name = b["name"]
        label = t.get("label", name)
        title_main = "主要解读"
        title_sup = "补充阅读"
        anchor_i += 1
        anchor = f"s{anchor_i}"
        num = "01"
        if b["is_primary"]:
            desc_main = f"同时满足 {scope}；按相关性从高到低排列，相关性 &lt; {min_rel:g} 的条目移至文末附录。"
        else:
            desc_main = esc(t.get("section_note") or "同口径的高分文献，作为机制类比与方法借鉴。")
        cards_html = "\n".join(card(i, r, name) for i, r in enumerate(b["main"], 1))
        body.append(section(num, title_main, len(b["main"]), desc_main,
                            cards_html or '<div class="empty">本期无符合条件的文章</div>',
                            anchor, "main", name, label))
        nav.append(f'<a href="#{anchor}">{esc(title_main if b["is_primary"] else label + " · " + title_main)}</a>')
        if not b["sup"] and not b["is_primary"]:
            continue
        anchor_i += 1
        anchor = f"s{anchor_i}"
        num = "02"
        briefs = "".join(brief(i, r, name) for i, r in enumerate(b["sup"], 1))
        body.append(section(num, title_sup, len(b["sup"]),
                            "未进入主档但仍有参考价值：中科院 2–3 区或影响因子未满 10，每条保留一句话、可展开的 PubMed 原文摘要与原文直达链接。",
                            f'<div class="briefs">{briefs}</div>' if briefs else '<div class="empty">本期无补充条目</div>',
                            anchor, "supplement", name, label))
        nav.append(f'<a href="#{anchor}">{esc(title_sup if b["is_primary"] else label + " · " + title_sup)}</a>')

    if not has_topics:
        # 初始还没有课题时的说明式示例页（不体现任何具体课题；添加第一个课题并刷新后自动替换为按课题生成的简报）
        body.append("""
<section class="sec setup-guide" id="setupTopic">
  <div class="sec-head"><span class="sec-num">01</span><h2 class="sec-title">开始使用 · 添加你的第一个课题</h2></div>
  <p class="sec-desc">文献简报按「课题」组织：一个课题就是你长期追踪的一个研究方向。目前还没有课题，按下面几步添加后，这里会自动出现对应栏目，并按期刊指标与相关性列出最新文献。</p>
  <div class="card guide-card">
    <b class="guide-h">添加步骤</b>
    <ol class="guide-list">
      <li>点击页面右上角「✦ AI 助手」→「课题助手」→「＋ 新增课题」（不需要 AI 模型）。</li>
      <li>填写 <b>显示名称</b>（显示在简报与章节标题上的名字）与 <b>课题代号</b>（英文小写字母、数字或下划线，用来区分不同课题）。</li>
      <li>填写 <b>关注点</b>：用一两句话说明你想关注的对象、机制、方法或应用场景，用于 AI 判断相关性与生成摘要。</li>
      <li>填写 <b>主要内容</b>：最能代表该方向的英文关键词，常见同义词或不同写法一起写上、用逗号分隔；再按需点选文献类型、检索方式等选项，系统会自动生成 PubMed 检索式（可展开「高级」查看或修改）。</li>
      <li>点「保存课题」，再点「立即收集文献并刷新简报」，就会按你的课题收集文献并生成本栏目。</li>
    </ol>
    <b class="guide-h">概念说明</b>
    <ul class="guide-list">
      <li><b>课题</b>：一个研究方向。可以添加多个，其中一个作为「主课题」，决定简报的重点与收集顺序；其余作为补充课题分栏展示。</li>
      <li><b>关注点</b>：用一两句话描述研究兴趣的范围与角度，AI 据此给文献打相关性分数并写摘要。</li>
      <li><b>主要内容 / 限定词</b>：主要内容是核心关键词（必填，英文）；限定词用于进一步缩小范围（可选，英文）。</li>
      <li><b>文献类型 / 检索方式 / 选项</b>：例如只看综述或只看原创研究、是否同时使用 MeSH 主题词、是否只看英文文献或可免费获取全文等，点选后会自动拼进检索式。</li>
    </ul>
    <b class="guide-h">暂时没有想好怎么写？</b>
    <p class="guide-p">在「课题助手」下方用一两句话描述你想追踪的研究方向，点「生成课题方案」可由 AI 整理出完整方案（需先在「⚙ AI 模型设置」中配置可用模型）；也可以跳过 AI，直接在「＋ 新增课题」里手动填写。</p>
  </div>
</section>""")
        nav.append('<a href="#setupTopic">开始使用</a>')

    if p_low:
        li = "".join(
            f'<li class="item low-item" data-kind="low" data-topic="{esc(primary["name"])}" data-pt="{pub_type_group(r[15] if len(r) > 15 else None)}" data-id="{esc(r[0])}" '
            f'data-rel="{dnum(r[6])}" data-date="{esc(iso_date(r[4]))}" data-if="{dnum(r[7])}">'
            f'<span class="rel rel-low" style="margin-right:6px">{float(r[6]):g}/5</span>'
            f'<a href="{orig_url(r[1], r[0])}" target="_blank" rel="noopener">{esc(r[2].strip())}</a> — {esc(r[3])}'
            f'（{esc(_jmeta(r[7], r[8], r[9], r[10]))}）{ptype_tag(r[15] if len(r) > 15 else None)}{mscore_html(r[0])}<span class="imk" data-imk></span><span class="pm"> · PMID {esc(r[0])}</span>'
            f'{people_html(r[13] if len(r) > 13 else None, r[14] if len(r) > 14 else None, compact=True)}'
            f'{marks_html()}{abs_block(r[12] if len(r) > 12 else "")}</li>'
            for r in p_low)
        body.append(section("附", "主档中相关性偏低的条目", len(p_low),
                            f"相关性评分低于 {min_rel:g}（多为综述泛谈或研究对象偏离），列出标题、可展开的原文摘要与原文直达链接备查。",
                            f'<ul class="appx">{li}</ul>', "appx", "low", primary["name"], primary_label))
        nav.append('<a href="#appx">低相关附录</a>')

    def tab_html(b):
        t = b["topic"]
        label = t.get("label", b["name"])
        n_low = len(b["low"]) if b["is_primary"] else 0
        total = len(b["main"]) + len(b["sup"]) + n_low
        sub = f"{len(b['main'])} 篇主要解读 · {len(b['sup'])} 篇补充阅读" + (f" · {n_low} 篇低相关" if n_low else "")
        on = b["is_primary"]
        return (f'<button type="button" role="tab" class="ttab{" on" if on else ""}" data-topic="{esc(b["name"])}" '
                f'data-label="{esc(label)}" data-total="{total}" aria-selected="{"true" if on else "false"}" title="{esc(label)}：{esc(sub)}">'
                f'<span class="tt-l">{esc(label)}</span><span class="tt-b">{total}</span></button>')
    n_items = sum(len(b["main"]) + len(b["sup"]) + (len(b["low"]) if b["is_primary"] else 0) for b in blocks)
    all_tab = (f'<button type="button" role="tab" class="ttab ttab-all" data-topic="all" data-label="全部课题" '
               f'data-total="{n_items}" aria-selected="false" title="全部课题：跨课题汇总；配合类型与“待办 / 收藏 / 值得读”等标记筛选可看全课题汇总">'
               f'<span class="tt-l">全部课题</span><span class="tt-b">{n_items}</span></button>')
    tab_sel_opts = ['<option value="all">全部课题（跨课题）</option>'] + [
        f'<option value="{esc(b["name"])}">{esc(b["topic"].get("label", b["name"]))}</option>' for b in blocks
    ]
    tabs_html = ('<div class="ttabs" id="topicTabs" aria-label="按课题范围切换（全部课题或单个课题）">'
                 + all_tab + "".join(tab_html(b) for b in blocks)
                 + f'<select class="tt-sel" id="topicMob" aria-label="选择课题范围">{"".join(tab_sel_opts)}</select></div>')
    toolbar_html = f"""
<div class="toolbar" id="toolbar">
  <div class="tb-row">
    <div class="seg" id="kindSeg" role="tablist" aria-label="文献类型筛选">
      <button type="button" role="tab" data-kind="all" class="on" aria-selected="true">全部</button>
      <button type="button" role="tab" data-kind="main" aria-selected="false">主要解读</button>
      <button type="button" role="tab" data-kind="supplement" aria-selected="false">补充阅读</button>
      <button type="button" role="tab" data-kind="low" aria-selected="false">低相关</button>
    </div>
    <div class="ctl">
      <label class="sel"><span>排序</span><select id="sortSel" aria-label="排序方式">
        <option value="default">默认（相关性优先）</option>
        <option value="date">最新发表</option>
        <option value="if">影响因子从高到低</option>
        <option value="rel">相关性从高到低</option>
        <option value="mscore">我的评分从高到低</option>
      </select></label>
    </div>
  </div>
  <div class="tb-row tb-ptype">
    <span class="seg-lab">文献类型</span>
    <div class="seg" id="ptypeSeg" role="tablist" aria-label="按文献类型筛选：只看综述 / 只看论著">
      <button type="button" role="tab" data-pt="all" class="on" aria-selected="true" title="显示全部文献类型">全部类型</button>
      <button type="button" role="tab" data-pt="review" aria-selected="false" title="只看综述类文献：综述、系统综述、Meta 分析">只看综述</button>
      <button type="button" role="tab" data-pt="article" aria-selected="false" title="只看论著类文献：论著、随机对照试验、临床试验">只看论著</button>
    </div>
  </div>
  <div class="tb-row">
    <div class="markseg" id="markSeg" role="tablist" aria-label="按阅读标记与我的评分筛选">
      <button type="button" role="tab" data-mark="all" class="on" aria-selected="true" title="显示全部条目（已标“不相关”的条目默认隐藏）">全部</button>
      <button type="button" role="tab" data-mark="todo" aria-selected="false" title="阅读待办：已标“值得读”但尚未标“已读”的文献；统计与结果随课题栏范围变化（全部课题 = 全课题汇总，某课题 = 单课题汇总），读完后点“已读”即自动划掉">☑ 待办 <b id="todoCount">0</b></button>
      <button type="button" role="tab" data-mark="fav" aria-selected="false" title="只看已收藏；随课题栏范围统计（全部课题 / 单课题）">★ 收藏 <b id="favCount">0</b></button>
      <button type="button" role="tab" data-mark="worth" aria-selected="false" title="只看手动标为“值得读”的条目；随课题栏范围统计">值得读 <b id="worthCount">0</b></button>
      <button type="button" role="tab" data-mark="unread" aria-selected="false" title="只看尚未标为“已读”的条目；随课题栏范围统计">未读 <b id="unreadCount">0</b></button>
      <button type="button" role="tab" data-mark="read" aria-selected="false" title="只看已标为“已读”的条目；随课题栏范围统计">已读 <b id="readCount">0</b></button>
      <button type="button" role="tab" data-mark="top" aria-selected="false" title="只看我的评分在 4–5 分的条目（手动相关性打分 ≥4）；随课题栏范围统计">我评 ≥4 <b id="topCount">0</b></button>
      <button type="button" role="tab" data-mark="scored" aria-selected="false" title="只看已经手动打过相关性评分的条目；随课题栏范围统计">已评分 <b id="scoredCount">0</b></button>
      <button type="button" role="tab" data-mark="irrelevant" aria-selected="false" title="查看已标为“不相关”而被隐藏的条目，可在此恢复；随课题栏范围统计">不相关 <b id="irrelCount">0</b></button>
    </div>
    <div class="mark-io">
      <button type="button" class="reset" id="exportMarks" title="把收藏与已读/值得读/不相关标记导出为 JSON 文件，便于备份">导出标记</button>
      <button type="button" class="reset" id="importMarks" title="从 JSON 文件导入标记（与现有标记合并）">导入标记</button>
      <input type="file" id="importFile" accept="application/json,.json" hidden>
    </div>
  </div>
  <div class="tb-row tb-sub">
    <select class="tb-topic" id="topicMobIn" aria-label="选择课题范围">{"".join(tab_sel_opts)}</select>
    <span class="result" id="resultCount" aria-live="polite"></span>
    <button type="button" class="reset" id="resetBtn" hidden aria-label="清除筛选" title="清除筛选">清除筛选</button>
    <button type="button" class="reset tb-toggle" id="tbToggle" aria-expanded="true" aria-controls="toolbar" title="折叠筛选条件，只保留结果计数与同步状态">收起筛选 ▴</button>
    <button type="button" class="sync-pill" id="syncBtn" data-state="idle" title="点击立即同步"><i class="dot" aria-hidden="true"></i><span id="syncText">同步</span></button>
    <span class="hint">按 <kbd>/</kbd> 搜索 · <kbd>Esc</kbd> 返回或清除 · 点击条目看详情</span>
  </div>
</div>"""

    d = args.date or date.today().strftime("%Y%m%d")
    pretty_date = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    window_txt = f"仅收录近 {window_days} 天入库的文献。" if window_days > 0 else ""
    # 构建版本号：写进页面（离线副本据此与 /api/status 的 ver 比对）；写完后把文件 mtime 固定为
    # 同一秒，服务端用 mtime 作为 ver，从而“页面内嵌版本 == 最新构建版本”
    build_ts = int(time.time())

    # ---- 分发版动态文案：示例提问 / 课题想法占位 / 模型名 / 控制台界面 ----
    try:
        from ai_assistant import load_settings as _load_ai_settings, ai_status as _ai_status
        _st = _load_ai_settings()
        model_name = (_st["ollama"]["model"] if _st.get("provider") != "openai" else _st["openai"]["model"]) or "AI 模型"
        _ai_ok = bool(_ai_status().get("ok"))
    except Exception:
        model_name = str((cfg.get("ollama") or {}).get("model_chat") or "AI 模型")
        _ai_ok = True
    sub_ai = (f"由 AI 模型（{esc(model_name)}）生成摘要，数字请回原文核对" if _ai_ok else
              "未配置可用的 AI 模型：本期仅展示文献列表与原文摘要（未生成 AI 摘要与相关性评分），数字请回原文核对")
    ai_foot = ("全部由所配置的 AI 模型依据 PubMed 标题与摘要生成，未读取全文；相关性 1–5 分为模型判断（5 = 以本课题为核心研究对象），与手动打的“我的评分”相互独立、分开保存。"
               if _ai_ok else
               "当前未配置可用的 AI 模型：不生成 AI 摘要与相关性评分（条目显示“未生成摘要 / 未评分”），仅展示 PubMed 原文摘要、期刊指标与手动标记。")
    run_topic_opts = '<option value="">全部课题</option>' + "".join(
        '<option value="%s">%s%s</option>' % (esc(t.get("name", "")), esc(t.get("label") or t.get("name", "")),
                                              "（主课题）" if t is primary else "")
        for t in topics)
    ask_list = []
    ask_list.append(("本期精读推荐", "本期有哪些值得优先精读的文献？说明理由。"))
    if has_topics:
        ask_list.append((primary_label + " · 本期要点", "总结本期「" + primary_label + "」方向最重要的进展与可迁移的方法。"))
        for _t in others[:2]:
            _lb = _t.get("label") or _t.get("name") or ""
            if not _lb:
                continue
            ask_list.append((_lb + " · 机制与借鉴", "总结一下「" + _lb + "」方向近期的主要机制与可借鉴的方法。"))
        ask_list.append(("跨课题比较", "把本期文献按课题分组比较，哪些机制可以迁移到主课题「" + primary_label + "」？"))
    ask_chips = "\n        ".join(
        '<button type="button" class="ai-chip" data-ask="%s">%s</button>' % (esc(q), esc(lb))
        for lb, q in ask_list[:5])
    if has_topics:
        idea_placeholder = ("例如：描述一个你想补充追踪的方向，关注哪些对象、机制或应用场景，"
                            "看能否与主课题「" + primary_label + "」互相借鉴")
    else:
        idea_placeholder = ("例如：用一两句话描述你想追踪的研究方向——关注哪些对象、机制、方法或应用场景，"
                            "AI 会据此整理出显示名称、关注点与检索关键词等完整方案（需要先配置可用的 AI 模型）")
    CONSOLE_CSS = console_ui.CONSOLE_CSS
    CONSOLE_HTML = console_ui.CONSOLE_HTML
    CONSOLE_JS = console_ui.CONSOLE_JS
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0f2f2d">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="文献简报">
<title>拾微 · 文献简报 {pretty_date}</title>
<script>window.__LIT_VER__="{build_ts}";window.__LIT_FILE__="digest_{d}.html";</script>
<script>try{{var t=localStorage.getItem('litassistant.theme.v1');if(t==='dark'||t==='light')document.documentElement.dataset.theme=t;}}catch(e){{}}</script>
<style>{CSS}{CONSOLE_CSS}</style>
</head>
<body id="top">
<div class="progress" id="progress" aria-hidden="true"></div>
<div class="shell">
<div class="main-col" id="mainCol">
<header class="topbar" id="topbar">
  <div class="tb-in">
    <a class="brand" href="#top">文献简报<span class="brand-date">{pretty_date}</span></a>
    <div class="search" role="search">
      <input id="q" type="text" placeholder="搜索标题、作者、单位、期刊、摘要、主要发现…" autocomplete="off" spellcheck="false" aria-label="搜索文献">
      <button type="button" id="qClear" class="q-clear" hidden aria-label="清空搜索">清空</button>
    </div>
    <button type="button" id="setBtn" class="icon-btn" title="设置：数据目录 / 课题管理 / AI 模型 / 同步 / Zotero"><span class="th-i">⚙</span><span class="th-t">设置</span></button>
    <button type="button" id="aiBtn" class="icon-btn ai-btn" title="AI 助手：问文献 / 共建课题"><span class="th-i">✦</span><span class="th-t">AI 助手</span></button>
    <button type="button" id="themeBtn" class="icon-btn" title="切换主题"><span class="th-i">◐</span><span class="th-t">自动</span></button>
    <button type="button" id="refreshBtn" class="icon-btn" title="刷新：重新载入最新简报与页面数据"><span class="th-i">↻</span><span class="th-t">刷新</span></button>
  </div>
</header>
<main class="wrap" id="content">
  <header class="hero">
    <p class="eyebrow">Literature Brief · 本地文献助手</p>
    <h1>文献简报</h1>
    <p class="sub">{pretty_date}（周{"一二三四五六日"[date(int(d[:4]), int(d[4:6]), int(d[6:])).weekday()]}） · {sub_ai}</p>
  <div class="hero-meta" id="heroMeta">
    <div class="chips" id="heroChips">{''.join(chips)}</div>
    <p class="chips-brief" id="chipsBrief" title="点击“展开口径”查看全部筛选口径"><b>关注课题</b> {esc(primary_label)}　·　<b>主要解读</b> {esc(main_rule)}　·　其余 {len(chips) - 2} 项口径已折叠</p>
    <button type="button" class="chips-toggle" id="chipsToggle" aria-expanded="true" aria-controls="heroChips">收起口径 ▴</button>
  </div>
  </header>
  <div class="runwarn" id="runWarn" hidden></div>
  <div class="a2hs" id="a2hsTip" hidden><span>想更像 App？浏览器菜单 →「添加到主屏幕 / 安装应用」，以后可从桌面图标全屏打开。</span><button type="button" id="a2hsClose">知道了</button></div>
  {stats_html}
  <div class="pmsum" id="printMarks" hidden></div>
  {toolbar_html}
  {tabs_html}
  <nav class="nav" aria-label="章节导航">{''.join(nav)}</nav>
  {''.join(body)}
  <div class="empty no-results" id="noResults" hidden>
    当前课题下未找到匹配的文献。可以换个关键词，或 <button type="button" class="link-btn" id="noResReset">清除全部筛选</button>。<span class="no-res-other" id="noResOther"></span>
  </div>
  <footer>
    <b>筛选口径</b>　{esc(scope)}；低于补充阈值的条目只计数不列出。{esc(window_txt)}<br>
    <b>指标来源</b>　journalcompass.com 期刊页（页面标注 LetPub 汇总的 Clarivate 2026-06 版影响因子与 JCR 最佳分区、中科院 2025 年 3 月升级版分区表），仅供筛选排序，正式引用以 Web of Science 与中科院分区表官方为准。<br>
    <b>作者与单位</b>　取自 PubMed 作者列表与单位字段（作者为“姓 + 缩写名”格式，单位按首次出现顺序去重并去掉邮箱）；列表页显示前 3 位作者与第一单位，进入详情页显示全部作者与全部单位；打印/导出 PDF 时主要解读展开完整列表，补充阅读与附录保留精简信息；搜索可匹配作者与单位。<br>
    <b>文献类型</b>　取自 PubMed PublicationTypeList（Review / Journal Article / Meta-Analysis / Clinical Trial / Preprint 等），按“预印本 → 撤稿 → Meta 分析 → 系统综述 → 综述 → 临床试验 → 病例报告 → 论著”的优先级归并为一个中文标签，显示在每条文献的期刊名之后；鼠标悬停可查看 PubMed 原始类型列表；搜索“综述”“论著”等词也可匹配。工具栏“文献类型”一行提供“只看综述”（综述、系统综述、Meta 分析）与“只看论著”（论著、随机对照试验、临床试验）两个一键筛选按钮；预印本、试验方案、读者来信、指南、述评等不归入这两组，只在“全部类型”中显示。<br>
    <b>摘要说明</b>　{ai_foot}主要解读、补充阅读与低相关附录均附 PubMed 原文摘要（屏幕上可折叠，详情页与打印/导出 PDF 时全部展开）。每条“原文直达”优先指向 DOI 出版商页面，无 DOI 时指向 PubMed，点击在新标签页打开。<br>
    <b>阅读标记</b>　每条可手动标记“已读 / 值得读 / 不相关”：标记保存在本机浏览器（手机端离线优先，断网或电脑关机时照常筛选、标记），并通过手机访问服务在电脑与手机之间按差异同步——服务端按版本号保存变更日志，打开页面、联网或每 12 秒只交换各自新增的改动（按时间戳 LWW 合并，变更日志不足时自动退回全量）；工具栏状态胶囊显示“已同步 / 同步中 / 离线 · 本地”（桌面独立窗口连不上服务时为“仅本机”），点击可立即交换差异。简报页面本身在手机上长期缓存：打开时先显示本机副本，在线时比对版本，发现新一期或重新生成的新版会自动刷新（HTTPS 下还会注册 Service Worker，可彻底离线启动）；“不相关”会从默认列表隐藏，点工具栏“不相关”可查看并恢复，“值得读”与“不相关”互斥；标为“值得读”且未标“已读”的文献自动进入工具栏“☑ 待办”，读完后点“已读”即自动划掉；每条文献还可手动打“我的评分”（1–5 分，5 分最高，点数字打分、再点同一个数字取消），与模型的“相关性 n/5”独立显示：打过分的条目标题旁出现“我评 n/5”徽标，列表与详情页顶栏都能打分，评分与标记共用同一套 LWW 差异同步（0–5 分）并随“导出标记 / 导入标记”备份；排序新增“我的评分从高到低”，标记筛选新增“我评 ≥4”（4–5 分）与“已评分”；工具栏“☑ 待办 / ★ 收藏 / 值得读 / 未读 / 已读 / 我评 ≥4 / 已评分 / 不相关”的计数与筛选结果随课题栏所选范围变化：课题栏选「全部课题」时是全课题汇总，选某个课题时只统计并显示该课题（单课题汇总），切换课题不会清掉当前标记筛选；仍可用“导出标记 / 导入标记”做备份；打印或导出 PDF 时，每条目标题旁会显示手动标记徽标（★ 收藏 / ◆ 值得读 / ✓ 已读 / ✕ 不相关 / 我评 n/5），页首附标记汇总（导出 PDF 取导出时的标记快照，浏览器直接打印取当前浏览器里的标记）。手机访问服务需要访问令牌（扫码自动授权；电脑独立窗口自动从本机获取），所有读写操作都会校验。<br>
    <b>全文略读</b>　详情页点「全文阅读」直接在主界面内嵌出版商原网页（地址带 `#read/PMID`，可用浏览器后退）：验证、登录、标注、问 AI 都在同一界面内完成。内嵌页右下角「拾微」胶囊展开浮层，可「标注选中」「✦ 问 AI」「纳入 Zotero」「标注列表」；主界面右侧「我的标注」实时同步，也可在此编辑或删除，与手机端共用同一份标注数据。若出版商页面登录或验证受阻，点阅读页顶栏「独立窗口打开 ↗」在独立窗口完成验证（共享登录态），或点阅读页顶栏的「PMID … · PubMed」标签 / 提示框「改看 PubMed」直接在主界面阅读区内嵌打开 PubMed（标注与阅读助手仍可用）；关闭内嵌原网页窗口即返回文献详情。略读后确认值得精读，点「纳入 Zotero」推送到本机 Zotero。<br>
    <b>AI 助手</b>　右上角「AI 助手」开关侧栏（宽屏 ≥1000px 时停靠为独立一栏，主界面随之收窄让出空间、不被遮挡；窄屏为右侧覆盖层；输入框 Enter 换行、Ctrl+Enter 发送）：「问文献」默认问全库（按问题从文献库选最相关的 8 篇作依据），详情页点「✦ 问这篇」只问当前文献；输入框上方勾选「深度回答」时参考更多文献并做更细致的推理，回答按「结论 → 机制与证据 → 文献间比较 → 局限 → 下一步」展开（1200–2000 字，通常需 1–3 分钟），普通提问仍走快速模式；「课题助手」支持两种新增课题方式：点「＋ 新增课题」手动填写课题信息（不需要 AI 模型；在「主要内容」填关键词（中文或英文均可，中文会自动转成英文）并选择文献类型、检索方式等选项后自动生成检索式，也可在「高级」里查看或直接修改），或描述想法由 AI 整理成方案（需先配置可用模型）；填好必填项即可直接保存，点「搜索预览」只用于提前确认能否搜到文献（可选，不影响保存）；保存前自动备份原有设置，保存后点「立即收集文献并刷新简报」即可按最新课题（含新增课题）生成对应的新栏目，未配置 AI 模型时仍会收集文献并生成各课题的简报栏目与列表；回答中的 <code>[PMID:…]</code> 与引用标签可点击打开对应文献。AI 功能（摘要、问答、课题方案）为可选：默认无需配置任何 AI 接口即可收集文献、生成简报列表、标注与翻译（默认微软翻译）；需要时可在 ⚙ 设置里配置在线模型接口（API Key 加密保存在本机），手机端经同一服务使用；对话记录自动保存在本机浏览器，关闭或刷新后可继续。<br>
    <b>界面交互</b>　顶部搜索支持多关键词（空格分隔、同时匹配），范围含原文摘要；头部口径标签（关注课题、扩大阅读、主要解读、补充档、时间窗、来源、期刊指标）可折叠：点「收起口径 ▴ / 展开口径 ▾」收起为一行精简说明（关注课题 + 主要解读口径），宽屏默认展开、窄屏默认折叠，选择记在本机，打印时始终完整输出；课题用吸顶标签切换（位于筛选栏下方；窄屏改为下拉栏），标签首位是「全部课题」（跨课题汇总），一次只显示所选范围（默认关注课题，选择记在本机），有搜索或筛选时标签上显示“匹配/总数”，其他课题有匹配也会标出，点击即可跳转；筛选条件可折叠：点工具栏「收起筛选 ▴ / 筛选 ▾」把类型、排序、标记与导入导出整块收起，只留结果计数、清除筛选、筛选按钮（折叠时显示生效条件数）与同步状态，宽屏默认展开、窄屏默认折叠，选择记在本机；每章标题前带课题标签，全课题视图下也能分清来源；栏目、文献类型（只看综述 / 只看论著）、标记与我的评分、排序即时生效；点击卡片或补充条目进入详情，详情页用“← 返回列表”、<kbd>Esc</kbd>、<kbd>←</kbd>/<kbd>→</kbd> 翻篇或浏览器后退返回；手机宽度下顶部只保留顶栏（品牌与日期 + 搜索 + AI 助手 + 主题）和筛选条件：头图口径与统计卡隐藏，筛选条件默认展开并随页面滚动（点“收起筛选”可折成单行吸在顶栏下方），课题下拉与结果计数、清除、筛选按钮、同步状态同一行，文献类型与标记/我的评分各占一行并可横向滑动，不再有底部快捷栏；浏览器菜单或提示条可“添加到主屏幕”，之后以独立窗口像 App 一样打开；打印/导出 PDF 时自动恢复为全部课题的完整列表，并在各条目标题旁显示手动标记徽标与页首标记汇总。<br>
    生成时间 {date.today().isoformat()} · 拾微 · 文献助手 · {esc(str(BASE))}
    </footer>
</main>
</div>
<div class="reader" id="reader" hidden role="dialog" aria-modal="true" aria-label="文献详情">
  <div class="reader-bar">
    <button type="button" class="back" id="backBtn">← 返回列表</button>
    <span class="rb-title" id="readerTitle">文献详情</span>
    <button type="button" class="bm rbm" id="readerBm" aria-pressed="false" title="收藏">☆ 收藏</button>
    <button type="button" class="mk rbm" data-mk="read" aria-pressed="false" title="标记为已读">已读</button>
    <button type="button" class="mk rbm" data-mk="worth" aria-pressed="false" title="标记为值得读">值得读</button>
    <button type="button" class="mk rbm" data-mk="irrelevant" aria-pressed="false" title="标记为不相关，返回列表后隐藏">不相关</button>
    <span class="score" id="readerScore" role="group" aria-label="我的相关性评分（1–5 分，5 分最高，再点一次取消）" title="我的相关性评分：点数字打分（5 分最高），再点同一个数字取消">
      <span class="score-k">我的评分</span>
      <button type="button" class="sc" data-sc="1" aria-pressed="false" title="手动相关性评分 1 分（再点一次取消）">1</button>
      <button type="button" class="sc" data-sc="2" aria-pressed="false" title="手动相关性评分 2 分（再点一次取消）">2</button>
      <button type="button" class="sc" data-sc="3" aria-pressed="false" title="手动相关性评分 3 分（再点一次取消）">3</button>
      <button type="button" class="sc" data-sc="4" aria-pressed="false" title="手动相关性评分 4 分（再点一次取消）">4</button>
      <button type="button" class="sc" data-sc="5" aria-pressed="false" title="手动相关性评分 5 分（再点一次取消）">5</button>
    </span>
    <button type="button" class="zbtn" id="readerFull" title="在主界面内打开出版商原网页，直接标注、问 AI、纳入 Zotero">全文阅读</button>
    <button type="button" class="zbtn" id="readerZot" title="推送到本机 Zotero（首次推送时请在 Zotero 弹出的授权框选 Always Allow）">推送到 Zotero</button>
    <button type="button" class="zbtn" id="readerAsk" title="就这篇文献向 AI 提问（追问方法、局限、与主课题的关联等）">✦ 问这篇</button>
  </div>
  <div class="reader-body" id="readerBody"></div>
  <div class="reader-foot">
    <button type="button" id="prevBtn">‹ 上一篇</button>
    <span class="pos" id="readerPos"></span>
    <button type="button" id="nextBtn">下一篇 ›</button>
  </div>
</div>
<section class="ft" id="ftPanel" hidden aria-label="原文阅读">
  <div class="ft-head">
    <button type="button" class="zbtn ft-close" id="ftClose">✕ 关闭</button>
    <span class="ft-title" id="ftTitle">原文阅读</span>
    <button type="button" class="ft-src" id="ftSrc" hidden title="点击在内嵌窗口中打开 PubMed 页面"></button>
    <span class="ft-actions">
      <span class="ft-nav" role="group" aria-label="内嵌网页导航">
        <button type="button" id="ftBack" title="后退（上一页）" aria-label="后退">←</button>
        <button type="button" id="ftFwd" title="前进（下一页）" aria-label="前进">→</button>
        <button type="button" id="ftRefresh" title="刷新原网页" aria-label="刷新原网页">↻ 刷新</button>
      </span>
      <button type="button" class="zbtn" id="ftZot">纳入 Zotero</button>
      <button type="button" class="zbtn" id="ftNewTab">独立窗口打开 ↗</button>
      <button type="button" class="zbtn" id="ftNotesBtn">隐藏标注栏</button>
    </span>
  </div>
  <div class="ft-status" id="ftStatus" hidden></div>
  <div class="ft-strip" aria-hidden="true"></div>
  <div class="ft-main">
    <div class="ft-col" id="ftCol">
      <div class="ft-embed" id="ftEmbed" hidden aria-label="原网址内嵌阅读区">
        <div class="ft-embed-hint" id="ftEmbedHint">正在主界面内打开原网址…<br>
          <span>加载后可直接在页面内完成验证、标注、问 AI；若登录或验证受阻，点顶栏「独立窗口打开 ↗」，或点顶栏 PMID 标签 / 提示框「改看 PubMed」在内嵌窗打开 PubMed。</span></div>
      </div>
      <div class="ft-hgrip" id="ftHGrip" role="separator" aria-orientation="horizontal" tabindex="0" title="拖动调整网页区高度（双击恢复铺满）"><span></span></div>
      <div class="ft-col-fill" aria-hidden="true"></div>
    </div>
    <div class="ft-split" id="ftSplit" role="separator" aria-orientation="vertical" tabindex="0" title="拖动调整网页区 / 标注栏宽度（双击恢复默认）"></div>
    <aside class="ft-notes" id="ftNotes">
      <div class="ft-assist" id="ftAssist" aria-label="阅读助手">
        <div class="ft-assist-head"><span class="t">✦ 阅读助手</span><span class="hint">在上方原网页里选中文字</span></div>
        <div class="ft-assist-sel" id="ftASel">未选中文字：在上方原网页里拖选一段</div>
        <div class="ft-assist-acts">
          <button type="button" id="ftANote" title="把上方原网页里选中的文字做成标注（原文自动高亮）">标注选中</button>
          <button type="button" class="primary" id="ftAAsk" title="带着原文与选中段落向 AI 提问">✦ 问 AI</button>
          <button type="button" id="ftATrans" title="把选中的英文段落翻译成中文（选中的是中文则译为英文）">翻译</button>
        </div>
        <div class="ft-assist-stat" id="ftAStat" hidden></div>
        <div class="ft-assist-box" id="ftANoteBox" hidden>
          <div class="q" id="ftANoteQuote"></div>
          <textarea id="ftANoteText" rows="2" placeholder="写下理解、疑问或与课题的关联…"></textarea>
          <div class="acts"><button type="button" id="ftANoteCancel">取消</button><button type="button" class="ok" id="ftANoteSave">保存标注</button></div>
        </div>
        <div class="ft-assist-box" id="ftAAskBox" hidden>
          <textarea id="ftAAskText" rows="2" placeholder="基于当前原文提问（Ctrl+Enter 发送）"></textarea>
          <div class="acts"><button type="button" id="ftAAskCancel">取消</button><button type="button" class="ok" id="ftAAskSend">发送</button></div>
          <div class="ans" id="ftAAns" hidden></div>
        </div>
        <div class="ft-assist-box" id="ftATransBox" hidden>
          <div class="ft-trans-bar">
            <label for="ftATransEngine">翻译引擎</label>
            <select id="ftATransEngine" title="选择翻译方式：微软翻译 / CNKI / MyMemory 无需配置 AI 也能用；AI 模型可结合上下文，需要先配置模型">
              <option value="microsoft">微软翻译（默认，无需 AI）</option>
              <option value="cnki">CNKI 学术翻译</option>
              <option value="mymemory">MyMemory</option>
              <option value="ai">AI 模型（需配置）</option>
            </select>
          </div>
          <div class="q" id="ftATransQuote"></div>
          <div class="ans" id="ftATransAns"></div>
          <div class="acts"><button type="button" id="ftATransCopy">复制译文</button><button type="button" id="ftATransClose">关闭</button></div>
        </div>
      </div>
      <div class="ft-notes-head"><span>我的标注</span><span id="ftNoteCount">0</span></div>
      <div class="ft-notes-sub">上方「阅读助手」标注的文字会原文高亮并实时列在这里；点某条可定位到原文高亮处</div>
      <div id="ftNoteList"></div>
    </aside>
  </div>
  <div class="ft-compose" id="ftCompose" hidden>
    <b>标注笔记</b><span id="ftComposeQuote" class="ft-empty"></span>
    <textarea id="ftComposeNote" placeholder="写下你的理解、疑问或与课题的关联…"></textarea>
    <div class="acts"><button type="button" id="ftComposeCancel">取消</button><button type="button" id="ftComposeDel">删除</button><button type="button" class="ok" id="ftComposeSave">保存标注</button></div>
  </div>
</section>
<button type="button" class="totop" id="totop" title="返回顶部" aria-label="返回顶部">↑ <span>顶部</span></button>
<aside class="ai" id="aiPanel" hidden aria-label="AI 助手">
  <div class="ai-head">
    <div class="ai-tabs" id="aiTabs" role="tablist" aria-label="AI 助手功能">
      <button type="button" role="tab" data-aitab="chat" class="on" aria-selected="true">问文献</button>
      <button type="button" role="tab" data-aitab="topic" aria-selected="false">课题助手</button>
    </div>
    <button type="button" class="ai-ico" id="aiSetBtn" title="AI 模型设置" aria-label="AI 模型设置">⚙</button>
    <button type="button" class="ai-ico" id="aiCloseBtn" title="关闭 (Esc)" aria-label="关闭 AI 助手">✕</button>
  </div>
  <div class="ai-pane" id="aiChatPane">
    <div class="ai-scope" id="aiScope" role="tablist" aria-label="提问范围">
      <button type="button" role="tab" data-scope="library" class="on" aria-selected="true">问全库</button>
      <button type="button" role="tab" data-scope="reader" aria-selected="false">问当前文献</button>
    </div>
    <div class="ai-ctx" id="aiCtx"></div>
    <div class="ai-log" id="aiLog">
      <div class="ai-empty" id="aiEmpty">
        <b>可以这样问（回答会标注 [PMID:编号] 出处，点出处可打开对应文献）</b>
        {ask_chips}
      </div>
    </div>
    <label class="ai-deep-row" title="深度回答：启用 qwen3 思考、读取更多文献摘要，通常需 1–3 分钟"><input type="checkbox" id="aiDeep"> 深度回答（更细推理 · 更多证据 · 更慢）</label>
    <form class="ai-form" id="aiForm" autocomplete="off">
      <textarea id="aiInput" rows="2" placeholder="输入问题，Ctrl+Enter 发送" maxlength="2000" aria-label="向 AI 提问"></textarea>
      <button type="submit" class="ai-send" id="aiSend">发送</button>
    </form>
    <div class="ai-note">回答由所配置的 AI 模型生成，可能出错；关键数字与结论请点引用回原文核对。范围「问当前文献」只依据详情页正在看的这一篇；「问全库」自动从文献库中选最相关的 8 篇作依据；勾选「深度回答」时会参考更多文献并做更细致的推理，回答更细但更慢。</div>
  </div>
  <div class="ai-pane" id="aiTopicPane" hidden>
    <div class="tp-view" id="tpListView">
    <div class="ai-topic-intro">新增课题有两种方式：点「＋ 新增课题」手动填写（不需要 AI 模型，填好显示名称、关注点与主要内容（关键词，中文或英文均可，中文会自动转成英文），再点选文献类型等选项，系统会自动生成检索式，保存即可）；或在下方描述课题想法，由 AI 整理成完整方案（需先配置 AI 模型）。保存后可先点「搜索预览」确认能搜到文献（可选，不影响保存）。「已有课题」里点「编辑」可修改或删除，也可切换主课题，每次改动前都会自动备份原有设置。</div>
    <div class="ai-cloud" id="aiCloud" hidden></div>
    <div class="ai-run" id="aiRun">
      <div class="ai-run-head"><b>立即刷新简报</b><span class="ai-mini" id="aiRunState">读取状态中…</span></div>
      <div class="ai-run-row">
        <select id="aiRunTopic" class="ai-run-topic" aria-label="收集文献的课题范围" title="选择本次要收集文献的课题（默认全部课题）">{run_topic_opts}</select>
        <button type="button" class="ai-primary" id="aiRunBtn">立即收集文献并刷新简报</button>
        <button type="button" class="ai-mini-btn ai-run-cancel" id="aiRunCancel" hidden>中止收集</button>
        <button type="button" class="ai-mini-btn" id="aiReloadBtn" hidden>载入最新简报</button>
      </div>
      <div class="ai-run-hint" id="aiRunHint">按当前课题设置收集文献 → 生成摘要 → 更新简报（会先自动备份数据，通常需几分钟，期间可继续阅读）。可在左侧选择只收集某个课题。</div>
    </div>
    <div class="ai-topics" id="aiTopics">
      <div class="ai-topics-head"><b>已有课题</b><span class="ai-mini" id="aiTopicsHint">读取中…</span><button type="button" class="ai-mini-btn" id="aiTopicsReload" title="重新读取课题列表">⟳ 刷新</button></div>
      <div class="ai-topic-list" id="aiTopicList"></div>
    </div>
    <div class="ai-list-notice" id="tpListNotice" hidden></div>
    <div class="ai-new-row">
      <button type="button" class="ai-primary" id="aiNewTopic" title="手动新增课题（不需要 AI 模型）">＋ 新增课题</button>
      <span class="ai-mini">手动填写课题信息即可保存，不需要 AI 模型；保存后点上方「立即收集文献并刷新简报」就会生成对应的新栏目。</span>
    </div>
    <label class="ai-lab" for="aiIdea">或者：描述课题想法，由 AI 生成方案</label>
    <textarea id="aiIdea" rows="6" placeholder="{idea_placeholder}"></textarea>
    <div class="ai-row">
      <button type="button" class="ai-primary" id="aiPropose">生成课题方案</button>
      <span class="ai-mini" id="aiTopicStatus"></span>
    </div>
    <div id="aiProposeHint" hidden></div>
    <div class="ai-note">保存、修改、删除或切换主课题后，本次简报不会自动重算；点上方「立即收集文献并刷新简报」即可按所选课题重新收集并生成新一期（之后每周的自动更新也会使用最新课题设置）。主课题决定简报重点与收集顺序，可随时点「设为主课题」切换；所有课题都可以删除，但至少保留一个。未配置 AI 模型时，仍可手动新增/编辑课题，并按所选课题收集文献、生成简报栏目。</div>
    </div>
    <div class="tp-view" id="tpEditView" hidden>
    <div class="tp-sub-head">
      <button type="button" class="ai-mini-btn" id="tpBackBtn">← 返回课题列表</button>
      <b id="tpEditTitle">编辑课题</b>
      <span class="ai-mini" id="tpFormStatus"></span>
    </div>
    <div class="ai-proposal" id="aiProposal" hidden>
      <div class="ai-edit-banner" id="tpEditBanner" hidden></div>
      <div class="tp-trans-row">
        <span>中英转换引擎</span>
        <select id="tpTransEngine" title="在课题表单里把中文转成英文（或把英文转成中文）时使用的翻译方式；默认微软翻译，无需配置 AI 即可用">
          <option value="microsoft">微软翻译（默认，无需 AI）</option>
          <option value="ai">AI 模型</option>
          <option value="cnki">CNKI 学术翻译</option>
          <option value="mymemory">MyMemory</option>
        </select>
        <span id="tpTransMsg" class="tp-trans-msg"></span>
      </div>
      <div class="ai-field"><div class="tp-label-row"><label for="tpLabel">显示名称（显示在简报与章节标题上，4–10 字）</label><button type="button" class="tp-mini-btn" data-tp-trans="label" title="显示名称在中文与英文之间转换（中文 ↔ 英文）">中英转换</button></div><input id="tpLabel" type="text" maxlength="24"></div>
      <div class="ai-field"><div class="tp-label-row"><label for="tpName">课题代号（英文，用于区分不同课题）</label><button type="button" class="tp-mini-btn" data-tp-trans="name" title="填了中文时可自动转成英文小写课题代号">转英文代号</button></div><input id="tpName" type="text" maxlength="40" placeholder="英文小写字母、数字或下划线，例如 glioma_aging"></div>
      <div class="ai-field"><div class="tp-label-row"><label for="tpFocus">关注点（用于 AI 判断文献相关性与打分）</label><button type="button" class="tp-mini-btn" data-tp-trans="focus" title="关注点在中文与英文之间转换（中文 ↔ 英文）">中英转换</button></div><textarea id="tpFocus" rows="3" maxlength="500"></textarea></div>
      <div class="ai-field"><div class="tp-label-row"><label for="tpKeywords">主要内容（必填：关键词，中文或英文均可，多个词用逗号分隔）</label><button type="button" class="tp-mini-btn" data-tp-trans="keywords" title="把中文关键词转成英文（已写的英文保持不变）">中译英</button></div>
        <textarea id="tpKeywords" rows="2" maxlength="600" placeholder="填写该方向的关键词，例如：关键词1, 关键词2（中文或英文均可；同义词或不同写法一起写上、用逗号分隔，任一出现即可搜到）"></textarea>
        <div class="ai-field-hint">写研究的核心主题；填中文也可以：离开输入框会自动转成英文关键词，也可点「中译英」；已写的英文原样保留。</div>
      </div>
      <div class="ai-field"><div class="tp-label-row"><label for="tpExtra">限定词（可选：进一步缩小范围，中文或英文均可，多个同义词用逗号分隔）</label><button type="button" class="tp-mini-btn" data-tp-trans="extra" title="把中文限定词转成英文（已写的英文保持不变）">中译英</button></div>
        <textarea id="tpExtra" rows="2" maxlength="600" placeholder="可选：进一步缩小范围的词，例如：限定词1, 限定词2（中文或英文均可，同义词用逗号分隔）"></textarea>
      </div>
      <div class="ai-grid2">
        <div class="ai-field"><label for="tpDocType">文献类型</label>
          <select id="tpDocType">
            <option value="any">全部类型</option>
            <option value="review">只看综述 / Meta 分析</option>
            <option value="article">只看原创研究（排除综述等）</option>
            <option value="clinical">只看临床试验</option>
            <option value="rct">只看随机对照试验</option>
          </select>
        </div>
        <div class="ai-field"><label for="tpMeshSel">检索方式</label>
          <select id="tpMeshSel">
            <option value="1">关键词 + MeSH 主题词（推荐，查得更全）</option>
            <option value="0">只用关键词（更精准）</option>
          </select>
        </div>
      </div>
      <div class="ai-opts">
        <label><input type="checkbox" id="tpEnglish" checked> 只看英文文献</label>
        <label><input type="checkbox" id="tpExcludeMisc" checked> 排除社论、评论、来信、撤稿</label>
        <label><input type="checkbox" id="tpFree"> 只看可免费获取全文</label>
      </div>
      <div id="tpBuiltHint"></div>
      <details class="ai-adv">
        <summary>高级：查看或直接修改检索式（一般不用动）</summary>
        <textarea id="tpQuery" rows="4" maxlength="4000"></textarea>
        <div class="ai-mini">修改上面的关键词或选项会自动重新生成这里的检索式；如果直接改这里，保存时以这里为准。</div>
      </details>
      <div class="ai-grid2">
        <div class="ai-field"><label for="tpDays">回看天数（7–60，搜最近多少天发表的文献）</label><input id="tpDays" type="number" min="7" max="60"></div>
        <div class="ai-field"><label for="tpMax">每次最多收集条数（5–80）</label><input id="tpMax" type="number" min="5" max="80"></div>
      </div>
      <div class="ai-field"><label for="tpTag">章节短标签（2–8 字）</label><input id="tpTag" type="text" maxlength="20"></div>
      <div class="ai-field"><label for="tpNote">章节导语（显示在报告章节标题下）</label><textarea id="tpNote" rows="2" maxlength="200"></textarea></div>
      <div class="ai-rationale" id="tpRationale"></div>
      <div class="ai-row">
        <button type="button" class="ai-primary" id="aiTest">搜索预览</button>
        <button type="button" class="ai-ok" id="aiSave" disabled>保存课题</button>
        <span class="ai-mini" id="aiSaveHint">填写必填项后即可保存；「搜索预览」可先确认能搜到文献（可选）</span>
      </div>
      <div class="ai-testresult" id="aiTestRes" hidden></div>
    </div>
    <div class="ai-note">填好必填项（显示名称、课题代号、关注点、主要内容（关键词，中文或英文均可，中文会自动转成英文））后即可点「保存」：文献类型、检索方式等选项会自动转换成 PubMed 检索式，不需要自己写检索式（想核对或微调可展开「高级」）。「搜索预览」只用于提前确认能否搜到文献，不是保存的前提。保存成功会自动回到课题列表；点「返回课题列表」则放弃本次修改。</div>
    </div>
  </div>
</aside>
<div class="ai-set" id="aiSetDlg" hidden role="dialog" aria-modal="true" aria-label="AI 模型设置">
  <div class="ai-set-card">
    <div class="ai-set-head"><b>AI 模型设置</b><button type="button" class="ai-ico" id="aiSetClose" aria-label="关闭设置">✕</button></div>
    <div id="setOpenai">
      <label>接口地址（Base URL）<input id="setBaseUrl" type="text" placeholder="https://api.deepseek.com/v1"></label>
      <label>API Key<input id="setKey" type="password" placeholder="留空则沿用已保存的 Key" autocomplete="new-password"></label>
      <label>模型名<input id="setModel" type="text" placeholder="deepseek-chat"></label>
    </div>
    <div class="ai-grid2">
      <label>温度（0–1.5）<input id="setTemp" type="number" min="0" max="1.5" step="0.1"></label>
      <label>上下文长度（tokens）<input id="setCtx" type="number" min="2048" max="32768" step="1024"></label>
    </div>
    <div class="ai-set-actions">
      <button type="button" id="aiTestConn">测试连接</button>
      <button type="button" class="ai-primary" id="aiSaveSet">保存</button>
    </div>
    <div class="ai-set-msg" id="aiSetMsg"></div>
    <div class="ai-note">设置只保存在本机，不会上传到网络；API Key 保存后不再显示。不配置 AI 接口也能正常使用文献收集、简报、标注与翻译（默认微软翻译）；需要 AI 摘要、问答与课题方案时再填写在线模型（OpenAI 兼容接口），可填好后先点「测试连接」确认接口可用。</div>
  </div>
</div>
{CONSOLE_HTML}
<div class="toast" id="toast" role="status" aria-live="polite"></div>
</div>
<script>{JS}</script>
<script>{CONSOLE_JS}</script>
</body>
</html>
"""
    out = BASE / delivery.get("digest_dir", "reports") / f"digest_{d}.html"
    out.write_text(doc, encoding="utf-8")
    try:
        os.utime(out, (build_ts, build_ts))  # 让服务端 /api/status 的 ver（文件 mtime）等于页面内嵌版本
    except OSError:
        pass
    print(f"[html] {out}")
    try:
        import generate_reader
        generate_reader.main()
    except Exception as e:
        print(f"[read] 轻量阅读页生成失败：{e}")


def _jmeta(iff, jq, cz, top):
    if not iff:
        return "期刊指标未收录"
    s = f"IF {iff:g} · JCR {jq or '?'} · 中科院{cz or '?'}区"
    if top == "是":
        s += " · Top"
    return s


if __name__ == "__main__":
    main()
