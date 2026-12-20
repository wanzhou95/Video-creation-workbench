/* scenes-boot: scenes/gate/enhance mount/real actions/boot (split 3i, verbatim from adapter.js residual, deindented).
   Classic script order loading; boot IIFE starts at its original position (await reload), timing unchanged. */
/* ---------------- 第 2 步：地点名 / 实景图 ---------------- */
/** 三个接线：地点名写回场景登记.md 对应条目；实景照片真实上传；有图时把占位框换成真图。 */
function bindScenes(root) {
  if (typeof state === 'undefined' || state.step.minsu !== 2) return;

  // 地点名写回 场景登记.md
  root.querySelectorAll('.locs .loc').forEach((card, idx) => {
    const input = card.querySelector('input');
    const ref = PROJ.minsu.refs[idx];
    if (!input || !ref || input.dataset.wired) return;
    input.dataset.wired = '1';
    input.addEventListener('change', async () => {
      try {
        const doc = await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('场景登记')}?ep=${META.episode}`);
        const blocks = String(doc.content).split(/^## /m);
        const out = blocks.map(b => {
          if (!b.startsWith(ref.id + ' ·')) return b;
          return b.replace(/^(- 地点[：:]\s*).*$/m, '$1' + input.value.trim());
        });
        await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('场景登记')}`, {
          method: 'PUT', body: JSON.stringify({ content: out.join('## ') })
        });
        ref.place = input.value.trim();
        notify('地点已写回 场景登记.md');
      } catch (e) { notify('保存失败：' + e.message); }
    });
  });

  // 实景照片上传
  const drop = root.querySelector('.upload');
  if (drop && !drop.dataset.wired) {
    drop.dataset.wired = '1';
    drop.title = '点击上传实景照片（jpg / png / webp）';
    // 复用统一上传（带 category + 上传后自动刷新），避免这里再维护一套
    drop.onclick = () => window.__uploadImages('实景');
    const tag = document.createElement('span');
    tag.className = 'wired-badge';
    tag.textContent = '已接入：真实上传';
    drop.after(tag);
  }

  // 已登记卡片直接渲染真实照片（index s2Minsu 用 ref.src）；未登记照片在下方单独成区

  // 传了照片但没登记是最常见的困惑，这里直接报数（延后一拍，避开首屏渲染时序）
  setTimeout(() => { paintUnregisteredHint(); }, 80);
}

/* ---------------- P2/P3：门禁真实校验 + 分镜写回 ---------------- */
let shotWriteTimer = null;

/** 把 /check 的真实输出渲染进门禁弹窗：ERROR 红 / WARNING 黄，其余原样。 */
function renderGateResult(box, r) {
  const lines = String(r.output || '').split('\n').filter(Boolean);
  const errs = lines.filter(l => /^ERROR/.test(l));
  const warn = lines.filter(l => /^WARNING/.test(l));
  const rest = lines.filter(l => !/^(ERROR|WARNING)/.test(l));
  let body;
  if (!errs.length && !warn.length) {
    body = '<div class="ok-row">✓ 门禁通过 · 0 ERROR / 0 WARNING</div>';
  } else {
    body = '<div class="errbox">' + errs.concat(warn).concat(rest).map(l => {
      const cls = /^ERROR/.test(l) ? 'e' : (/^WARNING/.test(l) ? 'w' : '');
      return '<span class="' + cls + '">' + esc(l) + '</span>';
    }).join('\n') + '</div>';
  }
  box.innerHTML = '<div class="box"><h3>🛡 门禁 · creator_markdown_check.py</h3>' +
    '<div class="sub">项目：' + esc(META ? (projLabel(META) || META.title || '') : '') + ' · ' + errs.length + ' ERROR · 真实校验输出</div>' +
    body +
    '<div class="btn-row"><button class="btn btn-primary btn-sm" onclick="closeGate()">知道了（' + errs.length + ' 个 ERROR）</button>' +
    '<button class="btn btn-ghost btn-sm" onclick="copyGate()">复制</button></div></div>';
}

window.copyGate = function () {
  const spans = document.querySelectorAll('#gateModal .errbox span');
  if (!spans.length) return notify('没有可复制的门禁内容');
  const txt = Array.from(spans).map(x => x.textContent).join('\n');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => notify('已复制门禁输出')).catch(() => notify('剪贴板不可用'));
  } else { notify('剪贴板不可用'); }
};

/** 在分镜 md 原文里定点替换某一镜的某字段（时长/运镜/起点/终点），其余内容不动。 */
function patchShotField(raw, shotId, fieldKey, value) {
  const blocks = String(raw || '').split(/^## /m);
  const re = new RegExp('^(- ' + fieldKey + '[：:]\\s*)(.*)$', 'm');
  return blocks.map(b => {
    const head = b.split('\n')[0].trim();
    if (!head.startsWith(shotId + ' ')) return b;
    return b.replace(re, (m, p1) => p1 + value);
  }).join('## ');
}

/** 检查器改动防抖 700ms 后写回 分镜.md（读全文 → 逐字段替换 → 整篇写回）。 */
async function writeShotToMd(shot) {
  const raw = await api(`/api/projects/${encodeURIComponent(PID)}/docs/分镜.md?ep=${encodeURIComponent(META.episode)}`);
  let content = raw.content || '';
  content = patchShotField(content, shot.id, '时长', shot.dur + 's');
  content = patchShotField(content, shot.id, '运镜', shot.move);
  content = patchShotField(content, shot.id, '起点', shot.start);
  content = patchShotField(content, shot.id, '终点', shot.end);
  await api(`/api/projects/${encodeURIComponent(PID)}/docs/分镜.md`, { method: 'PUT', body: JSON.stringify({ content }) });
  notify('已写回 分镜.md：' + shot.id);
}

/** 检查器里时长输入框钳到 4–15（与平台时长规则一致）。 */
function fixInspectorBounds() {
  const insp = document.getElementById('inspector');
  if (!insp) return;
  const d = insp.querySelector('input[type=number]');
  if (d) { d.min = '4'; d.max = '15'; }
}

/* ---------------- 统一挂载 ---------------- */
let enhancing = false;
let _enhanceSig = '';   // 幂等 guard：同一 curPage+curStep+当前 DOM 签名 就跳过
/** 每次原型重渲染后把所有接线重挂一遍（防重复入由 data.wired / 已有 #genBtn 兜住）。 */
function enhance() {
  if (enhancing) return;
  // 幂等 guard：避免 MutationObserver → innerHTML → Observer → enhance 死循环抖动
  const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
  const curStep = (typeof state !== 'undefined' && state.step)
    ? (state.step[curPage] || state.step.minsu || 1) : 1;
  const root = document.getElementById(curPage + 'Body') || document.getElementById('minsuBody');
  // 签名必须覆盖全文+套/模型：只取前120字时切模型/切步后头部相同，
  // enhance 被误跳过 → 生成按钮消失、设置区永远「加载中」
  let _h = 0; const _html = root ? root.innerHTML : '';
  for (let i = 0; i < _html.length; i++) _h = ((_h << 5) - _h + _html.charCodeAt(i)) | 0;
  const sig = root ? _h + ':' + _html.length +
    `|${curPage}|${curStep}|${(META && META.generation_suite) || ''}|${(typeof state !== 'undefined' && state.model) || ''}` : '';
  if (sig === _enhanceSig) return;
  _enhanceSig = sig;

  enhancing = true;
  try {
    ensureStyle();
    // 民宿 tab（已有完整接线）
    if (typeof state !== 'undefined' && state.page === 'minsu') {
      const root = document.getElementById('minsuBody');
      if (root) { markNotWired(root); addGenButton(root); addStaleBanner(root); bindConfirmNextButtons(root); addStyleButton(root); bindBrief(root); bindScenes(root); bindStep1Basic(root); fixInspectorBounds(); }
      renderProducePanel();
      renderCostBoard();
    }
    // 漫剧 tab（最小接线：确保真实数据渲染 + 阶段状态刷新）
    if (typeof state !== 'undefined' && state.page === 'manju') {
      const root = document.getElementById('manjuBody');
      if (root && LIVE) {
        markNotWired(root); addGenButton(root); addStaleBanner(root); bindConfirmNextButtons(root); addStyleButton(root); bindNovel(root); bindStep1Basic(root);
        renderProducePanel();
        renderCostBoard();
      }
    }
    // 商品短剧 tab（完整接线）
    if (typeof state !== 'undefined' && state.page === 'product') {
      const root = document.getElementById('productBody');
      if (root && LIVE) {
        markNotWired(root);
        addGenButton(root); addStaleBanner(root); bindConfirmNextButtons(root);
        addStyleButton(root);
        bindBrief(root);
        if (isDrama10Js()) { bindProductDrama(root); }
        else { bindProductStep1(root); renderProducePanel(); }
        bindStep1Basic(root);
        renderCostBoard();
      }
    }
  } finally { enhancing = false; }
}

/* ---------------- 启动 ---------------- */
/* =========================================================
   真实动作：上传 / 复制 / 阶段重跑 / 场景改名 / 生成衍生机位 / 一句话改稿
   —— 这些位置原来是 toast 占位或根本没定义的函数（点了报 ReferenceError）
   ========================================================= */
const enc = s => encodeURIComponent(s);
window.enc = enc; window.enhance = enhance;  // studio-common?????

/** 打开系统文件选择器，选完回调（input 用完即弃，不入 DOM 树）。 */
window.pickFiles = pickFiles;  // pd-assets段裸名调用
function pickFiles(accept, multiple, onFiles) {
  const inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = accept;
  if (multiple) inp.multiple = true;
  inp.style.display = 'none';
  document.body.appendChild(inp);
  inp.onchange = () => { try { onFiles(inp.files); } finally { setTimeout(() => inp.remove(), 0); } };
  inp.click();
}

/** 上传实景 / 人物 / 道具图（POST /assets，multipart 直传，不走 JSON 封装）。 */
window.__uploadImages = function (category) {
  if (!LIVE) return notify('后端未连接，无法上传');
  category = category || '实景';
  pickFiles('image/*', true, async (files) => {
    if (!files || !files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append('files', f, f.name);
    notify(`上传中 ${files.length} 张…`);
    try {
      const res = await fetch(`/api/projects/${enc(PID)}/assets?category=${enc(category)}`, { method: 'POST', body: fd });
      if (!res.ok) {
        let msg = res.status + ' ' + res.statusText;
        try { const j = await res.json(); if (j.detail) msg = j.detail; } catch (e) {}
        throw new Error(msg);
      }
      const saved = await res.json();
      notify(`已上传 ${saved.length} 张到「${category}」`);
      await reload();
      try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
    } catch (e) { notify('上传失败：' + e.message); }
  });
};

/** 导入原著正文（txt/md）→ 输入/原著.md，novel-analyze 阶段从这里读。 */
window.__uploadNovel = function () {
  if (!LIVE) return notify('后端未连接，无法导入');
  pickFiles('.txt,.md,text/plain', false, (files) => {
    const f = files && files[0];
    if (!f) return;
    const rd = new FileReader();
    rd.onload = async () => {
      try {
        const text = String(rd.result || '');
        if (!text.trim()) return notify('文件是空的：' + f.name);
        await api(`/api/projects/${enc(PID)}/docs/${enc('原著')}`, {
          method: 'PUT', body: JSON.stringify({ content: text })
        });
        try { localStorage.setItem('novelDraft:' + PID, JSON.stringify({ text, ts: Date.now() })); } catch (e) {}
        if (PROJ.manju) PROJ.manju.brief = text;
        notify(`已导入《${f.name}》${text.length} 字 → 输入/原著.md`);
        await reload();
        try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
      } catch (e) { notify('导入失败：' + e.message); }
    };
    rd.onerror = () => notify('读取失败：' + f.name);
    rd.readAsText(f, 'utf-8');
  });
};

/** 复制文本到剪贴板（无 clipboard 权限时退回选中提示）。 */
window.__copyText = async function (text) {
  try {
    await navigator.clipboard.writeText(text);
    notify('已复制到剪贴板');
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text; ta.style.cssText = 'position:fixed;opacity:0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); notify('已复制到剪贴板'); }
    catch (_) { notify('复制失败，请手动选择文本'); }
    ta.remove();
  }
};

/** 读一份文档 + mtime（写回时要带回去做冲突检测）。 */
async function readDoc(name, ep) {
  return api(`/api/projects/${enc(PID)}/docs/${enc(name)}?ep=${enc(ep || META.episode)}`);
}

/** 场景改名：写回 输入/场景登记.md 里该 REF 的「地点」字段（后端白名单允许）。 */
window.renamePlace = async function (refId, value) {
  const v = String(value || '').trim();
  if (!v) return notify('地点名不能为空');
  if (!LIVE) return notify('后端未连接，无法改名');
  try {
    const doc = await readDoc('场景登记');
    if (!doc.exists) return notify('输入/场景登记.md 不存在');
    const blocks = doc.content.split(/^(?=## )/m);
    const i = blocks.findIndex(b => b.indexOf(refId) >= 0 && b.startsWith('## '));
    if (i < 0) return notify('场景登记里找不到 ' + refId);
    const re = /^(-\s*(?:\*\*)?地点(?:\*\*)?\s*[：:]\s*)(.*)$/m;
    if (!re.test(blocks[i])) return notify('该条没有「地点」字段');
    blocks[i] = blocks[i].replace(re, (m, p1) => p1 + v)
      .replace(new RegExp('^(## ' + refId + '\\s*·\\s*).*$', 'm'), '$1' + v);
    await api(`/api/projects/${enc(PID)}/docs/${enc('场景登记')}?expected_mtime=${doc.mtime}`, {
      method: 'PUT', body: JSON.stringify({ content: blocks.join('') })
    });
    notify('地点已改名：' + v + '（剧本场景标题会同步用这个说法）');
    await reload();
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  } catch (e) { notify('改名失败：' + e.message); }
};

/** 生成衍生机位：调 /produce/image，用该场景的锚点当提示词。没配图模型就如实报错。 */
window.derive = async function (refId) {
  if (!LIVE) return notify('后端未连接，无法生成');
  let anchor = '', place = refId;
  try {
    const doc = await readDoc('场景登记');
    if (doc.exists) {
      const blk = doc.content.split(/^(?=## )/m).find(b => b.indexOf(refId) >= 0 && b.startsWith('## ')) || '';
      const get = k => (blk.match(new RegExp('^-\\s*(?:\\*\\*)?' + k + '(?:\\*\\*)?\\s*[：:]\\s*(.*)$', 'm')) || [0, ''])[1].trim();
      anchor = get('锚点'); place = get('地点') || refId;
    }
  } catch (e) { /* 读不到就用 refId 兜底，错误在下面出图时暴露 */ }
  if (!anchor) return notify('这一条还没填「锚点」，先补齐再生成变体（锚点决定 AI 不会把空间编成别人家）');
  const okGo = await appConfirm({
    icon: '🖼️',
    title: '生成同空间变体图',
    sub: '按张计费 · 费用从图模型账户余额扣除',
    message: '将为「' + place + '」生成一张同空间的另一机位照片。',
    detail: '提示词锚点：' + anchor,
    okText: '确认生成'
  });
  if (!okGo) return;
  try {
    const { jid } = await api(`/api/projects/${enc(PID)}/produce/image?ep=${enc(META.episode)}`, {
      method: 'POST',
      body: JSON.stringify({
        prompt: `${place}, ${anchor}. Same room, alternate camera angle, photorealistic, no people, no text.`,
        aspect_ratio: META.aspect || '9:16',
        anchor_label: refId, confirm: true
      })
    });
    notify('已提交出图任务 ' + jid + '，等待结果…');
    let j = { status: 'running' };
    const t0 = Date.now();
    while (j.status === 'running' && Date.now() - t0 < 180000) {
      await sleep(2500);
      j = await api('/api/jobs/' + jid);
    }
    if (j.status === 'succeeded' || j.status === 'collected') {
      notify('变体图已生成：' + (j.output_path || ''));
      await reload();
      try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
    } else {
      notify('出图失败：' + (j.error || j.status));
    }
  } catch (e) { notify('出图失败：' + e.message); }
};

/** 已登记的实景文件名集合（从 场景登记.md 的「文件：」行里读）。 */
function registeredFiles(content) {
  const set = new Set();
  String(content || '').split('\n').forEach(ln => {
    const m = ln.match(/^-\s*(?:\*\*)?文件(?:\*\*)?\s*[：:]\s*(.+)$/);
    if (m) {
      const name = m[1].trim().split(/[\\/]/).pop();
      if (name) set.add(name);
    }
  });
  return set;
}

/** 场景登记页：提示还有几张实景照片没登记（很多人传了就以为完事了）。 */
async function paintUnregisteredHint(retry = 0) {
  const node = document.getElementById('unregHint');
  const box = document.getElementById('unregPhotos');
  if (!node && !box) return;
  if (!LIVE) {
    if (retry < 5) setTimeout(() => { paintUnregisteredHint(retry + 1); }, 700);
    return;
  }
  try {
    const data = await api(`/api/projects/${enc(PID)}/scenes`);
    const free = (data && data.unregistered) || [];
    if (node) {
      node.textContent = free.length
        ? `还有 ${free.length} 张实景照片没登记（未登记的照片不会进剧本可选地点）`
        : '';
      node.style.color = free.length ? '#ffd08a' : '';
    }
    if (box) {
      box.innerHTML = free.length
        ? '<div class="hint" style="margin:12px 0 8px">已上传未登记的照片（登记后才进剧本可选地点）：</div>'
          + '<div style="display:flex;flex-wrap:wrap;gap:10px">' + free.map(a =>
            '<div style="width:180px"><a href="' + a.url + '" target="_blank" title="点击看原图">'
            + '<img src="' + a.url + '" alt="' + esc(a.name) + '" style="width:100%;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:8px;display:block"></a>'
            + '<button class="btn btn-primary btn-sm" style="width:100%;margin-top:6px" onclick="__registerScene(\'' + a.name + '\')">登记这张</button></div>'
          ).join('') + '</div>'
        : '';
    }
  } catch (e) { /* 提示失败不影响主流程 */ }
}
window.__paintUnregisteredHint = paintUnregisteredHint;

/** 登记新场景：选一张已上传的实景图 → 追加一条 REF-SCENE-* 到 输入/场景登记.md。 */
window.__registerScene = async function (presetFile) {
  if (!LIVE) return notify('后端未连接，无法登记');
  let assets = [], doc = { content: '', mtime: 0, exists: false };
  try {
    [doc, assets] = await Promise.all([
      readDoc('场景登记'),
      api(`/api/projects/${enc(PID)}/assets?category=${enc('实景')}`)
    ]);
  } catch (e) { return notify('读取场景登记失败：' + e.message); }

  if (!assets || !assets.length) {
    return notify('还没有实景照片：先点上面的上传区传几张，再回来登记');
  }
  const used = registeredFiles(doc.content);
  const free = assets.filter(a => !used.has(a.name));
  const pool = free.length ? free : assets;   // 全登记过了就允许复用同一张图（换个叫法）
  const opts = pool.map(a => ({ value: a.name, url: a.url, label: a.name.slice(0, 12) }));

  const v = await appForm({
    icon: '🏞️',
    title: '登记新场景',
    sub: free.length ? `有 ${free.length} 张照片还没登记` : '所有照片都登记过了，这次会复用其中一张',
    okText: '登记',
    extraAction: { label: '✨ 根据照片自动填写', onClick: async (h) => {
      const file = h.collect().file;
      if (!file) return h.note('先选一张实景照片', true);
      h.note('正在建看图任务，巡检生成中…（约 1-3 分钟，可关弹窗，生成不取消；完成后重新打开选这张照片自动填入）');
      notify('正在根据照片生成地点/描述/锚点…');
      const r = await api(`/api/projects/${enc(PID)}/scenes/autofill`,
        { method: 'POST', body: JSON.stringify({ file }) });
      if (r.status === 'ready') { h.set('place', r.place); h.set('desc', r.desc); h.set('anchor', r.anchor);
        h.note('已根据照片填好，检查修改后再点「登记」');
          return notify('已根据照片填好，检查修改后再点登记'); }
      for (let i = 0; i < 40 && h.alive(); i++) {
        await new Promise(res => setTimeout(res, 3000));
        const st = await api(`/api/projects/${enc(PID)}/scenes/autofill?file=${enc(file)}`);
        if (st.status === 'ready') { h.set('place', st.place); h.set('desc', st.desc); h.set('anchor', st.anchor);
          h.note('已根据照片填好，检查修改后再点「登记」');
          return notify('已根据照片填好，检查修改后再点登记'); }
        if (st.status === 'failed') { h.note('自动填写失败：' + (st.error || '任务失败，可重试或手动填写'), true);
          return notify('自动填写失败：' + (st.error || '任务失败，可重试或手动填写')); }
        h.note('巡检生成中…已等 ' + ((i + 1) * 3) + ' 秒（任务 ' + (st.task_status || st.status) + '，可关弹窗，生成不取消；完成后重新打开选这张照片自动填入）');
      }
      if (h.alive()) h.note('还在生成：可先关掉弹窗，稍后重新打开登记会自动填入已生成结果', true);
    } },
    onOpen: async (h) => {
      try {
        const file = h.collect().file; if (!file) return;
        const st = await api(`/api/projects/${enc(PID)}/scenes/autofill?file=${enc(file)}`);
        if (st.status === 'ready' && h.alive()) {
          h.set('place', st.place); h.set('desc', st.desc); h.set('anchor', st.anchor);
          h.note('已填入上次根据照片生成的结果，检查修改后再点「登记」');
        }
      } catch (e) { /* 无结果不打扰手动填写 */ }
    },
    fields: [
      { key: 'file', label: '实景照片', type: 'images', value: (presetFile && opts.some(o => o.value === presetFile)) ? presetFile : opts[0].value, options: opts,
        hint: '一张照片 = 一个机位。同一空间的另一个角度，用卡片上的「生成衍生机位」' },
      { key: 'place', label: '地点', placeholder: '二层 201 大床房（落地窗）',
        hint: '例：二层 201 大床房（落地窗）/ 海边沙滩（面朝日落）/ 阳台露台（朝海）。会原样进剧本标题，不懂就点左下「根据照片自动填写」' },
      { key: 'desc', label: '描述（按照片写）', placeholder: '例：开阔海滩，远处群山，海面平静，日落天空橙红，前景礁石', hint: '照照片真实样子写：空间大小/布局、主要景物位置、光线方向时段；照片里没有的不要写' },
      { key: 'anchor', label: '锚点', placeholder: '例：橙红日落、海平线居中、远山轮廓、前景礁石',
        hint: '3–5 个跨镜不能变的特征（顿号分隔），分镜首帧提示词会原样带上，防止 AI 把空间编成别人家' }
    ],
    validate: x => {
      if (!x.file) return '请选择一张实景照片';
      if (!x.place) return '地点不能为空';
      if (!x.desc) return '描述不能为空——剧本按描述写空间，先照着照片补上';
      if (!x.anchor) return '锚点不能为空——它决定 AI 会不会把空间编错';
      return '';
    }
  });
  if (!v) return;

  // 编号取现有最大值 +1，保持 REF-SCENE-01/02/03 这种两位数格式
  const nums = [...String(doc.content || '').matchAll(/^##\s*REF-SCENE-(\d+)/gm)].map(m => parseInt(m[1], 10));
  const next = (nums.length ? Math.max(...nums) : 0) + 1;
  const refId = 'REF-SCENE-' + String(next).padStart(2, '0');

  const block = [
    '',
    `## ${refId} · ${v.place}`,
    `- 文件：输入/实景/${v.file}`,
    `- 地点：${v.place}`,
    `- 描述：${v.desc || '（待补：房间大小、朝向、最佳时段）'}`,
    `- 锚点：${v.anchor}`,
    `- 衍生：（按需：反打 / 夜景 / 细节）`,
    ''
  ].join('\n');

  const base = doc.exists && doc.content.trim()
    ? doc.content.replace(/\s*$/, '') + '\n'
    : '# 场景登记（民宿实景）\n\n> 由平台「登记新场景」生成。\n';
  const qs = doc.exists ? `?expected_mtime=${doc.mtime}` : '';
  try {
    await api(`/api/projects/${enc(PID)}/docs/${enc('场景登记')}${qs}`, {
      method: 'PUT', body: JSON.stringify({ content: base + block })
    });
    notify(`已登记 ${refId} · ${v.place}`);
    await reload();
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  } catch (e) { notify('登记失败：' + e.message); }
};

/** 编辑已登记场景的名称/描述/锚点（写回场景登记.md 对应条目，照片绑定不变）。 */
window.__editScene = async function (refId) {
  if (!LIVE) return notify('后端未连接，无法编辑');
  let doc;
  try { doc = await readDoc('场景登记'); } catch (e) { return notify('读取失败：' + e.message); }
  if (!doc.exists) return notify('输入/场景登记.md 不存在');
  const blocks = doc.content.split(/^(?=## )/m);
  const i = blocks.findIndex(b => b.startsWith('## ' + refId));
  if (i < 0) return notify('场景登记里找不到 ' + refId);
  const get = k => (blocks[i].match(new RegExp('^-\\\\s*(?:\\\\*\\\\*)?' + k + '(?:\\\\*\\\\*)?\\\\s*[：:]\\\\s*(.*)$', 'm')) || [0, ''])[1].trim();
  const clean = v => (/^（(填|待补|按需)/.test(v) ? '' : v);
  const v = await appForm({
    icon: '🏞️', title: '编辑场景 · ' + refId,
    sub: '描述照着照片写，剧本的空间描写以它为准',
    okText: '保存',
    fields: [
      { key: 'place', label: '地点', value: get('地点') },
      { key: 'desc', label: '描述（按照片写）', value: clean(get('描述')),
        placeholder: '房间大小、床的位置、窗朝向、最佳光线时段' },
      { key: 'anchor', label: '锚点', value: clean(get('锚点')),
        placeholder: '3–5 个跨镜不能变的特征' }
    ],
    validate: x => (!x.place ? '地点不能为空' : (!x.desc ? '描述不能为空' : (!x.anchor ? '锚点不能为空' : '')))
  });
  if (!v) return;
  const set = (blk, k, val) => {
    const re = new RegExp('^(-\\\\s*(?:\\\\*\\\\*)?' + k + '(?:\\\\*\\\\*)?\\\\s*[：:]\\\\s*).*$', 'm');
    return re.test(blk) ? blk.replace(re, (m, p1) => p1 + val)
      : blk.replace(/\\n*$/, '\\n') + '- ' + k + '：' + val + '\\n';
  };
  blocks[i] = set(set(set(blocks[i], '地点', v.place), '描述', v.desc), '锚点', v.anchor)
    .replace(new RegExp('^(## ' + refId + '\\\\s*·\\\\s*).*$', 'm'), '$1' + v.place);
  try {
    await api(`/api/projects/${enc(PID)}/docs/${enc('场景登记')}?expected_mtime=${doc.mtime}`, {
      method: 'PUT', body: JSON.stringify({ content: blocks.join('') })
    });
    notify('已保存 ' + refId + ' · ' + v.place);
    await reload();
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  } catch (e) { notify('保存失败：' + e.message); }
};

/** 删除一条场景登记（只删登记条目，实景照片文件保留，可重新登记）。 */
window.__deleteScene = async function (refId) {
  if (!LIVE) return notify('后端未连接，无法删除');
  const okGo = await appConfirm({
    icon: '🗑️', title: '删除登记 ' + refId,
    sub: '只删登记条目，照片文件保留',
    message: '删掉后这个地点不再进剧本可选地点，照片还在「未登记」区，可随时重新登记。',
    okText: '删除登记', danger: true
  });
  if (!okGo) return;
  try {
    const doc = await readDoc('场景登记');
    if (!doc.exists) return notify('输入/场景登记.md 不存在');
    const blocks = doc.content.split(/^(?=## )/m);
    const kept = blocks.filter(b => !b.startsWith('## ' + refId));
    if (kept.length === blocks.length) return notify('场景登记里找不到 ' + refId);
    await api(`/api/projects/${enc(PID)}/docs/${enc('场景登记')}?expected_mtime=${doc.mtime}`, {
      method: 'PUT', body: JSON.stringify({ content: kept.join('') })
    });
    notify('已删除登记 ' + refId + '（照片保留）');
    await reload();
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  } catch (e) { notify('删除失败：' + e.message); }
};

/** 一句话改稿：解析指令 → 白名单字段写回 分镜.md（时长 / 运镜 / 台词）。 */
window.dockCmd = async function () {
  const inp = document.getElementById('dockInput');
  if (!inp) return;
  const t = (inp.value || '').trim();
  if (!t) return inp.focus();
  if (!LIVE) return notify('后端未连接，无法改稿');

  // 剧本页（没有分镜表）→ 真的重跑 write 阶段
  if (!document.querySelector('.shot-table')) {
    const okRun = await appConfirm({
      icon: '📜',
      title: '重跑剧本阶段',
      sub: '会覆盖当前 剧本.md · 消耗模型额度',
      message: '将把你在下面输入的这句要求交给 short-drama-write 重写整份剧本。原有的手动修改会被覆盖。',
      detail: t,
      okText: '重跑',
      danger: true
    });
    if (!okRun) return;
    const btn = document.getElementById('genBtn') || document.querySelector('.dsend');
    if (!btn || !btn.parentElement) return notify('找不到可用的运行按钮，请用页面顶部的生成按钮');
    inp.value = '';
    return runStage('write', '剧本', btn, { instruction: t, skipConfirm: true });
  }

  const sid = (typeof state !== 'undefined' && state.sel) ? state.sel : '';
  if (!sid) return notify('先选中一镜');
  try {
    const doc = await readDoc('分镜.md');
    if (!doc.exists) return notify('分镜.md 还没生成');
    const blocks = doc.content.split(/^(?=## )/m);
    const i = blocks.findIndex(b => b.startsWith('## ' + sid));
    if (i < 0) return notify('分镜.md 里找不到 ' + sid);

    let blk = blocks[i];
    const hits = [];
    const setField = (key, val) => {
      const re = new RegExp('^(-\\s*(?:\\*\\*)?' + key + '(?:\\*\\*)?\\s*[：:]\\s*)(.*)$', 'm');
      if (!re.test(blk)) return false;
      blk = blk.replace(re, (m, p1) => p1 + val);
      hits.push(key + '→' + String(val).slice(0, 12));
      return true;
    };
    const durNow = parseFloat((blk.match(/^-\s*(?:\*\*)?时长(?:\*\*)?\s*[：:]\s*([\d.]+)/m) || [0, 0])[1]) || 3;
    const moveNow = (blk.match(/^-\s*(?:\*\*)?运镜(?:\*\*)?\s*[：:]\s*(.*)$/m) || [0, ''])[1];
    const lineNow = (blk.match(/^-\s*(?:\*\*)?台词(?:\*\*)?\s*[：:]\s*(.*)$/m) || [0, ''])[1];

    if (/固定|别动|不要动/.test(t)) setField('运镜', '固定。' + moveNow.replace(/^[^。]*。/, ''));
    else if (/推/.test(t)) setField('运镜', '缓推。' + moveNow.replace(/^[^。]*。/, ''));
    else if (/摇/.test(t)) setField('运镜', '右摇。' + moveNow.replace(/^[^。]*。/, ''));
    else if (/跟拍/.test(t)) setField('运镜', '跟拍。' + moveNow.replace(/^[^。]*。/, ''));

    if (/慢|拖|长一点/.test(t)) {
      const d = Math.min(15, durNow + 1);
      if (Number.isInteger(d)) setField('时长', d + 's');
    } else if (/快|紧凑|短一点/.test(t)) {
      const d = Math.max(1, durNow - 1);
      if (Number.isInteger(d)) setField('时长', d + 's');
    }
    if (/台词|字数|旁白/.test(t) && lineNow) {
      const keep = Math.max(4, Math.floor(lineNow.replace(/[「」【】\[\]]/g, '').length * 0.6));
      setField('台词', '「' + lineNow.replace(/[「」【】\[\]]/g, '').slice(0, keep) + '」');
    }

    if (!hits.length) return notify('没识别到可执行改动：试试「改成固定镜头」「时长慢一点」「台词短一点」');

    blocks[i] = blk;
    await api(`/api/projects/${enc(PID)}/docs/${enc('分镜.md')}?ep=${enc(META.episode)}&expected_mtime=${doc.mtime}`, {
      method: 'PUT', body: JSON.stringify({ content: blocks.join('') })
    });
    inp.value = '';
    notify('已写回 分镜.md：' + hits.join('、'));
    await reload();
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  } catch (e) { notify('改稿失败：' + e.message); }
};

/** 真阶段运行给页面按钮用（重写这一场 / 重新生成视觉设定）。 */
window.__runStage = runStage;

(async function boot() {
  await reload();
  const d = window.__REAL__ || {};
  if (!d.live && !NEED_LOGIN) showBackendBanner();   // 登录/载入不弹提示横幅；未登录只显示登录卡，不误报后端未连接

  // 单价唯一来源：后端 /produce/preview（= media.PRICE_PER_SECOND × .env 的模型/分辨率）。
  // 原型 index.html 里的 MODELS[*].price 只是离线演示兜底，联网时一律用后端真值覆盖，
  // 否则网页估算会和实际扣费对不上（历史上前端写 0.09、后端按 0.16 计费）。
  const priceSync = await syncModelPrices();
  if (priceSync && priceSync.changed) {
    try { if (typeof render === 'function') render(); enhance(); } catch (e) {}
  }
  syncTopbarCost();

  /* 生产步（花钱闸门）：预览清单 → 逐镜确认 → 提交当前 provider 任务 → 轮询 → 成片链接 */
  window.startProd = async function () {
    if (!LIVE) return notify('后端未连接，无法生产');
    const box = document.getElementById('gateModal');
    if (!box) return;
    box.classList.add('on');
    box.innerHTML = '<div class="box"><h3>🎬 生产 · 花钱闸门</h3><div class="sub">正在加载闸门预览…</div></div>';
    try {
      const pv = await api(`/api/projects/${encodeURIComponent(PID)}/produce/preview?ep=${META.episode}`);
      if (!pv.video_configured) {
        box.innerHTML = '<div class="box"><h3>🎬 生产 · 花钱闸门</h3>' +
          '<div class="errbox">视频 provider 未配置：当前 ' + esc(pv.provider || '未知') +
            '（wan3 需 DASHSCOPE_API_KEY；minimax-h3 需 MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL），无法生产</div>' +
          '<div class="btn-row"><button class="btn btn-primary btn-sm" onclick="closeGate()">知道了</button></div></div>';
        return;
      }
      const rows = pv.shots.map(s => {
        const why = s.ref_pending ? '缺实景照片（待补参考图）'
          : (s.ref_file && !s.ref_exists) ? '绑定的照片文件不存在'
          : (!s.seconds ? '时长非法' : '');
        return '<div class="sub" style="display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid rgba(255,255,255,.06)">' +
          '<span>' + esc(s.shot) + ' · ' + esc(s.title) + ' · ' + s.seconds + 's' +
          (s.ref_file ? ' · ' + esc(s.ref_file.split('/').pop()) : ' · 文生视频') + '</span>' +
          '<span>' + (s.ready
            ? '≈ ' + (s.estimated_cost != null ? s.estimated_cost : pv.price_per_second * s.seconds).toFixed(2) + ' 元 <button class="btn btn-primary btn-sm" data-prod="' + esc(s.shot) + '">确认生产</button>'
            : '⚠ ' + esc(why)) + '</span></div>';
      }).join('');
      const outs = await api(`/api/projects/${encodeURIComponent(PID)}/outputs`).catch(() => []);
      const vids = outs.map(o => '<div class="sub">🎞 <a href="' + o.url + '" target="_blank">' + esc(o.name) + '</a>（' +
        (o.size / 1048576).toFixed(1) + ' MB）</div>').join('');
      box.innerHTML = '<div class="box"><h3>🎬 生产 · 花钱闸门</h3>' +
        '<div class="sub">模型 ' + esc(pv.model || '—') + ' · ' + esc(pv.resolution) + ' · ' + pv.price_per_second + ' 元/秒 · ' +
        pv.shot_count + ' 镜 / ' + pv.total_seconds + 's · 整集 ≈ ' + pv.estimated_cost + ' 元</div>' +
        '<div class="sub" style="margin:6px 0">' + esc(pv.price_note) + '</div>' + rows + vids +
        '<div class="btn-row"><button class="btn btn-ghost btn-sm" onclick="closeGate()">关闭</button></div></div>';
      box.querySelectorAll('[data-prod]').forEach(b => b.onclick = () => produceShot(b.dataset.prod, b));
    } catch (e) {
      box.innerHTML = '<div class="box"><h3>🎬 生产</h3><div class="errbox">预览失败：' + esc(e.message) + '</div>' +
        '<div class="btn-row"><button class="btn btn-primary btn-sm" onclick="closeGate()">知道了</button></div></div>';
    }
  };

  /** 确认生产一镜（提交即计费）：轮询到出片后刷新闸门清单。 */
  async function produceShot(shot, btn) {
    const t0 = Date.now();
    btn.disabled = true; btn.textContent = '提交中…';
    try {
      const job = await api(`/api/projects/${encodeURIComponent(PID)}/produce/run?ep=${META.episode}`,
        { method: 'POST', body: JSON.stringify({ shot, confirm: true }) });
      let j = job;
      while (j.status === 'running') {
        btn.textContent = '生产中 ' + Math.round((Date.now() - t0) / 1000) + 's';
        await sleep(3000);
        j = await api('/api/jobs/' + job.id);
      }
      if (j.status === 'done' && j.ok) notify(`${shot} 已出片 · ${j.media_job.cost} 元`);
      else notify('生产失败：' + (j.error || '未知错误') + (j.submitted ? '（已计费，可 collect 找回）' : ''));
    } catch (e) { notify('提交失败：' + e.message); }
    syncTopbarCost();
    window.startProd();   // 刷新闸门清单与成片链接
  }

  window.openGate = async function () {
    const box = document.getElementById('gateModal');
    if (!box) return;
    box.innerHTML = '<div class="box"><h3>🛡 门禁 · creator_markdown_check.py</h3>' +
      '<div class="sub">正在运行真实校验（跨文档 ID / 时长对账 / 平台时长规则）…</div></div>';
    box.classList.add('on');
    if (!LIVE) {
      box.innerHTML = '<div class="box"><h3>🛡 门禁</h3>' +
        '<div class="errbox">后端未连接，无法运行门禁</div>' +
        '<div class="btn-row"><button class="btn btn-primary btn-sm" onclick="closeGate()">知道了</button></div></div>';
      return;
    }
    try {
      const r = await api(`/api/projects/${encodeURIComponent(PID)}/check?ep=${encodeURIComponent(META.episode)}`, { method: 'POST' });
      renderGateResult(box, r);
    } catch (e) {
      box.innerHTML = '<div class="box"><h3>🛡 门禁</h3>' +
        '<div class="errbox">运行失败：' + esc(e.message) + '</div>' +
        '<div class="btn-row"><button class="btn btn-primary btn-sm" onclick="closeGate()">知道了</button></div></div>';
    }
  };

  // P3：分镜检查器改 时长/运镜/起点/终点 → 写回分镜.md（时长钳制 4–15 整数秒）
  window.updShot = function (f, v) {
    const p = P(); const s = selShot(p); if (!s) return;
    if (f === 'dur') {
      v = Number(v);
      if (!v || isNaN(v)) return;
      v = Math.max(4, Math.min(15, Math.round(v)));
    }
    s[f] = v;
    const tr = document.querySelector('.shot-table tbody tr.on');
    if (tr) { const c = tr.children;
      c[1].textContent = s.dur + 's'; c[2].textContent = s.size;
      c[3].textContent = s.move; c[4].textContent = s.start; c[5].textContent = s.end;
      c[6].textContent = s.line || '—';
    }
    paintInspector();
    if (LIVE && (f === 'dur' || f === 'move' || f === 'start' || f === 'end')) {
      clearTimeout(shotWriteTimer);
      shotWriteTimer = setTimeout(() => writeShotToMd(s), 700);
    }
  };

  const content = document.getElementById('content');
  if (content) {
    let timer = null;
    new MutationObserver((records) => {
      // 进度文字/按钮状态的增量更新不触发整页 enhance，
      // 否则 enhance 重置生成按钮与进度更新互相打架造成闪烁
      const progressOnly = records.every(r => {
        const el = r.target.nodeType === 1 ? r.target : r.target.parentElement;
        return el && el.closest(
          '#genBtn,#genLive,#genCancelBtn,#pdContinueStage,' +
          '#runLockBar,#runLockCancel,#pdAutoPanel,[data-asset-progress]');
      });
      if (progressOnly) return;
      clearTimeout(timer); timer = setTimeout(enhance, 80);
    }).observe(content, { childList: true, subtree: true });
  }
  enhance();
  renderProducePanel();   // 页面加载后立刻拉真实 outputs / jobs 渲染生产面板
})();
