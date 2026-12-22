/* pd-segcards：⑤段卡渲染/选版/轮询/工具栏/批量下载（架构拆分3d自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；pdSyncDurations仍在adapter-init.js残余IIFE，由残余导出window供本段裸名调用。*/
/* ⑤段卡片紧凑网格（工作室⑤/节点③⑤共用）：68 段不再一字竖排整行高卡，
   宽屏多列、窄屏减列；顶部 sticky 工具条做状态统计/筛选/段号跳转。
   筛选与跳转纯前端显隐，不改数据；生成/选版/下载等接线不变。 */
let _segGridStyleDone = false;
const ensureSegGridStyle = () => {
  if (_segGridStyleDone) return;
  _segGridStyleDone = true;
  const st = document.createElement('style');
  st.textContent =
    '.seg-toolbar{position:sticky;top:8px;z-index:6;background:var(--panel,#141619);' +
    'border:1px solid var(--line);border-radius:12px;padding:8px 10px;margin:10px 0;' +
    'display:flex;flex-wrap:wrap;gap:8px;align-items:center;box-shadow:0 6px 18px rgba(0,0,0,.35)}' +
    '.seg-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px;align-items:start}' +
    '@media (max-width:640px){.seg-grid{grid-template-columns:1fr}}' +
    '.seg-card{border:1px solid var(--line);border-radius:12px;padding:10px;min-width:0;' +
    'display:flex;flex-direction:column;gap:6px;background:rgba(255,255,255,.015)}' +
    '.seg-card.seg-flash{outline:2px solid #7c8cff;outline-offset:2px}' +
    '.seg-card .seg-title{display:flex;gap:8px;align-items:baseline;min-width:0}' +
    '.seg-card .seg-title b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}' +
    '.seg-card .seg-meta{margin-left:auto;flex:none;color:var(--txt2);font-size:11.5px}' +
    '.seg-card .seg-actions{display:flex;flex-direction:column;gap:6px;margin-top:auto}' +
    '.seg-card .seg-act-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;min-width:0}' +
    '.seg-card .seg-act-main .btn{white-space:nowrap}' +
    '.seg-card .seg-act-main .seg-gen-btn{flex:1 1 auto}' +
    '.seg-card .seg-ver-chips{display:inline-flex;gap:6px;flex-wrap:wrap;align-items:center}' +
    '.seg-card .seg-ver-chip{padding:3px 9px;font-size:12px;line-height:1.5;border-radius:999px;white-space:nowrap}' +
    '.seg-card .seg-ver-chip.is-selected{border:1px solid #7ee2a0;color:#7ee2a0;background:rgba(126,226,160,.08)}' +
    '.seg-card .seg-ver-dl{font-size:12px;padding:3px 4px;white-space:nowrap}' +
    '.seg-card .seg-recover-btn{padding:3px 9px;font-size:12px;white-space:nowrap;opacity:.75}' +
    '.seg-card .seg-recover-btn.is-urgent{opacity:1;border-color:#e8c476;color:#e8c476}' +
    '.seg-card video{width:100%;height:120px;object-fit:contain;border-radius:8px;background:#000}' +
    '.seg-filter-on{border-color:#7c8cff!important;color:#aebaff!important}';
  document.head.appendChild(st);
};
const segJobUnknown = s => s.job && s.job.charge_state === 'unknown';
/* ⑤接口口径：商品默认 /product-drama?ep=EP001；漫剧⑤传
   scope._segApiOpts={base:'/manju',qs:'?episode=1'}，段卡/选版/
   恢复/解除/挂载/轮询/批量下载共用，商品行为零变化。 */
const segApiBase = scope => (scope && scope._segApiOpts && scope._segApiOpts.base) || '/product-drama';
const segApiQs = scope => (scope && scope._segApiOpts && scope._segApiOpts.qs) ||
  ('?ep=' + encodeURIComponent((scope && scope._segEp) || 'EP001'));
const segApiUrl = (scope, path) => '/api/projects/' + encodeURIComponent(PID) +
  segApiBase(scope) + path + segApiQs(scope);
/* 恢复下载只在真需要时出现，与后端 recover-provider 口径对齐：
   最新 job 已成功下载选定时不显示（点了也只会 400 或重复登记）；
   失败/取消/状态不明且有平台任务号、或更早失败任务留有
   recoverable_task_id 时才显示。无选定版时醒目（成片靠它找回），
   已有选定版时弱化为小按钮（找回的是额外一版）。 */
const segJobRecoverable = s => !!(s.job && !['queued', 'running'].includes(s.job.status) &&
  (s.job.provider_task_id || s.job.recoverable_task_id) &&
  s.job.charge_state !== 'refunded' &&
  (['error', 'cancelled'].includes(s.job.status) || segJobUnknown(s) ||
   s.job.recoverable_task_id));
const segRecoverUrgent = s => segJobRecoverable(s) &&
  (segJobUnknown(s) || !s.selected);
const segRecoverHtml = (s, extraCls, attr) => segJobRecoverable(s)
  ? '<button class="btn btn-ghost btn-sm seg-recover-btn' +
    (segRecoverUrgent(s) ? ' is-urgent' : '') + ' ' + extraCls + '" ' + attr +
    ' title="按平台任务号恢复下载：只查询已提交的平台任务，不重新提交、不扣费">' +
    (segRecoverUrgent(s) ? '↩ 恢复下载（不扣费）' : '恢复下载') + '</button>' : '';
const segResolveHtml = (s, extraCls, attr) =>
  (segJobUnknown(s) && !s.job.provider_task_id)
    ? '<button class="btn btn-ghost btn-sm seg-recover-btn is-urgent ' +
      extraCls + '" ' + attr +
      ' title="先去平台核对任务与积分，确认后再解除重提拦截">已核对，解除拦截</button>' : '';
const segJobActive = s => s.job && (['queued', 'running'].includes(s.job.status) || segJobUnknown(s));
const segElapsed = sec => {
  sec = Math.max(0, Number(sec) || 0);
  return sec >= 60 ? Math.floor(sec / 60) + '分' + (sec % 60) + '秒' : sec + '秒';
};
const segTags = s => [s.missing && s.missing.length ? 'missing' : '',
  segJobActive(s) ? 'running' : '',
  s.job && s.job.status === 'error' ? 'failed' : '',
  s.versions && s.versions.length ? 'generated' : 'ungenerated',
  s.selected ? 'selected' : ''].filter(Boolean).join(' ');
const segDurationText = s => {
  const p = s.price || {};
  const base = s.duration + 's';
  const mm = s.duration_mismatch;
  const mmTxt = mm ? (mm.blocking
    ? '⛔ 段头' + mm.header_seconds + 's/分镜' + mm.shot_seconds +
      's 不一致（生成拦截，先同步段头）· '
    : '⚠ 段头' + mm.header_seconds + 's/分镜' + mm.shot_seconds +
      's 未填满 · ') : '';
  return mmTxt +
    (p.duration_note ? base + '（平台生成约' + p.platform_seconds + 's）' : base) +
    ' · ¥' + p.cost;
};
const segStatusText = s => {
  const j = s.job;
  if (j && j.charge_state === 'unknown')
    return j.provider_task_id
      ? '⚠ 已扣费状态不明：平台任务 ' + j.provider_task_id +
        ' 查询暂时不可用，任务可能仍在生成或已完成。不要重新生成（二次扣费），' +
        '稍后点「恢复下载」再查（查询不计费）'
      : '⚠ 已扣费状态不明：上次提交后服务重启，平台任务 id 未保存，' +
        '可能已扣费/已生成。不要直接重新生成（二次扣费），先去平台核对任务与余额，' +
        '确认后再点「已核对，解除拦截」';
  if (j && ['queued', 'running'].includes(j.status)) {
    const phase = j.status === 'queued' ? '排队中（未提交未扣费，等待提交）'
      : (j.phase === 'recovering' || j.charge_state === 'recovering'
        ? '恢复轮询中（已扣费，重启后只查平台任务不重提）'
        : (j.phase === 'polling' ? '已扣费生成中' : '提交中'));
    return '⏳ ' + phase + ' · ' + (j.model || '') + ' · ' +
      (j.resolution || '') +
      (j.status === 'queued' ? '' : ' · 已用时 ' + segElapsed(j.elapsed_seconds)) +
      (j.cost_points ? ' · 已扣 ' + j.cost_points + ' 积分' : '') +
      (j.provider_task_id ? ' · 平台任务 ' + j.provider_task_id : '') +
      (j.provider_status ? ' · 平台状态 ' + j.provider_status : '') +
      ' · 不要重复点生成';
  }
  if (j && j.status === 'error') {
    const refund = j.charge_state === 'refunded' ? ' · 失败已退款'
      : (j.charge_state === 'refund_pending' ? ' · 失败待退款确认（平台自动退，留意余额）' : '');
    return '❌ 生成失败：' + String(j.error || '未知错误').slice(0, 160) +
      refund + (segJobRecoverable(s)
        ? ' · 已扣费任务可点「恢复下载」找回（不扣费），不要直接重新生成'
        : ' · 可重新生成');
  }
  if (j && j.status === 'cancelled')
    return '已取消/未提交：' + String(j.error ? j.error : '').slice(0, 120);
  const selVer = (s.versions || []).find(v => v.version === s.selected);
  return (s.selected ? '已选定 v' + s.selected
    : (s.versions && s.versions.length ? '已生成 ' + s.versions.length + ' 版 · 未选定' : '未生成')) +
    (selVer && selVer.actual_seconds ? ' · 成片实际 ' + selVer.actual_seconds + 's' : '') +
    (s.muse_task ? ' · Muse任务 ' + s.muse_task.status : '');
};
/* 版本 chip：已选定是状态不是按钮（单版时不再做成大号可点按钮误导），
   其他版本小 chip 点选；节点页保留未选定版的小下载链接。 */
const segChipsHtml = (s, isNode, ep) => (s.versions || []).map(v => {
  if (v.version === s.selected)
    return '<span class="seg-ver-chip is-selected" data-seg-ver-chip="' +
      v.version + '" title="当前选定版，拼接/批量下载用这一版">✓ 已选定 v' +
      v.version + '</span>';
  const btn = isNode
    ? '<button class="btn btn-ghost btn-sm seg-ver-chip" data-node-seg-sel="' +
      s.index + '|' + v.version + '" title="选定 v' + v.version +
      ' 为本段成片">选 v' + v.version + '</button>'
    : '<button class="btn btn-ghost btn-sm seg-ver-chip pdSelVer" data-seg="' +
      s.index + '" data-ver="' + v.version + '" title="选定 v' + v.version +
      ' 为本段成片">选 v' + v.version + '</button>';
  const dl = isNode
    ? '<a class="btn btn-ghost btn-sm seg-ver-dl" href="/api/projects/' +
      encodeURIComponent(PID) + '/nodes/asset/file?path=' +
      encodeURIComponent(v.path) + '&download=1&dl_name=' +
      encodeURIComponent(v.download_name || ((ep || 'EP001') + '_段' +
        String(s.index).padStart(3, '0') + '_v' + v.version)) +
      '" download title="下载 v' + v.version + '（未选定版）">⬇</a>' : '';
  return btn + dl;
}).join('');
const segDlHref = (sel, s, ep) => '/api/projects/' + encodeURIComponent(PID) +
  '/nodes/asset/file?path=' + encodeURIComponent(sel.path) +
  '&download=1&dl_name=' + encodeURIComponent(sel.download_name ||
    ((ep || 'EP001') + '_段' + String(s.index).padStart(3, '0') +
     '_v' + sel.version));
/* 单卡增量同步：状态文字/标签/版本 chip/视频/下载/恢复与解除按钮/
   生成按钮只更新这一张卡，不整页重渲染，滚动/筛选/播放不重置。 */
const segSyncCard = (scope, s) => {
  if (!scope || !s) return;
  const card = scope.querySelector(
    '[data-seg-card][data-seg-index="' + s.index + '"]');
  if (!card) return;
  card.dataset.segTags = segTags(s);
  const statusEl = card.querySelector('[data-seg-status]');
  if (statusEl) statusEl.textContent = segStatusText(s);
  const genBtn = card.querySelector('.pdGenSeg, [data-node-seg-gen]');
  if (genBtn) {
    genBtn.disabled = !!segJobActive(s);
    genBtn.textContent = segJobUnknown(s) ? '⚠ 状态不明'
      : (segJobActive(s) ? '⏳ 生成中…'
        : ((s.versions || []).length ? '重新生成本段' : '生成本段'));
  }
  const ep = scope._segEp || 'EP001';
  const sel = (s.versions || []).find(v => v.version === s.selected);
  let video = card.querySelector('video');
  if (sel) {
    const src = '/api/projects/' + encodeURIComponent(PID) +
      '/nodes/asset/file?path=' + encodeURIComponent(sel.path);
    if (!video) {
      video = document.createElement('video');
      video.controls = true;
      video.preload = 'metadata';
      video.src = src;
      const actions = card.querySelector('.seg-actions');
      if (actions) card.insertBefore(video, actions);
      else card.appendChild(video);
    } else if (video.getAttribute('src') !== src) {
      video.src = src;
    }
  }
  const mainRow = card.querySelector('.seg-act-main');
  if (mainRow) {
    let dl = mainRow.querySelector('.seg-dl-btn');
    if (sel) {
      if (!dl) {
        dl = document.createElement('a');
        dl.className = 'btn btn-ghost btn-sm seg-dl-btn';
        dl.setAttribute('download', '');
        dl.textContent = '下载';
        mainRow.appendChild(dl);
      }
      dl.href = segDlHref(sel, s, ep);
      dl.title = '下载选定版 v' + sel.version;
    } else if (dl) dl.remove();
  }
  const subRow = card.querySelector('.seg-act-sub');
  if (subRow) {
    const sig = (s.versions || []).map(v => v.version).join(',') +
      '|' + (s.selected || '');
    if (card.dataset.segChipSig !== sig) {
      card.dataset.segChipSig = sig;
      let chips = subRow.querySelector('.seg-ver-chips');
      if (!chips) {
        chips = document.createElement('span');
        chips.className = 'seg-ver-chips';
        subRow.prepend(chips);
      }
      chips.innerHTML = segChipsHtml(s, !!scope._segNode, ep);
    }
    const syncBtn = (selector, html) => {
      const old = subRow.querySelector(selector);
      if (!html) { if (old) old.remove(); return; }
      if (old && old.outerHTML === html) return;  // 未变化不重建，防轮询闪烁
      if (old) {
        const tmp = document.createElement('span');
        tmp.innerHTML = html;
        old.replaceWith(tmp.firstChild);
      } else {
        const tmp = document.createElement('span');
        tmp.innerHTML = html;
        subRow.appendChild(tmp.firstChild);
      }
    };
    syncBtn('.pdRecoverSeg, [data-node-seg-recover]', scope._segNode
      ? segRecoverHtml(s, '', 'data-node-seg-recover="' + s.index + '"')
      : segRecoverHtml(s, 'pdRecoverSeg', 'data-seg="' + s.index + '"'));
    syncBtn('.pdResolveUnknown, [data-node-seg-resolve]', scope._segNode
      ? segResolveHtml(s, '', 'data-node-seg-resolve="' + s.index + '"')
      : segResolveHtml(s, 'pdResolveUnknown', 'data-seg="' + s.index + '"'));
    subRow.style.display = subRow.children.length ? '' : 'none';
  }
};
/* 工具栏计数/筛选按卡片标签重算（不重置当前筛选与滚动）。 */
const segRefreshCounts = scope => {
  if (!scope) return;
  const cards = [...scope.querySelectorAll('[data-seg-card]')]
    .filter(c => !c.dataset.segOrphan);
  const has = (c, t) => (c.dataset.segTags || '').split(' ').includes(t);
  const counts = {
    all: cards.length,
    missing: cards.filter(c => has(c, 'missing')).length,
    running: cards.filter(c => has(c, 'running')).length,
    failed: cards.filter(c => has(c, 'failed')).length,
    ungenerated: cards.filter(c => has(c, 'ungenerated')).length,
    generated: cards.filter(c => has(c, 'generated')).length,
    selected: cards.filter(c => has(c, 'selected')).length };
  const labels = { all: '全部', missing: '缺图', running: '生成中',
    failed: '失败', ungenerated: '未生成', generated: '已生成',
    selected: '已选定' };
  scope.querySelectorAll('[data-seg-filter]').forEach(b => {
    const k = b.dataset.segFilter;
    if (k in counts) b.textContent = labels[k] + ' ' + counts[k];
  });
  const countsEl = scope.querySelector('[data-seg-counts]');
  if (countsEl) countsEl.textContent = '已生成 ' + counts.generated + '/' +
    counts.all + (counts.running ? ' · ⏳生成中 ' + counts.running : '') +
    (counts.failed ? ' · ❌失败 ' + counts.failed : '') +
    ' · 缺图段 ' + counts.missing + ' · 已选定 ' + counts.selected;
  const filter = scope.dataset.segFilter || 'all';
  let shown = 0;
  cards.forEach(c => {
    const on = filter === 'all' || has(c, filter);
    c.style.display = on ? '' : 'none';
    if (on) shown++;
  });
  const vis = scope.querySelector('[data-seg-visible]');
  if (vis) vis.textContent = '显示 ' + shown + ' 段';
};
/* 点选版本：只更新这一张卡与顶部计数，不 reload 整页；
   已是选定版直接提示不发请求；失败明示且卡面保持原选定。 */
const segSelectVersion = async (scope, s, version) => {
  if (!s) return;
  if (s.selected === version) {
    notify('段' + s.index + ' 已是选定版 v' + version);
    return;
  }
  const card = scope && scope.querySelector(
    '[data-seg-card][data-seg-index="' + s.index + '"]');
  const chips = card ? [...card.querySelectorAll(
    '.pdSelVer, [data-node-seg-sel]')] : [];
  chips.forEach(b => { b.disabled = true; });
  const clicked = chips.find(b => Number(b.dataset.ver ||
    String(b.dataset.nodeSegSel || '').split('|')[1]) === version);
  if (clicked) clicked.textContent = '选定中…';
  try {
    await api(segApiUrl(scope, '/segments/' + s.index + '/select'),
      { method: 'POST', body: JSON.stringify({ version }) });
    s.selected = version;
    segSyncCard(scope, s);
    segRefreshCounts(scope);
    notify('段' + s.index + ' 已选定 v' + version);
  } catch (e) {
    notify('选版失败：' + e.message);
    if (card) card.dataset.segChipSig = '';
    segSyncCard(scope, s);
  }
};
const segBatchText = d => {
  const b = d && d.batch_job;
  if (!b) return '';
  if (['queued', 'running'].includes(b.status))
    return ' · ⏳ ' + (b.cancel_requested ? '批次取消中（在途段完成后停） ' : '批量生成中（并发' + (b.concurrency || 10) + '） ') +
      (b.done || 0) + '/' + (b.total || 0) +
      ((b.running_segments || []).length ? ' · 生成中段' + b.running_segments.join('、') : (b.current ? ' · 当前段' + b.current : '')) +
      (b.queued_count ? ' · 排队' + b.queued_count : '') +
      ' · 已用时 ' + segElapsed(b.elapsed_seconds) +
      ((b.errors || []).length ? ' · 失败 ' + b.errors.length : '');
  if (b.note) return ' · ' + b.note;
  return '';
};
/* 视频重新生成对话框（同图片重新生成口径）：提示词预填可编辑 +
   修改意见最高优先级；确认才提交，取消不改原提示词不建任务。
   sub 明示模型/时长/价格/挂载素材不变，新版不覆盖旧片。 */
const segRegenForm = async (seg, opts) => {
  const o = opts || {};
  const mounts = (seg.uploads || []).map(u => '图' + u.n + ' ' + u.name).join('、');
  const tf = seg.tail_frame || {};
  const hist = (seg.prompt_history || []).length;
  /* 段头/分镜时长一致性：确认框实时算编辑后分镜最大结束秒，
     超段头硬拦不扣费；左下「同步段头到分镜秒数」保存提示词
     +预览确认后改段头（后续顺延），上方秒数/费用刷新再确认 */
  const ep = o.ep || (META && META.episode) || 'EP001';
  let syncedSeconds = null;
  const shotMaxOf = prompt => {
    let mx = 0;
    const re = /分镜\s*\d+\s*[（(]\s*[\d.]+\s*[-–~]\s*([\d.]+)\s*(?:s|秒)\s*[）)]/g;
    let m;
    while ((m = re.exec(prompt || ''))) mx = Math.max(mx, parseFloat(m[1]) || 0);
    return mx;
  };
  const headerSeconds = () => syncedSeconds != null ? syncedSeconds
    : (seg.header_duration != null ? seg.header_duration
      : (seg.header_span != null ? seg.header_span : null));
  const priceText = () => {
    if (o.isMuse) return 'Muse ￥0';
    if (syncedSeconds != null) {
      const unit = (seg.price || {}).unit_price_per_second;
      return '￥' + (unit != null
        ? Math.ceil(unit * Math.ceil(syncedSeconds) * 100) / 100 : '');
    }
    return '￥' + ((seg.price || {}).cost ?? '') +
      ((seg.price || {}).duration_note ? '（' + seg.price.duration_note + '）' : '');
  };
  const buildRows = () => {
    const mm = syncedSeconds != null ? null : seg.duration_mismatch;
    const dur = syncedSeconds != null ? syncedSeconds : seg.duration;
    const submit = syncedSeconds != null ? Math.ceil(syncedSeconds)
      : (seg.submit_seconds != null ? seg.submit_seconds : seg.duration);
    return [
      { label: '段', value: '段' + seg.index + '《' + (seg.title || '') + '》' },
      { label: '模型', value: (o.modelLabel || '') +
        (o.resolution ? ' · ' + o.resolution : '') },
      { label: '时长 / 费用', value: '标注' + dur + 's→提交' + submit +
        's（小数向上取整）· ' + priceText(), tone: 'cost' },
      ...(mm ? [{ label: '提示', value: (mm.blocking ? '⛔ ' : '⚠ ') +
        mm.message }] : []),
      ...(seg.dialogue_chars ? [{ label: '台词 / 语速', value:
        seg.dialogue_chars + '字' +
        (seg.speech && seg.speech.implied_rate
          ? ' · 隐含语速约' + seg.speech.implied_rate + '字/秒' : '') +
        ((seg.speech_issues || []).length
          ? ' · ⚠ ' + seg.speech_issues.map(x => x.message).join('；')
          : '') }] : []),
      ...(seg.duplicate_dialogue ? [{ label: '提示', value:
        '⛔ 本段台词与其它段完全重复（' +
        (seg.duplicate_dialogue_with || []).join('=') +
        '），生成会被拦截不扣费；回③删段或重写指定段' }]
        : seg.duplicate_body ? [{ label: '提示', value:
        '⛔ 本段正文与其它段完全重复（疑似复制凑时长），生成会被拦截；回③删段或重写指定段' }] : []),
      { label: '挂载素材', value: mounts ? mounts + '（不变）' : '无（不变）' },
      ...(tf.continuous ? [{ label: '首帧衔接', value: tf.available
        ? '段' + tf.prev_index + '选定版尾帧作首帧（同场连续）'
        : '⏳ 等待段' + tf.prev_index + '选定版尾帧，生成会被拦截不扣费' }] : []),
      ...((seg.stale_refs || []).length ? [{ label: '提示', value:
        '设定图已更新（' + seg.stale_refs.join('、') +
        '），本次生成用新图' }] : []),
      ...(o.extraWarn ? [{ label: '提示', value: String(o.extraWarn).replace(/^\s*[·⚠]\s*/, '') }] : []),
    ];
  };
  const v = await appForm({
    title: (seg.versions && seg.versions.length ? '重新生成本段' : '生成本段'),
    okText: o.isMuse ? '建任务生成' : '确认计费生成',
    sub: '新版不覆盖旧片，旧提示词备份可查' +
      (hist ? ' · 已有提示词历史 ' + hist + ' 版' : ''),
    rows: buildRows(),
    fields: [
      { key: 'prompt', label: '本段提示词（可编辑，改后保存为当前提示词）',
        type: 'textarea', value: seg.prompt || '',
        placeholder: '本段提示词，可直接修改' },
      { key: 'instruction', label: '修改意见（可选，最高优先级）',
        type: 'textarea', value: o.instruction || '',
        placeholder: '如：镜头再慢一点 / 不要有人物 / 招牌文字保持清晰\n留空 = 只按上面提示词生成',
        hint: '意见作为最高优先级硬约束拼在生成提示词顶部，Muse 队列卡上可核对' }],
    extraAction: o.syncDurations === false ? undefined : { label: '同步段头到分镜秒数', onClick: async h => {
      const v = h.collect();
      const shot = shotMaxOf(v.prompt);
      const header = headerSeconds();
      if (!v.prompt) return h.note('提示词不能为空', true);
      if (!shot) return h.note('提示词里没找到「分镜N（起-止s）」时间戳，无法按分镜秒数同步段头', true);
      if (shot > 28) return h.note('⛔ 分镜最大结束' + shot + 's 超单段上限28s，同步不截断：请拆段或改短分镜后再生成', true);
      if (shot < 5) return h.note('⛔ 分镜最大结束' + shot + 's 不足单段下限5s：请补动作/反应镜或与相邻段合并后再同步', true);
      if (header != null && Math.abs(shot - header) <= 0.5 &&
          !(seg.duration_mismatch && seg.duration_mismatch.blocking))
        return h.note('段头' + header + 's 与分镜最大结束' + shot + 's 已一致，无需同步');
      // 先保存编辑后的提示词（旧版备份+历史），再预览同步段头
      await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segments/' + (seg.declared_index || seg.index) +
        '/prompt?ep=' + encodeURIComponent(ep),
        { method: 'PUT', body: JSON.stringify({ prompt: v.prompt }) });
      const r = await pdSyncDurations(ep, seg.index);
      if (!r) return h.note('已取消同步，段头未改（提示词改动已保存）；生成会被拦截，直到同步段头或改短分镜', true);
      syncedSeconds = shot;
      seg.duration = shot;
      seg.header_duration = shot;
      seg.duration_mismatch = null;
      seg.submit_seconds = Math.ceil(shot);
      h.setRows(buildRows());
      h.note('已同步段头到' + shot + 's（后续段顺延' + r.shifted_count +
        '段，总时长' + r.total_before + 's→' + r.total_after + 's' +
        (r.backup ? '，旧版已备份' + r.backup : '') +
        '）。请核对上方时长/费用后确认生成。');
    } },
    validate: x => {
      if (!x.prompt) return '提示词不能为空';
      const shot = shotMaxOf(x.prompt);
      const header = headerSeconds();
      if (header != null && shot > header + 0.5)
        return '⛔ 分镜最大结束' + shot + 's 超段头' + header +
          's：按段头提交会压缩/丢弃后半分镜，已拦截不扣费。' +
          (o.syncDurations === false
            ? '改短分镜到' + header + 's 内，或回③调整段时长后再生成。'
            : '点左下「同步段头到分镜秒数」同步后核对新费用再确认，或改短分镜到' +
              header + 's 内。');
      const mm = seg.duration_mismatch;
      if (syncedSeconds == null && mm && mm.blocking &&
          (mm.kinds || []).includes('span'))
        return '⛔ ' + mm.message +
          (o.syncDurations === false ? '（回③调整段头/分镜后再生成）'
            : '（点左下「同步段头到分镜秒数」可重排起止）');
      return '';
    } });
  if (!v) return null;
  return { prompt: v.prompt, instruction: (v.instruction || '').trim() };
};
/* ⑤段生成轮询：每 5 秒拉状态增量更新段卡文字/标签/计数/筛选，
   不整页重渲染、不闪空白、滚动/筛选/展开提示词/视频播放不重置。
   只有结构变化（新版本按钮等补不齐）才刷新，且刷新前保存并恢复
   筛选、滚动、展开的提示词、视频进度与输入框。 */
let _segPollTimer = null;
const segStateSig = d => (d.segments || []).map(sg => {
  const j = sg.job || {};
  return [sg.index, j.id || '', j.status || '', j.phase || '',
    j.charge_state || '', (sg.versions || []).length,
    sg.selected || ''].join(':');
}).join('|') + '#' + ((d.batch_job || {}).status || '') + ':' +
  ((d.batch_job || {}).done || 0) + ':' + ((d.batch_job || {}).current || '') +
  ':' + ((d.batch_job || {}).running_segments || []).join(',') +
  ':' + ((d.batch_job || {}).queued_count || 0);
const segCaptureUi = scope => {
  const rootEl = scope || document;
  const videos = {};
  rootEl.querySelectorAll('[data-seg-card]').forEach(card => {
    const v = card.querySelector('video');
    if (v) videos[card.dataset.segIndex] =
      { t: v.currentTime || 0, paused: v.paused, src: v.getAttribute('src') || '' };
  });
  const open = [...rootEl.querySelectorAll('[data-seg-card]')]
    .filter(c => { const d = c.querySelector('details'); return d && d.open; })
    .map(c => c.dataset.segIndex);
  const instr = rootEl.querySelector('#pdSegInstruction');
  const jump = rootEl.querySelector('[data-seg-jump-input]');
  window._segUiRestore = {
    filter: (scope && scope.dataset && scope.dataset.segFilter) || 'all',
    scrollY: window.scrollY, open, videos,
    instruction: instr ? instr.value : '',
    jump: jump ? jump.value : '' };
  return window._segUiRestore;
};
const segRestoreUi = scope => {
  const st = window._segUiRestore;
  if (!st) return;
  const rootEl = scope || document;
  rootEl.querySelectorAll('[data-seg-card]').forEach(card => {
    const d = card.querySelector('details');
    if (d && st.open.includes(card.dataset.segIndex)) d.open = true;
    const saved = st.videos[card.dataset.segIndex];
    const v = card.querySelector('video');
    if (saved && v && saved.src === (v.getAttribute('src') || '')) {
      try { v.currentTime = saved.t; } catch (e) { /* 元数据未就绪 */ }
      if (!saved.paused) v.play().catch(() => {});
    }
  });
  const instr = rootEl.querySelector('#pdSegInstruction');
  if (instr && st.instruction) instr.value = st.instruction;
  const jump = rootEl.querySelector('[data-seg-jump-input]');
  if (jump && st.jump) jump.value = st.jump;
  window.scrollTo(0, st.scrollY);
};
const segPatchInPlace = (fresh, scope, ep, refresh) => {
  const rootEl = scope || document;
  let needsRefresh = false;
  (fresh.segments || []).forEach(sg => {
    const card = rootEl.querySelector(
      '[data-seg-card][data-seg-index="' + sg.index + '"]');
    if (!card) { needsRefresh = true; return; }
    if (scope && scope._segments) {
      const at = scope._segments.findIndex(x => x.index === sg.index);
      if (at >= 0) scope._segments[at] = sg;
    }
    segSyncCard(scope, sg);
    card.dataset.segTags = segTags(sg);
    const statusEl = card.querySelector('[data-seg-status]');
    if (statusEl) statusEl.textContent = segStatusText(sg);
    const genBtn = card.querySelector('.pdGenSeg, [data-node-seg-gen]');
    if (genBtn) {
      genBtn.disabled = segJobActive(sg);
      genBtn.textContent = segJobUnknown(sg) ? '⚠ 状态不明'
        : (segJobActive(sg) ? '⏳ 生成中…'
          : ((sg.versions || []).length ? '重新生成本段' : '生成本段'));
    }
    // 新成片：无视频元素时插入（不打断其他卡播放）；已有视频不换 src
    const sel = (sg.versions || []).find(v => v.version === sg.selected);
    if (sel && !card.querySelector('video')) {
      const video = document.createElement('video');
      video.controls = true;
      video.preload = 'metadata';
      video.src = '/api/projects/' + encodeURIComponent(PID) +
        '/nodes/asset/file?path=' + encodeURIComponent(sel.path);
      const actions = card.querySelector('.seg-actions');
      if (actions) card.insertBefore(video, actions);
      else card.appendChild(video);
    }
    // 新版本按钮缺失时补齐并绑定选版（不整页刷新）
    (sg.versions || []).forEach(v => {
      const exists = [...card.querySelectorAll('.pdSelVer, [data-seg-ver-chip]')]
        .some(b => Number(b.dataset.ver || b.dataset.segVerChip) === v.version);
      const nodeExists = [...card.querySelectorAll('[data-node-seg-sel]')]
        .some(b => b.dataset.nodeSegSel === sg.index + '|' + v.version);
      if (exists || nodeExists) return;
      const actions = card.querySelector('.seg-actions');
      if (!actions) { needsRefresh = true; return; }
      const btn = document.createElement('button');
      btn.className = 'btn btn-ghost btn-sm seg-ver-chip pdSelVer';
      btn.dataset.seg = sg.index;
      btn.dataset.ver = v.version;
      btn.textContent = '选 v' + v.version;
      btn.title = '选定 v' + v.version + ' 为本段成片';
      const chips = actions.querySelector('.seg-ver-chips');
      (chips || actions).appendChild(btn);
    });
    // 恢复下载按钮缺失时补齐
    if (segJobRecoverable(sg) &&
        !card.querySelector('.pdRecoverSeg, [data-node-seg-recover]')) {
      const actions = card.querySelector('.seg-actions');
      if (!actions) { needsRefresh = true; return; }
      const btn = document.createElement('button');
      btn.className = 'btn btn-ghost btn-sm seg-recover-btn pdRecoverSeg' +
        (segRecoverUrgent(sg) ? ' is-urgent' : '');
      btn.dataset.seg = sg.index;
      btn.textContent = segRecoverUrgent(sg) ? '↩ 恢复下载（不扣费）' : '恢复下载';
      btn.title = '按平台任务号恢复下载：只查询已提交的平台任务，不重新提交、不扣费';
      const subRow = actions.querySelector('.seg-act-sub');
      (subRow || actions).appendChild(btn);
    }
  });
  // 工具栏计数与筛选按钮增量更新，并按当前筛选重算显示（不重置筛选）
  const segs = fresh.segments || [];
  const counts = {
    all: segs.length,
    missing: segs.filter(x => x.missing && x.missing.length).length,
    running: segs.filter(segJobActive).length,
    failed: segs.filter(x => x.job && x.job.status === 'error').length,
    ungenerated: segs.filter(x => !(x.versions || []).length).length,
    generated: segs.filter(x => (x.versions || []).length).length,
    selected: segs.filter(x => x.selected).length };
  const labels = { all: '全部', missing: '缺图', running: '生成中',
    failed: '失败', ungenerated: '未生成', generated: '已生成',
    selected: '已选定' };
  rootEl.querySelectorAll('[data-seg-filter]').forEach(b => {
    const k = b.dataset.segFilter;
    if (k in counts) b.textContent = labels[k] + ' ' + counts[k];
  });
  const countsEl = rootEl.querySelector('[data-seg-counts]');
  if (countsEl) countsEl.textContent = '已生成 ' + counts.generated + '/' +
    counts.all + (counts.running ? ' · ⏳生成中 ' + counts.running : '') +
    (counts.failed ? ' · ❌失败 ' + counts.failed : '') +
    ' · 缺图段 ' + counts.missing + ' · 已选定 ' + counts.selected;
  const filter = (scope && scope.dataset && scope.dataset.segFilter) || 'all';
  let shown = 0;
  rootEl.querySelectorAll('[data-seg-card]').forEach(card => {
    const on = filter === 'all' ||
      (card.dataset.segTags || '').split(' ').includes(filter);
    card.style.display = on ? '' : 'none';
    if (on) shown++;
  });
  const vis = rootEl.querySelector('[data-seg-visible]');
  if (vis) vis.textContent = '显示 ' + shown + ' 段';
  rootEl.querySelectorAll('[data-seg-batch]')
    .forEach(el => { el.textContent = segBatchText(fresh); });
  // 批次结束：取消按钮移除、一键按钮恢复（不整页刷新）
  const batchActive = fresh.batch_job &&
    ['queued', 'running'].includes(fresh.batch_job.status);
  if (!batchActive) {
    const cancelBtn = rootEl.querySelector('#pdCancelBatch');
    if (cancelBtn) cancelBtn.remove();
    const genAll = rootEl.querySelector('#pdGenAll');
    if (genAll && genAll.disabled && !(fresh.unknown_segments || []).length) {
      genAll.disabled = false;
      genAll.textContent = genAll.textContent.replace('⏳ 生成中…', '一键生成全部');
    }
  }
  return needsRefresh;
};
const segPollIfRunning = (data, refresh, fetchFresh, scope, ep) => {
  if (_segPollTimer) { clearTimeout(_segPollTimer); _segPollTimer = null; }
  const active = (data.segments || []).some(sg => sg.job &&
      ['queued', 'running'].includes(sg.job.status)) ||
    (data.batch_job && ['queued', 'running'].includes(data.batch_job.status));
  if (!active) return;
  _segPollTimer = setTimeout(async () => {
    if (!fetchFresh) { refresh(); return; }
    let fresh;
    try { fresh = await fetchFresh(); }
    catch (e) { segPollIfRunning(data, refresh, fetchFresh, scope, ep); return; }
    // 状态变化也先增量更新；补不齐的结构变化才刷新并恢复 UI 状态
    const needsRefresh = segPatchInPlace(fresh, scope, ep, refresh);
    // ⑤批量/单段生成落账后顶栏成本跟随轮询刷新
    if (typeof syncTopbarCost === 'function') syncTopbarCost();
    const stillActive = (fresh.segments || []).some(sg => sg.job &&
        ['queued', 'running'].includes(sg.job.status)) ||
      (fresh.batch_job && ['queued', 'running'].includes(fresh.batch_job.status));
    if (needsRefresh) {
      segCaptureUi(scope);
      await refresh();
      [300, 900, 1800].forEach(ms =>
        setTimeout(() => segRestoreUi(scope), ms));
      return;
    }
    if (stillActive) segPollIfRunning(fresh, refresh, fetchFresh, scope, ep);
  }, 5000);
};
/* 单段提交（生成/恢复）后不整页刷新：本卡先标生成中，再拉一次
   全量段状态增量 patch 并接上轮询；结构补不齐才走原刷新并恢复 UI。 */
const segStartPoll = scope => {
  if (!scope) return;
  const ep = scope._segEp || 'EP001';
  const fetchFresh = () => api(segApiUrl(scope, '/segments'));
  const refresh = scope._segRefresh || (() => {});
  fetchFresh().then(fresh => {
    const needsRefresh = segPatchInPlace(fresh, scope, ep, refresh);
    if (needsRefresh) {
      segCaptureUi(scope);
      Promise.resolve(refresh()).then(() =>
        [300, 900].forEach(ms => setTimeout(() => segRestoreUi(scope), ms)));
      return;
    }
    segPollIfRunning(fresh, refresh, fetchFresh, scope, ep);
  }).catch(() => {
    segPollIfRunning({ segments: [{ job: { status: 'running' } }] },
      refresh, fetchFresh, scope, ep);
  });
};
const segMarkRunning = (scope, s, phase) => {
  if (s) {
    s.job = { ...(s.job || {}), status: 'running', phase: phase || '',
      charge_state: phase === 'recovering' ? 'recovering' : '',
      error: '', provider_status: '' };
    segSyncCard(scope, s);
  }
  segRefreshCounts(scope);
  segStartPoll(scope);
};
/* 尾帧衔接/设定图更新标注（漫剧⑤；商品段无 tail_frame 不显示） */
const segTailHtml = s => {
  const tf = s.tail_frame || {};
  let html = '';
  if (tf.continuous && tf.available)
    html += '<div style="font-size:12px;color:#8ab4ff">🎞 首帧：段' +
      tf.prev_index + '选定版尾帧衔接（同场连续）</div>';
  else if (tf.waiting)
    html += '<div style="font-size:12px;color:#e8c476">⏳ 尾帧等待：与段' +
      tf.prev_index + '同场连续，先生成上一段并选定版（抽尾帧作本段首帧），' +
      '再生成本段；不进生成缺失口径</div>';
  if ((s.stale_refs || []).length)
    html += '<div style="font-size:12px;color:#e8c476">⚠ 设定图已更新（' +
      esc(s.stale_refs.join('、')) + '），选定版成片是旧图版本，需要时单段重新生成</div>';
  return html;
};
const segMissingHtml = (s, btnHtml) => {
  const mountWarn = (s.mount_missing || []).length
    ? '<div style="font-size:12px;color:#e8c476" title="' +
      esc((s.mount_missing || []).map(x => x.name + (x.look || '') +
        '：' + x.reason).join('；')) + '">⚠ 出镜漏挂 ' +
      esc((s.mount_missing || []).map(x => x.name + (x.look || ''))
        .join('、')) + '（不阻断生成，脸可能不一致；回③一键补挂）</div>'
    : '';
  const overWarn = s.ref_over_limit
    ? '<div style="font-size:12px;color:#ff8a8e">⛔ 参考素材超限 ' +
      esc(JSON.stringify(s.ref_counts || {})) + '，上限图片≤10/视频≤5/音频≤5，' +
      '提交会被拦截：回③拆段或减挂</div>' : '';
  const warn = mountWarn + overWarn + (s.ref_warnings || []).map(w =>
    '<div style="font-size:12px;color:#e8c476" title="' + esc(w) + '">⚠ ' +
    esc(w.length > 60 ? w.slice(0, 60) + '…' : w) + '</div>').join('');
  const optHtml = (s.missing_optional || []).length
    ? '<div style="font-size:12px;color:#e8c476">已降级文字描述（不阻断生成）：' +
      (s.missing_optional || []).map(x => {
        const label = esc(x.name || x.file);
        if (x.reason === 'manual')
          return label + '（已手动移除挂载） <button class="btn btn-ghost btn-sm" ' +
            'data-seg-mount-optional="' + s.index + '|' + esc(x.file) + '|0" ' +
            'title="恢复挂载：本段重新引用这张设定图（缺图时恢复后会重新阻断）">恢复挂载</button>';
        if (x.reason === 'skip_generate')
          return label + '（④已标记不生成，去④恢复生成后自动挂回）';
        return label + '（道具缺图自动降级，去④补图后自动挂回，无需恢复）';
      }).join('、') + '</div>' : '';
  if (!(s.missing && s.missing.length)) return optHtml + warn;
  const removeBtns = (s.refs || []).filter(x => !x.exists).map(x =>
    '<button class="btn btn-ghost btn-sm" data-seg-mount-optional="' +
    s.index + '|' + esc(x.file) + '|1" data-seg-mount-kind="' + esc(x.kind) +
    '" title="移除挂载：本段不再等这张图，文字描述由视频模型自行生成，可恢复">移除挂载 ' +
    esc(x.name || x.file) + '</button>').join('');
  return '<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px" title="' +
    esc('缺设定图：' + s.missing.join('、')) + '"><span style="color:#ff8a8e">缺 ' +
    s.missing.length + ' 张设定图，先到④补齐</span>' +
    '<span style="color:#e8c476">（或移除挂载降级文字）</span>' +
    removeBtns + (btnHtml || '') + '</div>' + optHtml + warn;
};
const segToolbarHtml = (segments, actionsHtml) => {
  ensureSegGridStyle();
  const n = segments.length;
  const gen = segments.filter(s => s.versions && s.versions.length).length;
  const miss = segments.filter(s => s.missing && s.missing.length).length;
  const sel = segments.filter(s => s.selected).length;
  const running = segments.filter(segJobActive).length;
  const failed = segments.filter(s => s.job && s.job.status === 'error').length;
  const ung = n - gen;
  const fbtn = (v, label, c) => '<button class="btn btn-ghost btn-sm" data-seg-filter="' + v + '">' +
    label + ' ' + c + '</button>';
  return '<div class="seg-toolbar" data-seg-toolbar="1">' +
    '<b style="font-size:13px">共 ' + n + ' 段</b>' +
    '<span data-seg-counts style="color:var(--txt2);font-size:12px">已生成 ' + gen + '/' + n +
    (running ? ' · ⏳生成中 ' + running : '') +
    (failed ? ' · ❌失败 ' + failed : '') +
    ' · 缺图段 ' + miss + ' · 已选定 ' + sel + '</span>' +
    fbtn('all', '全部', n) + fbtn('missing', '缺图', miss) +
    fbtn('running', '生成中', running) + fbtn('failed', '失败', failed) +
    fbtn('ungenerated', '未生成', ung) + fbtn('generated', '已生成', gen) +
    fbtn('selected', '已选定', sel) +
    '<span style="display:inline-flex;gap:4px;align-items:center">' +
    '<input type="number" min="1" max="' + n + '" placeholder="段号" data-seg-jump-input ' +
    'style="width:72px;background:var(--panel);color:var(--txt);border:1px solid var(--line);' +
    'border-radius:8px;padding:6px">' +
    '<button class="btn btn-ghost btn-sm" data-seg-jump>跳到段</button></span>' +
    '<span style="color:var(--txt2);font-size:12px" data-seg-visible>显示 ' + n + ' 段</span>' +
    (actionsHtml || '') + '</div>';
};
const bindSegToolbar = scope => {
  if (!scope) return;
  const cards = () => [...scope.querySelectorAll('[data-seg-card]')];
  const apply = v => {
    scope.dataset.segFilter = v;
    let shown = 0;
    cards().forEach(c => {
      const on = v === 'all' || (c.dataset.segTags || '').split(' ').includes(v);
      c.style.display = on ? '' : 'none';
      if (on) shown++;
    });
    scope.querySelectorAll('[data-seg-filter]').forEach(b =>
      b.classList.toggle('seg-filter-on', b.dataset.segFilter === v));
    const vis = scope.querySelector('[data-seg-visible]');
    if (vis) vis.textContent = '显示 ' + shown + ' 段';
  };
  scope.querySelectorAll('[data-seg-filter]').forEach(b =>
    b.onclick = () => apply(b.dataset.segFilter));
  const jump = () => {
    const inp = scope.querySelector('[data-seg-jump-input]');
    const idx = inp && inp.value.trim();
    if (!idx) return;
    const card = cards().find(c => c.dataset.segIndex === String(Number(idx)));
    if (!card) { notify('没有段' + idx); return; }
    if (card.style.display === 'none') apply('all');
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.add('seg-flash');
    setTimeout(() => card.classList.remove('seg-flash'), 1600);
  };
  const jb = scope.querySelector('[data-seg-jump]');
  if (jb) jb.onclick = jump;
  const inp = scope.querySelector('[data-seg-jump-input]');
  if (inp) inp.onkeydown = e => { if (e.key === 'Enter') jump(); };
  /* 卡片次要操作统一委托：选版/恢复下载/解除拦截都只更新本卡与计数，
     不整页刷新（滚动、筛选、视频播放不重置）。 */
  if (!scope.dataset.segActBound) {
    scope.dataset.segActBound = '1';
    scope.addEventListener('click', async ev => {
      const findSeg = idx => [...(scope._segments || []),
        ...(scope._orphanSegments || [])].find(x => x.index === idx);
      const optBtn = ev.target.closest &&
        ev.target.closest('[data-seg-mount-optional]');
      if (optBtn) {
        const [idx, file, opt] = optBtn.dataset.segMountOptional.split('|');
        const kind = optBtn.dataset.segMountKind || '';
        if (opt === '1') {
          // 移除前先核对提示词文字描述：有则明示靠原文生成，
          // 没有则警告模型无依据，建议补描述或去④补图。
          const seg = findSeg(Number(idx)) || {};
          const ref = (seg.refs || []).find(x => x.file === file) || {};
          const desc = ref.text_description || '';
          const kindLabel = { character: '人物', scene: '场景',
            prop: '道具', product: '产品', product_use: '产品使用图' }[kind] || '素材';
          const ok = await appConfirm({ icon: desc ? '📝' : '⚠',
            title: '移除挂载确认（段' + idx + '）',
            okText: desc ? '确认移除' : '仍要移除', danger: !desc,
            rows: [
              { label: '移除图片', value: (ref.name || file) + '（' + file + '，' + kindLabel + '图）' },
              { label: '提示词文字描述', value: desc
                  ? '有。原文：「' + desc + '」移除后视频模型靠这段描述自行生成，不再等参考图。'
                  : '没有。本段提示词里没找到该' + kindLabel + '的文字描述，移除后模型无依据、只能自由发挥。建议先回③补描述，或去④补图后再生成。' },
              ((kind === 'character' || kind === 'scene')
                ? { label: '一致性风险', value: kind === 'character'
                    ? '人物图移除后脸/造型可能不一致' : '场景图移除后场景可能不一致' } : null),
              { label: '恢复', value: '移除后本段显示「恢复挂载」，随时可恢复重新引用' },
            ].filter(Boolean) });
          if (!ok) return;
        }
        optBtn.disabled = true;
        try {
          const r = await api(segApiUrl(scope,
            '/segments/' + idx + '/mount-optional'),
            { method: 'PUT', body: JSON.stringify({ file, optional: opt === '1' }) });
          notify(r.note || file);
          if (scope._segRefresh) await scope._segRefresh();
        } catch (e) { notify('操作失败：' + e.message); optBtn.disabled = false; }
        return;
      }
      const selBtn = ev.target.closest &&
        ev.target.closest('.pdSelVer, [data-node-seg-sel]');
      if (selBtn) {
        const idx = Number(selBtn.dataset.seg ||
          String(selBtn.dataset.nodeSegSel || '').split('|')[0]);
        const ver = Number(selBtn.dataset.ver ||
          String(selBtn.dataset.nodeSegSel || '').split('|')[1]);
        await segSelectVersion(scope, findSeg(idx), ver);
        return;
      }
      const recBtn = ev.target.closest &&
        ev.target.closest('.pdRecoverSeg, [data-node-seg-recover]');
      if (recBtn) {
        const idx = Number(recBtn.dataset.seg || recBtn.dataset.nodeSegRecover);
        if (!(await appConfirm({ icon: '↩', title: '按平台任务号恢复下载',
          okText: '恢复下载',
          message: '段' + idx + ' 只查询已提交的平台任务（不重新提交、不扣费）：已完成则下载登记新版本，失败则触发平台退款，查不到（404）可能是平台抖动或任务不属于当前账户，可稍后再查。' }))) return;
        recBtn.disabled = true;
        try {
          const r = await api(segApiUrl(scope,
            '/segments/' + idx + '/recover-provider'),
            { method: 'POST', body: '{}' });
          notify('段' + idx + ' 已开始恢复查询（job ' + r.id + '），段卡自动更新，不要重复点');
          segMarkRunning(scope, findSeg(idx), 'recovering');
        } catch (e) { notify('恢复失败：' + e.message); recBtn.disabled = false; }
        return;
      }
      const resBtn = ev.target.closest &&
        ev.target.closest('.pdResolveUnknown, [data-node-seg-resolve]');
      if (resBtn) {
        const idx = Number(resBtn.dataset.seg || resBtn.dataset.nodeSegResolve);
        if (!(await appConfirm({ icon: '⚠', title: '解除重提拦截',
          okText: '已核对，解除',
          message: '段' + idx + ' 上次提交状态不明。解除前请确认已去平台核对：任务是否完成、积分是否已扣/已退。解除后不会自动生成，再点生成会重新扣费。' }))) return;
        resBtn.disabled = true;
        try {
          await api(segApiUrl(scope,
            '/segments/' + idx + '/resolve-unknown'),
            { method: 'POST', body: JSON.stringify({ confirm_checked: true }) });
          const seg = findSeg(idx);
          if (seg) {
            seg.job = { ...(seg.job || {}), status: 'cancelled',
              charge_state: '', phase: 'resolved_unknown',
              error: '已人工核对平台后解除拦截（原任务状态不明，未自动重新生成）' };
            segSyncCard(scope, seg);
          }
          segRefreshCounts(scope);
          notify('段' + idx + ' 已解除拦截，可重新生成');
        } catch (e) { notify('解除失败：' + e.message); resBtn.disabled = false; }
      }
    });
  }
  // 轮询结构刷新后恢复用户筛选（如失败视图），不重置为全部
  apply((window._segUiRestore && window._segUiRestore.filter) || 'all');
};
/* 批量下载选定版段视频 zip：文件名按段序补零，解压后按名称排序即播放顺序。
   无选定版明确提示先选版；部分缺段先弹窗说明只打包已选定的。下载不计费。 */
const downloadSelectedSegs = async (segments, ep, apiOpts) => {
  const sel = segments.filter(s => s.versions.some(v => v.version === s.selected));
  const missing = segments.filter(s => !s.versions.some(v => v.version === s.selected))
    .map(s => s.index);
  if (!sel.length) {
    await appConfirm({ icon: '⬇', title: '还没有选定版视频', okText: '知道了',
      cancelText: '关闭',
      message: '先在本步生成段视频并选定版本，再批量下载。' });
    return;
  }
  if (missing.length) {
    const ok = await appConfirm({ icon: '⬇', title: '批量下载选定版',
      okText: '继续下载', cancelText: '先不下',
      message: '只打包已选定的 ' + sel.length + ' 段，缺选定版的段：' +
        missing.join('、') + '。\nzip 内含顺序清单.txt，文件名按段序命名，' +
        '解压后按名称排序就是播放顺序。' });
    if (!ok) return;
  }
  window.location.href = '/api/projects/' + encodeURIComponent(PID) +
    ((apiOpts && apiOpts.base) || '/product-drama') +
    '/segments/download-zip' +
    ((apiOpts && apiOpts.qs) || ('?ep=' + encodeURIComponent(ep)));
};
