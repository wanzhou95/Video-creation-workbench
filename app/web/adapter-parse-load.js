/* parse-load: md parse/adapt/fetchAll/reload/doc freshness/edit-leave guards/enhanceHome (split 3i, verbatim from adapter.js residual, deindented).
   Classic script order loading; NODE still declared inside enhanceHome, reset per entry and exported as window.NODE. */
/* ---------------- 解析 ---------------- */
/** 场景登记.md → 原型的 refs 数组（REF-SCENE-* 条目：地点/文件/锚点/衍生）。 */
function parseRefs(md) {
  const out = [];
  for (const b of blocksOf(md)) {
    const head = b.split('\n')[0].trim();
    const m = head.match(/^(REF-SCENE-\d+)\s*·\s*(.+)$/);
    if (!m) continue;
    const file = field(b, '文件');
    // 真实实景照片 → 直接给出可访问的图片地址，页面用它替代占位插画
    const photo = /^输入\/实景\/(.+)$/.exec(file);
    out.push({
      id: m[1], place: field(b, '地点') || m[2].trim(), kind: guessKind(m[2]),
      file, desc: field(b, '描述'), anchor: field(b, '锚点'),
      src: photo && PID ? `/api/projects/${encodeURIComponent(PID)}/assets/${encodeURIComponent(photo[1])}?category=%E5%AE%9E%E6%99%AF` : '',
      derived: (field(b, '衍生').match(/REF-SCENE-\d+-[A-Za-z0-9]+/g) || [])
    });
  }
  return out;
}

/** 剧本.md → { title, scenes[] }；每场抽出台词/旁白 [VO]/画面文字 [画面文字]。 */
function parseScript(md) {
  const title = (String(md || '').match(/^#\s+(.+)$/m) || [, 'EP001'])[1].trim();
  const scenes = [];
  for (const b of blocksOf(md)) {
    const head = b.split('\n')[0].trim();
    const m = head.match(/^(EP\d+-SC\d+)\s+(?:内|外)?\s*·\s*(.+?)\s*·\s*(.+)$/);
    if (!m) continue;
    const lines = [];
    for (const raw of b.split('\n').slice(1)) {
      const t = raw.trim();
      if (!t || t.startsWith('#')) continue;
      if (/^\[(VO|OS)\]/i.test(t)) lines.push({ t: 'os', v: t.replace(/^\[(VO|OS)\]\s*/i, '') });
      else if (/^\[画面文字\]/.test(t)) lines.push({ t: 'sub', v: t.replace(/^\[画面文字\]\s*/, '') });
      else lines.push({ t: 'act', v: t });
    }
    scenes.push({ id: m[1], head: m[2].trim(), time: m[3].trim(), lines });
  }
  return { title, scenes };
}

/** 分镜.md → shots：标题/时长/景别/运镜/起点/动作/终点/台词/首帧 REF/场次/连戏锁。 */
function parseShots(md) {
  const shots = [];
  for (const b of blocksOf(md)) {
    const head = b.split('\n')[0].trim();
    const m = head.match(/^(SHOT-[\w-]+)\s*·\s*(.+)$/);
    if (!m) continue;
    const sizeFull = field(b, '景别/机位') || field(b, '景别');
    const size = (sizeFull.split(/[，,、/;；]/)[0] || '').replace(/机位.*$/, '').trim() || '—';
    const scene = (field(b, '来源').match(/EP\d+-SC\d+/) || [''])[0];
    // 声音：`VO「周末，就该这么醒来。」（温暖女声…）` → 只取引号内的台词
    const sound = field(b, '声音');
    const quoted = sound.match(/[「"]([^」"]+)[」"]/);
    const line = (quoted ? quoted[1] : sound.replace(/^(VO|OS|台词)[：:]\s*/i, '')).replace(/（约[^）]*）/g, '').trim();
    const first = (field(b, '输入参考图').match(/REF-[A-Z0-9][A-Z0-9-]{0,79}/) || [''])[0];
    const lock = (field(b, '出场设定').match(/LOCK-[A-Z0-9][A-Z0-9-]*/) || [''])[0];
    const durRaw = parseFloat((field(b, '时长').match(/[\d.]+/) || [0])[0]) || 0;
    shots.push({
      id: m[1], title: m[2].trim(), dur: Math.round(durRaw) || 4,
      size, move: field(b, '运镜'), start: field(b, '起点'),
      action: field(b, '动作'), end: field(b, '终点'),
      line, first, lock, scene
    });
  }
  return shots;
}

/** 视觉设定.md → 人物 / 道具 / 连戏锁三组（LOCK-* 与锁定词）。 */
function parseLook(md) {
  const chars = [], props = [], locks = [];
  for (const b of blocksOf(md)) {
    const head = b.split('\n')[0].trim();
    let m = head.match(/^人物\s*·\s*(.+)$/);
    if (m) {
      chars.push({
        id: 'CHAR-' + chars.length, name: m[1].trim(), role: '人物',
        desc: field(b, '外观特征'), voice: field(b, '角色声线'),
        lock: (field(b, '连戏锁').match(/LOCK-[A-Z0-9-]+/) || [''])[0]
      });
      continue;
    }
    m = head.match(/^道具\s*·\s*(.+)$/);
    if (m) { props.push({ id: 'PROP-' + props.length, name: m[1].trim(), state: field(b, '外观特征') }); continue; }
    const lockLine = field(b, '连戏锁');
    if (lockLine) {
      const id = (lockLine.match(/LOCK-[A-Z0-9-]+/) || [''])[0];
      const word = (lockLine.match(/锁定词[：:]\s*(.+)$/) || [, ''])[1];
      if (id) locks.push({ id, word, usedBy: (lockLine.match(/（镜头：[^）]*）/) || [''])[0] });
    }
  }
  return { chars, props, locks };
}

/** 把真实文档解析结果并进原型的 PROJ.{minsu/manju/product} 数据结构。
 *  applied='minsu' → 民宿；'manju' → 漫剧；'product' → 商品短剧。三 tab 共用同一后端项目的真实文档。
 */
function adapt(meta, docs, applied) {
  const base = (typeof PROJ !== 'undefined' && PROJ[applied]) ? PROJ[applied] : {};
  const refs = parseRefs(docs['场景登记']);
  const sc = parseScript(docs['剧本.md']);
  const shots = parseShots(docs['分镜.md']);
  const lk = parseLook(docs['视觉设定.md']);
  const motions = [];
  for (const b of blocksOf(docs['视频提示词.md'])) {
    const head = b.split('\n')[0].trim();
    const mm = head.match(/^(MOTION-[\w-]+)\s*(?:·\s*(.*))?$/);
    if (!mm) continue;
    const body = b.split('\n').slice(1).join('\n').trim();
    motions.push({
      id: mm[1],
      shot: (body.match(/SHOT-[\w-]+/) || [''])[0],
      dur: Math.round(parseFloat((field(b, '时长').match(/[\d.]+/) || [0])[0]) || 0),
      group: (body.match(/GROUP-[\w-]+/) || [''])[0],
      refs: body.match(/REF-[A-Z0-9][A-Z0-9-]*/g) || [],
      text: body,
    });
  }
  const isManju = applied === 'manju';
  const isProduct = applied === 'product';
  // 页头标题带项目 ID：同名项目（如两个团2）靠 ID 区分；名称为空/与 ID 相同只显示一个，ID 缺失回落原名称
  const label = projLabel(meta) || String(meta.title || '');
  const title = label ? ((isManju || isProduct) ? label + ' · EP001' : label) : String(meta.title || '');
  const genre = isProduct
    ? (docs['卖点'] ? '商品短剧 · ' + docs['卖点'].split('\n')[0] : '商品短剧')
    : isManju
      ? (docs['卖点'] ? '漫剧 · ' + docs['卖点'].split('\n')[0] : '漫剧')
      : '商业宣传片';
  const productBrief = docs['项目开发/product-brief.md'] || '';
  return Object.assign({}, base, {
    key: applied,
    meta: { title, name: label || title, id: meta.id || '', rawTitle: meta.title || '',
      aspect: meta.aspect, dur: meta.seconds ? Math.round(meta.seconds) : null, genre },
    brief: isManju ? (docs['原著'] || base.brief || '')
      : (productBrief || docs['卖点'] || docs['项目开发/creative-brief.md'] || base.brief || ''),
    refs: refs.length ? refs : [],
    shots: shots.length ? shots : [],
    motions,
    chars: lk.chars, props: lk.props, locks: lk.locks,
    script: sc.scenes.length ? sc : { title: 'EP001', scenes: [] },
    applied,
    form: meta.form || ''   // '实拍' / '二维动态漫' / '商品短剧' 等
  });
}

/** 空项目结构：原型 paintAssets / paintHistory 等会直接访问 PROJ[k].chars/refs/shots，
 *  未选项目时必须给齐全数组字段，否则 concat 崩溃。 */
const _emptyProj = () => ({
  meta: { title: '', name: '', id: '', rawTitle: '', aspect: '9:16', dur: 20, genre: '' },
  brief: '', refs: [], shots: [], motions: [],
  chars: [], props: [], locks: [],
  script: { title: 'EP001', scenes: [] },
});

/* ---------------- 载入 ---------------- */
// 漫剧 + 商品短剧阶段文档列表（额外拉）
const COMIC_DOCS = ['图片提示词.md', '视频提示词.md', '剪辑单.md', '项目开发/creative-brief.md', '项目开发/source-analysis/triage.md', '项目开发/product-brief.md'];
const DOC_NAMES = ['卖点', '原著', '场景登记', '原剧本.md', '剧本.md', '视觉设定.md', '分镜.md', ...COMIC_DOCS];

/** 从后端拉项目元数据 + 全部文档；失败如实报错，不回落任何快照。 */
async function fetchAll() {
  try {
    await api('/api/health');
    const list = await api('/api/projects');
    _PROJECTS_CACHE = list || [];   // 更新归属缓存
    window.__PROJECTS__ = _PROJECTS_CACHE;   // 首页/历史页直接读这份真实列表
    // ?pid= 参数优先；否则等用户选（PID = null）
    const _q = new URLSearchParams(location.search);
    PID = _q.get('p') || _q.get('pid') || null;
    // 空项目列表（新账号）是后端正常响应不是断连：走无项目状态，不挂「后端未连接」红条
    if (PID && !list.some(p => p.id === PID)) PID = null;   // URL 里的项目不属于当前账号（切账号残留）
    // 切账号/URL 换项目后旧编辑态绝不残留到新项目（同名文档不恢复旧内容）
    if (_pdDocEdit && _pdDocEdit.pid !== PID) _pdDocEdit = null;
    if (_nodeTextEdit && _nodeTextEdit.pid !== PID) _nodeTextEdit = null;
    if (!PID) {
      // 没有选项目 → 返回 projects 列表，让 showPage 拦截触发选择器
      return { meta: null, docs: {}, assets: list, no_project_selected: true };
    }
    META = await api('/api/projects/' + encodeURIComponent(PID));
    if (typeof state !== 'undefined') {
      state.model = META.studio_model
        || (META.generation_suite === 'muse' ? 'muse'
        : META.video_provider === 'wan3' ? 'wan3' : 'h3');
    }
    const got = await Promise.all(DOC_NAMES.map(n =>
      api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent(n)}?ep=${META.episode}`)
        .catch(() => ({ content: '' }))));
    const docs = {}; const docMtimes = {};
    DOC_NAMES.forEach((n, i) => { docs[n] = got[i].content || ''; docMtimes[n] = got[i].mtime || 0; });
    const [realImgs, productImgs] = await Promise.all([
      api(`/api/projects/${encodeURIComponent(PID)}/assets?category=%E5%AE%9E%E6%99%AF`).catch(() => []),
      api(`/api/projects/${encodeURIComponent(PID)}/assets?category=%E5%95%86%E5%93%81%E5%9B%BE`).catch(() => []),
    ]);
    const assets = [...realImgs, ...productImgs];
    return { meta: META, docs, docMtimes, assets };
  } catch (e) {
    if (e && e.status === 401) {   // 未登录不是后端断连：不挂红条，登录卡已说明状态
      NEED_LOGIN = true; LAST_ERROR = '';
      const bb = document.getElementById('backendBanner'); if (bb) bb.remove();
      return null;
    }
    // 不再回落到静态快照：连不上后端就是连不上，如实报错（避免看到的是几天前的假数据）
    console.error('[adapter] 后端请求失败：', e);
    LAST_ERROR = e && e.message ? e.message : String(e);
    return null;
  }
}

/** 重新拉数据 → 同时写进 PROJ.minsu + PROJ.manju + PROJ.product → 触发原型 render() → 再挂一遍接线。 */
async function reload(notifyChanged) {
  const prevReal = (window.__REAL__ && window.__REAL__.pid) ? window.__REAL__ : null;
  const data = await fetchAll();
  if (!data) { if (!NEED_LOGIN) showBackendBanner(); return; }
  NEED_LOGIN = false;
  const bb = document.getElementById('backendBanner'); if (bb) bb.remove();
  LIVE = true;
  if (data.no_project_selected) {
    // 没选项目 → 设 window.__REAL__.pid = null，showPage 会拦截
    window.__REAL__ = { pid: null, meta: null, docs: {}, assets: data.assets || [], live: LIVE };
    PROJ.minsu = _emptyProj(); PROJ.manju = _emptyProj(); PROJ.product = _emptyProj();
    enhanceHome();  // 无项目也要绑创作页控件（模型/价格/发送），不能只剩静态兜底
    if (typeof syncTopbarCost === 'function') syncTopbarCost();
    return;
  }
  // 三 tab 共用同一后端项目的真实文档
  PROJ.minsu = adapt(data.meta, data.docs, 'minsu');
  PROJ.manju = adapt(data.meta, data.docs, 'manju');
  PROJ.product = adapt(data.meta, data.docs, 'product');
  window.__REAL__ = { pid: PID, meta: data.meta, docs: data.docs, doc_mtimes: data.docMtimes || {},
    assets: data.assets || [], live: LIVE, form: data.meta.form || '' };
  if (typeof render === 'function') render();
  enhance();
  enhanceHome();
  _enhanceSig = '';
  // 外部写回（巡检/节点工作台改稿）后进工作室：明确提示哪份文档已同步最新版
  // 顶栏成本随项目切换/生成后 reload 刷新，不停留在上个项目
  if (typeof syncTopbarCost === 'function') syncTopbarCost();
  if (notifyChanged && prevReal && prevReal.pid === PID && prevReal.docs) {
    const changed = DOC_NAMES.filter(n => (prevReal.docs[n] || '') !== (data.docs[n] || ''));
    if (changed.length) notify('文档已更新：' + changed.join('、') + '（已同步最新版）');
  }
}
// 拆分3a/3b抽出的account/projects段以裸名调用reload，残余IIFE须导出全局（点击时求值）
window.reload = reload;

/** 文档新鲜度检查：工作室页渲染的是 reload() 时的内存快照，节点工作台/巡检
 *  写回后若不重拉就会看到旧版（如剧本已无人物版、工作室还显示有人物版）。
 *  进入工作室/切换步骤/窗口聚焦时先比对磁盘 mtime+内容，变了才 reload 并提示，
 *  没变不重渲染（不打扰正在输入的内容）。与节点工作台共用同一 /docs 数据源。 */
let _docFreshChecking = false;
/* 离开当前编辑（切项目/删项目/登出）守卫：无改动直接退出编辑态放行；
   有未保存改动弹三选——保存并离开 / 放弃改动离开 / 取消离开。 */
async function _confirmLeavePdDocEdit(nextPid, actionLabel) {
  if (!_pdDocEdit) return true;
  if (nextPid && _pdDocEdit.pid === nextPid) return true;
  if (!_pdDocEdit.dirty) { _pdDocEdit = null; return true; }
  const act = actionLabel || '切换项目';
  const choice = await appConfirm({ icon: '✏️', title: '有未保存改动',
    message: _pdDocEdit.doc + ' 正在编辑且未保存。' + act +
      '前先保存到当前项目，还是放弃这些改动？',
    okText: '保存并' + act, cancelText: '取消' + act,
    extraAction: { label: '放弃改动' + act } });
  if (choice === 'extra') { _pdDocEdit = null; return true; }
  if (!choice) return false;
  const saved = _pdDocEdit.save ? await _pdDocEdit.save({ reloadAfter: false }) : false;
  if (!saved) notify('保存未成功，已取消' + act + '，改动仍在编辑框里');
  return saved;
}
window.__confirmLeavePdDocEdit = _confirmLeavePdDocEdit;
window._confirmLeavePdDocEdit = _confirmLeavePdDocEdit;  // projects段裸名调用
// 节点文本编辑态与守卫必须声明在 IIFE 顶层：fetchAll/切项目/beforeunload 在 enhanceHome 外引用，
// 声明在 enhanceHome 内会 ReferenceError 挂后端未连接红条（2026-12-20 8001 实测）。
async function _confirmLeaveNodeText(nextPid, nextEp, nextDoc) {
  if (!_nodeTextEdit) return true;
  if (nextPid && _nodeTextEdit.pid === nextPid &&
      (!nextEp || _nodeTextEdit.ep === nextEp) &&
      (!nextDoc || _nodeTextEdit.doc === nextDoc)) return true;
  if (!_nodeTextEdit.dirty) { _nodeTextEdit = null; return true; }
  const choice = await appConfirm({ icon: '✏️', title: '有未保存改动',
    message: _nodeTextEdit.doc + ' 正在编辑且未保存。切换前先保存到当前项目，还是放弃这些改动？',
    okText: '保存并切换', cancelText: '取消切换',
    extraAction: { label: '放弃改动切换' } });
  if (choice === 'extra') { _nodeTextEdit = null; return true; }
  if (!choice) return false;
  const saved = _nodeTextEdit.save ? await _nodeTextEdit.save() : false;
  if (!saved) notify('保存未成功，已取消切换，改动仍在编辑框里');
  return saved;
}
window.__confirmLeaveNodeText = _confirmLeaveNodeText;
window._confirmLeaveNodeText = _confirmLeaveNodeText;  // projects段裸名调用
window.pdResolutionOptions = pdResolutionOptions; window.pdSaveSettings = pdSaveSettings;  // nodes段裸名调用
window.pdUploadDoc = pdUploadDoc; window.pdUploadSegmentPrompts = pdUploadSegmentPrompts; window.runStage = runStage;  // nodes段裸名调用
window.bindProductDrama = bindProductDrama;  // pd-steps段自动化重试按钮裸名调用
async function refreshDocsIfStale() {
  if (!LIVE || !PID || _docFreshChecking) return;
  const real = window.__REAL__;
  if (!real || real.pid !== PID || !real.docs) return;
  _docFreshChecking = true;
  try {
    const ep = (META && META.episode) || 'EP001';
    const got = await Promise.all(DOC_NAMES.map(n =>
      api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent(n)}?ep=${ep}`)
        .catch(() => null)));
    const stale = DOC_NAMES.some((n, i) => got[i] &&
      ((got[i].content || '') !== (real.docs[n] || '') ||
       (got[i].mtime || 0) !== ((real.doc_mtimes || {})[n] || 0)));
    if (_pdDocEdit && _pdDocEdit.pid !== PID) _pdDocEdit = null;  // 跨项目残留编辑态直接清，不恢复不保存
    if (stale && _pdDocEdit) {
      // 正在编辑文档：自动刷新绝不冲掉编辑内容。被编辑文档被外部写回时
      // 提示用户选保留编辑（保存时覆盖新版）还是载入新版；其他文档变化先不刷。
      const i = DOC_NAMES.indexOf(_pdDocEdit.doc);
      const g = i >= 0 ? got[i] : null;
      if (g && (g.mtime || 0) !== _pdDocEdit.mtime &&
          _pdDocEdit.promptedMtime !== (g.mtime || 0)) {
        _pdDocEdit.promptedMtime = g.mtime || 0;
        const loadNew = await appConfirm({ icon: '📄', title: _pdDocEdit.doc + ' 已更新',
          message: '这份文档刚被生成/别处写回了新版，你正在编辑的内容还没保存。' +
            '载入新版会丢弃当前编辑；保留编辑则继续改，保存时会覆盖新版。',
          okText: '载入新版', cancelText: '保留编辑' });
        if (loadNew && _pdDocEdit) {
          _pdDocEdit.original = g.content || '';
          _pdDocEdit.mtime = g.mtime || 0;
          const ta = document.querySelector('[data-pd-doc-panel="' + _pdDocEdit.doc +
            '"] [data-pd-doc-text]');
          if (ta) { ta.value = _pdDocEdit.original; ta.dispatchEvent(new Event('input')); }
          if (window.__REAL__ && window.__REAL__.docs) {
            window.__REAL__.docs[_pdDocEdit.doc] = _pdDocEdit.original;
            if (window.__REAL__.doc_mtimes) window.__REAL__.doc_mtimes[_pdDocEdit.doc] = _pdDocEdit.mtime;
          }
          notify('已载入最新版 ' + _pdDocEdit.doc);
        } else if (_pdDocEdit) {
          _pdDocEdit.mtime = g.mtime || 0;  // 用户明确选保留编辑：保存时按新版 mtime 覆盖
          notify('保留你的编辑，保存时会覆盖刚写回的新版');
        }
      }
      return;
    }
    if (stale) await reload(true);
  } catch (e) { /* 检查失败不打扰当前页面，下次进入再查 */ }
  finally { _docFreshChecking = false; }
}
window.__refreshDocsIfStale = refreshDocsIfStale;
async function enhanceHome() {
  initCreateVideo();
/* =========================================================
   2.0 第一期：节点化工作台外壳（左导航 + 文本/分镜/参考图节点 + 双套选择器）
   旧工作室入口保留；视频工作树/素材库/音频/草稿箱为后续期占位。
   ========================================================= */
let NODE = { data: null, tree: null, view: 'texts', doc: '剧本.md', cat: 'all', seg: null, ep: null, compare: [],
  qKind: 'all', qStatus: 'all', museAuto: null, queueTasks: null, queueTimer: null, queueSig: '',
  queueCardSig: {} };
window.NODE = NODE; window.MUSE_KIND_LABEL = MUSE_KIND_LABEL; window.MUSE_STATUS_LABEL = MUSE_STATUS_LABEL;  // muse-queue段裸名引用


ensureNodePage();
ensureMuseAutoPage();
bindAccountAvatar();
window.bindNodeView = bindNodeView; window.openNodeWorkbench = openNodeWorkbench;  // muse-queue段裸名引用
  // 登录条
  let sess = { authed: true, reason: 'no_password_set' };
  let health = {};
  try {
    health = await api('/api/health');
    sess = await api('/api/session');
  } catch (e) {}
  if (sess.authed) {
    setPaidEnabled(sess.paid_enabled); PAID_STATE_LOADED = true;
    if (document.getElementById('cvModel')) { cvFillModels(); cvSyncOptions(); }
  }
  if (!sess.authed) showLoginGate();
  const bento = document.querySelector('#page-home .bento');
  if (bento && !document.getElementById('adminBar')) {
    const bar = document.createElement('div');
    bar.id = 'adminBar';
    bar.style.cssText = 'display:flex;align-items:center;gap:10px;margin:14px 0 8px;padding:8px 12px;' +
      'border:1px solid rgba(79,241,193,.25);border-radius:10px;background:rgba(79,241,193,.06);font-size:13px';
    if (sess.authed) {
      bar.innerHTML = `<span class="cpill" style="background:rgba(79,241,193,.15);color:#4ff1c1">🛡 已登录 ${esc(sess.username || '')}${sess.role === 'admin' ? '（管理员）' : ''}</span>
        ${sess.paid_enabled === false ? '<span class="cpill" style="background:rgba(226,105,95,.15);color:#e2695f">付费功能未开通（Muse ¥0 可用）</span>' : ''}
        <button class="btn btn-ghost btn-sm" id="newProjBtn">＋ 新建项目</button>
        <button class="btn btn-ghost btn-sm" id="logoutBtn">登出</button>`;
    } else {
      bar.innerHTML = `<span class="cpill" style="background:rgba(226,105,95,.15);color:#e2695f">🔐 需登录</span>
        <button class="btn btn-primary btn-sm" id="loginBtn">登录</button>
        <button class="btn btn-ghost btn-sm" id="newProjBtn" disabled style="opacity:.5">新建项目（未登录不可用）</button>`;
    }
    bento.parentElement.insertBefore(bar, bento.nextSibling);
    // 绑定
    const nb = bar.querySelector('#newProjBtn');
    if (nb) nb.onclick = newProjectDialog;
    const lb = bar.querySelector('#loginBtn'); if (lb) lb.onclick = () => loginDialog();
    const ob = bar.querySelector('#logoutBtn'); if (ob) ob.onclick = () => logout().then(ok => { if (!ok) return; const b2 = document.getElementById('adminBar'); if (b2) b2.remove(); showLoginGate(); });
  }
}
