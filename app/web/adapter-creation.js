/* creation：创作页独立生成（架构拆分3b自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变。 */
/** 首页扩展：登录条 + 新建项目 + 项目卡片 ---------------- */
/* =========================================================
   创作页独立视频生成：Muse ¥0 / 付费模型，预览价格→确认计费→生成
   ========================================================= */
let CV = { models: null, imageModels: null, kind: 'video', files: [], timer: null, bound: false,
  duration: 10, modelsLoaded: false, imageModelsLoaded: false, loadError: '',
  // 手动选过的通道按图片/视频分别记（localStorage 持久化）：切类型/刷新/模型列表重填都不许覆盖
  chosen: (() => { try { return JSON.parse(localStorage.getItem('cvModelChoice') || '{}') || {}; } catch (e) { return {}; } })(),
  // 手动选过的分辨率按模型记：Seedance 2.5 无记录默认 480P，手动 720P 保留
  resChosen: (() => { try { return JSON.parse(localStorage.getItem('cvResolutionChoice') || '{}') || {}; } catch (e) { return {}; } })() };
function cvRememberResolution() {
  const sel = cvEl('cvModel'), res = cvEl('cvResolution');
  if (!sel || !res || CV.kind !== 'video') return;
  CV.resChosen[sel.value] = res.value;
  try { localStorage.setItem('cvResolutionChoice', JSON.stringify(CV.resChosen)); } catch (e) {}
}
function cvRememberModel() {
  const sel = cvEl('cvModel');
  if (!sel || !sel.value) return;
  CV.chosen[CV.kind] = sel.value;
  try { localStorage.setItem('cvModelChoice', JSON.stringify(CV.chosen)); } catch (e) {}
}
// 接口未返回/失败时的完整兜底注册表：付费模型不能消失；ready/hint 以后端返回为准覆盖。
const CV_FALLBACK_MODELS = {
  muse: { label: 'Muse · ¥0 半自动', modes: ['text_to_video','first_frame','first_last_frame','reference_image'], duration_min: 4, duration_max: 15, resolutions: ['720P'], ready: true, hint: '建队列任务，巡检自动生成回写（约 10 秒/条）' },
  wan3: { label: 'Wan3.0（万相）', modes: ['text_to_video','first_frame','first_last_frame','reference_image'], duration_min: 2, duration_max: 30, resolutions: ['480P','720P','1080P'], ready: false, hint: '模型状态加载中…' },
  happywan: { label: 'HappyWan', modes: ['text_to_video','first_frame','first_last_frame','reference_image'], duration_min: 2, duration_max: 45, resolutions: ['480P','720P','1080P'], ready: false, hint: '模型状态加载中…' },
  seedance: { label: 'Seedance 2.0（火山方舟）', modes: ['text_to_video','first_frame','first_last_frame','reference_image'], duration_min: 4, duration_max: 15, resolutions: ['480P','720P','1080P'], ready: false, hint: '模型状态加载中…' },
  'seedance-2.5': { label: 'Seedance 2.5（Ciyuan）', modes: ['text_to_video','first_frame','first_last_frame','reference_image'], duration_min: 4, duration_max: 30, resolutions: ['480P','720P'], default_resolution: '480P', ready: false, hint: '模型状态加载中…' },
  'minimax-h3': { label: 'MiniMax H3', modes: ['text_to_video','first_frame'], duration_min: 4, duration_max: 15, resolutions: ['480P','720P','1080P'], ready: false, hint: '模型状态加载中…' } };
const CV_FALLBACK_IMAGE_MODELS = {
  muse: { label: 'Muse · ¥0 半自动', modes: ['text_to_image','reference_image'], ready: true, hint: '建队列任务，巡检自动生成回写' },
  volcengine: { label: '火山 Seedream-5.0-flash · ¥0.12/张', modes: ['text_to_image','reference_image'], price: 0.12, ready: false, hint: '模型状态加载中…' },
  siliconflow: { label: '硅基流动 Kolors', modes: ['text_to_image'], ready: false, hint: '模型状态加载中…' },
  'siliconflow-kontext': { label: '硅基流动 FLUX.1-Kontext-dev', modes: ['text_to_image','reference_image'], ready: false, hint: '模型状态加载中…' },
  minimax: { label: 'MiniMax Image', modes: ['text_to_image'], ready: false, hint: '模型状态加载中…' } };
const CV_MODE_LABEL = { text_to_video: '文生视频', first_frame: '首帧生视频',
  first_last_frame: '首尾帧生视频', reference_image: '参考图生视频' };
const CV_STATUS_LABEL = { pending_confirm: '待确认计费', generating: '生成中',
  succeeded: '已完成', failed: '失败可重试' };

function cvEl(id) { return document.getElementById(id); }
function cvSpec() { const m = CV.kind === 'image' ? CV.imageModels : CV.models; return (m || {})[cvEl('cvModel').value] || {}; }

const CV_DURATION_PRESETS = [5, 10, 15, 20, 30, 45];
function cvDurationRange() {
  const spec = cvSpec();
  return [spec.duration_min || 4, spec.duration_max || 15];
}
function cvSetDuration(v) {
  const [lo, hi] = cvDurationRange();
  CV.duration = Math.max(lo, Math.min(hi, parseInt(v, 10) || 10));
  const val = cvEl('cvDurationVal');
  if (val) { val.value = CV.duration; val.min = lo; val.max = hi;
    val.title = `可直接输入秒数（${lo}–${hi} 秒），回车或失焦生效`; }
  const box = cvEl('cvDuration');
  if (box) {
    box.querySelectorAll('[data-cdur-preset]').forEach(b =>
      b.classList.toggle('on', parseInt(b.dataset.cdurPreset, 10) === CV.duration));
    box.querySelectorAll('[data-cdur-step]').forEach(b => {
      const step = parseInt(b.dataset.cdurStep, 10);
      b.disabled = step < 0 ? CV.duration <= lo : CV.duration >= hi;
    });
  }
}
function cvPaintDuration() {
  const [lo, hi] = cvDurationRange();
  const presets = CV_DURATION_PRESETS.filter(d => d >= lo && d <= hi);
  if (!presets.includes(hi)) presets.push(hi);
  const box = cvEl('cvDurationPresets');
  if (box) box.innerHTML = presets.map(d =>
    `<button type="button" class="cdur-chip" data-cdur-preset="${d}">${d}s</button>`).join('');
  cvSetDuration(CV.duration);
}

function cvSyncOptions() {
  const spec = cvSpec();
  const modeSel = cvEl('cvMode');
  const wantModes = CV.kind === 'image'
    ? [['text_to_image', '文生图'], ['reference_image', '参考图生图']]
    : Object.entries(CV_MODE_LABEL);
  if ([...modeSel.options].map(o => o.value).join() !== wantModes.map(x => x[0]).join()) {
    modeSel.innerHTML = wantModes.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
  }
  cvEl('cvDuration').style.display = CV.kind === 'image' ? 'none' : '';
  cvEl('cvResolution').style.display = CV.kind === 'image' ? 'none' : '';
  cvEl('mainInput').placeholder = CV.kind === 'image'
    ? '写图片提示词，如：3D国漫半写实，橘猫坐在窗边看海。点 ＋ 可上传参考图'
    : '写视频提示词，如：一只橘猫坐在窗边看海，镜头缓推，海浪声。点 ＋ 可上传首帧/参考图';
  [...modeSel.options].forEach(o => {
    o.disabled = !(spec.modes || []).includes(o.value);
  });
  if (modeSel.selectedOptions[0] && modeSel.selectedOptions[0].disabled) {
    modeSel.value = (spec.modes || ['text_to_video'])[0];
  }
  cvPaintDuration();  // 预设档位按模型范围过滤，当前值自动夹紧
  const res = cvEl('cvResolution');
  const resolutions = spec.resolutions || ['720P'];
  const savedR = CV.resChosen[cvEl('cvModel').value];
  const defaultR = spec.default_resolution ||
    (cvEl('cvModel').value === 'seedance-2.5' ? '480P' : '720P');
  res.innerHTML = resolutions.map(r => `<option>${r}</option>`).join('');
  res.value = resolutions.includes(savedR) ? savedR
    : (resolutions.includes(defaultR) ? defaultR : resolutions[0]);
  const hint = cvEl('cvHint');
  const hintText = [CV.loadError,
    PAID_ENABLED ? '' : '该账号未开通付费功能：付费模型已禁用，Muse ¥0 仍可用，请联系管理员开通',
    spec.hint].filter(Boolean).join('；');
  hint.style.display = hintText ? 'block' : 'none';
  hint.textContent = hintText;
  cvPreview();
}

function cvParams() {
  return { prompt: (cvEl('mainInput').value || '').trim(),
    model: cvEl('cvModel').value, mode: cvEl('cvMode').value,
    duration: CV.duration || 10,
    aspect: cvEl('cvAspect').value, resolution: cvEl('cvResolution').value,
    image_count: CV.files.length };
}

async function cvPreview(showDetail) {
  const el = cvEl('cvPrice');
  if (!el) return;
  if (showDetail) { el.textContent = '预览中…'; await initCreateVideo(); }
  try {
    const p = await api(CV.kind === 'image' ? '/api/create-image/preview' : '/api/create-video/preview',
      { method: 'POST', body: JSON.stringify(cvParams()) });
    const detail = CV.kind === 'image'
      ? `${p.label} · ${cvEl('cvAspect').value} · ¥${p.unit_price}/张`
      : `${p.label} · ${CV_MODE_LABEL[p.mode] || p.mode} · ${p.aspect} · ${p.duration}秒 · ${p.resolution} · ¥${p.unit_price_per_second}/秒`;
    el.textContent = p.estimated_cost === 0 ? '¥0'
      : `约 ¥${p.estimated_cost.toFixed(2)}${p.price_estimated ? '（估算）' : ''}`;
    el.title = detail + '，确认计费后才生成';
    if (showDetail) notify(p.ready ? `价格预览：${detail}，预计 ${el.textContent}`
      : `价格预览：${detail}，预计 ${el.textContent}；但${p.hint || '该模型未配置'}`);
    if (p.paid_allowed === false) setPaidEnabled(false);
    else if (p.paid_allowed === true) setPaidEnabled(true);
    if (!p.ready && p.hint) { const h = cvEl('cvHint'); h.style.display = 'block'; h.textContent = p.hint; }
    if (p.paid_allowed === false && cvParams().model !== 'muse') {
      const h = cvEl('cvHint'); h.style.display = 'block'; h.textContent = PAID_DENIED_MSG;
      if (showDetail) notify(PAID_DENIED_MSG);
    }
  } catch (e) {
    el.textContent = '价格预览';
    el.title = '点击重试：' + e.message;
    if (showDetail) notify('价格预览失败：' + e.message + '（确认后端已重启到最新版）');
  }
}

function cvPaintThumbs() {
  const box = cvEl('cvThumbs');
  box.style.display = CV.files.length ? 'flex' : 'none';
  box.innerHTML = CV.files.map((f, i) =>
    `<span style="position:relative;display:inline-block">
       <img src="${URL.createObjectURL(f)}" style="width:64px;height:64px;object-fit:contain;border-radius:8px">
       <button data-cv-del="${i}" title="删除" style="position:absolute;top:-6px;right:-6px;border-radius:50%;width:20px;height:20px;border:none;cursor:pointer">×</button>
       <span style="position:absolute;left:4px;bottom:4px;font-size:10px;background:rgba(0,0,0,.6);color:#fff;padding:1px 5px;border-radius:4px">${i + 1}</span>
     </span>`).join('');
  box.querySelectorAll('[data-cv-del]').forEach(b => b.onclick = () => {
    CV.files.splice(parseInt(b.dataset.cvDel, 10), 1); cvPaintThumbs(); cvPreview();
  });
}

async function cvPaintRecords() {
  const box = cvEl('cvResults');
  if (!box) return;
  let list = [];
  try { list = await api('/api/create-video/records') || []; }
  catch (e) { box.innerHTML = ''; return; }
  if (!list.length) {
    box.innerHTML = '<div class="hint" style="text-align:center;padding:14px 0">还没有创作记录。写一句提示词，选 Muse（¥0）或付费模型，点 ↑ 生成第一条。</div>';
    return;
  }
  box.innerHTML = '<h3 style="margin:0 0 12px">我的创作</h3>' +
    '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px">' +
    list.map(r => {
    const when = new Date((r.created_at || 0) * 1000).toLocaleString();
    const cost = r.estimated_cost === 0 ? '¥0' : `¥${Number(r.estimated_cost).toFixed(2)}${r.price_estimated ? '（估算）' : ''}`;
    const st = CV_STATUS_LABEL[r.status] || r.status;
    const task = r.task_status ? ` · 队列 ${esc(r.task_status)}` : '';
    const media = r.status === 'succeeded' && r.output_path
      ? (r.kind === 'image'
        ? `<img style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:10px;background:#000"
             src="/api/create-video/records/${r.id}/file?kind=output">`
        : `<video controls preload="metadata" style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:10px;background:#000"
           src="/api/create-video/records/${r.id}/file?kind=output"></video>`)
      : `<div style="width:100%;aspect-ratio:16/9;border-radius:10px;background:rgba(255,255,255,.05);
           display:flex;align-items:center;justify-content:center;color:#9fb3c8;font-size:13px">
           ${r.status === 'generating' ? '⏳ 生成中…' : r.status === 'failed' ? '⚠️ 生成失败' : '待生成'}</div>`;
    const err = r.error ? `<div style="color:#ffb4ab;font-size:12px;margin-top:6px">${esc(r.error)}</div>` : '';
    const imgs = (r.images || []).map((_, i) =>
      `<img src="/api/create-video/records/${r.id}/file?kind=image&index=${i}"
         style="width:36px;height:36px;object-fit:contain;border-radius:6px">`).join(' ');
    return `<div class="panel-box">
      ${media}
      <div style="margin:8px 0 4px;font-size:13px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${esc(r.prompt)}</div>
      <div style="font-size:11.5px;color:#9fb3c8;line-height:1.7">
        ${r.kind === 'image' ? '图片' : '视频'} · ${esc(((r.kind === 'image' ? CV.imageModels : CV.models) || {})[r.model]?.label || r.model)} · ${CV_MODE_LABEL[r.mode] || ({text_to_image:'文生图',reference_image:'参考图生图'})[r.mode] || r.mode}<br>
        ${esc(r.aspect)}${r.kind === 'image' ? '' : ' · ' + r.duration + '秒 · ' + esc(r.resolution)} · ${cost} · ${st}${task}${r.attached ? ' · 已挂 ' + esc(r.attached.project_id) : ''}<br>${when}
      </div>
      ${r.instruction ? `<div style="color:#c4b5fd;font-size:12px;margin-top:6px">修改意见（最高优先级）：${esc(r.instruction)}</div>` : ''}
      ${r.parent_id ? `<div style="color:#9fb3c8;font-size:11.5px;margin-top:4px">由 ${esc(r.parent_id)} 重新生成，旧片保留</div>` : ''}
      ${imgs ? `<div style="display:flex;gap:6px;margin-top:6px">${imgs}</div>` : ''}
      ${err}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">
        ${r.status === 'succeeded' ? `<a class="btn btn-ghost btn-sm" href="/api/create-video/records/${r.id}/file?kind=output&download=1">⬇ 下载</a>
        <button class="btn btn-primary btn-sm" data-cv-attach="${r.id}" data-cv-kind="${r.kind || 'video'}">挂到项目</button>` : ''}
        ${(r.kind || 'video') === 'video' && r.status !== 'generating' ? `<button class="btn btn-primary btn-sm" data-cv-regen="${r.id}">重新生成</button>` : ''}
        <button class="btn btn-ghost btn-sm" data-cv-reuse="${r.id}">复用提示词</button>
        ${r.status !== 'generating' ? `<button class="btn btn-ghost btn-sm" data-cv-delrec="${r.id}" style="color:#ff9d94">删除</button>` : ''}
      </div></div>`;
  }).join('') + '</div>';
  box.querySelectorAll('[data-cv-attach]').forEach(b => b.onclick = () => {
    if (window.__attachCreation) window.__attachCreation(b.dataset.cvAttach, b.dataset.cvKind, cvPaintRecords);
  });
  box.querySelectorAll('[data-cv-regen]').forEach(b => b.onclick = async () => {
    const r = list.find(x => x.id === b.dataset.cvRegen);
    if (!r) return;
    const isMuse = r.model === 'muse';
    const modelLabel = ((CV.models || {})[r.model] || {}).label || r.model;
    const cost = r.estimated_cost === 0 ? '￥0'
      : '￥' + Number(r.estimated_cost).toFixed(2) + (r.price_estimated ? '（估算）' : '');
    const v = await appForm({
      title: '重新生成视频', okText: isMuse ? '建任务生成' : '确认计费生成',
      sub: modelLabel + ' · ' + (CV_MODE_LABEL[r.mode] || r.mode) + ' · ' +
        r.aspect + ' · ' + r.duration + '秒 · ' + r.resolution + ' · ' + cost +
        ' · 参考图 ' + (r.images || []).length + ' 张挂载不变 · 新记录生成，旧片保留',
      fields: [
        { key: 'prompt', label: '提示词（可编辑）', type: 'textarea',
          value: r.prompt || '', placeholder: '原提示词，可直接修改' },
        { key: 'instruction', label: '修改意见（可选，最高优先级）',
          type: 'textarea', value: r.instruction || '',
          placeholder: '如：镜头再慢一点 / 不要有人物\n留空 = 只按上面提示词生成',
          hint: '意见作为最高优先级硬约束拼在生成提示词顶部，Muse 队列卡上可核对' }],
      validate: x => x.prompt ? '' : '提示词不能为空' });
    if (!v) return;
    if (!isMuse && !(await appConfirm({ title: '确认计费重新生成',
      rows: [{ label: '模型', value: modelLabel },
        { label: '规格', value: r.duration + '秒 · ' + r.resolution },
        { label: '预计费用', value: cost, tone: 'cost' }],
      note: '确认后立即调用生成新记录，旧片保留。',
      okText: '确认计费' }))) return;
    b.disabled = true;
    try {
      const rec = await api(`/api/create-video/records/${r.id}/regenerate`,
        { method: 'POST', body: JSON.stringify({ prompt: v.prompt,
          instruction: (v.instruction || '').trim(), confirm: !isMuse }) });
      notify(isMuse ? '已建 Muse 重新生成任务，旧片保留' : '已提交重新生成，旧片保留');
      cvPaintRecords(); cvPoll();
    } catch (e) { notify('重新生成失败：' + e.message); b.disabled = false; }
  });
  box.querySelectorAll('[data-cv-reuse]').forEach(b => b.onclick = () => {
    const r = list.find(x => x.id === b.dataset.cvReuse);
    if (!r) return;
    cvEl('mainInput').value = r.prompt;
    CV.kind = r.kind || 'video';
    if (cvEl('cvKind')) cvEl('cvKind').value = CV.kind;
    cvFillModels();
    if (r.model !== 'muse' && !PAID_ENABLED) {
      cvEl('cvModel').value = 'muse'; cvSyncOptions();
      notify('原记录是付费模型，该账号未开通付费功能，已切回 Muse ¥0');
    } else if ((CV.kind === 'image' ? CV.imageModels : CV.models)[r.model]) { cvEl('cvModel').value = r.model; cvRememberModel(); cvSyncOptions(); }
    cvEl('cvMode').value = r.mode;
    cvEl('cvAspect').value = r.aspect;
    if (r.duration) cvSetDuration(r.duration);
    if ([...cvEl('cvResolution').options].some(o => o.value === r.resolution)) {
      cvEl('cvResolution').value = r.resolution;
      cvRememberResolution();
    }
    cvPreview();
    cvEl('mainInput').focus();
    window.scrollTo({ top: 0, behavior: 'smooth' });
    notify('已填回输入框，改完点 ↑ 重新生成（参考图需重新上传）');
  });
  box.querySelectorAll('[data-cv-delrec]').forEach(b => b.onclick = async () => {
    const ok = await appConfirm({ title: '删除这条创作', icon: '🗑️',
      message: '记录和视频文件会一并删除，不能恢复。',
      okText: '删除', cancelText: '取消' });
    if (!ok) return;
    try {
      await api(`/api/create-video/records/${b.dataset.cvDelrec}`, { method: 'DELETE' });
      notify('已删除'); cvPaintRecords();
    } catch (e) { notify('删除失败：' + e.message); }
  });
  if (list.some(r => r.status === 'generating')) cvPoll();
}

function cvPoll() {
  if (CV.timer) return;
  CV.timer = setInterval(async () => {
    const box = cvEl('cvResults');
    if (!box || !box.offsetParent) return;
    await cvPaintRecords();
    try {
      const list = await api('/api/create-video/records') || [];
      if (!list.some(r => r.status === 'generating')) {
        clearInterval(CV.timer); CV.timer = null;
      }
    } catch (e) { /* 下轮再试 */ }
  }, 6000);
}

async function cvSend() {
  const p = cvParams();
  if (!p.prompt) { notify(CV.kind === 'image' ? '先写图片提示词' : '先写视频提示词'); cvEl('mainInput').focus(); return; }
  if (p.model !== 'muse' && !PAID_ENABLED) { notify(PAID_DENIED_MSG); return; }
  let price;
  try {
    price = await api(CV.kind === 'image' ? '/api/create-image/preview' : '/api/create-video/preview',
      { method: 'POST', body: JSON.stringify(p) });
  } catch (e) { notify(e.message); return; }
  if (price.paid_allowed === false && p.model !== 'muse') {
    setPaidEnabled(false); cvFillModels(); cvSyncOptions();
    notify(PAID_DENIED_MSG); return;
  }
  if (!price.ready) { notify(price.hint || '该模型未配置'); return; }
  if (price.model && price.model !== p.model) {
    notify('通道不一致：选的是 ' + p.model + '，预览返回 ' + price.model + '，已取消提交，请重新选择'); return;
  }
  // 是否走 Muse 只看选的通道，不看价格：MiniMax/Kolors 注册价 ¥0 也不是 Muse
  const isMuse = p.model === 'muse';
  const ok = await appConfirm({
    title: isMuse ? '用 Muse 生成（¥0）'
      : (price.estimated_cost === 0 ? '确认生成（注册价 ¥0）' : '确认计费生成'),
    icon: '🎬',
    rows: CV.kind === 'image'
      ? [{ label: '模型', value: price.label },
         { label: '画幅', value: p.aspect },
         { label: '预计费用', tone: 'cost', value: isMuse ? '¥0（Muse 队列）'
           : '¥' + price.estimated_cost.toFixed(2) + '/张' }]
      : [{ label: '模型', value: price.label },
         { label: '模式', value: CV_MODE_LABEL[p.mode] },
         { label: '规格', value: p.aspect + ' · ' + p.duration + '秒 · ' + p.resolution },
         { label: '预计费用', tone: 'cost', value: isMuse ? '¥0（Muse 队列）'
           : '¥' + price.estimated_cost.toFixed(2) +
             (price.price_estimated ? '（token 换算估算）' : '') +
             '（¥' + price.unit_price_per_second + '/秒）' }],
    note: isMuse ? '建 Muse 队列任务，巡检自动生成回写，不花钱。'
      : '确认后立即调用 ' + price.label + ' 生成，不走 Muse 队列。',
    okText: isMuse ? '建任务生成' : (price.estimated_cost === 0 ? '确认生成' : '确认计费'),
    cancelText: '取消' });
  if (!ok) return;
  if (cvEl('cvModel').value !== p.model) { notify('通道已变更，请重新确认生成'); return; }
  const fd = new FormData();
  Object.entries(p).forEach(([k, v]) => { if (k !== 'image_count') fd.append(k, v); });
  CV.files.forEach(f => fd.append('files', f));
  try {
    const res = await fetch(CV.kind === 'image' ? '/api/create-image/records' : '/api/create-video/records', { method: 'POST', body: fd });
    const rec = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(rec.detail || (res.status + ' ' + res.statusText));
    await api(`/api/create-video/records/${rec.id}/confirm`, { method: 'POST' });
    notify(p.model === 'muse' ? '已建 Muse 任务，巡检生成后在下方出现' : '已提交生成，下方看进度');
    CV.files = []; cvPaintThumbs(); cvPreview();
    cvPaintRecords(); cvPoll();
  } catch (e) { notify('生成提交失败：' + e.message); }
}

function cvFillModels() {
  const sel = cvEl('cvModel');
  const models = CV.kind === 'image' ? CV.imageModels : CV.models;
  // 手动选过的通道优先（切图片/视频、刷新、重填列表都不覆盖；付费未开通时先显示 Muse，
  // 选择本身保留，开通后重填自动恢复）；没手动选过时图片默认火山 Seedream（付费开通时）
  const chosen = CV.chosen[CV.kind];
  const keep = (models || {})[chosen] ? chosen
    : (CV.kind === 'image' && PAID_ENABLED && (models || {}).volcengine) ? 'volcengine'
    : sel.value;
  sel.innerHTML = Object.entries(models || {})
    .map(([k, s]) => {
      const banned = k !== 'muse' && !PAID_ENABLED;
      return `<option value="${k}"${banned ? ' disabled' : ''}>${esc(s.label)}` +
        `${banned ? '（未开通付费功能）' : (s.ready ? '' : '（未配置）')}</option>`;
    }).join('');
  sel.value = (models || {})[keep] && (keep === 'muse' || PAID_ENABLED) ? keep : 'muse';
}

function cvBind() {
  if (CV.bound || !cvEl('cvModel')) return;
  CV.bound = true;
  if (!CV.models) CV.models = CV_FALLBACK_MODELS;
  if (!CV.imageModels) CV.imageModels = CV_FALLBACK_IMAGE_MODELS;
  cvFillModels();
  cvEl('cvKind').addEventListener('change', e => {
    cvRememberModel();  // 先记下当前类型选的通道，切回来不丢
    CV.kind = e.target.value; cvFillModels(); cvSyncOptions();
    initCreateVideo();
  });
  ['cvModel', 'cvMode', 'cvAspect', 'cvResolution'].forEach(id =>
    cvEl(id).addEventListener('change', () => {
      if (id === 'cvModel') { cvRememberModel(); cvSyncOptions(); }
      else { if (id === 'cvResolution') cvRememberResolution(); cvPreview(); }
    }));
  cvEl('cvDuration').addEventListener('click', e => {
    const preset = e.target.closest('[data-cdur-preset]');
    const step = e.target.closest('[data-cdur-step]');
    if (preset) cvSetDuration(preset.dataset.cdurPreset);
    else if (step && !step.disabled) cvSetDuration(CV.duration + parseInt(step.dataset.cdurStep, 10));
    else return;
    cvPreview();
  });
  const durInput = cvEl('cvDurationVal');
  const applyDurInput = () => {
    const raw = String(durInput.value).trim();
    const n = parseInt(raw, 10);
    const [lo, hi] = cvDurationRange();
    if (!raw || Number.isNaN(n)) { notify(`秒数请输入 ${lo}–${hi} 的整数`); cvSetDuration(CV.duration); return; }
    if (n < lo || n > hi) notify(`该模型时长 ${lo}–${hi} 秒，已调整为 ${Math.max(lo, Math.min(hi, n))} 秒`);
    cvSetDuration(n); cvPreview();
  };
  durInput.addEventListener('change', applyDurInput);
  durInput.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); applyDurInput(); durInput.blur(); } });
  let inputTimer = null;
  cvEl('mainInput').addEventListener('input', () => {
    clearTimeout(inputTimer); inputTimer = setTimeout(() => cvPreview(), 500);
  });
  cvEl('cvPlus').onclick = () => cvEl('cvFiles').click();
  cvEl('cvFiles').onchange = e => {
    const picked = [...e.target.files].filter(f => f.type.startsWith('image/'));
    if (picked.length !== e.target.files.length) notify('只接受图片文件，已忽略非图片');
    CV.files = CV.files.concat(picked);
    e.target.value = '';
    const mode = cvEl('cvMode');
    if (CV.kind === 'image') {
      if (mode.value === 'text_to_image' && CV.files.length) mode.value = 'reference_image';
    } else if (mode.value === 'text_to_video' && CV.files.length) {
      mode.value = CV.files.length >= 2 ? 'reference_image' : 'first_frame';
    }
    if (CV.files.length) notify(`已上传 ${CV.files.length} 张图，模式：${mode.selectedOptions[0].textContent}（首尾帧与参考图互斥）`);
    cvPaintThumbs(); cvPreview();
  };
  cvEl('cvPrice').onclick = () => cvPreview(true);
  cvEl('cvSend').onclick = cvSend;
  cvSyncOptions();
}

async function initCreateVideo() {
  if (!cvEl('cvModel')) return;
  cvBind();
  if (!PAID_STATE_LOADED) {
    await refreshPaidState();
    cvFillModels(); cvSyncOptions();
  }
  if (CV.loading || (CV.modelsLoaded && CV.imageModelsLoaded)) return;
  CV.loading = true;
  const [vid, img] = await Promise.allSettled([
    api('/api/create-video/models'), api('/api/create-image/models')]);
  CV.loading = false;
  const errors = [];
  if (vid.status === 'fulfilled' && vid.value.models) { CV.models = vid.value.models; CV.modelsLoaded = true; }
  else errors.push('视频模型列表加载失败');
  if (img.status === 'fulfilled' && img.value.models) { CV.imageModels = img.value.models; CV.imageModelsLoaded = true; }
  else errors.push('图片模型列表加载失败');
  CV.loadError = errors.length
    ? errors.join('、') + '（付费模型先按兜底列表显示，配置状态以重启后端后为准；点「价格预览」可重试）' : '';
  cvFillModels(); cvSyncOptions(); cvPaintRecords();
}
