/* nodes：节点工作台（项目文本/人物保存区/图片创作/分镜创作/视频创作/素材库/音频/草稿箱视图与绑定，架构拆分3f第二刀自adapter-parse-load.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；NODE状态仍在adapter-parse-load.js残余enhanceHome内声明并每次进入重置，由残余导出window.NODE供本段与muse-queue段裸名引用；_nodeTextEdit编辑态随本段声明为全局let，残余守卫裸名读写同一变量。ensureNodePage等立即执行调用点仍在残余enhanceHome内，时机不变。 */
// 节点文本编辑态与守卫：编辑态声明在本段全局let，残余fetchAll/切项目/beforeunload裸名读写同一变量；
// 声明在enhanceHome内会ReferenceError挂后端未连接红条（2026-12-20 8001实测）。
let _nodeTextEdit = null;  // 节点文本编辑态 {pid, ep, doc, original, current, dirty, save}
const _nodeTextEditFor = (doc, ep) => !!(_nodeTextEdit && _nodeTextEdit.pid === PID &&
  _nodeTextEdit.ep === ep && _nodeTextEdit.doc === doc);
const NODE_VIEWS = [['texts', '项目文本'], ['characters', '人物保存区'], ['assets', '图片创作'], ['shots', '分镜创作'],
  ['video', '视频创作'], ['materials', '素材库'], ['audio', '音频'], ['drafts', '草稿箱'], ['queue', '🤖 Muse 队列']];
const CAT_LABEL = { character: '角色', scene: '场景', prop: '道具', product: '商品' };
const MUSE_KIND_LABEL = { text: '文本', image: '图片', video: '视频', voice: '配音' };
const MUSE_STATUS_LABEL = { pending: '待认领', claimed: '已认领生成中', generating: '已认领生成中',
  written_back: '待确认', awaiting_confirm: '待确认', done: '已完成', failed: '失败可重试', cancelled: '已取消' };

window.__openCharacters = () => { NODE.view = 'characters'; openNodeWorkbench(); };
async function openNodeWorkbench() {
  if (VIDEO_MODE) { notify('/video 只有视频生成，节点工作台请回主页面'); videoLanding(); return; }
  if (STUDIO_MODE) { notify('本页只有单个工作室，节点工作台请回主页面'); showPage(PID ? STUDIO_MODE : 'projects', PID ? { _skipPick: true } : undefined); return; }
  ensureNodePage();
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-nodes'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.nav === 'nodes'));
  const body = document.getElementById('nodesBody');
  const pid = PID || new URLSearchParams(location.search).get('pid');
  if (!pid) {
    const projects = await api('/api/projects').catch(() => []);
    body.innerHTML = '<h2 style="margin:8px 0">节点工作台</h2><p style="color:var(--txt2)">先选一个项目：</p>' +
      projects.map(p => '<button class="btn btn-ghost btn-sm" style="margin:4px" data-npid="' + esc(p.id) + '">' + esc(projLabel(p)) + '</button>').join('');
    body.querySelectorAll('[data-npid]').forEach(b => b.onclick = () => { PID = b.dataset.npid; openNodeWorkbench(); });
    return;
  }
  PID = pid;
  // 与工作室共享当前选中项目：同步 URL pid 与各工作室记忆，切换任一处另一处跟随
  const qs = new URLSearchParams(location.search); qs.set('pid', PID);
  history.replaceState(null, '', location.pathname + '?' + qs.toString());
  if (typeof state !== 'undefined' && state.projects) {
    Object.keys(state.projects).forEach(k => { state.projects[k] = PID; });
  }
  body.innerHTML = '<p style="color:var(--txt2)">加载节点…</p>';
  try {
    if (!_PROJECTS_CACHE.length) _PROJECTS_CACHE = await api('/api/projects').catch(() => []);
    NODE.data = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes' +
      (NODE.ep ? '?ep=' + encodeURIComponent(NODE.ep) : ''));
    NODE.ep = NODE.data.episode;
    NODE.tree = await api('/api/projects/' + encodeURIComponent(PID) + '/video-tree').catch(() => null);
    const auto = await api('/api/muse-auto').catch(() => null);
    NODE.museAuto = auto ? !!auto.enabled : null; NODE.queueTasks = null; NODE.queueSig = '';
    renderNodeWorkbench();
  } catch (e) { body.innerHTML = '<p>加载失败：' + esc(e.message) + '</p>'; }
}

function renderNodeWorkbench() {
  const d = NODE.data, body = document.getElementById('nodesBody');
  const suiteBtn = (v, label) => {
    const banned = v === 'api' && !PAID_ENABLED;
    return '<button class="btn btn-sm ' + (d.suite === v ? 'btn-primary' : 'btn-ghost') +
      '" data-suite="' + v + '"' +
      (banned ? ' disabled title="该账号未开通付费功能，请联系管理员开通（Muse ¥0 可用）"' : '') +
      '>' + label + (banned ? '（未开通付费功能）' : '') + '</button>';
  };
  const flow = d.flow || {};
  const studioTag = p => {
    const st = studioOfForm(p.form || '');
    const name = { minsu: '民宿', manju: '漫剧', product: '商品短剧' }[st] || '';
    const drama = p.product_drama && p.product_drama.flow === 'drama10' ? '·五步' : '';
    return name ? '【' + name + drama + '】' : '';
  };
  const projOpts = (_PROJECTS_CACHE.length ? _PROJECTS_CACHE : [{ id: PID, title: PID }])
    .map(p => '<option value="' + esc(p.id) + '"' + (p.id === PID ? ' selected' : '') + '>' +
      esc(studioTag(p) + projLabel(p)) + '</option>').join('');
  const views = (flow.views && flow.views.length)
    ? flow.views.map(v => [v.id, v.label]) : NODE_VIEWS;
  if (!views.some(([v]) => v === NODE.view)) NODE.view = 'texts';
  if (!d.texts.some(t => t.name === NODE.doc) &&
      !(d.other_texts || []).some(t => t.name === NODE.doc) && d.texts.length) {
    NODE.doc = d.texts[0].name;
  }
  let h = '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px">' +
    '<h2 style="margin:0">节点工作台</h2>' +
    (flow.studio_label ? '<span style="background:rgba(139,92,246,.16);border:1px solid rgba(139,92,246,.45);' +
      'border-radius:999px;padding:4px 12px;font-size:13px;font-weight:700">' +
      esc(flow.studio_label) + ' · ' + esc(flow.flow_label || '') + '</span>' : '') +
    '<select id="nodePidSel" title="当前项目（与工作室共享，切换后工作室跟随）" ' +
    'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
    projOpts + '</select><select id="nodeEpSel" title="当前剧集" ' +
    'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
    (d.episodes && d.episodes.length ? d.episodes : [d.episode]).map(e =>
      '<option value="' + esc(e) + '"' + (e === d.episode ? ' selected' : '') + '>' + esc(e) + '</option>').join('') +
    '</select>' +
    ((d.style && d.style.current)
      ? '<span title="当前画风：节点页生成设定图/段视频自动带此画风，与工作室右上角同源" ' +
        'style="background:rgba(110,240,194,.10);border:1px solid rgba(110,240,194,.4);' +
        'border-radius:999px;padding:4px 12px;font-size:12.5px">🎨 画风：' +
        esc(d.style.current.name) + '</span>' : '') +
    '<span style="margin-left:auto;display:flex;gap:6px;align-items:center"><span style="color:var(--txt2);font-size:12px">生成套</span>' +
    suiteBtn('api', '原配置') + suiteBtn('muse', 'Muse') + '</span></div>' +
    (d.suite === 'muse'
      ? '<p style="color:var(--txt2);font-size:12px">Muse 套：不产生 API 费用，生成只建任务清单，需到旁聊让 Muse 生成回写。</p>'
      : PAID_ENABLED
        ? '<p style="color:var(--txt2);font-size:12px">原配置套：直接调用 API 生成，付费生成前有计费确认闸门。</p>'
        : '<p style="color:#ff8a8e;font-size:12px">该账号未开通付费功能：原配置套生成会被服务端拦截，请切到 Muse ¥0 或联系管理员开通。</p>') +
    '<div style="display:grid;grid-template-columns:150px minmax(0,1fr);gap:14px;align-items:start">' +
    '<aside style="display:flex;flex-direction:column;gap:4px">' +
    views.map(([v, label]) => '<button class="btn btn-sm ' + (NODE.view === v ? 'btn-primary' : 'btn-ghost') +
      '" style="justify-content:flex-start;text-align:left" data-nview="' + v + '">' + label + '</button>').join('') +
    '</aside><div id="nodeView">' + nodeViewHtml() + '</div></div>';
  body.innerHTML = h;
  const pidSel = document.getElementById('nodePidSel');
  if (pidSel) pidSel.onchange = async () => {
    const nextPid = pidSel.value;
    if (!(await _confirmLeavePdDocEdit(nextPid)) ||
        !(await _confirmLeaveNodeText(nextPid))) { pidSel.value = PID; return; }
    PID = nextPid; NODE.doc = ''; NODE.view = 'texts'; NODE.ep = null; openNodeWorkbench();
  };
  const epSel = document.getElementById('nodeEpSel');
  if (epSel) epSel.onchange = async () => {
    const nextEp = epSel.value;
    if (!(await _confirmLeaveNodeText(PID, nextEp))) { epSel.value = d.episode; return; }
    NODE.ep = nextEp; openNodeWorkbench();
  };
  body.querySelectorAll('[data-suite]').forEach(b => b.onclick = async () => {
    if (b.dataset.suite === d.suite) return;
    b.disabled = true;
    try {
      // 集级套优先于项目级：只改项目级会被集级覆盖，看起来点了没反应。
      // 顶部切换同时写项目级与当前集级，生效套立即变化。
      await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/suite',
        { method: 'PUT', body: JSON.stringify({ suite: b.dataset.suite, ep: d.episode }) });
      notify('生成套已切到' + (b.dataset.suite === 'muse' ? ' Muse（¥0 建任务）' : '原配置（API 生成，计费确认）'));
      openNodeWorkbench();
    } catch (e) { b.disabled = false; notify('生成套切换失败：' + e.message); }
  });
  body.querySelectorAll('[data-nview]').forEach(b => b.onclick = async () => {
    if (b.dataset.nview !== 'texts' && !(await _confirmLeaveNodeText(null))) return;
    NODE.view = b.dataset.nview; renderNodeWorkbench();
  });
  bindNodeView();
  ensureMuseQueuePoll();
}

function dialogueHtml(ep, sg) {
  const lines = ((sg.dialogue || {}).lines || []);
  const row = (l, i) => '<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px">' +
    ['speaker', 'text', 'start', 'end', 'emotion'].map(k =>
      '<input data-dl="' + i + '" data-dk="' + k + '" value="' + esc(l[k] ?? '') + '" placeholder="' +
      ({ speaker: '说话人', text: '台词', start: '起(s)', end: '止(s)', emotion: '情绪' }[k]) +
      '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:6px;padding:5px;width:' +
      (k === 'text' ? '180px' : '70px') + '">').join('') +
    '<label style="font-size:12px"><input type="checkbox" data-dl="' + i + '" data-dk="voiceover"' +
    (l.voiceover ? ' checked' : '') + '> 旁白</label></div>';
  return '<div style="margin-top:10px;border-top:1px solid var(--line);padding-top:8px">' +
    '<b style="font-size:13px">台词轨 ' + esc(sg.seg) + '</b>' +
    ((sg.dialogue || {}).overflow ? ' <span style="color:#f56c6c;font-size:12px">⚠ 台词总时长超段时长</span>' : '') +
    lines.map(row).join('') + row({}, lines.length) +
    '<div style="margin-top:8px;display:flex;gap:6px">' +
    '<button class="btn btn-primary btn-sm" data-dl-save="' + esc(ep) + '|' + esc(sg.seg) + '">保存台词轨</button>' +
    '<button class="btn btn-ghost btn-sm" data-dl-dub="' + esc(ep) + '|' + esc(sg.seg) + '">逐句配音导出(Muse)</button></div></div>';
}


function nodeViewHtml() {
  const d = NODE.data;
  const dl = (path, name) => ' <a class="btn btn-ghost btn-sm" href="/api/projects/' + encodeURIComponent(PID) +
    '/nodes/asset/file?path=' + encodeURIComponent(path) + '&download=1&dl_name=' +
    encodeURIComponent(name) + '" download>下载</a>';
  if (NODE.view === 'queue') return museQueueHtml();
  if (NODE.view === 'texts') {
    const allDocs = d.texts.concat(d.other_texts || []);
    const doc = allDocs.find(t => t.name === NODE.doc) || d.texts[0];
    const stageLabel = doc.stage_label || { 'novel-analyze': '原著分析', develop: '分集大纲',
      'product-analyze': '商品剧情分析', write: '剧本', assets: '视觉设定', storyboard: '分镜',
      'image-prompts': '图片提示词', 'video-prompts': '视频提示词',
      'script-source': '剧本来源', 'product-implant': '商品植入',
      'segment-prompts': '段视频提示词' }[doc.stage] || '';
    const flow = d.flow || {};
    const gotoBtn = doc.step ? '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="' +
      esc(flow.studio || '') + '|' + doc.step + '" title="次要入口：工作室全流程自动化页">↗ 工作室第' + doc.step + '步</button>' : '';
    const stageGenBar = doc.stage
      ? '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px;' +
        'border:1px solid var(--line);border-radius:12px;padding:10px">' +
        '<b style="font-size:13px">' + (doc.step_mark || '') + ' ' + esc(stageLabel) + '节点</b>' +
        '<input id="nodeStageInstr" placeholder="修改意见（可选，最高优先级，如：男主改名阿强）" ' +
        'style="flex:1;min-width:220px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<button class="btn btn-primary btn-sm" data-stage-gen="' + esc(doc.stage) + '|' + esc(stageLabel) + '">' +
        (d.suite === 'muse' ? '建 Muse 任务' : '原配置生成') + (doc.exists ? '重新生成' : '生成') + stageLabel + '</button>' +
        (doc.stage === 'segment-prompts'
          ? '<button class="btn btn-ghost btn-sm" data-pd-upload-prompts="1" ' +
            'title="上传 .md/.txt 视频提示词（建议文件名「视频提示词.md」），预览校验后确认导入">⬆ 上传视频提示词</button>'
          : (doc.stage === 'script-source' || doc.stage === 'product-implant')
            ? '<button class="btn btn-ghost btn-sm" data-pd-upload-doc="' + esc(doc.stage) + '" ' +
              'title="上传 .md/.txt ' + (doc.stage === 'script-source' ? '原剧本（建议文件名「原剧本.md」）' : '植入版剧本（建议文件名「剧本.md」）') +
              '，预览统计后确认导入">⬆ 上传' + (doc.stage === 'script-source' ? '原剧本' : '剧本') + '</button>'
            : '') +
        ((doc.stage === 'script-source' || doc.stage === 'product-implant')
          ? '<button class="btn btn-ghost btn-sm" data-char-table-open="1">👥 人物表</button>' : '') +
        gotoBtn + '<span style="color:var(--txt2);font-size:12px">在本页直接生成/编辑，不用跳工作室</span></div>'
      : '';
    const emptyHint = doc.exists ? '' :
      '<div style="border:1px dashed var(--line);border-radius:12px;padding:16px;margin-bottom:10px;color:var(--txt2)">' +
      '<b style="color:var(--txt)">' + esc(doc.name) + ' 还没有内容</b>（' + esc(doc.path || '') + '）<br>' +
      (doc.stage
        ? '对应' + esc(flow.studio_label || '') + '第' + doc.step + '步「' + esc(doc.step_label || '') +
          '」，由「' + stageLabel + '」阶段（' + esc(doc.stage) + '）生成。当前生成套：' +
          (d.suite === 'muse' ? 'Muse 半自动：用上面生成条建任务，巡检自动生成回写后回本页确认。'
                              : '原配置：用上面生成条直接跑文本 API 生成。')
        : '它在生产剪辑阶段生成，或直接在下面编辑保存。') + '</div>';
    const docBtn = t => '<button class="btn btn-sm ' + (t.name === doc.name ? 'btn-primary' : 'btn-ghost') +
      '" data-ndoc="' + esc(t.name) + '" title="对应第' + t.step + '步 ' + esc(t.step_label || '') + '">' +
      esc((t.step_mark || '') + ' ' + t.name) +
      (t.status_label && t.status_label !== '已生成' ? '（' + esc(t.status_label) + '）' : '') + '</button>';
    const otherHtml = (d.other_texts || []).length
      ? '<details style="margin-bottom:8px"><summary style="color:var(--txt2);font-size:12px;cursor:pointer">' +
        '其他文档（不属于本流程，真实存在才显示）</summary>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">' +
        d.other_texts.map(t => '<button class="btn btn-sm ' + (t.name === doc.name ? 'btn-primary' : 'btn-ghost') +
          '" data-ndoc="' + esc(t.name) + '">' + esc(t.name) + '</button>').join('') + '</div></details>' : '';
    return '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">' +
      d.texts.map(docBtn).join('') + '</div>' + otherHtml + stageGenBar + emptyHint +
      '<textarea id="nodeText" placeholder="点击这里粘贴全部内容，保存后即可进下一步" style="width:100%;box-sizing:border-box;min-height:420px;max-height:70vh;overflow-y:auto;overflow-x:hidden;font-family:ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:10px;padding:12px 14px">' +
      esc(_nodeTextEditFor(doc.name, d.episode) ? _nodeTextEdit.current : doc.content) + '</textarea>' +
      '<div style="margin-top:8px"><button class="btn btn-primary btn-sm" id="nodeTextSave">保存回 ' + esc(doc.name) + '</button>' +
      '<span id="nodeMsg" style="margin-left:10px;color:var(--txt2);font-size:12px"></span></div>';
  }
  if (NODE.view === 'shots') {
    if ((d.flow || {}).key === 'product_drama') {
      return '<h3 style="margin:4px 0 6px">③⑤ 段卡片（段提示词 → 段视频生成）</h3>' +
        '<p style="color:var(--txt2);font-size:12px">与商品短剧工作室③段提示词、⑤视频生成同源数据：' +
        '段、上传素材、缺图、版本与选定版都读同一登记。生成走计费确认/Muse 队列，与工作室一致。</p>' +
        '<div id="nodeSegBox"><p style="color:var(--txt2)">加载段数据…</p></div>' +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
    }
    if (!d.shots.length) return '<div style="border:1px dashed var(--line);border-radius:12px;padding:16px;color:var(--txt2)">' +
      '<b style="color:var(--txt)">暂无分镜</b>，在本页直接生成，或到「项目文本」手写 分镜.md。' +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">' +
      '<input id="nodeStageInstr" placeholder="修改意见（可选）" style="flex:1;min-width:200px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<button class="btn btn-primary btn-sm" data-stage-gen="storyboard|分镜">' +
      (d.suite === 'muse' ? '建 Muse 任务生成分镜' : '生成分镜') + '</button></div></div>' +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
    const f = (s, k, label) => '<label style="font-size:12px;color:var(--txt2)">' + label +
      '<input data-shot="' + esc(s.id) + '" data-field="' + k + '" value="' + esc(s[k] || '') +
      '" style="width:100%;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>';
    return d.shots.map(s => '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">' +
      '<b>' + esc(s.id) + ' · ' + esc(s.title) + '</b>' +
      '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:8px">' +
      f(s, 'duration', '时长(秒)') + f(s, 'move', '运镜') + f(s, 'start', '起点') + f(s, 'action', '动作') +
      f(s, 'end', '终点') + f(s, 'dialogue', '台词') + f(s, 'reference', '输入参考图') + '</div>' +
      '<button class="btn btn-primary btn-sm" style="margin-top:8px" data-shot-save="' + esc(s.id) + '">保存此镜</button></div>').join('') +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
  }
  if (NODE.view === 'assets') {
    const isPd = (d.flow || {}).key === 'product_drama';
    const pdBanner = isPd
      ? '<div style="border:1px solid rgba(139,92,246,.45);border-radius:10px;padding:10px;margin-bottom:10px;font-size:13px">' +
        '对应商品短剧<b>第④步「设定图」</b>，在本页独立操作：直接传提示词生成设定图、上传替换、补齐段清单缺图，' +
        '结果登记回项目（工作室④同源可见）。产品包装用上传原图不重画。 ' +
        '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="product|4">↗ 工作室第4步</button>' +
        '<div id="nodePdAssetsBox" style="margin-top:10px"><p style="color:var(--txt2)">加载设定图清单…</p></div></div>' : '';
    const pdCustomForm = isPd
      ? '<div id="nodePdAssetForm" style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px">' +
        '<b>直接传提示词生成设定图</b><span style="color:var(--txt2);font-size:12px">（不用先有段提示词；生成后登记进项目设定图）</span>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center">' +
        '<select id="pdKind" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="character">人物</option><option value="scene">场景</option><option value="prop">道具</option>' +
        '<option value="product">产品图（上传原图）</option><option value="product_use">产品使用图</option></select>' +
        '<input id="pdName" placeholder="名称（如：阿强/客厅/湿巾使用）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<input id="pdFileId" placeholder="素材ID/文件名（可选，如 01_阿强.jpg）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px;min-width:200px">' +
        '<select id="pdAspect" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">比例（默认）</option><option>3:2</option><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option></select>' +
        '<select id="pdChannel" title="生图模型（默认火山 Seedream，选择会记住；付费禁用只能选 Muse）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        pdChannelOptions(pdImageChannels(d), d.paid_allowed, false).map(op =>
          '<option value="' + esc(op.value) + '"' + (op.disabled ? ' disabled' : '') +
          (op.value === pdDefaultChannel(pdImageChannels(d), d.paid_allowed, false).value ? ' selected' : '') +
          '>' + esc(op.label) + '</option>').join('') + '</select></div>' +
        '<textarea id="pdPrompt" placeholder="设定图提示词（如：阿强，30岁，黑框眼镜，灰色卫衣，三视图+4表情，干净浅灰背景，无文字）" ' +
        'style="width:100%;min-height:76px;margin-top:8px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px"></textarea>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center">' +
        '<label style="font-size:12px;color:var(--txt2)">参考图上传（参考图生图）<input type="file" id="pdRefFile" accept="image/*"></label>' +
        '<select id="pdRefPath" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">或选已有参考图</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
        '<button class="btn btn-ghost btn-sm" id="pdCustomPreview">预览价</button>' +
        '<button class="btn btn-primary btn-sm" id="pdCustomGen">生成设定图</button>' +
        '<label class="btn btn-ghost btn-sm">上传图片作设定图<input type="file" id="pdUploadFile" accept="image/*" style="display:none"></label>' +
        '<span id="pdCustomMsg" style="color:var(--txt2);font-size:12px"></span></div></div>' : '';
    const list = d.assets.filter(a => NODE.cat === 'all' || a.category === NODE.cat);
    const inp = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
    return pdBanner + pdCustomForm + '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">' +
      [['all', '全部'], ['character', '角色创作'], ['scene', '场景创作'], ['prop', '道具创作'], ['product', '商品/产品使用']].map(([v, l]) =>
        '<button class="btn btn-sm ' + (NODE.cat === v ? 'btn-primary' : 'btn-ghost') + '" data-ncat="' + v + '">' + l + '</button>').join('') + '</div>' +
      '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px">' +
      list.map(a => '<div style="border:1px solid var(--line);border-radius:12px;padding:8px">' +
        '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
        '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
        '" style="width:100%;aspect-ratio:3/2;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in" onerror="this.style.display=\'none\'"></a>' +
        '<div style="font-size:12px;margin-top:6px"><b>' + esc(a.name) + '</b> ' + esc(a.look || '') + '<br>' +
        esc(a.ref) + ' · ' + CAT_LABEL[a.category] + ' · v' + a.version + ' · ' + esc(a.source) + (a.locked ? ' · 已锁定' : '') +
        dl(a.path, PID + '_' + a.name + (a.look ? '_' + a.look : '') + '_v' + a.version) +
        ' <button class="btn btn-ghost btn-sm" data-asset-lock="' + esc(a.ref) + '|' + (a.locked ? '0' : '1') + '">' +
        (a.locked ? '解锁' : '选定锁定') + '</button>' +
        ' <button class="btn btn-ghost btn-sm" data-asset-regen="' + esc(a.ref) + '" title="图片有问题时重新生成新版本，旧图保留可回退">重新生成</button>' +
        ((a.versions || []).length > 1 ? (a.versions || []).filter(v => v.version !== a.version).map(v =>
          ' <button class="btn btn-ghost btn-sm" data-asset-version="' + esc(a.ref) + '|' + v.version +
          '" title="回退到旧版本 v' + v.version + '（不删新版）">回退 v' + v.version + '</button>').join('') : '') +
        ' <button class="btn btn-ghost btn-sm" data-asset-del="' + esc(a.ref) + '">删除</button></div></div>').join('') +
      (list.length ? '' : '<p style="color:var(--txt2)">暂无参考图节点，用下面上传或生成。</p>') + '</div>' +
      '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:14px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      '<select id="naCat" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      Object.keys(CAT_LABEL).map(c => '<option value="' + c + '">' + CAT_LABEL[c] + '</option>').join('') + '</select>' +
      inp('naName', '名称（人物/场景/道具）') + inp('naChar', '所属人物（道具时）') + inp('naLook', '造型（同人不同服装）') +
      '<select id="naSlot" title="人物设定图槽位" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">槽位（人物）</option><option value="turnaround">三视图+4表情</option><option value="expression">表情（补充）</option>' +
      '<option value="closeup">特写</option><option value="identity">身份图</option><option value="look">造型图</option></select>' +
      '<input type="file" id="naFile" accept="image/*"><button class="btn btn-ghost btn-sm" id="naUpload">上传/替换</button></div>' +
      '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      '<textarea id="naPrompt" placeholder="直接传提示词：文生图/参考图生图（如：女主三视图+4表情，干净背景）" ' +
      'style="flex:1;min-width:260px;min-height:54px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:8px"></textarea>' +
      '<select id="naAspect" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">比例（默认）</option><option>3:2</option><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option></select>' +
      '<label style="font-size:12px;color:var(--txt2)">参考图上传<input type="file" id="naRefFile" accept="image/*"></label>' +
      '<select id="naMode" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="text_to_image">文生图</option><option value="image_to_image">参考图生图（Seedream/Kontext/Muse）</option></select>' +
      '<select id="naRef" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">选参考图</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + (a.look ? '/' + esc(a.look) : '') + '</option>').join('') + '</select>' +
      '<select id="naProvider" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="volcengine">火山 Seedream-5.0-flash · ¥0.12/张</option><option value="siliconflow">硅基流动 Kolors/Kontext</option><option value="minimax">MiniMax Image</option></select>' +
      '<select id="naModel" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></select>' +
      '<select id="naSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">跟随项目套（' + (d.suite === 'muse' ? 'Muse' : '原配置') + '）</option><option value="api">原配置</option><option value="muse">Muse</option></select>' +
      '<button class="btn btn-ghost btn-sm" id="naPreview">预览价</button>' +
      '<button class="btn btn-primary btn-sm" id="naGen">生成设定图/参考图</button><span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>';
  }
  if (NODE.view === 'video') {
    const tasks = (d.muse_tasks || []).filter(t => t.kind === 'video');
    const cap = d.capabilities || {};
    const inp2 = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
    const sel = (id, opts) => '<select id="' + id + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      opts.map(([v, l, dis]) => '<option value="' + v + '"' + (dis ? ' disabled' : '') + '>' + l + '</option>').join('') + '</select>';
    const tree = NODE.tree || { episodes: [] };
    const stColor = { '未生成': '#8a8f98', '生成中': '#f5c542', '待确认': '#4fa3f5', '已选定': '#4ff1a1', '首帧过期': '#f56c6c' };
    const treeHtml = tree.episodes.map(ep => {
      const cards = ep.segments.map(sg => {
        const sel = sg.versions.find(v => v.selected);
        return '<div style="border:1px solid var(--line);border-radius:12px;padding:10px;min-width:190px;flex:1">' +
          (sg.thumbnail ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
            encodeURIComponent(sg.thumbnail) + '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
            encodeURIComponent(sg.thumbnail) + '" style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in"></a>' : '') +
          '<div style="margin-top:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' +
          esc(sg.seg + ' ' + (sg.shots || []).join(',')) + '"><b>' + esc(sg.seg) + '</b> ' +
          esc(listSummaryText(sg.shots || [], '镜')) +
          ' <span style="color:' + (stColor[sg.status] || '#fff') + '">● ' + esc(sg.status) + '</span></div>' +
          '<div style="font-size:12px;color:var(--txt2)">版本 ' + sg.version_count +
          (sel ? ' · ★v' + sel.version + '（' + esc(sel.suite || sel.source || '') + '）' : '') +
          (sg.chain_prev ? ' · ⛓接 ' + esc(sg.chain_prev) : '') + '</div>' +
          sg.versions.map(v => '<div style="font-size:12px;margin-top:4px">' + (v.selected ? '★' : '☆') +
            ' v' + v.version + ' ' + esc(v.suite || v.source || '') +
            (v.exists ? ' <button class="btn btn-ghost btn-sm" data-seg-play="' + esc(v.path) + '">预览</button>' +
              (v.selected ? '' : '<button class="btn btn-ghost btn-sm" data-seg-select="' + esc(ep.episode) + '|' + esc(sg.seg) + '|' + v.version + '">选定</button>') +
              '<button class="btn btn-ghost btn-sm" data-seg-compare="' + esc(v.path) + '">对比</button>' +
              dl(v.path, PID + '_' + ep.episode + '_' + sg.seg + '_v' + v.version) +
              '<button class="btn btn-ghost btn-sm" data-seg-vdel="' + esc(ep.episode) + '|' + esc(sg.seg) + '|' + v.version + '">删除</button>' : '（未回写）') +
            '</div>').join('') +
          '<div style="margin-top:8px;display:flex;gap:4px;flex-wrap:wrap">' +
          '<label class="btn btn-ghost btn-sm">导入视频<input type="file" accept="video/*" style="display:none" data-seg-import="' + esc(ep.episode) + '|' + esc(sg.seg) + '"></label>' +
          '<button class="btn btn-ghost btn-sm" data-seg-dialogue="' + esc(ep.episode) + '|' + esc(sg.seg) + '">台词轨' +
          ((sg.dialogue || {}).overflow ? ' ⚠超长' : '') + '</button>' +
          '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|generate">①关键帧</button>' +
          '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|confirm">②确认关键帧</button>' +
          '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|video">③生成视频</button>' +
          '<button class="btn btn-ghost btn-sm" data-seg-del="' + esc(ep.episode) + '|' + esc(sg.seg) + '">删段</button></div>' +
          (sg.keyframe ? '<div style="font-size:12px;color:var(--txt2)">关键帧：' + esc(sg.keyframe.status) + ' ' + esc(sg.keyframe.path || '') +
            (sg.keyframe.path ? dl(sg.keyframe.path, PID + '_' + ep.episode + '_' + sg.seg + '_关键帧') : '') + '</div>' : '') +
          (NODE.seg === ep.episode + '|' + sg.seg ? dialogueHtml(ep.episode, sg) : '') +
          '</div>';
      }).join('');
      return '<div style="margin-bottom:16px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">' +
        '<b>' + esc(ep.episode) + '</b><span style="font-size:12px;color:var(--txt2)">剧集级生成套</span>' +
        ['api', 'muse'].map(v => '<button class="btn btn-sm ' + (ep.suite === v ? 'btn-primary' : 'btn-ghost') +
          '" data-ep-suite="' + esc(ep.episode) + '|' + v + '">' + (v === 'api' ? '原配置' : 'Muse') + '</button>').join('') +
        '<button class="btn btn-ghost btn-sm" data-ep-play="' + esc(ep.episode) + '">▶ 按集串看（' + ep.playable.length + '段）</button>' +
        '<button class="btn btn-ghost btn-sm" data-ep-export="' + esc(ep.episode) + '">整集导出 Muse 任务</button>' +
        '<input placeholder="新段号 如 1-2" id="newSeg-' + esc(ep.episode) + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:6px;width:110px">' +
        '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="newSegInsert-' + esc(ep.episode) + '"> 插入重排</label>' +
        '<button class="btn btn-ghost btn-sm" data-ep-newseg="' + esc(ep.episode) + '">新建视频段</button></div>' +
        '<div style="display:flex;gap:10px;flex-wrap:wrap">' + (cards || '<p style="color:var(--txt2)">暂无段，先跑分镜或新建段。</p>') + '</div></div>';
    }).join('');
    return '<h3 style="margin:4px 0 10px">视频工作树（集→段→镜头→版本）</h3>' + treeHtml +
      '<div id="segPlayer"></div>' +
      '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      inp2('nvShot', '镜头ID 如 SHOT-EP001-01') + inp2('nvPrompt', '视频提示词') +
      sel('nvMode', [['text_to_video', '文生视频'], ['first_frame', '首帧生视频'],
        ['reference_image', '参考图生视频（仅Wan3）'], ['first_last_frame', '首尾帧生视频（仅Wan3）']]) +
      sel('nvProvider', [['wan3', 'Wan3'], ['minimax-h3', 'MiniMax-H3']]) +
      sel('nvSuite', [['', '跟随项目套'], ['api', '原配置'], ['muse', 'Muse']]) +
      inp2('nvChain', '连续上一镜ID（尾帧接力，可空）') +
      '<label style="font-size:12px;color:var(--txt2)">时长s<input id="nvDuration" type="number" min="2" max="30" value="5" style="width:64px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>' +
      sel('nvAspect', [['', '比例（项目）'], ['9:16', '9:16'], ['16:9', '16:9'], ['1:1', '1:1']]) +
      sel('nvRes', [['720P', '720P'], ['480P', '480P'], ['1080P', '1080P']]) +
      '<select id="nvFirst" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">首帧图（首帧/首尾帧模式）</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
      '<select id="nvLast" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">尾帧图（首尾帧模式）</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
      '<span style="font-size:12px;color:var(--txt2)">参考图多选：' +
      (d.assets.length ? d.assets.map(a => '<label style="margin-right:6px"><input type="checkbox" class="nvRef" value="' +
        esc(a.path) + '" data-role="' + esc(a.category) + '"> ' + esc(a.name) + (a.look ? '/' + esc(a.look) : '') + '</label>').join('')
        : '暂无资产') + '</span>' +
      '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="nvDialogue" checked> 台词声音</label>' +
      '<button class="btn btn-ghost btn-sm" id="nvPreview">Preview估价</button>' +
      '<button class="btn btn-primary btn-sm" id="nvGen">生成视频节点</button>' +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
      '<p style="color:var(--txt2)">本页只显示视频任务（链内串行、链间并行，一批最多6个）；' +
      '文本/图片/配音任务在左侧「🤖 Muse 队列」统一看。 ' +
      '<button class="btn btn-ghost btn-sm" data-goto-queue="1">打开 Muse 队列（全部类型）</button></p>' +
      (tasks.length ? tasks.map(museTaskHtml).join('')
        : '<p style="color:var(--txt2)">暂无视频 Muse 任务。</p>');
  }
  if (NODE.view === 'audio') {
    const inp3 = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
    return '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      inp3('nauText', '配音文本') + inp3('nauShot', '镜头ID（可空）') +
      '<select id="nauProvider" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="minimax">MiniMax Speech</option><option value="siliconflow">硅基流动 CosyVoice2</option></select>' +
      '<select id="nauSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      '<option value="">跟随项目套</option><option value="api">原配置</option><option value="muse">Muse</option></select>' +
      '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="nauConfirm"> 确认计费（原配置）</label>' +
      '<button class="btn btn-primary btn-sm" id="nauGen">生成配音节点</button>' +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
      '<h3 style="margin:14px 0 8px">配音节点（试听/版本）</h3>' +
      ((d.audio || []).length ? d.audio.map(a => '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
        '<span style="font-size:12px"><b>' + esc(a.name) + '</b>' + (a.version ? ' v' + a.version : '') +
        (a.suite ? ' · ' + esc(a.suite) : '') + (a.status ? ' · ' + esc(a.status) : '') + '</span>' +
        '<audio controls preload="none" src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
        encodeURIComponent(a.path) + '"></audio>' +
        dl(a.path, PID + '_' + a.name + (a.version ? '_v' + a.version : '')) + '</div>').join('')
        : '<p style="color:var(--txt2)">暂无配音产物，用上面表单或台词轨逐句导出生成。</p>');
  }
  if (NODE.view === 'materials') {
    const mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
    return '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:4px 0 10px">' +
      '<h3 style="margin:0;flex:1;min-width:220px">素材库（本项目图片，共 ' + mats.length + ' 张，可引用到节点）</h3>' +
      matUploadBtnHtml('nodeMatUpload') + '</div>' +
      '<div id="nodeMatUpStatus" style="font-size:12px;color:var(--txt2);margin-bottom:8px"></div>' +
      '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px">' +
      mats.map(m => '<div style="border:1px solid var(--line);border-radius:12px;padding:8px;min-width:0;overflow:hidden">' +
        '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
          encodeURIComponent(m.path) + '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/file?path=' + encodeURIComponent(m.path) + '" loading="lazy" style="width:100%;aspect-ratio:4/3;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in" onerror="this.style.display=\'none\'"></a>' +
        '<div style="font-size:12px;margin-top:6px;line-height:1.5">' +
        '<div title="' + esc(m.name) + '" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><b>' +
        esc(m.name) + '</b> · 图片</div>' +
        '<div title="' + esc(m.path) + '" style="color:var(--txt2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
        esc(m.path) + '</div>' +
        (m.suspect ? '<div title="' + esc(m.suspect_reason || '') + '" style="color:#f5c542;overflow:hidden;' +
          'text-overflow:ellipsis;white-space:nowrap">⚠ 疑似错图待处理：' + esc(m.suspect_reason || '') + '</div>' : '') +
        '<br>' + dl(m.path, PID + '_' + m.name) +
        '<button class="btn btn-ghost btn-sm" data-mat-ref="' + esc(m.path) + '">引用登记…</button>' +
        '</div></div>').join('') + '</div>' +
      (mats.length ? '' : '<p style="color:var(--txt2)">暂无图片，点上方「批量上传」添加（只收图片，③清单同名/词干自动关联④），或在图片节点生成。</p>') +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
  }
  if (NODE.view === 'characters') {
    const chars = d.characters || [];
    const SLOT = { turnaround: '三视图+4表情', expression: '表情（补充）', closeup: '特写', identity: '身份图', look: '造型图' };
    const FIELDS = ['不变特征', '识别标记', '正向提示词块', '负向提示词块', '固定音色（A套）', '固定音色（B套）'];
    const inp3 = (id, ph, val) => '<input id="' + id + '" placeholder="' + ph + '" value="' + esc(val || '') +
      '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px;min-width:180px">';
    const slotOpts = Object.keys(SLOT).map(s => '<option value="' + s + '">' + SLOT[s] + '</option>').join('');
    const card = c => '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px">' +
      '<b style="font-size:15px">' + esc(c.name) + '</b> <span style="color:var(--txt2);font-size:12px">' +
      esc(c.bible_path) + ' · 已锁定 ' + (c.locked || []).length + ' 张' +
      ((c.looks || []).length ? ' · 造型：' + c.looks.map(esc).join('/') : '') + '</span>' +
      '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;margin:10px 0">' +
      FIELDS.map(k => '<label style="font-size:12px;color:var(--txt2)">' + k +
        '<input data-char="' + esc(c.name) + '" data-cfield="' + k + '" value="' + esc((c.fields || {})[k] || '') +
        '" style="width:100%;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>').join('') +
      '</div><button class="btn btn-primary btn-sm" data-char-save="' + esc(c.name) + '">保存人物圣经</button>' +
      Object.keys(SLOT).map(s => {
        const imgs = (c.slots || {})[s] || [];
        return '<div style="margin-top:10px"><b style="font-size:13px">' + SLOT[s] + '</b>' +
          (imgs.length ? '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">' + imgs.map(a =>
            '<div style="width:' + (s === 'turnaround' ? '300px;max-width:100%' : '180px') + '">' +
            '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
            '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) +
            '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
            '" style="width:100%;aspect-ratio:' + (s === 'turnaround' ? '3/2' : '1/1') + ';object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in"></a>' +
            '<div style="font-size:12px">' + esc(a.ref) + ' v' + a.version + ' ' + esc(a.source) +
            (a.locked ? ' · 🔒已锁定' : '') + '<br><button class="btn btn-ghost btn-sm" data-asset-lock="' +
            esc(a.ref) + '|' + (a.locked ? '0' : '1') + '">' + (a.locked ? '解锁' : '选定锁定') + '</button>' +
            ' <button class="btn btn-ghost btn-sm" data-asset-regen="' + esc(a.ref) +
            '" title="图片有问题时重新生成新版本，旧图保留可回退">重新生成</button>' +
            ((a.versions || []).length > 1 ? (a.versions || []).filter(v => v.version !== a.version).map(v =>
              ' <button class="btn btn-ghost btn-sm" data-asset-version="' + esc(a.ref) + '|' + v.version +
              '" title="回退到旧版本 v' + v.version + '（不删新版）">回退 v' + v.version + '</button>').join('') : '') +
            dl(a.path, PID + '_' + c.name + '_' + SLOT[s] + '_v' + a.version) + '</div></div>').join('') + '</div>'
            : ' <span style="color:var(--txt2);font-size:12px">暂无，用下面上传/生成</span>') + '</div>';
      }).join('') +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:12px">' +
      '<select id="chSlot-' + esc(c.name) + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' + slotOpts + '</select>' +
      '<input type="file" id="chFile-' + esc(c.name) + '" accept="image/*">' +
      '<button class="btn btn-ghost btn-sm" data-char-upload="' + esc(c.name) + '">上传设定图</button>' +
      inp3('chPrompt-' + esc(c.name), '生成提示词（主设定图默认三视图+4表情同图，填人物特征/识别标记）') +
      '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="chConfirm-' + esc(c.name) + '"> 确认计费（原配置）</label>' +
      '<button class="btn btn-primary btn-sm" data-char-gen="' + esc(c.name) + '">生成设定图（' +
      (d.suite === 'muse' ? 'Muse建任务' : '原配置') + '）</button></div></div>';
    return '<h3 style="margin:4px 0 6px">人物保存区</h3>' +
      '<p style="color:var(--txt2);font-size:12px">人物设定图统一保存在项目 设定集/人物/&lt;角色&gt;/，登记 REF-CHAR；' +
      '主设定图统一一张图含三视图+4表情（喜/怒/哀/惊），表情槽仅作补充上传。选定锁定后，分镜/视频生成提及人名或指定人物时自动挂锁定设定图作参考。先锁资产再生成，前4镜先测一致性。</p>' +
      (chars.length ? chars.map(card).join('')
        : '<p style="color:var(--txt2)">还没有人物。先在下面新建人物，填识别标记，再上传/生成三视图+4表情设定图并锁定。</p>') +
      '<div style="border:1px dashed var(--line);border-radius:12px;padding:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      inp3('chNewName', '新人物名') + inp3('chNewMark', '识别标记（如黑框眼镜+左手腕旧手表）') +
      inp3('chNewVoice', '固定音色（B套）') +
      '<button class="btn btn-primary btn-sm" id="chNew">新建人物</button>' +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>';
  }
  if (NODE.view === 'drafts') {
    const items = d.trash || [];
    return '<h3 style="margin:4px 0 10px">草稿箱（软删除，可恢复）</h3>' +
      (items.length ? items.map(i => '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px">' +
        esc(i.kind) + ' · ' + esc(i.ref || (i.seg + (i.version ? ' v' + i.version : ''))) + ' · ' + esc(i.ep || '') +
        ' <button class="btn btn-primary btn-sm" data-trash-restore="' + esc(i.id) + '">恢复</button></div>').join('')
        : '<p style="color:var(--txt2)">草稿箱为空。删除资产/视频版本/整段会先到这里，可恢复。</p>') +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
  }
  return '<p style="color:var(--txt2)"></p>';
}

function bindNodeView() {
  const body = document.getElementById('nodesBody'), d = NODE.data;
  const msg = t => { const el = document.getElementById('nodeMsg');
    if (el) { const errN = (String(t).match(/ERROR:/g) || []).length;
      el.textContent = String(t).length > 220
        ? String(t).slice(0, 180) + ' …（共 ' + (errN || '多') + ' 条，点顶部横幅「展开详情」看全文）'
        : t;
      el.style.cssText = 'margin-left:10px;font-size:14px;font-weight:700;color:' +
      (/失败|冲突|未确认|超段/.test(t) ? '#ff7b7b' : '#7ee2b8'); }
    notify(t); };
  body.querySelectorAll('[data-ndoc]').forEach(b => b.onclick = async () => {
    if (!(await _confirmLeaveNodeText(PID, d.episode, b.dataset.ndoc))) return;
    NODE.doc = b.dataset.ndoc; renderNodeWorkbench();
  });
  body.querySelectorAll('[data-stage-gen]').forEach(b => b.onclick = () => {
    const [stage, label] = b.dataset.stageGen.split('|');
    const instr = (document.getElementById('nodeStageInstr') || {}).value || '';
    runStage(stage, label, b, { ep: (NODE.data || {}).episode, instruction: instr, suite: (NODE.data || {}).suite })
      .then(() => openNodeWorkbench());
  });
  body.querySelectorAll('[data-pd-upload-prompts]').forEach(b => b.onclick = () =>
    pdUploadSegmentPrompts((NODE.data || {}).episode || 'EP001',
      async () => { NODE.doc = '视频提示词.md'; openNodeWorkbench(); }));
  body.querySelectorAll('[data-char-table-open]').forEach(b => b.onclick = () =>
    openCharacterTable((NODE.data || {}).episode || 'EP001',
      async () => openNodeWorkbench()));
  body.querySelectorAll('[data-pd-upload-doc]').forEach(b => b.onclick = () =>
    pdUploadDoc(b.dataset.pdUploadDoc, (NODE.data || {}).episode || 'EP001',
      async (r) => { NODE.doc = r.save_as; openNodeWorkbench(); }));
  body.querySelectorAll('[data-goto-studio]').forEach(b => b.onclick = () => {
    const [studio, step] = b.dataset.gotoStudio.split('|');
    if (!studio) return;
    if (typeof state !== 'undefined' && state.projects) state.projects[studio] = PID;
    if (typeof window.jump === 'function') window.jump(studio, Number(step) || 1);
    else if (typeof window.showPage === 'function') window.showPage(studio);
  });
  const segBox = document.getElementById('nodeSegBox');
  if (segBox && !segBox.dataset.loaded) {
    segBox.dataset.loaded = '1';
    (async () => {
      const ep = (NODE.data || {}).episode || 'EP001';
      const isMuse = (NODE.data || {}).suite === 'muse';
      const modelOpts = (models, cur) => Object.keys(models || {}).map(k =>
        '<option value="' + k + '"' + (k === cur ? ' selected' : '') + '>' +
        esc(models[k].label) + ' · 段' + models[k].segment_seconds + 's · 参考图≤' +
        models[k].ref_image_max + '</option>').join('');
      try {
        const [sd, settings] = await Promise.all([
          api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/segments?ep=' + encodeURIComponent(ep)),
          api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/settings').catch(() => ({}))]);
        const models = settings.models || {};
        const curModel = 'seedance-2.5'; // 商品短剧固定 Seedance 2.5 480P
        const headBar =
          '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;border:1px solid var(--line);' +
          'border-radius:12px;padding:10px;margin-bottom:10px">' +
          '<b style="font-size:13px">③ 段提示词节点</b>' +
          '<select id="nodeSegModel" title="目标视频模型" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          modelOpts(models, curModel) + '</select>' +
          '<input id="nodeSegInstr" placeholder="修改意见（可选，生成段提示词/视频时最高优先级）" ' +
          'style="flex:1;min-width:220px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<button class="btn btn-primary btn-sm" id="nodeSegGenPrompts">' +
          (isMuse ? '建 Muse 任务' : '原配置') + (sd.segments.length ? '重新生成' : '生成') + '段提示词</button>' +
          '<button class="btn btn-ghost btn-sm" id="nodeSegUploadPrompts" ' +
          'title="上传 .md/.txt 视频提示词（建议文件名「视频提示词.md」），预览校验后确认导入">⬆ 上传视频提示词</button>' +
          '<span style="color:var(--txt2);font-size:12px">在本页直接生成，不用跳工作室；需先有②植入版剧本</span></div>';
        if (!sd.segments.length) {
          segBox.innerHTML = headBar +
            '<p style="color:var(--txt2)">还没有段：选目标模型、填修改意见，点上面在本页生成段提示词；' +
            '设定图可先到左侧「④ 设定图」直接传提示词生成。</p>';
          bindNodeView(); return;
        }
        segBox.innerHTML = headBar +
          '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px">' +
          '<b style="font-size:13px">⑤ 段视频生成</b>' +
          '<select id="nodeSegSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<option value="">跟随项目套（' + (isMuse ? 'Muse ¥0' : '原配置') + '）</option>' +
          '<option value="muse">Muse ¥0</option><option value="api">原配置 API</option></select>' +
          '<label style="font-size:13px">分辨率 <select id="nodeSegResolution" ' +
          (isMuse ? 'disabled title="Muse ¥0 固定档位，不可选分辨率；切付费模型后可选" ' : 'title="切换分辨率，段价与总价实时联动" ') +
          'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          pdResolutionOptions(sd) + '</select></label>' +
          (isMuse ? '<span style="color:var(--txt2);font-size:12px">Muse ¥0 固定档位</span>' : '') +
          '<span style="color:var(--txt2);font-size:12px">模型 ' + esc(sd.model_label) + ' · ' + esc(sd.resolution) +
          ' · 共 ' + sd.segments.length + ' 段 / ' + sd.total_seconds + 's · 生成缺失 ' +
          (sd.missing_count ?? 0) + ' 段预览 ¥' + (sd.preview_missing_cost ?? 0) +
          (sd.price_estimated ? '（估算）' : '') + ' · 全部可生成段对照 ¥' + sd.preview_total_cost +
          '<span data-seg-batch>' + esc(segBatchText(sd)) + '</span></span>' +
          '<button class="btn btn-primary btn-sm" id="nodeSegGenAll"' +
          ' data-missing-count="' + (sd.missing_count ?? 0) + '" data-missing-cost="' + (sd.preview_missing_cost ?? 0) + '"' +
          (((sd.running_segments || []).length || (sd.unknown_segments || []).length)
            ? ' disabled title="已有段在生成中，不要重复提交"'
            : (sd.segments.length && sd.segments.every(s => (s.versions || []).length)
              ? ' disabled title="全部段都已有版本，无需生成；单段可点重新生成"' : '')) +
          '>' + ((sd.running_segments || []).length ? '⏳ 生成中…'
            : (sd.segments.length && sd.segments.every(s => (s.versions || []).length)
              ? '全部已生成'
              : '生成缺失' + (sd.missing_count ?? 0) + '段' +
                (isMuse ? '（建 Muse 任务）' : '（预览 ¥' + (sd.preview_missing_cost ?? 0) + '）'))) + '</button>' +
          '<button class="btn btn-ghost btn-sm" id="nodeSegSplice">拼接成片</button>' +
          '<button class="btn btn-ghost btn-sm" id="nodeSegDownloadZip" ' +
          'title="打包下载全部已选定版段视频，文件名按段序补零命名，方便剪辑">⬇ 批量下载选定版</button>' +
          (sd.splice ? '<a class="btn btn-ghost btn-sm" href="/api/projects/' +
            encodeURIComponent(PID) + '/nodes/asset/file?path=' +
            encodeURIComponent(sd.splice.path) + '&download=1&dl_name=' +
            encodeURIComponent(sd.splice.download_name) + '" download>⬇ 下载成片</a>' : '') +
          '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="product|5">↗ 工作室第5步</button></div>' +
          (sd.errors && sd.errors.length
            ? '<p style="color:#ff8a8e;font-size:12px">格式问题：' + esc(sd.errors.slice(0, 5).join('；')) + '</p>' : '') +
          segToolbarHtml(sd.segments) +
          '<div class="seg-grid">' + sd.segments.map(sg => {
            const thumbs = sg.uploads.map(u => '<div style="text-align:center">' + (u.exists
              ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                encodeURIComponent(u.path) + '" target="_blank" title="图' + u.n + ' ' + esc(u.name) + '">' +
                '<img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                encodeURIComponent(u.path) + '" style="width:54px;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:6px;display:block"></a>'
              : missingThumbBox(u)) +
              '<div style="font-size:11px;color:var(--txt2);max-width:62px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' +
              esc(u.file) + '">图' + u.n + ' ' + esc(u.name) + '</div>' +
              '<label class="btn btn-ghost btn-sm" title="' + esc('上传任意图片，自动按资产名对应：' + u.file) + '" style="font-size:11px;padding:2px 6px">' + (u.exists ? '换图' : '上传') +
              '<input type="file" accept=".jpg,.jpeg,.png,.webp" style="display:none" data-node-seg-upload="' +
              esc(u.file) + '|' + esc(u.name) + '"></label></div>').join('');
            const sel = sg.versions.find(v => v.version === sg.selected);
            const video = sel ? '<video controls preload="metadata" src="/api/projects/' +
              encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(sel.path) + '"></video>' : '';
            return '<div class="seg-card" data-seg-card data-seg-index="' + sg.index +
              '" data-seg-tags="' + segTags(sg) + '">' +
              '<div class="seg-title"><b title="' + esc(sg.label || ('段' + sg.index)) + '｜' + esc(sg.title) + '">' +
              esc(sg.label || ('段' + sg.index)) + '｜' + esc(sg.title) + '</b><span class="seg-meta">' +
              segDurationText(sg) + '</span></div>' +
              '<div style="display:flex;gap:5px;flex-wrap:wrap">' + thumbs + '</div>' +
              '<div data-seg-status="' + sg.index + '" style="color:var(--txt2);font-size:12px">' + esc(segStatusText(sg)) + '</div>' +
              segMissingHtml(sg, '<button class="btn btn-ghost btn-sm" data-node-go-assets="1">去④补齐</button>') +
              '<details><summary style="color:var(--txt2);font-size:12px;cursor:pointer">提示词（可编辑）</summary>' +
              '<textarea data-node-seg-prompt="' + sg.index + '" style="width:100%;min-height:110px;margin-top:6px;' +
              'background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px;font-size:12px">' +
              esc(sg.prompt) + '</textarea>' +
              '<button class="btn btn-ghost btn-sm" style="margin-top:6px" data-node-seg-prompt-save="' +
              sg.index + '">保存本段提示词</button></details>' +
              video +
              '<div class="seg-actions"><div class="seg-act-row seg-act-main">' +
              '<button class="btn btn-primary btn-sm seg-gen-btn" data-node-seg-gen="' + sg.index +
              '" data-node-seg-missing="' + esc(sg.missing.join('、')) + '"' +
              (segJobActive(sg) ? ' disabled title="本段生成中，不要重复提交以免重复扣费"' : '') + '>' +
              (segJobUnknown(sg) ? '⚠ 状态不明' : (segJobActive(sg) ? '⏳ 生成中…' : (sg.versions.length ? '重新生成本段' : '生成本段'))) + '</button>' +
              (sel ? '<a class="btn btn-ghost btn-sm seg-dl-btn" href="' + segDlHref(sel, sg, ep) +
                '" download title="下载选定版 v' + sel.version + '">下载</a>' : '') +
              '</div><div class="seg-act-row seg-act-sub"' +
              ((sg.versions.length || segJobRecoverable(sg) || segJobUnknown(sg)) ? '' : ' style="display:none"') +
              '><span class="seg-ver-chips">' + segChipsHtml(sg, true, ep) + '</span>' +
              segRecoverHtml(sg, '', 'data-node-seg-recover="' + sg.index + '"') +
              segResolveHtml(sg, '', 'data-node-seg-resolve="' + sg.index + '"') +
              '</div></div></div>';
          }).join('') + '</div>';
        segBox._segments = sd.segments;
        segBox._segEp = ep;
        segBox._segNode = true;
        segBox._segRefresh = () => openNodeWorkbench();
        bindSegToolbar(segBox);
        segPollIfRunning(sd, () => openNodeWorkbench(),
          () => api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/segments?ep=' + encodeURIComponent(ep)),
          segBox, ep);
        const nodeDlZip = segBox.querySelector('#nodeSegDownloadZip');
        if (nodeDlZip) nodeDlZip.onclick = () => downloadSelectedSegs(sd.segments, ep);
        segBox.querySelectorAll('[data-node-go-assets]').forEach(b => b.onclick = () => {
          NODE.view = 'assets'; renderNodeWorkbench(); });
        bindNodeView();
      } catch (e) { segBox.innerHTML = '<p>段数据加载失败：' + esc(e.message) + '</p>'; }
    })();
  }
  const nodeResEl = document.getElementById('nodeSegResolution');
  if (nodeResEl && !nodeResEl.dataset.wired) {
    nodeResEl.dataset.wired = '1';
    nodeResEl.onchange = async () => {
      nodeResEl.disabled = true;
      try {
        await pdSaveSettings({ resolution: nodeResEl.value });
        msg('分辨率已切换 ' + nodeResEl.value + '，段价与总价已更新');
        openNodeWorkbench();
      } catch (e) { msg('切换分辨率失败：' + e.message); nodeResEl.disabled = false; }
    };
  }
  const nodeModelEl = document.getElementById('nodeSegModel');
  if (nodeModelEl && !nodeModelEl.dataset.wired) {
    nodeModelEl.dataset.wired = '1';
    nodeModelEl.onchange = async () => {
      try {
        await pdSaveSettings({ target_model: nodeModelEl.value });
        msg('目标模型已切换，分辨率档位已按新模型刷新');
        openNodeWorkbench();
      } catch (e) { msg('切换模型失败：' + e.message); }
    };
  }
  const segSuiteVal = () => (document.getElementById('nodeSegSuite') || {}).value || null;
  const segResVal = () => (document.getElementById('nodeSegResolution') || {}).value || null;
  const segInstrVal = () => (document.getElementById('nodeSegInstr') || {}).value || '';
  const segModelVal = () => (document.getElementById('nodeSegModel') || {}).value || null;
  const uploadPromptsBtn = document.getElementById('nodeSegUploadPrompts');
  if (uploadPromptsBtn) uploadPromptsBtn.onclick = () =>
    pdUploadSegmentPrompts((NODE.data || {}).episode || 'EP001',
      async () => { openNodeWorkbench(); });
  const genPromptsBtn = document.getElementById('nodeSegGenPrompts');
  if (genPromptsBtn) genPromptsBtn.onclick = async () => {
    genPromptsBtn.disabled = true;
    try {
      const model = segModelVal();
      if (model) await api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/settings',
        { method: 'PUT', body: JSON.stringify({ target_model: model }) });
      await runStage('segment-prompts', '段视频提示词', genPromptsBtn,
        { ep: (NODE.data || {}).episode, instruction: segInstrVal(),
          suite: (NODE.data || {}).suite });
      openNodeWorkbench();
    } catch (e) { msg('生成段提示词失败：' + e.message); genPromptsBtn.disabled = false; }
  };
  body.querySelectorAll('[data-node-seg-prompt-save]').forEach(b => b.onclick = async () => {
    const idx = b.dataset.nodeSegPromptSave;
    const ta = body.querySelector('[data-node-seg-prompt="' + idx + '"]');
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const saved = await api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/segments/' + idx +
        '/prompt?ep=' + encodeURIComponent(ep),
        { method: 'PUT', body: JSON.stringify({ prompt: ta.value }) });
      msg('段' + idx + ' 提示词已保存回 视频提示词.md' +
        (saved.duration_mismatch
          ? '；⏱ ' + saved.duration_mismatch.message : ''));
    } catch (e) { msg('保存提示词失败：' + e.message); }
  });
  body.querySelectorAll('[data-node-seg-upload]').forEach(inp => inp.onchange = async () => {
    const [file, name] = inp.dataset.nodeSegUpload.split('|');
    if (!inp.files[0]) return;
    if (!(await confirmUploadName(inp.files[0].name, file, exists))) { inp.value = ''; msg('已取消上传'); return; }
    const ep = (NODE.data || {}).episode || 'EP001';
    const kind = file.startsWith('s') && /s\d+_/.test(file) ? 'scene'
      : (/使用/.test(name) ? 'product_use' : (/产品|包装/.test(name) ? 'product' : 'prop'));
    try {
      await pdAssetUpload(inp.files[0], kind, name, file, ep);
      msg('已上传/替换 ' + file + '（旧图备份历史）'); openNodeWorkbench();
    } catch (e) { msg('上传失败：' + e.message); inp.value = ''; }
  });
  // 选版/恢复下载/解除拦截由 bindSegToolbar 委托增量处理，不整页刷新
  body.querySelectorAll('[data-node-seg-gen]').forEach(b => b.onclick = async () => {
    const idx = Number(b.dataset.nodeSegGen);
    if (b.dataset.nodeSegMissing) {
      msg('段' + idx + ' 还缺设定图：' + b.dataset.nodeSegMissing +
        '。先在卡片上上传，或到左侧「④ 设定图」补齐，再回来生成本段。');
      return;
    }
    const suite = segSuiteVal();
    const useMuse = suite === 'muse' || (!suite && (NODE.data || {}).suite === 'muse');
    const ep = (NODE.data || {}).episode || 'EP001';
    let seg = null, sd = null;
    try {
      sd = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segments?ep=' + encodeURIComponent(ep));
      seg = (sd.segments || []).find(x => x.index === idx);
    } catch (e) { msg('段数据加载失败：' + e.message); return; }
    if (!seg) { msg('段' + idx + ' 不存在，刷新后再试'); return; }
    if (seg.ref_over_limit) {
      msg('段' + idx + ' 参考素材超限（图片≤10/视频≤5/音频≤5），回③拆段或减挂后再生成。');
      return;
    }
    const form = await segRegenForm(seg, { isMuse: useMuse, ep,
      modelLabel: sd.model_label, resolution: segResVal() || sd.resolution,
      instruction: segInstrVal(),
      extraWarn: (seg.mount_missing || []).length
        ? ' · 出镜漏挂：' + seg.mount_missing.map(x => x.name + (x.look || '')).join('、') +
          '（不阻断，脸可能不一致）' : '' });
    if (!form) return;
    b.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segments/' + idx + '/generate?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify({ confirm: !useMuse, suite,
          model: segModelVal(), resolution: segResVal(),
          instruction: form.instruction, prompt_override: form.prompt }) });
      msg(useMuse ? '段' + idx + ' 已建 Muse 任务，巡检生成回写后确认选版'
                 : '段' + idx + ' 已提交生成（job ' + r.id + '），段卡显示生成中并自动更新，不要重复点');
      if (segBox) {
        segBox._segEp = ep;
        segBox._segNode = true;
        segBox._segRefresh = () => openNodeWorkbench();
        seg.job = { ...(seg.job || {}), model: sd.model_label,
          resolution: segResVal() || sd.resolution };
        segMarkRunning(segBox, seg);
      } else setTimeout(openNodeWorkbench, 800);
    } catch (e) { msg('生成失败：' + e.message); b.disabled = false; }
  });
  const genAllBtn = document.getElementById('nodeSegGenAll');
  if (genAllBtn) genAllBtn.onclick = async () => {
    const suite = segSuiteVal();
    const useMuse = suite === 'muse' || (!suite && (NODE.data || {}).suite === 'muse');
    if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
      rows: [{ label: '范围', value: 'API 套生成缺失 ' + (genAllBtn.dataset.missingCount || 0) + ' 段（已生成/缺图/超限段不跑不扣费）' },
        { label: '预览总价', value: '¥' + (genAllBtn.dataset.missingCost || 0) + '（估算，实际扣费以平台流水为准）', tone: 'cost' }],
      message: '将调用付费模型逐段生成缺失段。' }))) return;
    genAllBtn.disabled = true;
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segments/generate-all?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify({ confirm: !useMuse, suite,
          model: segModelVal(), resolution: segResVal(), instruction: segInstrVal() }) });
      msg(useMuse ? '已建 ' + r.created.length + ' 个 Muse 段任务（巡检≤6段/批）'
                  : '批量已提交（job ' + r.id + '，共 ' + r.total + ' 段），段卡显示排队/生成中并自动更新');
      setTimeout(openNodeWorkbench, 800);
    } catch (e) { msg('一键生成失败：' + e.message); genAllBtn.disabled = false; }
  };
  const spliceBtn = document.getElementById('nodeSegSplice');
  if (spliceBtn) spliceBtn.onclick = async () => {
    spliceBtn.disabled = true;
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/splice?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: '{}' });
      msg('成片已拼接：' + r.path + '（' + r.segments + ' 段）');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('拼接失败：' + e.message); spliceBtn.disabled = false; }
  };
  // ④设定图节点页内独立操作：清单/补缺图/传提示词生成/上传替换
  const pdBox = document.getElementById('nodePdAssetsBox');
  if (pdBox && !pdBox.dataset.loaded) {
    pdBox.dataset.loaded = '1';
    (async () => {
      const ep = (NODE.data || {}).episode || 'EP001';
      try {
        const d = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets?ep=' + encodeURIComponent(ep));
        const kindLabel = { character: '人物', scene: '场景首帧', prop: '道具',
                            product: '产品图（原图）', product_use: '产品使用图' };
        if (!d.assets.length) {
          pdBox.innerHTML = '<p style="color:var(--txt2);font-size:12px">还没有设定图清单：' +
            '用下面表单直接传提示词生成第一张，或生成③段提示词后这里按素材清单列缺图；' +
            '也可以先打开素材库批量上传自己生成的图片。</p>' +
            '<div class="btn-row">' + pdMaterialsBrowserBtn() + '</div>' +
            pdUnreferencedHtml(d);
          bindPdMaterialsBrowser(pdBox, async () => openNodeWorkbench());
          bindPdUnreferenced(pdBox, d, ep, async () => openNodeWorkbench());
          return;
        }
        pdBox.innerHTML = charTableBanner(d) +
          '<p style="color:var(--txt2);font-size:12px"><span data-asset-count>' + esc(assetCountText(d)) + '</span>' +
          ' <button class="btn btn-primary btn-sm" id="nodePdGenMissing"' +
          (((d.batch_job && ['queued', 'running'].includes(d.batch_job.status)) || !assetBatchCount(d))
            ? ' disabled title="没有可生成的缺图或批量生成进行中"' : '') +
          '>' + (assetBatchCount(d)
            ? '批量生成缺图（' + assetBatchCount(d) + ' 张）'
            : '批量生成缺图（无缺图）') + '</button>' +
          ' <label class="btn btn-ghost btn-sm" title="多选任意文件名图片，系统按③资产名自动对应命名；映射先确认">批量上传（自动对应）' +
          '<input type="file" multiple accept=".jpg,.jpeg,.png,.webp" style="display:none" id="nodePdBatchUpload"></label> ' +
          pdAssetsDownloadZipBtn(d, ep) + ' ' + pdMaterialsBrowserBtn() + '</p>' +
          assetProgressHtml(d) +
          '<div data-asset-grid style="display:flex;flex-wrap:wrap;gap:12px">' + d.assets.map(a =>
            '<div data-asset-card="' + esc(a.file) + '" data-asset-kind-text="' + esc((kindLabel[a.kind] || a.kind) + ' · ' + (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : '') + (a.custom ? ' · 自定义' : '')) + '" style="width:150px;display:flex;flex-direction:column;gap:4px' + (a.skip_generate ? ';opacity:.55;filter:grayscale(.6)' : '') + '"><div data-asset-thumb>' + (a.exists
              ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                encodeURIComponent(a.path) + '&v=' + (a.mtime || 0) + '-' + (a.size || 0) + '" target="_blank" title="' + esc(a.file) + '"><img src="/api/projects/' +
                encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) + '&v=' + (a.mtime || 0) + '-' + (a.size || 0) +
                '" style="width:150px;max-width:100%;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:8px;display:block"></a>'
              : missingAssetBox(a)) + '</div>' +
            '<div data-asset-meta style="font-size:12px;color:var(--txt2);line-height:1.4">' +
            assetCardMeta(a, (kindLabel[a.kind] || a.kind) + ' · ' +
              (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : '') +
              (a.custom ? ' · 自定义' : '')) + '</div>' +
            '<div data-asset-status="' + esc(a.file) + '" style="font-size:12px;line-height:1.5;color:' +
            (a.job && a.job.status === 'error' ? '#ff8a8e' : 'var(--txt2)') + '">' +
            esc(assetStatusText(a)) + '</div>' +
            '<div data-asset-actions style="display:flex;flex-wrap:wrap;gap:4px;margin-top:auto">' +
            (a.kind === 'product'
              ? '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" disabled title="产品图用上传原图，不 AI 重画">产品图用原图</button>'
              : '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" data-pd-asset-gen="' + esc(a.file) + '|' + esc(a.kind) +
                '|' + esc(a.name) + '" data-asset-gen-ready="改提示词重生" data-asset-gen-missing="传提示词生成"' + (assetJobActive(a) ? ' disabled title="本图生成中，不要重复提交"' : '') + '>' +
                (assetJobActive(a) ? (a.job.status === 'queued' ? '⏳ 排队中…' : '⏳ 生成中…')
                  : (a.job && a.job.status === 'error' && !assetDownloadFailed(a) ? '重试生成' : (a.exists ? '改提示词重生' : '传提示词生成'))) + '</button>') +
            pdAssetMoreHtml(a, '<label class="btn btn-ghost btn-sm" title="' + esc('上传任意图片，自动按资产名对应：' + a.file) + '" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px;text-align:center">' +
            (a.exists ? '上传替换' : '上传图片') + '<input type="file" accept=".jpg,.jpeg,.png,.webp" style="display:none" ' +
            'data-pd-asset-upload="' + esc(a.file) + '|' + esc(a.kind) + '|' + esc(a.name) + '|' + (a.exists ? '1' : '') + '"></label>') + '</div></div>').join('') + '</div>' +
          pdUnreferencedHtml(d);
        bindPdRedownload(pdBox, ep, async () => openNodeWorkbench()); bindPdAssetSkip(pdBox, ep, async () => openNodeWorkbench()); bindPdAssetDelete(pdBox, ep, async () => openNodeWorkbench());
        bindPdLibraryPick(pdBox, ep, async () => openNodeWorkbench());
        bindPdMaterialsBrowser(pdBox, async () => openNodeWorkbench());
        bindCharTableGen(pdBox, ep, async () => openNodeWorkbench()); bindCharPrompts(pdBox, ep, async () => openNodeWorkbench(), d);
        bindAssetPromptCards(pdBox, ep, async () => openNodeWorkbench());
        bindPdUnreferenced(pdBox, d, ep, async () => openNodeWorkbench());
        bindAssetCancel(pdBox, ep, async () => openNodeWorkbench(), () =>
          api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets?ep=' + encodeURIComponent(ep)));
        assetPollIfRunning(d, async () => openNodeWorkbench(), () =>
          api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets?ep=' + encodeURIComponent(ep)), ep);
        const batchInp = pdBox.querySelector('#nodePdBatchUpload');
        if (batchInp) batchInp.onchange = async () => {
          if (!batchInp.files.length) return;
          msg('批量上传中（自动对应）…');
          const r = await pdAssetUploadBatch([...batchInp.files], d.assets, ep);
          msg(pdBatchResultText(r)); openNodeWorkbench();
        };
        bindNodeView();
      } catch (e) { pdBox.innerHTML = '<p>设定图清单加载失败：' + esc(e.message) + '</p>'; }
    })();
  }
  const pdChannels = pdImageChannels(d);
  const pdChanSel = document.getElementById('pdChannel');
  const pdCurrentChannel = () => pdChannelOf(pdChannels,
    (pdChanSel && pdChanSel.value) ||
    pdDefaultChannel(pdChannels, d.paid_allowed, false).value);
  if (pdChanSel && !pdChanSel.dataset.wired) {
    pdChanSel.dataset.wired = '1';
    pdChanSel.onchange = () => pdRememberChannel(pdChanSel.value);
  }
  const pdCustomBody = async (preview, confirm, chan) => {
    chan = chan || pdCurrentChannel();
    let refPath = (document.getElementById('pdRefPath') || {}).value || '';
    const refFile = (document.getElementById('pdRefFile') || {}).files;
    if (!preview && refFile && refFile[0]) {
      const fd = new FormData(); fd.append('file', refFile[0]);
      const qs = new URLSearchParams({ category: 'prop',
        name: '参考图_' + ((document.getElementById('pdName') || {}).value || '设定图') });
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
        '/nodes/asset/upload?' + qs, { method: 'POST', body: fd });
      if (!res.ok) throw new Error('参考图上传失败：' + res.status);
      refPath = (await res.json()).path;
    } else if (preview && refFile && refFile[0] && !refPath) {
      refPath = '输入/参考图/待上传.png';  // 预览只估价，参考图生图能力校验用占位路径
    }
    return { kind: document.getElementById('pdKind').value,
      name: document.getElementById('pdName').value.trim(),
      file_id: document.getElementById('pdFileId').value.trim(),
      prompt: document.getElementById('pdPrompt').value,
      ...pdChannelBody(chan),
      aspect: document.getElementById('pdAspect').value,
      reference_path: refPath, preview, confirm,
      allow_incomplete: !!window.__pdAllowIncomplete };
  };
  const pdMsg = t => { const el = document.getElementById('pdCustomMsg');
    if (el) el.textContent = t; notify(t); };
  const pdPreviewBtn = document.getElementById('pdCustomPreview');
  if (pdPreviewBtn) pdPreviewBtn.onclick = async () => {
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const chan = pdCurrentChannel();
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/custom?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify(await pdCustomBody(true, false, chan)) });
      pdMsg('预览价：' + pdChannelCostText(chan, 1) +
        (r.note ? '（' + r.note + '）' : ''));
    } catch (e) { pdMsg('预览失败：' + e.message); }
  };
  const pdGenBtn = document.getElementById('pdCustomGen');
  if (pdGenBtn) pdGenBtn.onclick = async () => {
    const kind = document.getElementById('pdKind').value;
    let chan = pdCurrentChannel();
    if (kind !== 'product') {
      const needsRef = kind === 'product_use' ||
        !!((document.getElementById('pdRefPath') || {}).value) ||
        !!(((document.getElementById('pdRefFile') || {}).files || [])[0]);
      const def = pdChannelUsable(chan, d.paid_allowed, needsRef) ? chan
        : pdDefaultChannel(pdChannels, d.paid_allowed, needsRef);
      const subOf = c => pdChannelCostText(c, 1) + (c.note ? ' · ' + c.note : '') +
        (d.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '');
      const v = await appForm({
        title: '生成设定图', icon: '🖼', sub: subOf(def),
        okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
        fields: [{ key: 'channel', label: '生图模型', type: 'select', value: def.value,
          options: pdChannelOptions(pdChannels, d.paid_allowed, needsRef),
          hint: '默认火山 Seedream；火山欠费时可换 Muse ¥0 或其他通道，选择会记住' }],
        onOpen: helpers => pdBindChannelForm(helpers, pdChannels, 1, subOf),
      });
      if (!v) return;
      chan = pdChannelOf(pdChannels, v.channel);
      pdRememberChannel(chan.value);
      if (pdChanSel) pdChanSel.value = chan.value;
    }
    window.__pdAllowIncomplete = false;
    const promptText = document.getElementById('pdPrompt').value || '';
    if (kind !== 'product' && /道具图[:：]场景首帧|提示词不完整/.test(promptText)) {
      if (!(await appConfirm({ icon: '⛔', title: '提示词不完整',
          msg: '提示词只剩模板空句、没有主体描述，生成会自由发挥。建议补充画面描述再生成。仍要按当前提示词生成吗？',
          okText: '仍要生成' }))) return;
      window.__pdAllowIncomplete = true;
    }
    pdGenBtn.disabled = true;
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/custom?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify(
            await pdCustomBody(false, chan.provider !== 'muse', chan)) });
      pdMsg(r.status === 'copied_original' ? '已用上传原图登记产品图 ' + r.file
        : r.suite === 'muse' ? '已提交 Muse 设定图生成，卡片显示排队/等待回写'
        : '已提交生成 ' + r.file + '（' + (r.model_label || '') + '），卡片显示生成中与已用时');
      setTimeout(openNodeWorkbench, 700);
    } catch (e) {
      pdMsg('生成失败：' + e.message + pdRetrySuffix(e.message) +
        '；可在确认框换 Muse ¥0 或其他生图模型重试');
      pdGenBtn.disabled = false;
    }
  };
  const pdUpload = document.getElementById('pdUploadFile');
  if (pdUpload) pdUpload.onchange = async () => {
    if (!pdUpload.files[0]) return;
    const ep = (NODE.data || {}).episode || 'EP001';
    const qs = new URLSearchParams({ kind: document.getElementById('pdKind').value,
      name: document.getElementById('pdName').value.trim() || pdUpload.files[0].name,
      file_id: document.getElementById('pdFileId').value.trim(), ep });
    const fd = new FormData(); fd.append('file', pdUpload.files[0]);
    const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/assets/upload?' + qs, { method: 'POST', body: fd });
    if (!res.ok) { pdMsg('上传失败：' + res.status); return; }
    pdMsg('设定图已上传登记'); openNodeWorkbench();
  };
  body.querySelectorAll('[data-pd-asset-gen]').forEach(b => b.onclick = async () => {
    const [file, kind, name] = b.dataset.pdAssetGen.split('|');
    document.getElementById('pdKind').value = kind;
    document.getElementById('pdName').value = name;
    document.getElementById('pdFileId').value = file;
    const ta = document.getElementById('pdPrompt');
    // 回填按③引用段总结的专属提示词（场景空镜/人物外貌），可改后生成
    try {
      const ep = (NODE.data || {}).episode || 'EP001';
      const dd = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets?ep=' + encodeURIComponent(ep));
      const hit = (dd.assets || []).find(x => x.file === file) || {};
      if (hit.prompt) ta.value = hit.prompt;
      pdMsg('已填入 ' + file + ' 的总结提示词，确认/改后点「生成设定图」' +
        (hit.prompt_note ? '；⚠ ' + hit.prompt_note : ''));
    } catch (e) { pdMsg('已填入 ' + file + '，改提示词后点「生成设定图」'); }
    ta.focus(); ta.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
  body.querySelectorAll('[data-pd-asset-upload]').forEach(inp => inp.onchange = async () => {
    const [file, kind, name, exists] = inp.dataset.pdAssetUpload.split('|');
    if (!inp.files[0]) return;
    if (!(await confirmUploadName(inp.files[0].name, file, exists))) { inp.value = ''; msg('已取消上传'); return; }
    const ep = (NODE.data || {}).episode || 'EP001';
    try {
      await pdAssetUpload(inp.files[0], kind, name, file, ep);
      msg('已上传 ' + file + '（旧图备份历史，工作室④同源可见）'); openNodeWorkbench();
    } catch (e) { msg('上传失败：' + e.message); inp.value = ''; }
  });
  const pdMissingBtn = document.getElementById('nodePdGenMissing');
  if (pdMissingBtn) pdMissingBtn.onclick = async () => {
    const ep = (NODE.data || {}).episode || 'EP001';
    let chan;
    let promptVariableOverrides = {};
    try {
      const dd = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets?ep=' + encodeURIComponent(ep));
      const incomplete = (dd.missing || []).filter(a => a.prompt_incomplete);
      const billable = (dd.missing || []).filter(a => a.kind !== 'product' && !a.prompt_incomplete);
      const channels = pdImageChannels(dd);
      const needsRef = billable.some(a => a.kind === 'product_use' ||
        String(a.prompt_note || '').includes('生成参考'));
      const def = pdDefaultChannel(channels, dd.paid_allowed, needsRef);
      const subOf = c => `生成全部缺图 ${(dd.missing || []).length} 张（其中计费 ${billable.length} 张）· ` +
        pdChannelCostText(c, billable.length) + (c.note ? ' · ' + c.note : '') +
        (incomplete.length ? ` · ⛔ 提示词不完整 ${incomplete.length} 张将跳过不计费（${incomplete.map(a => a.file).join('、')}），补充描述后单张生成` : '') +
        (dd.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '') +
        ' · 每张提示词双框：固定框折叠只读，差异框可改（改后锁定）';
      const v = await appForm({
        title: '生成全部缺图', icon: '🖼', sub: subOf(def),
        okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
        fields: [{ key: 'channel', label: '生图模型（整批统一）', type: 'select',
          value: def.value,
          options: pdChannelOptions(channels, dd.paid_allowed, needsRef),
          hint: '默认火山 Seedream；火山欠费时可换 Muse ¥0 或其他通道，选择会记住' },
          ...billable.flatMap((a, i) => pdDualFields(
            'prompt_' + i, a, { collapseFixed: true, fileLabel: true }))],
        onOpen: helpers => pdBindChannelForm(helpers, channels, billable.length, subOf),
      });
      if (!v) return;
      chan = pdChannelOf(channels, v.channel);
      pdRememberChannel(chan.value);
      billable.forEach((a, i) => {
        const t = String(v['prompt_' + i + '_variable'] || '').trim();
        if (t !== String(a.prompt_variable || '').trim()) {
          promptVariableOverrides[a.file] = t;
        }
      });
    } catch (e) { msg('生成缺图失败：' + e.message); return; }
    pdMissingBtn.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/generate?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify({ confirm: chan.provider !== 'muse',
            prompt_variable_overrides: promptVariableOverrides,
            ...pdChannelBody(chan) }) });
      msg('批量生成已提交（共 ' + r.total + ' 张 · ' + (r.model_label || '') +
        '），看进度面板 x/N 与当前张，可取消未开始的');
      setTimeout(openNodeWorkbench, 700);
    } catch (e) {
      msg('生成缺图失败：' + e.message + pdRetrySuffix(e.message) +
        '；可在确认框换 Muse ¥0 或其他生图模型重试');
      pdMissingBtn.disabled = false;
    }
  };
  body.querySelectorAll('[data-ncat]').forEach(b => b.onclick = () => { NODE.cat = b.dataset.ncat; renderNodeWorkbench(); });
  body.querySelectorAll('[data-qkind]').forEach(b => b.onclick = () => { NODE.qKind = b.dataset.qkind; renderNodeWorkbench(); });
  body.querySelectorAll('[data-qstatus]').forEach(b => b.onclick = () => { NODE.qStatus = b.dataset.qstatus; renderNodeWorkbench(); });
  body.querySelectorAll('[data-goto-queue]').forEach(b => b.onclick = () => { NODE.view = 'queue'; renderNodeWorkbench(); });
  body.querySelectorAll('[data-char-save]').forEach(b => b.onclick = async () => {
    const fields = {};
    body.querySelectorAll('[data-char="' + b.dataset.charSave + '"]').forEach(i => { fields[i.dataset.cfield] = i.value; });
    try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/characters',
      { method: 'PUT', body: JSON.stringify({ name: b.dataset.charSave, fields }) }); msg('人物圣经已保存'); }
    catch (e) { msg('保存失败：' + e.message); }
  });
  const chNew = document.getElementById('chNew');
  if (chNew) chNew.onclick = async () => {
    try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/characters',
      { method: 'PUT', body: JSON.stringify({ name: document.getElementById('chNewName').value,
        fields: { '识别标记': document.getElementById('chNewMark').value,
                  '固定音色（B套）': document.getElementById('chNewVoice').value } }) });
      openNodeWorkbench(); } catch (e) { msg('新建失败：' + e.message); }
  };
  body.querySelectorAll('[data-asset-lock]').forEach(b => b.onclick = async () => {
    const [ref, locked] = b.dataset.assetLock.split('|');
    try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/lock?ref=' +
      encodeURIComponent(ref) + '&locked=' + (locked === '1'), { method: 'POST' });
      openNodeWorkbench(); } catch (e) { msg('锁定失败：' + e.message); }
  });
  body.querySelectorAll('[data-asset-regen]').forEach(b => b.onclick = async () => {
    const a = (d.assets || []).find(x => x.ref === b.dataset.assetRegen) || {};
    const v = await appForm({ icon: '🎨', title: '重新生成参考图', okText: '重新生成',
      sub: (a.name || b.dataset.assetRegen) + ' · 当前 v' + (a.version || 1) +
        ' · 新版不覆盖旧图，旧图保留可回退' + (d.suite === 'muse' ? ' · Muse 建任务 ¥0，队列预览确认后登记' : ' · 原配置计费'),
      fields: [
        { key: 'prompt', label: '提示词（可编辑，留空用默认）', type: 'textarea',
          placeholder: '留空则按资产名/槽位与视觉设定生成' },
        { key: 'note', label: '修改意见（可选）', placeholder: '如：眼镜框改细一点、背景换干净浅灰' }] });
    if (!v) return;
    let confirm = false;
    if (d.suite !== 'muse') {
      confirm = await appConfirm({ icon: '🎨', title: '原配置套重新生成',
        message: '将调 ' + ({ volcengine: '火山 Seedream-5.0-flash（¥0.12/张）', siliconflow: '硅基流动', minimax: 'MiniMax Image' }[(d.capabilities || {}).image_provider] || '默认生图通道') +
          ' 计费生成新版本参考图，旧图保留可回退。', okText: '确认出图' });
      if (!confirm) return;
    }
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/nodes/asset/regenerate?ep=' + encodeURIComponent(d.episode || 'EP001'),
        { method: 'POST', body: JSON.stringify({ ref: b.dataset.assetRegen,
          prompt: v.prompt, note: v.note, confirm }) });
      msg(r.suite === 'muse' ? '已建重新生成任务 ' + r.task.task_id + '（目标 v' +
        r.task.target.version + '），巡检回写后到 Muse 队列预览确认，旧图保留'
        : '已重新生成新版本并登记，旧图保留可回退');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('重新生成失败：' + e.message); }
  });
  body.querySelectorAll('[data-asset-version]').forEach(b => b.onclick = async () => {
    const [ref, version] = b.dataset.assetVersion.split('|');
    try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/select-version?ref=' +
      encodeURIComponent(ref) + '&version=' + version, { method: 'POST' });
      msg('已回退到 v' + version + ' 并锁定（其他版本保留）'); openNodeWorkbench(); }
    catch (e) { msg('回退失败：' + e.message); }
  });
  body.querySelectorAll('[data-char-upload]').forEach(b => b.onclick = async () => {
    const name = b.dataset.charUpload, file = document.getElementById('chFile-' + name).files[0];
    if (!file) { msg('先选图片文件'); return; }
    const fd = new FormData(); fd.append('file', file);
    const qs = new URLSearchParams({ category: 'character', name,
      slot: document.getElementById('chSlot-' + name).value });
    const res = await fetch('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/upload?' + qs,
      { method: 'POST', body: fd });
    if (!res.ok) {
      let detail = '';
      try { detail = (await res.json()).detail || ''; } catch (e) { /* 非 JSON 错误体 */ }
      msg('上传失败：' + (detail || res.status)); return;
    }
    msg('已上传 ' + name + ' 设定图'); openNodeWorkbench();
  });
  body.querySelectorAll('[data-char-gen]').forEach(b => b.onclick = async () => {
    const name = b.dataset.charGen;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate', { method: 'POST',
        body: JSON.stringify({ kind: 'image', mode: 'text_to_image',
          prompt: document.getElementById('chPrompt-' + name).value,
          category: 'character', name, slot: document.getElementById('chSlot-' + name).value,
          node_type: 'character', fragments: ['asset_first', 'system_overlay', 'clean_bg'],
          confirm: document.getElementById('chConfirm-' + name).checked }) });
      msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已生成并保存到人物保存区');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('生成失败：' + e.message); }
  });
  const save = document.getElementById('nodeTextSave');
  const nodeTa = document.getElementById('nodeText');
  if (save && nodeTa) {
    const doc = d.texts.concat(d.other_texts || []).find(t => t.name === NODE.doc) || d.texts[0];
    if (_nodeTextEdit && !_nodeTextEditFor(doc.name, d.episode)) _nodeTextEdit = null;
    if (!_nodeTextEdit) _nodeTextEdit = { pid: PID, ep: d.episode, doc: doc.name,
      original: doc.content || '', current: nodeTa.value, dirty: false, save: null };
    const syncNodeText = () => {
      if (!_nodeTextEditFor(doc.name, d.episode)) return;
      _nodeTextEdit.current = nodeTa.value;
      _nodeTextEdit.dirty = nodeTa.value !== _nodeTextEdit.original;
      msg(_nodeTextEdit.dirty ? '有未保存改动（' + nodeTa.value.length + ' 字）' : '');
    };
    nodeTa.addEventListener('input', syncNodeText);
    const saveNodeText = async () => {
      if (!_nodeTextEditFor(doc.name, d.episode)) {
        msg('项目已切换，未保存到新项目；请回原项目重新打开再编辑'); return false;
      }
      if (!nodeTa.value.trim()) {
        msg('内容为空，已拦截：不要存空文档覆盖 ' + doc.name + '，粘贴正文后再保存');
        return false;
      }
      try {
        const editPid = _nodeTextEdit.pid;
        const r = await api('/api/projects/' + encodeURIComponent(editPid) + '/nodes/text', { method: 'PUT',
          body: JSON.stringify({ name: doc.name, content: nodeTa.value, expected_mtime: doc.mtime }) });
        doc.mtime = r.mtime; doc.content = nodeTa.value;
        _nodeTextEdit.original = doc.content; _nodeTextEdit.current = doc.content;
        _nodeTextEdit.dirty = false;
        // 同步共享快照：切回工作室剧本页看到的是同一份最新文档，不再是旧版
        if (window.__REAL__ && window.__REAL__.pid === editPid && window.__REAL__.docs) {
          window.__REAL__.docs[doc.name] = doc.content;
          if (window.__REAL__.doc_mtimes) window.__REAL__.doc_mtimes[doc.name] = r.mtime;
        }
        msg('已保存');
        return true;
      } catch (e) {
        msg(e.status === 409 ? '冲突：文档已被修改，请刷新后合并' : '保存失败：' + e.message);
        return false;
      }
    };
    _nodeTextEdit.save = saveNodeText;
    save.onclick = saveNodeText;
    syncNodeText();
  }
  body.querySelectorAll('[data-shot-save]').forEach(b => b.onclick = async () => {
    const fields = {};
    body.querySelectorAll('[data-shot="' + b.dataset.shotSave + '"]').forEach(i => {
      fields[{ duration: '时长', move: '运镜', start: '起点', action: '动作', end: '终点', dialogue: '台词', reference: '输入参考图' }[i.dataset.field]] = i.value;
    });
    const board = d.texts.find(t => t.name === '分镜.md');
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/shot', { method: 'PUT',
        body: JSON.stringify({ shot: b.dataset.shotSave, fields, expected_mtime: board ? board.mtime : null }) });
      if (board) board.mtime = r.mtime; msg('分镜已同步回 分镜.md');
    } catch (e) { msg(e.status === 409 ? '冲突：分镜已被修改，请刷新' : '保存失败：' + e.message); }
  });
  const up = document.getElementById('naUpload');
  if (up) up.onclick = async () => {
    const file = document.getElementById('naFile').files[0];
    if (!file) { msg('先选图片文件'); return; }
    const fd = new FormData(); fd.append('file', file);
    const qs = new URLSearchParams({ category: document.getElementById('naCat').value,
      name: document.getElementById('naName').value, character: document.getElementById('naChar').value,
      look: document.getElementById('naLook').value, slot: document.getElementById('naSlot').value });
    const res = await fetch('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/upload?' + qs,
      { method: 'POST', body: fd });
    if (!res.ok) {
      let detail = '';
      try { detail = (await res.json()).detail || ''; } catch (e) { /* 非 JSON 错误体 */ }
      msg('上传失败：' + (detail || res.status)); return;
    }
    msg('已上传/替换设定图'); openNodeWorkbench();
  };
  const naBody = async (preview, confirm) => {
    let refPath = document.getElementById('naRef').value;
    const refFile = (document.getElementById('naRefFile') || {}).files;
    if (!preview && refFile && refFile[0]) {
      const fd = new FormData(); fd.append('file', refFile[0]);
      const qs = new URLSearchParams({ category: 'prop',
        name: '参考图_' + (document.getElementById('naName').value || '设定图') });
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
        '/nodes/asset/upload?' + qs, { method: 'POST', body: fd });
      if (!res.ok) throw new Error('参考图上传失败：' + res.status);
      refPath = (await res.json()).path;
    } else if (preview && refFile && refFile[0] && !refPath) {
      refPath = '输入/参考图/待上传.png';
    }
    const mode = refPath ? 'image_to_image' : document.getElementById('naMode').value;
    return { suite: document.getElementById('naSuite').value || null, kind: 'image',
      mode, prompt: document.getElementById('naPrompt').value,
      references: refPath ? [{ path: refPath, role: 'reference_image' }] : [],
      category: document.getElementById('naCat').value, name: document.getElementById('naName').value,
      character: document.getElementById('naChar').value, look: document.getElementById('naLook').value,
      slot: document.getElementById('naSlot').value,
      node_type: document.getElementById('naCat').value,
      params: { provider: document.getElementById('naProvider').value,
                model: document.getElementById('naModel').value || null,
                aspect_ratio: document.getElementById('naAspect').value || null },
      confirm, preview };
  };
  const naPreviewBtn = document.getElementById('naPreview');
  if (naPreviewBtn) naPreviewBtn.onclick = async () => {
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
        { method: 'POST', body: JSON.stringify(await naBody(true, false)) });
      msg('预览价：' + (r.suite === 'muse' ? 'Muse ¥0 建任务' :
        (r.provider || '') + ' ' + (r.model || '') + ' 预估 ¥' + (r.estimated_cost ?? 0)));
    } catch (e) { msg('预览失败：' + e.message); }
  };
  const gen = document.getElementById('naGen');
  if (gen) gen.onclick = async () => {
    const suite = document.getElementById('naSuite').value;
    const useMuse = suite === 'muse' || (!suite && d.suite === 'muse');
    if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
      message: '原配置 API 生成设定图，将调用付费生图模型。' }))) return;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
        { method: 'POST', body: JSON.stringify(await naBody(false, !useMuse)) });
      msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已生成并保存到项目');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('生成失败：' + e.message); }
  };
  const prov = document.getElementById('naProvider'), modelSel = document.getElementById('naModel');
  if (prov && modelSel) {
    const fillModels = () => {
      const models = (((d.capabilities || {}).image || {})[prov.value] || {}).models || [];
      modelSel.innerHTML = models.map(m => '<option value="' + esc(m) + '">' + esc(m) + '</option>').join('');
    };
    prov.onchange = fillModels; fillModels();
  }
  const nvBody = preview => ({ suite: document.getElementById('nvSuite').value || null,
    kind: 'video', mode: document.getElementById('nvMode').value,
    prompt: document.getElementById('nvPrompt').value,
    node_type: 'shot', node_id: document.getElementById('nvShot').value,
    params: { provider: document.getElementById('nvProvider').value,
      duration: Number(document.getElementById('nvDuration').value || 5),
      ratio: document.getElementById('nvAspect').value || undefined,
      resolution: document.getElementById('nvRes').value,
      first_frame: document.getElementById('nvFirst').value || undefined,
      last_frame: document.getElementById('nvLast').value || undefined,
      dialogue_voice: document.getElementById('nvDialogue').checked,
      chain_prev: document.getElementById('nvChain').value },
    references: [...document.querySelectorAll('.nvRef:checked')].map(c => ({ path: c.value, role: c.dataset.role })),
    confirm: !preview, preview });
  const nvP = document.getElementById('nvPreview');
  if (nvP) nvP.onclick = async () => {
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
        { method: 'POST', body: JSON.stringify(nvBody(true)) });
      msg('Preview：' + (r.provider || r.suite) + ' ' + (r.mode || '') + ' 预估 ¥' + (r.estimated_cost ?? 0));
    } catch (e) { msg('Preview 失败：' + e.message); }
  };
  const nvG = document.getElementById('nvGen');
  if (nvG) nvG.onclick = async () => {
    const suite = document.getElementById('nvSuite').value;
    const useMuse = suite === 'muse' || (!suite && d.suite === 'muse');
    if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
      message: '原配置 API 生成视频，将调用付费视频模型（先点 Preview 可估价）。' }))) return;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
        { method: 'POST', body: JSON.stringify(nvBody(false)) });
      msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已提交生成');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('生成失败：' + e.message); }
  };
  const nauG = document.getElementById('nauGen');
  if (nauG) nauG.onclick = async () => {
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate', { method: 'POST',
        body: JSON.stringify({ suite: document.getElementById('nauSuite').value || null, kind: 'voice',
          mode: 'tts', prompt: document.getElementById('nauText').value, node_type: 'audio',
          node_id: document.getElementById('nauShot').value,
          params: { provider: document.getElementById('nauProvider').value },
          confirm: document.getElementById('nauConfirm').checked }) });
      msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '配音已生成');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('配音失败：' + e.message); }
  };
  // 第三期视频工作树绑定
  const segApi = (path, opts) => api('/api/projects/' + encodeURIComponent(PID) + '/video-tree' + path, opts);
  body.querySelectorAll('[data-ep-suite]').forEach(b => b.onclick = async () => {
    const [ep, suite] = b.dataset.epSuite.split('|');
    b.disabled = true;
    try {
      await segApi('/episode-suite?ep=' + encodeURIComponent(ep) + '&suite=' + suite, { method: 'PUT' });
      notify(ep + ' 剧集级生成套已切到' + (suite === 'muse' ? ' Muse' : '原配置'));
      openNodeWorkbench();
    } catch (e) { b.disabled = false; msg('剧集级生成套切换失败：' + e.message); }
  });
  body.querySelectorAll('[data-seg-select]').forEach(b => b.onclick = async () => {
    const [ep, seg, v] = b.dataset.segSelect.split('|');
    await segApi('/select?ep=' + ep + '&seg=' + seg + '&version=' + v, { method: 'POST' }); openNodeWorkbench();
  });
  body.querySelectorAll('[data-seg-play]').forEach(b => b.onclick = () => {
    document.getElementById('segPlayer').innerHTML =
      '<video controls autoplay style="width:100%;max-height:420px;border-radius:12px" src="/api/projects/' +
      encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(b.dataset.segPlay) + '"></video>';
  });
  body.querySelectorAll('[data-ep-play]').forEach(b => b.onclick = () => {
    const ep = (NODE.tree.episodes || []).find(e => e.episode === b.dataset.epPlay);
    if (!ep || !ep.playable.length) { msg('本集还没有选定版本可串看'); return; }
    let i = 0;
    const box = document.getElementById('segPlayer');
    const playNext = () => {
      if (i >= ep.playable.length) { box.innerHTML = '<p style="color:var(--txt2)">串看结束</p>'; return; }
      box.innerHTML = '<video controls autoplay style="width:100%;max-height:420px;border-radius:12px" src="/api/projects/' +
        encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(ep.playable[i]) + '"></video>' +
        '<p style="font-size:12px;color:var(--txt2)">串看 ' + (i + 1) + '/' + ep.playable.length + '</p>';
      box.querySelector('video').onended = () => { i++; playNext(); };
    };
    playNext();
  });
  body.querySelectorAll('[data-ep-export]').forEach(b => b.onclick = async () => {
    try {
      const r = await segApi('/export-muse?ep=' + b.dataset.epExport, { method: 'POST' });
      msg('已导出 ' + r.created.length + ' 个 Muse 任务，分 ' + r.batches.length + ' 批（链串行）');
      setTimeout(openNodeWorkbench, 800);
    } catch (e) { msg('导出失败：' + e.message); }
  });
  body.querySelectorAll('[data-ep-newseg]').forEach(b => b.onclick = async () => {
    const ep = b.dataset.epNewseg;
    try {
      await segApi('/segments', { method: 'POST', body: JSON.stringify({
        ep, seg: document.getElementById('newSeg-' + ep).value.trim(),
        insert: document.getElementById('newSegInsert-' + ep).checked }) });
      openNodeWorkbench();
    } catch (e) { msg('新建段失败：' + e.message); }
  });
  body.querySelectorAll('[data-seg-import]').forEach(inp => inp.onchange = async () => {
    const [ep, seg] = inp.dataset.segImport.split('|');
    const fd = new FormData(); fd.append('file', inp.files[0]);
    const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
      '/video-tree/import?ep=' + ep + '&seg=' + seg, { method: 'POST', body: fd });
    if (!res.ok) { msg('导入失败：' + res.status); return; }
    openNodeWorkbench();
  });
  body.querySelectorAll('[data-seg-dialogue]').forEach(b => b.onclick = () => {
    NODE.seg = NODE.seg === b.dataset.segDialogue ? null : b.dataset.segDialogue;
    renderNodeWorkbench();
  });
  body.querySelectorAll('[data-dl-save]').forEach(b => b.onclick = async () => {
    const [ep, seg] = b.dataset.dlSave.split('|');
    const rows = {};
    body.querySelectorAll('[data-dl]').forEach(i => {
      rows[i.dataset.dl] = rows[i.dataset.dl] || {};
      rows[i.dataset.dl][i.dataset.dk] = i.type === 'checkbox' ? i.checked : i.value;
    });
    const lines = Object.values(rows).filter(l => (l.text || '').trim())
      .map(l => ({ ...l, start: parseFloat(l.start) || 0, end: parseFloat(l.end) || 0 }));
    try {
      const r = await segApi('/dialogue', { method: 'PUT', body: JSON.stringify({ ep, seg, lines }) });
      msg(r.overflow ? '已保存，但台词总时长超段时长' : '台词轨已保存');
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('保存失败：' + e.message); }
  });
  body.querySelectorAll('[data-dl-dub]').forEach(b => b.onclick = async () => {
    const [ep, seg] = b.dataset.dlDub.split('|');
    try {
      const r = await segApi('/dubbing?ep=' + ep + '&seg=' + seg, { method: 'POST' });
      msg('已导出 ' + r.tasks.length + ' 句配音任务到 Muse 队列');
    } catch (e) { msg('导出失败：' + e.message); }
  });
  body.querySelectorAll('[data-seg-kf]').forEach(b => b.onclick = async () => {
    const [ep, seg, action] = b.dataset.segKf.split('|');
    try {
      await segApi('/keyframe?ep=' + ep + '&seg=' + seg + '&action=' + action + '&suite=muse', { method: 'POST' });
      msg({ generate: '关键帧任务已建（Muse），回写后点②确认', confirm: '关键帧已确认，可点③生成视频',
            video: '视频任务已建（Muse，关键帧为首帧）' }[action]);
      setTimeout(openNodeWorkbench, 600);
    } catch (e) { msg('关键帧流程失败：' + e.message); }
  });
  body.querySelectorAll('[data-seg-compare]').forEach(b => b.onclick = () => {
    NODE.compare = [...new Set([...NODE.compare, b.dataset.segCompare])].slice(-2);
    document.getElementById('segPlayer').innerHTML =
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px">' +
      NODE.compare.map(path => '<div><video controls style="width:100%;border-radius:12px" src="/api/projects/' +
        encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(path) + '"></video>' +
        '<p style="font-size:12px;color:var(--txt2)">' + esc(path) + '</p></div>').join('') + '</div>' +
      (NODE.compare.length < 2 ? '<p style="font-size:12px;color:var(--txt2)">再点另一个版本的「对比」并排播放</p>' : '');
  });
  const trashDel = async payload => {
    await api('/api/projects/' + encodeURIComponent(PID) + '/trash/delete',
      { method: 'POST', body: JSON.stringify(payload) });
    openNodeWorkbench();
  };
  body.querySelectorAll('[data-asset-del]').forEach(b => b.onclick = () =>
    trashDel({ kind: 'asset', ref: b.dataset.assetDel }).catch(e => msg('删除失败：' + e.message)));
  body.querySelectorAll('[data-seg-vdel]').forEach(b => b.onclick = () => {
    const [ep, seg, v] = b.dataset.segVdel.split('|');
    trashDel({ kind: 'video_version', ep, seg, version: parseInt(v) }).catch(e => msg('删除失败：' + e.message));
  });
  body.querySelectorAll('[data-seg-del]').forEach(b => b.onclick = () => {
    const [ep, seg] = b.dataset.segDel.split('|');
    trashDel({ kind: 'segment', ep, seg }).catch(e => msg('删除失败：' + e.message));
  });
  body.querySelectorAll('[data-trash-restore]').forEach(b => b.onclick = async () => {
    await api('/api/projects/' + encodeURIComponent(PID) + '/trash/' +
      encodeURIComponent(b.dataset.trashRestore) + '/restore', { method: 'POST' });
    openNodeWorkbench();
  });
  const nodeMatUp = body.querySelector('#nodeMatUpload');
  if (nodeMatUp) nodeMatUp.onclick = () => uploadMaterialsBatch(
    t => { const el = body.querySelector('#nodeMatUpStatus');
      if (el) el.textContent = t; },
    async () => { await openNodeWorkbench(); });
  body.querySelectorAll('[data-mat-ref]').forEach(b => b.onclick = () =>
    openMaterialReference(b.dataset.matRef, async r => {
      NODE.view = r.category === 'character' ? 'characters' : 'assets';
      if (r.category !== 'character') NODE.cat = r.category;
      await openNodeWorkbench();
      msg('✅ 已引用登记为 ' + r.ref + '「' + r.name + '」' + (r.locked ? '（已锁定）' : '') +
        '，已跳转到' + (r.category === 'character' ? '人物保存区' : '图片创作') + '查看');
    }));
  body.querySelectorAll('[data-task-doc]').forEach(b => b.onclick = async () => {
    const pre = b.parentElement.querySelector('[data-task-doc-body]');
    if (!pre) return;
    if (pre.style.display !== 'none') { pre.style.display = 'none'; return; }
    pre.style.display = 'block'; pre.textContent = '加载中…';
    try {
      const r = await fetch('/api/projects/' + encodeURIComponent(PID) +
        '/nodes/asset/file?path=' + encodeURIComponent(b.dataset.taskDoc));
      pre.textContent = r.ok ? (await r.text()).slice(0, 3000) : '文档读取失败（' + r.status + '）';
    } catch (e) { pre.textContent = '文档读取失败：' + e.message; }
  });
  body.querySelectorAll('[data-task-act]').forEach(b => b.onclick = async () => {
    const label = b.textContent;
    let regenQs = '';
    if (b.dataset.taskAct === 'confirm') {
      const all = NODE.queueTasks || (NODE.data && NODE.data.muse_tasks) || [];
      const t = all.find(x => String(x.task_id) === String(b.dataset.task));
      const stage = t && t.kind === 'text' && ((t.params || {}).stage || t.stage);
      if (stage) {
        const regen = await askRegenDownstream(stage);
        if (regen === null) return;
        regenQs = '&regen_downstream=' + regen;
      }
    }
    b.disabled = true; b.textContent = '处理中…';
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/muse-tasks/' +
        encodeURIComponent(b.dataset.task) + '/' + b.dataset.taskAct +
        '?ep=' + encodeURIComponent(b.dataset.taskEp || (META && META.episode) || 'EP001') + regenQs,
        { method: 'POST' });
      if (b.dataset.taskAct === 'claim') notify('已手动认领：到旁聊让 Muse 生成并回写，页面不会自己生成');
      if (b.dataset.taskAct === 'confirm') notify(r && r.next_task
        ? '已确认；已自动建下一阶段任务：' + (r.next_task.stage_label || r.next_task.stage || '') +
          '（' + r.next_task.task_id + '），巡检会自动生成回写'
        : (r && r.downstream_stale && r.downstream_stale.length
          ? '已确认；下游「' + r.downstream_stale.map(d => d.stage_label).join('、') +
            '」已标记过期需重生（未自动重生）'
          : '已确认选定'));
      /* 局部更新该任务状态，不整表重渲染：合并接口返回的任务，
         队列视图只 patch 变化卡片；视频页只替换这一张卡。 */
      const updated = (r && r.task_id) ? r : null;
      const mergeInto = arr => {
        if (!Array.isArray(arr) || !updated) return;
        const i = arr.findIndex(t => String(t.task_id) === String(updated.task_id));
        if (i >= 0) arr[i] = Object.assign({}, arr[i], updated);
      };
      mergeInto(NODE.queueTasks);
      if (NODE.data) mergeInto(NODE.data.muse_tasks);
      if (NODE.queueTasks) NODE.queueSig = museQueueSig(NODE.queueTasks);
      if (!patchMuseQueue() && updated) {
        const card = body.querySelector('[data-task-card="' + CSS.escape(String(updated.task_id)) + '"]');
        if (card) { card.replaceWith(museTaskCardEl(
          (NODE.data.muse_tasks || []).find(t => String(t.task_id) === String(updated.task_id)) || updated));
          bindNodeView(); }
      }
    } catch (e) {
      b.disabled = false; b.textContent = label;
      msg('队列动作失败：' + e.message);
    }
  });
}
