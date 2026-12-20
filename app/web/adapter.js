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
