"""注入到出版商原文网页的批注 / AI / Zotero 浮层脚本（无 WebView 依赖）。"""
INJECT_JS = r"""
(function(){
  if(document.getElementById('litDeskPanel')) return 'already';
  if(!document.body) return 'nobody';
  var PMID = '__PMID__';
  var IS_PDF = false;
  try{ IS_PDF = String(document.contentType || '').indexOf('application/pdf') === 0; }catch(e){}
  var notes = [];
  var api = function(){ return window.__litApi || (window.pywebview && window.pywebview.api) };
  function esc(v){return String(v==null?'':v).replace(/[&<>"']/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
  function fullText(){
    if(IS_PDF) return '';
    var t = document.body && document.body.innerText || '';
    return t.replace(/\n{3,}/g,'\n\n').trim().slice(0,120000);
  }
  var box = document.createElement('div');
  box.id = 'litDeskPanel';
  box.style.cssText = 'position:fixed;right:10px;top:64px;z-index:2147483647;width:262px;max-height:72vh;overflow:auto;'+
    'background:#fff;color:#17202a;border:1px solid #dde3e8;border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.2);'+
    'font:12px/1.5 -apple-system,"Microsoft YaHei",sans-serif;padding:9px 10px';
  box.innerHTML =
    '<div id="litHead" title="按住此处拖动面板" style="display:flex;justify-content:space-between;align-items:center;gap:6px;cursor:move;user-select:none;-webkit-user-select:none;margin:-1px -1px 0">'+
      '<b style="font-size:12.5px;color:#17202a;pointer-events:none;white-space:nowrap"><span style="color:#9aa7b3;letter-spacing:-1px;margin-right:3px">⋮⋮</span>拾微 阅读助手</b>'+
      '<button id="litHide" data-a="hide" type="button" style="flex:none;border:1px solid #c8d4dc;background:#e9f0f4;color:#1f3340;border-radius:999px;padding:2px 9px;cursor:pointer;font-size:11px;font-weight:600;line-height:1.35;font-family:inherit">收起</button>'+
    '</div>'+
    '<div id="litMeta" style="font-size:10.5px;color:#7a8491;margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div>'+
    '<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px">'+
      '<button data-a="note" type="button" title="把原文里选中的文字做成标注（并在原文高亮）" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 6px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11.5px;line-height:1.45">标注选中</button>'+
      '<button data-a="ask" type="button" title="基于原文向 AI 提问" style="border:1px solid #1f8a7a;background:#1f8a7a;color:#fff;border-radius:7px;padding:3px 7px;cursor:pointer;font-family:inherit;font-size:11.5px;line-height:1.45">✦ 问 AI</button>'+
      '<button data-a="trans" type="button" title="把选中的英文翻译成中文（选中的是中文则译为英文）" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 6px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11.5px;line-height:1.45">翻译</button>'+
      '<button data-a="zot" type="button" title="纳入 Zotero" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 6px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11.5px;line-height:1.45">Zotero</button>'+
      '<button data-a="notes" type="button" title="标注列表" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 6px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11.5px;line-height:1.45">标注列表</button>'+
    '</div>'+
    '<div id="litSync" style="font-size:10.5px;color:#5b7382;margin-top:4px;line-height:1.4;word-break:break-word"></div>'+
    '<div id="litCompose" style="display:none;margin-top:6px">'+
      '<div id="litQuote" style="font-size:11px;line-height:1.45;color:#556;border-left:2px solid #1f8a7a;padding-left:6px;max-height:56px;overflow:auto"></div>'+
      '<textarea id="litNote" rows="2" placeholder="写下理解、疑问或与课题的关联…" '+
        'style="width:100%;box-sizing:border-box;margin-top:4px;border:1px solid #d8dee5;border-radius:7px;padding:5px 6px;font:12px/1.45 inherit"></textarea>'+
      '<div style="text-align:right;margin-top:4px"><button data-a="save" style="border:none;border-radius:7px;'+
        'background:#1f8a7a;color:#fff;padding:4px 10px;cursor:pointer;font-family:inherit;font-size:11.5px">保存标注</button></div>'+
    '</div>'+
    '<div id="litNotes" style="display:none;margin-top:6px;font-size:11.5px;max-height:170px;overflow:auto"></div>'+
    '<div id="litChat" style="display:none;margin-top:6px">'+
      '<textarea id="litQuestion" rows="2" placeholder="基于当前原文提问（Ctrl+Enter 发送）" '+
        'style="width:100%;box-sizing:border-box;border:1px solid #d8dee5;border-radius:7px;padding:5px 6px;font:12px/1.45 inherit"></textarea>'+
      '<div style="text-align:right;margin-top:4px"><button data-a="send" style="border:none;border-radius:7px;'+
        'background:#1f8a7a;color:#fff;padding:4px 10px;cursor:pointer;font-family:inherit;font-size:11.5px">发送</button></div>'+
      '<div id="litAnswer" style="margin-top:6px;white-space:pre-wrap;max-height:170px;overflow:auto;font-size:11.5px;'+
        'border-top:1px dashed #dde3e8;padding-top:6px"></div>'+
    '</div>'+
    '<div id="litTrans" style="display:none;margin-top:6px">'+
      '<div style="display:flex;align-items:center;gap:5px;margin-bottom:4px">'+
        '<span style="font-size:10.5px;color:#7a8491;white-space:nowrap">翻译引擎</span>'+
        '<select id="litTransEngine" title="选择翻译方式：微软翻译 / CNKI / MyMemory 无需配置 AI 也能用；AI 模型可结合上下文，需要先配置模型" style="flex:1 1 auto;min-width:0;border:1px solid #d8dee5;border-radius:6px;padding:2px 4px;font:10.5px/1.4 inherit;background:#fff;color:#3b4652">'+
          '<option value="microsoft">微软翻译（默认，无需 AI）</option>'+
          '<option value="cnki">CNKI 学术翻译</option>'+
          '<option value="mymemory">MyMemory</option>'+
          '<option value="ai">AI 模型（需配置）</option>'+
        '</select>'+
      '</div>'+
      '<div id="litTransQuote" style="font-size:11px;line-height:1.45;color:#556;border-left:2px solid #1f8a7a;padding-left:6px;max-height:52px;overflow:auto"></div>'+
      '<div id="litTransAns" style="margin-top:4px;white-space:pre-wrap;max-height:170px;overflow:auto;font-size:11.5px;'+
        'border-top:1px dashed #dde3e8;padding-top:6px"></div>'+
      '<div style="text-align:right;margin-top:4px">'+
        '<button data-a="transcopy" type="button" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 8px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11px;line-height:1.45">复制译文</button> '+
        '<button data-a="transclose" type="button" style="border:1px solid #d8dee5;background:#f7f9fa;border-radius:7px;padding:3px 8px;cursor:pointer;color:#3b4652;font-family:inherit;font-size:11px;line-height:1.45">关闭</button>'+
      '</div>'+
    '</div>';
  document.body.appendChild(box);
  /* 面板可拖动：按住标题栏移动（按钮/输入框除外），位置记住在本站 localStorage */
  (function(){
    var POS_KEY='litPanelPos', drag=null;
    function clamp(){
      /* display:none 时 getBoundingClientRect 全为 0，直接钳制会把记忆位置重置成 (0,0)，故未渲染时跳过 */
      if(box.getClientRects().length===0)return;
      if(!box.style.left||box.style.left==='auto')return;
      var r=box.getBoundingClientRect();
      var W=window.innerWidth,H=window.innerHeight;
      /* 整块面板保持可见：记忆位置落在小窗口之外时不再只露一条标题栏，而是整体推回视口内 */
      var L=Math.min(Math.max(0,r.left),Math.max(0,W-r.width-8));
      var T=Math.min(Math.max(0,r.top),Math.max(0,H-Math.min(r.height,H-16)-8));
      box.style.left=L+'px'; box.style.top=T+'px';
    }
    try{
      var saved=JSON.parse(localStorage.getItem(POS_KEY)||'null');
      if(saved&&typeof saved.left==='string'&&saved.left&&typeof saved.top==='string'&&saved.top){
        box.style.left=saved.left; box.style.top=saved.top; box.style.right='auto';
      }
    }catch(e){}
    var head=document.getElementById('litHead');
    if(head){
      head.addEventListener('mousedown',function(e){
        if(e.button!==0)return;
        if(e.target&&e.target.closest&&e.target.closest('button,a,input,textarea,select'))return;
        var r=box.getBoundingClientRect();
        box.style.right='auto'; box.style.left=r.left+'px'; box.style.top=r.top+'px';
        drag={dx:e.clientX-r.left,dy:e.clientY-r.top};
        e.preventDefault();
      });
    }
    document.addEventListener('mousemove',function(e){
      if(!drag)return;
      var r=box.getBoundingClientRect();
      var L=Math.min(Math.max(0,e.clientX-drag.dx),Math.max(0,window.innerWidth-Math.min(r.width,120)));
      var T=Math.min(Math.max(0,e.clientY-drag.dy),Math.max(0,window.innerHeight-44));
      box.style.left=Math.round(L)+'px'; box.style.top=Math.round(T)+'px';
      e.preventDefault();
    });
    document.addEventListener('mouseup',function(){
      if(!drag)return;
      drag=null;
      try{localStorage.setItem(POS_KEY,JSON.stringify({left:box.style.left,top:box.style.top}))}catch(e){}
    });
    window.addEventListener('blur',function(){drag=null});
    window.addEventListener('resize',clamp);
    box._litClamp=clamp;          /* 胶囊展开时调用：隐藏期间窗口变小也能钳回可见范围 */
    setTimeout(clamp,0);
  })();
  function checkBlocked(){
    if(document.getElementById('litBlockWarn'))return;
    var headTxt=(document.title+' '+(document.body?document.body.innerText.slice(0,1600):'')).toLowerCase();
    if(!/403 forbidden|access denied|just a moment|attention required|are you a robot|verify you are human|cloudflare|subscribe to continue|需要订阅|禁止访问|enable javascript and cookies/.test(headTxt))return;
    var warn=document.createElement('div');
    warn.id='litBlockWarn';
    warn.style.cssText='margin-top:8px;padding:8px;border-radius:8px;background:#fff4e5;color:#8a4b00;font-size:12px';
    if(window.__litEmbedded){
      warn.style.cssText='position:fixed;top:10px;right:10px;z-index:2147483647;width:320px;padding:9px;border-radius:10px;'+
        'background:#fff4e5;color:#8a4b00;font-size:12px;border:1px solid #e0a500;box-shadow:0 4px 16px rgba(0,0,0,.18)';
    }
    warn.innerHTML='<b>该页面要求验证或登录</b><div style="margin-top:4px">可直接在此窗口完成验证；也可点「改看 PubMed」，在主界面阅读区内嵌打开（标注与阅读助手仍可用）。</div>'+
      '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">'+
      '<button type="button" id="litWarnPubmed" style="border:1px solid #e0a500;background:#fff;border-radius:8px;padding:4px 8px;color:#8a4b00;cursor:pointer;font:inherit;line-height:1.4">改看 PubMed（内嵌）</button>'+
      '<span style="align-self:center">或点主界面顶栏「独立窗口打开 ↗」换新窗口验证</span></div>';
    (window.__litEmbedded ? document.body : box).appendChild(warn);
    var wpb=document.getElementById('litWarnPubmed');
    if(wpb){
      wpb.addEventListener('click',function(){
        var wap=api();
        var orig='改看 PubMed（内嵌）';
        if(wap&&wap.open_pubmed){
          wpb.disabled=true;wpb.textContent='正在内嵌打开 PubMed…';
          var done=function(){wpb.disabled=false;wpb.textContent=orig};
          try{Promise.resolve(wap.open_pubmed(PMID)).then(done,done)}catch(e){done()}
        }else{
          window.location.href='https://pubmed.ncbi.nlm.nih.gov/'+PMID+'/';
        }
      });
    }
  }
  checkBlocked();
  setInterval(checkBlocked,2000);
  function show(id,on){var e=document.getElementById(id);if(e)e.style.display=on?'block':'none'}
  var lastSel='', transText='', transQuote='';
  function transEngine(){
    var s=document.getElementById('litTransEngine');
    return (s&&s.value)||'microsoft';
  }
  function transEngineLabel(e){
    var s=document.getElementById('litTransEngine');
    if(s){var o=s.querySelector('option[value="'+e+'"]');if(o)return o.textContent}
    return e;
  }
  (function(){
    var s=document.getElementById('litTransEngine'); if(!s||!box)return;
    try{var saved=localStorage.getItem('litTransEngine'); if(saved&&s.querySelector('option[value="'+saved+'"]'))s.value=saved}catch(x){}
    if(!s.value)s.value='microsoft';
    s.addEventListener('change',function(){
      try{localStorage.setItem('litTransEngine',s.value)}catch(x){}
      /* 换引擎后若翻译框仍开着，按同一段原文自动重译一次 */
      if(transQuote && !window.__litTransBusy && document.getElementById('litTrans').style.display!=='none'){
        var tb=box.querySelector('[data-a="trans"]'); if(tb)tb.click();
      }
    });
  })();
  function rememberSel(){
    var s=window.getSelection();
    var t=s&&!s.isCollapsed?String(s).trim():'';
    if(t)lastSel=t;
    return t;
  }
  function sel(){ return rememberSel(); }
  /* PDF 由内置查看器插件渲染，网页 DOM 没有选区：经本机桥接向查看器读取当前选中的 PDF 文本 */
  function selAsync(){
    if(!IS_PDF) return Promise.resolve(sel()||lastSel||'');
    var a=api();
    if(!a||typeof a.reader_page!=='function') return Promise.resolve('');
    try{
      return Promise.resolve(a.reader_page(PMID,'sel')).then(function(r){
        return (r&&r.ok&&r.quote)?String(r.quote).trim():'';
      }).catch(function(){return ''});
    }catch(e){ return Promise.resolve(''); }
  }
  document.addEventListener('selectionchange',rememberSel);
  /* ---------- 标注状态：notes 为本地全量（含删除墓碑），pending 为尚未确认落盘的改动 ---------- */
  var pending={}, flushing=false;
  function statusMsg(txt,warn){
    var el=document.getElementById('litSync');if(!el)return;
    el.textContent=txt||'';el.style.color=warn?'#b23b2e':'#5b7382';
  }
  function liveNotes(){return notes.filter(function(n){return !n.deleted})}
  function payloadNotes(){
    var map={},order=[];
    notes.forEach(function(n){if(!map[n.id])order.push(n.id);map[n.id]=n});
    Object.keys(pending).forEach(function(k){if(!map[k])order.push(k);map[k]=pending[k]});
    return order.map(function(k){return map[k]});
  }
  /* ---------- 原文高亮：把标注过的文字在原网页里用彩色底纹标出来（同一条标注颜色固定） ---------- */
  var HUES=['#ffe58f','#b7eb8f','#a6d8ff','#ffc9d9','#d8c4ff','#ffd591','#9fe8d8'];
  var EXCL='#litDeskPanel,#litShow,#litBlockWarn,mark.litMk';
  function hueOf(id){var h=0,s=String(id||'');for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))|0;return HUES[Math.abs(h)%HUES.length]}
  function normQuote(q){return String(q==null?'':q).replace(/\s+/g,' ').trim()}
  var painting=false, paintTimer=null, paintedCount=0;
  function clearMarks(){
    var ms=document.querySelectorAll('mark.litMk');
    for(var i=ms.length-1;i>=0;i--){
      var m=ms[i],p=m.parentNode;if(!p)continue;
      while(m.firstChild)p.insertBefore(m.firstChild,m);
      p.removeChild(m);
      try{p.normalize()}catch(e){}
    }
  }
  function wrapRange(range,n){
    var root=range.commonAncestorContainer;
    if(root.nodeType===3)root=root.parentNode;
    if(!root||!root.ownerDocument)return 0;
    var bg=hueOf(n.id),list=[];
    var tw=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,{acceptNode:function(x){
      if(!x.nodeValue)return NodeFilter.FILTER_REJECT;
      var p=x.parentElement;if(!p)return NodeFilter.FILTER_REJECT;
      try{if(p.closest&&p.closest(EXCL))return NodeFilter.FILTER_REJECT}catch(e){}
      try{if(!range.intersectsNode(x))return NodeFilter.FILTER_REJECT}catch(e){return NodeFilter.FILTER_REJECT}
      return NodeFilter.FILTER_ACCEPT;
    }});
    var t;while((t=tw.nextNode()))list.push(t);
    var cnt=0;
    list.forEach(function(x){
      var s=0,e=x.nodeValue.length;
      if(x===range.startContainer)s=range.startOffset;
      if(x===range.endContainer)e=range.endOffset;
      if(e<=s)return;
      try{
        var r=document.createRange();r.setStart(x,s);r.setEnd(x,e);
        var m=document.createElement('mark');
        m.className='litMk';m.setAttribute('data-lit-id',String(n.id));
        m.style.setProperty('background-color',bg,'important');
        m.style.setProperty('color','#1b2430','important');
        m.style.setProperty('border-radius','2px','important');
        m.style.setProperty('padding','0','important');
        m.style.setProperty('box-decoration-break','clone','important');
        m.style.setProperty('-webkit-box-decoration-break','clone','important');
        if(n.note)m.title=n.note;
        r.surroundContents(m);cnt++;
      }catch(err){}
    });
    return cnt;
  }
  function paintMarks(){
    if(painting||!document.body)return;
    painting=true;
    try{
      clearMarks();paintedCount=0;
      var live=liveNotes().filter(function(n){return normQuote(n.quote).length>=2});
      if(!live.length)return;
      /* 把正文文本节点拼成一条“空白已归一”的长串，并记录每个字符来自哪个节点/偏移，才能在任意 DOM 里定位选区 */
      var blkCache=(typeof WeakMap==='function')?new WeakMap():null;
      function blockOf(el){
        if(blkCache&&blkCache.has(el))return blkCache.get(el);
        var cur=el,res=document.body;
        while(cur&&cur!==document.body){
          var d='';try{d=getComputedStyle(cur).display}catch(e){}
          if(d&&d!=='inline'&&d!=='inline-block'&&d!=='contents'){res=cur;break}
          cur=cur.parentElement;
        }
        if(blkCache)blkCache.set(el,res);
        return res;
      }
      var walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode:function(x){
        if(!x.nodeValue||!x.nodeValue.replace(/\s/g,''))return NodeFilter.FILTER_REJECT;
        var p=x.parentElement;if(!p)return NodeFilter.FILTER_REJECT;
        var tag=p.nodeName;
        if(tag==='SCRIPT'||tag==='STYLE'||tag==='NOSCRIPT'||tag==='TEXTAREA'||tag==='OPTION')return NodeFilter.FILTER_REJECT;
        try{if(p.closest&&p.closest(EXCL))return NodeFilter.FILTER_REJECT}catch(e){}
        return NodeFilter.FILTER_ACCEPT;
      }});
      var chars=[],hn=[],ho=[],lastSpace=true,lastBlock=null,nd;
      while((nd=walker.nextNode())){
        var b=blockOf(nd.parentElement);
        if(lastBlock&&b!==lastBlock&&!lastSpace){chars.push(' ');hn.push(null);ho.push(0);lastSpace=true}
        lastBlock=b;
        var s=nd.nodeValue;
        for(var i=0;i<s.length;i++){
          var ch=s[i];
          if(/\s/.test(ch)){if(lastSpace)continue;chars.push(' ');hn.push(nd);ho.push(i);lastSpace=true}
          else{chars.push(ch);hn.push(nd);ho.push(i);lastSpace=false}
        }
      }
      var hay=chars.join('');
      if(!hay)return;
      var used=[];
      live.sort(function(a,b){return (a.ts||0)-(b.ts||0)});
      live.forEach(function(n){
        var needle=normQuote(n.quote);if(needle.length<2)return;
        var from=0,idx=-1;
        while(true){
          var k=hay.indexOf(needle,from);
          if(k<0)break;
          var e=k+needle.length,clash=false;
          for(var j=0;j<used.length;j++){if(k<used[j][1]&&e>used[j][0]){clash=true;break}}
          if(!clash){idx=k;break}
          from=k+1;
        }
        if(idx<0)return;
        var end=idx+needle.length;
        used.push([idx,end]);
        var a=idx;while(a<end&&!hn[a])a++;
        var z=end-1;while(z>a&&!hn[z])z--;
        if(a>=end||!hn[a]||!hn[z])return;
        var range=document.createRange();
        try{range.setStart(hn[a],ho[a]);range.setEnd(hn[z],ho[z]+1)}catch(err){return}
        if(wrapRange(range,n)>0)paintedCount++;
      });
    }catch(e){}
    finally{painting=false}
  }
  function schedulePaint(){
    if(paintTimer)return;
    paintTimer=setTimeout(function(){paintTimer=null;paintMarks()},80);
  }
  function locateMark(id){
    var sid=String(id||'');
    var ms=document.querySelectorAll('mark.litMk[data-lit-id="'+sid.replace(/"/g,'')+'"]');
    if(!ms.length){statusMsg('原文中没找到该标注的文字（页面可能已重排），可在「标注列表」里查看原文引用',true);return}
    try{ms[0].scrollIntoView({block:'center',behavior:'smooth'})}catch(e){try{ms[0].scrollIntoView()}catch(e2){}}
    for(var i=0;i<ms.length;i++){(function(m){
      var bg=hueOf(sid);
      try{m.style.setProperty('background-color','#ffd43b','important');
        setTimeout(function(){try{m.style.setProperty('background-color',bg,'important')}catch(e){}},750);}catch(e){}
    })(ms[i])}
  }
  function renderNotes(){
    var el=document.getElementById('litNotes');
    if(!el)return;
    var live=liveNotes();
    if(!live.length){el.innerHTML='<div style="color:#8a95a3">还没有标注。选中原文后点「标注选中」，标注文字会在原文里高亮显示。</div>';return}
    el.innerHTML=live.map(function(n){
      var i=notes.indexOf(n),bg=hueOf(n.id);
      var q=String(n.quote||''),cut=q.length>140;
      return '<div style="border:1px solid #e6eaee;border-radius:7px;padding:5px 6px;margin-top:5px">'+
        '<div data-goto="'+esc(n.id)+'" title="点击定位到原文高亮处" style="color:#4a5563;border-left:3px solid '+bg+';padding-left:6px;cursor:pointer;line-height:1.45">'+esc(q.slice(0,140))+(cut?'…':'')+'</div>'+
        (n.note?'<div style="margin-top:2px;line-height:1.45">'+esc(n.note)+'</div>':'')+
        '<button data-del="'+i+'" style="float:right;border:none;background:none;color:#b23b2e;cursor:pointer;font-size:10.5px;padding:0 2px">删除</button><div style="clear:both"></div></div>'
    }).join('');
  }
  /* 把标注推送到本机服务：成功后清掉 pending，失败保留在页面内并提示，稍后自动重试，不会悄悄丢标注 */
  function flushNotes(){
    if(flushing)return;
    var ids=Object.keys(pending);if(!ids.length)return;
    var a=api();if(!a||!a.save_notes){statusMsg('本机服务尚未就绪，标注暂存在页面内，稍后自动重试',true);return}
    flushing=true;
    var body=null;
    try{body=JSON.stringify(payloadNotes())}catch(e){body=JSON.stringify(liveNotes())}
    statusMsg('正在保存…');
    Promise.resolve(a.save_notes(PMID,body)).then(function(r){
      flushing=false;
      if(r&&r.ok){
        ids.forEach(function(k){delete pending[k]});
        if(Object.keys(pending).length){flushNotes();return}
        statusMsg('已保存，并同步到下方「我的标注」');
        notes=notes.filter(function(n){return !n.deleted});renderNotes();
      }else{
        statusMsg('保存失败：'+((r&&r.error)||'未知错误')+'；已暂存，稍后自动重试',true);
      }
    }).catch(function(e){
      flushing=false;
      statusMsg('保存失败：'+((e&&e.message)||e)+'；已暂存，稍后自动重试',true);
    });
  }
  function toggleNotes(){
    var el=document.getElementById('litNotes');
    var on=el.style.display==='none';
    if(on)renderNotes();
    show('litNotes',on);
    if(on&&box._litClamp)box._litClamp();
  }
  /* 胶囊：可拖动（记住位置）；部分出版商页面右下角自带悬浮挂件会压在胶囊上，
     定时检查命中并把胶囊挪回 body 末尾，保证它始终在最上层可点 */
  var PILL_KEY='litPillPos';
  function litPillDragMove(e){
    var t=document.getElementById('litShow');if(!t||!t._pd)return;
    var pd=t._pd;
    if(!pd.moved&&Math.abs(e.clientX-pd.sx)+Math.abs(e.clientY-pd.sy)<4)return;
    pd.moved=true;
    var L=Math.min(Math.max(0,e.clientX-pd.dx),Math.max(0,window.innerWidth-t.offsetWidth-4));
    var T=Math.min(Math.max(0,e.clientY-pd.dy),Math.max(0,window.innerHeight-t.offsetHeight-4));
    t.style.left=L+'px';t.style.top=T+'px';t.style.right='auto';t.style.bottom='auto';
  }
  function litPillDragEnd(){
    var t=document.getElementById('litShow');if(!t||!t._pd)return;
    var moved=t._pd.moved;t._pd=null;
    if(!moved)return;
    try{localStorage.setItem(PILL_KEY,JSON.stringify({left:t.style.left,top:t.style.top}))}catch(err){}
    t._draggedAt=Date.now();
  }
  function showPill(){
    if(document.getElementById('litShow'))return;
    var t=document.createElement('button');t.id='litShow';t.textContent='拾微';t.title='打开拾微阅读助手（可按住拖动）';
    t.style.cssText = window.__litEmbedded
      ? 'position:fixed;right:10px;bottom:10px;z-index:2147483647;border:none;border-radius:999px;background:#1f8a7a;color:#fff;padding:6px 11px;cursor:pointer;font:11.5px/1.1 inherit;box-shadow:0 3px 12px rgba(0,0,0,.18)'
      : 'position:fixed;right:12px;top:64px;z-index:2147483647;border:none;border-radius:999px;background:#1f8a7a;color:#fff;padding:6px 11px;cursor:pointer;font:11.5px/1.1 inherit';
    try{
      var sp=JSON.parse(localStorage.getItem(PILL_KEY)||'null');
      if(sp&&sp.left&&sp.top){t.style.left=sp.left;t.style.top=sp.top;t.style.right='auto';t.style.bottom='auto'}
    }catch(err){}
    t.addEventListener('mousedown',function(e){
      if(e.button!==0)return;
      var r=t.getBoundingClientRect();
      t._pd={dx:e.clientX-r.left,dy:e.clientY-r.top,moved:false,sx:e.clientX,sy:e.clientY};
      e.preventDefault();
    });
    t.onclick=function(){
      if(t._draggedAt&&Date.now()-t._draggedAt<400)return;
      box.style.display='block';t.remove();if(box._litClamp)box._litClamp();syncNotes(true);
    };
    document.body.appendChild(t);
    if(!window.__litPillBound){
      window.__litPillBound=true;
      document.addEventListener('mousemove',litPillDragMove);
      document.addEventListener('mouseup',litPillDragEnd);
    }
    if(!window.__litPillWatch){
      window.__litPillWatch=setInterval(function(){
        var p=document.getElementById('litShow');if(!p||!p.isConnected)return;
        var r=p.getBoundingClientRect();if(!r.width)return;
        var el=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
        if(el&&el!==p&&!p.contains(el)){try{document.body.appendChild(p)}catch(err){}}
      },1500);
    }
  }
  box.addEventListener('click',function(e){
    var g=e.target.closest('[data-goto]');
    if(g){locateMark(g.getAttribute('data-goto'));return}
    var b=e.target.closest('[data-a],[data-del]');
    if(!b)return;
    if(b.dataset.del!=null){
      var i=parseInt(b.dataset.del,10);
      var dn=notes[i];if(!dn)return;
      dn.deleted=true;dn.ts=Date.now();pending[dn.id]=dn;
      renderNotes();schedulePaint();flushNotes();return;
    }
    var a=b.dataset.a;
    if(a==='hide'){box.style.display='none';showPill();return}
    if(a==='note'){
      /* 刚选中的文字可能因点击按钮失去选区：退回最后一次有效选区，避免用户白选一遍 */
      selAsync().then(function(q){
        q=String(q||'').trim();
        if(!q){statusMsg(IS_PDF?'请先在 PDF 里选中一段文字，再点「标注选中」':'请先在原文里选中一段文字，再点「标注选中」',true);return}
        lastSel='';statusMsg('');
        show('litTrans',false);
        document.getElementById('litQuote').textContent=q.slice(0,220);
        document.getElementById('litNote').value='';
        window.__litQuote=q;show('litCompose',true);
        if(box._litClamp)box._litClamp();
        var ta=document.getElementById('litNote');if(ta)ta.focus();
      });
      return}
    if(a==='save'){
      var q=window.__litQuote||'';if(!q)return;
      var at=fullText().indexOf(q.slice(0,80));
      var item={id:'d'+Date.now()+Math.random().toString(36).slice(2,6),pmid:PMID,ts:Date.now(),
        start:at>0?at:0,end:0,quote:q,note:document.getElementById('litNote').value.trim(),deleted:false};
      notes.push(item);pending[item.id]=item;window.__litQuote='';
      show('litCompose',false);renderNotes();show('litNotes',true);
      schedulePaint();
      if(box._litClamp)box._litClamp();
      flushNotes();
      return}
    if(a==='notes'){if(document.getElementById('litNotes').style.display==='none'){syncNotes(true);toggleNotes()}else{toggleNotes()}return}
    if(a==='ask'){
      show('litTrans',false);
      show('litChat',true);
      /* 不再预填默认提示词：直接聚焦输入框，由用户自己写问题 */
      document.getElementById('litQuestion').focus();return}
    if(a==='send'){
      var question=document.getElementById('litQuestion').value.trim();if(!question)return;
      var out=document.getElementById('litAnswer');out.textContent='正在思考…';
      if(!api()){out.textContent='桌面接口尚未就绪';return}
      api().ask(PMID,question,fullText().slice(0,12000),JSON.stringify(notes)).then(function(r){
        out.textContent=r&&r.ok?r.answer:('失败：'+((r&&r.error)||'未知错误'));
      }).catch(function(e){out.textContent='失败：'+e});return}
    if(a==='trans'){
      if(window.__litTransBusy)return;
      var tap=api();
      if(!tap||!tap.ask){statusMsg('桌面接口尚未就绪',true);return}
      selAsync().then(function(tqs){
        var tq0=String(tqs||transQuote||'').trim();
        if(!tq0){statusMsg(IS_PDF?'请先在 PDF 里选中一段文字，再点「翻译」':'请先在原文里选中一段文字，再点「翻译」',true);return}
        window.__litTransBusy=true;
        var teng=transEngine(), telabel=transEngineLabel(teng);
        var tbox=document.getElementById('litTrans'),tq=document.getElementById('litTransQuote'),ta=document.getElementById('litTransAns');
        var tbtn=box.querySelector('[data-a="trans"]');
        transText='';transQuote=tq0;tq.textContent=tq0.length>200?tq0.slice(0,200)+'…':tq0;
        show('litTrans',true);ta.textContent=teng==='ai'?'正在翻译…（可能需要几十秒）':('正在用「'+telabel+'」翻译…');
        if(tbtn){tbtn.disabled=true;tbtn.textContent='翻译中…'}
        if(box._litClamp)box._litClamp();
        var tcjk=(tq0.match(/[\u3400-\u9fff\uf900-\ufaff]/g)||[]).length, tlat=(tq0.match(/[A-Za-z]/g)||[]).length;
        var ttarget=tcjk>tlat?'en':'zh';
        var topts={mode:'translate',text:tq0,target:ttarget};
        if(teng!=='ai')topts.engine=teng;
        Promise.resolve(tap.ask(PMID,'','',[], topts)).then(function(r){
          if(!r||r.ok===false)throw new Error((r&&r.error)||(teng==='ai'?'AI 没有返回结果':(telabel+' 没有返回结果')));
          if(transQuote!==tq0)return;
          transText=String(r.answer||'').trim();
          ta.textContent=transText||'（没有返回内容）';
        }).catch(function(e){
          if(transQuote!==tq0)return;
          ta.textContent='翻译失败：'+((e&&e.message)||e)+(teng==='ai'?'':'\n可改选其他翻译引擎，或切换为「AI 模型」重试。');
        }).then(function(){
          window.__litTransBusy=false;
          if(tbtn){tbtn.disabled=false;tbtn.textContent='翻译'}
        });
      });
      return}
    if(a==='transclose'){show('litTrans',false);transText='';transQuote='';return}
    if(a==='transcopy'){
      if(!transText){statusMsg('还没有可复制的译文',true);return}
      if(navigator.clipboard&&navigator.clipboard.writeText){
        navigator.clipboard.writeText(transText).then(function(){statusMsg('译文已复制')},function(){statusMsg('复制失败，请手动选中译文复制',true)});
      }else{statusMsg('复制失败，请手动选中译文复制',true)}
      return}
    if(a==='verify'){if(api()&&api().open_standalone)api().open_standalone(PMID);return}
    if(a==='pubmed'){if(api()&&api().open_pubmed)api().open_pubmed(PMID);return}
    if(a==='extracted'){if(api()&&api().open_extracted)api().open_extracted(PMID);return}
    if(a==='zot'){
      if(api()&&api().push_zotero){statusMsg('正在推送到 Zotero…');
        api().push_zotero(PMID).then(function(r){
          statusMsg(r&&r.ok?'已推送到 Zotero':'推送失败：'+((r&&r.error)||'未知错误'),!(r&&r.ok));
        }).catch(function(e){statusMsg('推送失败：'+e,true)});
      }return}
  });
  document.getElementById('litQuestion').addEventListener('keydown',function(e){
    if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();
      document.querySelector('[data-a="send"]').click()}
  });
  var notesSig='';
  function syncNotes(force){
    if(!api()||!api().get_notes)return;
    Promise.resolve(api().get_notes(PMID)).then(function(r){
      if(!r||!r.ok)return;
      var fresh=(r.notes||[]).slice();
      var pendKeys=Object.keys(pending);
      /* 尚未确认落盘的本地改动优先：不能被服务端旧数据（或空列表）覆盖掉 */
      if(pendKeys.length){
        var byId={};fresh.forEach(function(n){byId[n.id]=n});
        pendKeys.forEach(function(k){var pn=pending[k];if(!pn)return;var old=byId[pn.id];
          if(!old||(pn.ts||0)>=(old.ts||0))byId[pn.id]=pn});
        fresh=Object.keys(byId).map(function(k){return byId[k]});
      }
      var key=JSON.stringify(fresh.map(function(n){return [n.id,n.ts||0,n.note||'',n.quote||'',!!n.deleted]}).sort());
      if(!force&&key===notesSig)return;
      notesSig=key;notes=fresh;renderNotes();schedulePaint();
      if(pendKeys.length&&!flushing)flushNotes();
    }).catch(function(){});
  }
  syncNotes(true);
  /* 主界面右侧「我的标注」里的编辑/删除也经同一服务写盘：面板可见时每 2.5s 对账一次；
     部分出版商页面（SPA）会整块重绘正文冲掉高亮，这里顺带检测并补画 */
  setInterval(function(){
    if(document.visibilityState==='visible'&&(box.style.display!=='none'||window.__litSidebar)){
      if(Object.keys(pending).length&&!flushing)flushNotes();
      syncNotes(false);
    }
    if(paintedCount>0&&!document.querySelector('mark.litMk'))schedulePaint();
  },2500);
  if(api()&&api().meta){
    api().meta(PMID).then(function(m){if(m)document.getElementById('litMeta').textContent=
      [m.journal,m.title].filter(Boolean).join(' · ').slice(0,110)}).catch(function(){});
  }
  /* 宿主（主窗口标注栏顶部的「阅读助手」）经 CDP 读选区 / 正文，或触发重画、定位高亮 */
  window.__litSel=function(){
    try{var s=window.getSelection(),t=(s&&!s.isCollapsed)?String(s).trim():'';if(t){lastSel=t;return t}}catch(e){}
    return lastSel||'';
  };
  window.__litClearSel=function(){
    try{lastSel='';var s=window.getSelection();if(s&&s.removeAllRanges)s.removeAllRanges()}catch(e){}
    return true;
  };
  window.__litCtx=function(){try{return fullText().slice(0,12000)}catch(e){return ''}};
  window.__litSyncNow=function(){try{syncNotes(true)}catch(e){}};
  window.__litGoto=function(id){
    try{
      var sid=String(id==null?'':id).replace(/"/g,'');
      if(!sid)return false;
      var s='mark.litMk[data-lit-id="'+sid+'"]';
      var ms=document.querySelectorAll(s);
      if(!ms.length){paintMarks();ms=document.querySelectorAll(s)}
      if(!ms.length)return false;
      locateMark(sid);return true;
    }catch(e){return false}
  };
  if(window.__litEmbedded){
    /* 内嵌模式：阅读助手界面在主窗口右侧「标注栏」顶部（由主页面渲染），
       本页不再放浮动面板和胶囊，只负责原文高亮与提供选区/正文 */
    window.__litSidebar=true;
    box.style.display='none';
  }
  return 'ok';
})();
"""
