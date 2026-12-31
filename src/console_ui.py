"""首次启动向导 + 设置中心（注入到简报主页面，纯静态字符串，避免与 f-string 花括号冲突）。

包含三部分：
  CONSOLE_CSS  样式（沿用页面主题变量 --card/--ink/--line/--accent，自动适配深浅色）
  CONSOLE_HTML 向导与设置两个弹层
  CONSOLE_JS   交互逻辑：读取 /api/setup/state，五步向导、设置页签（基本/课题/AI/同步/Zotero）、切换数据根后等待重启
"""

CONSOLE_CSS = r"""
/* ---------- 首次向导 / 设置中心 ---------- */
.sw-mask{position:fixed;inset:0;z-index:220;background:rgba(8,18,22,.46);backdrop-filter:blur(3px);
  display:flex;align-items:center;justify-content:center;padding:22px}
.sw-mask[hidden]{display:none}
.sw-card{width:min(680px,100%);max-height:calc(100vh - 44px);overflow:auto;background:var(--card);color:var(--ink);
  border:1px solid var(--line);border-radius:18px;box-shadow:0 24px 60px rgba(6,20,26,.34);padding:20px 22px 16px}
.sw-card.sw-wide{width:min(760px,100%)}
.sw-head{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.sw-head b{font-size:17px;letter-spacing:.2px}
.sw-step,.sw-ver{font-size:12px;color:var(--ink-3);margin-left:auto}
.sw-x{border:1px solid var(--line);background:transparent;color:var(--ink-2);border-radius:9px;width:30px;height:30px;
  cursor:pointer;font-size:14px}
.sw-x:hover{background:var(--bg-2)}
.sw-dots{display:flex;gap:6px;margin:2px 0 12px}
.sw-dots span{flex:1;height:4px;border-radius:4px;background:var(--line)}
.sw-dots span.done{background:var(--accent);opacity:.55}
.sw-dots span.on{background:var(--accent)}
.sw-body h3{margin:4px 0 6px;font-size:15.5px}
.sw-p{margin:0 0 10px;font-size:13.2px;line-height:1.7;color:var(--ink-2)}
.sw-note{margin:10px 0 0;font-size:12px;line-height:1.65;color:var(--ink-3)}
.sw-lab{display:block;font-size:12.5px;color:var(--ink-2);margin:9px 0 0}
.sw-lab input,.sw-lab textarea{display:block;width:100%;margin-top:5px;padding:8px 10px;font-size:13.5px;
  color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:10px;font-family:inherit;outline:none}
.sw-inline{display:flex;gap:8px;align-items:center;margin-top:5px}
.sw-inline input{margin-top:0;flex:1;min-width:0}
.sw-inline .sw-mini{height:36px;flex:0 0 auto}
.sw-topic .sw-mini.sw-del-ok{border-color:var(--danger);color:var(--danger)}
.sw-fs-card{width:min(620px,100%)}
.sw-fs-roots{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 8px;min-height:0}
.sw-fs-path{display:flex;gap:8px;align-items:center;margin:2px 0 8px}
.sw-fs-path input{flex:1;min-width:0;height:36px;padding:0 10px;font-size:13px;color:var(--ink);background:var(--bg);
  border:1px solid var(--line);border-radius:10px;font-family:inherit;outline:none}
.sw-fs-path input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.sw-fs-path .sw-mini{height:36px;flex:0 0 auto}
.sw-fs-list{border:1px solid var(--line-2);border-radius:11px;background:var(--bg);height:min(300px,42vh);overflow:auto;padding:4px}
.sw-fs-item{display:flex;align-items:center;gap:8px;width:100%;text-align:left;border:none;background:transparent;color:var(--ink);
  padding:7px 9px;border-radius:8px;font-size:13px;cursor:pointer;font-family:inherit}
.sw-fs-item:hover{background:var(--accent-bg);color:var(--accent-ink)}
.sw-fs-item .ico{color:var(--accent);flex:0 0 auto}
.sw-fs-item .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sw-fs-empty{padding:16px 10px;text-align:center;color:var(--ink-3);font-size:12.5px}
.sw-fs-new{display:flex;gap:8px;align-items:center;margin-top:10px}
.sw-fs-new input{flex:1;min-width:0;height:34px;padding:0 10px;font-size:13px;color:var(--ink);background:var(--bg);
  border:1px solid var(--line);border-radius:10px;font-family:inherit;outline:none}
.sw-fs-new .sw-mini{height:34px;flex:0 0 auto}
.sw-fs-chk{display:flex;align-items:center;gap:7px;font-size:12.8px;color:var(--ink-2);margin:9px 0 0;cursor:pointer}
.sw-fs-chk[hidden]{display:none}
.sw-lab input:focus,.sw-lab textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--ring)}
.sw-lab textarea{resize:vertical;line-height:1.6}
.sw-check{display:flex;align-items:center;gap:8px;font-size:13.2px;color:var(--ink);margin:6px 0 4px;cursor:pointer}
.sw-hint{margin:6px 0 0;font-size:12px;color:var(--ink-3);line-height:1.6;word-break:break-all}
.sw-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px}
.sw-grow{flex:1}
.sw-foot{display:flex;align-items:center;gap:8px;margin-top:16px;padding-top:12px;border-top:1px solid var(--line-2)}
.sw-primary{height:36px;padding:0 16px;border-radius:10px;border:1px solid var(--accent);background:var(--accent);
  color:#fff;font-size:13.5px;font-weight:640;cursor:pointer}
.sw-primary:hover{filter:brightness(1.06)}
.sw-primary:disabled,.sw-ok:disabled,.sw-mini:disabled{opacity:.5;cursor:default}
.sw-ok{height:34px;padding:0 14px;border-radius:10px;border:1px solid var(--accent);background:var(--accent-bg);
  color:var(--accent-ink);font-size:13px;font-weight:620;cursor:pointer}
.sw-mini{height:34px;padding:0 12px;border-radius:10px;border:1px solid var(--line);background:var(--card);
  color:var(--ink-2);font-size:12.8px;cursor:pointer}
.sw-mini:hover{background:var(--bg-2)}
.sw-msg{font-size:12.5px;color:var(--ink-3)}
.sw-msg.ok{color:var(--accent-ink)}
.sw-msg.err{color:var(--danger)}
.sw-seg{display:flex;gap:0;border:1px solid var(--line);border-radius:11px;overflow:hidden;margin:6px 0 4px}
.sw-seg button{flex:1;height:36px;border:none;background:transparent;color:var(--ink-2);font-size:12.8px;cursor:pointer;padding:0 8px}
.sw-seg button.on{background:var(--accent-bg);color:var(--accent-ink);font-weight:650}
.sw-topics{display:flex;flex-direction:column;gap:6px;margin:4px 0 2px}
.sw-topic{display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--line-2);border-radius:10px;
  background:var(--bg);font-size:13px}
.sw-topic b{font-weight:620}
.sw-topic .sw-focus{color:var(--ink-3);font-size:11.8px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap}
.sw-tag{font-size:11px;padding:1px 7px;border-radius:999px;background:var(--slate-bg);color:var(--ink-2);flex:0 0 auto}
.sw-tag.pri{background:var(--accent-bg);color:var(--accent-ink)}
.sw-topic .sw-mini{height:28px;padding:0 9px;font-size:12px;flex:0 0 auto}
.sw-zot{font-size:13px;line-height:1.7;padding:10px 12px;border:1px solid var(--line-2);border-radius:10px;background:var(--bg);color:var(--ink-2)}
.sw-zot b{color:var(--ink)}
.sw-done-box{margin-top:12px;padding:11px 13px;border-radius:11px;background:var(--accent-bg);color:var(--accent-ink);
  display:flex;flex-direction:column;gap:3px;font-size:12.8px;line-height:1.65}
.sw-tabs{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin:2px 0 12px;padding-bottom:8px}
.sw-tabs button{border:1px solid transparent;background:transparent;color:var(--ink-2);border-radius:9px;height:32px;
  padding:0 12px;font-size:13px;cursor:pointer}
.sw-tabs button.on{background:var(--accent-bg);color:var(--accent-ink);font-weight:640;border-color:var(--accent)}
.sw-pane[hidden]{display:none}
.sw-restart{position:fixed;inset:0;z-index:260;background:rgba(8,18,22,.72);color:#fff;display:flex;align-items:center;
  justify-content:center;flex-direction:column;gap:10px;font-size:14px;text-align:center;padding:24px}
.sw-restart[hidden]{display:none}
.sw-restart small{opacity:.8;font-size:12.5px;line-height:1.7;max-width:420px}
@media (max-width:760px){
  .sw-card{padding:16px 14px 12px;border-radius:14px}
  .sw-seg{flex-direction:column}
  .sw-foot{flex-wrap:wrap}
}
"""

CONSOLE_HTML = r"""
<div class="sw-mask" id="swWiz" hidden role="dialog" aria-modal="true" aria-label="初次设置向导">
  <div class="sw-card">
    <div class="sw-head"><b>欢迎使用 拾微 · 文献助手</b><span class="sw-step" id="swWizStepLabel">第 1 / 5 步</span></div>
    <div class="sw-dots" id="swWizDots"><span></span><span></span><span></span><span></span><span></span></div>
    <div class="sw-body">
      <section data-swstep="1">
        <h3>① 数据保存在哪里</h3>
        <p class="sw-p">配置、文献库、简报、标注和同步状态都放在「数据目录」。默认位于当前用户的本地应用数据目录，也可以改到网盘同步文件夹或 U 盘。</p>
        <label class="sw-lab">数据目录<span class="sw-inline"><input id="swDataRoot" type="text" spellcheck="false" autocomplete="off"><button type="button" class="sw-mini" id="swDataRootBrowse" title="浏览电脑上的文件夹">浏览…</button></span></label>
        <p class="sw-hint" id="swDataRootHint"></p>
        <div class="sw-row"><button type="button" class="sw-mini" id="swDataRootDefault">恢复默认位置</button></div>
        <p class="sw-note">修改目录后程序会自动重启，并在新目录写入示例配置、示例简报与期刊指标缓存；原有目录中的文件不会被删除。</p>
      </section>
      <section data-swstep="2" hidden>
        <h3>② 你的研究课题</h3>
        <p class="sw-p">课题是你想长期追踪的一个研究方向：简报按课题分栏目，AI 的相关性评分与摘要也以课题为准。这里不预置任何课题，请按自己的研究方向添加。</p>
        <div class="sw-topics" id="swTopics"></div>
        <div id="swTopicEmpty" hidden>
          <p class="sw-hint">完成向导后，在页面右上角点「✦ AI 助手」→「课题助手」→「＋ 新增课题」即可添加（不需要 AI 模型）。添加时一般只需要填写四项：</p>
          <p class="sw-hint">· <b>显示名称</b>：在简报与章节标题上显示的名字；<br>· <b>课题代号</b>：英文小写字母、数字或下划线，用来区分不同课题；<br>· <b>关注点</b>：用一两句话说明你想关注的对象、机制或应用场景，AI 据此判断文献相关性；<br>· <b>主要内容</b>：最能代表该方向的关键词（同义词用逗号隔开；中文或英文均可，保存或预览时会自动转成英文），系统会自动生成检索式。</p>
          <p class="sw-hint">保存后回到页面点「立即收集文献并刷新简报」，就会按你的课题收集文献并生成对应栏目。之后随时可以在「设置 → 课题管理」或「课题助手」里增删改课题。</p>
        </div>
        <div id="swTopicForm" hidden>
          <label class="sw-lab">主课题显示名<input id="swPrimaryLabel" type="text" maxlength="24" autocomplete="off" placeholder="给自己的研究方向起一个简短名字"></label>
          <label class="sw-lab">主课题关注点（用于 AI 相关性评分与检索方向）<textarea id="swPrimaryFocus" rows="3" maxlength="500" placeholder="用一两句话说明：你的研究对象、关键机制或应用场景，以及想从哪些角度切入"></textarea></label>
          <div class="sw-row"><button type="button" class="sw-ok" id="swTopicSave">保存主课题修改</button><span class="sw-msg" id="swTopicMsg"></span></div>
        </div>
        <p class="sw-note">检索关键词、限定词、文献类型与新增补充课题，都在「✦ AI 助手 → 课题助手」里设置：可以点「＋ 新增课题」手动填写，也可以描述研究方向让 AI 整理成方案后保存（需要先配置 AI 模型）。</p>
      </section>
      <section data-swstep="3" hidden>
        <h3>③ AI 模型</h3>
        <p class="sw-p">以下 AI 模型为可选项：不配置也能完成向导，收集文献、浏览简报、标注与翻译（默认微软翻译）均可正常使用；需要 AI 摘要、问答与课题方案时再填写在线模型（OpenAI 兼容接口，例如 DeepSeek、智谱等）：</p>
        <div id="swAiOpenai">
          <label class="sw-lab">接口地址（Base URL）<input id="swBaseUrl" type="text" placeholder="https://api.deepseek.com/v1" autocomplete="off" spellcheck="false"></label>
          <label class="sw-lab">API Key<input id="swKey" type="password" placeholder="sk-..." autocomplete="new-password"></label>
          <label class="sw-lab">模型名<input id="swModel" type="text" placeholder="deepseek-chat" autocomplete="off" spellcheck="false"></label>
        </div>
        <div class="sw-row"><button type="button" class="sw-ok" id="swAiSave">保存并测试连接</button><span class="sw-msg" id="swAiMsg"></span></div>
        <p class="sw-note">也可以先跳过，稍后在「设置 → AI 模型」或 AI 助手右上角 ⚙ 里设置。未配置模型时，收集文献、浏览简报与标注仍可正常使用，只是不生成 AI 摘要与回答。</p>
      </section>
      <section data-swstep="4" hidden>
        <h3>④ 多设备同步（可选）</h3>
        <p class="sw-p">把同步目录放进 OneDrive / 坚果云 / 华为云盘的同步文件夹，另一台电脑就能共用简报、标记与标注；单机使用可直接跳过。</p>
        <label class="sw-check"><input type="checkbox" id="swCloudOn"> 启用云同步</label>
        <label class="sw-lab">同步目录<span class="sw-inline"><input id="swCloudDir" type="text" spellcheck="false" autocomplete="off"><button type="button" class="sw-mini" id="swCloudBrowse" title="浏览电脑上的文件夹">浏览…</button></span></label>
        <p class="sw-hint" id="swCloudHint"></p>
        <div class="sw-row"><button type="button" class="sw-ok" id="swCloudSave">保存同步设置</button><span class="sw-msg" id="swCloudMsg"></span></div>
        <p class="sw-note">可留空并跳过；之后在「设置 → 同步」里随时开启或修改。同步目录名建议使用 ShiweiSync。</p>
      </section>
      <section data-swstep="5" hidden>
        <h3>⑤ Zotero 与完成</h3>
        <p class="sw-p">精读时点「纳入 Zotero」会把文献推送到本机 Zotero（需 Zotero 7+ 并允许本地 API 通信），文献归入「拾微 / 课题」集合。此项可选。</p>
        <div class="sw-zot" id="swZot">正在检测 Zotero…</div>
        <div class="sw-row"><button type="button" class="sw-mini" id="swZotCheck">重新检测 Zotero</button></div>
        <div class="sw-done-box"><b>准备就绪</b><span>点「完成并进入主界面」后，先在「✦ AI 助手 → 课题助手」里点「＋ 新增课题」填写你的研究主题，再点「立即收集文献并刷新简报」，就会按你的课题收集文献并生成第一期简报。</span></div>
      </section>
    </div>
    <div class="sw-foot">
      <button type="button" class="sw-mini" id="swWizPrev">上一步</button>
      <span class="sw-grow"></span>
      <button type="button" class="sw-mini" id="swWizSkip">跳过向导</button>
      <button type="button" class="sw-primary" id="swWizNext">下一步</button>
    </div>
  </div>
</div>

<div class="sw-mask" id="swSet" hidden role="dialog" aria-modal="true" aria-label="设置中心">
  <div class="sw-card sw-wide">
    <div class="sw-head"><b>设置</b><span class="sw-ver" id="swVer"></span><button type="button" class="sw-x" id="swSetClose" aria-label="关闭设置">✕</button></div>
    <div class="sw-tabs" id="swSetTabs">
      <button type="button" data-swtab="basic" class="on">基本</button>
      <button type="button" data-swtab="topics">课题管理</button>
      <button type="button" data-swtab="ai">AI 模型</button>
      <button type="button" data-swtab="cloud">同步</button>
      <button type="button" data-swtab="zotero">Zotero</button>
    </div>
    <div class="sw-pane" data-swpane="basic">
      <label class="sw-lab">当前数据目录<span class="sw-inline"><input id="swSetDataRoot" type="text" spellcheck="false" autocomplete="off"><button type="button" class="sw-mini" id="swSetDataRootBrowse" title="浏览电脑上的文件夹">浏览…</button></span></label>
      <p class="sw-hint" id="swSetDataRootHint"></p>
      <div class="sw-row"><button type="button" class="sw-ok" id="swSetDataRootSave">应用并重启</button><button type="button" class="sw-mini" id="swSetWizard">重新打开首次向导</button><span class="sw-msg" id="swSetDataRootMsg"></span></div>
      <p class="sw-note">修改数据目录后程序会自动重启并载入新目录中的配置与简报；原目录文件保留不动。</p>
    </div>
    <div class="sw-pane" data-swpane="topics" hidden>
      <p class="sw-p">主课题决定简报重点、收集顺序与 AI 相关性评分。点「设为主课题」可把任意课题切换为主课题（原主课题自动改为补充课题）；所有课题都可以删除，但至少保留一个。点「编辑」会打开课题助手并载入该课题，可修改检索关键词、章节导语等内容。新增课题或修改课题都不依赖 AI 模型：在课题助手点「＋ 新增课题」手动填写即可保存，之后点「立即收集文献并刷新简报」会生成对应的新简报栏目。</p>
      <div class="sw-topics" id="swSetTopics"></div>
      <div class="sw-row"><button type="button" class="sw-primary" id="swOpenTopicAssistant">打开课题助手</button><span class="sw-msg" id="swSetTopicsMsg"></span></div>
    </div>
    <div class="sw-pane" data-swpane="ai" hidden>
      <p class="sw-p">AI 摘要、问答与课题方案使用在线模型（OpenAI 兼容接口，例如 DeepSeek、智谱等）。API Key 加密保存在本机，不会同步到其他设备。</p>
      <div class="sw-row"><button type="button" class="sw-primary" id="swOpenAiSet">打开 AI 模型设置</button></div>
    </div>
    <div class="sw-pane" data-swpane="cloud" hidden>
      <label class="sw-check"><input type="checkbox" id="swSetCloudOn"> 启用云同步</label>
      <label class="sw-lab">同步目录<span class="sw-inline"><input id="swSetCloudDir" type="text" spellcheck="false" autocomplete="off"><button type="button" class="sw-mini" id="swSetCloudBrowse" title="浏览电脑上的文件夹">浏览…</button></span></label>
      <p class="sw-hint" id="swSetCloudHint"></p>
      <div class="sw-row"><button type="button" class="sw-ok" id="swSetCloudSave">保存</button><button type="button" class="sw-mini" id="swSetCloudSync">立即同步</button><span class="sw-msg" id="swSetCloudMsg"></span></div>
      <p class="sw-note">同步目录建议放在网盘（OneDrive / 坚果云 / 华为云盘）的同步文件夹中；同一台电脑上的多个数据目录也可以指向同一目录做备份与迁移。</p>
    </div>
    <div class="sw-pane" data-swpane="zotero" hidden>
      <div class="sw-zot" id="swSetZot">正在检测 Zotero…</div>
      <div class="sw-row"><button type="button" class="sw-mini" id="swSetZotCheck">重新检测</button></div>
      <p class="sw-note">无需安装额外插件：拾微 通过 Zotero 自带的本地 API（127.0.0.1:23119）推送文献，首次推送时在 Zotero 弹窗里选择 Always Allow 即可；文献会归入「拾微 / 课题」集合。</p>
    </div>
  </div>
</div>

<div class="sw-mask" id="swFs" hidden role="dialog" aria-modal="true" aria-label="选择文件夹">
  <div class="sw-card sw-fs-card">
    <div class="sw-head"><b id="swFsTitle">选择文件夹</b><button type="button" class="sw-x" id="swFsClose" aria-label="关闭">✕</button></div>
    <div class="sw-fs-roots" id="swFsRoots"></div>
    <div class="sw-fs-path">
      <button type="button" class="sw-mini" id="swFsUp" title="上一级">↑ 上一级</button>
      <input id="swFsPath" type="text" spellcheck="false" autocomplete="off" placeholder="输入或粘贴文件夹路径后按 Enter">
      <button type="button" class="sw-mini" id="swFsGo">转到</button>
    </div>
    <div class="sw-fs-list" id="swFsList"></div>
    <label class="sw-fs-chk" id="swFsAppendWrap" hidden><input type="checkbox" id="swFsAppend" checked> <span id="swFsAppendText"></span></label>
    <div class="sw-fs-new">
      <input id="swFsNew" type="text" maxlength="60" placeholder="新建子文件夹名称" autocomplete="off">
      <button type="button" class="sw-mini" id="swFsMkdir">新建文件夹</button>
    </div>
    <div class="sw-row"><span class="sw-msg" id="swFsMsg"></span></div>
    <div class="sw-foot"><span class="sw-grow"></span>
      <button type="button" class="sw-mini" id="swFsCancel">取消</button>
      <button type="button" class="sw-primary" id="swFsPick">选择当前文件夹</button>
    </div>
  </div>
</div>

<div class="sw-restart" id="swRestart" hidden>
  <b>正在切换数据目录并重启…</b>
  <small id="swRestartMsg">程序会自动关闭当前窗口并重新打开，请稍候。若长时间无响应，请手动关闭窗口后重新双击「拾微」。</small>
</div>
"""

CONSOLE_JS = r"""
(function () {
  'use strict';
  var C = window.__litConsole;
  if (!C) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.from((r || document).querySelectorAll(s)); };
  var esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  function isLocalPage() {
    try {
      return location.protocol === 'file:' || location.hostname === '127.0.0.1' || location.hostname === 'localhost';
    } catch (e) { return false; }
  }
  function req(path, body) {
    if (!C.syncBase) return Promise.reject(new Error('本机服务未连接，请确认「拾微」已打开'));
    var opts = { cache: 'no-store' };
    if (body !== undefined) {
      opts.method = 'POST';
      opts.headers = { 'Content-Type': 'text/plain' };
      opts.body = JSON.stringify(body);
    }
    return C.apiFetch(C.syncBase + path, opts).then(function (r) {
      return r.json().catch(function () { throw new Error('服务返回异常（HTTP ' + r.status + '）'); });
    });
  }
  function setMsg(el, text, cls) {
    if (!el) return;
    el.textContent = text || '';
    el.className = 'sw-msg' + (cls ? ' ' + cls : '');
  }
  function zotText(z) {
    z = z || {};
    if (z.running && z.local_api) {
      return '<b>Zotero 已连接</b>（' + esc(z.version || '未知版本') + '）' + (z.authorized ? '，已授权，可直接推送。' : '；首次推送时请在 Zotero 弹窗选择 Always Allow。');
    }
    if (z.running && !z.local_api) {
      return '<b>检测到 Zotero，但本地 API 未启用。</b>请在 Zotero → 设置 → 高级 → 勾选「允许其他应用程序与本机 Zotero 通信」，然后重启 Zotero。此项可选，可先跳过。';
    }
    return '<b>未检测到 Zotero。</b>需要时请先打开 Zotero 桌面端（7.0 及以上版本），再点「重新检测」。此项可选，可先跳过。';
  }

  var state = null, aiSettings = null;

  function loadState() {
    return req('/api/setup/state').then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '读取状态失败');
      state = d;
      var ver = $('#swVer');
      if (ver) ver.textContent = (d.app_zh || '拾微') + ' v' + (d.version || '');
      return d;
    });
  }

  /* ---------------- 重启等待 ---------------- */
  function restartWait() {
    var box = $('#swRestart');
    if (box) box.hidden = false;
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      if (tries > 45) {
        clearInterval(timer);
        var m = $('#swRestartMsg');
        if (m) m.textContent = '重启超时：请手动关闭当前窗口，再重新双击桌面上的「拾微」快捷方式。';
        return;
      }
      fetch((C.syncBase || '') + '/api/setup/state', { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (d && d.ok && d.data_root) { clearInterval(timer); location.reload(); }
        })
        .catch(function () {});
    }, 1500);
  }

  /* ---------------- 目录浏览选择器（存储路径图形化选择） ---------------- */
  var fsState = { path: '', parent: '', cb: null, appendName: '' };
  function fsMsg(text, cls) { setMsg($('#swFsMsg'), text, cls); }
  function fsRender(d) {
    var list = $('#swFsList');
    fsState.path = d.path || '';
    fsState.parent = d.parent || '';
    $('#swFsPath').value = fsState.path;
    var roots = d.roots || [];
    $('#swFsRoots').innerHTML = roots.map(function (r) {
      return '<button type="button" class="sw-mini" data-fsroot="' + esc(r.path) + '">' + esc(r.name) + '</button>';
    }).join('');
    $('#swFsUp').disabled = !fsState.parent && !fsState.path;
    var dirs = d.dirs || [];
    if (d.root_list) {
      list.innerHTML = '<div class="sw-fs-empty">请选择一个磁盘，或在上方输入文件夹路径后点「转到」</div>';
    } else if (!dirs.length) {
      list.innerHTML = '<div class="sw-fs-empty">这个文件夹下没有子文件夹，可直接点「选择当前文件夹」</div>';
    } else {
      list.innerHTML = dirs.map(function (x) {
        return '<button type="button" class="sw-fs-item" data-fsdir="' + esc(x.path) + '" title="' + esc(x.path) + '">' +
          '<span class="ico">📁</span><span class="nm">' + esc(x.name) + '</span></button>';
      }).join('');
    }
    $('#swFsPick').disabled = !fsState.path;
    if (fsState.appendName) {
      $('#swFsAppendWrap').hidden = false;
      $('#swFsAppendText').textContent = '使用所选目录下的 ' + fsState.appendName + ' 子文件夹（推荐；已在该文件夹内则不重复追加）';
    } else {
      $('#swFsAppendWrap').hidden = true;
    }
  }
  function fsLoad(path) {
    fsMsg('读取中…', '');
    return req('/api/fs/list?path=' + encodeURIComponent(path || '')).then(function (d) {
      if (!d || !d.ok) {
        fsMsg((d && d.error) || '读取失败', 'err');
        if (d && d.path) { fsState.path = d.path; $('#swFsPath').value = d.path; }
        return;
      }
      fsMsg(d.note || '', '');
      fsRender(d);
    }).catch(function (e) { fsMsg('读取失败：' + ((e && e.message) || e), 'err'); });
  }
  function openFsPicker(opts) {
    opts = opts || {};
    fsState.cb = opts.onPick || null;
    fsState.appendName = opts.appendName || '';
    $('#swFsTitle').textContent = opts.title || '选择文件夹';
    fsState.path = ''; fsState.parent = '';
    $('#swFsList').innerHTML = '';
    $('#swFsPick').disabled = true;
    fsMsg('', '');
    $('#swFs').hidden = false;
    fsLoad(String(opts.initial || '').trim());
  }
  function closeFsPicker() { $('#swFs').hidden = true; fsState.cb = null; }
  function fsChosenPath() {
    var p = fsState.path;
    if (!p) return '';
    var an = fsState.appendName;
    if (an && $('#swFsAppend') && $('#swFsAppend').checked) {
      var base = p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || '';
      if (base.toLowerCase() !== an.toLowerCase()) {
        p = p.replace(/[\\/]+$/, '') + '\\' + an;
      }
    }
    return p;
  }
  $('#swFsList').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-fsdir]');
    if (b) fsLoad(b.dataset.fsdir);
  });
  $('#swFsRoots').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-fsroot]');
    if (b) fsLoad(b.dataset.fsroot);
  });
  $('#swFsUp').addEventListener('click', function () {
    if (fsState.parent) fsLoad(fsState.parent);
    else if (fsState.path) fsLoad('');
  });
  $('#swFsGo').addEventListener('click', function () { fsLoad($('#swFsPath').value.trim()); });
  $('#swFsPath').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); fsLoad($('#swFsPath').value.trim()); }
  });
  $('#swFsMkdir').addEventListener('click', function () {
    var name = $('#swFsNew').value.trim();
    if (!fsState.path) { fsMsg('请先进入一个磁盘或文件夹，再新建子文件夹', 'err'); return; }
    if (!name) { fsMsg('请填写新文件夹名称', 'err'); return; }
    req('/api/fs/mkdir', { path: fsState.path, name: name }).then(function (d) {
      if (!d || !d.ok) { fsMsg((d && d.error) || '新建失败', 'err'); return; }
      $('#swFsNew').value = '';
      fsMsg('已新建文件夹：' + d.name, 'ok');
      fsLoad(d.path);
    }).catch(function (e) { fsMsg('新建失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swFsPick').addEventListener('click', function () {
    var p = fsChosenPath();
    if (!p) return;
    var cb = fsState.cb;
    closeFsPicker();
    if (cb) cb(p);
  });
  $('#swFsCancel').addEventListener('click', closeFsPicker);
  $('#swFsClose').addEventListener('click', closeFsPicker);
  $('#swFs').addEventListener('click', function (e) { if (e.target === $('#swFs')) closeFsPicker(); });
  $('#swDataRootBrowse').addEventListener('click', function () {
    openFsPicker({ title: '选择数据目录', initial: $('#swDataRoot').value.trim(), appendName: 'ShiweiData',
      onPick: function (p) { $('#swDataRoot').value = p; setMsg($('#swDataRootHint'), '已选择：' + p + '（点「下一步」应用并重启）', ''); } });
  });
  $('#swCloudBrowse').addEventListener('click', function () {
    openFsPicker({ title: '选择同步目录', initial: $('#swCloudDir').value.trim(), appendName: 'ShiweiSync',
      onPick: function (p) { $('#swCloudDir').value = p; setMsg($('#swCloudHint'), '已选择同步目录：' + p, ''); } });
  });
  $('#swSetDataRootBrowse').addEventListener('click', function () {
    openFsPicker({ title: '选择数据目录', initial: $('#swSetDataRoot').value.trim(), appendName: 'ShiweiData',
      onPick: function (p) { $('#swSetDataRoot').value = p; setMsg($('#swSetDataRootMsg'), '已选择：' + p + '（点「应用并重启」生效）', ''); } });
  });
  $('#swSetCloudBrowse').addEventListener('click', function () {
    openFsPicker({ title: '选择同步目录', initial: $('#swSetCloudDir').value.trim(), appendName: 'ShiweiSync',
      onPick: function (p) { $('#swSetCloudDir').value = p; setMsg($('#swSetCloudMsg'), '已选择同步目录：' + p + '（点「保存」生效）', ''); } });
  });

  /* ---------------- 首次向导 ---------------- */
  var wizStep = 1, wizProvider = 'openai';
  var WIZ_TOTAL = 5;

  function wizPaint() {
    $$('#swWiz section[data-swstep]').forEach(function (s) { s.hidden = Number(s.dataset.swstep) !== wizStep; });
    $$('#swWizDots span').forEach(function (d, i) {
      d.className = i + 1 === wizStep ? 'on' : (i + 1 < wizStep ? 'done' : '');
    });
    $('#swWizStepLabel').textContent = '第 ' + wizStep + ' / ' + WIZ_TOTAL + ' 步';
    $('#swWizPrev').disabled = wizStep <= 1;
    $('#swWizNext').textContent = wizStep >= WIZ_TOTAL ? '完成并进入主界面' : '下一步';
  }
  function wizGo(n, persist) {
    wizStep = Math.max(1, Math.min(WIZ_TOTAL, n));
    wizPaint();
    if (persist !== false) req('/api/setup/progress', { step: wizStep }).catch(function () {});
  }
  function primaryTopic() {
    var ts = (state && state.topics) || [];
    return ts.filter(function (t) { return t.role === 'primary'; })[0] || ts[0] || null;
  }
  var swDelPending = '';
  function topicListHtml(ts, withEdit) {
    if (!ts.length) return '<div class="sw-hint">' + (withEdit ? '还没有课题：点下方「打开课题助手」→「＋ 新增课题」即可添加（不需要 AI 模型）。' : '还没有课题。') + '</div>';
    return ts.map(function (t) {
      var pri = t.role === 'primary';
      var nm = esc(t.name);
      var acts = '';
      if (withEdit) {
        acts += '<button type="button" class="sw-mini" data-swedit="' + nm + '">编辑</button>';
        if (!pri) {
          acts += '<button type="button" class="sw-mini" data-swpri="' + nm + '" title="把该课题设为主课题（决定简报重点与收集顺序）">设为主课题</button>';
        }
        if (swDelPending === t.name) {
          acts += '<button type="button" class="sw-mini sw-del-ok" data-swdelok="' + nm + '">确认删除</button>' +
                  '<button type="button" class="sw-mini" data-swdeldel="1">取消</button>';
        } else if (ts.length > 1) {
          acts += '<button type="button" class="sw-mini" data-swdel="' + nm + '" title="删除该课题（删除前会自动备份）">删除</button>';
        } else {
          acts += '<span class="sw-msg">至少保留一个课题</span>';
        }
      }
      return '<div class="sw-topic"><b>' + esc(t.label) + '</b>' +
        '<span class="sw-tag' + (pri ? ' pri' : '') + '">' + (pri ? '主课题' : '补充课题') + '</span>' +
        '<span class="sw-focus">' + esc(t.focus || '') + '</span>' + acts +
        '</div>';
    }).join('');
  }
  function wizFill() {
    if (!state) return;
    $('#swDataRoot').value = state.data_root || '';
    $('#swDataRootHint').textContent = '默认位置：' + (state.default_data_root || '—') +
      '　·　引导配置：' + (state.bootstrap || '—');
    $('#swTopics').innerHTML = topicListHtml(state.topics || [], false);
    var pt = primaryTopic();
    if (pt) {
      $('#swPrimaryLabel').value = pt.label || '';
      $('#swPrimaryFocus').value = pt.focus || '';
    } else {
      $('#swPrimaryLabel').value = '';
      $('#swPrimaryFocus').value = '';
    }
    if ($('#swTopicForm')) $('#swTopicForm').hidden = !pt;
    if ($('#swTopicEmpty')) $('#swTopicEmpty').hidden = !!pt;
    // AI 预填
    req('/api/ai/settings').then(function (d) {
      aiSettings = (d && d.settings) || {};
      var s = aiSettings;
      wizSetProv('openai');
      $('#swBaseUrl').value = (s.openai && s.openai.base_url) || '';
      $('#swModel').value = (s.openai && s.openai.model) || '';
      $('#swKey').value = '';
      $('#swKey').placeholder = (s.openai && s.openai.has_key)
        ? ('已保存 ' + ((s.openai && s.openai.key_hint) || '') + '，留空沿用')
        : 'sk-...';
    }).catch(function () {});
    // 云同步预填
    var cl = state.cloud || {};
    $('#swCloudOn').checked = cl.enabled !== false && !!(cl.configured_dir || cl.cloud_dir);
    $('#swCloudDir').value = cl.configured_dir || cl.cloud_dir || cl.suggest_dir || '';
    $('#swCloudHint').textContent = '建议目录：' + (cl.suggest_dir || '—') + '（可改成你自己的网盘同步目录）';
    $('#swZot').innerHTML = zotText(state.zotero);
  }
  function wizSetProv() {
    /* 独立版只保留在线模型（OpenAI 兼容接口），不提供本地模型选项 */
    wizProvider = 'openai';
    if ($('#swAiOpenai')) $('#swAiOpenai').hidden = false;
  }
  function wizAiPayload() {
    var s = aiSettings || {};
    return {
      provider: 'openai',
      temperature: s.temperature != null ? s.temperature : 0.3,
      num_ctx: s.num_ctx != null ? s.num_ctx : 16384,
      openai: { base_url: $('#swBaseUrl').value.trim(), model: $('#swModel').value.trim(), api_key: $('#swKey').value.trim() }
    };
  }
  function openWizard(step) {
    wizFill();
    wizGo(step || (state && state.wizard_step) || 1, false);
    $('#swWiz').hidden = false;
  }
  function closeWizard() { $('#swWiz').hidden = true; }

  $('#swWizSkip').addEventListener('click', function () {
    req('/api/setup/complete', {}).then(function () { closeWizard(); }).catch(function () { closeWizard(); });
  });
  $('#swWizPrev').addEventListener('click', function () { if (wizStep > 1) wizGo(wizStep - 1); });
  $('#swWizNext').addEventListener('click', function () {
    var btn = $('#swWizNext');
    if (btn.disabled) return;
    if (wizStep === 1) {
      var want = $('#swDataRoot').value.trim();
      if (want && want !== state.data_root) {
        btn.disabled = true; btn.textContent = '正在切换…';
        req('/api/setup/data-root', { path: want }).then(function (d) {
          btn.disabled = false; btn.textContent = '下一步';
          if (!d || !d.ok) { setMsg($('#swDataRootHint'), (d && d.error) || '切换失败', 'err'); return; }
          if (d.restart_required) { restartWait(); return; }
          loadState().then(function () { wizFill(); wizGo(2); });
        }).catch(function (e) {
          btn.disabled = false; btn.textContent = '下一步';
          setMsg($('#swDataRootHint'), '切换失败：' + ((e && e.message) || e), 'err');
        });
        return;
      }
      wizGo(2); return;
    }
    if (wizStep < WIZ_TOTAL) { wizGo(wizStep + 1); return; }
    btn.disabled = true; btn.textContent = '正在完成…';
    req('/api/setup/complete', {}).then(function () {
      closeWizard(); location.reload();
    }).catch(function () { btn.disabled = false; wizPaint(); });
  });
  $('#swDataRootDefault').addEventListener('click', function () {
    if (state && state.default_data_root) $('#swDataRoot').value = state.default_data_root;
  });
  $('#swTopicSave').addEventListener('click', function () {
    var btn = $('#swTopicSave'); btn.disabled = true;
    setMsg($('#swTopicMsg'), '正在保存…', '');
    req('/api/setup/topic-primary', { label: $('#swPrimaryLabel').value.trim(), focus: $('#swPrimaryFocus').value.trim() })
      .then(function (d) {
        btn.disabled = false;
        if (!d || !d.ok) { setMsg($('#swTopicMsg'), (d && d.error) || '保存失败', 'err'); return; }
        setMsg($('#swTopicMsg'), '已保存主课题「' + d.label + '」', 'ok');
        loadState().then(function () { state && ($('#swTopics').innerHTML = topicListHtml(state.topics || [], false)); });
      }).catch(function (e) { btn.disabled = false; setMsg($('#swTopicMsg'), '保存失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swAiSave').addEventListener('click', function () {
    var btn = $('#swAiSave'), payload = wizAiPayload();
    if (!payload.openai.base_url || !payload.openai.model) { setMsg($('#swAiMsg'), '请填写接口地址（Base URL）与模型名', 'err'); return; }
    if (!payload.openai.api_key && !(aiSettings && aiSettings.openai && aiSettings.openai.has_key)) {
      setMsg($('#swAiMsg'), '请填写 API Key', 'err'); return;
    }
    btn.disabled = true; setMsg($('#swAiMsg'), '正在保存并测试连接…', '');
    req('/api/ai/settings', payload).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '保存失败');
      aiSettings = d.settings || aiSettings;
      return req('/api/ai/test', payload);
    }).then(function (d) {
      btn.disabled = false;
      if (d && d.ok) setMsg($('#swAiMsg'), d.message || '连接正常，配置已保存', 'ok');
      else setMsg($('#swAiMsg'), '已保存，但连接测试未通过：' + ((d && (d.message || d.error)) || '未知错误'), 'err');
    }).catch(function (e) {
      btn.disabled = false;
      setMsg($('#swAiMsg'), '保存失败：' + ((e && e.message) || e), 'err');
    });
  });
  $('#swCloudSave').addEventListener('click', function () {
    var btn = $('#swCloudSave');
    var payload = { enabled: $('#swCloudOn').checked, cloud_dir: $('#swCloudDir').value.trim() };
    if (payload.enabled && !payload.cloud_dir) { setMsg($('#swCloudMsg'), '启用同步时请填写同步目录', 'err'); return; }
    btn.disabled = true; setMsg($('#swCloudMsg'), '正在保存…', '');
    req('/api/cloud/config', payload).then(function (d) {
      btn.disabled = false;
      if (!d || !d.ok) { setMsg($('#swCloudMsg'), (d && d.error) || '保存失败', 'err'); return; }
      setMsg($('#swCloudMsg'), payload.enabled ? '已保存，正在后台同步' : '已保存（未启用同步）', 'ok');
    }).catch(function (e) { btn.disabled = false; setMsg($('#swCloudMsg'), '保存失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swZotCheck').addEventListener('click', function () {
    $('#swZot').textContent = '正在检测 Zotero…';
    req('/api/zotero/status').then(function (d) {
      $('#swZot').innerHTML = zotText(d);
      if (state) state.zotero = d;
    }).catch(function () { $('#swZot').textContent = '检测失败：本机服务未连接'; });
  });

  /* ---------------- 设置中心 ---------------- */
  function setTab(tab) {
    $$('#swSetTabs button').forEach(function (b) { b.classList.toggle('on', b.dataset.swtab === tab); });
    $$('#swSet [data-swpane]').forEach(function (p) { p.hidden = p.dataset.swpane !== tab; });
  }
  function fillSettings() {
    if (!state) return;
    $('#swSetDataRoot').value = state.data_root || '';
    $('#swSetDataRootHint').textContent = '默认位置：' + (state.default_data_root || '—') + '　·　引导配置：' + (state.bootstrap || '—');
    $('#swSetTopics').innerHTML = topicListHtml(state.topics || [], true);
    var cl = state.cloud || {};
    $('#swSetCloudOn').checked = cl.enabled !== false && !!(cl.configured_dir || cl.cloud_dir);
    $('#swSetCloudDir').value = cl.configured_dir || cl.cloud_dir || cl.suggest_dir || '';
    $('#swSetCloudHint').textContent = '建议目录：' + (cl.suggest_dir || '—') +
      (cl.device ? '　·　本机设备名：' + cl.device : '') + (cl.role ? '　·　角色：' + (cl.role === 'mirror' ? '副本（笔记本）' : '主机') : '');
    $('#swSetZot').innerHTML = zotText(state.zotero);
  }
  function openSettings(tab) {
    swDelPending = '';
    setTab(tab || 'basic');
    $('#swSet').hidden = false;
    loadState().then(fillSettings).catch(function () {});
    req('/api/zotero/status').then(function (d) {
      if (state) state.zotero = d;
      $('#swSetZot').innerHTML = zotText(d);
    }).catch(function () {});
  }
  function closeSettings() { $('#swSet').hidden = true; }
  $('#swSetClose').addEventListener('click', closeSettings);
  $('#swSet').addEventListener('click', function (e) { if (e.target === $('#swSet')) closeSettings(); });
  $('#swSetTabs').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-swtab]');
    if (b) setTab(b.dataset.swtab);
  });
  $('#swSetDataRootSave').addEventListener('click', function () {
    var want = $('#swSetDataRoot').value.trim();
    if (!want || want === state.data_root) { setMsg($('#swSetDataRootMsg'), '目录未改变', ''); return; }
    var btn = $('#swSetDataRootSave'); btn.disabled = true;
    setMsg($('#swSetDataRootMsg'), '正在应用…', '');
    req('/api/setup/data-root', { path: want }).then(function (d) {
      btn.disabled = false;
      if (!d || !d.ok) { setMsg($('#swSetDataRootMsg'), (d && d.error) || '应用失败', 'err'); return; }
      if (d.restart_required) { closeSettings(); restartWait(); return; }
      loadState().then(fillSettings);
    }).catch(function (e) { btn.disabled = false; setMsg($('#swSetDataRootMsg'), '应用失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swSetWizard').addEventListener('click', function () {
    closeSettings();
    loadState().then(function () { openWizard(1); }).catch(function () { openWizard(1); });
  });
  $('#swSetTopics').addEventListener('click', function (e) {
    var b = e.target.closest('button');
    if (!b) return;
    var nm = b.dataset.swedit || b.dataset.swpri || b.dataset.swdel || b.dataset.swdelok || '';
    if (b.dataset.swedit) {
      closeSettings();
      if (C.openAi) C.openAi({ tab: 'topic' });
      if (C.aiEditTopic) { C.aiEditTopic(nm); return; }
      var tries = 0;
      var t = setInterval(function () {
        tries++;
        var eb = document.querySelector('#aiTopicList button[data-tact="edit"][data-name="' + nm + '"]');
        if (eb) { clearInterval(t); eb.click(); }
        else if (tries > 20) { clearInterval(t); }
      }, 250);
      return;
    }
    if (b.dataset.swdel) {
      swDelPending = b.dataset.swdel;
      $('#swSetTopics').innerHTML = topicListHtml((state && state.topics) || [], true);
      return;
    }
    if (b.hasAttribute('data-swdeldel')) {
      swDelPending = '';
      $('#swSetTopics').innerHTML = topicListHtml((state && state.topics) || [], true);
      return;
    }
    if (b.dataset.swpri) {
      b.disabled = true;
      setMsg($('#swSetTopicsMsg'), '正在切换主课题…', '');
      req('/api/ai/topic/set-primary', { name: b.dataset.swpri }).then(function (d) {
        if (!d || !d.ok) { setMsg($('#swSetTopicsMsg'), (d && d.error) || '设置失败', 'err'); return; }
        setMsg($('#swSetTopicsMsg'), d.message || '已设为主课题', 'ok');
        swDelPending = '';
        loadState().then(fillSettings);
        if (C.aiLoadTopics) C.aiLoadTopics();
      }).catch(function (err) { setMsg($('#swSetTopicsMsg'), '设置失败：' + ((err && err.message) || err), 'err'); });
      return;
    }
    if (b.dataset.swdelok) {
      b.disabled = true; b.textContent = '删除中…';
      req('/api/ai/topic/delete', { name: b.dataset.swdelok }).then(function (d) {
        swDelPending = '';
        if (!d || !d.ok) { setMsg($('#swSetTopicsMsg'), (d && d.error) || '删除失败', 'err'); return; }
        setMsg($('#swSetTopicsMsg'), d.message || '已删除', 'ok');
        loadState().then(fillSettings);
        if (C.aiLoadTopics) C.aiLoadTopics();
      }).catch(function (err) { setMsg($('#swSetTopicsMsg'), '删除失败：' + ((err && err.message) || err), 'err'); });
    }
  });
  $('#swOpenTopicAssistant').addEventListener('click', function () {
    closeSettings();
    if (C.openAi) C.openAi({ tab: 'topic' });
  });
  $('#swOpenAiSet').addEventListener('click', function () {
    closeSettings();
    if (C.openAiSettings) C.openAiSettings();
  });
  $('#swSetCloudSave').addEventListener('click', function () {
    var payload = { enabled: $('#swSetCloudOn').checked, cloud_dir: $('#swSetCloudDir').value.trim() };
    if (payload.enabled && !payload.cloud_dir) { setMsg($('#swSetCloudMsg'), '启用同步时请填写同步目录', 'err'); return; }
    var btn = $('#swSetCloudSave'); btn.disabled = true; setMsg($('#swSetCloudMsg'), '正在保存…', '');
    req('/api/cloud/config', payload).then(function (d) {
      btn.disabled = false;
      if (!d || !d.ok) { setMsg($('#swSetCloudMsg'), (d && d.error) || '保存失败', 'err'); return; }
      setMsg($('#swSetCloudMsg'), payload.enabled ? '已保存，正在后台同步' : '已保存（未启用同步）', 'ok');
      loadState().then(fillSettings);
    }).catch(function (e) { btn.disabled = false; setMsg($('#swSetCloudMsg'), '保存失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swSetCloudSync').addEventListener('click', function () {
    var btn = $('#swSetCloudSync'); btn.disabled = true; setMsg($('#swSetCloudMsg'), '同步中…', '');
    req('/api/cloud/sync', {}).then(function (d) {
      btn.disabled = false;
      if (d && d.ok) setMsg($('#swSetCloudMsg'), '同步完成（' + (d.role === 'mirror' ? '副本拉取' : '主机推送') + '）', 'ok');
      else setMsg($('#swSetCloudMsg'), '同步：' + ((d && (d.error || d.message)) || '失败'), 'err');
    }).catch(function (e) { btn.disabled = false; setMsg($('#swSetCloudMsg'), '同步失败：' + ((e && e.message) || e), 'err'); });
  });
  $('#swSetZotCheck').addEventListener('click', function () {
    $('#swSetZot').textContent = '正在检测 Zotero…';
    req('/api/zotero/status').then(function (d) { if (state) state.zotero = d; $('#swSetZot').innerHTML = zotText(d); })
      .catch(function () { $('#swSetZot').textContent = '检测失败：本机服务未连接'; });
  });

  /* ---------------- 入口 ---------------- */
  var setBtn = document.getElementById('setBtn');
  if (setBtn) setBtn.addEventListener('click', function () { openSettings('basic'); });

  loadState().then(function (d) {
    if (isLocalPage() && !d.wizard_done) {
      openWizard(d.wizard_step || 1);
    }
  }).catch(function () {});
})();
"""
