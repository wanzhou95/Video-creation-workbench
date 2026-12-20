/* 真实数据 + 真实操作适配层。
   原则：不改原型 HTML，只在外部接线——
   1) 读：把项目 md 解析成原型的数据结构
   2) 写：卖点 / 地点名 / 实景图 保存回项目
   3) 跑：第 3/4/5 步的生成按钮接真实引擎
   4) 没接线的按钮统一灰掉并标「未接入」 */
(function () {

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
        aspect: meta.aspect, dur: Math.round(meta.seconds || 22), genre },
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
  let _pdDocEdit = null;  // 商品短剧①②③文档编辑态 {pid, ep, doc, original, current, mtime, dirty, promptedMtime, save}
  // 编辑态必须绑定打开时的项目/剧集/文档：同名文档跨项目绝不恢复旧内容，
  // 保存目标只认绑定项目，绝不把 A 项目内容保存到 B 项目。
  const _pdDocEditFor = (doc, ep) => !!(_pdDocEdit && _pdDocEdit.pid === PID &&
    _pdDocEdit.ep === ep && _pdDocEdit.doc === doc);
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


  /* ---------------- 商品短剧 step1 专属：商品图上传 ---------------- */
  /* ---------------- 商品短剧重构五步接线（drama10） ---------------- */
  function isDrama10Js() {
    return !!(META && META.product_drama && META.product_drama.flow === 'drama10');
  }
  async function pdSaveSettings(body) {
    const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`,
      { method: 'PUT', body: JSON.stringify(body) });
    if (META) META.product_drama = r.settings;
    return r.settings;
  }
  /** ③上传视频提示词（工作室③/节点文本③/节点③⑤段卡片共用）：
   *  选 .md/.txt → 后端预览解析校验 → 弹窗确认（段数/总时长/引用素材/
   *  格式问题/将保存为 视频提示词.md 并备份旧版）→ 确认才导入。
   *  0 段拒绝不覆盖；导入不计费、不自动触发任何生成。 */
  function pdUploadSegmentPrompts(ep, onDone) {
    ep = ep || (META && META.episode) || 'EP001';
    pickFiles('.md,.txt,text/markdown,text/plain', false, async (files) => {
      if (!files || !files.length) return;
      const file = files[0];
      const base = '/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segment-prompts/';
      const send = (path) => {
        const fd = new FormData();
        fd.append('file', file, file.name);
        return api(path, { method: 'POST', body: fd, headers: {} });
      };
      let pv;
      try {
        notify('解析校验上传的视频提示词…');
        pv = await send(base + 'preview-upload?ep=' + encodeURIComponent(ep));
      } catch (e) { return notify('上传校验失败：' + e.message); }
      if (!pv.can_import) {
        return notify('未解析到任何段：' +
          (pv.diagnosis || (pv.errors && pv.errors[0]) ||
            '支持「段 N｜标题」「段N」「小节N（约Xs）」纯文本或「## 段 N｜场 M｜场景 · 标题」') +
          '，已拒绝导入，现有视频提示词.md 未改动');
      }
      const lines = [
        '文件：' + pv.filename + '（' + pv.encoding + '）→ 保存为 视频提示词.md' +
          (pv.filename !== '视频提示词.md' ? '（建议文件名「视频提示词.md」，异名不拦截，内容为准）' : ''),
        '解析结果：共 ' + pv.segment_count + ' 段 · 总时长约 ' + pv.total_seconds +
          's · 引用素材 ' + pv.asset_count + ' 张',
        '按当前目标模型校验：' + pv.model_label,
      ];
      if (pv.asset_files && pv.asset_files.length)
        lines.push('引用素材：' + listSummaryText(pv.asset_files, '张'));
      // 硬警告：有段但素材清单 0 张识别时明示后果，不静默导入
      // （④将为空、⑤挂载为空；用户仍可确认导入）
      (pv.warnings || []).forEach(w => lines.push('⛔ ' + w));
      if ((pv.duration_mismatches || []).length)
        lines.push('⏱ 段头/分镜时长不一致 ' + pv.duration_mismatches.length +
          ' 段：' + pv.duration_mismatches.slice(0, 5).map(x => x.label +
            ' 段头' + x.header_seconds + 's/分镜最大结束' + x.shot_seconds +
            's' + (x.blocking ? '（⑤拦截）' : '（未填满警告）')).join('、') +
          '；导入后回③点「一键同步段头」按分镜秒数改段头再去⑤生成');
      if (pv.segment_count && !pv.asset_count && !(pv.warnings || []).length)
        lines.push('⛔ 素材清单未识别，④将为空：共 ' + pv.segment_count +
          ' 段但引用素材 0 张，每段需有「上传素材：图 N = 文件名（名字）」' +
          '清单行；照常导入后④没有设定图清单、⑤每段挂载为空');
      if (pv.errors && pv.errors.length)
        lines.push('⚠ 格式问题 ' + pv.errors.length + ' 条：' +
          pv.errors.slice(0, 8).join('；') +
          (pv.errors.length > 8 ? '；…（其余导入后在⑤段卡片顶部可见）' : ''));
      else lines.push('格式校验：通过');
      if (pv.unreferenced_after_count)
        lines.push('⚠ 导入后有 ' + pv.unreferenced_after_count + ' 张旧设定图（共 ' +
          pv.unreferenced_after_file_count + ' 个文件含版本）未被新③引用，将转入④' +
          '「未引用旧图」折叠区，不计入缺图统计、不删除，可在④一键清理');
      lines.push(pv.existing
        ? '确认后覆盖现有视频提示词.md，旧版先备份到 历史/；④设定图清单与⑤段卡片按新提示词重建，已有产物标过期不删除'
        : '确认后写入视频提示词.md；④设定图清单与⑤段卡片按新提示词生成');
      lines.push('上传导入不计费，不会自动触发任何生成');
      const ok = await appConfirm({ icon: '⬆', title: '上传视频提示词',
        message: lines.join('\n'),
        okText: (pv.segment_count && !pv.asset_count)
          ? '仍要导入（④将为空）' : '确认导入',
        cancelText: '取消' });
      if (!ok) return notify('已取消导入，现有视频提示词.md 未改动');
      try {
        const r = await send(base + 'upload?ep=' + encodeURIComponent(ep) +
          (pv.existing ? '&expected_mtime=' + pv.existing_mtime : ''));
        notify('视频提示词已导入：' + r.segment_count + ' 段 / ' + r.total_seconds +
          's，引用素材 ' + r.asset_count + ' 张' +
          (r.backup ? '；旧版已备份 ' + r.backup : '') +
          (r.unreferenced_after_count
            ? '；' + r.unreferenced_after_count + ' 张旧设定图已转入④未引用旧图折叠区'
            : '') +
          '。去④补设定图、⑤逐段生成');
        if (onDone) await onDone(r); else await reload();
      } catch (e) { notify('导入失败：' + e.message); }
    });
  }
  /** ①②上传剧本文档（工作室①②/节点文本①②共用，与③上传同口径）：
   *  选 .md/.txt → 后端预览统计（字数/场次/段落）→ 弹窗确认
   *  （将保存为 原剧本.md/剧本.md 并备份旧版）→ 确认才导入。
   *  空文件拒绝不覆盖；导入不计费、不自动触发任何生成。 */
  const PD_DOC_UPLOAD = {
    'script-source': { label: '原剧本', saveAs: '原剧本.md',
      downstream: '②③④⑤已有产物标过期不删除',
      next: '去②填产品信息做商品植入' },
    'product-implant': { label: '植入版剧本', saveAs: '剧本.md',
      downstream: '③④⑤已有产物标过期不删除',
      next: '去③生成段提示词' },
  };
  function pdUploadDoc(stage, ep, onDone) {
    const spec = PD_DOC_UPLOAD[stage];
    if (!spec) return notify('不支持上传的文档阶段：' + stage);
    ep = ep || (META && META.episode) || 'EP001';
    pickFiles('.md,.txt,text/markdown,text/plain', false, async (files) => {
      if (!files || !files.length) return;
      const file = files[0];
      const base = '/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/docs/' + encodeURIComponent(stage) + '/';
      const send = (path) => {
        const fd = new FormData();
        fd.append('file', file, file.name);
        return api(path, { method: 'POST', body: fd, headers: {} });
      };
      let pv;
      try {
        notify('统计校验上传的' + spec.label + '…');
        pv = await send(base + 'preview-upload?ep=' + encodeURIComponent(ep));
      } catch (e) { return notify('上传校验失败：' + e.message); }
      if (!pv.can_import) {
        return notify('上传文件没有正文内容（空文件），已拒绝导入，现有' +
          spec.saveAs + ' 未改动');
      }
      const lines = [
        '文件：' + pv.filename + '（' + pv.encoding + '）→ 保存为 ' + spec.saveAs +
          (pv.filename !== spec.saveAs
            ? '（建议文件名「' + spec.saveAs + '」，异名不拦截，内容为准）' : ''),
        '统计：约 ' + pv.char_count + ' 字 · ' + pv.scene_count + ' 场 · ' +
          pv.paragraph_count + ' 段落 · ' + pv.line_count + ' 行',
        pv.existing
          ? '确认后覆盖现有' + spec.saveAs + '，旧版先备份到 历史/；' + spec.downstream
          : '确认后写入' + spec.saveAs + '；' + spec.downstream,
        '上传导入不计费，不会自动触发任何生成',
      ];
      const ok = await appConfirm({ icon: '⬆', title: '上传' + spec.label,
        message: lines.join('\n'), okText: '确认导入', cancelText: '取消' });
      if (!ok) return notify('已取消导入，现有' + spec.saveAs + ' 未改动');
      try {
        const r = await send(base + 'upload?ep=' + encodeURIComponent(ep) +
          (pv.existing ? '&expected_mtime=' + pv.existing_mtime : ''));
        notify(spec.label + '已导入：约 ' + r.char_count + ' 字 / ' +
          r.scene_count + ' 场' +
          (r.backup ? '；旧版已备份 ' + r.backup : '') + '。' + spec.next);
        if (onDone) await onDone(r); else await reload();
      } catch (e) { notify('导入失败：' + e.message); }
    });
  }
  function pdResolutionOptions(d) {
    const prices = d.price_per_second || {};
    // 商品短剧固定 480P（2026-12-17 定版），下拉只剩 480P 一项
    return ['480P'].map(r =>
      `<option value="${r}" ${r === d.resolution ? 'selected' : ''}>${r}` +
      (prices[r] != null ? ` ¥${prices[r]}/s` : '') +
      `${d.price_estimated ? '（估算）' : ''}</option>`).join('');
  }
  function pdModelOptions(models, cur) {
    // 商品短剧③目标模型只留 Seedance 2.5 480P（2026-12-17 定版）；
    // 旧选择（Wan3/HappyWan/2.0/H3/720P）回退显示 Seedance 2.5 480P
    const m = (models || {})['seedance-2.5'];
    if (!m) return '';
    return `<option value="seedance-2.5" selected>${esc(m.label)} · ` +
      `段长5–28s由台词量+情绪语速定 · 参考图≤10·视频/音频≤5 · 480P ¥0.17/s</option>`;
  }
  function pdMissingText(c) {
    const m = c.missing_segments || [];
    if (!m.length) return '';
    return m.length > 1 ? '段' + m[0] + '–' + m[m.length - 1] : '段' + m[0];
  }
  /* 一键同步段头（③横幅/⑤确认框共用）：先预览改动段数/总时长
     变化/超28拆段拦截，确认后才写回（备份历史/，正文不动，
     不计费）。取消/无可同步返回 null。 */
  window.pdSyncDurations = pdSyncDurations;  // pd-segcards段裸名调用
  async function pdSyncDurations(ep, index) {
    const url = '/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/segment-prompts/sync-durations?ep=' +
      encodeURIComponent(ep || 'EP001');
    const pv = await api(url, { method: 'POST',
      body: JSON.stringify({ confirm: false, index: index || null }) });
    if (!pv.changed_count && !pv.shifted_count) {
      notify((pv.blocked || []).length
        ? '⛔ ' + pv.blocked.map(x => x.reason).join('；')
        : '段头与分镜已一致，无需同步');
      return null;
    }
    const lines = [
      ...(pv.changes || []).map(x => x.label + ' 段头' +
        (x.old_header_seconds != null ? x.old_header_seconds + 's' : '无秒数') +
        '→' + x.new_seconds + 's（分镜最大结束' +
        x.shot_seconds + 's，起止 ' + x.old_range + '→' + x.new_range + '）'),
      pv.shifted_count ? '后续段起止顺延 ' + pv.shifted_count + ' 段' : '',
      ...(pv.blocked || []).map(x => '⛔ ' + x.reason),
      '总时长 ' + pv.total_before + 's→' + pv.total_after + 's（' +
        (pv.total_delta >= 0 ? '+' : '') + pv.total_delta + 's）',
      '只改段头秒数与起止，正文台词不动；旧版备份到历史/，不计费、不触发任何生成。' +
        '同步后⑤按新秒数提交，费用在生成确认框重新确认。',
    ].filter(Boolean);
    const ok = await appConfirm({ icon: '⏱', title: '一键同步段头',
      message: lines.join('\n'), okText: '确认同步', cancelText: '取消' });
    if (!ok) return null;
    return await api(url, { method: 'POST',
      body: JSON.stringify({ confirm: true, index: index || null,
        expected_mtime: pv.existing_mtime }) });
  }
  /* 拆分超限段/重排段号/上传去重（③横幅）：先预览拆后段数/
     每段秒数/台词字数不变/总时长/段号映射/受影响选定版，
     确认后才写回（备份旧③+旧段版本.json，不计费）。 */
  async function pdRepairSegmentFormat(ep) {
    const url = '/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/segment-prompts/repair-format?ep=' +
      encodeURIComponent(ep || 'EP001');
    const pv = await api(url, { method: 'POST',
      body: JSON.stringify({ confirm: false }) });
    if (!pv.changed) {
      notify((pv.blocked || []).length
        ? '⛔ 拆不了：' + pv.blocked.join('；')
        : '段格式已合规（单段5–28s、段号连续、上传文件名不重复），无需修复');
      return null;
    }
    const lines = [
      '将修：超限拆分/段号重排/上传重复去重/未引用补参考句/漏挂补挂/段头同步（见下清单）；不修：重复台词/重复正文/总时长偏差（需删段或重写，横幅有删除入口）',
      '段数 ' + pv.before_count + '→' + pv.after_count + ' 段，总时长 ' +
        pv.before_seconds + 's→' + pv.after_seconds + 's，台词字数 ' +
        pv.dialogue_chars_before + '→' + pv.dialogue_chars_after +
        ' 字（逐字保留，不截断不压缩）',
      ...(pv.splits || []).map(x => x.label + ' ' + x.from_seconds +
        's 按分镜边界拆为 ' + x.to_seconds.join('+') + 's'),
      pv.order_sorted ? '段块按声明段号排序（乱序段归位）' : '',
      pv.renumbered ? '段号顺序重排：' +
        (pv.declared_mapping || []).slice(0, 12).map(x =>
          '原段' + x.from + '→段' + x.to).join('、') +
        ((pv.declared_mapping || []).length > 12 ? ' 等' : '') : '',
      ...(pv.deduped_uploads || []).map(x => x.label +
        ' 上传素材重复文件名去重：' + x.files.join('、') +
        '（保留首次，图号顺延、引用同步）'),
      ...(pv.referenced_unreferenced || []).map(x => x.label +
        ' 未引用挂载补参考句：' + x.files.join('、') +
        '（保留挂载，参考行去重不堆叠）'),
      (pv.dropped_registry || []).length
        ? '被拆段的旧选定版登记解除（视频文件保留，拆后段需在⑤重新生成选版）：位置' +
          pv.dropped_registry.join('、') : '',
      ...((pv.remaining_issues || []).length
        ? ['修复后仍剩：' + pv.remaining_issues.join('；')] : []),
      ...(pv.blocked || []).map(x => '⛔ 仍拦截：' + x),
      '旧③与旧段版本.json 先备份到历史/，不计费、不触发任何生成；' +
        '修复后总时长不变，重复尾段/总时长偏差仍需用「删除指定段」处理。',
    ].filter(Boolean);
    const ok = await appConfirm({ icon: '🧩',
      title: '拆分超限段/重排段号', message: lines.join('\n'),
      okText: '确认修复写回', cancelText: '取消' });
    if (!ok) return null;
    return await api(url, { method: 'POST',
      body: JSON.stringify({ confirm: true,
        expected_mtime: pv.existing_mtime }) });
  }
  function pdCompletenessHtml(c, runningStage) {
    if (!c || (!c.actual_count && !c.entry_count)) return '';
    const box = (inner) => '<div style="margin-top:8px;padding:10px 12px;' +
      'border:1px solid rgba(245,179,1,.55);border-radius:10px;' +
      'background:rgba(245,179,1,.10);color:#ffd97a;font-size:13.5px;' +
      'font-weight:600">' + inner + '</div>';
    const dupTxt = (c.duplicate_segments && c.duplicate_segments.length)
      ? '，重复段：' + c.duplicate_segments.join('、') +
        '（共 ' + c.entry_count + ' 条）' : '';
    const phTxt = c.placeholder_count
      ? '，含 ' + c.placeholder_count + ' 行生成占位符' : '';
    const negTxt = c.negative_missing_count
      ? '，' + c.negative_missing_count + ' 段缺每段负向（⑤提交自动补齐）' : '';
    const mountItems = c.mount_missing_items || [];
    const mountTxt = mountItems.length
      ? '，⚠ ' + c.mount_missing_count + ' 段出镜漏挂（' +
        mountItems.slice(0, 8).map(x => x.label + ' ' + x.name +
          (x.look || '')).join('、') +
        (mountItems.length > 8 ? ' 等' + mountItems.length + '处' : '') +
        '；不阻断⑤生成，脸可能不一致）' +
        ' <button class="btn btn-ghost btn-sm" id="pdFixMounts">一键补挂</button>'
      : '';
    const cov = c.dialogue_coverage || {};
    const covTxt = cov.known
      ? '，台词覆盖 ' + cov.covered_lines + '/' + cov.total_lines + ' 句' +
        (cov.missing_count
          ? '，⛔ 缺' + cov.missing_count + '句（' +
            (cov.missing || []).slice(0, 5).map(x =>
              '场' + (x.scene || '?') + ' ' + x.speaker + '「' +
              String(x.text).slice(0, 24) + '」').join('；') + '）'
          : '')
      : '';
    const dupBodyTxt = ((c.duplicate_bodies || {}).exact_groups || []).length
      ? '，⛔ 正文完全重复：' + c.duplicate_bodies.exact_groups.map(g =>
          g.segments.join('=')).join('、') + '（疑似复制凑时长，⑤生成拦截，请删段或重写指定段）'
      : '';
    const dupDlgTxt = ((c.duplicate_dialogues || {}).exact_groups || []).length
      ? '，⛔ 台词完全重复：' + c.duplicate_dialogues.exact_groups.map(g =>
          g.segments.join('=') + '（整段台词' + g.chars + '字逐字相同，②只出现' +
          g.script_allowance + '次，台词「' + String(g.preview || '').slice(0, 30) +
          '…」，⑤拦截超出段' + (g.excess_segments || []).join('、') +
          '不扣费） <button class="btn btn-ghost btn-sm" data-delete-dup="' +
          esc((g.excess_segments || []).join(',')) +
          '">删除超出段' + esc((g.excess_segments || []).join('、')) +
          '（预览覆盖变化）</button>').join('；')
      : '';
    const simDlgTxt = ((c.duplicate_dialogues || {}).similar_pairs || []).length
      ? '，⚠ 台词高度相似：' + c.duplicate_dialogues.similar_pairs.map(g =>
          g.segments.join('≈') + '（相似度' + g.similarity + '）').join('、') +
        '（仅警告可人工放行，不判未完成、不拦生成）'
      : '';
    const speechTxt = (c.speech_compressed_count || c.speech_dragged_count)
      ? '，⚠ 语速异常：压缩' + (c.speech_compressed_count || 0) +
        '镜/拖延' + (c.speech_dragged_count || 0) + '镜（' +
        (c.speech_issues || []).slice(0, 3).map(x => x.message).join('；') +
        '；可人工放行）'
      : '';
    const anchorTxt = c.anchor_warning
      ? '，⚠ ' + c.anchor_warning.message : '';
    const durSrcTxt = (c.duration_source && c.duration_source.label)
      ? '，' + c.duration_source.label : '';
    const durWarnTxt = c.duration_warning
      ? '<div style="font-weight:400;font-size:12px;margin-top:4px">⚠ ' +
        esc(c.duration_warning) + '</div>' : '';
    const mmItems = c.duration_mismatches || [];
    const mmTxt = mmItems.length
      ? '，' + (c.duration_mismatch_blocking_count ? '⛔' : '⚠') +
        ' 段头/分镜时长不一致：' +
        mmItems.slice(0, 5).map(x => x.label + ' 段头' + x.header_seconds +
          's/分镜最大结束' + x.shot_seconds + 's' +
          (x.blocking ? '（⑤拦截不扣费）' : '（未填满警告）')).join('、') +
        (mmItems.length > 5 ? ' 等' + mmItems.length + '段' : '') +
        ' <button class="btn btn-ghost btn-sm" id="pdSyncDurations">一键同步段头</button>'
      : '';
    const autoTxt = (c.auto_repaired && c.auto_repaired.changed)
      ? '，✅ 已自动修复：' + esc((c.auto_repaired.items || []).join('；')) +
        '（已备份）' : '';
    const fmtMsgs = c.format_issue_messages || [];
    const formatTxt = fmtMsgs.length
      ? '，⛔ 段格式问题：' + fmtMsgs.slice(0, 6).map(x => esc(x)).join('；') +
        (fmtMsgs.length > 6 ? ' 等' + fmtMsgs.length + '条' : '') +
        '（完整性不标完成，⑤超限段拦截不扣费）' +
        ' <button class="btn btn-ghost btn-sm" id="pdRepairFormat">拆分超限段/重排段号</button>'
      : '';
    const extraTxt = covTxt + dupBodyTxt + dupDlgTxt + simDlgTxt + speechTxt + anchorTxt + mmTxt + formatTxt + autoTxt;
    const overTxt = (c.ref_over_limit_segments || []).length
      ? '，⛔ ' + c.ref_over_limit_segments.map(x => x.label).join('、') +
        ' 参考素材超限（图片≤10/视频≤5/音频≤5，⑤提交拦截，请拆段或减挂）'
      : '';
    if (runningStage === 'segment-prompts') {
      return box('⏳ 段提示词生成中：唯一段号已有 ' + c.actual_count +
        '/目标 ' + c.target_count + ' 段 · ' + c.total_seconds + 's/' +
        c.target_seconds + 's' + dupTxt + phTxt +
        '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
        '生成结束后按唯一段号重算；重复段会被系统自动清理，不用现在处理</div>');
    }
    if (c.complete && !mountTxt && !overTxt && !speechTxt && !anchorTxt && !simDlgTxt && !mmTxt && !formatTxt)
      return '<div class="hint" style="margin-top:6px;color:#7ee2a0">✅ 台词全覆盖·无重复：' +
        c.actual_count + ' 段 · 实际' + c.total_seconds + 's（目标参考' + c.target_seconds + 's' + durSrcTxt + '）' + covTxt + negTxt + '</div>' + durWarnTxt;
    if (c.complete) return box('✅ 台词全覆盖·无重复：' + c.actual_count + ' 段 · 实际' +
      c.total_seconds + 's（目标参考' + c.target_seconds + 's' + durSrcTxt + '）' + extraTxt + negTxt + mountTxt + overTxt + durWarnTxt +
      '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
      '漏挂可一键补挂（旧版备份历史/，不计费）或忽略直接去⑤生成；' +
      '超限段⑤提交会被拦截，须回③拆段或减挂</div>');
    const needCleanup = !!(c.duplicate_count || c.placeholder_count);
    const cleanupBtn = needCleanup
      ? ' <button class="btn btn-ghost btn-sm" id="pdCleanupSegs">' +
        (c.duplicate_count ? '清理重复段（保留最新版）' : '清理占位行（保留全部段）') +
        '</button>' : '';
    if (!c.missing_count && needCleanup && !c.over_count) {
      return box('⚠ 段数已齐：唯一段号 ' + c.actual_count + '/目标 ' +
        c.target_count + ' 段 · ' + c.total_seconds + 's/' + c.target_seconds +
        's' + dupTxt + phTxt + mountTxt + overTxt + mmTxt + formatTxt + cleanupBtn +
        '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
        '只清理占位行/重复条目，已有段正文原样保留，旧版先备份到历史/，不计费</div>');
    }
    if (c.over_count > 0 && !c.missing_count) {
      return box('⚠ 段数超额：唯一段号 ' + c.actual_count + '/目标 ' +
        c.target_count + ' 段（多 ' + c.over_count + ' 段）· ' +
        c.total_seconds + 's/' + c.target_seconds + 's' + dupTxt + phTxt +
        mmTxt + formatTxt + cleanupBtn +
        '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
        '超额不续写；要减段请编辑③删除多余段，或重新生成本步</div>');
    }
    const contLabel = needCleanup
      ? '清理重复并续写补齐台词'
      : '续写补齐台词';
    if (!c.missing_count) {
      return box('⚠ ③未完成：唯一段号已有 ' + c.actual_count +
        ' 段 · 实际' + c.total_seconds + 's（目标参考' + c.target_seconds + 's' + durSrcTxt + '）' +
        extraTxt + dupTxt + phTxt + negTxt + mountTxt + overTxt + cleanupBtn +
        '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
        '正文/台词重复请用下方「删除指定段」删超出段（预览后确认，段号重排+登记迁移）' +
        '或「重写指定段」修复（预览校验后确认写回，其余段不动）；' +
        '语速异常可人工放行</div>' + durWarnTxt);
    }
    return box('⚠ 台词/场次未覆盖完整：唯一段号已有 ' + c.actual_count +
      ' 段 · 实际' + c.total_seconds + 's（目标参考' + c.target_seconds +
      's' + durSrcTxt + '，偏差不凑数），只续写缺失台词/场次约 ' +
      c.missing_count + ' 段（' + pdMissingText(c) + '，单段 ' +
      (c.duration_min || 5) + '–' + (c.duration_max || 28) + 's 由台词量+情绪语速定）' +
      extraTxt + dupTxt + phTxt + negTxt + mountTxt + overTxt +
      ' <button class="btn btn-primary btn-sm" id="pdContinueSegs">' +
      contLabel + '</button>' + cleanupBtn +
      '<div style="font-weight:400;font-size:12px;margin-top:4px">' +
      '保留已有段，只续写缺失台词/场次，禁止复制已有段凑时长；清理会先备份旧版到历史/；' +
      'Muse 套 ¥0 建任务，付费套走文本模型确认框计费</div>' + durWarnTxt);
  }
  function pdPlanText(mins, models, modelKey) {
    const spec = (models || {})[modelKey] || {};
    const hi = Math.min(28, spec.duration_max || 28);
    const target = Math.max(mins * 60, 5);
    const loN = Math.max(1, Math.ceil(target / hi));
    const hiN = Math.max(1, Math.ceil(target / 5));
    return '规划：段数由台词量决定（单段5–' + hi +
      's由台词量+情绪语速定、不锚定12s；按目标时长粗估约' + loN + '–' + hiN +
      '段仅供参考），广告段落在全片60%–70%时长处';
  }
  function pdLoadError(root, box, e) {
    // 加载失败不再无限「加载中」：可见错误 + 重试（清元素标记后重绑）
    if (!box) return;
    delete box.dataset.pdBound;
    box.innerHTML = '<div class="hint" style="color:#ff8a8e">加载失败：' + esc(e.message || e) +
      '（后端刚重启时稍等再试）</div><div class="btn-row">' +
      '<button class="btn btn-ghost btn-sm pdRetry">重试加载</button></div>';
    box.querySelector('.pdRetry').onclick = () => {
      box.innerHTML = '<div class="hint">加载中…</div>'; bindProductDrama(root); };
  }
  function pdStepNav(root, step) {
    // 五步上下步导航：不设门禁，任意一步可直接打开；生成时才校验前置
    const main = root.querySelector('.ws-main');
    if (!main || main.querySelector('#pdStepNav')) return;
    const names = ['剧本来源', '商品植入', '段提示词', '设定图', '视频生成'];
    const nav = document.createElement('div');
    nav.id = 'pdStepNav'; nav.className = 'btn-row';
    nav.style.cssText = 'margin-top:14px;justify-content:space-between';
    nav.innerHTML =
      (step > 1 ? '<button class="btn btn-ghost" id="pdPrevStep">← 上一步：' + names[step - 2] + '</button>' : '<span></span>') +
      (step < 5
        ? '<button class="btn btn-primary" id="pdNextStep">下一步：' + names[step] + ' →</button>'
        : '<span></span>');
    main.appendChild(nav);
    const prev = nav.querySelector('#pdPrevStep');
    if (prev) prev.onclick = () => jump('product', step - 1);
    const next = nav.querySelector('#pdNextStep');
    if (next) next.onclick = () => jump('product', step + 1);
  }
  /* ---------------- 商品短剧一键自动化（选跑到哪步/进度面板/取消） ---------------- */
  let _pdAutoTimer = null, _pdAutoTerminalSeen = '';
  const PD_AUTO_STATUS = { pending: '等待', running: '运行中', waiting: '等待回写',
    done: '已完成', skipped: '已跳过（已完成）', failed: '失败',
    cancelled: '已取消', beyond_target: '未选' };
  function pdAutoRender(root, state) {
    const panel = root.querySelector('#pdAutoPanel');
    if (!panel) return;
    if (!state) { panel.style.display = 'none'; panel.innerHTML = '';
      delete panel.dataset.autoSig; return; }
    panel.style.display = '';
    const running = state.status === 'running' && state.alive;
    const chips = (state.steps || []).map(s => {
      const color = { done: '#7ee2a0', skipped: '#7ee2a0', running: '#b7aaff',
        waiting: '#f5b301', failed: '#ff8a8e', cancelled: '#ff8a8e' }[s.status] || 'var(--txt2)';
      const statusText = s.rerun && s.status === 'done' ? '已重新生成'
        : s.rerun && s.status === 'running' ? '已过期·重新生成中'
        : s.rerun && s.status === 'waiting' ? '已过期·等待回写'
        : s.stale && s.status === 'pending' ? '已过期·将重新生成'
        : (PD_AUTO_STATUS[s.status] || s.status);
      return `<span style="border:1px solid ${color};color:${color};border-radius:999px;` +
        `padding:2px 10px;font-size:12px">${esc(s.label)} · ${statusText}</span>`;
    }).join(' ');
    const elapsed = state.elapsed != null ? ` · 已运行 ${Math.round(state.elapsed)}s` : '';
    // 结构签名不含 elapsed/detail：轮询只增量更新文字，取消按钮不重建防闪烁
    const sig = JSON.stringify([state.status, state.alive, state.target_step,
      state.suite, state.model, state.error || '',
      (state.splice || {}).path || '',
      (state.steps || []).map(x => [x.status, x.rerun, x.stale])]);
    if (panel.dataset.autoSig === sig && panel.querySelector('#pdAutoElapsed')) {
      setTextIfChanged(panel.querySelector('#pdAutoElapsed'), elapsed);
      setTextIfChanged(panel.querySelector('#pdAutoDetail'), state.detail || '');
      return;
    }
    panel.dataset.autoSig = sig;
    panel.innerHTML =
      `<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">` +
      `<strong>🤖 一键自动化</strong><span class="hint" style="margin:0">跑到 ` +
      `${esc((state.steps[state.target_step - 1] || {}).label || '')} · ` +
      `${state.suite === 'muse' ? 'Muse 套 ¥0' : 'API 套 ' + esc(state.model || '')}` +
      `<span id="pdAutoElapsed">${esc(elapsed)}</span></span>` +
      (running ? '<button class="btn btn-ghost btn-sm" id="pdAutoCancel" ' +
        'style="margin-left:auto;color:#ff8a8e;border-color:#ff8a8e">取消自动化</button>' : '') +
      (!running && state.status !== 'done'
        ? '<button class="btn btn-primary btn-sm" id="pdAutoContinue" style="margin-left:auto">继续自动化</button>' : '') +
      `</div><div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">${chips}</div>` +
      `<div class="hint" style="margin-top:8px"><span id="pdAutoDetail">${esc(state.detail || '')}</span>` +
      `${state.error ? '<br><span style="color:#ff8a8e">' + esc(state.error) + '</span>' : ''}` +
      `${state.splice ? '<br>成片：' + esc(state.splice.path) : ''}</div>`;
    const cancelBtn = panel.querySelector('#pdAutoCancel');
    if (cancelBtn) cancelBtn.onclick = async () => {
      const ok = await appConfirm({ icon: '🛑', title: '取消一键自动化',
        message: '停止推进后续步；当前步按既有取消语义收尾（API 当前调用结束不回写、' +
          'Muse 未回写任务取消、未提交的段不提交）。已完成步产物保留，可重新一键续跑。',
        okText: '确认取消', cancelText: '继续跑' });
      if (!ok) return;
      cancelBtn.disabled = true;
      try {
        const ep = (META && META.episode) || 'EP001';
        await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/auto/cancel?ep=${ep}`,
          { method: 'POST', body: '{}' });
        notify('已请求取消自动化');
        pdAutoPoll(root, true);
      } catch (e) { notify('取消失败：' + e.message); cancelBtn.disabled = false; }
    };
    const contBtn = panel.querySelector('#pdAutoContinue');
    if (contBtn) contBtn.onclick = () => pdAutoOpenDialog(root, state.target_step || 5);
  }
  async function pdAutoPoll(root, once) {
    if (!isDrama10Js() || !PID) return;
    try {
      const ep = (META && META.episode) || 'EP001';
      const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/auto?ep=${ep}`);
      pdAutoRender(root, d.state);
      const st = d.state;
      if (st && st.status === 'running' && st.alive) {
        if (!_pdAutoTimer) _pdAutoTimer = setInterval(() => pdAutoPoll(root), 2500);
      } else {
        if (_pdAutoTimer) { clearInterval(_pdAutoTimer); _pdAutoTimer = null; }
        // 终态后刷新一次页面数据（文档/设定图/段状态同步），防重复 reload
        if (st && st.id && _pdAutoTerminalSeen !== st.id + st.status && !once) {
          _pdAutoTerminalSeen = st.id + st.status;
          if (st.status === 'done') notify('一键自动化完成：' + (st.detail || ''));
          if (st.status === 'failed') notify('一键自动化停住：' + (st.error || st.detail || ''));
          await reload();
        }
      }
    } catch (e) { /* 轮询失败静默，下次 enhance 再试 */ }
  }
  async function pdAutoOpenDialog(root, presetTarget) {
    _ensureConfirmStyle();
    const ep = (META && META.episode) || 'EP001';
    let target = presetTarget || 5;
    const el = document.createElement('div');
    el.className = 'modal on'; el.id = 'pdAutoDialog';
    document.body.appendChild(el);
    const close = () => el.remove();
    const paint = async () => {
      el.innerHTML = '<div class="box" style="width:min(560px,100%)">' +
        '<h3>🤖 一键自动化</h3><div class="hint">加载预估中…</div></div>';
      let pv;
      try {
        pv = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/auto/preview` +
          `?ep=${ep}&target_step=${target}`);
      } catch (e) {
        el.innerHTML = '<div class="box"><h3>🤖 一键自动化</h3>' +
          `<div class="hint" style="color:#ff8a8e">${esc(e.message)}</div>` +
          '<div class="cf-actions"><button class="btn btn-ghost" data-x="close">关闭</button></div></div>';
        el.querySelector('[data-x]').onclick = close;
        return;
      }
      const stepRows = pv.steps.map(s =>
        `<label style="display:flex;gap:8px;align-items:center;padding:6px 0;cursor:pointer">` +
        `<input type="radio" name="pdAutoTarget" value="${s.step}" ${s.step === target ? 'checked' : ''}>` +
        `<span>跑到 ${esc(s.label)}</span>` +
        `<span class="hint" style="margin:0">${s.step > target ? '不跑'
          : s.stale ? '⚠ 已过期·将重新生成'
          : s.done && s.will_run ? '上游重生·将重新生成'
          : s.done ? '✓ 已完成（跳过）' : '将执行'}</span></label>`).join('');
      el.innerHTML = '<div class="box" style="width:min(560px,100%)">' +
        '<h3>🤖 一键自动化</h3>' +
        _cfRowsHtml([{ label: '当前套', value: pv.suite === 'muse'
            ? 'Muse 半自动 ¥0（建任务巡检回写）'
            : 'API 付费（文本 ' + pv.llm_model + ' · 视频 ' + pv.model_label + '）' },
          ...(pv.suite !== 'muse'
            ? [{ label: '预估合计', value: '图片+视频约 ¥' + pv.estimate.total +
                '（文本 token 另计）', tone: 'cost' }] : [])]) +
        '<div class="cf-note">已完成且未过期步自动跳过；已过期步及其下游重新生成；' +
        'checker 不过会停在该步说明，不硬闯。' +
        (pv.suite !== 'muse' ? '确认即一次性确认总预估，不再逐段弹框。'
          : '确认即授权自动化自动确认 Muse 回写并推进到所选步。') + '</div>' +
        stepRows +
        (pv.notes.length ? `<div class="cf-detail">${pv.notes.map(esc).join('<br>')}</div>` : '') +
        (pv.blockers.length
          ? `<div class="cf-note cf-danger-note">⚠ ${pv.blockers.map(esc).join('<br>⚠ ')}</div>` : '') +
        '<div class="cf-actions"><button class="btn btn-ghost" data-x="close">先不跑</button>' +
        `<button class="btn btn-primary" data-x="go" ${pv.blockers.length || pv.running ? 'disabled' : ''}>` +
        `${pv.running ? '自动化运行中' : '确认开始自动化'}</button></div></div>`;
      el.querySelectorAll('input[name=pdAutoTarget]').forEach(r => {
        r.onchange = () => { target = Number(r.value); paint(); };
      });
      el.querySelector('[data-x=close]').onclick = close;
      const go = el.querySelector('[data-x=go]');
      if (go) go.onclick = async () => {
        go.disabled = true;
        try {
          await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/auto/start?ep=${ep}`,
            { method: 'POST', body: JSON.stringify({ target_step: target, confirm: true }) });
          close();
          notify('一键自动化已启动，进度看顶部面板，可随时取消');
          _pdAutoTerminalSeen = '';
          pdAutoPoll(root);
        } catch (e) { notify('启动失败：' + e.message); go.disabled = false; }
      };
    };
    el.onclick = (e) => { if (e.target === el) close(); };
    paint();
  }
  function pdAutoEnsure(root) {
    // 一键自动化按钮放在流程步骤行（①…⑤）末尾 + 进度面板：
    // 五步页面都在，切换步骤不消失，刷新恢复状态；窄屏步骤行换行不挤压步骤
    const stepsRow = root.querySelector('.studio-head .steps');
    const act = stepsRow || root.querySelector('.sact');
    if (stepsRow) { stepsRow.style.flexWrap = 'wrap'; stepsRow.style.overflowX = 'visible'; }
    if (act && !root.querySelector('#pdAutoBtn')) {
      const b = document.createElement('button');
      b.id = 'pdAutoBtn';
      b.className = 'btn btn-primary btn-sm';
      b.style.cssText = 'margin-left:auto;flex:0 0 auto;align-self:center';
      b.textContent = '🤖 一键自动化';
      b.title = '选跑到哪一步，自动按流程推进（可取消）';
      b.onclick = () => pdAutoOpenDialog(root, 5);
      act.appendChild(b);
    }
    const head = root.querySelector('.studio-head');
    if (head && !root.querySelector('#pdAutoPanel')) {
      const panel = document.createElement('div');
      panel.id = 'pdAutoPanel';
      panel.className = 'panel-box';
      panel.style.cssText = 'margin:10px 0;display:none';
      head.insertAdjacentElement('afterend', panel);
    }
    pdAutoPoll(root);
  }

  /* 商品短剧①②③文档点击编辑/空白粘贴：点内容或「编辑/粘贴/编辑」进编辑态，
     保存走节点文本接口（文档名白名单 + expected_mtime 防冲突，整篇落盘同源文档，
     下游靠 mtime 标过期）；③保存前用上传预览解析校验，0 段警告确认；
     空内容拦截不存空文档。保存不计费、不触发生成，付费禁用账号可用。 */
  function bindPdDocEditor(root, ep) {
    const panel = (root.matches && root.matches('[data-pd-doc-panel]'))
      ? root : root.querySelector('[data-pd-doc-panel]');
    if (!panel || panel.dataset.pdDocBound) return;
    const doc = panel.dataset.pdDocPanel;
    const view = panel.querySelector('[data-pd-doc-view]');
    const editor = panel.querySelector('[data-pd-doc-editor]');
    const ta = panel.querySelector('[data-pd-doc-text]');
    const saveBtn = panel.querySelector('[data-pd-doc-save]');
    const cancelBtn = panel.querySelector('[data-pd-doc-cancel]');
    const status = panel.querySelector('[data-pd-doc-status]');
    if (!view || !editor || !ta || !saveBtn || !cancelBtn) return;
    panel.dataset.pdDocBound = '1';  // 元素齐了才算绑好，缺元素不占位锁死
    // 切到新项目/剧集/文档后旧编辑态不恢复：清掉残留，面板显示新项目原文
    if (_pdDocEdit && !_pdDocEditFor(doc, ep)) _pdDocEdit = null;
    const syncState = () => {
      if (!_pdDocEditFor(doc, ep)) return;
      _pdDocEdit.current = ta.value;
      _pdDocEdit.dirty = ta.value !== _pdDocEdit.original;
      saveBtn.disabled = !_pdDocEdit.dirty;
      if (status) status.textContent = _pdDocEdit.dirty
        ? '有未保存改动（' + ta.value.length + ' 字）' : '无改动';
    };
    const exitEdit = () => {
      _pdDocEdit = null;
      editor.style.display = 'none';
      view.style.display = '';
      panel.querySelectorAll('[data-pd-doc-edit]').forEach(b => {
        if (b.tagName === 'BUTTON') b.style.display = '';
      });
    };
    const showEditor = () => {
      view.style.display = 'none';
      panel.querySelectorAll('button[data-pd-doc-edit]').forEach(b => { b.style.display = 'none'; });
      editor.style.display = '';
      syncState();
      ta.focus();
    };
    const enterEdit = async () => {
      if (_pdDocEditFor(doc, ep)) {
        // 重渲染后编辑器被重置为隐藏、编辑态还在：恢复显示（含未保存内容），
        // 不能只 focus 隐藏文本域让点击看起来没反应
        if (editor.style.display === 'none') {
          if (!ta.value) ta.value = _pdDocEdit.current != null
            ? _pdDocEdit.current : _pdDocEdit.original;
          showEditor();
        } else ta.focus();
        return;
      }
      // 先用内存快照立刻打开编辑器给可见反馈，再后台拉全文校准；
      // 接口慢/挂时点击也不能毫无反应
      const pidAtOpen = PID;
      let content = (window.__REAL__ && window.__REAL__.pid === pidAtOpen &&
        window.__REAL__.docs || {})[doc] || '';
      let mtime = ((window.__REAL__ && window.__REAL__.pid === pidAtOpen &&
        window.__REAL__.doc_mtimes) || {})[doc] || 0;
      _pdDocEdit = { pid: pidAtOpen, ep, doc, original: content, current: content,
        mtime, dirty: false, promptedMtime: null, save: null };
      ta.value = content;
      if (panel.__pdSaveEdit) _pdDocEdit.save = panel.__pdSaveEdit;
      showEditor();
      if (!content) notify('直接粘贴全部内容，保存后即可进下一步');
      try {
        const fresh = await api('/api/projects/' + encodeURIComponent(pidAtOpen) +
          '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
        // 拉全文期间用户已开始改：不覆盖输入，只校准 mtime 基线
        if (_pdDocEditFor(doc, ep) && !_pdDocEdit.dirty) {
          _pdDocEdit.original = fresh.content || '';
          _pdDocEdit.current = _pdDocEdit.original;
          _pdDocEdit.mtime = fresh.mtime || 0;
          ta.value = _pdDocEdit.original;
          syncState();
        } else if (_pdDocEditFor(doc, ep)) {
          _pdDocEdit.mtime = fresh.mtime || 0;
        }
      } catch (e) { /* 拉不到就用内存快照，保存时 mtime 冲突会拦截 */ }
    };
    panel.querySelectorAll('[data-pd-doc-edit]').forEach(el => {
      el.addEventListener('click', enterEdit);
    });
    panel.__pdEnterEdit = enterEdit;
    if (_pdDocEditFor(doc, ep)) enterEdit();  // 同项目重渲染后恢复编辑态；跨项目不恢复
    ta.addEventListener('input', syncState);
    cancelBtn.onclick = async () => {
      if (_pdDocEditFor(doc, ep) && _pdDocEdit.dirty) {
        const ok = await appConfirm({ icon: '✏️', title: '放弃未保存改动？',
          message: doc + ' 有未保存的改动，取消编辑会丢弃这些改动，恢复原文。',
          okText: '放弃改动', cancelText: '继续编辑', danger: true });
        if (!ok) return;
      }
      exitEdit();
    };
    const saveEdit = async (opts) => {
      if (!_pdDocEditFor(doc, ep)) {
        notify('项目已切换，未保存到新项目；请回原项目重新打开再编辑');
        return false;
      }
      const editPid = _pdDocEdit.pid;
      const content = ta.value;
      if (!content.trim()) {
        notify('内容为空，已拦截：不要存空文档覆盖 ' + doc + '，粘贴正文后再保存');
        return false;
      }
      if (content === _pdDocEdit.original) { notify('无改动，不用保存'); return false; }
      saveBtn.disabled = true;
      try {
        if (doc === '视频提示词.md') {
          // 保存前轻校验：复用上传预览解析（只解析不落盘），0 段警告确认
          const fd = new FormData();
          fd.append('file', new Blob([content], { type: 'text/markdown' }), '视频提示词.md');
          const pv = await api('/api/projects/' + encodeURIComponent(editPid) +
            '/product-drama/segment-prompts/preview-upload?ep=' + encodeURIComponent(ep),
            { method: 'POST', body: fd, headers: {} });
          if (!pv.segment_count) {
            const go = await appConfirm({ icon: '⚠️', title: '解析不到段落',
              message: '这份视频提示词解析不到任何段：' +
                (pv.diagnosis || (pv.errors && pv.errors[0]) ||
                  '支持「段 N｜标题」「段N」「小节N（约Xs）」纯文本或「## 段 N｜场 M｜场景 · 标题」') +
                '。保存后④设定图与⑤段卡片将无段可用。仍要保存吗？',
              okText: '仍要保存', cancelText: '返回修改', danger: true });
            if (!go) { syncState(); return false; }
          } else if ((pv.duration_mismatches || []).length) {
            notify('解析到 ' + pv.segment_count + ' 段，⏱ 段头/分镜时长不一致：' +
              pv.duration_mismatches.slice(0, 3).map(x => x.label + ' 段头' +
                x.header_seconds + 's/分镜最大结束' + x.shot_seconds + 's' +
                (x.blocking ? '（⑤拦截）' : '（未填满警告）')).join('、') +
              '；保存后在③横幅点「一键同步段头」');
          } else if (pv.errors && pv.errors.length) {
            notify('解析到 ' + pv.segment_count + ' 段，有 ' + pv.errors.length +
              ' 条格式问题，保存后到⑤顶部看详情');
          }
        }
        const r = await api('/api/projects/' + encodeURIComponent(editPid) +
          '/nodes/text?ep=' + encodeURIComponent(ep),
          { method: 'PUT', body: JSON.stringify({ name: doc, content,
            expected_mtime: _pdDocEdit.mtime }) });
        if (window.__REAL__ && window.__REAL__.pid === editPid && window.__REAL__.docs) {
          window.__REAL__.docs[doc] = content;
          if (window.__REAL__.doc_mtimes) window.__REAL__.doc_mtimes[doc] = r.mtime;
        }
        exitEdit();
        notify('已保存 ' + doc +
          (r.placeholder_removed ? '，已自动剔除占位行 ' + r.placeholder_removed + ' 行' : '') +
          ((r.duration_mismatches || []).length
            ? '；⏱ 段头/分镜时长不一致 ' + r.duration_mismatches.length +
              ' 段（' + r.duration_mismatches.slice(0, 3).map(x => x.label +
                ' 段头' + x.header_seconds + 's/分镜' + x.shot_seconds + 's').join('、') +
              '），在③横幅点「一键同步段头」，⑤生成前会拦截不一致段'
            : '，下游已有产物标过期，可进下一步'));
        if (!opts || opts.reloadAfter !== false) await reload();
        return true;
      } catch (e) {
        syncState();
        if (e.status === 409) {
          const loadNew = await appConfirm({ icon: '📄', title: doc + ' 已被修改',
            message: '保存冲突：这份文档在你编辑期间被别处写回了新版。' +
              '载入新版会丢弃当前编辑；保留编辑可继续改，再保存时会覆盖新版。',
            okText: '载入新版', cancelText: '保留编辑' });
          if (loadNew) {
            try {
              const fresh = await api('/api/projects/' + encodeURIComponent(editPid) +
                '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
              _pdDocEdit.original = fresh.content || '';
              _pdDocEdit.mtime = fresh.mtime || 0;
              ta.value = _pdDocEdit.original;
              syncState();
              notify('已载入最新版 ' + doc);
            } catch (e2) { notify('载入新版失败：' + e2.message); }
          } else {
            try {
              const fresh = await api('/api/projects/' + encodeURIComponent(editPid) +
                '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
              _pdDocEdit.mtime = fresh.mtime || 0;
            } catch (e2) { /* 拿不到新 mtime 就保持原值，下次保存再冲突提示 */ }
            notify('保留你的编辑，再点保存会覆盖新版');
          }
        } else {
          notify('保存失败：' + e.message);
        }
        return false;
      }
    };
    panel.__pdSaveEdit = saveEdit;
    if (_pdDocEditFor(doc, ep)) _pdDocEdit.save = saveEdit;
    saveBtn.onclick = () => saveEdit();
    if (!window.__pdDocUnloadBound) {
      window.__pdDocUnloadBound = true;
      window.addEventListener('beforeunload', (e) => {
        if ((_pdDocEdit && _pdDocEdit.dirty) ||
            (_nodeTextEdit && _nodeTextEdit.dirty)) { e.preventDefault(); e.returnValue = ''; }
      });
    }
  }

  /* 文档/人物表编辑入口兜底委托：enhance 幂等 guard 或接线时序漏绑时，
     点击仍能进编辑（已绑面板走自身监听，不重复触发）。 */
  if (!window.__pdDocDelegated) {
    window.__pdDocDelegated = true;
    document.addEventListener('click', (e) => {
      const el = e.target.closest && e.target.closest('[data-pd-doc-edit]');
      if (el) {
        const panel = el.closest('[data-pd-doc-panel]');
        if (panel && !panel.__pdEnterEdit) {
          bindPdDocEditor(panel, (META && META.episode) || 'EP001');
          if (panel.__pdEnterEdit) panel.__pdEnterEdit();
        }
        return;
      }
      const ct = e.target.closest && e.target.closest('[data-char-table-open]');
      if (ct && !ct.dataset.ctOpenBound && PID) {
        openCharacterTable((META && META.episode) || 'EP001', reload);
      }
    });
  }

  async function bindProductDrama(root) {
    if (!isDrama10Js() || !PID) return;
    const step = (state.step && state.step.product) || 1;
    pdStepNav(root, step);
    pdAutoEnsure(root);
    const ep = META.episode || 'EP001';
    bindPdDocEditor(root, ep);
    if ((step === 1 || step === 2) && !root.querySelector('#pdCharTableBar')) {
      const main = root.querySelector('.ws-main');
      if (main) {
        const bar = document.createElement('div');
        bar.id = 'pdCharTableBar';
        bar.innerHTML = '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0">' +
          '<b>👥 人物表</b><span class="hint" style="margin:0">加载中…</span>' +
          '<button class="btn btn-ghost btn-sm" data-char-table-open="1">查看 / 编辑人物表</button></div>';
        main.prepend(bar);
        bindCharTableGen(bar, ep, reload); bindCharPrompts(bar, ep, reload, null);
        api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/character-table?ep=' + encodeURIComponent(ep))
          .then(v => {
            const hint = bar.querySelector('.hint');
            if (hint) hint.textContent = v.found
              ? '共 ' + v.count + ' 人 · 来源：' + v.source_label + '（④人物图按此表生成）' +
                ((v.incomplete_characters || []).length
                  ? '；⚠ 缺年龄/造型：' + v.incomplete_characters.join('、') +
                    '，点「查看 / 编辑人物表」里补生成' : '')
              : '还没有人物表，点右侧新建或到④补生成';
          })
          .catch(e => {
            const hint = bar.querySelector('.hint');
            if (hint) hint.textContent = '人物表状态加载失败：' + e.message;
          });
      }
    }
    try {
      const pdBox1 = root.querySelector('#pdSettings1');
      if (step === 1 && pdBox1 && !pdBox1.dataset.pdBound) {
        pdBox1.dataset.pdBound = '1';
        const upDoc1 = root.querySelector('#pdUploadSourceDoc');
        if (upDoc1 && !upDoc1.dataset.pdBound) {
          upDoc1.dataset.pdBound = '1';
          upDoc1.onclick = () => pdUploadDoc('script-source', ep);
        }
        // 灵感区旁时长先接线（不等设置接口）：接口失败也能选时长/保存
        const durEl = root.querySelector('#pdTargetMin');
        const planEl = root.querySelector('#pdPlanHint');
        const modelsRef = { models: {}, model: 'seedance-2.5',
                            seconds: (META.product_drama || {}).target_seconds || 0, label: '' };
        const syncDur = () => {
          if (!durEl) return;
          const mins = parseFloat(durEl.value) || (modelsRef.seconds / 60) || 10;
          if (planEl) planEl.textContent = (durEl.value ? '' :
            '手动时长留空：' + (modelsRef.label || '按上传剧本/视频实际时长') + '。') +
            pdPlanText(mins, modelsRef.models,
            (root.querySelector('#pdModel') || {}).value || modelsRef.model);
          root.querySelectorAll('.pdDurPreset').forEach(b => {
            const on = Number(b.dataset.min) === mins;
            b.style.borderColor = on ? '#7c6cff' : ''; b.style.color = on ? '#b7aaff' : ''; });
        };
        if (durEl && !durEl.dataset.pdDurBound) {
          durEl.dataset.pdDurBound = '1';
          durEl.addEventListener('input', syncDur);
          durEl.addEventListener('change', async () => {
            let mins = parseFloat(durEl.value);
            if (!mins || mins <= 0) {
              durEl.value = ''; syncDur();
              try { await pdSaveSettings({ target_seconds: 0, target_seconds_manual: false });
                notify('手动时长已清空，按上传剧本/视频实际时长'); }
              catch (e) { notify('时长保存失败：' + e.message); }
              return; }
            mins = Math.min(30, Math.max(0.5, mins)); durEl.value = mins; syncDur();
            try { await pdSaveSettings({ target_seconds: Math.round(mins * 60),
                    target_seconds_manual: true });
              modelsRef.seconds = Math.round(mins * 60);
              notify('手动目标时长已保存：' + mins + ' 分钟（覆盖实际）'); }
            catch (e) { notify('时长保存失败：' + e.message); }
          });
          root.querySelectorAll('.pdDurPreset').forEach(b => {
            b.onclick = () => { durEl.value = b.dataset.min;
              durEl.dispatchEvent(new Event('change')); }; });
        }
        const insp = root.querySelector('#pdInspiration');
        if (insp && !insp.dataset.pdBound) {
          insp.dataset.pdBound = '1';
          insp.addEventListener('change', async () => {
            try { await pdSaveSettings({ inspiration: insp.value }); notify('灵感已保存'); }
            catch (e) { notify('灵感保存失败：' + e.message); } });
        }
        syncDur();
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`);
        const cfg = d.settings || {};
        modelsRef.models = d.models || {}; modelsRef.model = 'seedance-2.5';
        modelsRef.seconds = (d.duration_source || {}).seconds || cfg.target_seconds || 600;
        modelsRef.label = (d.duration_source || {}).label || '';
        pdBox1.innerHTML =
          '<div class="field-label">目标视频模型</div>' +
          `<select class="select" id="pdModel">${pdModelOptions(d.models, 'seedance-2.5')}</select>`;
        if (insp && document.activeElement !== insp) insp.value = cfg.inspiration || '';
        if (durEl && document.activeElement !== durEl)
          durEl.value = (cfg.target_seconds && cfg.target_seconds_manual === true)
            ? cfg.target_seconds / 60 : '';
        const modelEl = root.querySelector('#pdModel');
        if (modelEl) modelEl.addEventListener('change', syncDur);
        syncDur();
        const ref = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-video`).catch(() => null);
        const box = root.querySelector('#pdRefBox');
        const tr = (ref && ref.transcribe) || {};
        const fp = (ref && ref.frame_plan) || {};
        let refHint;
        if (ref && ref.exists) {
          refHint = `<div class="hint">已解析：${esc(ref.file)} · 原片 ${ref.duration}s（约 ${(ref.duration / 60).toFixed(1)} 分钟）· 关键帧 ${ref.frames.length} 张全发 · ` +
            (ref.transcribing ? '台词转写中（SenseVoice 本地）…'
              : fp.has_transcript
                ? `台词已转写 ${fp.transcript_lines} 句（${esc(fp.transcript_source || '')}）`
                : '⚠ 台词未转写：' + esc(ref.transcribe_error || ref.transcript_note || '无台词，生成时台词靠画面推断')) +
            '<br>手动时长留空时按原片实际时长（尽量还原），手动填写才覆盖。</div>';
        } else {
          refHint = '<div class="hint">未上传参考视频（也可以只填灵感）' +
            (tr.ready ? ' · 本地转写已就绪（SenseVoice）'
              : tr.installing ? ' · 本地转写模型安装中：' + esc(tr.install_progress || '')
              : ' · ⚠ 本地转写模型未安装，上传后无台词转写') + '</div>';
        }
        box.innerHTML = refHint +
          '<div class="btn-row"><button class="btn btn-ghost btn-sm" id="pdUploadRef">上传参考视频并解析</button>' +
          (ref && ref.exists ? '<button class="btn btn-ghost btn-sm" id="pdUseRefDur">目标时长用原片时长</button>' : '') +
          (ref && ref.exists && fp.has_transcript
            ? '<button class="btn btn-ghost btn-sm" id="pdViewTranscript">查看/编辑转写台词</button>' : '') +
          (ref && ref.exists && !fp.has_transcript && tr.ready && !ref.transcribing
            ? '<button class="btn btn-ghost btn-sm" id="pdRunTranscribe">本地转写台词</button>' : '') +
          (!tr.ready && !tr.installing
            ? '<button class="btn btn-ghost btn-sm" id="pdInstallTranscribe">一键安装本地转写模型（约230MB）</button>' : '') +
          '</div>' +
          (tr.install_error ? '<div class="hint" style="color:#f0b6b0">转写模型安装失败：' +
            esc(tr.install_error) + '（可重试）</div>' : '');
        const pollRef = () => setTimeout(async () => {
          const r2 = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-video`).catch(() => null);
          if (r2 && (r2.transcribing || (r2.transcribe && r2.transcribe.installing))) pollRef();
          else await reload();
        }, 4000);
        if ((ref && ref.transcribing) || tr.installing) pollRef();
        const instBtn = box.querySelector('#pdInstallTranscribe');
        if (instBtn) instBtn.onclick = async () => {
          instBtn.disabled = true; instBtn.textContent = '安装中（下载约230MB）…';
          try {
            await api('/api/product-drama/transcribe-install', { method: 'POST' });
            notify('本地转写模型安装中，完成后自动刷新');
            pollRef();
          } catch (e) { notify('安装启动失败：' + e.message); await reload(); }
        };
        const runTrBtn = box.querySelector('#pdRunTranscribe');
        if (runTrBtn) runTrBtn.onclick = async () => {
          runTrBtn.disabled = true; runTrBtn.textContent = '转写中…';
          try {
            await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-transcribe`,
              { method: 'POST' });
            notify('SenseVoice 本地转写中（14分钟视频约1分钟），完成后自动刷新');
            pollRef();
          } catch (e) { notify('转写启动失败：' + e.message); await reload(); }
        };
        const viewTrBtn = box.querySelector('#pdViewTranscript');
        if (viewTrBtn) viewTrBtn.onclick = async () => {
          let view;
          try {
            view = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-transcript`);
          } catch (e) { return notify('台词加载失败：' + e.message); }
          const el = document.createElement('div');
          el.className = 'modal on'; document.body.appendChild(el);
          const close = () => { document.removeEventListener('keydown', onKey, true); el.remove(); };
          const onKey = e => { if (e.key === 'Escape') close(); };
          document.addEventListener('keydown', onKey, true);
          el.onclick = e => { if (e.target === el) close(); };
          el.innerHTML = '<div class="box" style="width:min(860px,96vw);max-height:92vh;overflow:auto">' +
            '<h3>🎙 转写台词</h3><div class="sub">来源：' + esc(view.source || '') +
            (view.edited ? '（用户修订版，生成优先用它）' : '') +
            ' · ' + esc(view.note || '') + '<br>可直接改错字，保存后生成原剧本以修订版为准。</div>' +
            '<textarea class="input" id="pdTranscriptText" rows="20" style="width:100%;box-sizing:border-box;' +
            'font-family:ui-monospace,Consolas,monospace">' + esc(view.text || '') + '</textarea>' +
            '<div class="cf-actions"><button class="btn btn-ghost" id="pdTranscriptClose">关闭</button>' +
            '<button class="btn btn-primary" id="pdTranscriptSave">保存修订台词</button></div></div>';
          el.querySelector('#pdTranscriptClose').onclick = close;
          el.querySelector('#pdTranscriptSave').onclick = async (ev) => {
            ev.target.disabled = true; ev.target.textContent = '保存中…';
            try {
              await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-transcript`,
                { method: 'PUT', body: JSON.stringify({
                  text: el.querySelector('#pdTranscriptText').value }) });
              close(); notify('修订台词已保存，生成原剧本优先用它'); await reload();
            } catch (e) {
              ev.target.disabled = false; ev.target.textContent = '保存修订台词';
              notify('保存失败：' + e.message);
            }
          };
        };
        const useRef = box.querySelector('#pdUseRefDur');
        if (useRef) useRef.onclick = () => {
          const el = root.querySelector('#pdTargetMin');
          if (el) { el.value = Math.max(0.5, Math.round(ref.duration / 6) / 10);
            el.dispatchEvent(new Event('change')); } };
        const genBtn1 = root.querySelector('#genBtn');
        const docRow = (root.querySelector('#pdUploadSourceDoc') || {}).parentElement;
        if (genBtn1 && docRow) docRow.appendChild(genBtn1);
        box.querySelector('#pdUploadRef').onclick = () => pickFiles('video/*', false, async (files) => {
          if (!files || !files.length) return;
          const fd = new FormData();
          fd.append('file', files[0], files[0].name);
          notify('参考视频上传解析中（大文件需等一会）…');
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-video`,
              { method: 'POST', body: fd, headers: {} });
            notify(`解析完成：原片 ${r.duration}s，关键帧 ${r.frames.length} 张，` +
              (r.transcript ? '台词已转写' : '台词未转写（看参考视频区提示）') +
              '，手动时长留空时按原片实际时长');
            await reload();
          } catch (e) { notify('解析失败：' + e.message); }
        });
        root.querySelector('#pdSave1').onclick = async () => {
          try {
            const _mins = parseFloat(root.querySelector('#pdTargetMin').value);
            await pdSaveSettings({
              target_seconds: _mins > 0 ? Math.round(_mins * 60) : 0,
              target_seconds_manual: _mins > 0,
              target_model: root.querySelector('#pdModel').value,
              inspiration: root.querySelector('#pdInspiration').value });
            if (root.querySelector('#pdModel').value !== (cfg.target_model || 'seedance-2.5')) {
              if (typeof state !== 'undefined') state.model = root.querySelector('#pdModel').value;
              if (META) { META.generation_suite = 'api'; META.studio_model = state.model; }
            }
            notify('设置已保存，点下方上传原剧本同行的生成原剧本');
            await reload();
          } catch (e) { notify('保存失败：' + e.message); }
        };
        bindProductStep1(root);  // 商品图上传（可选，剧情铺垫参考）
      }
      const pdBox2 = root.querySelector('#pdProductForm');
      if (step === 2 && pdBox2 && !pdBox2.dataset.pdBound) {
        pdBox2.dataset.pdBound = '1';
        const upDoc2 = root.querySelector('#pdUploadImplantDoc');
        if (upDoc2 && !upDoc2.dataset.pdBound) {
          upDoc2.dataset.pdBound = '1';
          upDoc2.onclick = () => pdUploadDoc('product-implant', ep);
        }
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`);
        const prod = (d.settings || {}).product || {};
        root.querySelector('#pdProductForm').innerHTML =
          '<div class="row2"><div><div class="field-label">产品名</div>' +
          `<input class="input" id="pdProdName" value="${esc(prod.name || '')}"></div>` +
          '<div><div class="field-label">价格（逐字进台词）</div>' +
          `<input class="input" id="pdProdPrice" value="${esc(prod.price || '')}" placeholder="例：10包9.9"></div></div>` +
          '<div class="field-label">卖点（逐字使用，不编造功效）</div>' +
          `<textarea class="input" id="pdProdPoints" style="min-height:70px">${esc(prod.selling_points || '')}</textarea>`;
        const instr = root.querySelector('#pdInstruction');
        if (instr) instr.value = (d.settings || {}).instruction || '';
        root.querySelector('#pdSave2').onclick = async () => {
          try {
            await pdSaveSettings({
              product: { name: root.querySelector('#pdProdName').value,
                         price: root.querySelector('#pdProdPrice').value,
                         selling_points: root.querySelector('#pdProdPoints').value },
              instruction: root.querySelector('#pdInstruction').value });
            notify('产品与修改意见已保存，点本行生成植入版剧本');
            await reload();
          } catch (e) { notify('保存失败：' + e.message); }
        };
      }
      const pdBox3 = root.querySelector('#pdModelBox');
      if (step === 3 && pdBox3 && !pdBox3.dataset.pdBound) {
        pdBox3.dataset.pdBound = '1';
        // 上传按钮先接线（不等设置接口）：接口失败也能上传导入
        const upBtn = root.querySelector('#pdUploadPrompts');
        if (upBtn && !upBtn.dataset.pdBound) {
          upBtn.dataset.pdBound = '1';
          upBtn.onclick = () => pdUploadSegmentPrompts(ep);
        }
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`);
        const cfg = d.settings || {};
        root.querySelector('#pdModelBox').innerHTML =
          '<div class="field-label">目标视频模型（换模型需重新生成本步）</div>' +
          `<select class="select" id="pdModel3">${pdModelOptions(d.models, 'seedance-2.5')}</select>` +
          `<div class="hint" style="margin-top:6px">${(d.duration_source || {}).label || ''}${(d.duration_source || {}).warning ? '；⚠' + d.duration_source.warning : ''}。规划：段数由台词量决定（单段${d.plan.duration_min}–${d.plan.duration_max}s由台词量+情绪语速定、不锚定12s；粗估约${(d.plan.count_range || [])[0]}–${(d.plan.count_range || [])[1]}段仅供参考），广告段落在全片60%–70%时长处</div>` +
          pdCompletenessHtml(d.completeness, d.running_stage) +
          '<div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
          '<span style="font-size:13px">重写指定段</span>' +
          '<input class="input" id="pdRewriteSpec" placeholder="如 37,41-54" style="width:150px">' +
          '<button class="btn btn-ghost btn-sm" id="pdRewriteSegs">生成重写候选</button>' +
          '<button class="btn btn-ghost btn-sm" id="pdRewriteCandidate">查看重写候选</button>' +
          '<span class="hint">只替换指定段、其余段不动；先预览台词覆盖/语速再确认写回</span></div>' +
          '<div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
          '<span style="font-size:13px">删除指定段</span>' +
          '<input class="input" id="pdDeleteSpec" placeholder="如 19,20" style="width:150px">' +
          '<button class="btn btn-ghost btn-sm" id="pdDeleteSegs">预览并删除</button>' +
          '<span class="hint">台词重复超出段删这里：先预览删后段数/时长/台词覆盖/选定版，确认后段号重排+版本登记迁移，旧版备份历史/，视频文件不删、不计费</span></div>';
        const doCleanupSegs = async () => {
          const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/cleanup-duplicates?ep=${encodeURIComponent(ep)}`,
            { method: 'POST' });
          notify('已清理重复段 ' + r.removed_entries + ' 条' +
            (r.placeholder_removed ? '、占位行 ' + r.placeholder_removed + ' 行' : '') +
            '，保留唯一段 ' + r.segment_count + ' 段' +
            (r.backup ? '；旧版已备份 ' + r.backup : ''));
          return r;
        };
        const cleanupBtn = root.querySelector('#pdCleanupSegs');
        if (cleanupBtn) cleanupBtn.onclick = async () => {
          const c = d.completeness || {};
          const ok = await appConfirm({ icon: '🧹', title: '清理重复段',
            message: '每段号保留最新一版，删除重复条目' +
              (c.duplicate_segments && c.duplicate_segments.length
                ? '（' + c.duplicate_segments.join('、') + '）' : '') +
              (c.placeholder_count ? '与 ' + c.placeholder_count + ' 行占位符' : '') +
              '；旧版先备份到历史/，不计费、不触发任何生成。',
            okText: '确认清理', cancelText: '取消' });
          if (!ok) return;
          cleanupBtn.disabled = true;
          try { await doCleanupSegs(); await reload(); }
          catch (e) { notify('清理失败：' + e.message); cleanupBtn.disabled = false; }
        };
        const fixMountsBtn = root.querySelector('#pdFixMounts');
        if (fixMountsBtn) fixMountsBtn.onclick = async () => {
          const c = d.completeness || {};
          const items = c.mount_missing_items || [];
          const ok = await appConfirm({ icon: '🧩', title: '一键补挂出镜漏挂',
            message: '把漏挂的已知资产追加进对应段上传素材清单并补引用句' +
              '（' + items.slice(0, 10).map(x => x.label + ' ' + x.name +
                (x.look || '')).join('、') + '）；错造型换正确资产。' +
              '旧版先备份到历史/，不计费、不触发任何生成。' +
              '超 10 张上限的低优先级项会取舍不补并明示。' +
              '不想改旧文档可取消，⑤仍可照常生成（脸可能不一致）。',
            okText: '确认补挂', cancelText: '忽略，先不补' });
          if (!ok) return;
          fixMountsBtn.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/fix-mounts?ep=${encodeURIComponent(ep)}`,
              { method: 'POST', body: '{}' });
            notify('已补挂 ' + (r.fixed || []).length + ' 处' +
              ((r.tradeoff || []).length ? '，取舍未补 ' + r.tradeoff.length + ' 处（达10张上限）' : '') +
              ((r.skipped || []).length ? '，跳过 ' + r.skipped.length + ' 处（无资产先例/无清单行）' : '') +
              (r.backup ? '；旧版已备份 ' + r.backup : ''));
            await reload();
          } catch (e) { notify('补挂失败：' + e.message); fixMountsBtn.disabled = false; }
        };
        const syncDurBtn = root.querySelector('#pdSyncDurations');
        if (syncDurBtn) syncDurBtn.onclick = async () => {
          syncDurBtn.disabled = true;
          try {
            const r = await pdSyncDurations(ep, null);
            if (!r) { syncDurBtn.disabled = false; return; }
            notify('已同步段头 ' + r.changed_count + ' 段' +
              (r.shifted_count ? '、后续顺延 ' + r.shifted_count + ' 段' : '') +
              '，总时长 ' + r.total_before + 's→' + r.total_after + 's' +
              ((r.blocked || []).length
                ? '；未同步：' + r.blocked.map(x => x.reason).join('；') : '') +
              (r.backup ? '；旧版已备份 ' + r.backup : '') +
              '。去⑤按新秒数确认生成');
            await reload();
          } catch (e) { notify('同步段头失败：' + e.message); syncDurBtn.disabled = false; }
        };
        root.querySelectorAll('[data-delete-dup]').forEach(b => {
          b.onclick = () => {
            const inp = root.querySelector('#pdDeleteSpec');
            const btn = root.querySelector('#pdDeleteSegs');
            if (inp && btn) { inp.value = b.dataset.deleteDup; btn.click(); }
            else notify('删除指定段入口在下方，填段号 ' + b.dataset.deleteDup + ' 预览删除');
          };
        });
        const repairFmtBtn = root.querySelector('#pdRepairFormat');
        if (repairFmtBtn) repairFmtBtn.onclick = async () => {
          repairFmtBtn.disabled = true;
          try {
            const r = await pdRepairSegmentFormat(ep);
            if (!r) { repairFmtBtn.disabled = false; return; }
            notify('已修复段格式：' + r.before_count + '→' +
              r.after_count + ' 段，总时长 ' + r.before_seconds +
              's→' + r.after_seconds + 's，台词 ' +
              r.dialogue_chars_after + ' 字不变' +
              (r.backup ? '；旧版已备份 ' + r.backup : '') +
              '。重复尾段仍需删段处理，再去⑤生成');
            ['#pdSegmentsBox', '#pdAssetsBox'].forEach(sel => {
              const b = root.querySelector(sel);
              if (b) delete b.dataset.pdBound;
            });
            await reload();
          } catch (e) { notify('修复段格式失败：' + e.message); repairFmtBtn.disabled = false; }
        };
        const contBtn = root.querySelector('#pdContinueSegs');
        if (contBtn) contBtn.onclick = async () => {
          const c = d.completeness || {};
          if (c.duplicate_count || c.placeholder_count) {
            const ok = await appConfirm({ icon: '🧹', title: '清理重复并续写补齐',
              message: '先清理重复段/占位行（旧版备份到历史/，每段号保留最新版），' +
                '再只续写缺失的 ' + pdMissingText(c) + ' 补齐台词/场次' +
                '（不按总时长凑数）。续写走文本模型确认框计费（Muse 套 ¥0）。',
              okText: '清理并续写', cancelText: '取消' });
            if (!ok) return;
            contBtn.disabled = true;
            try { await doCleanupSegs(); }
            catch (e) { notify('清理失败：' + e.message); contBtn.disabled = false; return; }
            contBtn.disabled = false;
          }
          await runStage('segment-prompts', '段提示词续写补齐', contBtn, { ep,
            instruction: '续写补齐：唯一段号已有 ' + c.actual_count +
              ' 段（实际' + c.total_seconds + 's，目标参考' + c.target_seconds +
              's' + ((c.duration_source && c.duration_source.label) ? '，' + c.duration_source.label : '') + '，偏差不凑数），只 append 缺失台词/场次的 ' +
              pdMissingText(c) +
              '，已存在的段号禁止重写/重复追加、禁止复制已有段正文，每批最多 6 段，' +
              '单段5–28s由台词量+情绪语速定（禁止默认12s锚定）、段头标秒数+起止时间码、' +
              '每段代码块末尾带负向行，素材文件名与已有段一致' });
        };
        const rewriteSpec = () =>
          (root.querySelector('#pdRewriteSpec') || {}).value.trim();
        const showRewriteCandidate = async (r) => {
          const rep2 = r.report || {};
          const comp = rep2.completeness || {};
          const cov = comp.dialogue_coverage || {};
          const rows = (rep2.segments || []).map(s =>
            '段' + s.index + ' ' + s.duration + 's·台词' + s.dialogue_chars +
            '字' + (s.implied_rate ? '·约' + s.implied_rate + '字/秒' : '')).join('；');
          const ok = await appConfirm({ icon: '✏️', title: '重写候选校验报告',
            okText: '确认写回指定段', cancelText: '先不写回',
            message: '段范围：' + (r.indices || []).join('、') +
              '\n合并后总时长：' + rep2.total_seconds + 's' +
              '\n台词覆盖：' + (cov.known
                ? cov.covered_lines + '/' + cov.total_lines + '句' +
                  (cov.missing_count ? '，仍缺' + cov.missing_count + '句' : '，全覆盖')
                : '无法校验') +
              '\n逐段：' + rows +
              '\n语速异常：压缩' + (comp.speech_compressed_count || 0) +
              '镜/拖延' + (comp.speech_dragged_count || 0) + '镜（可放行）' +
              '\n' + (rep2.new_asset_cost_note || '') +
              '\n确认后只替换指定段、旧版备份历史/，其余段逐字不动；' +
              '不触发视频重生、不计费。已生成视频语速不会变，需在⑤确认重生。' });
          if (!ok) return notify('已保留候选，未写回③');
          const out = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/rewrite-apply?ep=${encodeURIComponent(ep)}`,
            { method: 'POST', body: JSON.stringify({ spec: rewriteSpec(),
              candidate_text: r.candidate_text,
              expected_mtime: r.existing_mtime }) });
          notify('已写回重写段 ' + (out.indices || []).join('、') +
            '，总时长 ' + out.total_seconds + 's' +
            (out.backup ? '；旧版已备份 ' + out.backup : '') +
            '。去⑤确认重生这些段（计费由你本人确认）');
          await reload();
        };
        const rewriteBtn = root.querySelector('#pdRewriteSegs');
        if (rewriteBtn) rewriteBtn.onclick = async () => {
          const spec = rewriteSpec();
          if (!spec) return notify('先填段范围，如 37,41-54');
          const isMuse = d.suite === 'muse';
          const ok = await appConfirm({ icon: '✏️', title: '重写指定段',
            okText: isMuse ? '建 Muse 任务（¥0）' : '确认计费生成候选',
            cancelText: '取消',
            rows: [{ label: '段范围', value: spec },
              { label: '模型', value: isMuse ? 'Muse ¥0 队列'
                : (d.llm_model || '付费文本模型') },
              { label: '费用', value: isMuse ? '¥0'
                : '文本 token 计费（输入约¥1/百万、输出约¥4/百万，闲时估算）',
                tone: 'cost' }],
            message: '按②对应场次+台词完整/情绪语速新规则生成候选，' +
              '不直接写回；预览覆盖率/逐段时长/语速后再确认写回。' });
          if (!ok) return;
          rewriteBtn.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/rewrite?ep=${encodeURIComponent(ep)}`,
              { method: 'POST', body: JSON.stringify({ spec,
                confirm: !isMuse }) });
            if (r.status === 'muse_task') {
              notify('已建 Muse 重写任务 ' + r.task_id +
                '，巡检回写候选后点「查看重写候选」');
              rewriteBtn.disabled = false;
            } else await showRewriteCandidate(r);
          } catch (e) { notify('重写候选生成失败：' + e.message); rewriteBtn.disabled = false; }
        };
        const candBtn = root.querySelector('#pdRewriteCandidate');
        if (candBtn) candBtn.onclick = async () => {
          const spec = rewriteSpec();
          if (!spec) return notify('先填段范围，如 37,41-54');
          candBtn.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/rewrite-candidate?ep=${encodeURIComponent(ep)}&spec=${encodeURIComponent(spec)}`);
            await showRewriteCandidate(r);
          } catch (e) { notify('候选查看失败：' + e.message); candBtn.disabled = false; }
        };
        const deleteBtn = root.querySelector('#pdDeleteSegs');
        if (deleteBtn) deleteBtn.onclick = async () => {
          const spec = (root.querySelector('#pdDeleteSpec') || {}).value.trim();
          if (!spec) return notify('先填要删除的段范围，如 19,20');
          deleteBtn.disabled = true;
          try {
            const pv = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/delete-preview?ep=${encodeURIComponent(ep)}`,
              { method: 'POST', body: JSON.stringify({ spec }) });
            const covB = pv.coverage_before || {}, covA = pv.coverage_after || {};
            const mapTxt = Object.entries(pv.declared_mapping || {})
              .slice(0, 6).map(([a, b]) => '段' + a + '→段' + b).join('、');
            const ok = await appConfirm({ icon: '🗑', title: '删除指定段',
              okText: '确认删除并重排', cancelText: '取消',
              message: '删除段：' + (pv.indices || []).join('、') +
                '\n段数：' + pv.before_count + ' → ' + pv.after_count +
                ' 段；总时长：' + pv.before_seconds + 's → ' + pv.after_seconds + 's' +
                '\n台词覆盖：' + (covB.known
                  ? covB.covered_lines + '/' + covB.total_lines + ' → ' +
                    covA.covered_lines + '/' + covA.total_lines + ' 句' +
                    (covA.missing_count > covB.missing_count
                      ? '（⚠ 新缺' + (covA.missing_count - covB.missing_count) + '句）' : '（不新缺台词）')
                  : '②无可提取对白，无法校验') +
                '\n被删段：' + (pv.deleted || []).map(x =>
                  x.label + ' ' + x.duration + 's·台词「' +
                  String(x.dialogue_preview || '').slice(0, 24) + '…」·版本' +
                  x.versions + '个' + (x.selected ? '·选定v' + x.selected : '')).join('；') +
                '\n段号重排：' + (mapTxt || '无后续段移位') +
                (Object.keys(pv.declared_mapping || {}).length > 6 ? ' 等' : '') +
                '；受影响选定版登记随段迁移 ' + (pv.affected_selected || []).length + ' 段' +
                ((pv.blockers || []).length
                  ? '\n⛔ 拦截：' + pv.blockers.join('；') : '') +
                '\n' + (pv.warnings || []).join('\n') +
                '\n确认后备份旧③与旧段版本登记到历史/再执行，不触发任何生成、不计费。' });
            if (!ok) { deleteBtn.disabled = false; return notify('已取消删段，③未改动'); }
            if ((pv.blockers || []).length) {
              deleteBtn.disabled = false;
              return notify('删段被拦截：' + pv.blockers.join('；'));
            }
            const out = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segment-prompts/delete?ep=${encodeURIComponent(ep)}`,
              { method: 'POST', body: JSON.stringify({ spec,
                expected_mtime: pv.existing_mtime }) });
            notify('已删除段 ' + (out.indices || []).join('、') + '：' +
              out.before_count + '→' + out.after_count + ' 段，' +
              out.before_seconds + 's→' + out.after_seconds + 's，段号已重排、版本登记已迁移' +
              (out.backup ? '；旧版已备份 ' + out.backup : '') +
              '。视频文件保留未删，旧成片需在⑤重新拼接');
            await reload();
          } catch (e) { notify('删段失败：' + e.message); deleteBtn.disabled = false; }
        };
        root.querySelector('#pdModel3').onchange = async (ev) => {
          try { await pdSaveSettings({ target_model: ev.target.value });
            if (typeof state !== 'undefined') state.model = ev.target.value;
            if (META) { META.generation_suite = 'api'; META.studio_model = ev.target.value; }
            notify('目标模型已切换，重新生成段提示词'); await reload(); }
          catch (e) { notify('切换失败：' + e.message); }
        };
      }
      const pdBox4 = root.querySelector('#pdAssetsBox');
      if (step === 4 && pdBox4 && !pdBox4.dataset.pdBound) {
        pdBox4.dataset.pdBound = '1';
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`);
        const kindLabel = { character: '人物', scene: '场景首帧', prop: '道具', product: '产品图（原图）', product_use: '产品使用图' };
        const box = root.querySelector('#pdAssetsBox');
        if (!d.assets.length) {
          // 分情形：③已有段但清单为零是清单行格式未识别，不让用户
          // 回③重新生成（会覆盖已有③还花钱）；还没有③才引导生成
          const hasSegs = (d.segment_count || 0) > 0;
          box.innerHTML = (hasSegs
            ? '<div class="hint">③已有 ' + d.segment_count + ' 段，但素材清单未识别：' +
              '④设定图清单来自③每段的上传素材清单行。请回③检查每段是否有' +
              '「上传素材：图 N = 文件名（名字）」清单行（点③「编辑」修正，' +
              '或重新上传带清单行的提示词），不用重新生成③；' +
              '或先打开素材库批量上传自己生成的图片，之后选图替换/引用登记。</div>' +
              '<div class="btn-row"><button class="btn btn-primary btn-sm" id="pdGoStep3">去③检查素材清单</button>'
            : '<div class="hint">还没有素材清单：设定图清单来自③段提示词的上传素材清单。' +
              '先去③生成段提示词，再回本步生成设定图（也可以先去节点工作台独立生成设定图）；' +
              '或先打开素材库批量上传自己生成的图片，之后选图替换/引用登记。</div>' +
              '<div class="btn-row"><button class="btn btn-primary btn-sm" id="pdGoStep3">去③生成段提示词</button>') +
            pdMaterialsBrowserBtn() + '</div>' +
            pdUnreferencedHtml(d);
          const go3 = box.querySelector('#pdGoStep3');
          if (go3) go3.onclick = () => jump('product', 3);
          bindPdMaterialsBrowser(box, reload);
          bindPdUnreferenced(box, d, ep, reload);
          return;
        }
        box.innerHTML =
          (!d.segment_count
            ? '<div class="hint">还没有③段提示词，下方是节点工作台独立生成的设定图；段提示词生成后这里会按素材清单补齐缺图。</div>'
            : '') +
          charTableBanner(d) +
          `<div class="hint"><span data-asset-count>${esc(assetCountText(d))}</span>` +
          ' <button class="btn btn-primary btn-sm pdGenAssetsBtn"' +
          (((d.batch_job && ['queued', 'running'].includes(d.batch_job.status)) || !assetBatchCount(d))
            ? ' disabled title="' + (!assetBatchCount(d)
                ? '没有可生成的缺图：已就绪或已标记不生成/提示词不完整跳过'
                : '批量生成进行中，看下方进度面板，不要重复提交') + '"' : '') +
          '>' + (assetBatchCount(d)
            ? '批量生成缺图（' + assetBatchCount(d) + ' 张）'
            : '批量生成缺图（无缺图）') + '</button>' +
          ' <label class="btn btn-ghost btn-sm" title="多选任意文件名图片，系统按③资产名自动对应命名；映射先确认">批量上传（自动对应）' +
          '<input type="file" multiple accept=".jpg,.jpeg,.png,.webp" style="display:none" id="pdBatchUpload"></label> ' +
          pdAssetsDownloadZipBtn(d, ep) + ' ' + pdMaterialsBrowserBtn() + '</div>' +
          assetProgressHtml(d) +
          '<div data-asset-grid style="display:flex;flex-wrap:wrap;gap:10px;margin-top:10px">' +
          d.assets.map(a => {
            const img = a.exists
              ? `<a href="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(a.path)}&v=${a.mtime || 0}-${a.size || 0}" target="_blank" title="${esc(a.file)}"><img src="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(a.path)}&v=${a.mtime || 0}-${a.size || 0}" style="width:150px;max-width:100%;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:8px;display:block"></a>`
              : missingAssetBox(a);
            return `<div data-asset-card="${esc(a.file)}" data-asset-kind-text="${esc((kindLabel[a.kind] || a.kind) + ' · ' + (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : ''))}" style="width:150px;display:flex;flex-direction:column;gap:4px${a.skip_generate ? ';opacity:.55;filter:grayscale(.6)' : ''}"><div data-asset-thumb>${img}</div>` +
              '<div data-asset-meta class="hint" style="line-height:1.4">' +
              assetCardMeta(a, (kindLabel[a.kind] || a.kind) + ' · ' +
                (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : '')) +
              '</div>' +
              `<div data-asset-status="${esc(a.file)}" style="font-size:12px;line-height:1.5;color:${a.job && a.job.status === 'error' ? '#ff8a8e' : 'var(--txt2)'}">${esc(assetStatusText(a))}</div>` +
              '<div data-asset-actions style="display:flex;flex-wrap:wrap;gap:4px;margin-top:auto">' +
              (a.kind === 'product'
                ? '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" disabled title="产品图用上传原图，不 AI 重画">产品图用原图</button>'
                : `<button class="btn btn-primary btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" data-pd-studio-gen="${esc(a.file)}|${esc(a.kind)}|${esc(a.name)}" data-asset-gen-ready="重新生成" data-asset-gen-missing="生成图片"${assetJobActive(a) ? ' disabled title="本图生成中，不要重复提交以免重复扣费"' : ''}>${assetJobActive(a) ? (a.job.status === 'queued' ? '⏳ 排队中…' : '⏳ 生成中…') : (a.job && a.job.status === 'error' && !assetDownloadFailed(a) ? '重试生成' : (a.exists ? '重新生成' : '生成图片'))}</button>`) +
              pdAssetMoreHtml(a, `<label class="btn btn-ghost btn-sm" title="${esc('上传任意图片，自动按资产名对应：' + a.file)}" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px;text-align:center">` +
              `${a.exists ? '上传替换' : '上传图片'}` +
              `<input type="file" accept=".jpg,.jpeg,.png,.webp" style="display:none" data-pd-studio-upload="${esc(a.file)}|${esc(a.kind)}|${esc(a.name)}|${a.exists ? '1' : ''}"></label>`) + '</div></div>';
          }).join('') + '</div>' +
          '<div class="btn-row"><button class="btn btn-primary btn-sm pdGenAssetsBtn"' +
          (assetBatchCount(d) ? '' : ' disabled title="没有可生成的缺图"') + '>' +
          (assetBatchCount(d) ? '批量生成缺图（' + assetBatchCount(d) + ' 张）'
            : '批量生成缺图（无缺图）') + '</button>' +
          '<span class="hint" style="margin:0">' + (assetBatchCount(d)
            ? '确认模型/总价后后台逐张生成，进度面板看 x/N 与当前张，可取消未开始的；产品图直接复制上传原图'
            : '设定图已处理完（已就绪+不生成），去⑤生成视频。') + '</span></div>' +
          pdUnreferencedHtml(d);
        bindPdRedownload(box, ep, reload); bindPdAssetSkip(box, ep, reload); bindPdAssetDelete(box, ep, reload);
        bindPdLibraryPick(box, ep, reload);
        bindPdMaterialsBrowser(box, reload);
        bindCharTableGen(box, ep, reload); bindCharPrompts(box, ep, async () => { await refreshAssetCards(ep, () => api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`), null); }, d);
        bindAssetPromptCards(box, ep, reload);
        bindPdUnreferenced(box, d, ep, reload);
        box.querySelectorAll('[data-pd-studio-gen]').forEach(btn => btn.onclick = async () => {
          const [file, kind, name] = btn.dataset.pdStudioGen.split('|');
          const a = d.assets.find(x => x.file === file) || {};
          const label0 = btn.textContent;
          const restore = () => { btn.disabled = false; btn.textContent = label0; };
          btn.disabled = true;
          try {
            const channels = pdStudioChannels(d);
            const needsRef = kind === 'product_use' ||
              String(a.prompt_note || '').includes('生成参考');
            const def = pdDefaultChannel(channels, d.paid_allowed, needsRef);
            const subOf = c => `${name}（${file}）· ${pdChannelCostText(c, 1)}` +
              (c.note ? ' · ' + c.note : '') +
              (a.exists ? ' · 覆盖旧图，旧图备份到设定图/历史/' : '') +
              (kind === 'product_use' ? ' · 以商品原图为参考，包装不改' : '') +
              (d.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '') +
              pdStudioSavedNote(channels) +
              (a.prompt_manual_locked ? ' · ✎ 差异框已手动修改锁定' : '') +
              (a.prompt_note ? (a.prompt_incomplete ? ' · ⛔ 提示词不完整：' : ' · ⚠ ') + a.prompt_note : ' · 提示词已按人物表+③段提示词总结，双框：固定框只读，差异框可改');
            const v = await appForm({
              title: (a.exists ? '重新生成设定图' : '生成设定图'), icon: '🖼',
              sub: subOf(def),
              okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
              fields: [
                { key: 'channel', label: '生图模型', type: 'select', value: def.value,
                  options: pdChannelOptions(channels, d.paid_allowed, needsRef),
                  hint: '工作室只保留 Seedream / Muse；火山欠费时可换 Muse ¥0，选择会记住' },
                ...pdDualFields('prompt', a, { instructionKey: 'instruction' }),
              ],
              onOpen: helpers => pdBindChannelForm(helpers, channels, 1, subOf),
            });
            if (!v) { restore(); return; }
            const chan = pdChannelOf(channels, v.channel);
            pdRememberChannel(chan.value);
            const variable = (v.prompt_variable || '').trim();
            let allowIncomplete = false;
            if ((a.prompt_incomplete && variable.length < 4) ||
                /道具图[:：]场景首帧/.test(variable)) {
              if (!(await appConfirm({ icon: '⛔', title: '提示词不完整',
                  msg: '这张图的提示词只剩模板空句、没有主体描述，生成会自由发挥（曾因此连出三张错图）。建议先在提示词里补充地点/陈设/材质再生成。仍要按当前提示词生成吗？',
                  okText: '仍要生成' }))) { restore(); return; }
              allowIncomplete = true;
            }
            btn.textContent = chan.provider === 'muse' ? '建任务中…' : '生成中…';
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets/custom?ep=${ep}`,
              { method: 'POST', body: JSON.stringify({ kind, name, file_id: file,
                  prompt_variable: variable,
                  instruction: (v.instruction || '').trim(),
                  confirm: chan.provider !== 'muse', scene: 'studio',
                  allow_incomplete: allowIncomplete, ...pdChannelBody(chan) }) });
            notify(r.suite === 'muse'
              ? '已提交 Muse 设定图生成，卡片显示排队/等待回写，巡检回写后回④确认登记'
              : '已提交生成 ' + r.file + '（' + (r.model_label || '') + '），卡片显示生成中与已用时，不要重复点');
            await refreshAssetCards(ep, () =>
              api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`), reload);
          } catch (e) {
            notify('生成失败：' + e.message + pdRetrySuffix(e.message) +
              '；可在确认框换 Muse ¥0 或其他生图模型重试');
            restore();
          }
        });
        box.querySelectorAll('[data-pd-studio-upload]').forEach(inp => inp.onchange = async () => {
          const [file, kind, name, exists] = inp.dataset.pdStudioUpload.split('|');
          if (!inp.files[0]) return;
          if (!(await confirmUploadName(inp.files[0].name, file, exists))) {
            inp.value = ''; notify('已取消上传'); return;
          }
          try {
            await pdAssetUpload(inp.files[0], kind, name, file, ep);
            notify('已上传 ' + file + '（旧图备份历史，节点工作台④同源可见）');
            await reload();
          } catch (e) { notify('上传失败：' + e.message); inp.value = ''; }
        });
        const batchInp = box.querySelector('#pdBatchUpload');
        if (batchInp) batchInp.onchange = async () => {
          if (!batchInp.files.length) return;
          notify('批量上传中（自动对应）…');
          const r = await pdAssetUploadBatch([...batchInp.files], d.assets, ep);
          notify(pdBatchResultText(r));
          await reload();
        };
        box.querySelectorAll('.pdGenAssetsBtn').forEach(genBtn => genBtn.onclick = async () => {
          // 生成时校验前置：缺商品图先去①上传（产品图用原图不 AI 重画），
          // 不先建一批其他设定图任务再报错
          const needProduct = d.missing.some(a => a.kind === 'product');
          const hasUpload = ((window.__REAL__ && window.__REAL__.assets) || [])
            .some(a => a.category === '商品图');
          if (needProduct && !hasUpload) {
            return showPrereqDialog({ studio: 'product', step: 1, stepLabel: '①剧本来源',
              msg: '还缺商品图：产品图必须用上传原图不 AI 重画。先去①剧本来源上传商品图，再回④生成设定图。' });
          }
          const incomplete = d.missing.filter(a => a.prompt_incomplete);
          const billable = d.missing.filter(a => a.kind !== 'product' && !a.prompt_incomplete);
          const channels = pdStudioChannels(d);
          const needsRef = billable.some(a => a.kind === 'product_use' ||
            String(a.prompt_note || '').includes('生成参考'));
          const def = pdDefaultChannel(channels, d.paid_allowed, needsRef);
          const subOf = c => `生成全部缺图 ${d.missing.length} 张（其中计费 ${billable.length} 张）· ` +
            pdChannelCostText(c, billable.length) + (c.note ? ' · ' + c.note : '') +
            (incomplete.length ? ` · ⛔ 提示词不完整 ${incomplete.length} 张将跳过不计费（${incomplete.map(a => a.file).join('、')}），补充描述后单张生成` : '') +
            pdStudioSavedNote(channels) +
            ((d.character_prompts || {}).status !== 'fresh' && billable.some(a => a.kind === 'character' && !a.prompt_manual_locked)
              ? ' · 含自动生成差异化提示词' + (c.provider === 'muse' ? '（Muse ¥0）' : '文本费约几分钱，缓存后不再收') : '') +
            ' · 每张提示词双框：固定框折叠只读，差异框可改（改后锁定）' +
            (d.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '');
          const v = await appForm({
            title: '生成全部缺图', icon: '🖼', sub: subOf(def),
            okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
            fields: [{ key: 'channel', label: '生图模型（整批统一）', type: 'select',
              value: def.value,
              options: pdChannelOptions(channels, d.paid_allowed, needsRef),
              hint: '工作室只保留 Seedream / Muse；火山欠费时可换 Muse ¥0，选择会记住' },
              ...billable.flatMap((a, i) => pdDualFields(
                'prompt_' + i, a, { collapseFixed: true, fileLabel: true }))],
            onOpen: helpers => pdBindChannelForm(helpers, channels, billable.length, subOf),
          });
          if (!v) return;
          const chan = pdChannelOf(channels, v.channel);
          pdRememberChannel(chan.value);
          genBtn.disabled = true;
          try {
            const promptVariableOverrides = {};
            billable.forEach((a, i) => {
              const t = String(v['prompt_' + i + '_variable'] || '').trim();
              if (t !== String(a.prompt_variable || '').trim()) {
                promptVariableOverrides[a.file] = t;
              }
            });
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets/generate?ep=${ep}`,
              { method: 'POST', body: JSON.stringify({ confirm: chan.provider !== 'muse',
                  scene: 'studio',
                  prompt_variable_overrides: promptVariableOverrides,
                  ...pdChannelBody(chan) }) });
            notify('批量生成已提交（共 ' + r.total + ' 张 · ' +
              (r.model_label || '') + '），看④顶部进度面板 x/N 与当前张，可取消未开始的');
            await refreshAssetCards(ep, () =>
              api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`), reload);
          } catch (e) {
            notify('生成失败：' + e.message + pdRetrySuffix(e.message) +
              '；可在确认框换 Muse ¥0 或其他生图模型重试');
            genBtn.disabled = false;
          }
        });
        bindAssetCancel(box, ep, reload, () =>
          api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`));
        assetPollIfRunning(d, reload, () =>
          api(`/api/projects/${encodeURIComponent(PID)}/product-drama/assets?ep=${ep}`), ep);
      }
      
      const pdBox5 = root.querySelector('#pdSegmentsBox');
      if (step === 5 && pdBox5 && !pdBox5.dataset.pdBound) {
        pdBox5.dataset.pdBound = '1';
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segments?ep=${ep}`);
        const box = root.querySelector('#pdSegmentsBox');
        // ③变更后对不上段：已生成视频保留显示+手动处理提醒，不消失。
        // 网格样式原本只随 segToolbarHtml 注入，③为0段时工具条不渲染，
        // 保留卡片会无样式通栏大图；渲染保留段前必须先注入样式。
        ensureSegGridStyle();
        const orphanHtml = (d.orphan_segments || []).length
          ? '<div class="hint" style="color:#ffb86b;border:1px solid #ffb86b;border-radius:8px;padding:10px 12px;margin:8px 0">⚠ ' +
            esc(d.orphan_warning || '③已变更，部分已生成视频与现行③对不上，已保留显示') +
            ' <button class="btn btn-ghost btn-sm" id="pdOrphanGo3">去③检查</button></div>' +
            '<div class="seg-grid">' + d.orphan_segments.map(s => {
              const sel = s.versions.find(v => v.version === s.selected) || s.versions[s.versions.length - 1];
              const video = sel ? `<video controls preload="metadata" src="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(sel.path)}"></video>` : '';
              const dl = sel ? `<a class="btn btn-ghost btn-sm seg-dl-btn" href="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(sel.path)}&download=1&dl_name=${encodeURIComponent(sel.download_name || '')}" download>下载</a>` : '';
              return `<div class="seg-card" data-seg-card data-seg-index="${s.index}" data-seg-orphan="1" style="outline:1px dashed #ffb86b">` +
                `<div class="seg-title"><b>段${s.index}｜${esc(s.title || '已生成视频')}</b><span class="seg-meta">${s.duration ? s.duration + 's' : ''}</span></div>` +
                `<div style="color:#ffb86b;font-size:12px">⚠ 与现行③对不上，已保留显示；核对③后手动处理</div>` +
                video +
                `<div class="seg-actions"><div class="seg-act-row seg-act-main"><button class="btn btn-ghost btn-sm" disabled title="与现行③对不上，禁用重新生成，避免按错误提示词扣费">重新生成已禁用</button>${dl}</div>` +
                `<div class="seg-act-row seg-act-sub"><span class="seg-ver-chips">${segChipsHtml(s, false, ep)}</span></div></div></div>`;
            }).join('') + '</div>'
          : '';
        const bindOrphan = () => {
          const b = box.querySelector('#pdOrphanGo3');
          if (b) b.onclick = () => jump('product', 3);
        };
        if (!d.segments.length && orphanHtml) {
          box.innerHTML = orphanHtml;
          box._segments = [];
          box._orphanSegments = d.orphan_segments || [];
          box._segEp = ep;
          box._segNode = false;
          bindOrphan();
          bindSegToolbar(box);
          return;
        }
        if (!d.segments.length) {
          box.innerHTML = '<div class="hint">还没有段：段卡片来自③段提示词，生成视频还需要④设定图。' +
            '先去③生成段提示词，再去④补齐设定图，回来逐段生成。</div>' +
            '<div class="btn-row"><button class="btn btn-primary btn-sm" id="pdGoStep3">去③生成段提示词</button>' +
            '<button class="btn btn-ghost btn-sm" id="pdGoStep4">去④设定图</button></div>';
          const go3 = box.querySelector('#pdGoStep3');
          if (go3) go3.onclick = () => jump('product', 3);
          const go4 = box.querySelector('#pdGoStep4');
          if (go4) go4.onclick = () => jump('product', 4);
          return;
        }
        const isMuse = META.generation_suite === 'muse';
        box.innerHTML =
          `<div class="hint">${isMuse ? 'Muse 半自动 ¥0（目标模型 ' + esc(d.model_label) + ' 仅作段提示词规格）' : '模型 ' + esc(d.model_label)} · ${d.resolution} · 共 ${d.segments.length} 段 / ${d.total_seconds}s · ` +
          (isMuse ? '建任务巡检生成，不计费' : `可生成段预览总价 ¥${d.preview_total_cost}${d.price_estimated ? '（估算）' : ''}`) +
          '<span data-seg-batch>' + esc(segBatchText(d)) + '</span>' +
          (d.errors && d.errors.length ? `<br><span style="color:#ff8a8e">格式问题（来源③视频提示词.md，共 ${d.segments.length} 段/${d.total_seconds}s，与③横幅同源）：${esc(d.errors.slice(0, 5).join('；'))}</span> <button class="btn btn-ghost btn-sm" id="pdRepairFormat5">一键修复格式（去重/摘未引用/重排）</button>` : '') + '</div>' +
          segToolbarHtml(d.segments,
            '<span style="flex-basis:100%;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
            '<label style="font-size:13px">分辨率 <select class="select" id="pdResolution" ' +
            (isMuse ? 'disabled title="Muse ¥0 固定档位，不可选分辨率；切付费模型后可选"' : 'title="切换分辨率，段价与总价实时联动"') +
            '>' + pdResolutionOptions(d) + '</select></label>' +
            (isMuse ? '<span class="hint">Muse ¥0 固定档位</span>' : '') +
            '<button class="btn btn-primary btn-sm" id="pdGenAll"' +
            (((d.running_segments || []).length || (d.unknown_segments || []).length) ? ' disabled title="已有段在生成中，不要重复提交"' : '') +
            '>' + ((d.running_segments || []).length ? '⏳ 生成中…' : '一键生成全部') +
            (isMuse ? '（建 Muse 任务）' : `（预览 ¥${d.preview_total_cost}）`) + '</button>' +
            ((d.batch_job && ['queued', 'running'].includes(d.batch_job.status))
              ? '<button class="btn btn-ghost btn-sm" id="pdCancelBatch"' +
                (d.batch_job.cancel_requested ? ' disabled title="取消中：当前段轮询到终态后批次停止"' : '') +
                '>' + (d.batch_job.cancel_requested ? '取消中…当前段完成后停' : '取消批次') + '</button>' : '') +
            '<button class="btn btn-ghost btn-sm" id="pdSplice">拼接成片</button>' +
            '<button class="btn btn-ghost btn-sm" id="pdDownloadZip" ' +
            'title="打包下载全部已选定版段视频，文件名按段序补零命名，方便剪辑">⬇ 批量下载选定版</button>' +
            (d.splice ? `<a class="btn btn-ghost btn-sm" href="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(d.splice.path)}&download=1&dl_name=${encodeURIComponent(d.splice.download_name)}" download>⬇ 下载成片</a>` : '') +
            '<input class="input" id="pdSegInstruction" placeholder="统一修改意见（可选，应用于生成）" style="flex:1;min-width:180px"></span>') +
          '<div class="seg-grid">' + d.segments.map(s => {
            const thumbs = s.uploads.map(u => u.exists
              ? `<a href="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(u.path)}" target="_blank" title="图${u.n} ${esc(u.name)}"><img src="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(u.path)}" style="width:54px;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:6px;display:block"></a>`
              : missingThumbBox(u)).join('');
            const vers = segChipsHtml(s, false, ep);
            const sel = s.versions.find(v => v.version === s.selected);
            const video = sel
              ? `<video controls preload="metadata" src="/api/projects/${encodeURIComponent(PID)}/nodes/asset/file?path=${encodeURIComponent(sel.path)}"></video>` : '';
            const dl = sel
              ? `<a class="btn btn-ghost btn-sm seg-dl-btn" href="${segDlHref(sel, s, ep)}" download title="下载选定版 v${sel.version}">下载</a>` : '';
            const sub = vers + segRecoverHtml(s, 'pdRecoverSeg', 'data-seg="' + s.index + '"') +
              segResolveHtml(s, 'pdResolveUnknown', 'data-seg="' + s.index + '"');
            return `<div class="seg-card" data-seg-card data-seg-index="${s.index}" data-seg-tags="${segTags(s)}">` +
              `<div class="seg-title"><b title="${esc(s.label || ('段' + s.index))}｜${esc(s.title)}">${esc(s.label || ('段' + s.index))}｜${esc(s.title)}</b>` +
              `<span class="seg-meta">${segDurationText(s)}</span></div>` +
              `<div style="display:flex;gap:5px;flex-wrap:wrap">${thumbs}</div>` +
              `<div data-seg-status="${s.index}" style="color:var(--txt2);font-size:12px">${esc(segStatusText(s))}</div>` +
              segMissingHtml(s, '<button class="btn btn-ghost btn-sm pdGoStep4Card">去④补齐</button>') +
              `<details><summary class="hint" style="cursor:pointer">提示词${(s.prompt_history || []).length ? ' · 历史 ' + s.prompt_history.length + ' 版' : ''}</summary><pre style="white-space:pre-wrap;font-size:12px;max-height:180px;overflow:auto">${esc(s.prompt)}</pre>` +
              ((s.prompt_history || []).length
                ? `<div class="hint">提示词历史：${s.prompt_history.map(h => esc(h.created_at) + (h.instruction ? ' 修改意见「' + esc(h.instruction.slice(0, 40)) + '」' : '')).join('；')}</div>` : '') +
              '</details>' +
              `${video}<div class="seg-actions"><div class="seg-act-row seg-act-main"><button class="btn btn-primary btn-sm seg-gen-btn pdGenSeg" data-seg="${s.index}"${segJobActive(s) ? ' disabled title="本段生成中，不要重复提交以免重复扣费"' : ''}>${segJobUnknown(s) ? '⚠ 状态不明' : (segJobActive(s) ? '⏳ 生成中…' : (s.versions.length ? '重新生成本段' : '生成本段'))}</button>${dl}</div><div class="seg-act-row seg-act-sub"${sub ? '' : ' style="display:none"'}><span class="seg-ver-chips">${vers}</span>${segRecoverHtml(s, 'pdRecoverSeg', 'data-seg="' + s.index + '"')}${segResolveHtml(s, 'pdResolveUnknown', 'data-seg="' + s.index + '"')}</div></div></div>`;
          }).join('') + '</div>' + orphanHtml;
        bindOrphan();
        const instruction = () => (box.querySelector('#pdSegInstruction') || {}).value || '';
        const pdResEl = box.querySelector('#pdResolution');
        if (pdResEl) pdResEl.onchange = async () => {
          pdResEl.disabled = true;
          try {
            await pdSaveSettings({ resolution: pdResEl.value });
            notify('分辨率已切换 ' + pdResEl.value + '，段价与总价已更新');
            await reload();
          } catch (e) { notify('切换分辨率失败：' + e.message); pdResEl.disabled = false; }
        };
        box._segments = d.segments;
        box._orphanSegments = d.orphan_segments || [];
        box._segEp = ep;
        box._segNode = false;
        box._segRefresh = () => reload();
        bindSegToolbar(box);
        segPollIfRunning(d, () => reload(),
          () => api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segments?ep=${ep}`),
          box, ep);
        const pdDlZip = box.querySelector('#pdDownloadZip');
        if (pdDlZip) pdDlZip.onclick = () => downloadSelectedSegs(d.segments, ep);
        box.querySelectorAll('.pdGoStep4Card').forEach(b => b.onclick = () => jump('product', 4));
        box.querySelectorAll('.pdGenSeg').forEach(b => {
          b.onclick = async () => {
            const idx = Number(b.dataset.seg);
            const seg = d.segments.find(x => x.index === idx);
            if (seg && seg.duration_out_of_range) {
              return showPrereqDialog({ studio: 'product', step: 3, stepLabel: '③段提示词',
                msg: (seg.duration_range_reason || `段${idx} 段时长不在单段5–28s范围`) +
                  '。提交已拦截不扣费，回③点「拆分超限段/重排段号」预览确认后再生成。' });
            }
            if (seg && seg.ref_over_limit) {
              return showPrereqDialog({ studio: 'product', step: 3, stepLabel: '③段提示词',
                msg: `段${idx} 参考素材超限（图片≤10/视频≤5/音频≤5），提交会被拦截不扣费。回③拆段或减挂（优先主出镜人物+场景+产品，反应/小道具先取舍）后再生成。` });
            }
            if (seg && seg.missing.length) {
              return showPrereqDialog({ studio: 'product', step: 4, stepLabel: '④设定图',
                msg: `段${idx} 还缺设定图：${seg.missing.join('、')}。先去④设定图补齐，再回来生成本段。` });
            }
            const mountWarn = seg && (seg.mount_missing || []).length
              ? ' · 出镜漏挂：' + seg.mount_missing.map(x => x.name + (x.look || '')).join('、') +
                '（不阻断，脸可能不一致）' : '';
            const form = await segRegenForm(seg, { isMuse, ep,
              modelLabel: d.model_label, resolution: d.resolution,
              instruction: instruction(), extraWarn: mountWarn });
            if (!form) return;
            b.disabled = true;
            try {
              const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segments/${idx}/generate?ep=${ep}`,
                { method: 'POST', body: JSON.stringify({ confirm: !isMuse, resolution: d.resolution,
                  instruction: form.instruction, prompt_override: form.prompt }) });
              notify(isMuse ? `段${idx} 已建 Muse 任务，巡检生成回写后确认选版` : `段${idx} 已提交生成（job ${r.id}），段卡会显示生成中并自动更新，不要重复点`);
              if (seg) seg.job = { ...(seg.job || {}), model: d.model_label, resolution: d.resolution };
              segMarkRunning(box, seg);
            } catch (e) { notify('生成失败：' + e.message); b.disabled = false; }
          };
        });
        // 选版/恢复下载/解除拦截由 bindSegToolbar 委托增量处理，不整页刷新
        const pdCancelBtn = box.querySelector('#pdCancelBatch');
        if (pdCancelBtn) pdCancelBtn.onclick = async () => {
          if (!(await appConfirm({ icon: '⏹', title: '取消一键生成批次', okText: '取消批次',
            message: '排队未提交的段立刻取消、不再提交、不扣费；正在生成的当前段已扣费不强杀，轮询到终态下载登记或标状态不明后批次停止。取消后可一键续跑剩余段。' }))) return;
          pdCancelBtn.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segments/generate-all/cancel?ep=${ep}`,
              { method: 'POST', body: '{}' });
            notify('批次取消中：排队段 ' + (r.cancelled_segments || []).join('、') + ' 已取消未计费，当前段完成后停止');
            await reload();
          } catch (e) { notify('取消失败：' + e.message); pdCancelBtn.disabled = false; }
        };
        const repair5Btn = box.querySelector('#pdRepairFormat5');
        if (repair5Btn) repair5Btn.onclick = async () => {
          repair5Btn.disabled = true;
          try {
            const r = await pdRepairSegmentFormat(ep);
            if (!r) { repair5Btn.disabled = false; return; }
            notify('已修复段格式：' + r.before_count + '→' + r.after_count +
              ' 段，总时长 ' + r.before_seconds + 's→' + r.after_seconds +
              's（备份 ' + (r.backup || '历史/') + '），正在刷新⑤');
            delete pdBox5.dataset.pdBound;
            const ab = root.querySelector('#pdAssetsBox');
            if (ab) delete ab.dataset.pdBound;
            await reload();
          } catch (e) { notify('修复段格式失败：' + e.message); repair5Btn.disabled = false; }
        };
        box.querySelector('#pdGenAll').onclick = async (ev) => {
          const runnable = d.segments.filter(s => !s.missing.length && !s.ref_over_limit && !s.duplicate_body && !s.duplicate_dialogue && !s.duration_out_of_range && !(s.duration_mismatch && s.duration_mismatch.blocking));
          const oorSegs = d.segments.filter(s => s.duration_out_of_range);
          const overSegs = d.segments.filter(s => s.ref_over_limit);
          const mmSegs = d.segments.filter(s => s.duration_mismatch && s.duration_mismatch.blocking);
          const mountSegs = d.segments.filter(s => (s.mount_missing || []).length);
          if (!runnable.length) {
            if (oorSegs.length && !d.segments.some(s => s.missing.length))
              return showPrereqDialog({ studio: 'product', step: 3, stepLabel: '③段提示词',
                msg: oorSegs.map(s => s.duration_range_reason ||
                  ('段' + s.index + ' 段时长不在单段5–28s范围')).join('；') +
                  '。先回③点「拆分超限段/重排段号」，再回来一键生成。' });
            if (mmSegs.length && !d.segments.some(s => s.missing.length))
              return showPrereqDialog({ studio: 'product', step: 3, stepLabel: '③段提示词',
                msg: mmSegs.map(s => s.duration_mismatch.message).join('；') +
                  '。先回③一键同步段头，再回来一键生成。' });
            const missNames = [...new Set(d.segments.flatMap(s => s.missing))];
            return showPrereqDialog({ studio: 'product', step: 4, stepLabel: '④设定图',
              msg: '所有段都缺设定图（' + listSummaryText(missNames, '张') + '）：先去④设定图补齐，再回来一键生成。' });
          }
          const skippedN = d.segments.length - runnable.length;
          const comp5 = d.completeness || {};
          const dupSegs = d.segments.filter(s => s.duplicate_body || s.duplicate_dialogue);
          const speechSegs = d.segments.filter(s =>
            (s.speech_issues || []).some(x => x.kind === 'compressed'));
          const batchWarn = (dupSegs.length
              ? '\n⛔ 正文/台词完全重复段 ' + dupSegs.map(s => s.index).join('、') +
                ' 将被拦截不扣费（疑似复制凑时长），回③删段或重写指定段' : '') +
            ((comp5.dialogue_coverage || {}).missing_count
              ? '\n⛔ 台词未全覆盖：缺' +
                comp5.dialogue_coverage.missing_count +
                '句，生成前建议回③续写补台词/重写指定段' : '') +
            (speechSegs.length
              ? '\n⚠ 语速过快段 ' + speechSegs.map(s => s.index).join('、') +
                '（台词疑似压缩），可放行生成或先回③拉长段时长' : '') +
            (overSegs.length
              ? '\n⛔ 超限段 ' + overSegs.map(s => s.index).join('、') +
                ' 参考素材超图片≤10/视频≤5/音频≤5，将拦截跳过不扣费，回③拆段或减挂' : '') +
            (oorSegs.length
              ? '\n⛔ 单段时长超限段 ' + oorSegs.map(s =>
                  (s.label || ('段' + s.index)) + ' ' + s.duration + 's').join('、') +
                ' 不在5–28s，将拦截跳过不提交不扣费，回③点「拆分超限段/重排段号」后再生成这些段' : '') +
            (mmSegs.length
              ? '\n⛔ 段头/分镜时长不一致段 ' + mmSegs.map(s =>
                  (s.label || ('段' + s.index)) + ' 段头' +
                  s.duration_mismatch.header_seconds + 's/分镜' +
                  s.duration_mismatch.shot_seconds + 's').join('、') +
                ' 将拦截跳过不提交不扣费，回③一键同步段头后再生成这些段' : '') +
            (mountSegs.length
              ? '\n⚠ ' + mountSegs.length + ' 段出镜漏挂（不阻断生成，脸可能不一致；可先回③一键补挂）' : '');
          if (!isMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
            rows: [{ label: '范围', value: 'API 套一键生成全部可生成段' +
                (skippedN ? '（' + skippedN + ' 段缺图/超限/段时长超限/时长不一致将跳过不扣费）' : '') },
              { label: '模型', value: d.model_label + ' · ' + d.resolution },
              { label: '预览总价', value: '¥' + d.preview_total_cost, tone: 'cost' }],
            message: batchWarn.trim() }))) return;
          if (isMuse && batchWarn && !(await appConfirm({ icon: '⚠', title: '漏挂/超限提示',
            okText: '照常建任务', cancelText: '先处理',
            message: batchWarn.trim() }))) return;
          ev.target.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/segments/generate-all?ep=${ep}`,
              { method: 'POST', body: JSON.stringify({ confirm: !isMuse, resolution: d.resolution, instruction: instruction() }) });
            notify(isMuse ? `已建 ${r.created.length} 个 Muse 段任务（巡检≤6段/批）` : `批量已提交（job ${r.id}，共 ${r.total} 段），段卡显示排队/生成中并自动更新`);
            await reload();
          } catch (e) { notify('一键生成失败：' + e.message); ev.target.disabled = false; }
        };
        box.querySelector('#pdSplice').onclick = async (ev) => {
          if ((d.orphan_segments || []).length &&
              !(await appConfirm({ icon: '⚠', title: '拼接不包含对不上段', okText: '照常拼接',
                message: '段' + d.orphan_segments.map(s => s.index).join('、') +
                  ' 已生成视频与现行③对不上，拼接只拼现行③段，不包含它们。先核对③再拼接，或确认照常拼接。' }))) return;
          const noSel = d.segments.filter(s => !s.versions.some(v => v.version === s.selected));
          if (noSel.length) {
            return showPrereqDialog({ studio: 'product', step: 5, stepLabel: '⑤视频生成',
              msg: '还不能拼接：' + segRefText(noSel.map(s => s.index)).replace('引用', '') +
                '还没有选定版视频。先在本步生成这些段并选定版本，再拼接成片。' });
          }
          ev.target.disabled = true;
          try {
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/splice?ep=${ep}`,
              { method: 'POST', body: '{}' });
            notify(`成片已拼接：${r.path}（${r.segments} 段）`);
            await reload();
          } catch (e) { notify('拼接失败：' + e.message); ev.target.disabled = false; }
        };
      }
    } catch (e) {
      console.error('[product-drama]', e);
      ['#pdSettings1', '#pdProductForm', '#pdModelBox', '#pdAssetsBox', '#pdSegmentsBox']
        .forEach(sel => { const b = root.querySelector(sel);
          if (b && /加载/.test(b.textContent)) pdLoadError(root, b, e); });
      const rb = root.querySelector('#pdRefBox');
      if (rb && /加载解析状态/.test(rb.textContent)) pdLoadError(root, rb, e);
    }
  }

  function bindProductStep1(root) {
    const curStep = (typeof state !== 'undefined' && state.step) ? (state.step.product || 1) : 1;
    if (curStep !== 1) return;

    // 商品图上传按钮（独立于原型，自己插一个）
    let drop = root.querySelector('.product-upload');
    if (!drop) {
      drop = document.createElement('div');
      drop.className = 'product-upload';
      drop.style.cssText = 'border:2px dashed rgba(255,170,80,.4);border-radius:8px;padding:18px;margin:10px 0;cursor:pointer;text-align:center;color:#ffa850';
      drop.innerHTML = '📷 点击上传商品图（jpg/png/webp，可多选）<div class="muted" style="margin-top:6px">建议上传：正面图 + 侧面/细节图 + 使用场景图</div>';
      // 找到 root 里第一个 .ws-main 或直接 prepend 到 root
      const target = root.querySelector('.ws-main') || root;
      target.prepend(drop);
    }
    if (!drop.dataset.wired) {
      drop.dataset.wired = '1';
      drop.onclick = () => {
        const inp = document.createElement('input');
        inp.type = 'file'; inp.accept = 'image/*'; inp.multiple = true;
        inp.onchange = async () => {
          if (!inp.files.length) return;
          const fd = new FormData();
          for (const f of inp.files) fd.append('files', f);
          try {
            const r = await api(
              `/api/projects/${encodeURIComponent(PID)}/assets?category=%E5%95%86%E5%93%81%E5%9B%BE`,
              { method: 'POST', body: fd, headers: {} }
            );
            notify(`已上传 ${r.length} 张商品图`);
            await reload();
            // 清 fetched flag → 让 enhance 重新渲染 gallery
            const g = root.querySelector('.product-gallery');
            if (g) delete g.dataset.fetched;
            bindProductStep1(root);
          } catch (e) { notify('上传失败：' + e.message); }
        };
        inp.click();
      };
    }

    // 显示已有商品图缩略图（只拉一次，后续 reload() 才刷新）
    let gallery = root.querySelector('.product-gallery');
    if (!gallery) {
      gallery = document.createElement('div');
      gallery.className = 'product-gallery';
      gallery.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin:10px 0';
      drop.after(gallery);
    }
    if (gallery.dataset.fetched) return;  // 已经拉过了，别重复触发 DOM 变化
    gallery.dataset.fetched = '1';

    // 优先用 window.__REAL__.assets（reload() 拉的），兜底才 api 单拉
    let list = (window.__REAL__ && window.__REAL__.assets)
      ? window.__REAL__.assets.filter(a => a.category === '商品图') : [];
    if (list.length === 0) {
      api(`/api/projects/${encodeURIComponent(PID)}/assets?category=%E5%95%86%E5%93%81%E5%9B%BE`).then(l => {
        list = l || [];
        gallery.innerHTML = '';
        _renderProductGallery(gallery, list);
      }).catch(() => {});
      return;
    }
    gallery.innerHTML = '';
    _renderProductGallery(gallery, list);
  }

  function _renderProductGallery(gallery, list) {
    if (!list.length) {
      gallery.innerHTML = '<div class="muted" style="font-size:12px">还没上传商品图（点上面的虚线框上传）</div>';
      return;
    }
    list.forEach(a => {
      const img = document.createElement('img');
      img.src = a.url || `/api/projects/${encodeURIComponent(PID)}/assets/${encodeURIComponent(a.name)}?category=%E5%95%86%E5%93%81%E5%9B%BE`;
      img.style.cssText = 'width:80px;height:80px;object-fit:contain;border-radius:6px;border:1px solid rgba(255,255,255,.1)';
      gallery.appendChild(img);
    });
  }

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

  /* ---------------- 三 tab 初始化：动态插 DOM（不改原型 HTML） ---------------- */
  // 原型只有 minsu + manju；商品短剧 product 在 adapter.js 里动态插 nav-item + page DOM
  (function injectProductTab() {
    // 0. 项目列表 nav-item 插在「创作」后面 + page-projects 插在 page-home 后面
    const homeNav = document.querySelector('.nav-item[data-nav="home"]');
    if (homeNav && !document.querySelector('.nav-item[data-nav="projects"]')) {
      const el = document.createElement('div');
      el.className = 'nav-item';
      el.setAttribute('data-nav', 'projects');
      el.innerHTML = `<span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h3l2 2h6A2.5 2.5 0 0 1 20 9.5v7A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5z"/></svg></span><span class="lbl">项目列表</span>`;
      homeNav.parentNode.insertBefore(el, homeNav.nextSibling);
      el.addEventListener('click', () => showPage('projects'));
    }
    const homePage = document.getElementById('page-home');
    if (homePage && !document.getElementById('page-projects')) {
      const sec = document.createElement('section');
      sec.className = 'page';
      sec.id = 'page-projects';
      sec.innerHTML = '<div id="projectsBody"></div>';
      homePage.parentNode.insertBefore(sec, homePage.nextSibling);
    }
    // 1. nav-item 插在漫剧工作室后面
    const manjuNav = document.querySelector('.nav-item[data-nav="manju"]');
    if (manjuNav && !document.querySelector('.nav-item[data-nav="product"]')) {
      const el = document.createElement('div');
      el.className = 'nav-item';
      el.setAttribute('data-nav', 'product');
      el.innerHTML = `<span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M6 2h12l1 4H5z"/><path d="M5 6l1.2 14.4a2 2 0 0 0 2 1.6h7.6a2 2 0 0 0 2-1.6L19 6"/><path d="M9 10.5l1.8 1.8 3.2-3.2"/></svg></span><span class="lbl">商品短剧工作室</span><span class="badge new">New</span><a class="nav-open" href="/short" target="_blank" rel="noopener" title="单独打开商品短剧工作室（新标签页）" onclick="event.stopPropagation()">↗</a>`;
      manjuNav.parentNode.insertBefore(el, manjuNav.nextSibling);
      // 关键：原型的 $$('[data-nav]').forEach 绑定已跑完，新 nav-item 手动绑
      el.addEventListener('click', () => showPage('product'));
    }
    // 节点/Muse 若已先插入，移到商品短剧下面，保证左导航顺序稳定
    const _prodNav = document.querySelector('.nav-item[data-nav="product"]');
    if (_prodNav) {
      let _anchor = _prodNav;
      ['nodes', 'muse-auto'].forEach(nav => {
        const item = document.querySelector('.nav-item[data-nav="' + nav + '"]');
        if (item) { _anchor.after(item); _anchor = item; }
      });
    }
    // 2. page-product section 插在 page-manju 后面
    const manjuPage = document.getElementById('page-manju');
    if (manjuPage && !document.getElementById('page-product')) {
      const sec = document.createElement('section');
      sec.className = 'page';
      sec.id = 'page-product';
      sec.innerHTML = '<div id="productBody"></div>';
      manjuPage.parentNode.insertBefore(sec, manjuPage.nextSibling);
    }
    // 3. 原型全局函数猴子补丁（不改 index.html 源码，运行时覆盖 window.showPage / render / paintStudio）
    window.P_STEPS = ['商品图+卖点', '分析分集', '剧本', '视觉设定', '分镜', '提示词', '生产剪辑'];

    // --- patch showPage：titles + meta + 工作室 tab 项目选择（每次都弹） ---
    const _origShowPage = window.showPage;
    const STUDIO_PAGES = { minsu: '民宿工作室', manju: '漫剧工作室', product: '商品短剧工作室' };
    if (_origShowPage && !window.__productPatched) {
      // 三 tab 各自独立记忆选过的项目
      state.projects = state.projects || { minsu: null, manju: null, product: null };

      window.showPage = function (id, _opts) {
        // 单独入口路由守卫（/short商品短剧、/minsu民宿）：只允许项目列表与本工作室，其余入口一律回项目列表
        if (VIDEO_MODE) { videoLanding(); return; }
        if (STUDIO_MODE && id !== 'projects' && id !== STUDIO_MODE) id = 'projects';
        const _skipPick = !!(_opts && _opts._skipPick);
        // 拦截工作室 tab — 只接受「确实属于该工作室」的项目；跨工作室不串
        if (STUDIO_PAGES[id]) {
          const skipPick = _opts && _opts._skipPick;
          const forcePick = _opts && _opts.forcePick;
          const rememberedPid = state.projects[id] || null;
          const urlObj = new URLSearchParams(location.search);
          const urlPid = urlObj.get('pid') || urlObj.get('p') || null;
          const urlStudio = urlObj.get('studio') || null;
          // 项目真实归属（同步，查 /api/projects 缓存）
          const studioOfPid = pid => {
            if (!pid) return null;
            const it = _PROJECTS_CACHE.find(x => x.id === pid);
            return it ? studioOfForm(it.form) : null;   // null = 缓存里没有该项目
          };
          const urlPidOk = urlPid && (urlStudio ? urlStudio === id : studioOfPid(urlPid) === id);
          const rememberedOk = rememberedPid && (!studioOfPid(rememberedPid) || studioOfPid(rememberedPid) === id);

          if (skipPick) {
            // 选完项目后自动进 — 跳过拦截，直接走后面
          } else if (forcePick) {
            // 显式换项目按钮 — 弹选择器
            _openProjectPicker(id, rememberedOk ? rememberedPid : null); return;
          } else if (urlPidOk && PID && urlPid !== PID) {
            // URL 项目与当前项目不同 = 切项目：未保存改动先三选，取消则留在原项目
            (async () => {
              if (!(await _confirmLeavePdDocEdit(urlPid))) return;
              if (!(await _confirmLeaveNodeText(urlPid))) return;
              state.projects[id] = urlPid;
              PID = urlPid; window.__REAL__ = { pid: null };
              await reload(); showPage(id, { _skipPick: true });
            })();
            return;
          } else if (urlPidOk) {
            // URL 里的项目确实属于本工作室（从项目列表入口 / 带 studio 参数进来）→ 直接进
            state.projects[id] = urlPid;
          } else if (rememberedOk && rememberedPid) {
            // 本工作室上次用的项目仍属于本工作室 — 直接用，不弹选择器；
            // 与当前项目不同时同样先过未保存守卫，取消切换留在原项目
            (async () => {
              if (!(await _confirmLeavePdDocEdit(rememberedPid))) return;
              if (!(await _confirmLeaveNodeText(rememberedPid))) return;
              PID = rememberedPid; window.__REAL__ = { pid: null };
              const qs = new URLSearchParams(location.search); qs.set('pid', rememberedPid); qs.set('studio', id);
              history.replaceState(null, '', location.pathname + '?' + qs.toString());
              await reload(); showPage(id, { _skipPick: true });
            })();
            return;
          } else {
            // 当前项目不属于本工作室（或没有记忆）→ 弹选择器，清掉跨工作室的记忆
            if (rememberedPid && !rememberedOk) state.projects[id] = null;
            _openProjectPicker(id, null); return;
          }
        }
        // home/canvas/assets/history/projects — 正常走
        const titles = { home: '', projects: '项目列表', minsu: '民宿工作室', manju: '漫剧工作室', product: '商品短剧工作室',
                         canvas: '画布', assets: '我的创作', history: '历史' };
        const meta = {
          home: ['创作', '—'],
          projects: ['项目列表', '选择一个项目进入工作室'],
          minsu: ['民宿工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds || 22) + 's' : '—')],
          manju: ['漫剧工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds || 22) + 's' : '—')],
          product: ['商品短剧工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds || 22) + 's' : '—')],
          canvas: ['项目画布', '文档是数据库'],
          assets: ['我的创作', '创作页生成的图片与视频'],
          history: ['历史', '—'],
        };
        state.page = id;
        state.step = state.step || {};
        state.step[id] = state.step[id] || 1;
        _enhanceSig = '';
        // 进入工作室 → URL 的 studio 同步为当前 tab，防止后续切 tab 时误用旧 studio 参数
        if (STUDIO_PAGES[id]) {
          const qs = new URLSearchParams(location.search);
          if ((qs.get('pid') || qs.get('p')) && qs.get('studio') !== id) {
            qs.set('studio', id);
            history.replaceState(null, '', location.pathname + '?' + qs.toString());
          }
        }
        // 进入项目列表页 → 清掉 URL 里的 pid/studio，避免 ?pid=undefined 之类脏参数
        if (id === 'projects') {
          const qs = new URLSearchParams(location.search);
          qs.delete('pid'); qs.delete('p'); qs.delete('studio');
          const s = qs.toString();
          history.replaceState(null, '', location.pathname + (s ? '?' + s : ''));
        }
        $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + id));
        $$('.nav-item,.tabbar .tab').forEach(n => n.classList.toggle('active', n.dataset.nav === id));
        $('#tbTitle').textContent = titles[id] || '';
        if (meta[id]) { $('#tbProj').style.display = 'flex'; $('#tbProjName').textContent = meta[id][0]; $('#tbProjMeta').textContent = meta[id][1]; }
        else $('#tbProj').style.display = 'none';
        $('#content').scrollTop = 0;
        render();
        // 进入工作室强制核对文档新鲜度：别处（节点/巡检）写回的新版自动同步进来
        if (STUDIO_PAGES[id] && !_skipPick) refreshDocsIfStale();
      };
      // 切换步骤（jump）同样核对：停在工作室期间巡检写回，点下一步即看到新版
      if (typeof window.jump === 'function' && !window.__jumpFreshPatched) {
        const _origJump = window.jump;
        window.jump = async function (k, step) {
          const curStep = (typeof state !== 'undefined' && state.step && state.step[k]) || 1;
          if (step !== curStep && !(await _confirmLeavePdDocEdit(null, '切换步骤'))) return;
          _origJump(k, step); refreshDocsIfStale();
        };
        window.__jumpFreshPatched = true;
      }
      // 窗口重新聚焦（去旁聊等巡检写回后切回来）也核对一次
      if (!window.__docFreshFocusBound) {
        window.__docFreshFocusBound = true;
        window.addEventListener('focus', () => {
          if (typeof state !== 'undefined' && STUDIO_PAGES[state.page]) refreshDocsIfStale();
        });
      }
      window.__productPatched = true;
    }

    // --- patch render：加 product page case ---
    const _origRender = window.render;
    if (_origRender && !window.__renderPatched) {
      window.render = function () {
        if (state.page === 'home') paintHistory();                    // 创作页：真实项目墙
        if (state.page === 'projects') _paintProjects();              // 独立项目列表页
        if (state.page === 'minsu') paintStudio('minsu');
        if (state.page === 'manju') paintStudio('manju');
        if (state.page === 'product') paintStudio('product');
        if (state.page === 'canvas') paintCanvas();
        if (state.page === 'assets') paintAssets();
        if (state.page === 'history') paintHistory(true);
      };
      window.__renderPatched = true;
    }

    // --- patch studioHead：工作室左上「←」从回「创作」改为回「项目列表」 ---
    const _origStudioHead = window.studioHead;
    if (typeof _origStudioHead === 'function' && !window.__studioHeadPatched) {
      window.studioHead = function (k, steps, step) {
        return _origStudioHead(k, steps, step)
          .replace(`onclick="showPage('home')"`, `onclick="showPage('projects')"`);
      };
      window.__studioHeadPatched = true;
    }

    // --- patch paintStudio：完全覆盖，三分支算 steps ---
    const _origPaintStudio = window.paintStudio;
    if (_origPaintStudio && !window.__paintStudioPatched) {
      window.paintStudio = function (k) {
        const step = state.step[k] || 1;
        const p = PROJ[k];
        const drama10 = k === 'product' && typeof isDrama10 === 'function' && isDrama10();
        const steps = drama10 ? PD_STEPS : k === 'minsu' ? M_STEPS : k === 'manju' ? J_STEPS : P_STEPS;
        let h = studioHead(k, steps, step);
        if (drama10) {
          if (step === 1) h += s1Drama(p);
          if (step === 2) h += s2Drama(p);
          if (step === 3) h += s3Drama(p);
          if (step === 4) h += s4Drama(p);
          if (step === 5) h += s5Drama(p);
        } else {
        if (step === 1) h += k === 'minsu' ? s1Minsu(p) : k === 'product' ? s1Product(p) : s1Manju(p);
        if (step === 2) h += k === 'minsu' ? s2Minsu(p) : k === 'product' ? s2Product(p) : s2Manju(p);
        if (step === 3) h += s3Script(p);
        if (step === 4) h += s4Look(p);
        if (step === 5) h += s5Board(p);
        if (step === 6) h += s6Motion(p);
        if (step === 7) h += s7Prod(p);
        }
        $('#' + k + 'Body').innerHTML = h;
        // 给 .sact 追加「📁 换项目」按钮（显式换项目才弹选择器）
        const act = document.querySelector('#' + k + 'Body .sact');
        if (act && !act.querySelector('#changeProjBtn')) {
          const b = document.createElement('button');
          b.id = 'changeProjBtn';
          b.className = 'btn btn-ghost btn-sm';
          b.style.cssText = 'margin-left:auto;font-size:11px;padding:4px 8px;background:rgba(255,255,255,.04)';
          b.textContent = '📁 换项目';
          b.onclick = () => showPage(k, { forcePick: true });
          act.appendChild(b);
        }
        if (step === 5) paintInspector();
        if (step === 7) paintTimeline();
      };
      window.__paintStudioPatched = true;
    }
  })();

  /* /short 壳：同主页面顶栏/账号/样式，左导航与移动 tab 只留项目列表+商品短剧。 */
  function applyShortChrome() {
    if (!SHORT_MODE) return;
    document.title = '商品短剧工作室';
    document.body.classList.add('short-mode');
    const logoTxt = document.querySelector('.logo .txt');
    if (logoTxt) logoTxt.textContent = '商品短剧工作室';
    document.querySelectorAll('.nav-item').forEach(n => {
      if (!['projects', 'product'].includes(n.dataset.nav)) n.style.display = 'none';
    });
    document.querySelectorAll('.sidebar .nav-sep').forEach(n => { n.style.display = 'none'; });
    const tabs = document.querySelector('.tabbar .tabs');
    if (tabs && !tabs.querySelector('[data-short-tab]')) {
      tabs.querySelectorAll('.tab').forEach(t => { t.style.display = 'none'; });
      [['projects', '项目'], ['product', '商品短剧']].forEach(([nav, label]) => {
        const t = document.createElement('div');
        t.className = 'tab'; t.dataset.nav = nav; t.dataset.shortTab = '1';
        t.innerHTML = '<span class="ti">🛒</span>' + label;
        t.addEventListener('click', () => showPage(nav));
        tabs.appendChild(t);
      });
    }
    // 首帧别闪创作页：先切到项目列表，落地逻辑再决定是否直进工作室
    document.querySelectorAll('.page').forEach(pg =>
      pg.classList.toggle('active', pg.id === 'page-projects'));
  }
  /* /short 落地：URL 带 drama10 项目直进五步；否则（含新账号空列表）进项目列表。
     未登录时 api 401 弹登录卡，登录成功后会再调一次本函数。 */
  async function shortLanding() {
    if (!SHORT_MODE) return;
    applyShortChrome();
    try {
      const list = (await api('/api/projects')) || [];
      _PROJECTS_CACHE = list; window.__PROJECTS__ = list;
      const pid = new URLSearchParams(location.search).get('pid');
      const proj = pid && list.find(x => x.id === pid);
      if (proj && isDrama10Project(proj)) {
        if (PID && pid !== PID) { _pdDocEdit = null; _nodeTextEdit = null; }
        PID = pid;
        if (typeof state !== 'undefined' && state.projects) state.projects.product = pid;
        await reload();
        showPage('product', { _skipPick: true });
        return;
      }
    } catch (e) { /* 401 已弹登录卡；其余错误在项目列表页如实显示加载失败 */ }
    showPage('projects');
  }
  window.__shortLanding = shortLanding;
  window.shortLanding = shortLanding;  // account段登录落地裸名调用

  /* /minsu 壳：同主页面顶栏/账号/样式，左导航与移动 tab 只留项目列表+民宿。 */
  function applyMinsuChrome() {
    if (!MINSU_MODE) return;
    document.title = '民宿工作室';
    document.body.classList.add('minsu-mode');
    const logoTxt = document.querySelector('.logo .txt');
    if (logoTxt) logoTxt.textContent = '民宿工作室';
    document.querySelectorAll('.nav-item').forEach(n => {
      if (!['projects', 'minsu'].includes(n.dataset.nav)) n.style.display = 'none';
    });
    document.querySelectorAll('.sidebar .nav-sep').forEach(n => { n.style.display = 'none'; });
    const tabs = document.querySelector('.tabbar .tabs');
    if (tabs && !tabs.querySelector('[data-minsu-tab]')) {
      tabs.querySelectorAll('.tab').forEach(t => { t.style.display = 'none'; });
      [['projects', '项目'], ['minsu', '民宿']].forEach(([nav, label]) => {
        const t = document.createElement('div');
        t.className = 'tab'; t.dataset.nav = nav; t.dataset.minsuTab = '1';
        t.innerHTML = '<span class="ti">🏠</span>' + label;
        t.addEventListener('click', () => showPage(nav));
        tabs.appendChild(t);
      });
    }
    document.querySelectorAll('.page').forEach(pg =>
      pg.classList.toggle('active', pg.id === 'page-projects'));
  }
  /* /minsu 落地：URL 带民宿项目直进民宿工作室；否则（含新账号空列表）进项目列表。
     未登录时 api 401 弹登录卡，登录成功后会再调一次本函数。 */
  async function minsuLanding() {
    if (!MINSU_MODE) return;
    applyMinsuChrome();
    try {
      const list = (await api('/api/projects')) || [];
      _PROJECTS_CACHE = list; window.__PROJECTS__ = list;
      const pid = new URLSearchParams(location.search).get('pid');
      const proj = pid && list.find(x => x.id === pid);
      if (proj && studioOfForm(proj.form) === 'minsu') {
        if (PID && pid !== PID) { _pdDocEdit = null; _nodeTextEdit = null; }
        PID = pid;
        if (typeof state !== 'undefined' && state.projects) state.projects.minsu = pid;
        await reload();
        showPage('minsu', { _skipPick: true });
        return;
      }
    } catch (e) { /* 401 已弹登录卡；其余错误在项目列表页如实显示加载失败 */ }
    showPage('projects');
  }
  window.__minsuLanding = minsuLanding;
  window.minsuLanding = minsuLanding;  // account段登录落地裸名调用



  // 暴露给原型的 onclick（拼接/批量按钮动态注入，onclick 字符串引用 window.*）
  bindAccountAvatar();   // 页面加载即绑头像，不依赖选项目/登录态
  initCreateVideo();     // 创作页控件页面加载即绑，不依赖选项目/模型接口成功
  window.concatEpisode = concatEpisode;
  window.batchProduce = batchProduce;
  window.renderProducePanel = renderProducePanel;
  if (VIDEO_MODE) videoLanding();
  else if (SHORT_MODE) shortLanding();
  else if (MINSU_MODE) minsuLanding();
})();
