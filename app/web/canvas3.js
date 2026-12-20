/* 3.0 无限画布 + 我的创作页（对标即梦/LibTV，DOM 节点 + SVG 连线 + CSS transform 视口）
   数据与节点工作台同源：派生节点来自 /api/projects/{pid}/canvas，
   布局/连线/自由节点/分组存项目 剧集/<EP>/canvas.json；生成走双套+计费闸门。 */
(function () {
  const esc3 = s => String(s == null ? '' : s).replace(/[&<>"]/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  async function api3(path, opts) {
    const res = await fetch(path, Object.assign(
      { headers: { 'Content-Type': 'application/json' }, cache: 'no-store' }, opts));
    if (!res.ok) {
      let msg = res.status + ' ' + res.statusText;
      try { const j = await res.json(); if (j.detail) msg = j.detail; } catch (e) {}
      throw new Error(msg);
    }
    return res.status === 204 ? null : res.json();
  }
  const toast3 = m => (typeof toast === 'function' ? toast(m) : console.log(m));
  // 项目显示名：名称（ID）；名称为空/与 ID 相同只显示一个，选中值仍是 ID
  const projLabel3 = p => {
    const t = String((p && p.title) || '').trim(), id = String((p && p.id) || '');
    return t && id && t !== id ? t + '（' + id + '）' : (t || id);
  };
  const KIND_LABEL = { text: '文本', image: '图片', video: '视频', audio: '音频',
    character: '角色', scene: '场景', storyboard: '分镜组' };
  const ROLE_LABEL = { first_frame: '首帧', last_frame: '尾帧', reference: '参考图',
    prompt: '提示词参考', chain: '尾帧接力', style: '风格参考' };
  let C = null; // {pid, ep, data, nodes:Map, sel:Set, vp, snap, hideEdges, saveTimer}

  function ensureStyle() {
    if (document.getElementById('cv3-style')) return;
    const s = document.createElement('style');
    s.id = 'cv3-style';
    s.textContent = `
    .cv3-wrap{position:relative;height:calc(100vh - 190px);min-height:480px;overflow:hidden;
      border:1px solid rgba(255,255,255,.08);border-radius:14px;background:#10141c}
    .cv3-grid{position:absolute;inset:0;background-image:
      radial-gradient(circle,rgba(255,255,255,.13) 1px,transparent 1px);
      background-size:24px 24px}
    .cv3-world{position:absolute;left:0;top:0;width:1px;height:1px;transform-origin:0 0}
    .cv3-node{position:absolute;width:230px;border-radius:12px;padding:10px;
      background:#1b2230;border:1px solid rgba(255,255,255,.12);color:#e8eef7;
      box-shadow:0 8px 24px rgba(0,0,0,.35);cursor:grab;user-select:none}
    .cv3-node.sel{border-color:#6ea8ff;box-shadow:0 0 0 2px rgba(110,168,255,.45)}
    .cv3-node .hd{display:flex;gap:6px;align-items:center;font-size:12.5px;font-weight:600}
    .cv3-node .tag{font-size:10px;padding:1px 6px;border-radius:8px;background:rgba(110,168,255,.18);color:#a9c8ff}
    .cv3-node img,.cv3-node video{width:100%;border-radius:8px;margin-top:8px;background:#000}
    .cv3-node textarea{width:100%;margin-top:8px;background:rgba(255,255,255,.05);color:#e8eef7;
      border:1px solid rgba(255,255,255,.1);border-radius:8px;font-size:12px;padding:6px;box-sizing:border-box}
    .cv3-node .meta{font-size:11px;color:#9fb3c8;margin-top:6px;line-height:1.6}
    .cv3-port{position:absolute;right:-7px;top:50%;width:14px;height:14px;border-radius:50%;
      background:#6ea8ff;border:2px solid #10141c;cursor:crosshair}
    .cv3-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:10px}
    .cv3-bar select,.cv3-bar button{font-size:12px}
    .cv3-mini{position:absolute;right:12px;bottom:12px;width:180px;height:120px;
      background:rgba(16,20,28,.9);border:1px solid rgba(255,255,255,.15);border-radius:10px;z-index:5}
    .cv3-box{position:absolute;border:1px dashed #6ea8ff;background:rgba(110,168,255,.12);z-index:6}
    .cv3-panel{margin-top:12px}
    .cv3-panel table{width:100%;border-collapse:collapse;font-size:12px}
    .cv3-panel td,.cv3-panel th{padding:5px 7px;border-bottom:1px solid rgba(255,255,255,.07);text-align:left}`;
    document.head.appendChild(s);
  }

  function allNodes() {
    const free = (C.data.layout.free_nodes || []).map(n => ({ ...n, derived: false }));
    return [...C.data.nodes, ...free];
  }
  function posOf(id, i) {
    const p = C.data.layout.positions[id];
    if (p) return p;
    const col = { text: 0, character: 1, scene: 1, image: 2, storyboard: 2,
      video: 3, audio: 4 }[(C.nodes.get(id) || {}).kind] ?? 2;
    return { x: 40 + col * 300, y: 40 + (i % 8) * 240 };
  }
  function saveSoon() {
    clearTimeout(C.saveTimer);
    C.saveTimer = setTimeout(async () => {
      try {
        await api3(`/api/projects/${encodeURIComponent(C.pid)}/canvas/layout?ep=${C.ep}`,
          { method: 'PUT', body: JSON.stringify(C.data.layout) });
      } catch (e) { toast3('画布布局保存失败：' + e.message); }
    }, 500);
  }
  function fileUrl(path) {
    return `/api/projects/${encodeURIComponent(C.pid)}/nodes/asset/file?path=${encodeURIComponent(path)}`;
  }
  function nodeHtml(n) {
    let media = '';
    if (n.path && ['image', 'character', 'scene'].includes(n.kind))
      media = `<img src="${fileUrl(n.path)}" alt="">`;
    else if (n.path && n.kind === 'video')
      media = `<video controls preload="metadata" src="${fileUrl(n.path)}"></video>`;
    else if (n.path && n.kind === 'audio')
      media = `<audio controls style="width:100%;margin-top:8px" src="${fileUrl(n.path)}"></audio>`;
    const prompt = ['video', 'image', 'character', 'scene', 'text', 'storyboard'].includes(n.kind)
      ? `<textarea rows="3" data-cv3-prompt="${esc3(n.id)}" placeholder="提示词（生成时用）">${esc3(n.prompt || '')}</textarea>` : '';
    const meta = [n.status, n.duration ? n.duration + '秒' : '',
      n.selected_version ? '选定 v' + n.selected_version : '',
      n.version ? 'v' + n.version : '', n.locked ? '已锁定' : '',
      n.versions ? n.versions.length + ' 个版本' : ''].filter(Boolean).join(' · ');
    const gen = ['video', 'image', 'character', 'scene'].includes(n.kind)
      ? `<div style="display:flex;gap:6px;margin-top:8px">
           <select data-cv3-suite="${esc3(n.id)}" class="cpill">
             <option value="muse">Muse ¥0</option><option value="api"${window.__PAID_ENABLED === false ? ' disabled' : ''}>付费 API${window.__PAID_ENABLED === false ? '（未开通付费功能）' : ''}</option></select>
           <button class="btn btn-primary btn-sm" data-cv3-gen="${esc3(n.id)}">生成</button>
           ${n.versions && n.versions.length ? `<button class="btn btn-ghost btn-sm" data-cv3-vers="${esc3(n.id)}">版本</button>` : ''}
         </div>` : '';
    return `<div class="hd"><span class="tag">${KIND_LABEL[n.kind] || n.kind}</span>
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc3(n.title || n.id)}</span></div>
      ${media}${prompt}${meta ? `<div class="meta">${esc3(meta)}</div>` : ''}${gen}
      <span class="cv3-port" data-cv3-port="${esc3(n.id)}" title="拖到目标节点建引用连线"></span>`;
  }
  function edges() {
    return [...(C.data.derived_edges || []), ...(C.data.layout.edges || [])];
  }
  function drawEdges() {
    const svg = document.getElementById('cv3Svg');
    if (!svg) return;
    svg.style.display = C.hideEdges ? 'none' : '';
    const W = 230;
    svg.innerHTML = edges().map(e => {
      const a = C.pos[e.source], b = C.pos[e.target];
      if (!a || !b) return '';
      const ax = a.x + W, ay = a.y + 40, bx = b.x, by = b.y + 40, mx = (ax + bx) / 2;
      const color = e.role === 'chain' ? '#ffb86b' : e.role === 'first_frame' ? '#7ee2a8' : '#6ea8ff';
      return `<path d="M${ax} ${ay} C${mx} ${ay},${mx} ${by},${bx} ${by}" fill="none"
        stroke="${color}" stroke-width="1.8" data-cv3-edge="${esc3(e.id)}"/>
        <text x="${mx}" y="${(ay + by) / 2 - 4}" fill="${color}" font-size="11"
        text-anchor="middle">${ROLE_LABEL[e.role] || e.role}</text>`;
    }).join('');
  }
  function applyVp() {
    const w = document.getElementById('cv3World');
    if (w) w.style.transform = `translate(${C.vp.x}px,${C.vp.y}px) scale(${C.vp.k})`;
    const z = document.getElementById('cv3Zoom');
    if (z) z.textContent = Math.round(C.vp.k * 100) + '%';
    drawMini();
  }
  function drawMini() {
    const cv = document.getElementById('cv3Mini');
    if (!cv || !C) return;
    const ctx = cv.getContext('2d');
    ctx.clearRect(0, 0, cv.width, cv.height);
    const pts = Object.values(C.pos);
    if (!pts.length) return;
    const maxX = Math.max(...pts.map(p => p.x)) + 260, maxY = Math.max(...pts.map(p => p.y)) + 220;
    const sx = cv.width / Math.max(maxX, 800), sy = cv.height / Math.max(maxY, 600);
    ctx.fillStyle = '#6ea8ff';
    pts.forEach(p => ctx.fillRect(p.x * sx, p.y * sy, 230 * sx, 60 * sy));
    const wrap = document.getElementById('cv3Wrap');
    if (wrap) {
      ctx.strokeStyle = '#ffb86b';
      ctx.strokeRect(-C.vp.x / C.vp.k * sx, -C.vp.y / C.vp.k * sy,
        wrap.clientWidth / C.vp.k * sx, wrap.clientHeight / C.vp.k * sy);
    }
    cv.onclick = e => {
      const r = cv.getBoundingClientRect();
      C.vp.x = -(e.clientX - r.left) / sx * C.vp.k + wrap.clientWidth / 2;
      C.vp.y = -(e.clientY - r.top) / sy * C.vp.k + wrap.clientHeight / 2;
      applyVp(); persistVp();
    };
  }
  function persistVp() { C.data.layout.viewport = { ...C.vp }; saveSoon(); }
  function fit() {
    const wrap = document.getElementById('cv3Wrap');
    const pts = Object.values(C.pos);
    if (!wrap || !pts.length) return;
    const minX = Math.min(...pts.map(p => p.x)), minY = Math.min(...pts.map(p => p.y));
    const maxX = Math.max(...pts.map(p => p.x)) + 250, maxY = Math.max(...pts.map(p => p.y)) + 220;
    C.vp.k = Math.min(1.2, wrap.clientWidth / (maxX - minX), wrap.clientHeight / (maxY - minY));
    C.vp.x = -minX * C.vp.k + 20; C.vp.y = -minY * C.vp.k + 20;
    applyVp(); persistVp();
  }
  function organize() {
    const cols = { text: 0, character: 1, scene: 1, image: 2, storyboard: 2, video: 3, audio: 4 };
    const counters = {};
    allNodes().forEach(n => {
      const c = cols[n.kind] ?? 2;
      const i = counters[c] = (counters[c] || 0) + 1;
      C.data.layout.positions[n.id] = { x: 40 + c * 300, y: 40 + (i - 1) * 260 };
      C.pos[n.id] = C.data.layout.positions[n.id];
    });
    paintNodes(); fit(); saveSoon();
    toast3('已整理画布（文本→资产→图片→视频→音频分列）');
  }
  function paintNodes() {
    const world = document.getElementById('cv3World');
    if (!world) return;
    const nodes = allNodes();
    C.nodes = new Map(nodes.map(n => [n.id, n]));
    C.pos = {};
    nodes.forEach((n, i) => { C.pos[n.id] = posOf(n.id, i); });
    world.innerHTML = `<svg id="cv3Svg" style="position:absolute;left:0;top:0;width:8000px;height:8000px;overflow:visible;pointer-events:none"></svg>` +
      nodes.map(n => `<div class="cv3-node ${C.sel.has(n.id) ? 'sel' : ''}" data-cv3-node="${esc3(n.id)}"
        style="left:${C.pos[n.id].x}px;top:${C.pos[n.id].y}px">${nodeHtml(n)}</div>`).join('');
    drawEdges(); bindNodes();
  }
  function bindNodes() {
    document.querySelectorAll('[data-cv3-node]').forEach(el => {
      const id = el.dataset.cv3Node;
      el.addEventListener('pointerdown', e => {
        if (e.target.closest('textarea,select,button,video,audio,.cv3-port')) return;
        e.stopPropagation();
        if (!e.shiftKey && !C.sel.has(id)) C.sel = new Set([id]);
        else if (e.shiftKey) C.sel.add(id);
        paintSel();
        const sx = e.clientX, sy = e.clientY;
        const orig = {};
        C.sel.forEach(sid => { orig[sid] = { ...C.pos[sid] }; });
        const move = ev => {
          let dx = (ev.clientX - sx) / C.vp.k, dy = (ev.clientY - sy) / C.vp.k;
          if (C.snap) { dx = Math.round(dx / 20) * 20; dy = Math.round(dy / 20) * 20; }
          C.sel.forEach(sid => {
            C.pos[sid] = { x: orig[sid].x + dx, y: orig[sid].y + dy };
            C.data.layout.positions[sid] = C.pos[sid];
            const n = document.querySelector(`[data-cv3-node="${CSS.escape(sid)}"]`);
            if (n) { n.style.left = C.pos[sid].x + 'px'; n.style.top = C.pos[sid].y + 'px'; }
          });
          drawEdges(); drawMini();
        };
        const up = () => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          saveSoon();
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
      });
    });
    document.querySelectorAll('[data-cv3-port]').forEach(port => {
      port.addEventListener('pointerdown', e => {
        e.stopPropagation(); e.preventDefault();
        const source = port.dataset.cv3Port;
        const up = async ev => {
          document.removeEventListener('pointerup', up);
          const t = document.elementFromPoint(ev.clientX, ev.clientY);
          const nodeEl = t && t.closest('[data-cv3-node]');
          if (!nodeEl || nodeEl.dataset.cv3Node === source) return;
          const target = nodeEl.dataset.cv3Node;
          const role = await window.appPrompt({ title: '连线角色', icon: '🔗',
            label: '这条连线在生成时作什么用', value: 'reference',
            options: Object.entries(ROLE_LABEL).map(([v, l]) => ({ value: v, label: l + '（' + v + '）' })) });
          if (!role || !ROLE_LABEL[role]) { toast3('已取消连线'); return; }
          C.data.layout.edges.push({ id: 'e' + Date.now().toString(36),
            source, target, role });
          drawEdges(); saveSoon();
          toast3(`已连线：${source} → ${target}（${ROLE_LABEL[role]}），生成时自动带入`);
        };
        document.addEventListener('pointerup', up);
      });
    });
    document.querySelectorAll('[data-cv3-gen]').forEach(b =>
      b.onclick = () => genNode(b.dataset.cv3Gen));
    document.querySelectorAll('[data-cv3-vers]').forEach(b =>
      b.onclick = () => showVersions(b.dataset.cv3Vers));
    document.querySelectorAll('[data-cv3-prompt]').forEach(t =>
      t.onchange = () => {
        const n = C.nodes.get(t.dataset.cv3Prompt);
        if (n) n.prompt = t.value;
        const free = C.data.layout.free_nodes.find(f => f.id === t.dataset.cv3Prompt);
        if (free) { free.prompt = t.value; saveSoon(); }
      });
  }
  function paintSel() {
    document.querySelectorAll('[data-cv3-node]').forEach(el =>
      el.classList.toggle('sel', C.sel.has(el.dataset.cv3Node)));
  }
  async function genNode(id) {
    const n = C.nodes.get(id);
    const ta = document.querySelector(`[data-cv3-prompt="${CSS.escape(id)}"]`);
    const promptText = (ta ? ta.value : n.prompt || '').trim();
    if (!promptText) { toast3('先写提示词'); return; }
    const suite = (document.querySelector(`[data-cv3-suite="${CSS.escape(id)}"]`) || {}).value || 'muse';
    const isVideo = n.kind === 'video';
    const body = { target_id: id, kind: isVideo ? 'video' : 'image',
      mode: isVideo ? 'reference_image' : 'text_to_image', prompt: promptText,
      suite, params: { duration: n.duration || 5 },
      category: n.category || 'scene', name: n.kind === 'video' ? '' : (n.title || '').replace(/^REF-\S+\s*/, '') };
    try {
      const pv = await api3(`/api/projects/${encodeURIComponent(C.pid)}/canvas/generate?ep=${C.ep}`,
        { method: 'POST', body: JSON.stringify({ ...body, preview: true }) });
      if (suite !== 'muse' && pv.paid_allowed === false) {
        toast3('该账号未开通付费功能，请联系管理员开通（Muse ¥0 通道仍可用）');
        return;
      }
      const cost = pv.estimated_cost || 0;
      const ok = await window.appConfirm({
        title: suite === 'muse' ? '用 Muse 生成（¥0）' : '确认计费生成', icon: '🎨',
        message: `${n.title} · ${suite === 'muse' ? '建队列任务，巡检生成回写' : ({ volcengine: '火山 Seedream-5.0-flash', siliconflow: '硅基流动', minimax: 'MiniMax Image' }[pv.provider] || pv.provider || '付费 API') + ' 预计 ¥' + cost.toFixed(2)}\n连线引用会自动带入（首帧/尾帧/参考图按角色）。`,
        okText: suite === 'muse' ? '建任务' : '确认计费', cancelText: '取消' });
      if (!ok) return;
      await api3(`/api/projects/${encodeURIComponent(C.pid)}/canvas/generate?ep=${C.ep}`,
        { method: 'POST', body: JSON.stringify({ ...body, confirm: true }) });
      toast3(suite === 'muse' ? '已建 Muse 任务，生成后刷新画布看新版本' : '已生成，刷新画布');
      loadCanvas();
    } catch (e) { toast3('生成失败：' + e.message); }
  }
  function showVersions(id) {
    const n = C.nodes.get(id);
    if (!n || !n.versions) return;
    const txt = n.versions.map(v =>
      `v${v.version}${v.selected ? ' ★选定' : ''} · ${v.source || v.suite || ''} · ${v.path}`).join('\n');
    window.appAlert({ title: n.title + ' 版本', icon: '🗂️',
      message: txt + '\n\n选定/对比在节点工作台视频页操作，画布与版本树同源。' });
  }
  async function loadCanvas() {
    const body = document.getElementById('canvasBody');
    if (!body || !C) return;
    try {
      C.data = await api3(`/api/projects/${encodeURIComponent(C.pid)}/canvas?ep=${C.ep}`);
    } catch (e) { body.innerHTML = '<div class="hint">画布加载失败：' + esc3(e.message) + '</div>'; return; }
    C.vp = { ...C.data.layout.viewport };
    paintCanvasShell();
  }
  function storyboardHtml() {
    const rows = C.data.storyboard || [];
    if (!rows.length) return '';
    return `<div class="panel-box cv3-panel"><h3 style="margin:0 0 8px">分镜组（脚本节点 · 勾选批量生成段视频）</h3>
      <table><tr><th></th><th>镜头</th><th>时长</th><th>运镜</th><th>起点</th><th>台词</th></tr>
      ${rows.map((r, i) => `<tr><td><input type="checkbox" data-cv3-shot="${i}"></td>
        <td>${esc3(r.shot)}</td><td>${r.duration || ''}s</td><td>${esc3(r.move)}</td>
        <td>${esc3(r.start)}</td><td>${esc3(r.dialogue)}</td></tr>`).join('')}
      </table>
      <div style="margin-top:8px;display:flex;gap:6px">
        <button class="btn btn-primary btn-sm" id="cv3Batch">整组执行（Muse ¥0 建任务）</button>
        <span class="hint">按分镜顺序对应段节点生成；无对应段时先在节点工作台建段。</span></div></div>`;
  }
  function historyHtml() {
    const rows = (C.data.history || []).slice(0, 20);
    if (!rows.length) return '';
    return `<div class="panel-box cv3-panel"><h3 style="margin:0 0 8px">生成历史（点击定位节点）</h3>
      ${rows.map(h => `<div style="font-size:12px;padding:4px 0;cursor:pointer" data-cv3-hist="${esc3((h.node || {}).id || '')}">
        ${esc3(h.kind || '')} · ${esc3(h.status || '')} · ${esc3((h.node || {}).label || (h.node || {}).id || '')}
        <span style="color:#9fb3c8">${esc3(String(h.created_at || '').replace('T', ' ').slice(0, 19))}</span></div>`).join('')}
      </div>`;
  }
  function paintCanvasShell() {
    const body = document.getElementById('canvasBody');
    const eps = C.data.episodes || [C.ep];
    body.innerHTML = `
    <div class="page-head"><button class="back" onclick="showPage('home')">←</button><h2>无限画布</h2>
      <span class="sub">参考关系可视化 · 节点单独打磨 · 连线传首帧/尾帧/参考图</span></div>
    <div class="cv3-bar">
      <select id="cv3Proj" class="cpill"></select>
      <select id="cv3Ep" class="cpill">${eps.map(e =>
        `<option ${e === C.ep ? 'selected' : ''}>${e}</option>`).join('')}</select>
      <button class="btn btn-ghost btn-sm" id="cv3Fit">适合屏幕</button>
      <button class="btn btn-ghost btn-sm" id="cv3Reset">重置视图</button>
      <span class="cpill" id="cv3Zoom">100%</span>
      <button class="btn btn-ghost btn-sm" id="cv3Organize">整理画布</button>
      <label style="font-size:12px"><input type="checkbox" id="cv3Snap" ${C.snap ? 'checked' : ''}> 网格吸附</label>
      <label style="font-size:12px"><input type="checkbox" id="cv3Hide" ${C.hideEdges ? 'checked' : ''}> 隐藏连线</label>
      <select id="cv3Add" class="cpill"><option value="">＋ 添加节点…</option>
        ${Object.entries(KIND_LABEL).map(([k, v]) => `<option value="${k}">${v}节点</option>`).join('')}</select>
      <button class="btn btn-ghost btn-sm" id="cv3Group">打组（选中）</button>
      <button class="btn btn-ghost btn-sm" id="cv3Del">删除自由节点</button>
      <span class="hint">拖空白平移 · 滚轮缩放 · Shift 拖框选 · 双击空白加节点 · 拖端口连线</span>
    </div>
    <div class="cv3-wrap" id="cv3Wrap"><div class="cv3-grid"></div>
      <div class="cv3-world" id="cv3World"></div>
      <canvas class="cv3-mini" id="cv3Mini" width="180" height="120"></canvas></div>
    ${storyboardHtml()}${historyHtml()}`;
    paintNodes(); applyVp();
    const projSel = document.getElementById('cv3Proj');
    api3('/api/projects').then(list => {
      projSel.innerHTML = (list || []).map(p =>
        `<option value="${esc3(p.id)}" ${p.id === C.pid ? 'selected' : ''}>${esc3(projLabel3(p))}</option>`).join('');
    }).catch(() => {});
    projSel.onchange = () => { C.pid = projSel.value; C.ep = 'EP001'; C.sel.clear(); loadCanvas(); };
    document.getElementById('cv3Ep').onchange = e => { C.ep = e.target.value; C.sel.clear(); loadCanvas(); };
    document.getElementById('cv3Fit').onclick = fit;
    document.getElementById('cv3Reset').onclick = () => { C.vp = { x: 0, y: 0, k: 1 }; applyVp(); persistVp(); };
    document.getElementById('cv3Organize').onclick = organize;
    document.getElementById('cv3Snap').onchange = e => { C.snap = e.target.checked; };
    document.getElementById('cv3Hide').onchange = e => { C.hideEdges = e.target.checked; drawEdges(); };
    document.getElementById('cv3Add').onchange = e => {
      if (e.target.value) addFree(e.target.value, 200, 200);
      e.target.value = '';
    };
    document.getElementById('cv3Group').onclick = groupSel;
    document.getElementById('cv3Del').onclick = delFree;
    const batch = document.getElementById('cv3Batch');
    if (batch) batch.onclick = batchShots;
    document.querySelectorAll('[data-cv3-hist]').forEach(el => el.onclick = () => {
      const id = [...C.nodes.keys()].find(k => k.endsWith(':' + el.dataset.cv3Hist) || k === el.dataset.cv3Hist);
      if (!id || !C.pos[id]) { toast3('该任务节点不在当前画布'); return; }
      const wrap = document.getElementById('cv3Wrap');
      C.vp.x = -C.pos[id].x * C.vp.k + wrap.clientWidth / 2 - 115;
      C.vp.y = -C.pos[id].y * C.vp.k + wrap.clientHeight / 2 - 60;
      C.sel = new Set([id]); paintSel(); applyVp(); persistVp();
    });
    bindViewport();
  }
  function addFree(kind, x, y) {
    const id = 'free-' + Date.now().toString(36);
    C.data.layout.free_nodes.push({ id, kind, title: KIND_LABEL[kind] + '节点',
      prompt: '', path: '', group: '' });
    C.data.layout.positions[id] = { x, y };
    paintNodes(); saveSoon();
  }
  async function groupSel() {
    if (C.sel.size < 2) { toast3('先框选或 Shift 点选至少 2 个节点'); return; }
    const title = await window.appPrompt({ title: '新建分组', icon: '🗂️',
      label: '分组名', value: '分镜组', okText: '打组' });
    if (!title) return;
    C.data.layout.groups.push({ id: 'g' + Date.now().toString(36), title,
      members: [...C.sel] });
    saveSoon(); toast3(`已打组「${title}」（${C.sel.size} 个节点）`);
  }
  function delFree() {
    const before = C.data.layout.free_nodes.length;
    C.data.layout.free_nodes = C.data.layout.free_nodes.filter(n => !C.sel.has(n.id));
    if (C.data.layout.free_nodes.length === before) {
      toast3('派生节点不能在画布删（去节点工作台草稿箱）；只删自由节点'); return;
    }
    C.sel.clear(); paintNodes(); saveSoon(); toast3('自由节点已删除');
  }
  async function batchShots() {
    const checked = [...document.querySelectorAll('[data-cv3-shot]:checked')]
      .map(el => C.data.storyboard[+el.dataset.cv3Shot]);
    if (!checked.length) { toast3('先勾选分镜'); return; }
    const segs = allNodes().filter(n => n.kind === 'video');
    let done = 0;
    for (const shot of checked) {
      const seg = segs[checked.indexOf(shot)] || segs.find(s =>
        (s.prompt || '').includes(shot.shot));
      if (!seg) continue;
      try {
        await api3(`/api/projects/${encodeURIComponent(C.pid)}/canvas/generate?ep=${C.ep}`,
          { method: 'POST', body: JSON.stringify({ target_id: seg.id, kind: 'video',
            mode: 'reference_image', suite: 'muse',
            prompt: shot.first_frame_prompt || shot.start || seg.prompt || shot.title,
            params: { duration: shot.duration || 5 } }) });
        done++;
      } catch (e) { toast3(shot.shot + ' 建任务失败：' + e.message); }
    }
    toast3(done ? `已整组建 ${done} 个 Muse 任务` : '没有对应段节点，先在节点工作台建段');
    loadCanvas();
  }
  function bindViewport() {
    const wrap = document.getElementById('cv3Wrap');
    if (!wrap) return;
    wrap.addEventListener('wheel', e => {
      e.preventDefault();
      const r = wrap.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const k2 = Math.min(3, Math.max(0.1, C.vp.k * (e.deltaY < 0 ? 1.1 : 0.9)));
      C.vp.x = mx - (mx - C.vp.x) * k2 / C.vp.k;
      C.vp.y = my - (my - C.vp.y) * k2 / C.vp.k;
      C.vp.k = k2; applyVp(); persistVp();
    }, { passive: false });
    wrap.addEventListener('dblclick', async e => {
      if (e.target.closest('.cv3-node')) return;
      const r = wrap.getBoundingClientRect();
      const kind = await window.appPrompt({ title: '添加节点', icon: '➕',
        label: '节点类型', value: 'text', okText: '添加',
        options: Object.entries(KIND_LABEL).map(([v, l]) => ({ value: v, label: l + '节点（' + v + '）' })) });
      if (!kind || !KIND_LABEL[kind]) return;
      addFree(kind, (e.clientX - r.left - C.vp.x) / C.vp.k,
        (e.clientY - r.top - C.vp.y) / C.vp.k);
    });
    wrap.addEventListener('pointerdown', e => {
      if (e.target.closest('.cv3-node,.cv3-mini')) return;
      const r = wrap.getBoundingClientRect();
      if (e.shiftKey) { // 框选
        const box = document.createElement('div');
        box.className = 'cv3-box'; wrap.appendChild(box);
        const sx = e.clientX - r.left, sy = e.clientY - r.top;
        const move = ev => {
          const x = ev.clientX - r.left, y = ev.clientY - r.top;
          box.style.left = Math.min(sx, x) + 'px'; box.style.top = Math.min(sy, y) + 'px';
          box.style.width = Math.abs(x - sx) + 'px'; box.style.height = Math.abs(y - sy) + 'px';
        };
        const up = ev => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          const x1 = (Math.min(sx, ev.clientX - r.left) - C.vp.x) / C.vp.k;
          const y1 = (Math.min(sy, ev.clientY - r.top) - C.vp.y) / C.vp.k;
          const x2 = (Math.max(sx, ev.clientX - r.left) - C.vp.x) / C.vp.k;
          const y2 = (Math.max(sy, ev.clientY - r.top) - C.vp.y) / C.vp.k;
          C.sel = new Set(Object.entries(C.pos)
            .filter(([, p]) => p.x >= x1 && p.x <= x2 && p.y >= y1 && p.y <= y2)
            .map(([id]) => id));
          box.remove(); paintSel();
          toast3(`已框选 ${C.sel.size} 个节点`);
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
        return;
      }
      C.sel.clear(); paintSel();
      const sx = e.clientX, sy = e.clientY, ox = C.vp.x, oy = C.vp.y;
      const move = ev => { C.vp.x = ox + ev.clientX - sx; C.vp.y = oy + ev.clientY - sy; applyVp(); };
      const up = () => {
        document.removeEventListener('pointermove', move);
        document.removeEventListener('pointerup', up);
        persistVp();
      };
      document.addEventListener('pointermove', move);
      document.addEventListener('pointerup', up);
    });
    document.onkeydown = e => {
      if (!document.getElementById('cv3Wrap') ||
          e.target.closest('textarea,input,select')) return;
      if (e.key === 'Delete' || e.key === 'Backspace') delFree();
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'g') { e.preventDefault(); groupSel(); }
      else if (e.key === '0') fit();
      else if (e.key === 'Escape') { C.sel.clear(); paintSel(); }
    };
  }

  /* ---- 我的创作页（原视觉设定库入口，创作页无项目图片+视频，可筛选）---- */
  let mcFilter = 'all';       // all | video | image，切换即时生效（本地过滤已加载列表）
  let mcList = null;          // 最近一次全量列表缓存
  let mcTimer = null;
  const MC_MODEL_LABEL = { muse: 'Muse · ¥0 半自动', wan3: 'Wan3.0（万相）',
    happywan: 'HappyWan', seedance: 'Seedance 2.0（火山方舟）',
    'seedance-2.5': 'Seedance 2.5（Ciyuan）', 'minimax-h3': 'MiniMax H3',
    volcengine: '火山 Seedream-5.0-flash', siliconflow: '硅基流动 Kolors',
    'siliconflow-kontext': '硅基流动 FLUX.1-Kontext-dev', minimax: 'MiniMax Image' };
  const MC_MODE_LABEL = { text_to_video: '文生视频', first_frame: '首帧生视频',
    first_last_frame: '首尾帧生视频', reference_image: '参考图生视频',
    text_to_image: '文生图' };
  const MC_STATUS_LABEL = { pending_confirm: '待确认计费', generating: '生成中',
    succeeded: '已完成', failed: '失败可重试' };
  const MC_EMPTY = { all: '还没有创作作品。去「创作」页写提示词生成第一条。',
    video: '还没有视频作品，去创作页生成。',
    image: '还没有图片作品，去创作页生成。' };

  function mcHead(counts, sub) {
    const btn = (key, label) =>
      '<button class="btn btn-sm ' + (mcFilter === key ? 'btn-primary' : 'btn-ghost') +
      '" data-mc-filter="' + key + '" aria-pressed="' + (mcFilter === key) + '">' +
      label + (counts ? '（' + counts[key] + '）' : '') + '</button>';
    return '<div class="page-head"><button class="back" onclick="showPage(\'home\')">←</button>' +
      '<h2>我的创作</h2><span class="sub">' + sub + '</span></div>' +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin:0 0 14px">' +
      btn('all', '全部') + btn('video', '视频') + btn('image', '图片') + '</div>';
  }

  function mcBindFilter(body) {
    body.querySelectorAll('[data-mc-filter]').forEach(b => b.onclick = () => {
      mcFilter = b.dataset.mcFilter;
      if (mcList) renderMyCreations(); else paintMyCreations();
    });
  }

  async function paintMyCreations() {
    const body = document.getElementById('assetsBody');
    if (!body) return;
    body.innerHTML = mcHead(null, '创作页生成的无项目图片与视频') +
      '<div class="hint">加载中…</div>';
    mcBindFilter(body);
    try { mcList = await api3('/api/create-video/records') || []; }
    catch (e) {
      body.innerHTML = mcHead(null, '创作页生成的无项目图片与视频') +
        '<div class="hint" style="padding:18px 0">加载失败：' + esc3(e.message) +
        ' <button class="btn btn-ghost btn-sm" data-mc-reload="1">重试加载</button></div>';
      mcBindFilter(body);
      const rb = body.querySelector('[data-mc-reload]');
      if (rb) rb.onclick = () => paintMyCreations();
      return;
    }
    renderMyCreations();
  }

  function renderMyCreations() {
    const body = document.getElementById('assetsBody');
    if (!body || !mcList) return;
    const kindOf = r => r.kind === 'image' ? 'image' : 'video';
    const counts = { all: mcList.length,
      video: mcList.filter(r => kindOf(r) === 'video').length,
      image: mcList.filter(r => kindOf(r) === 'image').length };
    const list = mcFilter === 'all' ? mcList
      : mcList.filter(r => kindOf(r) === mcFilter);
    body.innerHTML = mcHead(counts,
      '创作页生成的无项目图片与视频 · 共 ' + counts.all + ' 条') +
      (list.length
        ? '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px">' +
          list.map(r => {
            const kind = kindOf(r);
            const when = r.created_at
              ? new Date(r.created_at * 1000).toLocaleString() : '';
            const cost = r.estimated_cost === 0 ? '¥0'
              : '¥' + Number(r.estimated_cost || 0).toFixed(2) +
                (r.price_estimated ? '（估算）' : '');
            const st = MC_STATUS_LABEL[r.status] || r.status;
            const media = r.status === 'succeeded' && r.output_path
              ? (kind === 'image'
                ? '<img style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:10px;background:#000" src="/api/create-video/records/' + r.id + '/file?kind=output">'
                : '<video controls preload="metadata" style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:10px;background:#000" src="/api/create-video/records/' + r.id + '/file?kind=output"></video>')
              : '<div style="width:100%;aspect-ratio:16/9;border-radius:10px;background:rgba(255,255,255,.05);display:flex;align-items:center;justify-content:center;color:#9fb3c8;font-size:13px">' +
                (r.status === 'generating' ? '⏳ 生成中…' : r.status === 'failed' ? '⚠️ 生成失败' : st) + '</div>';
            const imgs = (r.images || []).map((_, i) =>
              '<img src="/api/create-video/records/' + r.id + '/file?kind=image&index=' + i +
              '" style="width:36px;height:36px;object-fit:contain;border-radius:6px">').join(' ');
            return '<div class="panel-box">' + media +
              '<div style="margin:8px 0 4px;font-size:13px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">' + esc3(r.prompt) + '</div>' +
              '<div style="font-size:11.5px;color:#9fb3c8;line-height:1.7">' +
              (kind === 'image' ? '图片' : '视频') + ' · ' +
              esc3(MC_MODEL_LABEL[r.model] || r.model) + ' · ' +
              esc3(kind === 'image' && r.mode === 'reference_image' ? '参考图生图' : (MC_MODE_LABEL[r.mode] || r.mode)) + '<br>' +
              esc3(r.aspect) + (kind === 'image' ? '' : ' · ' + r.duration + '秒' +
                (r.resolution ? ' · ' + esc3(r.resolution) : '')) +
              ' · ' + cost + ' · ' + st +
              (r.task_status ? ' · 队列 ' + esc3(r.task_status) : '') +
              (r.attached ? ' · 已挂 ' + esc3(r.attached.project_id) + ' ' +
                esc3(r.attached.episode || '') + ' ' + esc3(r.attached.segment || '') : '') +
              (when ? '<br>' + when : '') + '</div>' +
              (imgs ? '<div style="display:flex;gap:6px;margin-top:6px">' + imgs + '</div>' : '') +
              (r.error ? '<div style="color:#ffb4ab;font-size:12px;margin-top:6px">' + esc3(r.error) + '</div>' : '') +
              '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">' +
              (r.status === 'succeeded'
                ? '<a class="btn btn-ghost btn-sm" href="/api/create-video/records/' + r.id + '/file?kind=output&download=1">⬇ 下载</a>' +
                  '<button class="btn btn-primary btn-sm" data-mc-attach="' + r.id + '" data-mc-kind="' + kind + '">挂到项目</button>'
                : '') +
              (r.status === 'failed'
                ? '<button class="btn btn-primary btn-sm" data-mc-retry="' + r.id + '">重试</button>' : '') +
              '<button class="btn btn-ghost btn-sm" data-mc-reuse="' + r.id + '">复用提示词</button>' +
              (r.status !== 'generating'
                ? '<button class="btn btn-ghost btn-sm" data-mc-del="' + r.id + '" style="color:#ff9d94">删除</button>' : '') +
              '</div></div>';
          }).join('') + '</div>'
        : '<div class="hint" style="padding:18px 0">' + MC_EMPTY[mcFilter] + '</div>');
    mcBindFilter(body);
    body.querySelectorAll('[data-mc-attach]').forEach(b =>
      b.onclick = () => window.__attachCreation(b.dataset.mcAttach, b.dataset.mcKind, paintMyCreations));
    body.querySelectorAll('[data-mc-retry]').forEach(b => b.onclick = async () => {
      try {
        await api3('/api/create-video/records/' + b.dataset.mcRetry + '/retry', { method: 'POST' });
        toast3('已重新提交生成'); paintMyCreations();
      } catch (e) { toast3('重试失败：' + e.message); }
    });
    body.querySelectorAll('[data-mc-reuse]').forEach(b => b.onclick = () => {
      const r = mcList.find(x => x.id === b.dataset.mcReuse);
      if (!r) return;
      if (typeof showPage === 'function') showPage('home');
      setTimeout(() => {
        const kindSel = document.getElementById('cvKind');
        const kind = r.kind === 'image' ? 'image' : 'video';
        if (kindSel && kindSel.value !== kind) {
          kindSel.value = kind;
          kindSel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        const setIf = (id, val) => {
          const el = document.getElementById(id);
          if (el && val && [...el.options].some(o => o.value === String(val))) {
            el.value = String(val);
            el.dispatchEvent(new Event('change', { bubbles: true }));
          }
        };
        setIf('cvModel', r.model); setIf('cvMode', r.mode);
        setIf('cvAspect', r.aspect); setIf('cvResolution', r.resolution);
        const dur = document.getElementById('cvDurationVal');
        if (dur && r.duration) { dur.value = r.duration; dur.dispatchEvent(new Event('change', { bubbles: true })); }
        const input = document.getElementById('mainInput');
        if (input) {
          input.value = r.prompt || '';
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.focus();
        }
        window.scrollTo({ top: 0, behavior: 'smooth' });
        toast3('已填回创作页输入框，改完点 ↑ 重新生成（参考图需重新上传）');
      }, 60);
    });
    body.querySelectorAll('[data-mc-del]').forEach(b => b.onclick = async () => {
      const ok = await window.appConfirm({ title: '删除这条创作', icon: '🗑️', danger: true,
        message: '记录和文件会一并删除，不能恢复。', okText: '删除', cancelText: '取消' });
      if (!ok) return;
      try {
        await api3('/api/create-video/records/' + b.dataset.mcDel, { method: 'DELETE' });
        toast3('已删除'); paintMyCreations();
      } catch (e) { toast3('删除失败：' + e.message); }
    });
    clearTimeout(mcTimer);
    if (mcList.some(r => r.status === 'generating')) {
      mcTimer = setTimeout(() => {
        if (document.querySelector('[data-mc-filter]')) paintMyCreations();
      }, 6000);
    }
  }

  /* ---- 作品挂项目对话框（图片选类别 / 视频选项目→剧集）---- */
  window.__attachCreation = async function (rid, kind, done) {
    let opts;
    try { opts = await api3('/api/create/attach-options'); }
    catch (e) { toast3('挂载选项加载失败：' + e.message); return; }
    const projects = opts.projects || [];
    if (!projects.length) { toast3('还没有可挂的项目，先建项目'); return; }
    const pid = await window.appPrompt({ title: '挂到项目', icon: '📎',
      label: '选择项目', value: projects[0].id, okText: '下一步',
      options: projects.map(p => ({ value: p.id, label: projLabel3(p) })) });
    if (!pid) return;
    const proj = projects.find(p => p.id === pid.trim());
    if (!proj) { toast3('项目不存在：' + pid); return; }
    const body = { project_id: proj.id };
    if (kind === 'video') {
      if (!proj.episodes.length) { toast3('该项目还没有剧集，先在工作室建集'); return; }
      const ep = await window.appPrompt({ title: '选剧集', icon: '🎬',
        label: '视频必须选集', value: proj.episodes[0], okText: '下一步',
        options: proj.episodes.map(e => ({ value: e, label: e })) });
      if (!ep) return;
      body.episode = ep.trim();
      body.select = await window.appConfirm({ title: '设为选定版？', icon: '🎬',
        message: '挂入后设为该段选定版，参与拼接/尾帧接力。',
        okText: '设为选定版', cancelText: '只挂入' });
    } else {
      const cat = await window.appPrompt({ title: '图片用途类别', icon: '🖼️',
        label: '挂入项目后作什么参考', value: 'scene', okText: '下一步',
        options: [{ value: 'character', label: '角色（character）' },
          { value: 'scene', label: '场景（scene）' },
          { value: 'prop', label: '道具（prop）' },
          { value: 'product', label: '商品（product）' }] });
      if (!cat) return;
      body.category = cat.trim();
      body.name = (await window.appPrompt({ title: '资产名称', icon: '🏷️',
        label: '资产名称（留空用提示词）', value: '', okText: '挂入' })) || '';
    }
    try {
      const out = await api3(`/api/create-video/records/${rid}/attach`,
        { method: 'POST', body: JSON.stringify(body) });
      const a = out.attached;
      toast3(kind === 'video'
        ? `已挂到 ${a.project_id} ${a.episode} 段 ${a.segment} v${a.version}${a.selected ? '（选定）' : ''}`
        : `已挂到 ${a.project_id} 作参考图 ${a.ref}「${a.name}」`);
      if (done) done();
    } catch (e) { toast3('挂载失败：' + e.message); }
  };

  /* ---- 入口覆盖：画布页 / 我的创作页 + 左导航改名 ---- */
  ensureStyle();
  document.querySelectorAll('[data-nav="assets"] .lbl').forEach(el => { el.textContent = '我的创作'; });
  document.querySelectorAll('.tabbar [data-nav="assets"]').forEach(el => {
    el.childNodes.forEach(n => { if (n.nodeType === 3) n.textContent = '创作'; });
  });
  window.paintCanvas = async function () {
    ensureStyle();
    if (!C) {
      let pid = new URLSearchParams(location.search).get('pid') || '';
      if (!pid) {
        try {
          const list = await api3('/api/projects');
          pid = (list && list[0] && list[0].id) || '';
        } catch (e) { /* 未登录等 */ }
      }
      C = { pid, ep: 'EP001', data: null, nodes: new Map(), sel: new Set(),
        vp: { x: 0, y: 0, k: 1 }, snap: true, hideEdges: false, pos: {} };
    }
    if (!C.pid) {
      document.getElementById('canvasBody').innerHTML =
        '<div class="page-head"><h2>无限画布</h2></div>' +
        '<div class="hint" style="padding:18px 0">还没有项目。先建项目并跑出分镜，画布会把文本/资产/段视频铺成节点。</div>';
      return;
    }
    loadCanvas();
  };
  window.paintAssets = paintMyCreations;
})();
