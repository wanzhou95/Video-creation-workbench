/* muse-queue：Muse队列视图/轮询+Muse自动运行页+节点入口外壳（架构拆分3f第一刀自adapter-parse-load.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；NODE状态与标签仍在adapter-parse-load.js残余enhanceHome内声明（每次进入重置语义不变），由残余导出window供本段裸名引用；bindNodeView/openNodeWorkbench同理由残余导出。ensureNodePage立即执行调用点仍在残余enhanceHome内，时机不变。 */
/* Muse 队列单项：队列视图与视频页共用。自动运行开时不给手动认领，避免和巡检抢任务。 */
function museTaskHtml(t) {
  const kind = MUSE_KIND_LABEL[t.kind] || t.kind || '任务';
  const stage = t.kind === 'text' && t.stage_label ? '·' + t.stage_label : '';
  const node = t.node || {};
  const where = [t.episode || '', node.label && node.label !== t.stage_label ? node.label : '', node.id || '']
    .filter(Boolean).join(' · ');
  const created = String(t.created_at || '').replace('T', ' ').slice(0, 19);
  const claim = !t.claimable ? '' : NODE.museAuto
    ? '<button class="btn btn-ghost btn-sm" disabled title="自动运行已开启，巡检约每1分钟自动认领，无需手动点">自动巡检认领中</button>'
    : '<button class="btn btn-ghost btn-sm" data-task-act="claim" data-task="' + esc(t.task_id) +
      '" data-task-ep="' + esc(t.episode || '') + '" title="手动认领后到旁聊生成：认领只是标记由你接手，页面不会自己生成">认领</button>';
  const act = (action, label, cls) => '<button class="btn ' + (cls || 'btn-ghost') + ' btn-sm" data-task-act="' +
    action + '" data-task="' + esc(t.task_id) + '" data-task-ep="' + esc(t.episode || '') + '">' + label + '</button>';
  /* 队列预览：回写后图片缩略图（点开大图）/视频播放器/配音播放器/文本摘要入口；未回写占位。 */
  const pv = t.preview || {}; const pvPath = pv.path || (t.target || {}).path || '';
  const fileUrl = '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(pvPath);
  let preview = '';
  if (pv.exists && t.kind === 'image') {
    preview = '<div style="margin-top:8px"><a href="' + fileUrl + '" target="_blank" title="点击看大图">' +
      '<img src="' + fileUrl + '" title="点击打开原图大图" style="max-width:520px;width:100%;max-height:420px;object-fit:contain;border-radius:8px;display:block;background:#111;cursor:zoom-in" onerror="this.parentNode.style.display=\'none\'"></a>' +
      '<a href="' + fileUrl + '&download=1" style="font-size:12px">⬇ 下载原图</a></div>';
  } else if (pv.exists && t.kind === 'video') {
    preview = '<div style="margin-top:8px"><video controls preload="metadata" src="' + fileUrl +
      '" style="max-width:420px;width:100%;max-height:360px;object-fit:contain;border-radius:8px;background:#111;display:block"></video>' +
      '<a href="' + fileUrl + '" target="_blank" style="font-size:12px">↗ 打开视频</a> ' +
      '<a href="' + fileUrl + '&download=1" style="font-size:12px">⬇ 下载视频</a></div>';
  } else if (pv.exists && t.kind === 'voice') {
    preview = '<div style="margin-top:8px"><audio controls preload="none" src="' + fileUrl + '"></audio></div>';
  } else if (pv.exists && t.kind === 'text') {
    preview = '<div style="margin-top:8px"><button class="btn btn-ghost btn-sm" data-task-doc="' + esc(pvPath) +
      '">📄 查看文档摘要</button><pre data-task-doc-body style="display:none;white-space:pre-wrap;max-height:240px;overflow:auto;' +
      'background:rgba(127,127,127,.08);border-radius:8px;padding:8px;font-size:12px"></pre></div>';
  } else if (['pending', 'claimed', 'generating'].includes(t.status)) {
    preview = '<div style="margin-top:8px;color:var(--txt2);font-size:12px;border:1px dashed var(--line);' +
      'border-radius:8px;padding:10px">⏳ ' + (t.status === 'pending' ? '待认领' : '生成中') +
      '，生成回写后这里会显示' + (t.kind === 'image' ? '图片预览' : t.kind === 'video' ? '视频预览' : t.kind === 'text' ? '文档摘要' : '预览') + '，看清再确认。</div>';
  }
  /* 所用参考图：视频任务显示 references 第一张图（首帧优先）缩略图供核对；无图明确警告纯文生。 */
  const refImgs = (Array.isArray(t.references) ? t.references : [])
    .filter(r => r && r.path && /\.(png|jpe?g|webp)$/i.test(r.path));
  const refFirst = refImgs.find(r => r.role === 'first_frame') || refImgs[0];
  const ffSource = { tail_frame: '尾帧接力（上一段选定版尾帧）', tail_frame_pending: '尾帧接力·等待上一段选定版尾帧',
    scene_registry: '场景登记图', none: '无（未涉及登记场景且非连贯）',
    manual_first_frame: '指定首帧图' }[t.first_frame_source] || '';
  let refHtml = '';
  if (t.kind === 'video' && ffSource) {
    refHtml += '<div style="margin-top:8px;font-size:12px;color:var(--txt2)">首帧来源：' + esc(ffSource) + '</div>';
  }
  if (t.kind === 'video' && refFirst) {
    const refUrl = '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
      encodeURIComponent(refFirst.path);
    const roleLabel = { first_frame: (refFirst.source === 'tail_frame' ? '尾帧首帧' : '首帧'), scene_reference: '场景参考', scene: '场景参考',
      scene_photo: '场景参考', character: '人物参考', prop: '道具参考', product: '商品参考',
      style_reference: '画风参考', reference_image: '参考图' }[refFirst.role] || refFirst.role || '参考图';
    const refLabel = [refFirst.ref || '', refFirst.name || '', roleLabel].filter(Boolean).join(' · ');
    const fitLabel = { outpaint: '首帧处理：扩图补边到项目画幅后再生成（巡检两步）',
      outpaint_cached: '首帧处理：已扩图补边（复用扩图首帧）',
      pad_blur: '首帧处理：模糊填充到项目画幅', crop: '首帧处理：裁切到项目画幅' }[refFirst.aspect_fit] || '';
    refHtml = '<div style="margin-top:8px"><div style="font-size:12px;color:var(--txt2)">所用参考图：' +
      esc(refLabel) + (refImgs.length > 1 ? '（共 ' + refImgs.length + ' 张参考图）' : '') + '</div>' +
      (fitLabel ? '<div style="font-size:12px;color:var(--txt2)">' + esc(fitLabel) +
        (refFirst.outpaint_target ? ' → ' + esc(refFirst.outpaint_target) : '') + '</div>' : '') +
      '<a href="' + refUrl + '" target="_blank" title="点击打开参考图原图">' +
      '<img src="' + refUrl + '" title="点击打开参考图原图" style="max-width:260px;width:100%;max-height:200px;' +
      'object-fit:contain;border-radius:8px;display:block;background:#111;cursor:zoom-in;margin-top:4px" ' +
      'onerror="this.parentNode.style.display=\'none\'"></a>' +
      '<div style="font-size:12px;color:var(--txt2)">' + esc(refFirst.path) + '</div></div>';
  } else if (t.kind === 'video' && t.chain_prev) {
    refHtml += '<div style="margin-top:8px;font-size:12px;color:var(--txt2)">⛓ 尾帧接力：等待 ' +
      esc(t.chain_prev) + ' 选定版尾帧为首帧（场景登记图不冒充首帧）</div>';
  } else if (t.kind === 'video' && !ffSource) {
    refHtml = '<div style="margin-top:8px;font-size:12px;color:#e5484d">⚠ 无参考图（纯文生）</div>';
  }
  const instr = String((t.params || {}).user_instruction || '').trim();
  const instrHtml = instr
    ? '<div style="margin-top:8px;font-size:12.5px;color:#c4b5fd;background:rgba(139,92,246,.10);' +
      'border:1px solid rgba(139,92,246,.35);border-radius:8px;padding:7px 9px">✏️ 修改意见（最高优先级）：' +
      esc(instr) + '</div>' : '';
  return '<div data-task-card="' + esc(t.task_id) + '" style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;font-size:13px">' +
    '<b>' + esc(kind + stage) + '</b> · <b>' + esc(MUSE_STATUS_LABEL[t.status] || t.status) + '</b>' +
    (where ? ' · ' + esc(where) : '') +
    (t.blocked_by && !t.claimable && t.status === 'pending' ? ' · ⛓ 等待 ' + esc(t.blocked_by) : '') +
    (t.stale ? ' · ⚠ 首帧已过期' : '') + (t.dialogue_voice === false ? ' · 无台词声音' : '') +
    '<br><span style="color:var(--txt2)">' + esc(t.task_id) + ' → ' + esc((t.target || {}).path || '') +
    (created ? ' · 创建 ' + esc(created) : '') + '</span>' +
    '<span style="margin-left:8px;display:inline-flex;gap:4px;flex-wrap:wrap">' + claim +
    (['awaiting_confirm', 'written_back'].includes(t.status) &&
      !(t.mode === 'scene_autofill' || (t.params || {}).scene_autofill ||
        t.mode === 'style_detect' || (t.params || {}).style_detect)
      ? act('confirm', '确认选定', 'btn-primary') : '') +
    (['claimed', 'generating'].includes(t.status) ? act('release', '释放') : '') +
    (['failed', 'cancelled'].includes(t.status) ? act('retry', '重试') : '') +
    (t.status !== 'done' && t.status !== 'cancelled' ? act('cancel', '取消') : '') +
    '</span>' + instrHtml + refHtml + preview + '</div>';
}

/* 队列局部更新：签名不变不重绘；有变化只 patch 变化的卡片，
   未变化卡片的 DOM（视频/图片/已展开文档摘要）原地保留，不闪不跳。 */
function museTaskSig(t) {
  return JSON.stringify([NODE.museAuto, t.task_id, t.kind, t.status, t.claimable, t.stale,
    t.blocked_by, t.chain_prev, t.first_frame_source, !!(t.preview && t.preview.exists),
    (t.preview || {}).path || (t.target || {}).path || '',
    String((t.params || {}).user_instruction || ''),
    (t.references || []).map(r => [(r.path || ''), (r.role || ''), (r.ref || ''), (r.name || ''),
      (r.aspect_fit || ''), (r.outpaint_target || '')].join(':')).join(',')]);
}
function museQueueSig(tasks) {
  return JSON.stringify([NODE.museAuto, (tasks || []).map(museTaskSig)]);
}
function museQueueSorted(tasks) {
  return (tasks || []).slice().sort((a, b) =>
    String(b.created_at || '').localeCompare(String(a.created_at || '')) ||
    String(b.task_id).localeCompare(String(a.task_id)));
}
function museQueueFiltered(tasks) {
  const inStatus = t => NODE.qStatus === 'all' || t.status === NODE.qStatus ||
    (NODE.qStatus === 'active' && ['claimed', 'generating'].includes(t.status)) ||
    (NODE.qStatus === 'confirm' && ['written_back', 'awaiting_confirm'].includes(t.status));
  return museQueueSorted(tasks).filter(t =>
    (NODE.qKind === 'all' || t.kind === NODE.qKind) && inStatus(t));
}
function museTaskCardEl(t) {
  const wrap = document.createElement('div');
  wrap.innerHTML = museTaskHtml(t);
  return wrap.firstElementChild;
}
function patchMuseQueue() {
  const listEl = document.getElementById('museQueueList');
  if (!listEl || NODE.view !== 'queue') return false;
  const scrollY = window.scrollY;
  const tasks = NODE.queueTasks || (NODE.data && NODE.data.muse_tasks) || [];
  const list = museQueueFiltered(tasks);
  /* 类型计数就地更新，不重绘筛选区 */
  document.querySelectorAll('[data-qkind]').forEach(b => {
    const label = { all: '全部', text: '文本', image: '图片', video: '视频', voice: '配音' }[b.dataset.qkind];
    if (label) b.textContent = label + '（' +
      (b.dataset.qkind === 'all' ? tasks.length : tasks.filter(t => t.kind === b.dataset.qkind).length) + '）';
  });
  const existing = {};
  listEl.querySelectorAll('[data-task-card]').forEach(el => { existing[el.dataset.taskCard] = el; });
  const wanted = new Set(list.map(t => String(t.task_id)));
  Object.keys(existing).forEach(id => {
    if (!wanted.has(id)) { existing[id].remove(); delete NODE.queueCardSig[id]; }
  });
  list.forEach((t, i) => {
    const id = String(t.task_id), sig = museTaskSig(t);
    let card = existing[id];
    if (!card || NODE.queueCardSig[id] !== sig) {
      const fresh = museTaskCardEl(t);
      if (card) {
        /* 变化卡片若文档摘要已展开，保留展开状态与已加载文本 */
        const oldPre = card.querySelector('[data-task-doc-body]');
        const newPre = fresh.querySelector('[data-task-doc-body]');
        if (oldPre && newPre && oldPre.style.display !== 'none') {
          newPre.style.display = 'block';
          newPre.textContent = oldPre.textContent;
          newPre.scrollTop = oldPre.scrollTop;
        }
        card.replaceWith(fresh);
      } else listEl.appendChild(fresh);
      card = fresh;
      NODE.queueCardSig[id] = sig;
    }
    const at = listEl.children[i];
    if (at !== card) listEl.insertBefore(card, at || null);
  });
  let empty = document.getElementById('museQueueEmpty');
  if (!list.length && !empty) {
    empty = document.createElement('p');
    empty.id = 'museQueueEmpty';
    empty.style.color = 'var(--txt2)';
    empty.textContent = '当前筛选下暂无 Muse 任务。切到「全部 / 全部状态」看完整队列。';
    listEl.appendChild(empty);
  } else if (list.length && empty) empty.remove();
  bindNodeView();
  if (window.scrollY !== scrollY) window.scrollTo(0, scrollY);
  return true;
}

/* Muse 队列独立视图：全部类型统一列，按类型/状态筛选。 */
function museQueueHtml() {
  /* 按创建时间稳定排序（新→旧）：确认只改状态，顺序不跳动 */
  const tasks = museQueueSorted(NODE.queueTasks || NODE.data.muse_tasks || []);
  const list = museQueueFiltered(tasks);
  NODE.queueCardSig = {};
  list.forEach(t => { NODE.queueCardSig[String(t.task_id)] = museTaskSig(t); });
  const kindBtn = ([v, label]) => '<button class="btn btn-sm ' + (NODE.qKind === v ? 'btn-primary' : 'btn-ghost') +
    '" data-qkind="' + v + '">' + label + '（' +
    (v === 'all' ? tasks.length : tasks.filter(t => t.kind === v).length) + '）</button>';
  const statusBtn = ([v, label]) => '<button class="btn btn-sm ' + (NODE.qStatus === v ? 'btn-primary' : 'btn-ghost') +
    '" data-qstatus="' + v + '">' + label + '</button>';
  return '<h3 style="margin:4px 0 6px">Muse 队列（全部任务）</h3>' +
    '<p style="color:var(--txt2);font-size:12px;line-height:1.7">文本、图片、视频、配音任务都在这里统一看，不再混在视频创作页。' +
    (NODE.museAuto
      ? '自动运行已开启：巡检约每 1 分钟自动认领待认领任务，所以这里不显示手动认领按钮。'
      : '自动运行未开启：「认领」是手动接手标记——点认领后到旁聊让 Muse 生成并回写，页面本身不会生成；不想手动就到左导航「Muse 自动运行」开启巡检。') +
    '本页每 5 秒自动刷新状态。</p>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">' +
    [['all', '全部'], ['text', '文本'], ['image', '图片'], ['video', '视频'], ['voice', '配音']].map(kindBtn).join('') + '</div>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px">' +
    [['all', '全部状态'], ['pending', '待认领'], ['active', '已认领生成中'], ['confirm', '待确认'],
     ['done', '已完成'], ['failed', '失败可重试'], ['cancelled', '已取消']].map(statusBtn).join('') +
    '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
    '<div id="museQueueList">' + (list.length ? list.map(museTaskHtml).join('')
      : '<p id="museQueueEmpty" style="color:var(--txt2)">当前筛选下暂无 Muse 任务。切到「全部 / 全部状态」看完整队列。</p>') + '</div>';
}

/* 队列轮询：只在队列视图且节点页可见时跑，离开即停；状态没变不重绘防闪烁。 */
function ensureMuseQueuePoll() {
  const on = NODE.view === 'queue';
  if (!on) { if (NODE.queueTimer) { clearInterval(NODE.queueTimer); NODE.queueTimer = null; } return; }
  const refresh = async () => {
    const page = document.getElementById('page-nodes');
    if (NODE.view !== 'queue' || !page || !page.classList.contains('active')) { ensureMuseQueuePoll(); return; }
    if (document.hidden || !NODE.data) return;
    try {
      const eps = (NODE.data.episodes && NODE.data.episodes.length) ? NODE.data.episodes : [NODE.data.episode];
      const [perEp, auto] = await Promise.all([
        Promise.all(eps.map(ep => api('/api/projects/' + encodeURIComponent(PID) +
          '/muse-tasks?ep=' + encodeURIComponent(ep)).catch(() => []))),
        api('/api/muse-auto').catch(() => null)]);
      const tasks = museQueueSorted(perEp.flat());
      if (auto) NODE.museAuto = !!auto.enabled;
      const sig = museQueueSig(tasks);
      NODE.queueTasks = tasks;
      if (sig === NODE.queueSig) return;  /* 无变化不重渲染 */
      NODE.queueSig = sig;
      /* 有变化也只 patch 变化卡片，保留滚动位置与展开状态 */
      if (!patchMuseQueue()) {
        const view = document.getElementById('nodeView');
        if (view && NODE.view === 'queue') { view.innerHTML = museQueueHtml(); bindNodeView(); }
      }
    } catch (e) { /* 轮询失败静默，下个周期重试 */ }
  };
  if (!NODE.queueTimer) { NODE.queueSig = ''; refresh(); NODE.queueTimer = setInterval(refresh, 5000); }
}

function ensureNodePage() {
  if (STUDIO_MODE || VIDEO_MODE) return;   // /short、/minsu、/video 不建节点工作台入口
  if (!document.getElementById('page-nodes')) {
    const sec = document.createElement('section');
    sec.className = 'page'; sec.id = 'page-nodes';
    sec.innerHTML = '<div id="nodesBody"></div>';
    document.getElementById('content').appendChild(sec);
  }
  if (!document.querySelector('.nav-item[data-nav="nodes"]')) {
    // 左导航顺序：民宿/漫剧/商品短剧/节点工作台/Muse自动运行
    const ref = document.querySelector('.nav-item[data-nav="product"]')
      || document.querySelector('.nav-item[data-nav="manju"]');
    const el = document.createElement('div');
    el.className = 'nav-item'; el.setAttribute('data-nav', 'nodes');
    el.innerHTML = '<span class="ico">🧩</span><span class="lbl">节点工作台</span><span class="badge new">2.0</span>';
    el.addEventListener('click', openNodeWorkbench);
    if (ref) ref.after(el);
  }
}

/* Muse 自动运行：左主导航同级入口 + 开关页（巡检约每1分钟读开关） */
function ensureMuseAutoPage() {
  if (STUDIO_MODE || VIDEO_MODE) return;   // /short、/minsu、/video 不建 Muse 自动运行入口（巡检开关回主页面改）
  ensureNodePage();
  if (!document.getElementById('page-muse-auto')) {
    const sec = document.createElement('section');
    sec.className = 'page'; sec.id = 'page-muse-auto';
    sec.innerHTML = '<div id="museAutoBody"></div>';
    document.getElementById('content').appendChild(sec);
  }
  if (!document.querySelector('.nav-item[data-nav="muse-auto"]')) {
    const ref = document.querySelector('.nav-item[data-nav="nodes"]');
    const el = document.createElement('div');
    el.className = 'nav-item'; el.setAttribute('data-nav', 'muse-auto');
    el.innerHTML = '<span class="ico">🤖</span><span class="lbl">Muse 自动运行</span>' +
      '<span class="badge" id="museAutoBadge">关</span>';
    el.addEventListener('click', openMuseAuto);
    if (ref) ref.after(el);
  }
  api('/api/muse-auto').then(d => {
    const b = document.getElementById('museAutoBadge');
    if (b) b.textContent = d.enabled ? '开' : '关';
  }).catch(() => {});
}

async function openMuseAuto() {
  if (STUDIO_MODE || VIDEO_MODE) { notify('本页只有单个工作室，Muse 自动运行请回主页面'); if (VIDEO_MODE) videoLanding(); else showPage('projects'); return; }
  if (NODE.queueTimer) { clearInterval(NODE.queueTimer); NODE.queueTimer = null; }
  ensureMuseAutoPage();
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-muse-auto'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.nav === 'muse-auto'));
  const body = document.getElementById('museAutoBody');
  body.innerHTML = '<p style="color:var(--txt2)">加载自动运行状态…</p>';
  try { renderMuseAuto(await api('/api/muse-auto')); }
  catch (e) { body.innerHTML = '<p>加载失败：' + esc(e.message) + '</p>'; }
}

function renderMuseAuto(d) {
  const body = document.getElementById('museAutoBody');
  const badge = document.getElementById('museAutoBadge');
  if (badge) badge.textContent = d.enabled ? '开' : '关';
  const stLabel = { written_back: '已回写待确认', awaiting_confirm: '待确认', done: '已确认完成' };
  const recent = (d.recent_completed || []).map(t =>
    '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;font-size:13px">' +
    esc(t.at || '') + ' · <b>' + esc(t.label) + '</b> · ' + esc(stLabel[t.status] || t.status) +
    '<br><span style="color:var(--txt2)">' + esc(t.project) + ' / ' + esc(t.episode) + ' · ' +
    esc(t.task_id) + ' → ' + esc(t.target) + '</span></div>').join('');
  body.innerHTML =
    '<h2 style="margin:8px 0">Muse 自动运行</h2>' +
    '<div style="border:1px solid var(--line);border-radius:14px;padding:18px;max-width:760px">' +
    '<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">' +
    '<button id="museAutoToggle" class="btn ' + (d.enabled ? 'btn-primary' : 'btn-ghost') + '"' +
    (d.can_edit ? '' : ' disabled title="只有管理员能修改"') + '>' +
    (d.enabled ? '● 已开启（点击关闭）' : '○ 已关闭（点击开启）') + '</button>' +
    '<span style="color:var(--txt2);font-size:13px">巡检间隔约 ' + esc(d.interval_minutes || 1) + ' 分钟</span>' +
    '<button class="btn btn-ghost btn-sm" id="museAutoRefresh">刷新状态</button></div>' +
    (d.can_edit ? '' : '<p style="color:var(--txt2);font-size:12px">当前账号只读，开关只能由管理员修改。</p>') +
    '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-top:16px;font-size:13px">' +
    '<div>待处理任务<br><b style="font-size:22px">' + esc(d.pending_count) + '</b></div>' +
    '<div>待确认回写<br><b style="font-size:22px">' + esc(d.awaiting_confirm_count) + '</b></div>' +
    '<div>上次巡检<br><b>' + esc(d.last_check || '尚未巡检') + '</b></div></div>' +
    '<p style="font-size:13px;color:var(--txt2)">上次巡检结果：' + esc(d.last_result || '—') + '</p>' +
    '<div style="border-top:1px solid var(--line);padding-top:12px;font-size:13px;line-height:1.8;color:var(--txt2)">' +
    '开启后，巡检约每 1 分钟检查一次队列，pending 任务会被自动认领、生成并回写；' +
    '回写后仍需你在页面点「确认」才算完成。关闭时巡检不处理任何任务。<br>' +
    '使用条件：电脑开机、MuseLink 在线（Tailscale 已连接）；视频任务一批最多 6 个，链内串行。</div></div>' +
    '<h3 style="margin:18px 0 10px">最近自动完成 / 已回写</h3>' +
    (recent || '<p style="color:var(--txt2)">暂无已回写任务。</p>');
  const tg = document.getElementById('museAutoToggle');
  if (tg && d.can_edit) tg.onclick = async () => {
    tg.disabled = true;
    try {
      const r = await api('/api/muse-auto', { method: 'PUT',
        body: JSON.stringify({ enabled: !d.enabled }) });
      notify(r.enabled ? 'Muse 自动运行已开启，约每1分钟巡检队列' : 'Muse 自动运行已关闭');
      renderMuseAuto(r);
    } catch (e) { notify('开关修改失败：' + e.message); tg.disabled = false; }
  };
  document.getElementById('museAutoRefresh').onclick = openMuseAuto;
}
