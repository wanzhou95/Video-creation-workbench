/* projects：项目选择器/列表/回收站/新建表单/下游重生确认（架构拆分3b自adapter.js逐字搬出，去一层缩进；
   另含/minsu单独入口的模式泛化）。classic script顺序加载，裸名引用不变。 */
/* ---------------- 项目选择器（工作室 tab 前置） ---------------- */
let _pendingStudioPage = null;

/** 打开项目选择模态框 — 用原型已有的 #gateModal + .modal/.box/.panel-box 样式。
 *  @param studioPage  目标工作室 tab（minsu/manju/product）
 *  @param rememberedPid 上次在这个 tab 选的项目 PID（可选，标记为「上次」）
 */
async function _openProjectPicker(studioPage, rememberedPid) {
  _pendingStudioPage = studioPage;
  const modal = document.getElementById('gateModal');
  if (!modal) { console.error('gateModal not found'); return; }
  const studioName = { minsu: '民宿工作室', manju: '漫剧工作室', product: '商品短剧工作室' }[studioPage] || '工作室';

  modal.innerHTML = `<div class="box" style="text-align:center;padding:40px 20px">
    <div style="color:#6ef0c2;font-weight:600;font-size:16px">📁 选择项目 → ${studioName}</div>
    <div class="muted" style="margin-top:8px">正在加载项目列表…</div></div>`;
  modal.classList.add('on');

  try {
    const all = (await api('/api/projects')) || [];
    // 一个项目对应一个工作室：只列属于当前工作室的项目
    // 漫剧只列新流程（manju10）：旧 form 项目不进选择器、不进旧页面
    const list = all.filter(p => studioOfForm(p.form) === studioPage &&
      studioModeProject(p) && (studioPage !== 'manju' || isManju10Project(p)));
    const cards = list.length
      ? list.map(p => _projectCardHTML(p, p.id === rememberedPid)).join('')
      : `<div class="panel-box" style="text-align:center;color:#888">这个工作室还没有项目 — 点下面「＋ 新建项目」<br>
           <span class="muted" style="font-size:11.5px">（已属于其它工作室的项目不在此列出）</span></div>`;
    const lastOk = rememberedPid && list.some(p => p.id === rememberedPid);
    const lastBtn = lastOk
      ? `<button class="btn btn-primary btn-sm" id="pickerLastBtn">⚡ 直接进入上次的 ${esc(rememberedPid)}</button>`
      : '';

    modal.innerHTML = `<div class="box">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px">
        <span style="font-size:20px">📁</span>
        <div>
          <div style="font-weight:600;font-size:16px">选择项目 → <span style="color:#6ef0c2">${studioName}</span></div>
          <div class="muted" style="font-size:12px">只显示属于该工作室的项目（${list.length} 个）</div>
        </div>
      </div>
      <div id="pickerList">${cards}</div>
      <div class="btn-row" style="margin-top:10px">
        ${lastBtn}
        <button class="btn btn-ghost btn-sm" id="pickerToggleNew">＋ 新建项目</button>
        <button class="btn btn-ghost btn-sm" onclick="closeGate()">关闭</button>
      </div></div>`;

    modal.querySelectorAll('[data-pick]').forEach(el => el.onclick = () => _pickProject(el.dataset.pick, studioPage));

    const lastBtnEl = modal.querySelector('#pickerLastBtn');
    if (lastBtnEl) lastBtnEl.onclick = () => _pickProject(rememberedPid, studioPage);

    // 「＋ 新建项目」→ 打开统一项目表单（预填当前工作室类型）
    modal.querySelector('#pickerToggleNew').onclick = () => {
      _openProjectForm(null, studioPage);
    };
  } catch (e) {
    modal.innerHTML = `<div class="box"><h3>📁 加载失败</h3><div class="muted" style="margin-top:6px">${esc(e.message)}</div>
      <div class="btn-row"><button class="btn btn-ghost btn-sm" onclick="closeGate()">关闭</button></div></div>`;
  }
}

/** 单张项目卡片 HTML（用原型 .panel-box 样式）。 */
function _projectCardHTML(p, isLast) {
  const formTag = p.form ? `<span style="background:rgba(110,240,194,.1);color:#6ef0c2;padding:2px 8px;border-radius:4px;font-size:11px">${esc(p.form)}</span>` : '';
  const lastTag = isLast ? `<span style="background:rgba(255,208,138,.12);color:#ffd08a;padding:2px 8px;border-radius:4px;font-size:11px">上次</span>` : '';
  const border = isLast ? 'border:1px solid rgba(110,240,194,.35)' : 'border:1px solid rgba(255,255,255,.05)';
  return `<div class="panel-box" data-pick="${esc(p.id)}" style="cursor:pointer;transition:.15s;${border}">
    <div style="display:flex;align-items:center;gap:10px">
      <div style="width:36px;height:36px;background:rgba(110,240,194,.12);border-radius:8px;display:flex;align-items:center;justify-content:center;font-size:16px">📽️</div>
      <div style="flex:1;min-width:0">
        <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:8px">${esc(p.title || p.id)} ${formTag} ${_seasonTag(p)} ${lastTag}</div>
        <div class="muted" style="font-size:11px;margin-top:3px">${esc(p.id)} · ${esc(p.aspect || '9:16')} · ${(p.seconds || p.target_seconds) ? (p.seconds || p.target_seconds) + 's' : '未设时长'} · ${esc(p.episode || 'EP001')}</div>
        ${p.note ? `<div class="muted" style="font-size:11px;margin-top:3px;opacity:.85">📝 ${esc(p.note)}</div>` : ''}
      </div>
      <div style="color:#6ef0c2;font-size:12px;opacity:.6">→</div>
    </div></div>`;
}

/** 选了项目 → 存 state.projects[tab] → 改 URL → reload → 自动进目标工作室。 */
async function _pickProject(pid, studioPage) {
  if (!pid || pid === 'undefined') { notify('未选择项目'); return; }
  if (!(await _confirmLeavePdDocEdit(pid))) return;  // 取消切换：留在原项目编辑态
  if (!(await _confirmLeaveNodeText(pid))) return;
  closeGate();
  if (!studioPage) studioPage = _pendingStudioPage;
  // 存这个 tab 的独立记忆
  if (studioPage && state.projects) state.projects[studioPage] = pid;
  const q = new URLSearchParams(location.search);
  q.set('pid', pid); q.set('studio', studioPage || '');
  history.replaceState(null, '', location.pathname + '?' + q.toString());
  PID = pid;
  window.__REAL__ = { pid: null };
  await reload();
  if (_pendingStudioPage) { const page = _pendingStudioPage; _pendingStudioPage = null; showPage(page, { _skipPick: true }); }
}

/* ---------------- 项目 ↔ 工作室 映射 ---------------- */
/** form → 工作室 tab。未设置 form 默认民宿（实拍）。 */
function studioOfForm(form) {
  const f = String(form || '');
  if (/商品短剧|商品广告|电商短剧|ad_short|product_drama/.test(f)) return 'product';
  // 旧漫剧 form 仍识别为 manju（只为下线提示/过滤，旧七步页面已删除）
  if (/漫剧新流程|manju_drama|二维动态漫|国漫二次元|Q版|Q 版|动态漫|motion_comic|2d_dynamic_comic|guoman|comic|anime/.test(f)) return 'manju';
  return 'minsu';
}
/* 旧漫剧 form（无 manju10 标记）：已下线，不得进入工作室。 */
const isLegacyManjuForm = form => /二维动态漫|国漫二次元|Q版|Q 版|动态漫|motion_comic|2d_dynamic_comic|guoman|comic|anime/.test(String(form || ''));
window.__isLegacyManjuForm = isLegacyManjuForm;
const STUDIO_LABEL = { minsu: '🏠 民宿工作室', manju: '🎭 漫剧工作室', product: '🛒 商品短剧工作室' };
/** 第二季标签：第N季·关联自 名称（ID）（后端 season_label 优先，旧缓存按 manju_drama 推导）。 */
function _seasonLabel(p) {
  if (!p) return '';
  if (p.season_label) return p.season_label;
  const m = p.manju_drama || {}, src = m.season_source || {};
  if (!src.project_id) return '';
  return '第' + (m.season || 2) + '季·关联自 ' + (src.title || src.project_id) + '（' + src.project_id + '）';
}
function _seasonTag(p) {
  const t = _seasonLabel(p);
  return t ? `<span style="background:rgba(255,208,138,.14);color:#ffd08a;padding:2px 8px;border-radius:4px;font-size:11px">🎬 ${esc(t)}</span>` : '';
}
/** 删除原项目影响文案（关联季清单；继承副本独立，删原不影响已继承资产）。 */
function _seasonDeleteImpact(children) {
  if (!children || !children.length) return '';
  const names = children.map(c => '第' + (c.season || '?') + '季 ' + (c.title || c.id) + '（' + c.id + '）').join('、');
  return '⚠️ 已有 ' + children.length + ' 个关联季项目：' + names +
    '。继承时已复制人物表/设定图/画风等资产到各季项目，副本独立演进，' +
    '删除原项目不影响已继承资产，各季项目仍可继续制作；只是之后不能再从原项目新建关联季。';
}
window.__studioOfForm__ = studioOfForm;

/** 首页输入框 → 保存卖点到 输入/卖点.md（真实落盘，不再是内存里的假项目）。 */
window.__saveBrief = async function (text) {
  if (!LIVE || !PID) return false;
  try {
    await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('卖点')}`, {
      method: 'PUT', body: JSON.stringify({ content: String(text) })
    });
    if (PROJ.minsu) PROJ.minsu.brief = text;
    if (PROJ.manju) PROJ.manju.brief = text;
    if (PROJ.product) PROJ.product.brief = text;
    return true;
  } catch (e) { notify('保存卖点失败：' + e.message); return false; }
};

/** 从历史列表 / 项目卡片打开一个项目：切 PID → 重载 → 进它所属的工作室。 */
window.__openProject = async function (pid, form) {
  if (!pid) return;
  if (isLegacyManjuForm(form)) { notify('旧漫剧流程已下线：漫剧现在只有新五步，请新建漫剧项目；旧项目可在项目列表删除'); return; }
  _pendingStudioPage = studioOfForm(form || '');
  await _pickProject(pid, _pendingStudioPage);
};
/** 工作室类型下拉选项（三档，值写进项目 form）。 */
const FORM_OPTIONS = [
  { label: '🏠 民宿 / 实拍宣传片', form: '实拍' },
  { label: '🎭 漫剧（五步）', form: '漫剧新流程' },
  { label: '🛒 商品短剧', form: '商品短剧' },
];
/** 统一输入框样式。 */
const FIELD_CSS = 'background:#0d0f12;border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:10px;color:#eee;font-size:13px;outline:none;width:100%;box-sizing:border-box';

/* ---------------- 项目列表页 ---------------- */
/** 独立项目列表页（#projectsBody）：真实 /api/projects + 每个项目三工作室入口。 */
async function _paintProjects() {
  const root = document.getElementById('projectsBody');
  if (!root) return;
  root.innerHTML = `<div style="display:flex;align-items:center;gap:10px;margin-bottom:16px">
      <h2 style="font-size:18px;font-weight:700">${SHORT_MODE ? '商品短剧项目' : MINSU_MODE ? '民宿项目' : MANJU_MODE ? '漫剧项目' : '项目列表'}</h2>
      <div class="muted" style="font-size:12px">${SHORT_MODE ? '只显示商品短剧（五步）项目' : MINSU_MODE ? '只显示民宿项目' : MANJU_MODE ? '只显示漫剧（五步）项目' : '一个项目对应一个工作室'}</div>
      <div style="flex:1"></div>
      <button class="btn btn-ghost btn-sm" id="trashBtn">🗑️ 回收站</button>
      <button class="btn btn-primary btn-sm" id="newProjBtn">＋ 新建项目</button>
    </div>
    <div id="projectsList"><div class="muted" style="font-size:13px">加载中…</div></div>
    <div id="projectTrash"></div>`;
  root.querySelector('#newProjBtn').onclick = () => _openProjectForm(null, STUDIO_MODE || undefined);
  root.querySelector('#trashBtn').onclick = () => {
    const t = document.getElementById('projectTrash');
    if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const wrap = root.querySelector('#projectsList');
  let list = [];
  try { list = (await api('/api/projects')) || []; }
  catch (e) { wrap.innerHTML = `<div class="muted" style="font-size:13px">加载失败：${esc(e.message)}</div>`; return; }
  if (STUDIO_MODE) list = list.filter(studioModeProject);

  if (!list.length) {
    wrap.innerHTML = `<div class="panel-box muted" style="text-align:center;padding:30px">${SHORT_MODE ? '还没有商品短剧项目 — 点右上角「＋ 新建项目」，新建后直接进入①剧本来源' : MINSU_MODE ? '还没有民宿项目 — 点右上角「＋ 新建项目」' : MANJU_MODE ? '还没有漫剧项目 — 点右上角「＋ 新建项目」，新建后直接进入①原著来源' : '还没有任何项目 — 点右上角「＋ 新建项目」'}</div>`;
    _paintProjectTrash();
    return;
  }
  const _cardHtml = p => {
    const studio = studioOfForm(p.form);
    const formTag = p.form ? `<span style="background:rgba(110,240,194,.1);color:#6ef0c2;padding:2px 8px;border-radius:4px;font-size:11px">${esc(p.form)}</span>` : '';
    const ownerTag = `<span style="background:rgba(255,255,255,.06);color:#9fb3c8;padding:2px 8px;border-radius:4px;font-size:11px">👤 ${esc(p.owner || '管理员')}</span>`;
    const noteHtml = p.note ? `<div class="muted" style="font-size:11.5px;margin-top:5px;padding:6px 8px;background:rgba(255,255,255,.03);border-left:2px solid rgba(110,240,194,.3);border-radius:4px;white-space:pre-wrap">📝 ${esc(p.note)}</div>` : '';
    return `<div class="panel-box" style="margin-bottom:10px">
      <div style="display:flex;align-items:center;gap:12px">
        <div style="width:40px;height:40px;background:rgba(110,240,194,.12);border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:18px">📽️</div>
        <div style="flex:1;min-width:0">
          <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:8px">${esc(p.title || p.id)} ${formTag} ${_seasonTag(p)} ${ownerTag}</div>
          <div class="muted" style="font-size:11px;margin-top:2px">${esc(p.id)} · ${esc(p.aspect || '9:16')} · ${(p.seconds || p.target_seconds) ? (p.seconds || p.target_seconds) + 's' : '未设时长'} · ${esc(p.episode || 'EP001')} · ${p.shot_count || 0} 镜</div>
        </div>
      </div>
      ${noteHtml}
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn btn-primary btn-sm" data-pid="${esc(p.id)}" data-studio="${studio}">进入 ${STUDIO_LABEL[studio]}</button>
        <button class="btn btn-ghost btn-sm" data-edit="${esc(p.id)}">✎ 编辑信息</button>
        <button class="btn btn-ghost btn-sm" data-del="${esc(p.id)}" style="color:#ff9d94;border-color:rgba(226,105,95,.5)">🗑️ 删除</button>
      </div></div>`;
  };
  // 按工作室分区：民宿 / 漫剧 / 商品短剧，分组标题 + 数量，组内卡片
  wrap.innerHTML = (SHORT_MODE ? [['product', '🛒 商品短剧工作室']]
      : MINSU_MODE ? [['minsu', '🏠 民宿工作室']]
      : MANJU_MODE ? [['manju', '🎭 漫剧工作室']]
    : [['minsu', '🏠 民宿工作室'], ['manju', '🎭 漫剧工作室'], ['product', '🛒 商品短剧工作室']])
    .map(([key, label]) => {
      const group = list.filter(p => studioOfForm(p.form) === key &&
        (key !== 'manju' || isManju10Project(p)));
      return `<div data-studio-group="${key}" style="margin-bottom:18px">
        <div style="display:flex;align-items:center;gap:8px;margin:6px 0 10px">
          <h3 style="font-size:15px;font-weight:700">${label}</h3>
          <span class="muted" style="font-size:12px">${group.length} 个项目</span>
        </div>
        ${group.length ? group.map(_cardHtml).join('')
          : '<div class="panel-box muted" style="text-align:center;padding:16px;font-size:12.5px">这个工作室还没有项目</div>'}
      </div>`;
    }).join('') + (() => {
      // 旧漫剧项目（无 manju10）只给下线提示+删除入口，不给进入按钮
      const legacy = list.filter(p => studioOfForm(p.form) === 'manju' && !isManju10Project(p));
      if (!legacy.length) return '';
      return `<div style="margin-bottom:18px"><div style="display:flex;align-items:center;gap:8px;margin:6px 0 10px">
          <h3 style="font-size:15px;font-weight:700">🎭 旧漫剧（已下线）</h3>
          <span class="muted" style="font-size:12px">${legacy.length} 个项目 · 旧七步页面已删除，漫剧现在只有新五步</span></div>` +
        legacy.map(p => `<div class="panel-box" style="margin-bottom:10px;opacity:.85">
          <div style="font-weight:600;font-size:14px">${esc(p.title || p.id)} <span class="muted" style="font-size:11px">${esc(p.id)} · ${esc(p.form || '')}</span></div>
          <div class="muted" style="font-size:12px;margin-top:4px">旧流程已下线，不能再进入；需要继续制作请新建漫剧项目走新五步。</div>
          <div style="margin-top:10px"><button class="btn btn-ghost btn-sm" data-del="${esc(p.id)}" style="color:#ff9d94;border-color:rgba(226,105,95,.5)">🗑️ 删除</button></div>
        </div>`).join('') + '</div>';
    })();

  wrap.querySelectorAll('[data-pid]').forEach(btn => btn.onclick = async () => {
    const pid = btn.dataset.pid, studio = btn.dataset.studio;
    if (!(await _confirmLeavePdDocEdit(pid))) return;
    if (!(await _confirmLeaveNodeText(pid))) return;
    if (state.projects) state.projects[studio] = pid;
    const qs = new URLSearchParams(location.search); qs.set('pid', pid); qs.set('studio', studio);
    history.replaceState(null, '', location.pathname + '?' + qs.toString());
    PID = pid; window.__REAL__ = { pid: null };
    reload().then(() => showPage(studio, { _skipPick: true }));
  });
  wrap.querySelectorAll('[data-edit]').forEach(btn => btn.onclick = () => {
    const p = list.find(x => x.id === btn.dataset.edit);
    if (p) _openProjectForm(p);
  });
  wrap.querySelectorAll('[data-del]').forEach(btn => btn.onclick = async () => {
    const p = list.find(x => x.id === btn.dataset.del);
    if (!p) return;
    // 删除前明示关联季影响：先查后端关联清单，失败按列表本地推导
    let _impact = '';
    try {
      const links = await api('/api/projects/' + encodeURIComponent(p.id) + '/manju/season-links');
      _impact = (links && links.delete_impact) || _seasonDeleteImpact(links && links.linked_seasons);
    } catch (e) {
      _impact = _seasonDeleteImpact(list.filter(x => x.manju_drama && x.manju_drama.season_source &&
        x.manju_drama.season_source.project_id === p.id)
        .map(x => ({ id: x.id, title: x.title, season: x.manju_drama.season })));
    }
    const v = await appForm({ title: '删除项目', icon: '🗑️', okText: '移入回收站',
      sub: `${p.title || p.id}（${p.id}）— 软删除进回收站，可恢复，不会直接删文件` + (_impact ? '\n' + _impact : ''),
      fields: [{ key: 'confirm_id', label: `输入项目 ID「${p.id}」确认删除`,
                 placeholder: p.id, hint: '删除后可在本页下方「项目回收站」恢复或彻底删除' + (_impact ? '；' + _impact : '') }],
      validate: x => x.confirm_id === p.id ? '' : '输入的 ID 与项目 ID 不一致，未删除' });
    if (!v) return;
    if (PID === p.id && !(await _confirmLeavePdDocEdit(null, '删除项目'))) return;
    if (PID === p.id && !(await _confirmLeaveNodeText(null))) return;
    try {
      await api('/api/projects/' + encodeURIComponent(p.id) + '/delete',
        { method: 'POST', body: JSON.stringify({ confirm_id: v.confirm_id }) });
      notify(`✅ 已把「${p.title || p.id}」移入回收站，可在下方恢复`);
      if (PID === p.id || (typeof state !== 'undefined' && state.projects &&
          Object.values(state.projects).includes(p.id))) {
        // 当前项目被删：切到剩余第一个项目，没有则清空选择
        const rest = ((await api('/api/projects')) || [])
          .filter(studioModeProject);
        const next = rest[0] || null;
        const qs = new URLSearchParams(location.search);
        if (next) { qs.set('pid', next.id); qs.set('studio', studioOfForm(next.form)); }
        else { qs.delete('pid'); qs.delete('p'); }
        history.replaceState(null, '', location.pathname + (qs.toString() ? '?' + qs.toString() : ''));
        PID = next ? next.id : null;
        if (typeof state !== 'undefined' && state.projects) {
          Object.keys(state.projects).forEach(k => {
            if (state.projects[k] === p.id) state.projects[k] = next ? next.id : null;
          });
        }
        reload().then(() => _paintProjects());
      }
      _paintProjects();
    } catch (e) { notify('删除失败：' + e.message); }
  });
  _paintProjectTrash();
}

/** 项目回收站（软删除）：恢复 / 彻底删除（再次输入 ID 确认）。 */
async function _paintProjectTrash() {
  const box = document.getElementById('projectTrash');
  if (!box) return;
  let items = [];
  try { items = ((await api('/api/project-trash')) || {}).items || []; }
  catch (e) { box.innerHTML = `<div class="muted" style="font-size:12px">回收站加载失败：${esc(e.message)}</div>`; return; }
  if (SHORT_MODE) items = items.filter(t => t.flow === 'drama10');
    if (MANJU_MODE) items = items.filter(t => t.flow === 'manju10');
    if (MINSU_MODE) items = items.filter(t => studioOfForm(t.form) === 'minsu');
  box.innerHTML = `<div style="display:flex;align-items:center;gap:10px;margin:22px 0 10px">
      <h3 style="font-size:15px;font-weight:700">🗑️ 项目回收站</h3>
      <span class="muted" style="font-size:12px">已删除项目 ${items.length} 个 · 软删除可恢复，彻底删除不可恢复</span>
    </div>` + (items.length ? items.map(t => `<div class="panel-box" style="margin-bottom:10px;opacity:.92">
      <div style="font-weight:600;font-size:14px">${esc(t.title || t.id)}
        <span style="background:rgba(255,255,255,.06);color:#9fb3c8;padding:2px 8px;border-radius:4px;font-size:11px">👤 ${esc(t.owner || '管理员')}</span></div>
      <div class="muted" style="font-size:11px;margin-top:2px">${esc(t.id)} · 删除于 ${esc(t.deleted_at || '未知')}${t.deleted_by ? ' · ' + esc(t.deleted_by) : ''}</div>
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn btn-primary btn-sm" data-restore="${esc(t.trash_id)}">↩ 恢复项目</button>
        <button class="btn btn-ghost btn-sm" data-purge="${esc(t.trash_id)}" style="color:#ff9d94;border-color:rgba(226,105,95,.5)">彻底删除</button>
      </div></div>`).join('')
    : `<div class="panel-box muted" style="text-align:center;padding:18px;font-size:12.5px">回收站是空的 — 删除的项目会先到这里，可恢复</div>`);
  box.querySelectorAll('[data-restore]').forEach(btn => btn.onclick = async () => {
    const t = items.find(x => x.trash_id === btn.dataset.restore);
    if (!t) return;
    const ok = await appConfirm({ title: '恢复项目', icon: '↩',
      message: `把「${t.title || t.id}」（${t.id}）从回收站恢复到项目列表？`, okText: '恢复' });
    if (!ok) return;
    try {
      await api('/api/project-trash/' + encodeURIComponent(t.trash_id) + '/restore', { method: 'POST', body: '{}' });
      notify(`✅ 已恢复项目「${t.title || t.id}」`);
      _paintProjects();
    } catch (e) { notify('恢复失败：' + e.message); }
  });
  box.querySelectorAll('[data-purge]').forEach(btn => btn.onclick = async () => {
    const t = items.find(x => x.trash_id === btn.dataset.purge);
    if (!t) return;
    let _pImpact = '';
    try {
      const _all = (await api('/api/projects')) || [];
      _pImpact = _seasonDeleteImpact(_all.filter(x => x.manju_drama && x.manju_drama.season_source &&
        x.manju_drama.season_source.project_id === t.id)
        .map(x => ({ id: x.id, title: x.title, season: x.manju_drama.season })));
    } catch (e) { /* 查不到关联清单不阻断彻底删除确认 */ }
    const v = await appForm({ title: '彻底删除项目', icon: '⚠️', okText: '彻底删除',
      sub: `${t.title || t.id}（${t.id}）— 彻底删除后不可恢复！` + (_pImpact ? '\n' + _pImpact : ''),
      fields: [{ key: 'confirm_id', label: `输入项目 ID「${t.id}」确认彻底删除`,
                 placeholder: t.id, hint: '这一步会真正删掉项目文件，无法找回' }],
      validate: x => x.confirm_id === t.id ? '' : '输入的 ID 与项目 ID 不一致，未删除' });
    if (!v) return;
    try {
      await api('/api/project-trash/' + encodeURIComponent(t.trash_id) + '/purge',
        { method: 'POST', body: JSON.stringify({ confirm_id: v.confirm_id }) });
      notify(`已彻底删除项目「${t.title || t.id}」`);
      _paintProjects();
    } catch (e) { notify('彻底删除失败：' + e.message); }
  });
}



/** 新建 / 编辑项目弹窗（复用原型 #gateModal + .panel-box 样式）。
 *  @param proj  null=新建，否则=编辑该项目
 *  @param presetStudio 新建时预选的工作室 tab（minsu/manju/product） */
function _openProjectForm(proj, presetStudio) {
  const modal = document.getElementById('gateModal');
  if (!modal) return;
  modal.classList.add('on');
  const isEdit = !!proj;
  const presetForm = SHORT_MODE ? '商品短剧' : MINSU_MODE ? '实拍' : MANJU_MODE ? '漫剧新流程'
    : presetStudio === 'product' ? '商品短剧' : presetStudio === 'manju' ? '漫剧新流程' : '实拍';
  const curForm = proj && proj.form ? proj.form : presetForm;
  const formOpts = SHORT_MODE ? FORM_OPTIONS.filter(o => o.form === '商品短剧')
      : MINSU_MODE ? FORM_OPTIONS.filter(o => o.form === '实拍')
      : MANJU_MODE ? FORM_OPTIONS.filter(o => o.form === '漫剧新流程') : FORM_OPTIONS;
  const formSel = (isEdit && curForm && !formOpts.some(o => o.form === curForm)
      ? `<option value="${esc(curForm)}" selected>旧漫剧（${esc(curForm)} · 已下线，改选上方类型即转新流程）</option>` : '') +
    formOpts.map(o =>
    `<option value="${esc(o.form)}"${o.form === curForm ? ' selected' : ''}>${esc(o.label)}</option>`).join('');
  const aspectOpts = ['9:16', '16:9', '1:1', '4:3', '3:4'].map(a =>
    `<option value="${a}"${a === (proj && proj.aspect || '9:16') ? ' selected' : ''}>${a}</option>`).join('');

  modal.innerHTML = `<div class="box">
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px">
      <span style="font-size:20px">${isEdit ? '✎' : '＋'}</span>
      <div style="font-weight:600;font-size:16px">${isEdit ? '编辑项目信息' : '新建项目'}</div>
    </div>
    <div style="display:flex;flex-direction:column;gap:9px">
      ${isEdit ? `<div class="muted" style="font-size:11.5px">项目 ID：<b style="color:#9fe8d2">${esc(proj.id)}</b>（不可改）</div>`
               : `<div><div class="muted" style="font-size:11.5px;margin-bottom:4px">项目 ID（已自动生成，可修改；英文/数字/下划线/短横线）</div>
                  <input id="pfPid" placeholder="项目 ID（英文+下划线，如 minsu_test_2）" style="${FIELD_CSS}"></div>`}
      <input id="pfTitle" placeholder="项目标题" value="${esc(proj ? proj.title || '' : '')}" style="${FIELD_CSS}">
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:4px">工作室类型（决定进入哪个工作室与阶段管线）</div>
        <select id="pfForm" style="${FIELD_CSS}">${formSel}</select>
      </div>
      ${isEdit ? (proj.season_label || _seasonLabel(proj) ? `<div class="muted" style="font-size:11.5px">🎬 ${esc(proj.season_label || _seasonLabel(proj))}（继承副本独立演进，不回写原项目）</div>` : '')
        : `<div id="pfInheritWrap" style="display:${curForm === '漫剧新流程' ? 'block' : 'none'}">
        <div class="muted" style="font-size:11.5px;margin-bottom:4px">关联原项目（第二季，可选；仅自己的漫剧项目）</div>
        <select id="pfInherit" style="${FIELD_CSS}"><option value="">不关联 · 普通新建</option></select>
        <div class="muted" id="pfInheritHint" style="font-size:11.5px;margin-top:4px">选择后继承复制人物表、共享设定图（人物/场景/道具）、画风与世界观/设定文档，季数自动 +1；新项目原文版本窗口空起步，默认不带剧本，分集/②–⑤/费用独立，之后改人物表/新增造型不回写原项目。不选就是普通新建。</div>
      </div>`}
      <div style="display:flex;gap:8px">
        <div style="flex:1">
          <div class="muted" style="font-size:11.5px;margin-bottom:4px">画幅</div>
          <select id="pfAspect" style="${FIELD_CSS}">${aspectOpts}</select>
        </div>
        <div style="flex:1">
          <div class="muted" id="pfSecondsLabel" style="font-size:11.5px;margin-bottom:4px">${curForm === '漫剧新流程' ? '手动时长（秒，可选；留空按选中集实际，集时长不定）' : curForm === '商品短剧' ? '目标时长（秒，可选；留空按上传剧本/视频实际，灵感原创留空默认约10分钟）' : '目标时长（秒，可选；留空=未设时长）'}</div>
          <input id="pfSeconds" type="number" min="5" max="${(curForm === '商品短剧' || curForm === '漫剧新流程') ? 3600 : 300}" placeholder="${(curForm === '商品短剧' || curForm === '漫剧新流程') ? '留空=实际时长' : '留空=未设时长'}" value="${proj ? (curForm === '商品短剧' ? (proj.manual_seconds || '') : curForm === '漫剧新流程' ? ((proj.manju_drama && proj.manju_drama.target_seconds_manual) ? (proj.manju_drama.target_seconds || '') : '') : (proj.seconds || proj.target_seconds || '')) : ''}" style="${FIELD_CSS}">
        </div>
      </div>
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:4px">备注</div>
        <textarea id="pfNote" rows="3" placeholder="项目背景、客户要求、注意事项…" style="${FIELD_CSS};resize:vertical">${esc(proj ? proj.note || '' : '')}</textarea>
      </div>
      <div id="pfErr" style="display:none;padding:10px 12px;border-radius:9px;font-size:13px;font-weight:600;background:rgba(226,105,95,.16);border:1px solid rgba(226,105,95,.55);color:#ffb4ab"></div>
      <div class="btn-row" style="margin-top:4px">
        <button class="btn btn-primary btn-sm" id="pfOk">${isEdit ? '保存' : '创建'}</button>
        <button class="btn btn-ghost btn-sm" onclick="closeGate()">取消</button>
      </div>
    </div></div>`;

  const q = id => modal.querySelector('#' + id);
  const pfErr = msg => { const e = q('pfErr'); e.textContent = msg || ''; e.style.display = msg ? 'block' : 'none'; if (msg) notify(msg); };
  // 切工作室类型同步时长标签/上限/placeholder；已填值超新上限则收至上限（可见），空值保持空不回填默认
  const syncSecondsField = () => {
    const isPd = q('pfForm').value === '商品短剧' || q('pfForm').value === '漫剧新流程';
    q('pfSecondsLabel').textContent = q('pfForm').value === '漫剧新流程'
      ? '手动时长（秒，可选；留空按选中集实际，集时长不定）'
      : isPd
      ? '目标时长（秒，可选；留空按上传剧本/视频实际，灵感原创留空默认约10分钟）'
      : '目标时长（秒，可选；留空=未设时长）';
    const sec = q('pfSeconds');
    sec.max = isPd ? 3600 : 300;
    sec.placeholder = isPd ? '留空=实际时长' : '留空=未设时长';
    const v = parseInt(sec.value, 10);
    if (v && v > Number(sec.max)) sec.value = sec.max;
    const iw = q('pfInheritWrap');
    if (iw) iw.style.display = q('pfForm').value === '漫剧新流程' ? 'block' : 'none';
  };
  q('pfForm').addEventListener('change', syncSecondsField);
  if (!isEdit) {
    // 默认 ID：先按本地规则即时预填，再向后端要避重建议（查全部目录，隔离下也不撞他人项目）；
    // 用户手动改过（dataset.auto 清除）后不再覆盖，切换工作室类型时未改过则重新生成。
    const pidInput = q('pfPid');
    const localId = () => {
      const pre = studioOfForm(q('pfForm').value);
      const d = new Date(), ymd = '' + d.getFullYear() + String(d.getMonth() + 1).padStart(2, '0') + String(d.getDate()).padStart(2, '0');
      const taken = new Set((_PROJECTS_CACHE || []).map(x => x.id));
      let n = 1; while (taken.has(`${pre}_${ymd}_${n}`)) n++;
      return `${pre}_${ymd}_${n}`;
    };
    const fillId = async () => {
      pidInput.value = localId(); pidInput.dataset.auto = '1';
      try {
        const r = await api('/api/projects/suggest-id?form=' + encodeURIComponent(q('pfForm').value));
        if (r && r.id && pidInput.dataset.auto) pidInput.value = r.id;
      } catch (e) { /* 后端建议失败保留本地预填，提交时后端仍校验防重 */ }
    };
    pidInput.addEventListener('input', () => { delete pidInput.dataset.auto; pfErr(''); });
    q('pfForm').addEventListener('change', () => { if (pidInput.dataset.auto) fillId(); });
    fillId();
    // 关联原项目选项：后端只列同账号自己的 manju10（名称（ID）+季数）
    const inh = q('pfInherit');
    if (inh) {
      api('/api/manju/season-sources').then(r => {
        const items = (r && r.items) || [];
        inh.innerHTML = '<option value="">不关联 · 普通新建</option>' + items.map(x =>
          `<option value="${esc(x.id)}">${esc(x.label || ((x.title || x.id) + '（' + x.id + '）·第' + (x.season || 1) + '季'))} → 新建第${(x.season || 1) + 1}季</option>`).join('');
        if (!items.length) q('pfInheritHint').textContent =
          '当前账号还没有可关联的漫剧项目（关联只列自己的漫剧新流程项目）；不选就是普通新建。';
      }).catch(e => { q('pfInheritHint').textContent = '关联原项目列表加载失败：' + e.message + '（不选仍可普通新建）'; });
    }
  }
  (isEdit ? q('pfTitle') : q('pfTitle')).focus();
  q('pfOk').onclick = async () => {
    const body = {
      title: q('pfTitle').value.trim(),
      aspect: q('pfAspect').value,
      target_seconds: parseInt(q('pfSeconds').value, 10) || null,
      form: q('pfForm').value,
      note: q('pfNote').value.trim(),
    };
    let createdPid = '';
    try {
      if (isEdit) {
        await api('/api/projects/' + encodeURIComponent(proj.id), { method: 'PATCH', body: JSON.stringify(body) });
      } else {
        const pid = q('pfPid').value.trim();
        if (!/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(pid)) { pfErr('⚠️ 项目 ID 只能用英文/数字/下划线/短横线，且不能以符号开头'); q('pfPid').focus(); return; }
        if ((_PROJECTS_CACHE || []).some(x => x.id === pid)) { pfErr('⚠️ 项目 ID「' + pid + '」已存在，换一个'); q('pfPid').focus(); return; }
        if (!body.title) body.title = pid;
        const inhEl = q('pfInherit');
        if (body.form === '漫剧新流程' && inhEl && inhEl.value) body.inherit_from_project_id = inhEl.value;
        const created = await api('/api/projects', { method: 'POST', body: JSON.stringify(Object.assign({ id: pid }, body)) });
        createdPid = pid;
        if (created && created.season_label) body._seasonLabel = created.season_label;
      }
      closeGate();
      if (createdPid) {
        // 新建完成直接进入对应工作室的该项目第 1 步，不回项目列表让用户再找
        const studio = studioOfForm(body.form);
        if (typeof state !== 'undefined' && state.step) state.step[studio] = 1;
        await window.__openProject(createdPid, body.form);
        notify('项目已创建' + (body._seasonLabel ? '（🎬 ' + body._seasonLabel + '，已继承人物表/设定图/画风，原文空起步默认不带剧本）' : '') + '，已进入' + (STUDIO_LABEL[studio] || '工作室'));
      } else {
        showPage('projects');
      }
    } catch (e) { pfErr('⚠️ ' + (isEdit ? '保存失败：' : '创建失败：') + e.message); }
  };
}

/* 上游确认联动：已有下游产物时让用户选一键重生下游 / 只确认不重生。
   返回 true=重生，false=只确认，null=取消确认。无下游直接 true（旧 auto_next）。
   必须定义在 enhanceHome 外的共用作用域：队列确认（enhanceHome 内）、
   设定确认/定稿与确认回写（enhanceHome 外）都要调用，定义在里面外面报
   askRegenDownstream is not defined。STAGE_LABEL_JS 同理（过期横幅在外面用）。 */
const STAGE_CHAIN_JS = ['novel-analyze', 'product-analyze', 'develop', 'write', 'assets',
  'storyboard', 'image-prompts', 'video-prompts'];
const STAGE_DOC_JS = { write: '剧本.md', assets: '视觉设定.md', storyboard: '分镜.md',
  'image-prompts': '图片提示词.md', 'video-prompts': '视频提示词.md' };
const STAGE_LABEL_JS = { write: '剧本', assets: '视觉设定', storyboard: '分镜',
  'image-prompts': '图片提示词', 'video-prompts': '视频提示词', develop: '分集大纲' };
function downstreamExisting(stage) {
  const i = STAGE_CHAIN_JS.indexOf(stage);
  if (i < 0 || !META || !Array.isArray(META.docs)) return [];
  return STAGE_CHAIN_JS.slice(i + 1).filter(st => {
    const doc = STAGE_DOC_JS[st];
    return doc && META.docs.some(d => d.name === doc && d.exists && d.size > 0);
  });
}
async function askRegenDownstream(stage) {
  const down = downstreamExisting(stage);
  if (!down.length) return true;
  const names = down.map(st => STAGE_LABEL_JS[st] || st).join(' → ');
  const r = await appConfirm({ title: '确认后下游需重生', icon: '⚠️',
    message: '上游已变更，下游「' + names + '」是旧版本，已标记过期。\n' +
      '一键重生下游：按顺序建任务链（逐个确认推进）；只确认不重生：下游保留旧版并显示过期。',
    okText: '一键重生下游', cancelText: '取消',
    extraAction: { label: '只确认不重生' } });
  return r === true ? true : (r === 'extra' ? false : null);
}
