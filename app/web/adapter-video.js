/* video：/video独立页（架构拆分3c自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；videoLanding供adapter-init.js残余尾部调用，须排在其前。 */
/* /video 项目化视频生成页：同壳/同登录，只留项目列表+图片管理+逐段生成。
   提示词写「图1=C01」或图片名/编码，生成时自动挂项目图片作参考图。 */
const VP = { projects: [], pid: null, detail: null, models: {},
             aspects: ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'],
             editing: null, preview: null, sig: '', timer: null };
const vpEl = id => document.getElementById(id);
const vpStatus = s => ({
  draft: ['草稿', '#9aa3b2'], queued: ['排队中', '#e8c15a'],
  generating: ['生成中', '#7db4ff'], succeeded: ['已完成', '#4ff1c1'],
  failed: ['失败', '#ff8a8e'], unknown: ['⚠ 状态不明', '#ff8a8e'],
}[s] || [s, '#9aa3b2']);
const vpMoney = v => '¥' + Number(v || 0).toFixed(2);

function applyVideoChrome() {
  if (!VIDEO_MODE) return;
  document.title = '视频生成';
  document.body.classList.add('video-mode');
  // 去掉最左应用导航列：项目列表即左列；账号/退出走顶部右头像菜单
  const sidebar = document.querySelector('.sidebar');
  if (sidebar) sidebar.style.display = 'none';
  const tabbar = document.querySelector('.tabbar');
  if (tabbar) tabbar.style.display = 'none';
  if (!document.getElementById('page-video')) {
    const sec = document.createElement('section');
    sec.className = 'page active';
    sec.id = 'page-video';
    sec.innerHTML = '<div id="videoBody" style="max-width:none;width:100%;box-sizing:border-box;' +
      'margin:0 auto;padding:14px 18px 48px"></div>';
    const content = document.getElementById('content') || document.body;
    content.appendChild(sec);
  }
  document.querySelectorAll('.page').forEach(pg =>
    pg.classList.toggle('active', pg.id === 'page-video'));
  const tb = document.getElementById('tbTitle');
  if (tb) tb.textContent = '视频生成';
}

async function videoLanding() {
  if (!VIDEO_MODE) return;
  applyVideoChrome();
  await refreshPaidState();
  try {
    const m = await api('/api/video/models');
    VP.models = m.models || {}; VP.aspects = m.aspects || VP.aspects;
    if (m.paid_allowed === false) setPaidEnabled(false);
    const list = await api('/api/video/projects');
    VP.projects = list.projects || [];
    if (!VP.pid) VP.pid = localStorage.getItem('vpPid') || null;
    if (!VP.pid || !VP.projects.some(p => p.id === VP.pid)) {
      VP.pid = VP.projects.length ? VP.projects[0].id : null;
    }
    if (VP.pid) localStorage.setItem('vpPid', VP.pid);
    VP.detail = VP.pid
      ? await api('/api/video/projects/' + encodeURIComponent(VP.pid))
      : null;
  } catch (e) {
    if (!NEED_LOGIN) notify('加载失败：' + e.message);
    VP.projects = []; VP.detail = null;
  }
  paintVideoPage();
}
window.__videoLanding = videoLanding;

function vpModelOptions(sel) {
  // /video 只用 Seedance 2.5（Ciyuan）：下拉只剩一项，明示模型
  const s = VP.models['seedance-2.5'] || {};
  const note = !PAID_ENABLED ? '（付费未开通）'
    : (s.ready === false ? '（未配置）' : '');
  return '<option value="seedance-2.5" selected>' +
    esc(s.label || 'Seedance 2.5（Ciyuan）') + note + '</option>';
}
function vpResOptions(model, sel) {
  const spec = VP.models[model] || {};
  return (spec.resolutions || ['480P', '720P']).map(r => {
    const unit = (spec.price_per_second || {})[r];
    const price = unit != null ? vpMoney(unit) + '/秒' : '';
    return '<option value="' + r + '"' + (r === (sel || '480P') ? ' selected' : '') +
      '>' + r + (price ? ' · ' + price : '') + '</option>';
  }).join('');
}
function vpAspectOptions(sel) {
  return VP.aspects.map(a => '<option value="' + a + '"' +
    (a === sel ? ' selected' : '') + '>' + a + '</option>').join('');
}

function paintVideoPage() {
  const body = vpEl('videoBody');
  if (!body) return;
  const proj = VP.detail && VP.detail.project;
  const model = 'seedance-2.5';
  const res = localStorage.getItem('vpResolution') || '480P';
  const aspect = (proj && proj.aspect) || '9:16';
  let h = '<h2 style="margin:4px 0 4px">🎬 视频生成</h2>' +
    '<div style="color:var(--txt2);font-size:13px;margin-bottom:16px">' +
    '建项目 → 上传参考图片（命名如 C01_张佳琳.jpg）→ 一段一段粘贴提示词生成；' +
    '提示词里写「图1=C01」或直接写图片名/编码，自动挂图。</div>';
  // 左侧项目列表 + 右侧项目详情（图片/生成/已生成视频）
  h += '<div style="display:flex;gap:16px;align-items:flex-start">' +
    '<aside class="card" style="width:260px;flex:none;padding:14px;' +
    'position:sticky;top:14px">' +
    '<div style="display:flex;align-items:center;gap:8px">' +
    '<b>项目列表</b><button class="btn btn-primary btn-sm" ' +
    'data-vp-new="1" style="margin-left:auto">＋ 新建项目</button></div>' +
    (VP.projects.length ? VP.projects.map(p =>
      '<button class="btn ' + (p.id === VP.pid ? 'btn-primary' : 'btn-ghost') +
      '" data-vp-proj="' + esc(p.id) + '" style="display:block;width:100%;' +
      'text-align:left;margin-top:10px">' + esc(projLabel(p)) +
      '<br><span style="font-size:12px;opacity:.85">图 ' + p.image_count +
      ' · 段 ' + p.done_count + '/' + p.segment_count +
      ' 已完成</span></button>').join('')
      : '<div style="color:var(--txt2);margin-top:12px">' +
        '还没有项目，点「新建项目」开始。</div>') +
    '</aside><div style="flex:1;min-width:0">';
  if (!proj) {
    h += '<div class="card" style="padding:28px;text-align:center">' +
      '<div style="font-size:16px;font-weight:700;margin-bottom:8px">' +
      '先新建一个项目</div><div style="color:var(--txt2);margin-bottom:16px">' +
      '建好后在这里上传图片、逐段生成，并查看已生成视频。</div>' +
      '<button class="btn btn-primary" data-vp-new="1">＋ 新建项目</button></div>' +
      '</div></div>';
    body.innerHTML = h;
    bindVideoPage();
    return;
  }
  h += '<div class="card" style="padding:14px;margin-bottom:14px;' +
    'display:flex;gap:8px;align-items:center;flex-wrap:wrap">' +
    '<b style="font-size:17px">' + esc(projLabel(proj)) + '</b>' +
    '<span style="margin-left:auto;display:flex;gap:6px;align-items:center">' +
    '<label style="font-size:12px;color:var(--txt2)">画幅</label>' +
    '<select class="select" id="vpProjAspect">' + vpAspectOptions(proj.aspect) + '</select>' +
    '<button class="btn btn-ghost btn-sm" id="vpRenameProj">重命名</button>' +
    '<button class="btn btn-ghost btn-sm" id="vpDelProj">删除项目</button></span></div>';
  const dis = '';
  const noProj = '先新建/选择项目后可用。';
  // ② 图片管理（无项目也常显，禁用空状态）
  const images = (VP.detail && VP.detail.images) || [];
  h += '<div class="card" style="padding:14px;margin-bottom:14px">' +
    '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">' +
    '<b>项目图片</b><span style="color:var(--txt2);font-size:12px">' +
    '文件名即资产名，如 C01_张佳琳.jpg / S01_麻将室.jpg；jpg/png/webp，单张≤30MB</span>' +
    '<span style="margin-left:auto"><input type="file" id="vpFiles" ' +
    'accept=".jpg,.jpeg,.png,.webp" multiple' + dis + '> ' +
    '<button class="btn btn-primary btn-sm" id="vpUpload"' + dis + '>上传图片</button></span></div>' +
    (images.length
      ? '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin-top:12px">' +
        images.map(im =>
          '<div style="border:1px solid var(--line);border-radius:10px;overflow:hidden">' +
          '<img src="/api/video/projects/' + encodeURIComponent(VP.pid) +
          '/images/' + encodeURIComponent(im.name) + '/file?v=' + im.mtime +
          '" style="width:100%;aspect-ratio:4/3;object-fit:contain;background:var(--panel2,#111);display:block" loading="lazy">' +
          '<div style="padding:6px 8px;font-size:12px;word-break:break-all">' + esc(im.name) + '</div>' +
          '<div style="display:flex;gap:6px;padding:0 8px 8px">' +
          '<button class="btn btn-ghost btn-sm" data-vp-img-rename="' + esc(im.name) + '">重命名</button>' +
          '<button class="btn btn-ghost btn-sm" data-vp-img-del="' + esc(im.name) + '">删除</button>' +
          '</div></div>').join('') + '</div>'
      : '<div style="color:var(--txt2);margin-top:10px">' + (proj ? '还没有图片，先上传人物/场景/道具参考图。' : noProj) + '</div>') +
    '</div>';
  // ③ 视频生成
  h += '<div class="card" style="padding:14px;margin-bottom:14px">' +
    '<b>视频生成</b>' +
    '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:end">' +
    '<label style="font-size:12px;color:var(--txt2)">段标题<br>' +
    '<input class="input" id="vpTitle" placeholder="如 段1 掀桌" style="width:150px"' + dis + '></label>' +
    '<label style="font-size:12px;color:var(--txt2)">模型<br>' +
    '<select class="select" id="vpModel"' + dis + '>' + vpModelOptions(model) + '</select></label>' +
    '<label style="font-size:12px;color:var(--txt2)">时长(秒)<br>' +
    '<input class="input" id="vpDuration" type="number" step="0.1" min="4" max="30" value="10" style="width:90px"' + dis + '></label>' +
    '<label style="font-size:12px;color:var(--txt2)">分辨率<br>' +
    '<select class="select" id="vpResolution"' + dis + '>' + vpResOptions(model, res) + '</select></label>' +
    '<label style="font-size:12px;color:var(--txt2)">画幅<br>' +
    '<select class="select" id="vpAspect"' + dis + '>' + vpAspectOptions(aspect) + '</select></label>' +
    '</div>' +
    '<textarea class="input" id="vpPrompt" rows="7" style="width:100%;box-sizing:border-box;margin-top:10px" ' +
    'placeholder="粘贴本段提示词。挂图写法：上传素材：图1=C01、图2=S01（或正文直接写 C01 / 张佳琳）"' + dis + '></textarea>' +
    '<div id="vpPreview" style="font-size:12.5px;color:var(--txt2);margin-top:8px">' +
    (proj ? '填提示词后这里显示将挂载的图片与价格。' : noProj) + '</div>' +
    '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">' +
    '<button class="btn btn-ghost" id="vpAdd"' + dis + '>添加为一段</button>' +
    '<button class="btn btn-primary" id="vpAddGen"' + dis + '>添加并生成</button>' +
    '<button class="btn btn-ghost" id="vpBatchToggle"' + dis + '>批量粘贴整份拆段</button>' +
    '<button class="btn btn-ghost" id="vpGenAll" style="margin-left:auto"' + dis + '>生成全部未完成</button>' +
    '</div>' +
    '<div id="vpBatchBox" style="display:none;margin-top:10px">' +
    '<textarea class="input" id="vpBatchText" rows="9" style="width:100%;box-sizing:border-box" ' +
    'placeholder="粘贴整份段提示词（场/段标题 + 上传素材 + 分镜，纯文本格式也可），自动拆成多段草稿"' + dis + '></textarea>' +
    '<button class="btn btn-primary btn-sm" id="vpBatchParse" style="margin-top:8px"' + dis + '>拆段并添加</button>' +
    '<span style="color:var(--txt2);font-size:12px;margin-left:8px">用 Seedance 2.5（Ciyuan）/上方分辨率/画幅建草稿，逐段确认生成</span></div>' +
    '</div>' +
    '<h3 style="margin:18px 0 10px">已生成视频 / 段列表</h3>' +
    '<div id="vpSegList"></div></div></div>';
  body.innerHTML = h;
  bindVideoPage();
  paintVideoSegments();
  vpRefreshPreview();
}

function vpSegCard(s) {
  const [label, color] = vpStatus(s.status);
  const active = s.status === 'generating' || s.status === 'queued';
  const spec = VP.models[s.model] || {};
  let h = '<div class="card" data-vp-seg="' + esc(s.id) +
    '" style="padding:12px 14px;margin-bottom:10px">' +
    '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">' +
    '<b>' + esc(s.title || s.id) + '</b>' +
    '<span style="color:' + color + ';font-size:12.5px;font-weight:600">' + label +
    (active && s.elapsed_seconds ? ' · 已用时 ' + s.elapsed_seconds + 's' : '') +
    (s.status === 'generating' && s.charged ? ' · 已扣费' : '') + '</span>' +
    '<span style="color:var(--txt2);font-size:12px">' +
    esc(spec.label || s.model) + ' · ' + esc(s.resolution) + ' · ' +
    s.duration + 's · ' + esc(s.aspect) + ' · ' +
    vpMoney(s.estimated_cost) + '</span>' +
    '<span style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">' +
    (s.has_output ? '<a class="btn btn-ghost btn-sm" href="/api/video/projects/' +
      encodeURIComponent(VP.pid) + '/segments/' + encodeURIComponent(s.id) +
      '/file?download=1">⬇ 下载</a>' : '') +
    '<button class="btn btn-ghost btn-sm" data-vp-edit="' + esc(s.id) + '"' +
    (active ? ' disabled' : '') + '>编辑</button>' +
    '<button class="btn btn-primary btn-sm" data-vp-gen="' + esc(s.id) + '"' +
    (active || s.status === 'unknown' ? ' disabled' : '') + '>' +
    (s.status === 'succeeded' ? '重新生成' : '生成本段') + '</button>' +
    (s.status === 'unknown'
      ? '<button class="btn btn-ghost btn-sm" data-vp-resolve="' + esc(s.id) +
        '">已核对，解除拦截</button>' : '') +
    '<button class="btn btn-ghost btn-sm" data-vp-del="' + esc(s.id) + '"' +
    (active ? ' disabled' : '') + '>删除</button></span></div>';
  if (s.model_notice) {
    h += '<div style="font-size:12.5px;color:#e8c15a;margin-top:6px">⚠ ' +
      esc(s.model_notice) + '</div>';
  }
  if (s.refs && s.refs.length) {
    h += '<div style="font-size:12px;color:var(--txt2);margin-top:6px">挂图：' +
      s.refs.map((r, i) => '图' + (i + 1) + '=' + esc(r)).join('、') + '</div>';
  }
  if (s.missing && s.missing.length) {
    h += '<div style="font-size:12px;color:#ff8a8e;margin-top:4px">缺图：' +
      esc(s.missing.join('、')) + '（先上传同名/同编码图片）</div>';
  }
  (s.warnings || []).forEach(w => {
    h += '<div style="font-size:12px;color:#e8c15a;margin-top:4px">⚠ ' +
      esc(w) + '</div>';
  });
  if (s.provider_task_id) {
    h += '<div style="font-size:11.5px;color:var(--txt2);margin-top:4px">' +
      '平台任务 ' + esc(s.provider_task_id) +
      (s.provider_status ? ' · ' + esc(s.provider_status) : '') + '</div>';
  }
  if (s.error) {
    h += '<div style="font-size:12.5px;color:#ff8a8e;margin-top:6px">' +
      esc(s.error) + '</div>';
  }
  if (s.has_output) {
    h += '<video controls preload="metadata" style="width:100%;max-height:420px;' +
      'margin-top:10px;border-radius:10px;background:#000" src="/api/video/projects/' +
      encodeURIComponent(VP.pid) + '/segments/' + encodeURIComponent(s.id) +
      '/file?v=' + s.version + '"></video>';
  }
  h += '<details style="margin-top:8px"><summary style="cursor:pointer;' +
    'font-size:12px;color:var(--txt2)">提示词</summary>' +
    '<pre style="white-space:pre-wrap;font-size:12px;color:var(--txt2)">' +
    esc(s.prompt) + '</pre></details></div>';
  return h;
}

function paintVideoSegments() {
  const box = vpEl('vpSegList');
  if (!box) return;
  if (!VP.detail) {
    box.innerHTML = '<div style="color:var(--txt2);padding:8px 2px">' +
      '先新建/选择项目后，这里显示逐段生成状态与成片。</div>';
    return;
  }
  const segs = VP.detail.segments || [];
  box.innerHTML = segs.length ? segs.map(vpSegCard).join('')
    : '<div style="color:var(--txt2);padding:8px 2px">还没有段，' +
      '在上方粘贴提示词添加，或批量拆段。</div>';
  box.querySelectorAll('[data-vp-gen]').forEach(b =>
    b.onclick = () => vpGenerate(b.dataset.vpGen));
  box.querySelectorAll('[data-vp-edit]').forEach(b =>
    b.onclick = () => vpEditSegment(b.dataset.vpEdit));
  box.querySelectorAll('[data-vp-del]').forEach(b =>
    b.onclick = () => vpDeleteSegment(b.dataset.vpDel));
  box.querySelectorAll('[data-vp-resolve]').forEach(b =>
    b.onclick = () => vpResolve(b.dataset.vpResolve));
  VP.sig = segs.map(s => [s.id, s.status, s.version, s.error,
    s.provider_status].join(':')).join('|');
  vpPoll();
}

function vpPoll() {
  if (VP.timer) { clearTimeout(VP.timer); VP.timer = null; }
  const segs = (VP.detail && VP.detail.segments) || [];
  if (!segs.some(s => s.status === 'generating' || s.status === 'queued')) {
    return;
  }
  VP.timer = setTimeout(async () => {
    try {
      const detail = await api('/api/video/projects/' +
        encodeURIComponent(VP.pid));
      const sig = (detail.segments || []).map(s =>
        [s.id, s.status, s.version, s.error, s.provider_status].join(':')
      ).join('|');
      VP.detail = detail;
      if (sig !== VP.sig) {
        paintVideoSegments();   // 只重绘段列表，不动表单/滚动
      } else {
        // 状态没变只更新用时文字，不闪列表
        (detail.segments || []).forEach(s => {
          const card = document.querySelector(
            '[data-vp-seg="' + s.id + '"]');
          if (card && s.elapsed_seconds) {
            const tag = card.querySelector('span');
            if (tag) tag.textContent = vpStatus(s.status)[0] +
              ' · 已用时 ' + s.elapsed_seconds + 's' +
              (s.charged ? ' · 已扣费' : '');
          }
        });
        vpPoll();
      }
    } catch (e) { vpPoll(); }
  }, 4000);
}

async function vpReloadDetail() {
  VP.detail = await api('/api/video/projects/' + encodeURIComponent(VP.pid));
  const list = await api('/api/video/projects');
  VP.projects = list.projects || [];
}

function vpForm() {
  return { title: vpEl('vpTitle').value.trim(),
           prompt: vpEl('vpPrompt').value,
           model: vpEl('vpModel').value,
           duration: Number(vpEl('vpDuration').value || 10),
           resolution: vpEl('vpResolution').value,
           aspect: vpEl('vpAspect').value };
}

let _vpPreviewTimer = null;
function vpRefreshPreview() {
  const box = vpEl('vpPreview');
  if (!box || !VP.pid) return;
  clearTimeout(_vpPreviewTimer);
  _vpPreviewTimer = setTimeout(async () => {
    const f = vpForm();
    if (!f.prompt.trim()) {
      box.textContent = '填提示词后这里显示将挂载的图片与价格。';
      VP.preview = null; return;
    }
    try {
      const pv = await api('/api/video/projects/' +
        encodeURIComponent(VP.pid) + '/segments/preview',
        { method: 'POST', body: JSON.stringify(f) });
      VP.preview = pv;
      let t = '将挂图：' + (pv.refs.length
        ? pv.refs.map((r, i) => '图' + (i + 1) + '=' + r).join('、')
        : '无（纯文生视频）') +
        ' ｜ ' + pv.label + ' ' + pv.resolution + ' ' + pv.duration +
        's ｜ ' + vpMoney(pv.estimated_cost) +
        (pv.price_estimated ? '（估算）' : '') +
        (pv.duration_note ? ' ｜ ' + pv.duration_note : '');
      if (pv.missing.length) t += ' ｜ ⚠ 缺图：' + pv.missing.join('、');
      (pv.warnings || []).forEach(w => { t += ' ｜ ⚠ ' + w; });
      if (!pv.ready) t += ' ｜ ⚠ ' + pv.hint;
      box.textContent = t;
      box.style.color = pv.missing.length || !pv.ready
        ? '#ff8a8e' : 'var(--txt2)';
    } catch (e) {
      VP.preview = null;
      box.textContent = '⚠ ' + e.message;
      box.style.color = '#ff8a8e';
    }
  }, 350);
}

async function vpConfirmGenerate(seg, pv) {
  const refs = pv && pv.refs && pv.refs.length
    ? pv.refs.map((r, i) => '图' + (i + 1) + '=' + r).join('、')
    : '无（纯文生视频）';
  const cost = vpMoney(pv ? pv.estimated_cost : seg.estimated_cost) +
    (pv && pv.price_estimated ? '（估算）' : '');
  return appConfirm({ icon: '🎬', title: '确认生成本段',
    okText: '确认生成并扣费',
    rows: [{ label: '模型', value: 'Seedance 2.5（Ciyuan）' },
      { label: '规格', value: seg.resolution + ' · ' + seg.duration + 's · ' + seg.aspect },
      { label: '挂图', value: refs },
      { label: '预计费用', value: cost, tone: 'cost' }],
    message: (seg.legacy_model
        ? '⚠ 本段是旧模型（' + seg.model + '），确认后迁移到 ' +
          'Seedance 2.5（Ciyuan）并按新模型计费。\n' : '') +
      (pv && pv.duration_note ? pv.duration_note + '\n' : '') +
      (pv && pv.warnings && pv.warnings.length
        ? '⚠ ' + pv.warnings.join('\n⚠ ') : '') });
}

async function vpGenerate(sid) {
  const seg = (VP.detail.segments || []).find(s => s.id === sid);
  if (!seg) return;
  try {
    const pv = await api('/api/video/projects/' +
      encodeURIComponent(VP.pid) + '/segments/preview',
      { method: 'POST', body: JSON.stringify(
        { ...seg, model: 'seedance-2.5' }) });
    if (pv.missing.length) {
      notify('缺图不能生成：' + pv.missing.join('、')); return;
    }
    if (!await vpConfirmGenerate(seg, pv)) return;
    await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
      '/segments/' + encodeURIComponent(sid) + '/generate',
      { method: 'POST', body: JSON.stringify(
        { confirm: true, model: 'seedance-2.5' }) });
    notify('已提交生成，段卡显示状态');
    await vpReloadDetail(); paintVideoPage();
  } catch (e) { notify('生成失败：' + e.message); }
}

async function vpAddSegment(generate) {
  const f = vpForm();
  if (!f.prompt.trim()) { notify('先粘贴本段提示词'); return; }
  try {
    let seg;
    if (VP.editing) {
      seg = await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
        '/segments/' + encodeURIComponent(VP.editing),
        { method: 'PUT', body: JSON.stringify(f) });
    } else {
      seg = await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
        '/segments', { method: 'POST', body: JSON.stringify(f) });
    }
    VP.editing = null;
    localStorage.setItem('vpResolution', f.resolution);
    await vpReloadDetail();
    if (generate) { paintVideoPage(); await vpGenerate(seg.id); return; }
    notify('已添加为一段（草稿）');
    paintVideoPage();
  } catch (e) { notify('添加失败：' + e.message); }
}

function vpEditSegment(sid) {
  const seg = (VP.detail.segments || []).find(s => s.id === sid);
  if (!seg) return;
  VP.editing = sid;
  vpEl('vpTitle').value = seg.title || '';
  vpEl('vpPrompt').value = seg.prompt || '';
  vpEl('vpModel').value = 'seedance-2.5';
  vpEl('vpResolution').innerHTML =
    vpResOptions('seedance-2.5', seg.resolution);
  if (seg.legacy_model) notify('本段是旧模型（' + seg.model +
    '），保存后迁移到 Seedance 2.5（Ciyuan）');
  vpEl('vpDuration').value = seg.duration;
  vpEl('vpAspect').value = seg.aspect;
  vpEl('vpAdd').textContent = '保存修改';
  vpEl('vpPrompt').scrollIntoView({ block: 'center' });
  vpRefreshPreview();
}

async function vpDeleteSegment(sid) {
  const seg = (VP.detail.segments || []).find(s => s.id === sid);
  if (!await appConfirm({ icon: '🗑', title: '删除本段', danger: true,
    okText: '删除',
    message: '删除段「' + ((seg && seg.title) || sid) +
      '」？成片文件移入项目回收站，可找回。' })) return;
  try {
    await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
      '/segments/' + encodeURIComponent(sid), { method: 'DELETE' });
    await vpReloadDetail(); paintVideoPage();
  } catch (e) { notify('删除失败：' + e.message); }
}

async function vpResolve(sid) {
  if (!await appConfirm({ icon: '⚠', title: '解除状态不明拦截',
    okText: '已核对，解除',
    message: '确认你已在平台后台核对过这段的任务/扣费/退款？' +
      '解除后可重新生成（若平台其实已扣费，重生会再扣一次）。' })) return;
  try {
    await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
      '/segments/' + encodeURIComponent(sid) + '/resolve-unknown',
      { method: 'POST' });
    await vpReloadDetail(); paintVideoPage();
  } catch (e) { notify(e.message); }
}

function bindVideoPage() {
  document.querySelectorAll('[data-vp-proj]').forEach(b =>
    b.onclick = async () => {
      VP.pid = b.dataset.vpProj; VP.editing = null;
      localStorage.setItem('vpPid', VP.pid);
      try { await vpReloadDetail(); } catch (e) { notify(e.message); }
      paintVideoPage();
    });
  document.querySelectorAll('[data-vp-new]').forEach(nb =>
    nb.onclick = async () => {
    const v = await appForm({ icon: '🎬', title: '新建视频项目',
      fields: [
        { key: 'title', label: '项目名称', placeholder: '如 掀桌短剧' },
        { key: 'aspect', label: '画幅', type: 'select', value: '9:16',
          options: VP.aspects.map(a => ({ value: a, label: a })) }],
      validate: x => x.title ? '' : '先填项目名称' });
    if (!v) return;
    try {
      const p = await api('/api/video/projects',
        { method: 'POST', body: JSON.stringify(v) });
      VP.pid = p.id; localStorage.setItem('vpPid', VP.pid);
      await vpReloadDetail(); paintVideoPage();
      notify('项目已建，上传参考图片后逐段生成');
    } catch (e) { notify('新建失败：' + e.message); }
    });
  const rp = vpEl('vpRenameProj');
  if (rp) rp.onclick = async () => {
    const v = await appPrompt({ title: '重命名项目',
      value: VP.detail.project.title });
    if (!v) return;
    try {
      await api('/api/video/projects/' + encodeURIComponent(VP.pid),
        { method: 'PUT', body: JSON.stringify({ title: v }) });
      await vpReloadDetail(); paintVideoPage();
    } catch (e) { notify(e.message); }
  };
  const dp = vpEl('vpDelProj');
  if (dp) dp.onclick = async () => {
    if (!await appConfirm({ icon: '🗑', title: '删除项目', danger: true,
      okText: '删除（软删）',
      message: '删除项目「' + VP.detail.project.title +
        '」？整项目移入回收站（图片/段/成片都在），可恢复。' })) return;
    try {
      await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
        '/delete', { method: 'POST' });
      VP.pid = null; localStorage.removeItem('vpPid');
      await videoLanding();
    } catch (e) { notify(e.message); }
  };
  const pa = vpEl('vpProjAspect');
  if (pa) pa.onchange = async () => {
    try {
      await api('/api/video/projects/' + encodeURIComponent(VP.pid),
        { method: 'PUT', body: JSON.stringify({ aspect: pa.value }) });
      await vpReloadDetail(); paintVideoPage();
    } catch (e) { notify(e.message); }
  };
  const up = vpEl('vpUpload');
  if (up) up.onclick = async () => {
    const files = vpEl('vpFiles').files;
    if (!files || !files.length) { notify('先选择图片文件'); return; }
    const send = async overwrite => {
      const fd = new FormData();
      [...files].forEach(f => fd.append('files', f));
      const res = await fetch('/api/video/projects/' +
        encodeURIComponent(VP.pid) + '/images?overwrite=' +
        (overwrite ? 1 : 0), { method: 'POST', body: fd });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) { const e = new Error(j.detail || res.status);
        e.status = res.status; throw e; }
      return j;
    };
    try {
      let r = await send(false);
      if (r.conflicts && r.conflicts.length) {
        if (await appConfirm({ icon: '⬆️', title: '同名图片已存在',
          okText: '覆盖上传',
          message: '这些图片已存在：' + r.conflicts.join('、') +
            '\n覆盖后段挂图自动用新图。' })) {
          r = await send(true);
        }
      }
      notify('已上传 ' + (r.saved || []).length + ' 张图片');
      await vpReloadDetail(); paintVideoPage();
    } catch (e) {
      if (e.status === 409 && await appConfirm({ icon: '⬆️',
        title: '同名图片已存在', okText: '覆盖上传', message: e.message })) {
        try {
          const r = await send(true);
          notify('已上传 ' + (r.saved || []).length + ' 张图片');
          await vpReloadDetail(); paintVideoPage();
        } catch (e2) { notify('上传失败：' + e2.message); }
      } else notify('上传失败：' + e.message);
    }
  };
  document.querySelectorAll('[data-vp-img-rename]').forEach(b =>
    b.onclick = async () => {
      const v = await appPrompt({ title: '重命名图片',
        value: b.dataset.vpImgRename,
        message: '新文件名即新资产名，段里已挂的引用同步改名' });
      if (!v || v === b.dataset.vpImgRename) return;
      try {
        await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
          '/images/' + encodeURIComponent(b.dataset.vpImgRename),
          { method: 'PUT', body: JSON.stringify({ new_name: v }) });
        await vpReloadDetail(); paintVideoPage();
      } catch (e) { notify(e.message); }
    });
  document.querySelectorAll('[data-vp-img-del]').forEach(b =>
    b.onclick = async () => {
      if (!await appConfirm({ icon: '🗑', title: '删除图片',
        danger: true, okText: '删除',
        message: '删除图片「' + b.dataset.vpImgDel +
          '」？文件移入项目回收站，引用它的段会报缺图。' })) return;
      try {
        await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
          '/images/' + encodeURIComponent(b.dataset.vpImgDel),
          { method: 'DELETE' });
        await vpReloadDetail(); paintVideoPage();
      } catch (e) { notify(e.message); }
    });
  const model = vpEl('vpModel');
  if (model) {
    ['vpPrompt', 'vpTitle'].forEach(id =>
      vpEl(id).addEventListener('input', vpRefreshPreview));
    ['vpDuration', 'vpResolution', 'vpAspect'].forEach(id =>
      vpEl(id).addEventListener('change', vpRefreshPreview));
    vpEl('vpAdd').onclick = () => vpAddSegment(false);
    vpEl('vpAddGen').onclick = () => vpAddSegment(true);
    vpEl('vpBatchToggle').onclick = () => {
      const box = vpEl('vpBatchBox');
      box.style.display = box.style.display === 'none' ? '' : 'none';
    };
    vpEl('vpBatchParse').onclick = async () => {
      const text = vpEl('vpBatchText').value;
      if (!text.trim()) { notify('先粘贴整份段提示词'); return; }
      const f = vpForm();
      try {
        const r = await api('/api/video/projects/' +
          encodeURIComponent(VP.pid) + '/segments/batch-parse',
          { method: 'POST', body: JSON.stringify(
            { text, model: f.model, resolution: f.resolution,
              aspect: f.aspect }) });
        notify('已拆出 ' + r.created.length + ' 段草稿' +
          (r.errors.length ? '，' + r.errors.length + ' 段失败：' +
            r.errors.join('；') : ''));
        await vpReloadDetail(); paintVideoPage();
      } catch (e) { notify('拆段失败：' + e.message); }
    };
    vpEl('vpGenAll').onclick = async () => {
      const todo = (VP.detail.segments || []).filter(s =>
        !['generating', 'queued', 'unknown', 'succeeded']
          .includes(s.status));
      if (!todo.length) { notify('没有未完成的段'); return; }
      const missing = todo.filter(s => s.missing && s.missing.length);
      if (missing.length) {
        notify('有段缺图不能生成：' + missing.map(s =>
          (s.title || s.id) + ' 缺 ' + s.missing.join('、')).join('；'));
        return;
      }
      const legacy = todo.filter(s => s.legacy_model);
      let total = 0;
      try {
        for (const s of todo) {
          const pv = await api('/api/video/projects/' +
            encodeURIComponent(VP.pid) + '/segments/preview',
            { method: 'POST', body: JSON.stringify(
              { ...s, model: 'seedance-2.5' }) });
          total += pv.estimated_cost || 0;
        }
      } catch (e) { notify('预览失败：' + e.message); return; }
      if (!await appConfirm({ icon: '🎬', title: '生成全部未完成',
        okText: '确认排队生成',
        rows: [{ label: '模型', value: 'Seedance 2.5（Ciyuan）' },
          { label: '段数', value: todo.length + ' 段顺序生成' },
          { label: '预计总费用', value: vpMoney(total), tone: 'cost' }],
        message: (legacy.length ? '⚠ 其中 ' + legacy.length +
            ' 段是旧模型，确认后迁移到 Seedance 2.5 并按新模型计费。\n' : '') +
          '生成中段卡显示状态，不要重复提交。' })) return;
      try {
        for (const s of legacy) {
          await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
            '/segments/' + encodeURIComponent(s.id),
            { method: 'PUT', body: JSON.stringify(
              { model: 'seedance-2.5' }) });
        }
        await api('/api/video/projects/' + encodeURIComponent(VP.pid) +
          '/segments/generate-all',
          { method: 'POST', body: JSON.stringify(
            { confirm: true, only_missing: true }) });
        notify('已排队 ' + todo.length + ' 段，顺序生成中');
        await vpReloadDetail(); paintVideoPage();
      } catch (e) { notify('生成全部失败：' + e.message); }
    };
  }
}
