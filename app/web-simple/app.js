/* 前端流程骨架：真实调用本地 FastAPI；静态发布时自动降级为演示模式（只读）。 */
const state = { online: false, health: null, projects: [], project: null, docs: {}, step: 0, busy: null, assets: [] };

const STEPS = [
  { id: 'brief',    label: '卖点',     doc: '卖点' },
  { id: 'scenes',   label: '实景',     doc: '场景登记' },
  { id: 'script',   label: '剧本',     doc: '剧本.md',       stage: 'write' },
  { id: 'look',     label: '视觉设定', doc: '视觉设定.md',   stage: 'assets' },
  { id: 'board',    label: '分镜',     doc: '分镜.md',       stage: 'storyboard' },
  { id: 'prompts',  label: '视频提示词', doc: '视频提示词.md' },
  { id: 'produce',  label: '生产',     doc: null }
];

const DEMO = {
  project: { id: 'minsu_demo', title: '厦门海景民宿·20s宣传', aspect: '9:16', seconds: 22, episode: 'EP001',
    shot_count: 5, docs: [
      { name: '剧本.md', exists: true }, { name: '视觉设定.md', exists: true }, { name: '分镜.md', exists: true },
      { name: '图片提示词.md', exists: false }, { name: '视频提示词.md', exists: false } ] },
  docs: {
    '卖点': [
      '# 民宿卖点', '', '## 一句话卖点', '一线海景、日落阳台、步行 5 分钟到沙滩',
      '', '## 客群', '25–35 岁情侣 / 年轻夫妻，周末度假', '', '## 出镜方式', 'B 旁白（空镜 + 画外音）'
    ].join('\n'),
    '场景登记': [
      '# 场景登记（民宿实景）', '', '## REF-SCENE-01 · 三层海景阳台（东向）',
      '- 地点：三层海景阳台（东向）',
      '- 锚点：白色矮墙、深灰防腐木地板、右侧藤编双人椅、左侧方形立柱，海平线在画面上 1/3',
      '', '## REF-SCENE-02 · 二层 201 大床房（落地窗）', '- 地点：二层 201 大床房（落地窗）'
    ].join('\n'),
    '剧本.md': [
      '# EP001 厦门海景民宿', '', '## EP001-SC001 内 · 二层 201 大床房（落地窗） · 晨', '',
      '晨光透过整面落地窗铺满床面。窗外海平线在画面上方三分之一处。', '', '[VO] 周末，就该这么醒来。',
      '', '## EP001-SC002 外 · 三层海景阳台（东向） · 日落前', '',
      '藤编双人椅浸在暖金色逆光里，远处海面开始泛橘。', '', '[VO] 阳台上，等一场日落。'
    ].join('\n'),
    '视觉设定.md': [
      '# EP001 视觉设定', '', '## 地点 · 三层海景阳台（东向）',
      '- 控制：白色矮墙、深灰防腐木地板、右侧藤编双人椅、左侧方形立柱、海平线在画面上 1/3',
      '- 连戏锁：LOCK-BALCONY · 锁定词：`white low parapet, dark gray wood deck, rattan double chair at frame right`',
      '', '## 人物 · 旁白', '- 声线：温暖女声，语速偏慢'
    ].join('\n'),
    '分镜.md': [
      '# EP001 分镜 · 厦门海景民宿', '', '- 出镜方式：B 旁白（空镜 + VO）', '',
      '## SHOT-EP001-01 · 晨光醒来', '- 来源：EP001-SC001 内 · 二层 201 大床房（落地窗）· 晨', '- 时长：4s',
      '- 景别/机位：中景，机位在床尾偏右、略低角度，视线向落地窗', '- 运镜：固定',
      '- 起点：晨光透过整面落地窗铺在白色床面上', '- 终点：同起点，留给晨光呼吸',
      '- 声音：[VO] 周末，就该这么醒来。（约 2.1s）', '- 输入参考图：无（待补参考图：二层 201 大床房实景照片）',
      '', '### 首帧提示词', '> 9:16 vertical frame. Interior of a modern minimalist hotel bedroom, early morning…',
      '', '## SHOT-EP001-03 · 阳台上，等一场日落', '- 来源：EP001-SC003 外 · 三层海景阳台（东向）· 日落前',
      '- 时长：5s', '- 景别/机位：全景，机位在阳台内侧略低角度向东拍，藤编椅在画右、立柱在画左', '- 运镜：固定',
      '- 声音：[VO] 阳台上，等一场日落。（约 2.3s）',
      '- 输入参考图：无（待补参考图：三层海景阳台实景照片）', '', '### 首帧提示词',
      '> 9:16 vertical frame. Exterior of a small rooftop balcony terrace, late afternoon before sunset…'
    ].join('\n')
  }
};

/* ---------- 基础 ---------- */
const $ = (sel, root) => (root || document).querySelector(sel);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fmtSize = n => n ? (n > 1024 ? (n / 1024).toFixed(1) + ' KB' : n + ' B') : '';
const fmtTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) : '';

async function api(path, opts) {
  if (!state.online) throw new Error('offline');
  const res = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts));
  if (!res.ok) {
    let msg = res.status + ' ' + res.statusText;
    try { const j = await res.json(); if (j.detail) msg = j.detail; } catch (e) {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

function toast(text, ms) {
  const el = $('#toast'); el.textContent = text; el.classList.add('show');
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('show'), ms || 2600);
}

/* ---------- markdown（够用即可）：标题/列表/引用/粗体/行内代码，够渲染五份文档 ---------- */
function mdToHtml(md) {
  const lines = String(md || '').split(/\r?\n/);
  const out = []; let inCode = false, inList = false;
  const inline = s => esc(s).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '');
    if (/^```/.test(line)) { inCode = !inCode; out.push(inCode ? '<pre><code>' : '</code></pre>'); continue; }
    if (inCode) { out.push(esc(line) + '\n'); continue; }
    if (!line.trim()) { if (inList) { out.push('</ul>'); inList = false; } continue; }
    let m;
    if ((m = line.match(/^(#{1,3})\s+(.*)$/))) {
      if (inList) { out.push('</ul>'); inList = false; }
      const lv = m[1].length; out.push(`<h${lv}>${inline(m[2])}</h${lv}>`); continue;
    }
    if (/^---+$/.test(line.trim())) { if (inList) { out.push('</ul>'); inList = false; } out.push('<hr>'); continue; }
    if ((m = line.match(/^-\s+(.*)$/))) {
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push(`<li>${inline(m[1])}</li>`); continue;
    }
    if ((m = line.match(/^>\s?(.*)$/))) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push(`<blockquote>${inline(m[1])}</blockquote>`); continue;
    }
    if (inList) { out.push('</ul>'); inList = false; }
    out.push(`<p>${inline(line)}</p>`);
  }
  if (inList) out.push('</ul>');
  if (inCode) out.push('</code></pre>');
  return `<div class="md">${out.join('')}</div>`;
}

/** 分镜.md → 镜头卡数组：逐 SHOT 段抽时长/景别/运镜/声音/参考图/首帧提示词。 */
function parseShots(md) {
  const parts = String(md || '').split(/^## (SHOT-[^\n]*)$/m);
  const shots = [];
  for (let i = 1; i < parts.length; i += 2) {
    const title = parts[i].trim(), body = parts[i + 1] || '';
    const field = k => { const m = body.match(new RegExp('^- ' + k + '[：:]\\s*(.*)$', 'm')); return m ? m[1].trim() : ''; };
    const prompt = (body.match(/### 首帧提示词\s*\n+>\s*([\s\S]*?)(?:\n## |\n### |$)/) || [])[1] || '';
    shots.push({ title, dur: field('时长'), size: field('景别/机位'), move: field('运镜'),
      sound: field('声音'), ref: field('输入参考图'), src: field('来源'), prompt: prompt.trim() });
  }
  return shots;
}

/* ---------- 数据 ---------- */
async function loadProjects() {
  if (!state.online) { state.projects = [DEMO.project]; return; }
  state.projects = await api('/api/projects');
}

async function loadProject(pid) {
  if (!state.online) { state.project = Object.assign({}, DEMO.project); state.docs = DEMO.docs; return; }
  state.project = await api('/api/projects/' + encodeURIComponent(pid));
  state.docs = {};
}

async function loadDoc(name) {
  if (!name) return null;
  if (!state.online) {
    if (state.docs[name]) return state.docs[name];
    const d = { name, exists: !!DEMO.docs[name], content: DEMO.docs[name] || '', mtime: 0 };
    state.docs[name] = d; return d;
  }
  if (state.docs[name]) return state.docs[name];
  const d = await api(`/api/projects/${encodeURIComponent(state.project.id)}/docs/${encodeURIComponent(name)}?ep=${state.project.episode}`);
  state.docs[name] = d; return d;
}

/** 步骤条状态：done（文档已存在/卖点已写） / todo / lock（生产步未接入常锁）。 */
function docStatus(name) {
  if (!name) return 'lock';
  if (name === '卖点' || name === '场景登记') {
    const d = state.docs[name];
    return d && d.content && d.content.trim().length > 60 ? 'done' : 'todo';
  }
  if (!state.online) return (DEMO.docs[name] ? 'done' : 'todo');
  const d = (state.project.docs || []).find(x => x.name === name);
  return d && d.exists ? 'done' : 'todo';
}

/* ---------- 路由：#/ 首页 · #/p/<id>/<step> 项目步 · #/manju · #/assets ---------- */
function route() {
  const hash = location.hash.replace(/^#/, '') || '/';
  const m = hash.match(/^\/p\/([^/]+)(?:\/([^/]+))?/);
  document.querySelectorAll('[data-nav]').forEach(a => a.classList.remove('active'));
  if (m) return openProject(decodeURIComponent(m[1]), m[2] || 'brief');
  if (hash.startsWith('/manju')) { setNav('manju'); return renderManju(); }
  if (hash.startsWith('/assets')) { setNav('assets'); return renderAssets(); }
  setNav('home'); return renderHome();
}
function setNav(k) { const a = document.querySelector(`[data-nav="${k}"]`); if (a) a.classList.add('active'); }

/* ---------- 首页 ---------- */
async function renderHome() {
  const view = $('#view');
  view.innerHTML = '<div class="muted">加载中…</div>';
  try { await loadProjects(); } catch (e) { toast('读取项目失败：' + e.message); state.projects = []; }
  const cards = state.projects.map(p => {
    const ready = (p.docs || []).filter(d => d.exists).length;
    return `<a class="card" href="#/p/${encodeURIComponent(p.id)}/brief">
      <h3>${esc(p.title)}</h3>
      <p>${esc(p.aspect)} · ${esc(p.seconds || 20)}s · ${p.shot_count || 0} 镜</p>
      <div class="meta"><span class="pill">${ready}/5 文档</span>
      <span class="pill ${ready >= 3 ? 'ok' : 'warn'}">${ready >= 3 ? '可分镜' : '制作中'}</span></div>
    </a>`;
  }).join('');

  view.innerHTML = `
  <div class="page-head"><div><h1>你好，今天想创作什么？</h1>
    <p class="sub">输入民宿卖点，或贴一段小说；也可以直接进现有项目继续。</p></div></div>

  <div class="composer">
    <div class="mode"><button class="on" data-mode="gen">生成</button><button data-mode="canvas">画布</button></div>
    <textarea id="idea" placeholder="例如：厦门一线海景民宿，阳台看日落，步行 5 分钟到沙滩，想做 20 秒竖屏宣传片…"></textarea>
    <div class="composer-foot">
      <select class="select" id="aspect"><option>9:16</option><option>16:9</option></select>
      <select class="select" id="seconds"><option value="20">20s</option><option value="22" selected>22s</option><option value="30">30s</option></select>
      <span class="pill">视频：MiniMax H3</span><span class="pill">文本：${esc(state.health ? state.health.llm_model : '未连接')}</span>
      <span class="spacer"></span>
      <button class="btn" id="start">开始创作</button>
    </div>
  </div>

  <div class="chips">
    <button class="chip" data-go="minsu">/民宿宣传片</button>
    <button class="chip" data-go="manju">/漫剧一键成片</button>
    <button class="chip" data-go="assets">/角色三视图</button>
    <button class="chip" data-go="assets">/场景锚点</button>
  </div>

  <div class="section"><h2>我的项目</h2>
    <div class="grid">
      ${cards || ''}
      <button class="card newcard" id="newproj">＋ 新建民宿项目</button>
    </div>
  </div>

  <div class="section"><h2>工作流</h2>
    <div class="grid">
      <a class="card" href="#/p/${state.projects[0] ? encodeURIComponent(state.projects[0].id) : 'minsu_test'}/brief">
        <h3>民宿宣传 · 7 步</h3><p>卖点 → 实景 → 剧本 → 视觉设定 → 分镜 → 视频提示词 → 生产</p></a>
      <a class="card" href="#/manju"><h3>漫剧 · 8 步</h3><p>原著 → 分集 → 剧本 → 资产 → 分镜 → 出片 → 剪辑</p></a>
      <div class="card"><h3>画布</h3><p>无限画布编排（M2，占位）</p></div>
    </div>
  </div>`;

  $('#start').onclick = () => openNewProject($('#idea').value.trim(), $('#aspect').value, $('#seconds').value);
  $('#newproj').onclick = () => openNewProject('', '9:16', '22');
  view.querySelectorAll('[data-go]').forEach(b => b.onclick = () => {
    const t = b.dataset.go;
    location.hash = t === 'minsu' ? `#/p/${state.projects[0] ? state.projects[0].id : 'minsu_test'}/brief`
      : t === 'manju' ? '#/manju' : '#/assets';
  });
  view.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => {
    if (b.dataset.mode === 'canvas') return toast('画布在 M2 开放，当前先用 7 步流程');
    view.querySelectorAll('[data-mode]').forEach(x => x.classList.toggle('on', x === b));
  });
}

/* ---------- 新建项目：弹窗收集 id/标题/画幅/时长，创建后把首页输入的首句当卖点存入 ---------- */
function openNewProject(idea, aspect, seconds) {
  if (!state.online) return toast('静态预览：启动本地服务后才能创建项目');
  const id = 'minsu_' + Date.now().toString().slice(-6);
  const title = (idea || '').slice(0, 24) || '未命名民宿项目';
  $('#modal').classList.remove('hidden');
  $('#modal').innerHTML = `<div class="modal-box">
    <h3>新建民宿项目</h3>
    <div class="field"><label>项目 ID（英文/数字/下划线）</label><input id="m-id" value="${esc(id)}"></div>
    <div class="field"><label>标题</label><input id="m-title" value="${esc(title)}"></div>
    <div class="field"><label>画幅</label><select id="m-aspect"><option ${aspect === '9:16' ? 'selected' : ''}>9:16</option><option ${aspect === '16:9' ? 'selected' : ''}>16:9</option></select></div>
    <div class="field"><label>目标时长（秒）</label><input id="m-sec" type="number" value="${esc(seconds)}"></div>
    <div class="actions"><span class="spacer"></span>
      <button class="btn ghost" id="m-cancel">取消</button><button class="btn" id="m-ok">创建</button></div>
  </div>`;
  $('#m-cancel').onclick = () => $('#modal').classList.add('hidden');
  $('#m-ok').onclick = async () => {
    const pid = $('#m-id').value.trim();
    if (!/^[a-z0-9_-]+$/.test(pid)) return toast('项目 ID 只能用英文小写、数字、下划线');
    try {
      await api('/api/projects', { method: 'POST', body: JSON.stringify({ id: pid, title: $('#m-title').value.trim() || pid,
        aspect: $('#m-aspect').value, target_seconds: Number($('#m-sec').value) || 20 }) });
      $('#modal').classList.add('hidden');
      if (idea) await api(`/api/projects/${pid}/docs/${encodeURIComponent('卖点')}`, { method: 'PUT', body: JSON.stringify({ content: '# 民宿卖点\n\n' + idea + '\n' }) });
      toast('项目已创建');
      location.hash = `#/p/${pid}/brief`;
    } catch (e) { toast('创建失败：' + e.message); }
  };
}

/* ---------- 项目页 ---------- */
/** 项目页外壳：步骤条（按文档存在性打勾）+ 当前步骤面板。 */
async function openProject(pid, stepId) {
  const view = $('#view');
  view.innerHTML = '<div class="muted">加载项目…</div>';
  try { await loadProject(pid); }
  catch (e) { view.innerHTML = `<div class="locked"><h3>项目读不到</h3><p>${esc(e.message)}</p></div>`; return; }
  await Promise.all([loadDoc('卖点'), loadDoc('场景登记')].map(p => p.catch(() => null)));

  const idx = Math.max(0, STEPS.findIndex(s => s.id === stepId));
  state.step = idx;
  const p = state.project;

  const stepper = STEPS.map((s, i) => {
    const st = docStatus(s.doc);
    const cls = ['step', st === 'done' ? 'done' : '', i === idx ? 'on' : '', (!s.doc && s.id === 'produce') ? 'lock' : ''].join(' ');
    return `<button class="${cls}" data-step="${s.id}"><span class="num">${st === 'done' ? '✓' : i + 1}</span>${esc(s.label)}</button>`;
  }).join('');

  view.innerHTML = `
    <div class="crumb"><a href="#/">创作首页</a> / 民宿工作室</div>
    <div class="proj-head">
      <div><h1>${esc(p.title)}</h1>
        <div class="row"><span class="pill">${esc(p.aspect)}</span><span class="pill">${esc(p.seconds || 20)}s</span>
        <span class="pill">${p.shot_count || 0} 镜</span><span class="pill">视频：H3（未接入）</span></div></div>
      <div class="row"><span class="muted">${esc(p.id)}</span></div>
    </div>
    <div class="stepper">${stepper}</div>
    <div id="panel"></div>`;

  view.querySelectorAll('[data-step]').forEach(b => b.onclick = () => { location.hash = `#/p/${encodeURIComponent(p.id)}/${b.dataset.step}`; });
  await renderStep(idx);
}

/** 面板统一外壳：标题 + 提示 + 右侧动作区 + 内容体。 */
function panelShell(title, hint, actions, body) {
  return `<div class="panel"><div class="panel-head"><h2>${esc(title)}</h2>
    <span class="hint">${esc(hint || '')}</span><span class="spacer"></span>${actions || ''}</div>
    <div class="panel-body">${body}</div></div>`;
}

/** 步骤分发：1 卖点 / 2 实景 / 6-7 锁定页 / 3-5 阶段文档（含分镜卡片视图）。 */
async function renderStep(idx) {
  const step = STEPS[idx], panel = $('#panel');
  const doc = await loadDoc(step.doc).catch(() => null);
  const status = doc && doc.exists ? `<span class="pill ok">已生成 ${fmtSize(doc.size)}</span>` : '<span class="pill warn">未生成</span>';

  if (step.id === 'brief') return renderBrief(doc);
  if (step.id === 'scenes') return renderScenes(doc);
  if (step.id === 'prompts') return renderPromptsLocked();
  if (step.id === 'produce') return renderProduceLocked();
  return renderStageDoc(step, doc, status);
}

/* 1 卖点 */
async function renderBrief(doc) {
  const panel = $('#panel');
  panel.innerHTML = panelShell('卖点 / 业务简报', '这段文字会作为引擎的简报输入，写得越像你平时介绍客人越好',
    `<button class="btn ghost sm" id="save">保存</button>`,
    `<textarea class="editor" id="brief" style="min-height:320px">${esc(doc ? doc.content : '')}</textarea>
     <p class="muted" style="margin-top:10px">建议包含：一句话卖点、客群、必须出现的卖点、出镜方式（A 空镜 / B 旁白 / C 主理人）。</p>`);
  $('#save').onclick = async () => {
    if (!state.online) return toast('静态预览：无法保存');
    try { await api(`/api/projects/${state.project.id}/docs/${encodeURIComponent('卖点')}`, { method: 'PUT', body: JSON.stringify({ content: $('#brief').value }) });
      state.docs = {}; toast('已保存'); await openProject(state.project.id, 'brief'); } catch (e) { toast('保存失败：' + e.message); }
  };
}

/* 2 实景 */
async function renderScenes(doc) {
  const panel = $('#panel');
  let assets = [];
  if (state.online) { try { assets = await api(`/api/projects/${state.project.id}/assets`); } catch (e) {} }
  const thumbs = assets.map(a => `<div class="thumb"><img src="${a.url}" alt=""><div title="${esc(a.name)}">${esc(a.name)}</div></div>`).join('');
  panel.innerHTML = panelShell('实景登记', '照片会作为分镜的参考图，地点名会原样写进剧本场景标题',
    `<button class="btn ghost sm" id="save">保存登记</button>`,
    `<div class="drop">把民宿实景照片拖进来，或 <label style="color:var(--accent);cursor:pointer">选择文件<input type="file" id="up" multiple accept="image/*" style="display:none"></label>
       <div class="muted" style="margin-top:6px">支持 jpg / png / webp；文件名建议 balcony_01.jpg、room_01.jpg、beach_01.jpg</div></div>
     <div class="thumbs" id="thumbs">${thumbs}</div>
     <p class="muted" style="margin:16px 0 8px">场景登记（每条 = 一张照片 + 一个地点名 + 3–5 个锚点）</p>
     <textarea class="editor" id="scenes">${esc(doc ? doc.content : '')}</textarea>`);

  if ($('#up')) $('#up').onchange = async ev => {
    if (!state.online) return toast('静态预览：无法上传');
    const fd = new FormData(); [...ev.target.files].forEach(f => fd.append('files', f));
    try {
      const r = await fetch(`/api/projects/${state.project.id}/assets`, { method: 'POST', body: fd });
      if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
      toast('已上传 ' + (await r.json()).length + ' 张'); renderStep(1);
    } catch (e) { toast('上传失败：' + e.message); }
  };
  $('#save').onclick = async () => {
    if (!state.online) return toast('静态预览：无法保存');
    try { await api(`/api/projects/${state.project.id}/docs/${encodeURIComponent('场景登记')}`, { method: 'PUT', body: JSON.stringify({ content: $('#scenes').value }) });
      state.docs = {}; toast('已保存'); await openProject(state.project.id, 'scenes'); } catch (e) { toast('保存失败：' + e.message); }
  };
}

/* 3–5 阶段文档 */
async function renderStageDoc(step, doc, status) {
  const panel = $('#panel');
  const shots = step.id === 'board' && doc && doc.exists ? parseShots(doc.content) : [];
  const body = !doc || !doc.exists
    ? `<div class="locked"><span class="badge-lock">未生成</span><h3>还没有《${esc(step.doc)}》</h3>
        <p>点右上角「生成」，引擎会用 drama-skills 的 ${esc({ write: 'short-drama-write', assets: 'short-drama-assets', storyboard: 'short-drama-storyboard' }[step.stage])} 技能写出这份文档，并自动跑软门禁。</p></div>`
    : (step.id === 'board'
      ? `<div class="row" style="margin-bottom:14px"><button class="btn ghost sm" data-tab="cards">卡片</button><button class="btn ghost sm" data-tab="raw">原文</button>
         <span class="muted">${shots.length} 个镜头</span></div>
         <div id="tab-cards"><div class="shots">${shots.map(renderShot).join('') || '<div class="muted">未解析到 SHOT 段落</div>'}</div></div>
         <div id="tab-raw" class="hidden">${mdToHtml(doc.content)}</div>`
      : mdToHtml(doc.content));

  panel.innerHTML = panelShell(step.doc.replace('.md', ''), `${step.stage} · 校验通过才落盘`,
    `${status}<button class="btn sm" id="run" style="margin-left:10px">${doc && doc.exists ? '重新生成' : '生成'}</button>`, body);

  if (step.id === 'board' && doc && doc.exists) {
    const cards = $('#tab-cards'), raw = $('#tab-raw');
    panel.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => {
      cards.classList.toggle('hidden', b.dataset.tab !== 'cards');
      raw.classList.toggle('hidden', b.dataset.tab !== 'raw');
    });
  }
  $('#run').onclick = () => startRun(step);
}

function renderShot(s) {
  return `<div class="shot"><h4>${esc(s.title)}</h4>
    <div class="row" style="margin-bottom:8px">${s.dur ? `<span class="pill">${esc(s.dur)}</span>` : ''}
      ${s.move ? `<span class="pill">${esc(s.move)}</span>` : ''}</div>
    <div class="kv">
      ${s.src ? `<span>来源</span><span>${esc(s.src)}</span>` : ''}
      ${s.size ? `<span>景别/机位</span><span>${esc(s.size)}</span>` : ''}
      ${s.sound ? `<span>声音</span><span>${esc(s.sound)}</span>` : ''}
      ${s.ref ? `<span>参考图</span><span>${esc(s.ref)}</span>` : ''}
    </div>
    ${s.prompt ? `<details><summary>首帧提示词</summary><pre>${esc(s.prompt)}</pre></details>` : ''}
  </div>`;
}

/** 提交阶段任务并轮询：成功刷新项目页；校验失败把门禁原文附在面板底部。 */
async function startRun(step) {
  if (!state.online) return toast('静态预览：启动本地服务后才能生成');
  const btn = $('#run');
  btn.disabled = true; btn.textContent = '生成中…';
  const bar = document.createElement('div');
  bar.className = 'runbar'; bar.innerHTML = '<span class="spinner"></span><span id="runText">已提交任务…</span>';
  panel().querySelector('.panel-body').prepend(bar);

  try {
    const job = await api(`/api/projects/${state.project.id}/run/${step.stage}?ep=${state.project.episode}`, { method: 'POST' });
    const t0 = Date.now();
    let j = job;
    while (j.status === 'running') {
      await sleep(2000);
      $('#runText').textContent = `运行中 ${Math.round((Date.now() - t0) / 1000)}s · 阶段已跑 ${step.stage}`;
      j = await api('/api/jobs/' + job.id);
    }
    if (j.status === 'done' && j.ok) {
      toast(`《${step.doc}》已生成 · ${j.turns} 轮`);
    } else if (j.status === 'done') {
      toast('校验未通过，已转待人工；看下方校验原文');
      const box = document.createElement('pre');
      box.style.cssText = 'white-space:pre-wrap;background:#1a1210;border:1px solid #432a24;color:#e7b9b2;border-radius:8px;padding:10px;margin-top:10px;font-size:12px';
      box.textContent = j.check_output || '（无输出）';
      panel().querySelector('.panel-body').appendChild(box);
    } else {
      toast('运行失败：' + (j.error || '未知错误'));
    }
    state.docs = {};
    await openProject(state.project.id, STEPS[state.step].id);
  } catch (e) {
    toast('提交失败：' + e.message);
    btn.disabled = false; btn.textContent = '生成';
    bar.remove();
  }
}
function panel() { return $('#panel'); }

/* 6 视频提示词 */
function renderPromptsLocked() {
  $('#panel').innerHTML = panelShell('视频提示词', 'M1 下一阶段', '',
    `<div class="locked"><span class="badge-lock">M1 待接</span>
      <h3>这一层要把分镜翻成模型方言</h3>
      <p>对应 drama-skills 的 <code>short-drama-video-prompts</code>：把每镜的起止画面、动作推进、运镜动机、参考图挂载顺序写成 H3 / Seedance 能直接吃的提示词与 <code>MOTION-*</code> 编号。</p>
      <p style="margin-top:10px">界面位置已经留好；等 M1 把这一阶段接进引擎就能点「生成」。</p></div>`);
}

/* 7 生产（锁定，不触发计费） */
function renderProduceLocked() {
  $('#panel').innerHTML = panelShell('生产 / 出片', '视频模型未接入，本页不会发起任何调用', '',
    `<div class="locked"><span class="badge-lock">按你的要求：先不测视频</span>
      <h3>花钱前的最后一道闸门</h3>
      <p>接入后会是这样：先列清单（镜头数 / 秒数 / 单价 / 参考图），你确认后才真正调用；任务 ID 落盘，中断可续跑，不重复扣费。</p></div>
     <table class="cost"><thead><tr><th>模型</th><th>单价</th><th>22s 成片预估</th><th>用途</th></tr></thead><tbody>
      <tr><td>MiniMax H3</td><td>0.09 元/秒</td><td>≈ 2 元（重抽约 8–12 元）</td><td>默认，民宿试片</td></tr>
      <tr><td>Seedance</td><td>0.24 元/秒起</td><td>≈ 5.3 元起</td><td>漫剧重头戏</td></tr>
      <tr><td>Wan 3.0</td><td>待核价</td><td>—</td><td>备选对照</td></tr>
     </tbody></table>
     <div class="actions"><button class="btn ghost" disabled>开始生产（未接入）</button><span class="muted">接入后这里才是唯一会产生费用的按钮</span></div>`);
}

/* ---------- 其它页 ---------- */
function renderManju() {
  $('#view').innerHTML = `<div class="page-head"><div><h1>漫剧工作室</h1>
    <p class="sub">小说 → 分集 → 剧本 → 资产 → 分镜 → 出片 → 剪辑，M2 接</p></div></div>
    <div class="panel"><div class="panel-body">
      <div class="locked"><span class="badge-lock">M2</span><h3>流程已设计，尚未接线</h3>
        <p>漫剧复用民宿的同一套引擎，差别是多两步：<code>short-drama-novel-analyze</code>（原著快评 / 分集）和 <code>short-drama-assets</code> 的角色三视图与连戏锁。</p></div>
      <div class="shots" style="margin-top:22px">
        ${['原著 / 点子', '分集地图', '单集剧本', '角色与场景资产', '分镜', '视频提示词', '生产', '剪辑'].map((t, i) =>
          `<div class="shot"><h4>${i + 1}. ${t}</h4><p class="muted" style="margin:0;font-size:12.5px">${i < 3 ? '沿用民宿已验证的阶段引擎' : i < 5 ? '需要资产库与参考图绑定' : '待接入视频与剪辑'}</p></div>`).join('')}
      </div>
    </div></div>`;
}

function renderAssets() {
  $('#view').innerHTML = `<div class="page-head"><div><h1>资产库</h1>
    <p class="sub">角色三视图、场景锚点、道具；可上传也可生成</p></div></div>
    <div class="panel"><div class="panel-body"><div class="locked"><span class="badge-lock">M2</span>
      <h3>还没有资产</h3><p>M1 先把民宿实景图管起来（项目内的「实景」步）；跨项目的角色/场景资产库在 M2 接。</p></div></div></div>`;
}

/* ---------- 启动 ---------- */
(async function boot() {
  try { state.health = await fetch('/api/health').then(r => r.ok ? r.json() : Promise.reject()); state.online = true; }
  catch (e) { state.online = false; }
  const b = $('#envBadge');
  b.innerHTML = state.online
    ? `<b>已连接</b><br>${esc(state.health.llm_model)}${state.health.llm_fallback_model ? '<br>兜底 ' + esc(state.health.llm_fallback_model) : ''}`
    : '<b>静态预览</b><br>只读演示数据';
  window.addEventListener('hashchange', route);
  route();
})();