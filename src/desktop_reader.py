"""LitAssistant 桌面阅读器（Edge WebView2）。

出版商页面作为 WebView2 的顶层页面加载，因此不受 X-Frame-Options / CSP 的 iframe 限制；
页面加载后注入一个轻量浮层，提供选中标注、带着原文提问、纳入 Zotero。
数据（标注、AI、Zotero）全部复用本机 8766 服务，不在本地保存全文副本。

用法：
    python src/desktop_reader.py [PMID]
    scripts\\start_desktop_reader.bat [PMID]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import requests
import webview

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "src"))
import fulltext  # noqa: E402

SERVICE = "http://127.0.0.1:8766"

START_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>LitAssistant 桌面阅读器</title>
<style>
body{font:14px/1.6 -apple-system,"Microsoft YaHei",sans-serif;background:#f6f7f9;color:#17202a;
  margin:0;padding:48px 20px;display:flex;justify-content:center}
.card{width:min(460px,100%);background:#fff;border:1px solid #e3e7ec;border-radius:16px;padding:24px;
  box-shadow:0 12px 40px rgba(15,23,32,.08)}
h1{font-size:18px;margin:0 0 6px}p{color:#667;font-size:13px;margin:0 0 18px}
input{width:100%;box-sizing:border-box;border:1px solid #d8dee5;border-radius:10px;padding:10px 12px;font-size:14px}
button{margin-top:12px;width:100%;border:none;border-radius:10px;background:#1f8a7a;color:#fff;
  font-size:14px;font-weight:650;padding:11px}
.msg{margin-top:12px;font-size:12.5px;color:#b23b2e;min-height:18px}
</style></head><body><div class="card">
<h1>LitAssistant 桌面阅读器</h1>
<p>输入 PMID，直接打开出版商原文网页（顶层页面，不受 iframe 禁止限制）。</p>
<input id="pmid" placeholder="例如 43145022" autofocus>
<button id="open">打开原文</button>
<div class="msg" id="msg"></div>
</div>
<script>
document.getElementById('open').onclick=async function(){
  var v=document.getElementById('pmid').value.trim();
  if(!/^\\d+$/.test(v)){document.getElementById('msg').textContent='请输入数字 PMID';return}
  var r=await window.pywebview.api.open_article(v);
  if(!r.ok)document.getElementById('msg').textContent=r.error||'打开失败';
};
document.getElementById('pmid').addEventListener('keydown',function(e){if(e.key==='Enter')document.getElementById('open').click()});
</script></body></html>"""

INJECT_JS = r"""
(function(){
  if(window.__litDeskReady) return 'already';
  window.__litDeskReady = true;
  var PMID = '__PMID__';
  var notes = [];
  var api = function(){ return window.pywebview && window.pywebview.api };
  function esc(v){return String(v==null?'':v).replace(/[&<>"']/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
  function fullText(){
    var t = document.body && document.body.innerText || '';
    return t.replace(/\n{3,}/g,'\n\n').trim().slice(0,120000);
  }
  var box = document.createElement('div');
  box.id = 'litDeskPanel';
  box.style.cssText = 'position:fixed;right:16px;top:76px;z-index:2147483647;width:330px;max-height:78vh;overflow:auto;'+
    'background:#fff;color:#17202a;border:1px solid #dde3e8;border-radius:14px;box-shadow:0 10px 40px rgba(0,0,0,.22);'+
    'font:13px/1.55 -apple-system,"Microsoft YaHei",sans-serif;padding:12px';
  box.innerHTML =
    '<div style="display:flex;justify-content:space-between;align-items:center">'+
      '<b style="font-size:13.5px">LitAssistant 阅读助手</b>'+
      '<button id="litHide" style="border:none;background:none;cursor:pointer;font-size:13px">收起</button>'+
    '</div>'+
    '<div id="litMeta" style="font-size:11px;color:#7a8491;margin-top:2px"></div>'+
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:9px">'+
      '<button data-a="note" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:8px;padding:5px 9px;cursor:pointer;color:#3b4652">标注选中</button>'+
      '<button data-a="ask" style="border:1px solid #1f8a7a;background:#1f8a7a;color:#fff;border-radius:8px;padding:5px 9px;cursor:pointer">✦ 问 AI</button>'+
      '<button data-a="zot" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:8px;padding:5px 9px;cursor:pointer;color:#3b4652">纳入 Zotero</button>'+
      '<button data-a="notes" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:8px;padding:5px 9px;cursor:pointer;color:#3b4652">标注列表</button>'+
    '</div>'+
    '<div id="litCompose" style="display:none;margin-top:9px">'+
      '<div id="litQuote" style="font-size:11.5px;color:#556;border-left:2px solid #1f8a7a;padding-left:7px"></div>'+
      '<textarea id="litNote" rows="3" placeholder="写下你的理解、疑问或与课题的关联…" '+
        'style="width:100%;box-sizing:border-box;margin-top:6px;border:1px solid #d8dee5;border-radius:8px;padding:7px;font:12.5px/1.5 inherit"></textarea>'+
      '<div style="text-align:right;margin-top:6px"><button data-a="save" style="border:none;border-radius:8px;'+
        'background:#1f8a7a;color:#fff;padding:6px 12px;cursor:pointer">保存标注</button></div>'+
    '</div>'+
    '<div id="litNotes" style="display:none;margin-top:9px;font-size:12px"></div>'+
    '<div id="litChat" style="display:none;margin-top:9px">'+
      '<textarea id="litQuestion" rows="3" placeholder="基于当前原文提问，Ctrl+Enter 发送" '+
        'style="width:100%;box-sizing:border-box;border:1px solid #d8dee5;border-radius:8px;padding:7px;font:12.5px/1.5 inherit"></textarea>'+
      '<div style="text-align:right;margin-top:6px"><button data-a="send" style="border:none;border-radius:8px;'+
        'background:#1f8a7a;color:#fff;padding:6px 12px;cursor:pointer">发送</button></div>'+
      '<div id="litAnswer" style="margin-top:8px;white-space:pre-wrap;max-height:260px;overflow:auto;'+
        'border-top:1px dashed #dde3e8;padding-top:8px"></div>'+
    '</div>';
  var headTxt=(document.title+' '+(document.body?document.body.innerText.slice(0,1200):'')).toLowerCase();
  if(/403 forbidden|access denied|just a moment|are you a robot|verify you are human|subscribe to continue|需要订阅|禁止访问/.test(headTxt)){
    var warn=document.createElement('div');
    warn.style.cssText='margin-top:8px;padding:8px;border-radius:8px;background:#fff4e5;color:#8a4b00;font-size:12px';
    warn.innerHTML='<b>该页面拒绝了自动访问或要求登录</b><div style="margin-top:4px">可改看 PubMed，或打开提取正文阅读页。</div>'+
      '<div style="margin-top:6px;display:flex;gap:6px">'+
      '<button data-a="pubmed" style="border:1px solid #e0a500;background:#fff;border-radius:8px;padding:4px 8px;cursor:pointer">改看 PubMed</button>'+
      '<button data-a="extracted" style="border:1px solid #d8dee5;background:#fff;border-radius:8px;padding:4px 8px;cursor:pointer">提取正文</button></div>';
    box.appendChild(warn);
  }
  document.body.appendChild(box);
  function show(id,on){var e=document.getElementById(id);if(e)e.style.display=on?'block':'none'}
  function sel(){
    var s=window.getSelection();
    return s&&!s.isCollapsed?String(s).trim():'';
  }
  function renderNotes(){
    var el=document.getElementById('litNotes');
    if(!notes.length){el.innerHTML='<div style="color:#8a95a3">还没有标注。选中原文后点「标注选中」。</div>';return}
    el.innerHTML=notes.map(function(n,i){
      return '<div style="border:1px solid #e6eaee;border-radius:8px;padding:7px;margin-top:6px">'+
        '<div style="color:#4a5563;border-left:2px solid #1f8a7a;padding-left:6px">'+esc(n.quote.slice(0,180))+'</div>'+
        (n.note?'<div style="margin-top:3px">'+esc(n.note)+'</div>':'')+
        '<button data-del="'+i+'" style="float:right;border:none;background:none;color:#b23b2e;cursor:pointer;font-size:11px">删除</button></div>'
    }).join('');
  }
  function toggleNotes(){
    var el=document.getElementById('litNotes');
    var on=el.style.display==='none';
    if(on)renderNotes();
    show('litNotes',on);
  }
  box.addEventListener('click',function(e){
    var b=e.target.closest('[data-a],[data-del]');
    if(!b)return;
    if(b.dataset.del!=null){
      var i=parseInt(b.dataset.del,10);
      notes[i].deleted=true;notes[i].ts=Date.now();
      if(api()&&api().save_notes)api().save_notes(PMID,JSON.stringify(notes));
      notes=notes.filter(function(n){return !n.deleted});renderNotes();return;
    }
    var a=b.dataset.a;
    if(a==='hide'){box.style.display='none';var t=document.createElement('button');t.id='litShow';
      t.textContent='LitAssistant';t.style.cssText='position:fixed;right:16px;top:76px;z-index:2147483647;'+
      'border:none;border-radius:999px;background:#1f8a7a;color:#fff;padding:8px 13px;cursor:pointer';
      t.onclick=function(){box.style.display='block';t.remove()};document.body.appendChild(t);return}
    if(a==='note'){
      var q=sel();if(!q){alert('请先在原文里选中一段文字');return}
      document.getElementById('litQuote').textContent=q.slice(0,220);
      document.getElementById('litNote').value='';
      window.__litQuote=q;show('litCompose',true);return}
    if(a==='save'){
      var q=window.__litQuote||'';if(!q)return;
      notes.push({id:'d'+Date.now()+Math.random().toString(36).slice(2,6),pmid:PMID,ts:Date.now(),
        start:fullText().indexOf(q.slice(0,80)),end:0,quote:q,note:document.getElementById('litNote').value.trim(),deleted:false});
      if(api()&&api().save_notes)api().save_notes(PMID,JSON.stringify(notes));
      show('litCompose',false);renderNotes();show('litNotes',true);return}
    if(a==='notes'){toggleNotes();return}
    if(a==='ask'){
      show('litChat',true);
      var q2=sel();if(q2)document.getElementById('litQuestion').value='请解释这段（方法、关键发现、局限，以及与我课题的关系）：\n'+q2.slice(0,300);
      document.getElementById('litQuestion').focus();return}
    if(a==='send'){
      var question=document.getElementById('litQuestion').value.trim();if(!question)return;
      var out=document.getElementById('litAnswer');out.textContent='正在思考…';
      if(!api()){out.textContent='桌面接口尚未就绪';return}
      api().ask(PMID,question,fullText().slice(0,12000),JSON.stringify(notes)).then(function(r){
        out.textContent=r&&r.ok?r.answer:('失败：'+((r&&r.error)||'未知错误'));
      }).catch(function(e){out.textContent='失败：'+e});return}
    if(a==='pubmed'){if(api()&&api().open_pubmed)api().open_pubmed(PMID);return}
    if(a==='extracted'){if(api()&&api().open_extracted)api().open_extracted(PMID);return}
    if(a==='zot'){
      if(api()&&api().push_zotero)api().push_zotero(PMID).then(function(r){
        alert(r&&r.ok?'已推送到 Zotero':'推送失败：'+((r&&r.error)||'未知错误'));
      });return}
  });
  document.getElementById('litQuestion').addEventListener('keydown',function(e){
    if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();
      document.querySelector('[data-a="send"]').click()}
  });
  if(api()&&api().get_notes){
    api().get_notes(PMID).then(function(r){if(r&&r.ok){notes=r.notes||[];renderNotes()}}).catch(function(){});
  }
  if(api()&&api().meta){
    api().meta(PMID).then(function(m){if(m)document.getElementById('litMeta').textContent=
      [m.journal,m.title].filter(Boolean).join(' · ').slice(0,110)}).catch(function(){});
  }
  return 'ok';
})();
"""


class Api:
    def __init__(self):
        self.window = None
        self.token = ""
        self.current_pmid = ""

    def _headers(self):
        if not self.token:
            try:
                r = requests.get(SERVICE + "/api/token", timeout=5)
                self.token = (r.json() or {}).get("token", "")
            except Exception:
                self.token = ""
        return {"X-Lit-Token": self.token} if self.token else {}

    def open_article(self, pmid):
        pid = str(pmid or "").strip()
        if not pid.isdigit():
            return {"ok": False, "error": "请输入数字 PMID"}
        url = fulltext.article_url(pid)
        if not url:
            return {"ok": False, "error": "本地库中找不到该 PMID"}
        self.current_pmid = pid
        if self.window:
            self.window.load_url(url)
        return {"ok": True, "url": url}

    def meta(self, pmid):
        return fulltext.article_meta(str(pmid))

    def get_notes(self, pmid):
        try:
            r = requests.get(SERVICE + "/api/reading", params={"pmid": str(pmid)},
                             headers=self._headers(), timeout=10)
            return r.json() if r.ok else {"ok": False, "error": "HTTP %s" % r.status_code}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    def save_notes(self, pmid, notes_json):
        try:
            notes = json.loads(notes_json)
        except Exception:
            return {"ok": False, "error": "标注格式错误"}
        try:
            r = requests.post(SERVICE + "/api/reading", json={"notes": notes},
                              headers=self._headers(), timeout=15)
            return r.json() if r.ok else {"ok": False, "error": "HTTP %s" % r.status_code}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    def ask(self, pmid, question, page_text, notes_json):
        try:
            notes = json.loads(notes_json)
        except Exception:
            notes = []
        payload = {"mode": "reader", "pmid": str(pmid), "question": str(question),
                   "history": [], "fulltext": str(page_text)[:16000], "notes": notes[:30]}
        try:
            r = requests.post(SERVICE + "/api/ai/chat", json=payload,
                              headers=self._headers(), stream=True, timeout=(10, 300))
            if not r.ok:
                return {"ok": False, "error": "HTTP %s" % r.status_code}
            answer, buf = "", ""
            for raw in r.iter_lines(decode_unicode=False):
                if not raw:
                    continue
                buf += raw.decode("utf-8", errors="replace") + "\n"
                while "\n\n" in buf:
                    part, buf = buf.split("\n\n", 1)
                    for line in part.split("\n"):
                        if not line.startswith("data:"):
                            continue
                        try:
                            obj = json.loads(line[5:].strip())
                        except Exception:
                            continue
                        if obj.get("type") == "delta":
                            answer += obj.get("text") or ""
                        elif obj.get("type") == "error":
                            return {"ok": False, "error": obj.get("error") or "生成失败"}
            r.close()
            return {"ok": True, "answer": answer or "（没有返回内容）"}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    def push_zotero(self, pmid):
        try:
            r = requests.post(SERVICE + "/api/zotero/push", json={"pmids": [str(pmid)]},
                              headers=self._headers(), timeout=60)
            return r.json() if r.ok else {"ok": False, "error": "HTTP %s" % r.status_code}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pmid", nargs="?", default="")
    args = ap.parse_args()
    api = Api()

    def on_loaded():
        try:
            url = window.get_current_url() or ""
        except Exception:
            url = ""
        if not url.startswith("http") or "/api/" in url:
            return
        pid = api.current_pmid
        if not pid:
            return
        try:
            window.evaluate_js(INJECT_JS.replace("__PMID__", pid))
        except Exception as e:
            print("[desk] 注入失败：%s" % e, file=sys.stderr)

    window = webview.create_window("LitAssistant 桌面阅读器", html=START_HTML,
                                   js_api=api, width=1280, height=860, min_size=(760, 520))
    api.window = window
    window.events.loaded += on_loaded
    if args.pmid:
        # 等窗口初始化后再导航
        def boot():
            api.open_article(args.pmid)
        webview.start(func=boot)
    else:
        webview.start()


if __name__ == "__main__":
    main()
