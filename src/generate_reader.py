# -*- coding: utf-8 -*-
"""生成独立的轻量全文阅读页 reports/read.html。

它不加载整份简报，只包含正文阅读、排版控制、标注与 AI 提问；
接口与令牌复用手机访问服务（serve_digest.py）。
"""
from pathlib import Path

try:  # 数据根：优先跟随 common.BASE（分发版可切换数据目录）
    from common import BASE
except Exception:  # noqa: BLE001
    BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "reports" / "read.html"

HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>拾微 · 全文阅读</title>
<style>
:root{
  --bg:#f6f7f9; --card:#fff; --ink:#17202a; --ink-2:#4a5563; --ink-3:#8a95a3;
  --line:#e3e7ec; --line-2:#eef1f4; --accent:#1f8a7a; --accent-ink:#136156; --accent-bg:#e8f5f2;
  --shadow:0 8px 24px rgba(15,23,32,.06); --radius:14px;
}
@media (prefers-color-scheme:dark){
  :root{--bg:#11161c;--card:#1a222b;--ink:#e8edf2;--ink-2:#b6c0cb;--ink-3:#8492a1;
    --line:#2c3743;--line-2:#232d38;--accent:#3fb9a5;--accent-ink:#8ee0d2;--accent-bg:#17332f;
    --shadow:0 8px 24px rgba(0,0,0,.25)}
}
*{box-sizing:border-box}
html,body{min-height:100%;margin:0}
body{background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
  overflow:auto;-webkit-text-size-adjust:100%}
button,textarea{font-family:inherit}
button{cursor:pointer}
.rh{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 16px;background:var(--card);
  border-bottom:1px solid var(--line);position:sticky;top:0;z-index:10;box-shadow:0 2px 12px rgba(15,23,32,.04)}
.rh-back,.rh button{height:32px;padding:0 12px;border-radius:9px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12.5px;transition:border-color .15s,color .15s,background .15s}
.rh button:hover,.rh-back:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.rh-title{flex:1 1 240px;min-width:0;display:flex;flex-direction:column;gap:1px}
.rh-title b{font-size:15px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rh-title span{font-size:11px;color:var(--ink-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rstatus{margin:10px 18px 0;padding:8px 12px;border:1px solid var(--line-2);border-radius:10px;background:var(--accent-bg);
  color:var(--ink-2);font-size:12px;flex:0 0 auto}
.rstatus[hidden]{display:none}
.rtools{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:8px 18px 0;padding:6px 8px;border:1px solid var(--line-2);
  border-radius:10px;background:var(--card);position:sticky;top:var(--head-h,56px);z-index:9}
.rtools-label{font-size:11px;color:var(--ink-3);margin-right:4px;letter-spacing:.06em}
.rtools button{height:28px;padding:0 10px;border-radius:999px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12px;line-height:1;white-space:nowrap}
.rtools button:hover{border-color:var(--accent);color:var(--accent-ink)}
.rtools button.on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink)}
.rprogress{height:3px;background:var(--line-2);flex:0 0 auto;overflow:hidden}
.rprogress span{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--accent),#5cc8b8);transition:width .12s}
.rmain{display:grid;grid-template-columns:minmax(0,1fr) 320px;align-items:start}
body.notes-off .rmain{grid-template-columns:1fr}
body.notes-off .rnotes{display:none}
.rtext{margin:10px 18px 40px;padding:30px clamp(20px,5vw,54px) 70px;white-space:pre-wrap;word-break:break-word;
  font-size:15px;line-height:1.85;color:var(--ink);outline:none;border-radius:var(--radius);
  background:linear-gradient(180deg,color-mix(in srgb,var(--card) 96%,var(--accent-bg)),var(--card) 62%);
  box-shadow:inset 0 0 0 1px var(--line-2),var(--shadow)}
.rtext::selection{background:var(--accent);color:#fff}
.rmark{background:#fff0a8;color:inherit;border-bottom:2px solid #e0a500;border-radius:3px;cursor:pointer;padding:0 1px}
.rnotes{border-left:1px solid var(--line);background:var(--card);overflow-y:auto;padding:16px 14px 24px;display:flex;
  flex-direction:column;gap:10px;position:sticky;top:calc(var(--head-h,56px) + 58px);max-height:calc(100vh - var(--head-h,56px) - 70px)}
.rnotes-head{font-size:13px;font-weight:650;color:var(--ink-2);display:flex;justify-content:space-between;align-items:center;
  padding:0 2px 8px;border-bottom:1px dashed var(--line)}
.rnotes-head span:last-child{background:var(--accent-bg);color:var(--accent-ink);border-radius:999px;padding:2px 8px;font-size:11px}
.rnote{border:1px solid var(--line);border-radius:10px;padding:10px 11px;font-size:12.5px;line-height:1.6;color:var(--ink-2);
  cursor:pointer;background:var(--bg);transition:border-color .15s,box-shadow .15s}
.rnote:hover{border-color:var(--accent);box-shadow:0 4px 14px rgba(15,23,32,.06)}
.rnote .q{display:block;color:var(--ink);font-weight:600;margin-bottom:5px;font-style:italic;
  border-left:2px solid var(--accent);padding-left:8px}
.rnote .m{display:flex;justify-content:flex-end;gap:8px;margin-top:6px}
.rnote .m button{border:none;background:transparent;color:var(--accent-ink);font-size:11.5px;padding:0}
.empty{font-size:12.5px;color:var(--ink-3);line-height:1.7}
.rselbar{position:fixed;z-index:5;display:flex;gap:6px;background:var(--ink);color:var(--bg);border-radius:999px;
  padding:5px 8px;box-shadow:0 8px 24px rgba(0,0,0,.25)}
.rselbar[hidden]{display:none}
.rselbar button{border:none;background:transparent;color:inherit;font-size:12px;font-weight:650;padding:2px 6px}
.rcompose{position:fixed;z-index:6;right:336px;bottom:18px;width:min(420px,calc(100vw - 360px));background:var(--card);
  border:1px solid var(--line);border-radius:14px;box-shadow:0 16px 40px rgba(0,0,0,.24);padding:12px;
  display:flex;flex-direction:column;gap:8px}
.rcompose[hidden]{display:none}
.rcompose textarea{width:100%;min-height:72px;resize:vertical;border:1px solid var(--line);border-radius:9px;
  background:var(--bg);color:var(--ink);font-size:13px;line-height:1.5;padding:8px 10px;outline:none}
.rcompose .acts{display:flex;justify-content:flex-end;gap:8px}
.rcompose button{height:32px;padding:0 12px;border-radius:9px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12.5px}
.rcompose .ok{border-color:var(--accent);background:var(--accent);color:#fff}
.rchat{position:fixed;z-index:8;right:0;top:0;bottom:0;width:min(420px,100vw);background:var(--card);
  border-left:1px solid var(--line);box-shadow:-12px 0 40px rgba(15,23,32,.18);display:flex;flex-direction:column}
.rchat[hidden]{display:none}
.rchat-head{display:flex;align-items:center;justify-content:space-between;padding:12px 14px;border-bottom:1px solid var(--line)}
.rchat-head button{border:1px solid var(--line);background:var(--card);color:var(--ink-2);border-radius:8px;height:30px;padding:0 10px}
.rchat-log{flex:1;min-height:0;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px}
.rmsg{max-width:96%;padding:9px 12px;border-radius:13px;font-size:13px;line-height:1.7;white-space:pre-wrap;word-break:break-word}
.rmsg.u{align-self:flex-end;background:var(--accent);color:#fff}
.rmsg.a{align-self:flex-start;background:var(--bg);border:1px solid var(--line)}
.rchat-form{display:flex;gap:8px;padding:12px;border-top:1px solid var(--line)}
.rchat-form textarea{flex:1;min-width:0;resize:none;height:56px;border:1px solid var(--line);border-radius:10px;
  background:var(--bg);color:var(--ink);padding:8px 10px;font-size:13px;outline:none}
.rchat-form button{width:64px;border:1px solid var(--accent);border-radius:10px;background:var(--accent);color:#fff;font-weight:650}
.toast{position:fixed;left:50%;bottom:24px;transform:translate(-50%,12px);background:var(--ink);color:var(--bg);
  padding:9px 16px;border-radius:999px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .2s,transform .2s;z-index:20}
.toast.show{opacity:1;transform:translate(-50%,0)}
@media screen and (max-width:999px){
  .rmain{display:block}
  .rnotes{display:none;position:fixed;right:0;top:0;bottom:0;width:min(360px,100vw);z-index:11;
    border-left:1px solid var(--line);max-height:none;box-shadow:-12px 0 40px rgba(15,23,32,.18)}
  body.show-notes .rnotes{display:flex}
  .rcompose{right:12px;bottom:12px;width:calc(100vw - 24px)}
  .rtext{margin:10px 12px 12px}
}
@media print{.rh,.rtools,.rprogress,.rnotes,.rselbar,.rcompose,.rchat,.toast{display:none!important}
  body{overflow:visible}.rmain{display:block}.rtext{margin:0;box-shadow:none;background:#fff}}
</style>
</head>
<body>
<header class="rh">
  <button type="button" class="rh-back" id="back">← 返回简报</button>
  <div class="rh-title"><b id="title">全文阅读</b><span id="meta">拾微 · 轻量阅读页</span></div>
  <button type="button" id="refresh">刷新正文</button>
  <button type="button" id="ask">✦ 问这段</button>
  <button type="button" id="zot">纳入 Zotero</button>
  <button type="button" id="source">原文网页 ↗</button>
</header>
<div class="rstatus" id="status" hidden></div>
<div class="rtools" id="tools" role="toolbar" aria-label="阅读排版设置">
  <span class="rtools-label">排版</span>
  <button type="button" data-typo="fs-">A−</button>
  <button type="button" data-typo="fs+">A＋</button>
  <button type="button" data-typo="lh" id="typoLh">行距 标准</button>
  <button type="button" data-typo="font" id="typoFont">字体 衬线</button>
  <button type="button" data-typo="width" id="typoWidth">版宽 标准</button>
  <button type="button" data-typo="reset">恢复默认</button>
  <button type="button" data-typo="notes" id="notesBtn">隐藏标注栏</button>
</div>
<div class="rprogress"><span id="progressBar"></span></div>
<main class="rmain">
  <div class="rtext" id="text" tabindex="0" aria-label="原文正文"></div>
  <aside class="rnotes" id="notes">
    <div class="rnotes-head"><span>我的标注</span><span id="noteCount">0</span></div>
    <div id="noteList"></div>
  </aside>
</main>
<div class="rselbar" id="selbar" hidden><button type="button" id="annotate">✎ 标注</button><button type="button" id="selAsk">✦ 问 AI</button></div>
<div class="rcompose" id="compose" hidden>
  <b style="font-size:12.5px;color:var(--ink-2)">标注笔记</b>
  <span class="empty" id="composeQuote"></span>
  <textarea id="composeNote" placeholder="写下你的理解、疑问或与课题的关联…"></textarea>
  <div class="acts"><button type="button" id="composeCancel">取消</button><button type="button" id="composeDel">删除</button><button type="button" class="ok" id="composeSave">保存标注</button></div>
</div>
<section class="rchat" id="chat" hidden>
  <div class="rchat-head"><b>带着原文提问</b><button type="button" id="chatClose">✕ 关闭</button></div>
  <div class="rchat-log" id="chatLog"></div>
  <form class="rchat-form" id="chatForm"><textarea id="chatInput" placeholder="输入问题，Ctrl+Enter 发送"></textarea><button type="submit">发送</button></form>
</section>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script>
(function(){
'use strict';
var $ = function(s){return document.querySelector(s)};
var SYNC_DEFAULT = 'http://127.0.0.1:8766';
var params = new URL(location.href).searchParams;
var pmid = (params.get('pmid') || '').trim();
var back = params.get('back') || '';
var base = (params.get('sync') || localStorage.getItem('litassistant.syncUrl.v1') || SYNC_DEFAULT).replace(/\/+$/,'');
var token = localStorage.getItem('litassistant.token.v1') || '';
var state = { text:'', url:'', notes:[], sel:null, busy:false };
var textEl = $('#text'), statusEl = $('#status'), chatLog = $('#chatLog');

function esc(v){return String(v==null?'':v).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function toast(msg){var t=$('#toast');t.textContent=msg;t.classList.add('show');clearTimeout(toast._t);toast._t=setTimeout(function(){t.classList.remove('show')},2600)}
function status(msg,warn){statusEl.hidden=!msg;statusEl.textContent=msg||'';statusEl.style.color=warn?'#c0392b':''}
function ensureAuth(){
  if(location.protocol!=='file:') return Promise.resolve();
  return fetch(base+'/api/token',{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(d){
    if(d&&d.ok&&d.token){token=d.token;try{localStorage.setItem('litassistant.token.v1',token)}catch(e){}}
  }).catch(function(){});
}
function api(url,opts){
  opts=opts||{};opts.headers=opts.headers||{};
  if(token)opts.headers['X-Lit-Token']=token;
  if(typeof opts.body==='string')opts.headers['Content-Type']='application/json';
  return fetch(url,opts);
}
function renderNotes(){
  var list=$('#noteList');if(!list)return;
  var live=state.notes.filter(function(n){return !n.deleted});
  $('#noteCount').textContent=live.length;
  if(!live.length){list.innerHTML='<div class="empty">选中正文中的任意文字即可标注；标注会同步到电脑与手机，并可作为 AI 提问的依据。</div>';return}
  list.innerHTML=live.map(function(n){
    return '<div class="rnote" data-note="'+esc(n.id)+'"><span class="q">'+esc(n.quote||'')+'</span>'+
      (n.note?esc(n.note):'（无备注）')+'<span class="m"><button type="button" data-act="edit">编辑</button>'+
      '<button type="button" data-act="del">删除</button></span></div>'
  }).join('');
}
function renderText(){
  var marks=state.notes.filter(function(n){return !n.deleted&&n.end>n.start}).sort(function(a,b){return (a.start||0)-(b.start||0)});
  var html='',pos=0;
  marks.forEach(function(n){
    if(n.start<pos||n.end>state.text.length)return;
    html+=esc(state.text.slice(pos,n.start));
    html+='<mark class="rmark" data-note="'+esc(n.id)+'">'+esc(state.text.slice(n.start,n.end))+'</mark>';
    pos=n.end;
  });
  html+=esc(state.text.slice(pos));
  textEl.innerHTML=html;
  updateProgress();
}
function loadNotes(){
  return api(base+'/api/reading?pmid='+encodeURIComponent(pmid),{cache:'no-store'})
    .then(function(r){return r.ok?r.json():null})
    .then(function(d){if(d&&d.ok){state.notes=d.notes||[];renderText();renderNotes()}})
    .catch(function(){});
}
function loadFull(refresh){
  status('正在抓取原文页面并提取正文…'+(refresh?'（强制刷新）':''));
  return api(base+'/api/fulltext?pmid='+encodeURIComponent(pmid)+(refresh?'&refresh=1':''),{cache:'no-store'})
    .then(function(r){return r.ok?r.json():null})
    .then(function(d){
      if(!d||!d.ok){state.text='';textEl.textContent='';$('#source').href='#';status((d&&d.error)||'无法提取正文',true);return}
      state.text=d.text||'';state.url=d.url||'';
      $('#title').textContent=d.article_title||d.title||('PMID '+pmid);
      $('#meta').textContent=[d.journal,d.source||d.host,d.partial?'仅摘要/预览':''].filter(Boolean).join(' · ');
      $('#source').href=d.url||'#';
      status(d.partial?'只提取到摘要或预览（可能受付费墙限制）；仍可标注，也可点「原文网页 ↗」看原文。':'正文已就绪：选中文字即可标注，或点「✦ 问这段」带着原文提问。',!!d.partial);
      renderText();renderNotes();
    }).catch(function(e){status('抓取失败：'+e,true)});
}
function offset(root,node,off){
  var w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),n,total=0;
  while((n=w.nextNode())){if(n===node)return total+off;total+=n.nodeValue.length}
  return total;
}
function onSelect(){
  if(!state.text)return;
  var s=window.getSelection();if(!s||s.isCollapsed||!s.rangeCount)return;
  var r=s.getRangeAt(0);if(!textEl.contains(r.commonAncestorContainer))return;
  var a,b;
  try{a=offset(textEl,r.startContainer,r.startOffset);b=offset(textEl,r.endContainer,r.endOffset)}catch(e){return}
  if(b<=a)return;
  state.sel={start:a,end:b,quote:state.text.slice(a,b)};
  var rect=r.getBoundingClientRect(),bar=$('#selbar');
  bar.hidden=false;
  bar.style.left=Math.max(8,rect.left)+'px';
  bar.style.top=Math.max(8,rect.top-42)+'px';
}
function compose(n,editing){
  var box=$('#compose');box.hidden=false;box.dataset.mode=editing?'edit':'new';
  if(editing)box.dataset.id=n.id;
  $('#composeQuote').textContent=(n.quote||'').slice(0,240);
  $('#composeNote').value=n.note||'';
}
function saveNote(del){
  var box=$('#compose'),editing=box.dataset.mode==='edit';
  var id=editing?box.dataset.id:('n'+Date.now()+Math.random().toString(36).slice(2,6));
  var old=state.notes.filter(function(x){return x.id===id})[0]||{};
  var note={id:id,pmid:pmid,ts:Date.now(),start:editing?(old.start||0):(state.sel?state.sel.start:0),
    end:editing?(old.end||0):(state.sel?state.sel.end:0),quote:editing?(old.quote||''):(state.sel?state.sel.quote:''),
    note:$('#composeNote').value.trim(),deleted:!!del};
  if(!note.quote&&!del){toast('请先选中一段正文');return}
  state.notes=state.notes.filter(function(x){return x.id!==id});state.notes.push(note);
  box.hidden=true;state.sel=null;$('#selbar').hidden=true;
  renderText();renderNotes();
  api(base+'/api/reading',{method:'POST',body:JSON.stringify({notes:[note]})}).catch(function(){});
  toast(del?'标注已删除':'标注已保存并同步');
}
function segment(){
  var q=state.sel?state.sel.quote:'';
  var idx=q?state.text.indexOf(q.slice(0,80)):-1;
  return idx>=0?state.text.slice(Math.max(0,idx-6000),Math.min(state.text.length,idx+6000)):state.text.slice(0,12000);
}
function addMsg(role,text){
  var d=document.createElement('div');d.className='rmsg '+role;d.textContent=text;
  chatLog.appendChild(d);chatLog.scrollTop=chatLog.scrollHeight;return d;
}
function openAsk(){
  $('#chat').hidden=false;
  $('#chatInput').focus();
}
function stream(body,el){
  var reader=body.getReader(),dec=new TextDecoder(),buf='',full='';
  function pump(){
    return reader.read().then(function(res){
      if(res.done)return full;
      buf+=dec.decode(res.value,{stream:true});
      var parts=buf.split('\n\n');buf=parts.pop();
      parts.forEach(function(part){
        var line=part.split('\n').filter(function(x){return x.indexOf('data:')===0})[0];
        if(!line)return;
        try{
          var o=JSON.parse(line.slice(5).trim());
          if(o.type==='delta'){full+=o.text||'';el.textContent=full;chatLog.scrollTop=chatLog.scrollHeight}
          else if(o.type==='error'){full+='\n错误：'+o.error;el.textContent=full}
        }catch(e){}
      });
      return pump();
    });
  }
  return pump();
}
function send(){
  var question=$('#chatInput').value.trim();
  if(!question||state.busy)return;
  state.busy=true;$('#chatInput').value='';
  addMsg('u',question);
  var el=addMsg('a','正在思考…');
  api(base+'/api/ai/chat',{method:'POST',body:JSON.stringify({mode:'reader',pmid:pmid,question:question,history:[],
    fulltext:segment(),notes:state.notes.slice(0,30)})})
    .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.body?stream(r.body,el):r.text().then(function(t){el.textContent=t;return t})})
    .catch(function(e){el.textContent='请求失败：'+e.message})
    .then(function(){state.busy=false;chatLog.scrollTop=chatLog.scrollHeight});
}
function toggleNotes(){
  var mobile=window.innerWidth<=999;
  document.body.classList.toggle(mobile?'show-notes':'notes-off');
  syncNotesBtn();
}
function syncNotesBtn(){
  var b=document.getElementById('notesBtn');if(!b)return;
  var hidden=window.innerWidth<=999?!document.body.classList.contains('show-notes'):document.body.classList.contains('notes-off');
  b.textContent=hidden?'显示标注栏':'隐藏标注栏';
}
function pushZot(){
  api(base+'/api/zotero/push',{method:'POST',body:JSON.stringify({pmids:[pmid]})})
    .then(function(r){return r.json?r.json():null})
    .then(function(d){toast(d&&d.ok?'已推送到 Zotero':'推送失败：'+((d&&d.error)||'未知错误'))})
    .catch(function(e){toast('推送失败：'+e.message)});
}
/* 排版设置（与主简报共用 localStorage） */
var KEY='litassistant.reading.v1',typo={fs:15,lh:1.85,font:'serif',width:'normal'};
try{var d=JSON.parse(localStorage.getItem(KEY)||'null');if(d){
  if(d.fs>=13&&d.fs<=22)typo.fs=d.fs;
  if([1.6,1.85,2.1].indexOf(d.lh)>=0)typo.lh=d.lh;
  if(d.font==='serif'||d.font==='sans')typo.font=d.font;
  if(d.width==='normal'||d.width==='wide')typo.width=d.width;
}}catch(e){}
function applyTypo(){
  textEl.style.fontSize=typo.fs+'px';textEl.style.lineHeight=String(typo.lh);
  textEl.style.fontFamily=typo.font==='serif'?'Georgia,"Songti SC","Noto Serif SC",serif':'system-ui,-apple-system,"Microsoft YaHei",sans-serif';
  textEl.style.maxWidth=typo.width==='wide'?'980px':'760px';textEl.style.margin='0 auto';
  var a=$('#typoLh'),b=$('#typoFont'),c=$('#typoWidth');
  a.textContent='行距 '+({1.6:'紧凑',1.85:'标准',2.1:'宽松'}[typo.lh]||'标准');a.classList.toggle('on',typo.lh!==1.85);
  b.textContent='字体 '+(typo.font==='serif'?'衬线':'无衬线');b.classList.toggle('on',typo.font!=='serif');
  c.textContent='版宽 '+(typo.width==='wide'?'宽':'标准');c.classList.toggle('on',typo.width!=='normal');
  try{localStorage.setItem(KEY,JSON.stringify(typo))}catch(e){}
}
$('#tools').addEventListener('click',function(e){
  var b=e.target.closest('[data-typo]');if(!b)return;var a=b.dataset.typo;
  if(a==='fs-')typo.fs=Math.max(13,typo.fs-1);
  else if(a==='fs+')typo.fs=Math.min(22,typo.fs+1);
  else if(a==='lh'){var arr=[1.6,1.85,2.1];typo.lh=arr[(arr.indexOf(typo.lh)+1)%arr.length]}
  else if(a==='font')typo.font=typo.font==='serif'?'sans':'serif';
  else if(a==='width')typo.width=typo.width==='wide'?'normal':'wide';
  else if(a==='reset')typo={fs:15,lh:1.85,font:'serif',width:'normal'};
  else if(a==='notes')toggleNotes();
  applyTypo();
});
applyTypo();
textEl.addEventListener('mouseup',onSelect);
textEl.addEventListener('keyup',onSelect);
function updateProgress(){
  var max=document.documentElement.scrollHeight-window.innerHeight;
  $('#progressBar').style.width=(max>0?Math.min(100,window.scrollY/max*100):0)+'%';
}
function measureHead(){
  document.documentElement.style.setProperty('--head-h',$('.rh').offsetHeight+'px');
}
window.addEventListener('scroll',updateProgress,{passive:true});
window.addEventListener('resize',function(){measureHead();updateProgress();syncNotesBtn()});
measureHead();updateProgress();syncNotesBtn();
$('#annotate').addEventListener('click',function(){if(state.sel)compose(state.sel,false)});
$('#selAsk').addEventListener('click',openAsk);
$('#ask').addEventListener('click',openAsk);
$('#chatClose').addEventListener('click',function(){$('#chat').hidden=true});
$('#chatForm').addEventListener('submit',function(e){e.preventDefault();send()});
$('#chatInput').addEventListener('keydown',function(e){if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();send()}});
$('#composeSave').addEventListener('click',function(){saveNote(false)});
$('#composeDel').addEventListener('click',function(){saveNote(true)});
$('#composeCancel').addEventListener('click',function(){$('#compose').hidden=true});
$('#refresh').addEventListener('click',function(){loadFull(true)});
$('#zot').addEventListener('click',pushZot);
$('#noteList').addEventListener('click',function(e){
  var card=e.target.closest('[data-note]');if(!card)return;var id=card.dataset.note;
  var act=e.target.closest('[data-act]');
  if(act&&act.dataset.act==='edit'){
    var n=state.notes.filter(function(x){return x.id===id})[0];if(n)compose(n,true);return;
  }
  if(act&&act.dataset.act==='del'){
    var n2=state.notes.filter(function(x){return x.id===id})[0];
    if(n2){state.sel={start:n2.start,end:n2.end,quote:n2.quote};compose(n2,true);saveNote(true)}return;
  }
  var mk=textEl.querySelector('.rmark[data-note="'+id.replace(/"/g,'\\"')+'"]');
  if(mk)mk.scrollIntoView({block:'center'});
});
$('#back').addEventListener('click',function(){
  if(back)location.href=back;
  else if(history.length>1)history.back();
});
if(!/^\d+$/.test(pmid)){status('缺少有效的 PMID 参数，请从简报里的「新标签阅读页 ↗」进入。',true)}
else ensureAuth().then(function(){return Promise.all([loadFull(false),loadNotes()])});
})();
</script>
</body>
</html>
'''


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(HTML, encoding="utf-8")
    print("[read] %s (%d KB)" % (OUT, OUT.stat().st_size // 1024))


if __name__ == "__main__":
    main()
