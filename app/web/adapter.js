/* 真实数据 + 真实操作适配层。
   原则：不改原型 HTML，只在外部接线——
   1) 读：把项目 md 解析成原型的数据结构
   2) 写：卖点 / 地点名 / 实景图 保存回项目
   3) 跑：第 3/4/5 步的生成按钮接真实引擎
   4) 没接线的按钮统一灰掉并标「未接入」 */
(function () {
  const q = new URLSearchParams(location.search);
  /* /short 独立路由：与主页面同一壳/同一代码，只保留商品短剧工作室。
     前端按 pathname 判模式（后端 /short 返回同一 index.html），不复制页面。 */
  const SHORT_MODE = /^\/short\/?$/.test(location.pathname);
  window.__SHORT_MODE__ = SHORT_MODE;
  /* /video 独立路由：同壳/同代码，只保留项目列表+图片管理+逐段视频生成。 */
  const VIDEO_MODE = /^\/video\/?$/.test(location.pathname);
  window.__VIDEO_MODE__ = VIDEO_MODE;
  const isDrama10Project = p => !!(p && p.product_drama && p.product_drama.flow === 'drama10');
  // 项目显示名：名称（ID）；名称为空/与 ID 相同只显示一个，选中值仍是 ID
  const projLabel = p => {
    const t = String((p && p.title) || '').trim(), id = String((p && p.id) || '');
    return t && id && t !== id ? t + '（' + id + '）' : (t || id);
  };
  let PID = null, META = null, LIVE = false, ASSETS = [];
  let LAST_PREVIEW = null;   // 最近一次 /produce/preview（单价与预估的唯一来源）
  let LAST_ANCHORS = null;   // 最近一次 /produce/anchors（套件/画幅/锚点状态）
  let LAST_ERROR = '';       // 最近一次后端错误（连不上时展示，不再假装有数据）
  let NEED_LOGIN = false;    // 401 未登录（与后端真断连区分：未登录不挂红色横幅，登录卡已说明）
  let PAID_ENABLED = true;   // 当前账号付费功能权限（/api/session 下发；false 时付费选项置灰）
  let PAID_STATE_LOADED = false;
  const PAID_DENIED_MSG = '该账号未开通付费功能，请联系管理员开通（Muse ¥0 通道仍可用）';
  function setPaidEnabled(v) {
    PAID_ENABLED = v !== false;
    window.__PAID_ENABLED = PAID_ENABLED;  // index.html 顶部模型选择器据此置灰
  }
  async function refreshPaidState() {
    try {
      const s = await api('/api/session');
      if (s.authed) { setPaidEnabled(s.paid_enabled); PAID_STATE_LOADED = true; }
    } catch (e) {}
    return PAID_ENABLED;
  }
  let _PROJECTS_CACHE = [];   // /api/projects 缓存：用于同步判断某项目归属哪个工作室

  /* ---------------- 基础 ---------------- */
  /** 统一 fetch 封装：非 2xx 时把后端 detail 抽出来当错误消息抛出。 */
  async function api(path, opts) {
    // 文档/任务状态防缓存：回写后页面必须拿到最新内容，不吃浏览器缓存的旧文档
    const res = await fetch(path, Object.assign(
      { headers: { 'Content-Type': 'application/json' }, cache: 'no-store' }, opts));
    if (!res.ok) {
      if (res.status === 401 && !/\/api\/(session|login|health)/.test(path)) { NEED_LOGIN = true; showLoginGate(); }
      let msg = res.status + ' ' + res.statusText;
      try { const j = await res.json(); if (j.detail) msg = j.detail; } catch (e) {}
      const err = new Error(msg); err.status = res.status; throw err;
    }
    return res.status === 204 ? null : res.json();
  }
  /** 从「- 键：值」行里抽字段值。真实文档里键名常带 Markdown 加粗（`- **时长**：4s`），
   *  四种包裹（**键** / *键* / __键__ / _键_）都要能吃，否则整份文档解析出来全是默认值。
   *  blocksOf 把 md 按 ## 切块。 */
  const field = (block, key) => {
    const k = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const m = block.match(new RegExp('^-\\s*(?:\\*\\*|\\*|__|_)?\\s*' + k + '\\s*(?:\\*\\*|\\*|__|_)?\\s*[：:]\\s*(.*)$', 'm'));
    return m ? m[1].trim() : '';
  };
  const blocksOf = md => String(md || '').split(/^## /m).slice(1);
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  /** 原型里若定义了 toast 就复用，否则退化为 console.log。 */
  const notify = m => (typeof toast === 'function' ? toast(m) : console.log(m));
/* 余额/欠费错误充值前重试无效，不标「可重试」 */
const isBalanceErr = m => /余额不足|已欠费|欠费|积分不足|overdue balance|insufficient/i.test(String(m || ''));
const retrySuffix = m => isBalanceErr(m) ? '' : '（可重试）';
  /* 长列表收纳显示：卡面上只给摘要（前几个 + 总数），完整列表进 title 悬停。
     缺图卡曾把「段17,18,19,…」整串铺在占位区横向溢出跨卡重叠，统一走这里。 */
  const listSummaryText = (items, unit) => {
    const list = (items || []).map(String);
    if (!list.length) return '';
    if (list.length <= 3) return list.join('、');
    return list.slice(0, 3).join('、') + ' 等 ' + list.length + (unit || '项');
  };
  const segRefText = segments => {
    const list = (segments || []).map(String);
    if (!list.length) return '';
    if (list.length <= 3) return '段 ' + list.join('、');
    return '段 ' + list.slice(0, 3).join('、') + ' 等 ' + list.length + ' 段引用';
  };
  const segRefTitle = segments => {
    const list = (segments || []).map(String);
    return list.length ? '被段 ' + list.join(',') + ' 引用（共 ' + list.length + ' 段）' : '';
  };
  /* 缺图占位（设定图卡 150px）：居中标识 + 引用摘要，文字收在卡内不溢出；
     红色只用在「缺图」标识，摘要用次级灰。完整段号悬停 title 看。 */
  const missingAssetBox = a =>
    '<div title="' + esc(segRefTitle(a.segments) || '缺图') + '" ' +
    'style="width:150px;max-width:100%;aspect-ratio:4/3;box-sizing:border-box;overflow:hidden;' +
    'display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;padding:8px;' +
    'background:rgba(255,80,80,.07);border:1px dashed rgba(255,120,120,.35);border-radius:8px;text-align:center">' +
    '<div style="font-size:20px;line-height:1;opacity:.55">🖼</div>' +
    '<div style="color:#ff8a8e;font-size:13px;font-weight:600;line-height:1.3">缺图</div>' +
    (a.segments && a.segments.length
      ? '<div style="color:var(--txt2);font-size:11px;line-height:1.4;max-width:100%;overflow:hidden;' +
        'text-overflow:ellipsis;white-space:nowrap">' + esc(segRefText(a.segments)) + '</div>' : '') +
    (a.segments_note
      ? '<div style="color:var(--txt2);font-size:10px;line-height:1.4;max-width:100%;overflow:hidden;' +
        'text-overflow:ellipsis;white-space:nowrap">' + esc(a.segments_note) + '</div>' : '') +
    '</div>';
  /* 段卡片小缩略缺图（54px 紧凑网格）：只标图号，文件名进 title */
  const missingThumbBox = u =>
    '<div title="' + esc('图' + u.n + ' 缺图：' + (u.file || u.name || '')) + '" ' +
    'style="width:54px;aspect-ratio:4/3;box-sizing:border-box;overflow:hidden;display:flex;flex-direction:column;' +
    'align-items:center;justify-content:center;gap:2px;background:rgba(255,80,80,.07);' +
    'border:1px dashed rgba(255,120,120,.35);border-radius:6px;text-align:center">' +
    '<span style="color:#ff8a8e;font-size:11px;font-weight:600;line-height:1.3">缺图</span>' +
    '<span style="color:var(--txt2);font-size:10px;line-height:1.3">图' + u.n + '</span></div>';
  /* 设定图上传自动对应：选任意文件名的图片，系统按③提示词资产名
     落盘（扩展名按实际图片），不要求先改同名。只有覆盖已有图时
     才弹确认（旧图备份历史/）。 */
  const confirmUploadName = async (picked, expected, exists) => !exists ||
    await appConfirm({ icon: '⬆️', title: '覆盖已有设定图', okText: '覆盖上传',
      cancelText: '取消',
      message: '「' + expected + '」已有图片，上传「' + picked +
        '」会按资产名覆盖它（旧图自动备份到历史/，可找回）。继续？' });
  /* 上传一张设定图到既有接口（旧图备份历史、登记同源）；失败抛后端原文 */
  const pdAssetUpload = async (picked, kind, name, fileId, ep) => {
    const qs = new URLSearchParams({ kind, name, file_id: fileId, ep });
    const fd = new FormData(); fd.append('file', picked);
    const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/assets/upload?' + qs, { method: 'POST', body: fd });
    if (!res.ok) {
      let detail = '';
      try { detail = (await res.json()).detail || ''; } catch (e) { /* 非 JSON 错误体 */ }
      throw new Error(detail || ('上传失败（' + res.status + '）'));
    }
    return res.json();
  };
  /* 批量上传自动对应：先按同名/同 stem 精确匹配，其余任意文件名
     按缺图卡顺序对应（映射先弹确认，覆盖已有图明示），系统按
     ③资产名落盘；多出的文件列出来不静默丢弃。 */
  const pdAssetUploadBatch = async (files, assets, ep) => {
    const done = [], unmatched = [], failed = [];
    const stem = n => String(n || '').split(/[\\/]/).pop()
      .replace(/\.[^.]+$/, '').toLowerCase();
    const pool = [...assets];
    const pairs = [], rest = [];
    for (const f of files) {
      const i = pool.findIndex(a => a.file.toLowerCase() === f.name.toLowerCase() ||
        stem(a.file) === stem(f.name));
      if (i >= 0) pairs.push([f, pool.splice(i, 1)[0]]);
      else rest.push(f);
    }
    const missing = pool.filter(a => !a.exists);
    const others = pool.filter(a => a.exists);
    for (const f of rest) {
      const a = missing.shift() || others.shift();
      if (!a) { unmatched.push(f.name); continue; }
      pairs.push([f, a]);
    }
    if (pairs.length) {
      const lines = pairs.map(([f, a]) => f.name + ' → ' + a.file +
        (a.exists ? '（覆盖已有图，旧图备份历史/）' : ''));
      const ok = await appConfirm({ icon: '⬆️', title: '批量上传对应关系',
        okText: '按此对应上传', cancelText: '取消',
        message: '选的图片将按③提示词资产名自动命名对应：\n\n' +
          lines.join('\n') +
          (unmatched.length ? '\n\n多出未对应：' + unmatched.join('、') : '') });
      if (!ok) return { done, unmatched: files.map(f => f.name), failed,
        cancelled: true };
    }
    for (const [f, a] of pairs) {
      try { await pdAssetUpload(f, a.kind, a.name, a.file, ep); done.push(a.file); }
      catch (e) { failed.push(f.name + '：' + e.message); }
    }
    return { done, unmatched, failed };
  };
  const pdBatchResultText = r => r.cancelled ? '已取消批量上传' :
    '批量上传完成：成功 ' + r.done.length + ' 张' +
    (r.done.length ? '（' + r.done.join('、') + '）' : '') +
    (r.unmatched.length ? '；多出未对应未上传 ' + r.unmatched.length +
      ' 张（' + r.unmatched.join('、') + '）' : '') +
    (r.failed.length ? '；失败 ' + r.failed.length + ' 张（' + r.failed.join('；') + '）' : '');
  /* 素材弹窗分页（选图/浏览共用）：每页 24 项，避免百余项全渲染把
     网格行压成细条；搜索/筛选后调用方把页码重置为 1。 */
  const MAT_PAGE_SIZE = 24;
  const matPagerHtml = id =>
    '<div style="display:flex;gap:8px;align-items:center;justify-content:center;flex-wrap:wrap;padding-top:10px;border-top:1px solid var(--line,#333)">' +
    '<button class="btn btn-ghost btn-sm" id="' + id + 'Prev">上一页</button>' +
    '<span id="' + id + 'Info" style="font-size:12px;color:var(--txt2,#9aa);min-width:150px;text-align:center"></span>' +
    '<button class="btn btn-ghost btn-sm" id="' + id + 'Next">下一页</button></div>';
  const matPageSlice = (list, page) => {
    const pages = Math.max(1, Math.ceil(list.length / MAT_PAGE_SIZE));
    const cur = Math.min(Math.max(1, page), pages);
    return { pages, cur,
      items: list.slice((cur - 1) * MAT_PAGE_SIZE, cur * MAT_PAGE_SIZE) };
  };
  const paintMatPager = (overlay, id, total, cur, pages, go) => {
    const from = total ? (cur - 1) * MAT_PAGE_SIZE + 1 : 0;
    const to = Math.min(total, cur * MAT_PAGE_SIZE);
    overlay.querySelector('#' + id + 'Info').textContent =
      '第 ' + cur + ' / ' + pages + ' 页 · 共 ' + total + ' 项' +
      (total ? '（' + from + '–' + to + '）' : '');
    const prev = overlay.querySelector('#' + id + 'Prev');
    const next = overlay.querySelector('#' + id + 'Next');
    prev.disabled = cur <= 1; next.disabled = cur >= pages;
    prev.onclick = () => go(cur - 1);
    next.onclick = () => go(cur + 1);
  };
  /* 素材库批量上传（④素材库弹窗/每卡选图弹窗/节点素材库共用）：
     多选图片直传本项目素材库（只收图片，视频/音频不支持），③清单同名/词干自动关联④
     映射（保留原文件名，重名后端自动加后缀）；XHR 显示上传进度，
     成功/失败逐个明示，完成后回调刷新列表。 */
  const MAT_UPLOAD_ACCEPT = '.png,.jpg,.jpeg,.webp';
  const matUploadBtnHtml = id =>
    '<button class="btn btn-primary btn-sm" id="' + id + '" ' +
    'title="批量上传到本项目素材库：保留原文件名（重名自动改名不覆盖），③资产清单出来后按同名/词干自动关联④设定图，匹配不上待选；' +
    '只收图片 png/jpg/jpeg/webp，单文件≤30MB，一次≤100个；视频/音频不支持会被跳过并明示">⬆ 批量上传</button>';
  const uploadMaterialsBatch = (setStatus, onDone) => {
    pickFiles(MAT_UPLOAD_ACCEPT, true, files => {
      if (!files || !files.length) return;
      const fd = new FormData();
      [...files].forEach(f => fd.append('files', f, f.name));
      const say = t => { if (setStatus) setStatus(t); };
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/projects/' + encodeURIComponent(PID) + '/materials/upload');
      say('批量上传中 0%（' + files.length + ' 个文件）…');
      xhr.upload.onprogress = e => {
        if (e.lengthComputable)
          say('批量上传中 ' + Math.round(e.loaded * 100 / e.total) +
            '%（' + files.length + ' 个文件）…');
      };
      xhr.onload = async () => {
        let r = {};
        try { r = JSON.parse(xhr.responseText); } catch (e) { /* 非 JSON */ }
        if (xhr.status < 200 || xhr.status >= 300) {
          const m = '批量上传失败：' + (r.detail || xhr.status);
          say(m); notify(m); return;
        }
        const fail = (r.failed || []).map(x => x.name + '（' + x.error + '）');
        const m = '批量上传完成：成功 ' + r.saved_count + ' 个' +
          (r.saved_count ? '（' + r.saved.map(x => x.name).join('、') + '）' : '') +
          (fail.length ? '；失败 ' + fail.length + ' 个：' + fail.join('；') : '');
        say(m); notify(m);
        if (onDone) await onDone(r);
      };
      xhr.onerror = () => { const m = '批量上传失败：网络错误'; say(m); notify(m); };
      xhr.send(fd);
    });
  };
  /* ④从素材库选择（工作室/节点同源）：弹窗列本项目素材库图片
     （登记资产/设定图及历史版本/输入素材），预览+搜索+来源筛选，
     选中确认覆盖后复制落盘为该设定图，取消不改动。 */
  const pdLibraryBtn = a =>
    '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" ' +
    'data-pd-library="' + esc(a.file) + '|' + esc(a.kind) + '|' + esc(a.name) + '|' +
    (a.exists ? '1' : '') + '" title="从素材库选择：从本项目素材库选一张图用作这张设定图（等同上传替换，旧图备份历史）">🗂 素材库</button>';
  const bindPdLibraryPick = (scope, ep, reload) => {
    if (!scope) return;
    scope.querySelectorAll('[data-pd-library]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        const [file, kind, name, exists] = btn.dataset.pdLibrary.split('|');
        let mats = [];
        try {
          const d = await api('/api/projects/' + encodeURIComponent(PID) + '/materials');
          mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
        } catch (e) { notify('素材库加载失败：' + e.message); return; }
        const srcOf = m => m.path.startsWith('素材库/') ? '素材库上传'
          : m.path.includes('/历史/') ? '历史版本'
          : m.path.includes('设定图') ? '设定图'
          : m.path.startsWith('输入/') ? '输入素材'
          : m.origin === 'asset' ? '登记资产' : '其他素材';
        const overlay = document.createElement('div');
        overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:9999;display:flex;align-items:center;justify-content:center;padding:16px';
        overlay.innerHTML =
          '<div style="background:var(--panel,#1b1e28);color:var(--txt,#eee);border:1px solid var(--line,#333);border-radius:14px;max-width:920px;width:100%;height:min(88vh,860px);max-height:88vh;display:flex;flex-direction:column;padding:16px">' +
          '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
          '<b style="font-size:15px;flex:1;min-width:200px">🗂 从素材库选择 → ' + esc(name) + '（' + esc(file) + '）</b>' +
          '<input id="pdLibSearch" placeholder="搜索名称/路径" style="background:transparent;color:inherit;border:1px solid var(--line,#444);border-radius:8px;padding:7px 10px;min-width:180px">' +
          '<select id="pdLibFilter" style="background:transparent;color:inherit;border:1px solid var(--line,#444);border-radius:8px;padding:7px">' +
          ['全部', '素材库上传', '设定图', '历史版本', '登记资产', '输入素材', '其他素材'].map(x =>
            '<option value="' + x + '">' + x + '</option>').join('') + '</select>' +
          matUploadBtnHtml('pdLibUpload') + '</div>' +
          '<div id="pdLibUpStatus" style="font-size:12px;color:var(--txt2,#9aa);margin-top:6px"></div>' +
          '<div id="pdLibGrid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));grid-auto-rows:max-content;align-content:start;gap:10px;overflow:auto;flex:1;min-height:0;margin:14px 0;padding-right:2px"></div>' +
          matPagerHtml('pdLibPage') +
          '<div style="display:flex;gap:10px;justify-content:flex-end;align-items:center;padding-top:10px">' +
          '<span id="pdLibSel" style="flex:1;font-size:12px;color:var(--txt2,#9aa)"></span>' +
          '<button class="btn btn-ghost btn-sm" id="pdLibCancel">取消</button>' +
          '<button class="btn btn-primary btn-sm" id="pdLibOk" disabled>用作这张设定图</button></div></div>';
        document.body.appendChild(overlay);
        let selected = null, page = 1;
        const grid = overlay.querySelector('#pdLibGrid');
        const render = () => {
          const q = overlay.querySelector('#pdLibSearch').value.trim().toLowerCase();
          const f = overlay.querySelector('#pdLibFilter').value;
          const list = mats.filter(m => (f === '全部' || srcOf(m) === f) &&
            (!q || (m.name + ' ' + m.path).toLowerCase().includes(q)));
          const pg = matPageSlice(list, page); page = pg.cur;
          paintMatPager(overlay, 'pdLibPage', list.length, pg.cur, pg.pages,
            p => { page = p; render(); grid.scrollTop = 0; });
          grid.innerHTML = pg.items.length ? pg.items.map(m =>
            '<div data-lib-path="' + esc(m.path) + '" style="border:2px solid ' +
            (selected === m.path ? '#7c6cff' : 'var(--line,#333)') +
            ';border-radius:10px;padding:6px;cursor:pointer;min-width:0">' +
            '<img src="/api/projects/' + encodeURIComponent(PID) +
            '/nodes/asset/file?path=' + encodeURIComponent(m.path) +
            '" style="width:100%;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:6px;display:block" loading="lazy">' +
            '<div title="' + esc(m.name) + '" style="font-size:11px;line-height:1.5;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><b>' +
            esc(m.name) + '</b> · ' + srcOf(m) + '</div>' +
            '<div title="' + esc(m.path) + '" style="font-size:11px;line-height:1.5;color:var(--txt2,#9aa);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
            esc(m.path) + '</div></div>').join('')
            : '<p style="color:var(--txt2,#9aa)">' + (mats.length
                ? '没有符合的图片，换个关键词或筛选。'
                : '素材库暂无图片，点上方「批量上传」添加，上传后在这里选择；③清单同名/词干会自动关联④。') + '</p>';
          grid.querySelectorAll('[data-lib-path]').forEach(card => {
            card.onclick = () => {
              selected = card.dataset.libPath;
              overlay.querySelector('#pdLibSel').textContent = '已选：' + selected;
              overlay.querySelector('#pdLibOk').disabled = false;
              render();
            };
          });
        };
        overlay.querySelector('#pdLibUpload').onclick = () => uploadMaterialsBatch(
          t => { overlay.querySelector('#pdLibUpStatus').textContent = t; },
          async () => {
            try {
              const d = await api('/api/projects/' + encodeURIComponent(PID) + '/materials');
              mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
            } catch (e) { notify('素材库刷新失败：' + e.message); }
            page = 1; render();
          });
        overlay.querySelector('#pdLibSearch').oninput = () => { page = 1; render(); };
        overlay.querySelector('#pdLibFilter').onchange = () => { page = 1; render(); };
        render();
        const close = () => overlay.remove();
        overlay.querySelector('#pdLibCancel').onclick = close;
        overlay.onclick = e => { if (e.target === overlay) close(); };
        overlay.querySelector('#pdLibOk').onclick = async () => {
          if (!selected) return;
          if (exists && !(await appConfirm({ icon: '🗂', title: '确认覆盖设定图',
              msg: '用素材库图片「' + selected + '」覆盖 ' + file +
                '？旧图会备份到设定图/历史/，源素材保留不动。',
              okText: '确认用作设定图' }))) return;
          try {
            const r = await api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/assets/from-library?ep=' + encodeURIComponent(ep),
              { method: 'POST', body: JSON.stringify(
                  { kind, name, file_id: file, path: selected }) });
            close();
            notify('已从素材库选图用作 ' + r.file + '（源：' + r.source_path + '）');
            await reload();
          } catch (e) { notify('选图失败：' + e.message); }
        };
      };
    });
  };
  /* 素材库引用登记（节点素材库/④素材库入口共用）：大预览+推断类别+
     登记名/REF 预览+锁定，确认才登记；onDone(r) 由调用方刷新/跳转。 */
  const openMaterialReference = async (path, onDone) => {
    const fileUrl = '/api/projects/' + encodeURIComponent(PID) +
      '/nodes/asset/file?path=' + encodeURIComponent(path);
    const ask = async extra => api('/api/projects/' + encodeURIComponent(PID) +
      '/materials/reference/preview',
      { method: 'POST', body: JSON.stringify({ path, ...extra }) });
    let pv;
    try { pv = await ask({}); }
    catch (e) { notify('引用预览失败：' + e.message); return; }
    const ov = document.createElement('div');
    ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.72);z-index:10000;display:flex;align-items:center;justify-content:center;padding:16px';
    const selStyle = 'background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px';
    ov.innerHTML = '<div style="background:var(--bg,#16181d);color:var(--txt,#eee);border:1px solid var(--line);border-radius:14px;max-width:640px;width:100%;max-height:92vh;overflow:auto;padding:16px">' +
      '<h3 style="margin:0 0 10px">引用登记确认</h3>' +
      '<a href="' + fileUrl + '" target="_blank" title="点击打开原图大图"><img src="' + fileUrl + '" style="width:100%;max-height:360px;object-fit:contain;border-radius:10px;background:#111;cursor:zoom-in"></a>' +
      '<div style="font-size:12px;color:var(--txt2);margin:8px 0">来源：' + esc(path) + '<br>推断依据：<span id="mrFrom"></span></div>' +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
      '<label style="font-size:12px">登记为 <select id="mrCat" style="' + selStyle + '">' +
      [['character', '人物'], ['scene', '场景'], ['prop', '道具'], ['product', '商品']].map(([v, l]) =>
        '<option value="' + v + '">' + l + '</option>').join('') + '</select></label>' +
      '<label style="font-size:12px">登记名 <input id="mrName" style="' + selStyle + '"></label>' +
      '<label style="font-size:12px" id="mrSlotWrap">槽位 <select id="mrSlot" style="' + selStyle + '">' +
      [['turnaround', '三视图+4表情'], ['expression', '表情（补充）'], ['closeup', '特写'], ['identity', '身份图'], ['look', '造型图']].map(([v, l]) =>
        '<option value="' + v + '">' + l + '</option>').join('') + '</select></label>' +
      '<label style="font-size:12px"><input type="checkbox" id="mrLocked"> 引用后锁定（分镜自动挂载）</label></div>' +
      '<div id="mrInfo" style="font-size:13px;margin:10px 0;line-height:1.7"></div>' +
      '<div style="display:flex;gap:8px;justify-content:flex-end">' +
      '<button class="btn btn-ghost btn-sm" id="mrCancel">取消</button>' +
      '<button class="btn btn-primary btn-sm" id="mrOk">确认引用登记</button></div></div>';
    document.body.appendChild(ov);
    const $ = id => ov.querySelector('#' + id);
    const paint = () => {
      $('mrCat').value = pv.category; $('mrName').value = pv.name;
      if (pv.slot) $('mrSlot').value = pv.slot;
      $('mrSlotWrap').style.display = pv.category === 'character' ? '' : 'none';
      $('mrFrom').textContent = pv.inferred_from || '';
      $('mrInfo').innerHTML = '将登记为 <b>' + esc({ character: '人物', scene: '场景', prop: '道具', product: '商品' }[pv.category] || pv.category) +
        '「' + esc(pv.name) + '」</b>，REF 编号预览 <b>' + esc(pv.ref_preview) + '</b>' +
        (pv.existing ? '（已有同槽位登记，将更新为新版本）' : '（新登记）') +
        '<br>引用后出现于：<span title="' + esc((pv.appears_in || []).join('、')) + '">' +
        esc(listSummaryText(pv.appears_in || [], '处')) + '</span>' +
        '<br>锁定状态：' + ($('mrLocked').checked ? '锁定' : '不锁定（之后可在人物保存区/图片创作锁定）');
    };
    paint();
    const refresh = async () => {
      try {
        pv = await ask({ category: $('mrCat').value, name: $('mrName').value,
          slot: pv.category === 'character' || $('mrCat').value === 'character' ? $('mrSlot').value : '',
          locked: $('mrLocked').checked });
        paint();
      } catch (e) { notify('引用预览失败：' + e.message); }
    };
    $('mrCat').onchange = refresh; $('mrSlot').onchange = refresh;
    $('mrName').onchange = refresh; $('mrLocked').onchange = paint;
    $('mrCancel').onclick = () => ov.remove();
    ov.onclick = e => { if (e.target === ov) ov.remove(); };
    $('mrOk').onclick = async () => {
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/materials/reference',
          { method: 'POST', body: JSON.stringify({ path, category: $('mrCat').value,
            name: $('mrName').value, slot: $('mrCat').value === 'character' ? $('mrSlot').value : '',
            locked: $('mrLocked').checked }) });
        ov.remove();
        if (onDone) await onDone(r);
      } catch (e) { notify('引用失败：' + e.message); }
    };
  };
  /* ④素材库入口（浏览管理，与每卡「从素材库选择」选图替换区分）：
     弹窗展示本项目素材库图片（同节点素材库数据，只显示图片），预览+搜索，
     可下载/引用登记；关闭不改动设定图。 */
  const pdMaterialsBrowserBtn = () =>
    '<button class="btn btn-ghost btn-sm" data-pd-materials-browser="1" ' +
    'title="打开本项目素材库浏览图片（预览/搜索/下载/引用登记）；给某张设定图换图用卡片上的素材库按钮">🗂 素材库</button>';
  const bindPdMaterialsBrowser = (scope, reload) => {
    if (!scope) return;
    scope.querySelectorAll('[data-pd-materials-browser]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        let mats = [];
        btn.disabled = true;
        try {
          const d = await api('/api/projects/' + encodeURIComponent(PID) + '/materials');
          mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
        } catch (e) { notify('素材库加载失败：' + e.message); return; }
        finally { btn.disabled = false; }
        const kindLabel = { image: '图片' };
        const overlay = document.createElement('div');
        overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:9998;display:flex;align-items:center;justify-content:center;padding:16px';
        overlay.innerHTML =
          '<div style="background:var(--panel,#1b1e28);color:var(--txt,#eee);border:1px solid var(--line,#333);border-radius:14px;max-width:1040px;width:100%;height:min(90vh,900px);max-height:90vh;display:flex;flex-direction:column;padding:16px">' +
          '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
          '<b style="font-size:15px;flex:1;min-width:220px">🗂 素材库（本项目图片）</b>' +
          '<span id="pdMatCount" style="font-size:12px;color:var(--txt2,#9aa)"></span>' +
          '<input id="pdMatSearch" placeholder="搜索名称/路径" style="background:transparent;color:inherit;border:1px solid var(--line,#444);border-radius:8px;padding:7px 10px;min-width:180px">' +
          matUploadBtnHtml('pdMatUpload') +
          '<button class="btn btn-ghost btn-sm" id="pdMatClose">关闭</button></div>' +
          '<div id="pdMatUpStatus" style="font-size:12px;color:var(--txt2,#9aa);margin-top:6px"></div>' +
          '<div style="font-size:12px;color:var(--txt2,#9aa);margin-top:8px">只显示图片：浏览/下载/引用登记本项目图片；批量上传只收图片，上传后展示在这里；③资产清单出来后同名/词干自动关联④，匹配不上再关掉这里用对应卡片上的「素材库」按钮选图替换。</div>' +
          '<div id="pdMatGrid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));grid-auto-rows:max-content;align-content:start;gap:10px;overflow:auto;flex:1;min-height:0;margin:14px 0;padding-right:2px"></div>' +
          matPagerHtml('pdMatPage') + '</div>';
        document.body.appendChild(overlay);
        const grid = overlay.querySelector('#pdMatGrid');
        let page = 1;
        const fileUrl = m => '/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/file?path=' + encodeURIComponent(m.path);
        const render = () => {
          const q = overlay.querySelector('#pdMatSearch').value.trim().toLowerCase();
          const list = mats.filter(m =>
            (!q || (m.name + ' ' + m.path).toLowerCase().includes(q)));
          overlay.querySelector('#pdMatCount').textContent =
            '共 ' + mats.length + ' 张图片' + (list.length !== mats.length ? '，筛选后 ' + list.length + ' 张' : '');
          const pg = matPageSlice(list, page); page = pg.cur;
          paintMatPager(overlay, 'pdMatPage', list.length, pg.cur, pg.pages,
            p => { page = p; render(); grid.scrollTop = 0; });
          grid.innerHTML = pg.items.length ? pg.items.map(m =>
            '<div style="border:1px solid var(--line,#333);border-radius:12px;padding:8px;min-width:0;overflow:hidden">' +
            '<a href="' + fileUrl(m) + '" target="_blank" title="点击打开原图大图"><img src="' + fileUrl(m) +
              '" loading="lazy" style="width:100%;aspect-ratio:4/3;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in;display:block" onerror="this.style.display=\'none\'"></a>' +
            '<div style="font-size:12px;margin-top:6px;line-height:1.5">' +
            '<div title="' + esc(m.name) + '" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><b>' +
            esc(m.name) + '</b> · ' + esc(kindLabel[m.kind] || m.kind) + '</div>' +
            '<div title="' + esc(m.path) + '" style="color:var(--txt2,#9aa);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
            esc(m.path) + '</div>' +
            (m.suspect ? '<div title="' + esc(m.suspect_reason || '') + '" style="color:#f5c542;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">⚠ 疑似错图待处理：' +
              esc(m.suspect_reason || '') + '</div>' : '') +
            '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">' +
            '<a class="btn btn-ghost btn-sm" href="' + fileUrl(m) + '&download=1&dl_name=' +
            encodeURIComponent(PID + '_' + m.name) + '" download>下载</a>' +
            '<button class="btn btn-ghost btn-sm" data-pd-mat-ref="' + esc(m.path) + '">引用登记…</button>' +
            '</div></div></div>').join('')
            : '<p style="color:var(--txt2,#9aa)">' +
              (mats.length ? '没有符合的图片，换个关键词。' : '素材库暂无图片，点上方「批量上传」添加。') + '</p>';
          grid.querySelectorAll('[data-pd-mat-ref]').forEach(b => {
            b.onclick = () => openMaterialReference(b.dataset.pdMatRef, async r => {
              notify('已引用登记为 ' + r.ref + '「' + r.name + '」' + (r.locked ? '（已锁定）' : ''));
              if (reload) await reload();
            });
          });
        };
        overlay.querySelector('#pdMatUpload').onclick = () => uploadMaterialsBatch(
          t => { overlay.querySelector('#pdMatUpStatus').textContent = t; },
          async () => {
            try {
              const d = await api('/api/projects/' + encodeURIComponent(PID) + '/materials');
              mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
            } catch (e) { notify('素材库刷新失败：' + e.message); }
            page = 1; render();
          });
        overlay.querySelector('#pdMatSearch').oninput = () => { page = 1; render(); };
        render();
        const close = () => overlay.remove();
        overlay.querySelector('#pdMatClose').onclick = close;
        overlay.onclick = e => { if (e.target === overlay) close(); };
      };
    });
  };
  /* ④设定图下载（工作室/节点//short 同源）：单张走文件接口
     download=1&dl_name=卡片显示文件名，后端 Content-Disposition 原名；
     缺图卡不渲染下载。批量打包已就绪图 zip（内含同名+清单），
     无已就绪时禁用并明示原因。 */
  const pdAssetDownloadBtn = a => (a.exists && a.path)
    ? '<a class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px;text-align:center" href="/api/projects/' +
      encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
      '&download=1&dl_name=' + encodeURIComponent(a.file) + '" download title="' +
      esc('下载 ' + a.file + '（文件名与卡片显示一致）') + '">下载</a>'
    : '';
  /* 已生成待下载：图片已生成并扣费、只是下载落盘失败，URL已保存；
     点重新下载零生成调用不重复扣费，区别于生成失败重试生成。 */
  const assetDownloadFailed = a => !!(a && (a.download_failed ||
    (a.job && a.job.phase === 'download_failed')));
  const pdRedownloadBtn = a => assetDownloadFailed(a)
    ? '<button class="btn btn-primary btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" data-pd-asset-redownload="' +
      esc(a.file) + '|' + esc(a.kind) + '|' + esc(a.name) +
      '" title="图片已生成并扣费，只是下载失败；重新下载不重新生成、不重复扣费（URL约24小时内有效）">重新下载</button>'
    : '';
  /* ④卡片按钮全部直接显示三行（用户 2026-12-20 选方案二）：
     第一行重新生成+不生成，第二行上传替换+素材库，第三行
     提示词/下载/删除三等分（重新下载按状态替换下载位，删除
     红色文字）。每钮 flex:1 1 0+min-width:0 防内容撑出卡片，
     工作室/节点同源，邻居不消失、移动端不溢出。 */
  const pdAssetSkipBtn = a => a.kind === 'product' ? ''
    : '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px' +
      (a.skip_generate ? ';border-color:#e8c476;color:#e8c476' : '') +
      '" data-pd-asset-skip="' + esc(a.file) + '|' + (a.skip_generate ? '0' : '1') +
      '" title="' + (a.skip_generate
        ? '已标记不生成：批量跳过不扣费，⑤降级文字描述；点恢复生成回到清单'
        : '标记不生成：批量生成跳过不扣费，⑤引用段降级文字描述由视频模型自行生成，可恢复') +
      '">' + (a.skip_generate ? '恢复生成' : '不生成') + '</button>';
  const pdAssetRow = inner => inner
    ? '<div data-asset-btn-row style="flex:1 1 100%;width:100%;min-width:0;box-sizing:border-box;display:flex;gap:4px">' +
      inner + '</div>' : '';
  const pdAssetMoreHtml = (a, uploadHtml) =>
    pdAssetSkipBtn(a) +
    pdAssetRow(uploadHtml + pdLibraryBtn(a)) +
    pdAssetRow(pdAssetPromptBtns(a) +
      (assetDownloadFailed(a) ? pdRedownloadBtn(a) : pdAssetDownloadBtn(a)) +
      (a.exists ? '<button class="btn btn-ghost btn-sm" data-pd-asset-delete="' +
        esc(a.file) + '" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px;color:#f87171" ' +
        'title="删除/取消选定：移入备份可恢复，回到缺图待选，⑤引用段同步变缺图">删除</button>' : '')) +
    pdAssetRow(pdAssetPromptRestoreBtn(a));
  const bindPdAssetSkip = (scope, ep, refresh) => {
    if (!scope) return;
    scope.querySelectorAll('[data-pd-asset-skip]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        const [file, skip] = btn.dataset.pdAssetSkip.split('|');
        btn.disabled = true;
        try {
          const r = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets/skip?ep=' + encodeURIComponent(ep),
            { method: 'PUT', body: JSON.stringify({ file, skip: skip === '1' }) });
          notify(r.note || file);
          if (refresh) await refresh();
        } catch (e) { notify('操作失败：' + e.message); btn.disabled = false; }
      };
    });
  };
  const bindPdAssetDelete = (scope, ep, refresh) => {
    if (!scope) return;
    scope.querySelectorAll('[data-pd-asset-delete]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        const file = btn.dataset.pdAssetDelete;
        if (!(await appConfirm({ icon: '🗑', title: '删除/取消选定图片',
          okText: '确认删除（移入备份）', danger: true,
          message: file + ' 将移入设定图/历史备份（可恢复），卡片回到缺图待选；' +
            '⑤引用该图的段同步变为缺图：道具自动降级文字描述，' +
            '人物/场景/产品需补图后才能生成。③挂载清单不变。' }))) return;
        btn.disabled = true;
        try {
          const r = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets/delete?ep=' + encodeURIComponent(ep),
            { method: 'POST', body: JSON.stringify({ file }) });
          notify(r.note || '已删除图片（移入备份）');
          if (refresh) await refresh();
        } catch (e) { notify('删除失败：' + e.message); btn.disabled = false; }
      };
    });
  };
  const bindPdRedownload = (scope, ep, refresh) => {
    if (!scope) return;
    scope.querySelectorAll('[data-pd-asset-redownload]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        const [file, kind, name] = btn.dataset.pdAssetRedownload.split('|');
        btn.disabled = true; btn.textContent = '重新下载中…';
        try {
          const r = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets/redownload?ep=' + encodeURIComponent(ep),
            { method: 'POST', body: JSON.stringify({ kind, name, file_id: file }) });
          notify(r.note || ('已重新下载 ' + file + '，未重复扣费'));
          if (refresh) await refresh();
        } catch (e) {
          notify('重新下载失败：' + e.message);
          btn.disabled = false; btn.textContent = '重新下载';
        }
      };
    });
  };
  const pdAssetsDownloadZipBtn = (d, ep) => {
    const ready = (d.assets || []).filter(a => a.exists && a.path).length;
    return ready
      ? '<a class="btn btn-ghost btn-sm" href="/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/download-zip?ep=' + encodeURIComponent(ep) +
        '" download title="打包下载全部已就绪设定图，zip 内文件名与卡片显示一致，附清单">⬇ 批量下载已就绪图（' +
        ready + ' 张）</a>'
      : '<button class="btn btn-ghost btn-sm" disabled title="还没有已就绪设定图：先生成或上传设定图，再批量下载">⬇ 批量下载已就绪图</button>';
  };
  /* ④设定图生成进度（工作室/节点//short 同源）：批量固定进度面板
     （已完成 x/N、当前张、成功/失败、已用时、进度条、取消）+ 每卡
     排队/生成中/失败状态；后端 job 落库，刷新靠资产接口恢复；
     轮询增量更新文字，状态真变化才整页刷新并恢复滚动。 */
  const assetElapsed = sec => { sec = Math.max(0, Number(sec) || 0);
    return sec >= 60 ? Math.floor(sec / 60) + '分' + (sec % 60) + '秒' : sec + '秒'; };
  const assetJobActive = a => a && a.job &&
    ['queued', 'running'].includes(a.job.status);
  const assetStatusText = a => {
    const j = a && a.job;
    if (assetDownloadFailed(a) && !assetJobActive(a))
      return '⚠ 已生成待下载：图片已生成并扣费，只是下载失败，' +
        '点「重新下载」找回，不重新生成不重复扣费（URL约24小时内有效）';
    if (!j) return '';  // 已就绪不显示，缺图/排队/生成中/失败才显示
    if (j.status === 'queued' && j.phase === 'muse_task')
      return '⏳ Muse 队列排队中 · 等巡检生成回写后确认登记' +
        (j.task_id ? ' · 任务 ' + j.task_id : '') + ' · 不要重复点';
    if (j.status === 'queued')
      return '⏳ 排队中（未开始未计费）· ' + (j.model_label || '') +
        ' · 已等待 ' + assetElapsed(j.elapsed_seconds);
    if (j.status === 'running')
      return '⏳ 生成中 · ' + (j.model_label || j.model || '') +
        ' · 已用时 ' + assetElapsed(j.elapsed_seconds) + ' · 不要重复点生成';
    if (j.status === 'error') {
      const raw = String(j.error || '未知错误');
      // 存量原始英文异常不外露：统一中文状态不明口径
      const shown = /HTTPSConnectionPool|ConnectionReset|Connection aborted|Max retries|ReadTimeout|RemoteDisconnected/i.test(raw)
        ? '网络异常：连接中断，生成状态不明，可能已提交扣费。先点「重新下载」或查平台流水确认未扣费，再重试生成'
        : raw.slice(0, 140);
      return '❌ 生成失败：' + shown;
    }
    if (j.status === 'cancelled')
      return '已取消：' + String(j.error || '未生成未计费').slice(0, 100);
    if (j.status === 'done')
      return a.exists ? '' : '✅ 已生成';
    return '';
  };
  const assetCountText = d => {
    const total = (d.assets || []).length;
    const missing = (d.missing || []).length;
    const gen = (d.missing_generatable || d.missing || []).length;
    const inc = (d.missing_incomplete || []).length;
    const skip = (d.skipped_missing || []).length;
    const ready = (d.assets || []).filter(a => a.exists).length;
    return '共 ' + total + ' 张设定图，已就绪 ' + ready + ' 张' +
      (skip ? ' + 不生成 ' + skip + ' 张 = 已处理 ' + (ready + skip) +
        '/' + total : '') +
      '，缺 ' + missing + ' 张（可生成 ' + gen + ' 张' +
      (inc ? '，提示词不完整跳过 ' + inc + ' 张' : '') + '）';
  };
  const assetBatchCount = d => (d.missing_generatable || d.missing || []).length;
  const assetProgressHtml = d => {
    const b = d && d.batch_job;
    if (!b) return '';
    const active = ['queued', 'running'].includes(b.status);
    const total = b.total || 0, done = Math.min(b.done || 0, total);
    const pct = total ? Math.round(done * 100 / total) : 0;
    if (!active && !b.note && !(b.errors || []).length && !b.failed) return '';
    const head = active
      ? '⏳ 批量生成设定图 ' + done + '/' + total +
        (b.current ? ' · 当前：' + (b.current_name || b.current) + '（' + b.current + '）' : '') +
        ' · 成功 ' + (b.success || 0) +
        ((b.muse_created || 0) ? ' · 已建 Muse 任务 ' + b.muse_created : '') +
        ' · 失败 ' + (b.failed || 0) +
        ' · 已用时 ' + assetElapsed(b.elapsed_seconds) +
        ' · ' + (b.model_label || '') +
        (b.cancel_requested ? ' · 取消中（正在生成的那张已提交，结果保留）' : '')
      : (b.stopped_reason === 'balance' ? '⚠ 余额不足已停止后续生成 '
        : b.status === 'cancelled' ? '🛑 批量生成已取消 ' : '批量生成完成 ') +
        done + '/' + total + ' · 成功 ' + (b.success || 0) +
        ((b.muse_created || 0) ? ' · 已建 Muse 任务 ' + b.muse_created : '') +
        ' · 失败 ' + (b.failed || 0) +
        (b.note ? ' · ' + b.note : '') +
        ((b.errors || []).length
          ? ' · 失败：' + b.errors.map(x => x.file).join('、') + '（卡片可单独重试）' : '');
    return '<div data-asset-progress style="position:sticky;top:8px;z-index:5;' +
      'background:var(--panel);border:1px solid var(--line);border-radius:10px;' +
      'padding:10px 12px;margin:10px 0">' +
      '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
      '<span data-asset-progress-text style="font-size:13px;flex:1;min-width:240px">' +
      esc(head) + '</span>' +
      (active && !b.cancel_requested
        ? '<button class="btn btn-ghost btn-sm" data-asset-cancel="' + esc(b.id) +
          '" title="未开始的不再生成未计费；正在生成的那张已提交无法撤回，结果保留">取消批量生成</button>'
        : '') + '</div>' +
      '<div style="height:8px;background:rgba(255,255,255,.08);border-radius:99px;margin-top:8px;overflow:hidden">' +
      '<div data-asset-progress-bar style="height:100%;width:' + pct +
      '%;background:linear-gradient(90deg,#6d7cff,#9b5cff);border-radius:99px;transition:width .4s"></div></div></div>';
  };
  const bindAssetCancel = (scope, ep, refresh, fetchFresh) => {
    if (!scope) return;
    scope.querySelectorAll('[data-asset-cancel]').forEach(btn => {
      if (btn.dataset.bound) return;
      btn.dataset.bound = '1';
      btn.onclick = async () => {
        if (!(await appConfirm({ icon: '🛑', title: '取消批量生成设定图',
          okText: '确认取消',
          message: '未开始的设定图不再生成、未计费；正在生成的那张已提交无法撤回，结果会保留。继续取消吗？' }))) return;
        btn.disabled = true; btn.textContent = '取消中…';
        try {
          const r = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets/generate/cancel?ep=' + encodeURIComponent(ep),
            { method: 'POST', body: JSON.stringify({ job_id: btn.dataset.assetCancel }) });
          notify(r.note || '已取消批量生成');
          if (fetchFresh) await refreshAssetCards(ep, fetchFresh, refresh);
          else if (refresh) await refresh();
        } catch (e) { notify('取消失败：' + e.message); btn.disabled = false; }
      };
    });
  };
  let _assetPollTimer = null;
  const assetStateSig = d => (d.assets || []).map(a => {
    const j = a.job || {};
    return [a.file, a.exists ? 1 : 0, a.mtime || 0, a.size || 0,
      a.character_table_stale ? 1 : 0, a.reference_stale ? 1 : 0,
      a.style_stale ? 1 : 0, a.prompt_manual_locked ? 1 : 0,
      (a.prompt_variable || '').length,
      j.id || '', j.status || '', j.phase || '', j.error || ''].join(':');
  }).join('|') + '#' + ((d.batch_job || {}).status || '') + ':' +
    ((d.batch_job || {}).done || 0) + ':' +
    ((d.batch_job || {}).current || '') + ':' +
    ((d.batch_job || {}).cancel_requested ? 1 : 0);
  /* 增量更新④卡片（2026-12-18 闪烁修复）：提交/轮询/取消只改
     变化卡的状态、按钮、meta 警告与图片，不整页 reload、不重建
     全部卡 DOM，其他卡图片不闪，滚动/筛选/步骤不丢。新图先
     预加载再换 src，避免换图瞬间空白。 */
  const assetImgUrl = a => '/api/projects/' + encodeURIComponent(PID) +
    '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
    '&v=' + (a.mtime || 0) + '-' + (a.size || 0);
  const updateAssetCards = (fresh, ep, fetchFresh) => {
    if (!fresh) return;
    (fresh.assets || []).forEach(a => {
      document.querySelectorAll('[data-asset-card="' + CSS.escape(a.file) + '"]')
        .forEach(card => {
          // 已就绪图正常亮度；仅不生成卡置灰，状态结束清除残留
          card.style.opacity = a.skip_generate ? '.55' : '';
          card.style.filter = a.skip_generate ? 'grayscale(.6)' : '';
          const st = card.querySelector('[data-asset-status]');
          if (st) {
            st.textContent = assetStatusText(a);
            st.style.color = (a.job && a.job.status === 'error')
              ? '#ff8a8e' : 'var(--txt2)';
          }
          const meta = card.querySelector('[data-asset-meta]');
          if (meta && typeof assetCardMeta === 'function') {
            meta.innerHTML = assetCardMeta(a, card.dataset.assetKindText || a.kind);
          }
          const thumb = card.querySelector('[data-asset-thumb]');
          if (thumb) {
            const img = thumb.querySelector('img');
            if (a.exists && a.path) {
              const url = assetImgUrl(a);
              if (!img) {
                thumb.innerHTML = '<a href="' + url + '" target="_blank" title="' +
                  esc(a.file) + '"><img src="' + url + '" style="width:150px;' +
                  'max-width:100%;aspect-ratio:4/3;object-fit:contain;' +
                  'background:#111;border-radius:8px;display:block"></a>';
              } else if (!img.src.endsWith(url)) {
                const pre = new Image();
                pre.onload = () => {
                  img.src = url;
                  const link = thumb.querySelector('a');
                  if (link) link.href = url;
                };
                pre.src = url;
              }
            } else if (img) {
              thumb.innerHTML = missingAssetBox(a);
            }
          }
          card.querySelectorAll('[data-pd-studio-gen],[data-pd-asset-gen]')
            .forEach(btn => {
              const active = assetJobActive(a);
              btn.disabled = !!active;
              btn.textContent = active
                ? (a.job.status === 'queued' ? '⏳ 排队中…' : '⏳ 生成中…')
                : (a.job && a.job.status === 'error' && !assetDownloadFailed(a) ? '重试生成'
                  : (a.exists ? (btn.dataset.assetGenReady || '重新生成')
                    : (btn.dataset.assetGenMissing || '生成图片')));
              if (active) btn.title = '本图生成中，不要重复提交以免重复扣费';
              else btn.removeAttribute('title');
            });
          const up = card.querySelector('[data-pd-studio-upload],[data-pd-asset-upload]');
          if (up && up.parentElement && up.parentElement.firstChild) {
            up.parentElement.firstChild.textContent =
              a.exists ? '上传替换' : '上传图片';
            const parts = (up.dataset.pdStudioUpload || up.dataset.pdAssetUpload || '').split('|');
            if (parts.length >= 4) {
              parts[3] = a.exists ? '1' : '';
              if (up.dataset.pdStudioUpload) up.dataset.pdStudioUpload = parts.join('|');
              if (up.dataset.pdAssetUpload) up.dataset.pdAssetUpload = parts.join('|');
            }
          }
          const promptBtn = card.querySelector('[data-pd-asset-prompt]');
          if (promptBtn) promptBtn.textContent = a.prompt_manual_locked
            ? '✎ 提示词' : '提示词';
          const restoreBtn = card.querySelector(
            '[data-pd-asset-prompt-restore]');
          if (restoreBtn) restoreBtn.style.display =
            a.prompt_manual_locked ? '' : 'none';
          const actions0 = card.querySelector('[data-asset-actions]');
          const rdBtn = card.querySelector('[data-pd-asset-redownload]');
          if (assetDownloadFailed(a) && !rdBtn && actions0) {
            const tmp2 = document.createElement('div');
            tmp2.innerHTML = pdRedownloadBtn(a);
            const rows0 = card.querySelectorAll('[data-asset-btn-row]');
            const host0 = rows0.length ? rows0[rows0.length - 1] : actions0;
            const dl0 = host0.querySelector('a[download]');
            if (dl0) dl0.remove();
            if (tmp2.firstChild) host0.appendChild(tmp2.firstChild);
            bindPdRedownload(card, ep, async () => {
              if (fetchFresh) await refreshAssetCards(ep, fetchFresh, null);
            });
          } else if (!assetDownloadFailed(a) && rdBtn) {
            rdBtn.remove();
          }
          const dl = card.querySelector('a[download]');
          if (a.exists && a.path && !dl) {
            const actions = card.querySelector('[data-asset-actions]');
            if (actions) {
              const tmp = document.createElement('div');
              tmp.innerHTML = pdAssetDownloadBtn(a);
              const rows1 = card.querySelectorAll('[data-asset-btn-row]');
              const host1 = rows1.length ? rows1[rows1.length - 1] : actions;
              if (tmp.firstChild) host1.appendChild(tmp.firstChild);
            }
          }
        });
    });
    const missing = assetBatchCount(fresh);
    document.querySelectorAll('[data-asset-count]').forEach(el => {
      el.textContent = assetCountText(fresh);
    });
    document.querySelectorAll('.pdGenAssetsBtn,#nodePdGenMissing').forEach(btn => {
      const running = fresh.batch_job &&
        ['queued', 'running'].includes(fresh.batch_job.status);
      btn.disabled = !!running || !missing;
      const batchText = running ? '批量生成中（可生成 ' + missing + ' 张）'
        : missing ? '批量生成缺图（' + missing + ' 张）'
        : '批量生成缺图（无缺图）';
      if (btn.textContent !== batchText) btn.textContent = batchText;
      btn.title = missing ? '' : '没有可生成的缺图：已就绪或已标记不生成/提示词不完整跳过';
      btn.style.display = '';
    });
    const panelHtml = assetProgressHtml(fresh);
    const panel = document.querySelector('[data-asset-progress]');
    if (panelHtml) {
      const tmp = document.createElement('div');
      tmp.innerHTML = panelHtml;
      const next = tmp.firstChild;
      if (panel && next) {
        // 增量更新进度面板：只改文字/进度条宽度，取消按钮 DOM 不重建防闪烁
        const curText = panel.querySelector('[data-asset-progress-text]');
        const nextText = next.querySelector('[data-asset-progress-text]');
        if (curText && nextText && curText.textContent !== nextText.textContent)
          curText.textContent = nextText.textContent;
        const curBar = panel.querySelector('[data-asset-progress-bar]');
        const nextBar = next.querySelector('[data-asset-progress-bar]');
        if (curBar && nextBar && curBar.style.width !== nextBar.style.width)
          curBar.style.width = nextBar.style.width;
        const curCancel = panel.querySelector('[data-asset-cancel]');
        const nextCancel = next.querySelector('[data-asset-cancel]');
        if (curCancel && !nextCancel) curCancel.remove();
        else if (!curCancel && nextCancel) {
          const row = panel.querySelector('div');
          if (row) row.appendChild(nextCancel);
        }
      } else if (next) {
        const grid = document.querySelector('[data-asset-grid]');
        if (grid) grid.before(next);
      }
      if (ep) bindAssetCancel(document, ep, null, fetchFresh);
    } else if (panel) {
      panel.remove();
    }
  };
  const refreshAssetCards = async (ep, fetchFresh, fallback) => {
    try {
      const fresh = await fetchFresh();
      updateAssetCards(fresh, ep, fetchFresh);
      assetPollIfRunning(fresh, fallback, fetchFresh, ep);
      return fresh;
    } catch (e) {
      if (fallback) await fallback();
      return null;
    }
  };
  const assetPollIfRunning = (data, refresh, fetchFresh, ep) => {
    if (_assetPollTimer) { clearTimeout(_assetPollTimer); _assetPollTimer = null; }
    const active = (data.assets || []).some(assetJobActive) ||
      (data.batch_job && ['queued', 'running'].includes(data.batch_job.status));
    if (!active) return;
    _assetPollTimer = setTimeout(async () => {
      let fresh;
      try { fresh = await fetchFresh(); }
      catch (e) { assetPollIfRunning(data, refresh, fetchFresh, ep); return; }
      updateAssetCards(fresh, ep, fetchFresh);
      assetPollIfRunning(fresh, refresh, fetchFresh, ep);
    }, 3000);
  };
  /* ④设定图生图模型选择（工作室单张/批量、节点单张/批量共用）：
     通道清单来自后端 image_channels（单价/已配置/参考图能力），
     默认火山 Seedream，手动选择记 localStorage 下次沿用；
     付费禁用账号只能选 Muse，未配置 key / 不支持参考图的通道灰化注明。 */
  const PD_CHANNEL_KEY = 'pdImageChannel';
  const pdRetrySuffix = m => /余额不足|欠费|overdue balance|insufficient/i.test(String(m || '')) ? '' : '（可重试）';
  const pdImageChannels = d => {
    const list = (d && (d.image_channels ||
      ((d.capabilities || {}).image_channels))) || [];
    if (list.length) return list;
    // 旧后端兜底：按资产状态的默认通道拼最小清单，不静默消失选项
    return [
      { value: 'volcengine|' + ((d && d.image_model) || 'doubao-seedream-5-0-flash-260915'),
        provider: 'volcengine', model: (d && d.image_model) || 'doubao-seedream-5-0-flash-260915',
        label: '火山 Seedream-5.0-flash', price: (d && d.image_price) ?? 0.12,
        configured: true, reference_image: true, note: '同步生成，支持参考图' },
      { value: 'muse', provider: 'muse', model: '', label: 'Muse 队列',
        price: 0, configured: true, reference_image: true,
        note: '¥0 建队列任务，巡检生成回写' },
    ];
  };
  /* 商品短剧工作室④只保留 Seedream + Muse（用户 2026-12-17）；
     节点工作台/创作页等其他入口仍用全量 pdImageChannels，不受影响。 */
  const pdStudioChannels = d => pdImageChannels(d).filter(c =>
    c.provider === 'volcengine' || c.provider === 'muse');
  const pdStudioSavedNote = channels => {
    const saved = pdChannelSaved();
    return (saved && !channels.some(c => c.value === saved))
      ? ' · 原记住的生图模型已不在工作室选项内（只保留 Seedream / Muse），已回退默认'
      : '';
  };
  const pdChannelSaved = () => {
    try { return localStorage.getItem(PD_CHANNEL_KEY) || ''; } catch (e) { return ''; }
  };
  const pdRememberChannel = v => {
    try { localStorage.setItem(PD_CHANNEL_KEY, v); } catch (e) {}
  };
  const pdChannelUsable = (c, paidAllowed, needsRef) => !!c && c.configured &&
    !(paidAllowed === false && c.provider !== 'muse') &&
    !(needsRef && !c.reference_image);
  const pdDefaultChannel = (channels, paidAllowed, needsRef) => {
    const saved = channels.find(c => c.value === pdChannelSaved());
    if (pdChannelUsable(saved, paidAllowed, needsRef)) return saved;
    return channels.find(c => c.provider === 'volcengine' &&
             pdChannelUsable(c, paidAllowed, needsRef)) ||
           channels.find(c => pdChannelUsable(c, paidAllowed, needsRef)) ||
           channels.find(c => c.provider === 'muse') || channels[0];
  };
  const pdChannelOptions = (channels, paidAllowed, needsRef) =>
    channels.map(c => {
      const why = !c.configured ? '（未配置 key）'
        : (paidAllowed === false && c.provider !== 'muse') ? '（未开通付费功能）'
        : (needsRef && !c.reference_image) ? '（不支持参考图）' : '';
      return { value: c.value, disabled: !!why,
        label: c.label + ' · ¥' + (c.price ?? 0) + '/张' + why };
    });
  const pdChannelOf = (channels, value) =>
    channels.find(c => c.value === value) || channels[0];
  const pdChannelBody = c => c.provider === 'muse'
    ? { suite: 'muse' }
    : { suite: 'api', provider: c.provider, model: c.model };
  const pdChannelCostText = (c, count) => c.provider === 'muse'
    ? 'Muse 队列 · ¥0（建 ' + count + ' 个任务，巡检生成回写后确认登记）'
    : c.label + ' · 同步生成 · 预计 ¥' + ((c.price || 0) * count).toFixed(2) +
      '（¥' + (c.price ?? 0) + '/张 × ' + count + ' 张，产品图复制原图不计费）';
  /* 确认框内通道下拉联动：切换实时更新副标题费用与确认按钮文案 */
  const pdBindChannelForm = (helpers, channels, count, subOf) => {
    const sel = helpers.el.querySelector('#cf_channel');
    if (!sel) return;
    const sync = () => {
      const c = pdChannelOf(channels, sel.value);
      helpers.setSub(subOf(c));
      helpers.setOkText(c.provider === 'muse' ? '建 Muse 任务' : '确认计费生成');
    };
    sel.onchange = sync; sync();
  };
  /* 未引用旧图折叠区（工作室④/节点④同源）：换剧本/换③后旧设定图
     不进主列表、不计缺图统计，默认收起；_vN 版本不单独成卡，只标
     版本数。清理整组移入 设定图/历史/未引用清理_<时间>/ 可找回，
     删除免费；被当前③引用的图后端拒绝清理。 */
  const pdUnreferencedHtml = d => {
    const list = (d && d.unreferenced) || [];
    if (!list.length) return '';
    const kindLabel = { character: '人物', scene: '场景首帧', prop: '道具',
                        product: '产品图（原图）', product_use: '产品使用图' };
    const fileCount = d.unreferenced_file_count ||
      list.reduce((n, a) => n + (a.file_count || 1), 0);
    return '<details style="margin-top:14px;border:1px dashed var(--line);' +
      'border-radius:10px;padding:10px 12px">' +
      '<summary style="cursor:pointer;font-size:13px;color:var(--txt2)">' +
      '🗂 未引用旧图（' + list.length + ' 张' +
      (fileCount > list.length ? '，含版本共 ' + fileCount + ' 个文件' : '') +
      '）· 未被当前③段提示词引用，不计入缺图统计，点开可清理</summary>' +
      '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 0">' +
      '<span class="hint" style="margin:0">多为换剧本/换段提示词后遗留；清理只是移入' +
      ' 设定图/历史/未引用清理_时间/ 备份，不直接抹除，可找回。</span>' +
      '<button class="btn btn-ghost btn-sm" data-pd-orphan-clean-all="1">' +
      '全部清理未引用旧图（' + list.length + ' 张）</button></div>' +
      '<div style="display:flex;flex-wrap:wrap;gap:10px">' + list.map(a =>
        '<div style="width:150px;display:flex;flex-direction:column;gap:4px;opacity:.85">' +
        '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
        encodeURIComponent(a.path) + '&v=' + (a.mtime || 0) + '-' + (a.size || 0) +
        '" target="_blank" title="' + esc(a.file) + '"><img src="/api/projects/' +
        encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
        '&v=' + (a.mtime || 0) + '-' + (a.size || 0) +
        '" style="width:150px;max-width:100%;aspect-ratio:4/3;object-fit:contain;' +
        'background:#111;border-radius:8px;display:block"></a>' +
        '<div class="hint" style="line-height:1.5">' + truncLine(a.file) +
        truncLine((kindLabel[a.kind] || a.kind) + ' · ' + a.name +
          ((a.versions && a.versions.length)
            ? ' · 含 ' + a.versions.length + ' 个版本文件' : '')) +
        truncLine('未被当前③引用', ';color:#e8c476') + '</div>' +
        '<button class="btn btn-ghost btn-sm" style="margin-top:auto" ' +
        'data-pd-orphan-del="' + esc(a.file) + '">删除这张旧图</button></div>'
      ).join('') + '</div></details>';
  };
  const bindPdUnreferenced = (box, d, ep, reloadFn) => {
    if (!box) return;
    const list = (d && d.unreferenced) || [];
    const cleanup = async (body, label) => {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/cleanup-unreferenced?ep=' + encodeURIComponent(ep),
        { method: 'POST', body: JSON.stringify(body) });
      notify(label + '：已清理 ' + r.cleaned_groups + ' 张（共 ' +
        r.cleaned_files + ' 个文件含版本），移入 ' + r.backup_dir + ' 可找回');
      if (reloadFn) await reloadFn();
    };
    box.querySelectorAll('[data-pd-orphan-del]').forEach(btn => {
      btn.onclick = async () => {
        const file = btn.dataset.pdOrphanDel;
        const a = list.find(x => x.file === file) || {};
        const ok = await appConfirm({ icon: '🗑️', title: '删除未引用旧图',
          okText: '确认清理', cancelText: '取消', danger: true,
          message: '清理「' + file + '」' +
            ((a.file_count || 1) > 1
              ? '及其 ' + ((a.file_count || 1) - 1) + ' 个版本文件' : '') +
            '？\n\n它未被当前③段提示词引用。文件移入 设定图/历史/未引用清理_时间/ 备份，不直接抹除，可找回。' });
        if (!ok) return;
        btn.disabled = true;
        try { await cleanup({ files: [file] }, '未引用旧图'); }
        catch (e) { notify('清理失败：' + e.message); btn.disabled = false; }
      };
    });
    const allBtn = box.querySelector('[data-pd-orphan-clean-all]');
    if (allBtn) allBtn.onclick = async () => {
      const fileCount = d.unreferenced_file_count ||
        list.reduce((n, a) => n + (a.file_count || 1), 0);
      const ok = await appConfirm({ icon: '🗑️', title: '全部清理未引用旧图',
        okText: '确认全部清理', cancelText: '取消', danger: true,
        message: '共 ' + list.length + ' 张未引用旧图（含版本共 ' + fileCount +
          ' 个文件）：\n' + list.map(a => a.file).join('、') +
          '\n\n全部移入 设定图/历史/未引用清理_时间/ 备份，不直接抹除，可找回。' +
          '被当前③引用的图不在清理范围。' });
      if (!ok) return;
      allBtn.disabled = true;
      try { await cleanup({ all: true }, '未引用旧图'); }
      catch (e) { notify('清理失败：' + e.message); allBtn.disabled = false; }
    };
  };
  /* 人物表入口（工作室①②④/节点④同源）：有表显示人数+来源，缺表
     显示缺表状态+补生成；查看五列表格，编辑结构化行（增删行）或
     Markdown 原文，保存写回来源文档，④提示词立即按新表组装。 */
  const charTableBanner = d => {
    const ct = (d && d.character_table) || {};
    const miss = ct.missing_characters || [];
    const incomplete = ct.incomplete_characters || [];
    const missEntries = ct.missing_look_entries || [];
    const needGen = miss.length || incomplete.length ||
      missEntries.length || !ct.found;
    const head = '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0">' +
      '<b>👥 人物表</b>' +
      (ct.found
        ? '<span class="hint" style="margin:0">共 ' + (ct.count || 0) + ' 人 · 来源：' +
          esc(ct.source_label || (ct.sources || []).join('、')) +
          (ct.parse_ok === false ? ' · ⚠ 原文解析不出人物行，可打开看原文修复' : '') + '</span>'
        : '<span class="hint" style="margin:0;color:#e8c476">还没有人物表，人物图年龄/发型/服装可能随机</span>') +
      '<button class="btn btn-ghost btn-sm" data-char-table-open="1">' +
      (ct.found ? '查看 / 编辑人物表' : '新建人物表') + '</button>' +
      (needGen
        ? '<button class="btn btn-primary btn-sm" data-char-table-gen="1">补生成人物表</button>' : '') +
      '</div>';
    const warnParts = [];
    if (miss.length) warnParts.push('缺人物表：' + miss.join('、') +
      ' 不在人物表里，人物图提示词仅来自段提示词线索');
    if (incomplete.length) warnParts.push('人物表缺年龄/造型：' +
      incomplete.join('、') + '（年龄/造型列为空，人物图长相服装可能随机）');
    if (missEntries.length) warnParts.push('缺分时期造型条目：' +
      missEntries.join('、'));
    const warn = warnParts.length
      ? '<div class="hint" style="color:#e8c476;margin:8px 0;line-height:1.6">⚠ ' +
        esc(warnParts.join('；')) +
        '。点上方「补生成人物表」只补年龄+造型（保留已有身份/性格，' +
        '生成独立人物表.md 不覆盖剧本），或「查看 / 编辑人物表」手动补；' +
        '补齐后已生成的人物图可能标过期需重新生成（费用另计，不自动重生）</div>'
      : '';
    const cp = (d && d.character_prompts) || {};
    const cpRow = '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0">' +
      '<b>🎭 人物差异化提示词</b><span class="hint" style="margin:0' +
      (cp.status === 'fresh' ? '' : ';color:#e8c476') + '">' +
      esc(cp.note || '按全剧风格+人物差异+剧情状态组装人物图提示词') + '</span>' +
      '<button class="btn btn-primary btn-sm" data-char-prompts-gen="1">' +
      (cp.status === 'fresh' ? '刷新差异化' : '重试生成') + '</button>' +
      (cp.status === 'fresh'
        ? '<button class="btn btn-ghost btn-sm" data-char-prompts-edit="1">查看 / 编辑</button>' : '') +
      '</div>';
    return head + warn + cpRow;
  };
  const openCharacterTable = async (ep, onDone) => {
    let view;
    try {
      view = await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/character-table?ep=' + encodeURIComponent(ep));
    } catch (e) { return notify('人物表加载失败：' + e.message + '（可重试）'); }
    const cols = [['name', '人物', 90], ['age', '年龄', 56],
      ['identity', '身份', 190], ['look', '造型', 300],
      ['personality', '性格/功能', 190]];
    let mode = view.parse_ok ? 'view' : (view.found ? 'raw' : 'edit');
    let rows = (view.characters || []).map(r => ({ ...r }));
    if (!rows.length) rows = [{ name: '', age: '', identity: '', look: '', personality: '' }];
    const el = document.createElement('div');
    el.className = 'modal on'; el.id = 'charTableModal';
    document.body.appendChild(el);
    const close = () => { document.removeEventListener('keydown', onKey, true); el.remove(); };
    const onKey = e => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey, true);
    el.onclick = e => { if (e.target === el) close(); };
    const collect = () => {
      el.querySelectorAll('[data-ct-row]').forEach(tr => {
        const i = Number(tr.dataset.ctRow);
        cols.forEach(([k]) => {
          const inp = tr.querySelector('[data-ct-col="' + k + '"]');
          if (inp) rows[i][k] = inp.value.trim();
        });
      });
      return rows.filter(r => Object.values(r).some(v => v));
    };
    const paint = () => {
      const lookHtml = v => esc(v || '').replace(/；/g, '；<br>');
      const table = '<div style="overflow:auto;max-height:56vh;border:1px solid var(--line);border-radius:10px">' +
        '<table style="border-collapse:collapse;width:100%;min-width:860px;font-size:12.5px">' +
        '<thead><tr>' + cols.map(([, label, w]) =>
          '<th style="text-align:left;padding:8px;border-bottom:1px solid var(--line);width:' + w + 'px">' + label + '</th>').join('') +
        (mode === 'edit' ? '<th style="width:64px;border-bottom:1px solid var(--line)"></th>' : '') +
        '</tr></thead><tbody>' +
        rows.map((r, i) => '<tr data-ct-row="' + i + '">' + cols.map(([k]) =>
          '<td style="padding:6px 8px;border-bottom:1px solid rgba(255,255,255,.05);vertical-align:top;line-height:1.55">' +
          (mode === 'edit'
            ? (k === 'name' || k === 'age'
              ? '<input class="input" data-ct-col="' + k + '" value="' + esc(r[k] || '') + '" style="width:100%;box-sizing:border-box">'
              : '<textarea class="input" data-ct-col="' + k + '" rows="3" style="width:100%;box-sizing:border-box;resize:vertical">' + esc(r[k] || '') + '</textarea>')
            : (k === 'look' ? lookHtml(r[k]) : esc(r[k] || ''))) + '</td>').join('') +
          (mode === 'edit'
            ? '<td style="padding:6px;border-bottom:1px solid rgba(255,255,255,.05);vertical-align:top">' +
              '<button class="btn btn-ghost btn-sm" data-ct-del="' + i + '">删除</button></td>' : '') +
          '</tr>').join('') + '</tbody></table></div>';
      const rawView = '<pre style="white-space:pre-wrap;max-height:56vh;overflow:auto;border:1px solid var(--line);' +
        'border-radius:10px;padding:12px;font-size:12.5px;line-height:1.6">' +
        esc(view.raw || '（无原文）') + '</pre>';
      const rawEdit = '<textarea class="input" id="ctRaw" rows="16" style="width:100%;box-sizing:border-box;' +
        'font-family:ui-monospace,Consolas,monospace">' +
        esc(view.raw || '## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n|  |  |  |  |  |') + '</textarea>' +
        '<div class="hint">原文编辑保存时会校验五列能解析出人物行；造型为空会提醒。</div>';
      el.innerHTML = '<div class="box" style="width:min(1020px,96vw);max-height:92vh;overflow:auto">' +
        '<h3>👥 人物表</h3><div class="sub">' +
        (view.found
          ? '共 ' + view.count + ' 人 · 来源：' + esc(view.source_label) +
            ' · 保存写回该文档' + (view.source === '人物表.md' ? '' : '（只替换人物表区块，不动剧本正文）') +
            '，写前备份历史'
          : '还没有人物表：填好保存将新建独立 人物表.md（不改剧本），④人物图提示词立即按新表组装') +
        '</div>' +
        ((view.warnings || []).length
          ? '<div class="hint" style="color:#e8c476">⚠ ' + view.warnings.map(esc).join('；') + '</div>' : '') +
        (mode === 'raw' ? rawView : mode === 'rawedit' ? rawEdit : table) +
        '<div class="cf-err" id="ctErr" style="display:none;margin-top:10px;padding:8px 11px;border-radius:8px;' +
        'font-size:12px;background:rgba(226,105,95,.10);border:1px solid rgba(226,105,95,.35);color:#f0b6b0"></div>' +
        '<div class="cf-actions" style="flex-wrap:wrap">' +
        (mode === 'edit'
          ? '<button class="btn btn-ghost" data-ct="add" style="margin-right:auto">＋ 增加人物</button>' : '') +
        '<button class="btn btn-ghost" data-ct="raw">' +
          (mode === 'raw' || mode === 'rawedit' ? '返回表格' : '看原文') + '</button>' +
        (mode !== 'edit' && mode !== 'rawedit'
          ? '<button class="btn btn-ghost" data-ct="rawedit">原文编辑</button>' : '') +
        '<button class="btn btn-ghost" data-ct="close">关闭</button>' +
        (((view.incomplete_characters || []).length || !view.found)
          ? '<button class="btn btn-primary" data-char-table-gen="1">补生成人物表</button>' : '') +
        (mode === 'view'
          ? '<button class="btn btn-primary" data-ct="edit">✏️ 编辑人物表</button>'
          : '<button class="btn btn-primary" data-ct="save">保存人物表</button>') +
        '</div></div>';
      const err = msg => {
        const b = el.querySelector('#ctErr');
        b.style.display = msg ? 'block' : 'none'; b.textContent = msg || '';
      };
      el.querySelectorAll('[data-ct-del]').forEach(b => b.onclick = () => {
        collect(); rows.splice(Number(b.dataset.ctDel), 1);
        if (!rows.length) rows = [{ name: '', age: '', identity: '', look: '', personality: '' }];
        paint();
      });
      el.querySelectorAll('[data-ct]').forEach(b => b.onclick = async () => {
        const act = b.dataset.ct;
        if (act === 'close') return close();
        if (act === 'add') {
          collect();
          rows.push({ name: '', age: '', identity: '', look: '', personality: '' });
          return paint();
        }
        if (act === 'edit') { mode = 'edit'; return paint(); }
        if (act === 'raw') { mode = (mode === 'raw' || mode === 'rawedit') ? 'view' : 'raw'; return paint(); }
        if (act === 'rawedit') { mode = 'rawedit'; return paint(); }
        if (act === 'save') {
          const payload = mode === 'rawedit'
            ? { raw_markdown: el.querySelector('#ctRaw').value }
            : { rows: collect() };
          if (payload.rows && payload.rows.some(r => !r.name))
            return err('有行没填人物名，请补上或删掉该行');
          if (payload.rows && payload.rows.some(r => !r.look) &&
              !(await appConfirm({ icon: '⚠️', title: '造型为空', okText: '仍要保存',
                message: '有人的造型是空的（发型/服装），人物图可能随机长相。仍要保存吗？' })))
            return;
          b.disabled = true; b.textContent = '保存中…';
          try {
            const r = await api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/character-table?ep=' + encodeURIComponent(ep),
              { method: 'PUT', body: JSON.stringify({ ...payload,
                source: view.source || null,
                expected_mtime: view.found ? view.mtime : null }) });
            close();
            notify('人物表已保存到 ' + r.source_label + '（共 ' + r.count + ' 人）' +
              (r.backup ? '，旧版备份 ' + r.backup : '') +
              ((r.stale_characters || []).length
                ? '；⚠ ' + r.stale_characters.join('、') + ' 的人物图已过期，请到④重新生成'
                : '；④人物图提示词已按新表组装'));
            if (onDone) await onDone();
          } catch (e) {
            b.disabled = false; b.textContent = '保存人物表';
            err(e.status === 409
              ? '保存冲突：人物表来源文档已被别处修改。关闭后重新打开人物表再编辑（当前输入未保存）。'
              : '保存失败：' + e.message);
          }
        }
      });
      bindCharTableGen(el, ep, async () => {
        close(); if (onDone) await onDone();
      });
    };
    paint();
  };
  const bindCharTableGen = (root, ep, onDone) => {
    root.querySelectorAll('[data-char-table-open]').forEach(btn => {
      if (btn.dataset.ctOpenBound) return;
      btn.dataset.ctOpenBound = '1';
      btn.onclick = () => openCharacterTable(ep, onDone);
    });
    root.querySelectorAll('[data-char-table-gen]').forEach(btn => {
      if (btn.dataset.ctBound) return;
      btn.dataset.ctBound = '1';
      btn.onclick = async () => {
        const label0 = btn.textContent;
        btn.disabled = true; btn.textContent = '预览中…';
        try {
          const base = '/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/character-table/generate?ep=' + encodeURIComponent(ep);
          const pv = await api(base, { method: 'POST',
            body: JSON.stringify({ preview: true }) });
          if (pv.suite !== 'muse' && pv.paid_allowed === false) {
            btn.disabled = false; btn.textContent = label0;
            return notify('该账号未开通付费功能，付费文本生成被拦截；切到 Muse 套可 ￥0 补生成人物表，或联系管理员开通');
          }
          const ok = await appConfirm({ icon: '👥', title: '补生成人物表',
            okText: '确认生成', cancelText: '取消',
            rows: [{ label: '模型', value: pv.model || '' },
              { label: '费用', value: pv.cost_note || '', tone: 'cost' },
              { label: '覆盖人物', value: (pv.characters || []).join('、') || '剧本全部人物' },
              ((pv.incomplete_characters || []).length
                ? { label: '重点补齐', value: '缺年龄/造型：' + pv.incomplete_characters.join('、') +
                    '（只补年龄+造型，保留已有身份/性格）' } : null),
              ((pv.missing_look_entries || []).length
                ? { label: '缺造型条目', value: pv.missing_look_entries.join('、') } : null),
              { label: '写回', value: (pv.target || '人物表.md') + '（独立补充文件，④优先读，不覆盖剧本）' },
              (pv.stale_note ? { label: '影响', value: pv.stale_note } : null)
            ].filter(Boolean) });
          if (!ok) { btn.disabled = false; btn.textContent = label0; return; }
          btn.textContent = pv.suite === 'muse' ? '建任务中…' : '生成中…';
          const r = await api(base, { method: 'POST',
            body: JSON.stringify({ confirm: pv.suite !== 'muse' }) });
          notify(r.status === 'muse_task'
            ? (r.deduped ? '已有补生成人物表任务在排队/生成中（' + r.task_id + '），不重复建；巡检回写后刷新④'
                          : '已建 Muse 人物表任务 ' + r.task_id + '，巡检回写后刷新④，人物图提示词自动带人物表')
            : '人物表已生成：' + r.target + '，刷新④后人物图提示词带年龄/造型'
              + (r.stale_note ? '；' + r.stale_note : '')
              + (r.warning ? '。⚠️ ' + r.warning : ''));
          if (onDone) await onDone();
        } catch (e) {
          notify('补生成人物表失败：' + e.message + retrySuffix(e.message));
          btn.disabled = false; btn.textContent = label0;
        }
      };
    });
  };
  const bindCharPrompts = (root, ep, onDone, d) => {
    /* 默认自动差异化：进④缓存缺失/过期自动触发，无需点按钮。
       Muse 直接建 ¥0 任务；付费弹一次确认（含文本费），取消后
       本会话不再弹（回落固定模板已标注，可点重试生成）。
       同项目+集+源哈希只自动尝试一次，防渲染循环重复调用。 */
    const cpAuto = (d && d.character_prompts) || {};
    const hasChar = ((d && d.assets) || []).some(
      a => a.kind === 'character' && !a.prompt_manual_locked);
    /* 取消口径：本会话同项目不再弹（sessionStorage，刷新不重弹；
       不按源哈希，剧本小修也不重弹）。确认过一次后端记长期
       授权，之后自动刷新直接生成不再弹确认。 */
    const cpCancelKey = 'cpAutoCancelled|' + PID + '|' + ep;
    let cpCancelled = false;
    try { cpCancelled = sessionStorage.getItem(cpCancelKey) === '1'; } catch (e) {}
    if (d && hasChar && cpAuto.status && cpAuto.status !== 'fresh' && !cpCancelled) {
      window.__cpAutoTried = window.__cpAutoTried || {};
      const key = PID + '|' + ep + '|' + (cpAuto.source_hash || cpAuto.status);
      if (!window.__cpAutoTried[key]) {
        window.__cpAutoTried[key] = 1;
        setTimeout(async () => {
          try {
            const base = '/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/character-prompts/generate?ep=' + encodeURIComponent(ep);
            const pv = await api(base, { method: 'POST',
              body: JSON.stringify({ preview: true }) });
            if (pv.suite !== 'muse' && !pv.auto_approved) {
              if (pv.paid_allowed === false) {
                return notify('差异化提示词自动生成：该账号未开通付费功能，人物图暂回落固定模板；切 Muse 套可 ¥0 自动生成');
              }
              const ok = await appConfirm({ icon: '🎭', title: '自动生成人物差异化提示词',
                okText: '确认生成', cancelText: '先不用',
                rows: [{ label: '模型', value: pv.model || '' },
                  { label: '费用', value: (pv.cost_note || '') + '；缓存后不再收', tone: 'cost' },
                  { label: '覆盖人物图', value: (pv.characters || []).join('、') },
                  { label: '说明', value: '默认自动：全剧风格+人物差异+剧情状态，避免同风格同脸；已有图不自动重生。取消则回落固定模板，可点「重试生成」' }] });
              if (!ok) {
                try { sessionStorage.setItem(cpCancelKey, '1'); } catch (e) {}
                return notify('已取消自动生成差异化提示词，本会话不再提示，人物图回落固定模板（已标注），可点「重试生成」');
              }
            }
            const r = await api(base, { method: 'POST',
              body: JSON.stringify({ confirm: pv.suite !== 'muse' }) });
            notify(r.status === 'muse_task'
              ? '差异化提示词已自动建 Muse 任务 ' + r.task_id + ' ¥0，巡检回写后自动生效'
              : '差异化提示词已自动生成，人物图提示词按三层组装，可小批重生验证');
            if (onDone) await onDone();
          } catch (e) {
            notify('差异化提示词自动生成失败：' + e.message + '；人物图回落固定模板（已标注），可点「重试生成」');
          }
        }, 300);
      }
    }
    root.querySelectorAll('[data-char-prompts-gen]').forEach(btn => {
      if (btn.dataset.cpBound) return;
      btn.dataset.cpBound = '1';
      btn.onclick = async () => {
        const label0 = btn.textContent;
        btn.disabled = true; btn.textContent = '预览中…';
        try {
          const base = '/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/character-prompts/generate?ep=' + encodeURIComponent(ep);
          const pv = await api(base, { method: 'POST',
            body: JSON.stringify({ preview: true }) });
          if (pv.suite !== 'muse' && pv.paid_allowed === false) {
            btn.disabled = false; btn.textContent = label0;
            return notify('该账号未开通付费功能，付费文本生成被拦截；切到 Muse 套可 ¥0 生成差异化提示词');
          }
          const ok = await appConfirm({ icon: '🎭', title: '生成差异化提示词',
            okText: '确认生成', cancelText: '取消',
            rows: [{ label: '模型', value: pv.model || '' },
              { label: '费用', value: pv.cost_note || '', tone: 'cost' },
              { label: '覆盖人物图', value: (pv.characters || []).join('、') },
              { label: '说明', value: '全剧风格DNA+人物差异互斥+剧情状态；已有图不自动重生，生成后单张/小批重生验证' }] });
          if (!ok) { btn.disabled = false; btn.textContent = label0; return; }
          btn.textContent = pv.suite === 'muse' ? '建任务中…' : '生成中…';
          const r = await api(base, { method: 'POST',
            body: JSON.stringify({ confirm: pv.suite !== 'muse' }) });
          try { sessionStorage.removeItem('cpAutoCancelled|' + PID + '|' + ep); } catch (e) {}
          notify(r.status === 'muse_task'
            ? '已建 Muse 差异化提示词任务 ' + r.task_id + '，巡检回写后刷新④'
            : '差异化提示词已生成，刷新④后人物图提示词按三层组装，可小批重生验证');
          if (onDone) await onDone();
        } catch (e) {
          notify('生成差异化提示词失败：' + e.message + '；人物图继续回落固定模板（已标注），可重试');
          btn.disabled = false; btn.textContent = label0;
        }
      };
    });
    root.querySelectorAll('[data-char-prompts-edit]').forEach(btn => {
      if (btn.dataset.cpEditBound) return;
      btn.dataset.cpEditBound = '1';
      btn.onclick = async () => {
        try {
          const cur = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/character-prompts?ep=' + encodeURIComponent(ep));
          const v = await appForm({ title: '查看 / 编辑差异化提示词', icon: '🎭',
            sub: '保存即生效；style_dna 为全剧风格，prompts 每人 difference/state/negative',
            okText: '保存',
            fields: [
              { key: 'style_dna', label: '全剧风格DNA（JSON）', type: 'textarea',
                value: JSON.stringify(cur.style_dna || {}, null, 2) },
              { key: 'prompts', label: '人物差异（JSON）', type: 'textarea',
                value: JSON.stringify(cur.prompts || {}, null, 2) },
            ] });
          if (!v) return;
          await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/character-prompts?ep=' + encodeURIComponent(ep),
            { method: 'PUT', body: JSON.stringify({
              style_dna: JSON.parse(v.style_dna), prompts: JSON.parse(v.prompts) }) });
          notify('差异化提示词已保存，④人物图提示词已按新版组装');
          if (onDone) await onDone();
        } catch (e) { notify('保存失败：' + e.message + '（JSON 格式请核对）'); }
      };
    });
  };
  /* ④提示词双框（工作室/节点/批量/卡片共用）：固定框只读可
     展开（画风硬约束/三视图/空镜/负向等系统组装），差异框
     可编辑（本图具体内容，改后手动锁定），底部拼接全文预览
     只读且随差异框实时更新，提交与预览逐字一致。 */
  const pdPromptParts = a => (a && a.prompt_parts) || {
    fixed: (a && a.prompt_fixed) || '',
    variable: (a && a.prompt_variable) || '',
    system_variable: (a && a.prompt_system_variable) || '',
    full: (a && a.prompt_full) || (a && a.prompt) || '',
    manual_locked: !!(a && a.prompt_manual_locked) };
  const pdDualFields = (prefix, a, opts) => {
    const o = opts || {};
    const parts = pdPromptParts(a);
    const tag = o.fileLabel ? ' · ' + a.file : '';
    const lockedTag = parts.manual_locked ? '（已手动修改·锁定）' : '';
    return [
      { key: prefix + '_fixed', type: 'textarea', readonly: true,
        collapsed: true, open: !o.collapseFixed, rows: 6,
        summary: '展开固定框（系统自动添加，只读）',
        label: '① 固定框（系统自动添加，只读）' + tag,
        value: parts.fixed || '',
        hint: '画风硬约束/规格/负向等系统组装，生成时自动带入，不用改' },
      { key: prefix + '_variable', type: 'textarea', rows: 5,
        label: '② 差异框（本图具体内容，可改）' + tag + lockedTag,
        value: parts.variable || '',
        placeholder: '补充本图具体内容：人物年龄/发型/服装、场景环境陈设、道具材质形状等',
        hint: parts.manual_locked
          ? '已手动修改并锁定：系统重新汇总不覆盖；改回系统内容或点恢复汇总解除'
          : '改后即手动锁定，系统重新汇总不覆盖，可一键恢复系统汇总' },
      ...(o.instructionKey ? [{ key: o.instructionKey,
        label: '修改意见（可选，最高优先级）', type: 'textarea', rows: 3,
        placeholder: '如：不要有人物 / 换成夜景 / 服装改红色' }] : []),
      { key: prefix + '_full', type: 'textarea', readonly: true, rows: 6,
        label: '拼接后完整提示词预览（只读，提交与此逐字一致）' + tag,
        value: parts.full || '',
        previewOf: { fixed: prefix + '_fixed',
                     variable: prefix + '_variable',
                     instruction: o.instructionKey || '' } },
    ];
  };
  const pdAssetPromptBtns = a => (a.kind === 'product' ? '' :
    '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;' +
    'padding-right:4px" data-pd-asset-prompt="' + esc(a.file) +
    '" title="查看/编辑提示词双框：固定框只读，差异框可改并锁定">' +
    (a.prompt_manual_locked ? '✎ 提示词' : '提示词') + '</button>');
  const pdAssetPromptRestoreBtn = a =>
    (a.kind !== 'product' && a.prompt_manual_locked)
      ? '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;' +
        'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;' +
        'padding-left:4px;padding-right:4px" data-pd-asset-prompt-restore="' +
        esc(a.file) + '" title="差异框已手动修改并锁定；清除锁定，' +
        '恢复系统汇总">恢复汇总（差异框已手动修改）</button>' : '';
  const bindAssetPromptCards = (root, ep, onDone) => {
    if (!root) return;
    const base = '/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/assets/prompt-manual';
    const qs = '?ep=' + encodeURIComponent(ep);
    root.querySelectorAll('[data-pd-asset-prompt-restore]').forEach(btn => {
      if (btn.dataset.pdPromptBound) return;
      btn.dataset.pdPromptBound = '1';
      btn.onclick = async () => {
        const file = btn.dataset.pdAssetPromptRestore;
        if (!(await appConfirm({ icon: '↩', title: '恢复系统汇总',
            msg: file + ' 的差异框将清除手动锁定，恢复当前系统汇总提示词。继续吗？',
            okText: '恢复汇总' }))) return;
        btn.disabled = true;
        try {
          await api(base + '/clear' + qs, { method: 'POST',
            body: JSON.stringify({ file }) });
          notify('已恢复系统汇总：' + file);
          if (onDone) await onDone();
        } catch (e) {
          notify('恢复失败：' + e.message); btn.disabled = false;
        }
      };
    });
    root.querySelectorAll('[data-pd-asset-prompt]').forEach(btn => {
      if (btn.dataset.pdPromptBound) return;
      btn.dataset.pdPromptBound = '1';
      btn.onclick = async () => {
        const file = btn.dataset.pdAssetPrompt;
        btn.disabled = true;
        try {
          const d = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets?ep=' + encodeURIComponent(ep));
          const a = (d.assets || []).find(x => x.file === file);
          if (!a) return notify('清单里没有 ' + file + '，刷新后再试');
          const parts = pdPromptParts(a);
          const v = await appForm({
            title: '提示词双框 · ' + file, icon: '🖼',
            sub: (parts.manual_locked
              ? '已手动修改并锁定，系统重新汇总不覆盖；'
              : '当前为系统汇总；') +
              '保存只锁定差异框，不生成不计费',
            okText: '保存并锁定',
            fields: pdDualFields('prompt', a, {}),
            extraAction: parts.manual_locked ? {
              label: '恢复系统汇总',
              onClick: async helpers => {
                await api(base + '/clear' + qs, { method: 'POST',
                  body: JSON.stringify({ file }) });
                notify('已恢复系统汇总：' + file);
                helpers.close({ restored: true });
                if (onDone) await onDone();
              } } : undefined,
          });
          if (!v || v.restored) return;
          const variable = (v.prompt_variable || '').trim();
          if (!variable) return notify('差异框不能为空，未保存');
          if (variable === String(parts.system_variable || '').trim()) {
            await api(base + '/clear' + qs, { method: 'POST',
              body: JSON.stringify({ file }) });
            notify('与系统汇总一致，已解除手动锁定：' + file);
          } else {
            await api(base + qs, { method: 'PUT',
              body: JSON.stringify({ file, variable }) });
            notify('差异框已保存并手动锁定：' + file +
              '，系统汇总不覆盖，可点恢复汇总');
          }
          if (onDone) await onDone();
        } catch (e) { notify('提示词保存失败：' + e.message); }
        finally { btn.disabled = false; }
      };
    });
  };
  /* 单行截断（长文件名/类别行）：省略号兜底，全名靠 title */
  const truncLine = (text, extra) =>
    '<div title="' + esc(text) + '" style="max-width:150px;overflow:hidden;text-overflow:ellipsis;' +
    'white-space:nowrap' + (extra || '') + '">' + esc(text) + '</div>';
  /* ④设定图卡紧凑信息（工作室/节点同源）：文件名1行 + 类别/来源1行 +
     警告合并1行；来源段全量/一致性锚点/上传提示/警告全文进 title 悬停，
     信息不丢。已就绪不占行，状态行只报排队/生成中/失败。 */
  const assetCardMeta = (a, kindText) => {
    const segShort = (a.segments && a.segments.length)
      ? '③段' + a.segments.slice(0, 3).join('、') +
        (a.segments.length > 3 ? '…' : '') : '';
    const detail = [a.file, kindText,
      (a.segments && a.segments.length)
        ? '来源：③段' + a.segments.join('、') + '引用' +
          (a.source ? '（' + a.source + '）' : '') : '',
      a.consistency_note || '',
      a.library_auto_linked
        ? '来源：素材库自动关联（' + (a.library_matched_by || '') + '）' +
          (a.library_source ? '\n素材库原图：' + a.library_source : '')
        : '',
      (!a.exists && a.library_match === 'ambiguous')
        ? '素材库多张同名/同词干待选：\n' +
          (a.library_candidates || []).join('\n') : '',
      (!a.exists && a.library_match === 'none')
        ? '素材库未匹配到同名/同词干图片，待选图或生成' : '',
      '上传任意图片，自动按此名对应：' + a.file].filter(Boolean).join('\n');
    const warns = [
      a.prompt_manual_locked
        ? ['✎已手动修改', '差异框已手动修改并锁定，系统重新汇总不覆盖；点「恢复汇总」回到系统提示词']
        : null,
      a.style_stale ? ['⚠旧画风', '⚠ 旧画风·已过期，重新生成走当前画风'] : null,
      a.reference_stale
        ? ['⚠首套已更新', '⚠ 首套造型图已更新，本套需按新首套重新生成保同一张脸']
        : a.character_table_stale
          ? ['⚠人物表过期', '⚠ 人物表已更新·人物图过期，重新生成走新表'] : null,
      a.skip_generate ? ['🚫不生成', '已标记不生成：批量跳过不扣费，⑤降级文字描述，可恢复生成'] : null,
      a.prompt_note ? [(a.prompt_incomplete ? '⛔' : '⚠') + '提示词',
        (a.prompt_incomplete ? '⛔ ' : '⚠ ') + a.prompt_note] : null,
      (!a.exists && a.library_match === 'ambiguous')
        ? ['⚠素材库待选', '⚠ 素材库多张同名/同词干图片待选：' +
           (a.library_candidates || []).join('、')] : null,
      (!a.exists && a.library_match === 'none')
        ? ['素材库未匹配·待选', '素材库未匹配到同名/同词干图片，待选图或生成'] : null,
    ].filter(Boolean);
    return '<div title="' + esc(detail) + '" style="max-width:150px;overflow:hidden;' +
      'text-overflow:ellipsis;white-space:nowrap;user-select:text;font-weight:600;' +
      'color:var(--txt)">' + esc(a.file) + '</div>' +
      truncLine([kindText, segShort].filter(Boolean).join(' · ')) +
      (a.library_auto_linked
        ? '<div title="' + esc('来源：素材库自动关联' +
            (a.library_source ? '（' + a.library_source + '）' : '')) +
          '" style="max-width:150px;overflow:hidden;text-overflow:ellipsis;' +
          'white-space:nowrap;color:#7fd08c">🗂 素材库自动关联</div>'
        : '') +
      (warns.length
        ? '<div title="' + esc(warns.map(w => w[1]).join('\n')) +
          '" style="max-width:150px;overflow:hidden;text-overflow:ellipsis;' +
          'white-space:nowrap;color:' +
          (a.prompt_incomplete ? '#ff8a8e;font-weight:600' : '#e8c476') + '">' +
          esc(warns.map(w => w[0]).join(' · ')) + '</div>'
        : '');
  };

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
      await api('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/segments/' + s.index + '/select?ep=' +
        encodeURIComponent((scope && scope._segEp) || 'EP001'),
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
      extraAction: { label: '同步段头到分镜秒数', onClick: async h => {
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
            '点左下「同步段头到分镜秒数」同步后核对新费用再确认，或改短分镜到' +
            header + 's 内。';
        const mm = seg.duration_mismatch;
        if (syncedSeconds == null && mm && mm.blocking &&
            (mm.kinds || []).includes('span'))
          return '⛔ ' + mm.message +
            '（点左下「同步段头到分镜秒数」可重排起止）';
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
    const fetchFresh = () => api('/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/segments?ep=' + encodeURIComponent(ep));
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
            const r = await api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/segments/' + idx + '/mount-optional?ep=' +
              encodeURIComponent(scope._segEp || 'EP001'),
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
            const r = await api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/segments/' + idx + '/recover-provider?ep=' +
              encodeURIComponent(scope._segEp || 'EP001'),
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
            await api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/segments/' + idx + '/resolve-unknown?ep=' +
              encodeURIComponent(scope._segEp || 'EP001'),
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
  const downloadSelectedSegs = async (segments, ep) => {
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
      '/product-drama/segments/download-zip?ep=' + encodeURIComponent(ep);
  };

  /* =========================================================
     统一确认框：替掉浏览器原生确认弹窗（那玩意儿是浏览器 chrome，
     跟这套深色 UI 完全不搭，也无法换按钮文案）
     ========================================================= */
  let _cfStyleDone = false;
  function _ensureConfirmStyle() {
    if (_cfStyleDone) return;
    _cfStyleDone = true;
    const s = document.createElement('style');
    s.textContent = `
      #appConfirm .box,#appForm .box{padding:22px 22px 18px}
      #appConfirm .box{width:min(500px,100%)}
      #appConfirm h3,#appForm h3{font-size:16px;font-weight:650;margin-bottom:4px}
      #appConfirm .sub,#appForm .sub{font-size:12px;color:var(--txt2);margin-bottom:14px;
        line-height:1.65;padding:8px 11px;border-radius:9px;
        background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.06)}
      #appConfirm .cf-msg{font-size:13px;line-height:1.7;color:var(--txt);white-space:pre-wrap}
      .cf-rows{display:flex;flex-direction:column;gap:2px;margin:4px 0 2px;
        background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);
        border-radius:12px;padding:8px 12px}
      .cf-row{display:grid;grid-template-columns:88px minmax(0,1fr);gap:12px;
        padding:6px 0;font-size:13px;line-height:1.6;align-items:start}
      .cf-row+.cf-row{border-top:1px solid rgba(255,255,255,.05)}
      .cf-row .cf-k{color:var(--txt2);font-size:12px;padding-top:1px;white-space:nowrap}
      .cf-row .cf-v{color:var(--txt);word-break:break-word;min-width:0}
      .cf-row .cf-v.cf-trunc{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .cf-row.cf-cost .cf-v{color:#ffd08a;font-weight:600}
      .cf-note{margin-top:10px;padding:9px 12px;border-radius:10px;font-size:12.5px;
        line-height:1.65;color:var(--txt2);background:rgba(120,160,255,.08);
        border:1px solid rgba(120,160,255,.22);white-space:pre-wrap;word-break:break-word}
      .cf-note.cf-warn{color:#f5c98a;background:rgba(245,179,1,.08);
        border-color:rgba(245,179,1,.30)}
      .cf-note.cf-danger-note{color:#f0b6b0;background:rgba(226,105,95,.10);
        border-color:rgba(226,105,95,.35)}
      @media (max-width:560px){
        #appConfirm .box,#appForm .box{padding:18px 16px 14px}
        .cf-row{grid-template-columns:72px minmax(0,1fr);gap:9px}
        .cf-actions{flex-wrap:wrap}
        .cf-actions .btn{flex:1 1 auto}
      }
      #appConfirm .cf-detail{margin-top:10px;padding:9px 11px;border-radius:9px;font-size:11.5px;line-height:1.6;
        background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.07);color:var(--txt2);
        max-height:132px;overflow:auto;word-break:break-word}
      /* .cf-actions 两套弹窗共用，不能只挂在 #appConfirm 上，否则表单弹窗的按钮会跑到左边 */
      .cf-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:18px}
      .cf-actions .btn{min-height:44px;padding:10px 22px;font-size:14px;font-weight:600;border-radius:10px}
      #appConfirm .cf-danger{background:linear-gradient(135deg,#e5484d,#c93b40);color:#fff}
      #appConfirm .cf-danger:hover{filter:brightness(1.08)}
      #appConfirm .btn:focus-visible,#appForm .btn:focus-visible{
        outline:2px solid rgba(140,175,255,.35);outline-offset:2px}
      #appConfirm .cf-danger:focus-visible{outline-color:rgba(229,72,77,.45)}
    `;
    document.head.appendChild(s);
  }

  /* 确认框结构化信息行：rows=[{label,value,tone:'cost'|''}] 渲染标签-值两列；
     长值（路径/文件名）单行截断、悬停 title 看全。message 里「标签：值」行
     自动结构化（旧调用不用改），⚠/⛔ 行进警告色块，其余行进说明色块。 */
  function _cfRowHtml(r) {
    const v = String(r.value == null ? '' : r.value);
    const trunc = r.trunc || v.length > 52;
    return '<div class="cf-row' + (r.tone === 'cost' ? ' cf-cost' : '') + '">' +
      '<span class="cf-k">' + esc(r.label) + '</span>' +
      '<span class="cf-v' + (trunc ? ' cf-trunc' : '') + '"' +
      (trunc ? ' title="' + esc(v) + '"' : '') + '>' + esc(v) + '</span></div>';
  }
  function _cfRowsHtml(rows) {
    const list = (rows || []).filter(r => r && r.label && String(r.value == null ? '' : r.value) !== '');
    return list.length ? '<div class="cf-rows">' + list.map(_cfRowHtml).join('') + '</div>' : '';
  }
  function _cfMessageHtml(message) {
    const lines = String(message || '').split('\n').map(x => x.trim()).filter(Boolean);
    if (!lines.length) return '';
    let html = '', rows = [];
    const flush = () => { html += _cfRowsHtml(rows); rows = []; };
    lines.forEach(ln => {
      const m = ln.match(/^([^\s：:，。；、⚠⛔]{2,14}(?:（[^）]{1,10}）)?)[：:]\s*(.+)$/);
      if (/^[⚠⛔]/.test(ln)) {
        flush();
        html += '<div class="cf-note ' + (ln.startsWith('⛔') ? 'cf-danger-note' : 'cf-warn') +
          '">' + esc(ln) + '</div>';
      } else if (m) {
        rows.push({ label: m[1], value: m[2],
          tone: /费用|总价|价格|预计|预估/.test(m[1]) ? 'cost' : '' });
      } else {
        flush();
        html += '<div class="cf-note">' + esc(ln) + '</div>';
      }
    });
    flush();
    return html;
  }

  /**
   * 应用内确认框。用法：const ok = await appConfirm({title, message, okText, danger});
   * 支持 rows 结构化信息行、note 说明色块；Enter 确认 / Esc 取消 / 点遮罩取消。
   */
  function _appConfirmOnce(opts) {
    const o = Object.assign({
      title: '确认操作', sub: '', message: '', detail: '',
      okText: '确定', cancelText: '取消', danger: false, icon: '⚠️'
    }, opts || {});
    _ensureConfirmStyle();
    return new Promise(resolve => {
      const prevFocus = document.activeElement;
      const el = document.createElement('div');
      el.className = 'modal on';
      el.id = 'appConfirm';
      el.innerHTML = '<div class="box">' +
        '<h3>' + o.icon + ' ' + esc(o.title) + '</h3>' +
        (o.sub ? '<div class="sub">' + esc(o.sub) + '</div>' : '') +
        _cfRowsHtml(o.rows) +
        (o.message ? _cfMessageHtml(o.message) : '') +
        (o.note ? '<div class="cf-note' + (o.danger ? ' cf-warn' : '') + '">' +
          esc(o.note) + '</div>' : '') +
        (o.detail ? '<div class="cf-detail">' + esc(o.detail) + '</div>' : '') +
        '<div class="cf-actions">' +
          (o.extraAction ? '<button class="btn btn-ghost" data-cf="extra" style="margin-right:auto">' +
            esc(o.extraAction.label) + '</button>' : '') +
          (o.hideCancel ? '' : '<button class="btn btn-ghost" data-cf="0">' + esc(o.cancelText) + '</button>') +
          '<button class="btn ' + (o.danger ? 'cf-danger' : 'btn-primary') + '" data-cf="1">' + esc(o.okText) + '</button>' +
        '</div></div>';
      document.body.appendChild(el);

      const okBtn = el.querySelector('[data-cf="1"]');
      let settled = false;
      const finish = (v) => {
        if (settled) return;
        settled = true;
        document.removeEventListener('keydown', onKey, true);
        el.remove();
        if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) {} }
        resolve(v);
      };
      const onKey = (e) => {
        if (e.key === 'Escape') { e.preventDefault(); finish(false); }
        else if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      };
      el.querySelectorAll('[data-cf]').forEach(b => {
        b.onclick = () => finish(b.dataset.cf === 'extra' ? 'extra' : b.dataset.cf === '1');
      });
      el.onclick = (e) => { if (e.target === el) finish(false); };
      document.addEventListener('keydown', onKey, true);
      setTimeout(() => { try { okBtn.focus(); } catch (e) {} }, 30);
    });
  }


  /**
   * 应用内表单弹窗：替掉原生 prompt 链（新建项目原来要连点 4 次 prompt）。
   * const v = await appForm({title, fields:[{key,label,type,value,placeholder,hint,options}], validate});
   * 返回字段对象；取消返回 null。
   */
  function _appFormOnce(opts) {
    const o = Object.assign({ title: '填写信息', icon: '✏️', sub: '', okText: '确定', cancelText: '取消', fields: [] }, opts || {});
    _ensureConfirmStyle();
    if (!document.getElementById('appFormStyle')) {
      const s = document.createElement('style');
      s.id = 'appFormStyle';
      s.textContent = `
        #appForm .box{width:min(520px,100%)}
        #appForm .cf-field{margin-top:12px}
        #appForm .cf-field label{display:block;font-size:11.5px;color:var(--txt2);margin-bottom:5px}
        #appForm .cf-field .input,#appForm .cf-field select{width:100%;box-sizing:border-box;
          background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:9px 11px;
          color:var(--txt);font-size:13px;font-family:inherit;outline:none}
        #appForm .cf-field .input::placeholder{color:rgba(255,255,255,.22)}
        #appForm .cf-field .input:focus,#appForm .cf-field select:focus{border-color:rgba(140,175,255,.55)}
        #appForm .cf-hint{font-size:11px;color:var(--txt3);margin-top:4px}
        #appForm .cf-imgs{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
        #appForm .cf-img{position:relative;aspect-ratio:4/3;border-radius:8px;overflow:hidden;
          border:2px solid transparent;background:#0f1216;cursor:pointer}
        #appForm .cf-img img{width:100%;height:100%;object-fit:contain;display:block}
        #appForm .cf-img.on{border-color:rgba(140,175,255,.9)}
        #appForm .cf-img span{position:absolute;left:0;right:0;bottom:0;font-size:10px;padding:2px 4px;
          background:rgba(0,0,0,.66);color:#cfd6e0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
        #appForm .cf-img .tick{position:absolute;top:4px;right:4px;width:16px;height:16px;border-radius:50%;
          background:#4a7dff;color:#fff;font-size:11px;display:none;place-items:center}
        #appForm .cf-img.on .tick{display:grid}
        #appForm .cf-err{display:none;position:sticky;bottom:56px;z-index:3;margin-top:12px;padding:8px 11px;border-radius:8px;font-size:12px;
          background:rgba(226,105,95,.10);border:1px solid rgba(226,105,95,.35);color:#f0b6b0}
        #appForm .cf-actions{position:sticky;bottom:-18px;background:#12151a;padding:12px 0 2px;
          margin-top:16px;z-index:2}
      `;
      document.head.appendChild(s);
    }
    return new Promise(resolve => {
      const prevFocus = document.activeElement;
      const el = document.createElement('div');
      el.className = 'modal on';
      el.id = 'appForm';
      const body = o.fields.map(f => {
        const id = 'cf_' + f.key;
        let ctrl;
        if (f.type === 'images') {
          // 缩略图单选：登记实景时直接从已上传的图里挑，比让人手打文件名靠谱
          ctrl = '<div class="cf-imgs" id="' + id + '" data-value="' + esc(f.value || '') + '">' +
            (f.options || []).map(op =>
              '<div class="cf-img' + (op.value === f.value ? ' on' : '') + '" data-v="' + esc(op.value) + '">' +
                '<img src="' + esc(op.url || '') + '" alt="" loading="lazy">' +
                '<div class="tick">✓</div>' +
                '<span>' + esc(op.label || op.value) + '</span>' +
              '</div>').join('') + '</div>';
        } else if (f.type === 'textarea') {
          const pv = f.previewOf
            ? ' data-pv-fixed="cf_' + esc(f.previewOf.fixed || '') +
              '" data-pv-variable="cf_' + esc(f.previewOf.variable || '') +
              '" data-pv-instruction="cf_' +
              esc(f.previewOf.instruction || '') + '"' : '';
          ctrl = '<textarea class="input" id="' + id + '" rows="' +
            (f.rows || 5) + '"' + (f.readonly ? ' readonly' : '') + pv +
            ' placeholder="' + esc(f.placeholder || '') + '">' +
            esc(f.value || '') + '</textarea>';
          if (f.collapsed) {
            ctrl = '<details' + (f.open ? ' open' : '') +
              '><summary style="cursor:pointer;font-size:12px;' +
              'color:var(--txt2)">' + esc(f.summary || '展开查看') +
              '</summary>' + ctrl + '</details>';
          }
        } else if (f.type === 'select') {
          ctrl = '<select id="' + id + '">' + (f.options || []).map(op =>
            '<option value="' + esc(op.value) + '"' + (op.value === f.value ? ' selected' : '') +
            (op.disabled ? ' disabled' : '') + '>' + esc(op.label) + '</option>'
          ).join('') + '</select>';
        } else {
          ctrl = '<input class="input" id="' + id + '" type="' + (f.type || 'text') + '" value="' + esc(f.value || '') +
            '" placeholder="' + esc(f.placeholder || '') + '"' + (f.type === 'number' ? ' min="1" max="300"' : '') + '>';
        }
        return '<div class="cf-field"><label for="' + id + '">' + esc(f.label) + '</label>' + ctrl +
          (f.hint ? '<div class="cf-hint">' + esc(f.hint) + '</div>' : '') + '</div>';
      }).join('');
      el.innerHTML = '<div class="box">' +
        '<h3>' + o.icon + ' ' + esc(o.title) + '</h3>' +
        (o.sub ? '<div class="sub">' + esc(o.sub) + '</div>' : '') +
        '<div class="cf-rows-slot">' + _cfRowsHtml(o.rows) + '</div>' +
        body +
        '<div class="cf-err" id="cfErr"></div>' +
        '<div class="cf-actions">' +
          (o.extraAction ? '<button class="btn btn-ghost" data-cf="extra" style="margin-right:auto">' +
            esc(o.extraAction.label) + '</button>' : '') +
          '<button class="btn btn-ghost" data-cf="0">' + esc(o.cancelText) + '</button>' +
          '<button class="btn btn-primary" data-cf="1">' + esc(o.okText) + '</button>' +
        '</div></div>';
      document.body.appendChild(el);

      const errBox = el.querySelector('#cfErr');
      const collect = () => {
        const v = {};
        o.fields.forEach(f => {
          const n = el.querySelector('#cf_' + f.key);
          if (f.type === 'images') v[f.key] = ((n && n.dataset.value) || '').trim();
          else v[f.key] = n ? n.value.trim() : '';
        });
        return v;
      };
      // 缩略图点选
      el.querySelectorAll('.cf-imgs').forEach(box => {
        box.addEventListener('click', ev2 => {
          const cell = ev2.target.closest('.cf-img');
          if (!cell) return;
          box.querySelectorAll('.cf-img').forEach(c => c.classList.remove('on'));
          cell.classList.add('on');
          box.dataset.value = cell.dataset.v;
        });
      });
      let settled = false;
      const finish = (val) => {
        if (settled) return;
        settled = true;
        document.removeEventListener('keydown', onKey, true);
        el.remove();
        if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) {} }
        resolve(val);
      };
      const submit = () => {
        const v = collect();
        const msg = typeof o.validate === 'function' ? o.validate(v) : '';
        if (msg) {
          errBox.style.display = 'block';
          errBox.textContent = msg;
          return;
        }
        finish(v);
      };
      const onKey = (e) => {
        if (e.key === 'Escape') { e.preventDefault(); finish(null); }
        else if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
      };
      const helpers = {
        el,
        collect,
        setSub: (t) => { const n = el.querySelector('.sub'); if (n) n.textContent = t; },
        setRows: (rows) => { const n = el.querySelector('.cf-rows-slot');
          if (n) n.innerHTML = _cfRowsHtml(rows); },
        setOkText: (t) => { const n = el.querySelector('[data-cf="1"]'); if (n) n.textContent = t; },
        set: (k, val) => { const n = el.querySelector('#cf_' + k); if (n && 'value' in n) n.value = val; },
        note: (msg, isErr) => { errBox.style.display = msg ? 'block' : 'none'; errBox.textContent = msg || '';
          errBox.style.background = isErr ? 'rgba(226,105,95,.10)' : 'rgba(120,160,255,.10)';
          errBox.style.borderColor = isErr ? 'rgba(226,105,95,.35)' : 'rgba(120,160,255,.35)';
          errBox.style.color = isErr ? '#f0b6b0' : '#bcd2ff';
          if (msg) { try { errBox.scrollIntoView({ block: 'nearest' }); } catch (e) {} } },
        alive: () => !settled,
        close: (val) => finish(val === undefined ? null : val)
      };
      /* 双框全文预览：固定框+差异框(+修改意见)实时拼接，
         与后端 _assemble_asset_prompt 同口径，预览=提交 */
      el.querySelectorAll('[data-pv-fixed]').forEach(pvEl => {
        const upd = () => {
          const g = id2 => {
            const n = id2 && el.querySelector('#' + id2);
            return n ? n.value.trim() : '';
          };
          let full = g(pvEl.dataset.pvFixed);
          const varText = g(pvEl.dataset.pvVariable);
          if (varText) full = full ? full + '\n' + varText : varText;
          const instr = g(pvEl.dataset.pvInstruction);
          if (instr) full += '\n【修改意见·最高优先级，必须遵守】' + instr;
          pvEl.value = full;
        };
        [pvEl.dataset.pvFixed, pvEl.dataset.pvVariable,
         pvEl.dataset.pvInstruction].forEach(id2 => {
          const n = id2 && el.querySelector('#' + id2);
          if (n) n.addEventListener('input', upd);
        });
        upd();
      });
      el.querySelectorAll('[data-cf]').forEach(b => {
        b.onclick = async () => {
          if (b.dataset.cf === 'extra') {
            const label = b.textContent;
            b.disabled = true; b.textContent = '⏳ 生成中…';
            try { await o.extraAction.onClick(helpers); }
            catch (e) { helpers.note('自动填写失败：' + e.message, true);
              notify('自动填写失败：' + e.message); }
            b.disabled = false; b.textContent = label;
          } else if (b.dataset.cf === '1') submit();
          else finish(null);
        };
      });
      if (typeof o.onOpen === 'function') { try { o.onOpen(helpers); } catch (e) {} }
      el.onclick = (e) => { if (e.target === el) finish(null); };
      document.addEventListener('keydown', onKey, true);
      setTimeout(() => {
        const first = el.querySelector('.cf-field .input, .cf-field select');
        if (first) { try { first.focus(); if (first.value && first.select) first.select(); } catch (e) {} }
      }, 30);
    });
  }
  /* 弹窗串行队列（2026-12-19 遮罩残留修复）：差异化自动确认与
     批量计费确认曾叠开两个 .modal.on，关掉上层后下层遮罩残留
     整页变暗、Enter 还会同时结算两个。现在同一时刻只开一个，
     后到的排队；每个弹窗结算时清掉同名残留遮罩。 */
  let _dialogChain = Promise.resolve();
  const _queueDialog = fn => {
    const run = () => Promise.resolve().then(fn).finally(() => {
      document.querySelectorAll('#appConfirm,#appForm').forEach(el => el.remove());
    });
    const p = _dialogChain.then(run, run);
    _dialogChain = p.catch(() => {});
    return p;
  };
  function appConfirm(opts) { return _queueDialog(() => _appConfirmOnce(opts)); }
  function appForm(opts) { return _queueDialog(() => _appFormOnce(opts)); }
  window.appConfirm = appConfirm;
  window.appForm = appForm;

  /**
   * 应用内输入弹窗。const v = await appPrompt({title, message, value, options, placeholder});
   * options 给了就渲染下拉选择；取消返回 null，确认返回输入/选中字符串。
   */
  async function appPrompt(opts) {
    const o = Object.assign({ title: '请输入', icon: '✏️', message: '', value: '',
      placeholder: '', options: null, okText: '确定', cancelText: '取消', label: '' }, opts || {});
    const r = await appForm({ title: o.title, icon: o.icon, sub: o.message,
      okText: o.okText, cancelText: o.cancelText,
      fields: [{ key: 'v', label: o.label || o.title,
        type: o.options ? 'select' : 'text', value: o.value,
        placeholder: o.placeholder, options: o.options || undefined }] });
    return r ? r.v : null;
  }
  window.appPrompt = appPrompt;

  /** 应用内提示弹窗（重要结果用；轻提示走 toast）。 */
  function appAlert(opts) {
    const o = typeof opts === 'string' ? { message: opts } : (opts || {});
    return appConfirm(Object.assign({ icon: 'ℹ️', title: '提示', okText: '知道了',
      hideCancel: true }, o));
  }
  window.appAlert = appAlert;

  /** 按地点名猜封面插图类型（beach/street/balcony/room），仅用于原型占位图。 */
  function guessKind(place) {
    if (/沙滩|海边/.test(place)) return 'beach';
    if (/街|巷|路/.test(place)) return 'street';
    if (/阳台|露台|天台/.test(place)) return 'balcony';
    return 'room';
  }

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
  const emptyProj = () => ({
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
      PROJ.minsu = emptyProj(); PROJ.manju = emptyProj(); PROJ.product = emptyProj();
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

  /** 文档新鲜度检查：工作室页渲染的是 reload() 时的内存快照，节点工作台/巡检
   *  写回后若不重拉就会看到旧版（如剧本已无人物版、工作室还显示有人物版）。
   *  进入工作室/切换步骤/窗口聚焦时先比对磁盘 mtime+内容，变了才 reload 并提示，
   *  没变不重渲染（不打扰正在输入的内容）。与节点工作台共用同一 /docs 数据源。 */
  let _docFreshChecking = false;
  let _pdDocEdit = null;  // 商品短剧①②③文档点击编辑态 {doc, original, mtime, dirty, promptedMtime}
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
      const list = all.filter(p => studioOfForm(p.form) === studioPage &&
        (!SHORT_MODE || isDrama10Project(p)));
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
          <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:8px">${esc(p.title || p.id)} ${formTag} ${lastTag}</div>
          <div class="muted" style="font-size:11px;margin-top:3px">${esc(p.id)} · ${esc(p.aspect || '9:16')} · ${p.seconds || p.target_seconds || 20}s · ${esc(p.episode || 'EP001')}</div>
          ${p.note ? `<div class="muted" style="font-size:11px;margin-top:3px;opacity:.85">📝 ${esc(p.note)}</div>` : ''}
        </div>
        <div style="color:#6ef0c2;font-size:12px;opacity:.6">→</div>
      </div></div>`;
  }

  /** 选了项目 → 存 state.projects[tab] → 改 URL → reload → 自动进目标工作室。 */
  async function _pickProject(pid, studioPage) {
    closeGate();
    if (!pid || pid === 'undefined') { notify('未选择项目'); return; }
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
    if (/二维动态漫|国漫二次元|Q版|Q 版|动态漫|motion_comic|2d_dynamic_comic|guoman|comic|anime/.test(f)) return 'manju';
    return 'minsu';
  }
  const STUDIO_LABEL = { minsu: '🏠 民宿工作室', manju: '🎭 漫剧工作室', product: '🛒 商品短剧工作室' };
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
    _pendingStudioPage = studioOfForm(form || '');
    await _pickProject(pid, _pendingStudioPage);
  };
  /** 工作室类型下拉选项（三档，值写进项目 form）。 */
  const FORM_OPTIONS = [
    { label: '🏠 民宿 / 实拍宣传片', form: '实拍' },
    { label: '🎭 漫剧（二维动态漫）', form: '二维动态漫' },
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
        <h2 style="font-size:18px;font-weight:700">${SHORT_MODE ? '商品短剧项目' : '项目列表'}</h2>
        <div class="muted" style="font-size:12px">${SHORT_MODE ? '只显示商品短剧（五步）项目' : '一个项目对应一个工作室'}</div>
        <div style="flex:1"></div>
        <button class="btn btn-ghost btn-sm" id="trashBtn">🗑️ 回收站</button>
        <button class="btn btn-primary btn-sm" id="newProjBtn">＋ 新建项目</button>
      </div>
      <div id="projectsList"><div class="muted" style="font-size:13px">加载中…</div></div>
      <div id="projectTrash"></div>`;
    root.querySelector('#newProjBtn').onclick = () => _openProjectForm(null, SHORT_MODE ? 'product' : undefined);
    root.querySelector('#trashBtn').onclick = () => {
      const t = document.getElementById('projectTrash');
      if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };

    const wrap = root.querySelector('#projectsList');
    let list = [];
    try { list = (await api('/api/projects')) || []; }
    catch (e) { wrap.innerHTML = `<div class="muted" style="font-size:13px">加载失败：${esc(e.message)}</div>`; return; }
    if (SHORT_MODE) list = list.filter(isDrama10Project);

    if (!list.length) {
      wrap.innerHTML = `<div class="panel-box muted" style="text-align:center;padding:30px">${SHORT_MODE ? '还没有商品短剧项目 — 点右上角「＋ 新建项目」，新建后直接进入①剧本来源' : '还没有任何项目 — 点右上角「＋ 新建项目」'}</div>`;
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
            <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:8px">${esc(p.title || p.id)} ${formTag} ${ownerTag}</div>
            <div class="muted" style="font-size:11px;margin-top:2px">${esc(p.id)} · ${esc(p.aspect || '9:16')} · ${p.seconds || p.target_seconds || 20}s · ${esc(p.episode || 'EP001')} · ${p.shot_count || 0} 镜</div>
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
      : [['minsu', '🏠 民宿工作室'], ['manju', '🎭 漫剧工作室'], ['product', '🛒 商品短剧工作室']])
      .map(([key, label]) => {
        const group = list.filter(p => studioOfForm(p.form) === key);
        return `<div data-studio-group="${key}" style="margin-bottom:18px">
          <div style="display:flex;align-items:center;gap:8px;margin:6px 0 10px">
            <h3 style="font-size:15px;font-weight:700">${label}</h3>
            <span class="muted" style="font-size:12px">${group.length} 个项目</span>
          </div>
          ${group.length ? group.map(_cardHtml).join('')
            : '<div class="panel-box muted" style="text-align:center;padding:16px;font-size:12.5px">这个工作室还没有项目</div>'}
        </div>`;
      }).join('');

    wrap.querySelectorAll('[data-pid]').forEach(btn => btn.onclick = () => {
      const pid = btn.dataset.pid, studio = btn.dataset.studio;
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
      const v = await appForm({ title: '删除项目', icon: '🗑️', okText: '移入回收站',
        sub: `${p.title || p.id}（${p.id}）— 软删除进回收站，可恢复，不会直接删文件`,
        fields: [{ key: 'confirm_id', label: `输入项目 ID「${p.id}」确认删除`,
                   placeholder: p.id, hint: '删除后可在本页下方「项目回收站」恢复或彻底删除' }],
        validate: x => x.confirm_id === p.id ? '' : '输入的 ID 与项目 ID 不一致，未删除' });
      if (!v) return;
      try {
        await api('/api/projects/' + encodeURIComponent(p.id) + '/delete',
          { method: 'POST', body: JSON.stringify({ confirm_id: v.confirm_id }) });
        notify(`✅ 已把「${p.title || p.id}」移入回收站，可在下方恢复`);
        if (PID === p.id || (typeof state !== 'undefined' && state.projects &&
            Object.values(state.projects).includes(p.id))) {
          // 当前项目被删：切到剩余第一个项目，没有则清空选择
          const rest = ((await api('/api/projects')) || [])
            .filter(x => !SHORT_MODE || isDrama10Project(x));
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
      const v = await appForm({ title: '彻底删除项目', icon: '⚠️', okText: '彻底删除',
        sub: `${t.title || t.id}（${t.id}）— 彻底删除后不可恢复！`,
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
    const presetForm = SHORT_MODE ? '商品短剧'
      : presetStudio === 'product' ? '商品短剧' : presetStudio === 'manju' ? '二维动态漫' : '实拍';
    const curForm = proj && proj.form ? proj.form : presetForm;
    const formSel = (SHORT_MODE ? FORM_OPTIONS.filter(o => o.form === '商品短剧') : FORM_OPTIONS).map(o =>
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
        <div style="display:flex;gap:8px">
          <div style="flex:1">
            <div class="muted" style="font-size:11.5px;margin-bottom:4px">画幅</div>
            <select id="pfAspect" style="${FIELD_CSS}">${aspectOpts}</select>
          </div>
          <div style="flex:1">
            <div class="muted" style="font-size:11.5px;margin-bottom:4px">${curForm === '商品短剧' ? '目标时长（秒，可选；留空按上传剧本/视频实际，灵感原创留空默认约10分钟）' : '目标时长（秒）'}</div>
            <input id="pfSeconds" type="number" min="5" max="${curForm === '商品短剧' ? 3600 : 300}" placeholder="${curForm === '商品短剧' ? '留空=实际时长' : ''}" value="${proj && (curForm === '商品短剧' ? (proj.manual_seconds || '') : (proj.seconds || proj.target_seconds)) || (curForm === '商品短剧' ? '' : 22)}" style="${FIELD_CSS}">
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
    }
    (isEdit ? q('pfTitle') : q('pfTitle')).focus();
    q('pfOk').onclick = async () => {
      const body = {
        title: q('pfTitle').value.trim(),
        aspect: q('pfAspect').value,
        target_seconds: q('pfForm').value === '商品短剧'
          ? (parseInt(q('pfSeconds').value, 10) || null)
          : (parseInt(q('pfSeconds').value, 10) || 22),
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
          await api('/api/projects', { method: 'POST', body: JSON.stringify(Object.assign({ id: pid }, body)) });
          createdPid = pid;
        }
        closeGate();
        if (createdPid) {
          // 新建完成直接进入对应工作室的该项目第 1 步，不回项目列表让用户再找
          const studio = studioOfForm(body.form);
          if (typeof state !== 'undefined' && state.step) state.step[studio] = 1;
          await window.__openProject(createdPid, body.form);
          notify('项目已创建，已进入' + (STUDIO_LABEL[studio] || '工作室'));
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

  async function enhanceHome() {
    initCreateVideo();
  /* =========================================================
     2.0 第一期：节点化工作台外壳（左导航 + 文本/分镜/参考图节点 + 双套选择器）
     旧工作室入口保留；视频工作树/素材库/音频/草稿箱为后续期占位。
     ========================================================= */
  let NODE = { data: null, tree: null, view: 'texts', doc: '剧本.md', cat: 'all', seg: null, ep: null, compare: [],
    qKind: 'all', qStatus: 'all', museAuto: null, queueTasks: null, queueTimer: null, queueSig: '',
    queueCardSig: {} };
  const NODE_VIEWS = [['texts', '项目文本'], ['characters', '人物保存区'], ['assets', '图片创作'], ['shots', '分镜创作'],
    ['video', '视频创作'], ['materials', '素材库'], ['audio', '音频'], ['drafts', '草稿箱'], ['queue', '🤖 Muse 队列']];
  const CAT_LABEL = { character: '角色', scene: '场景', prop: '道具', product: '商品' };
  const MUSE_KIND_LABEL = { text: '文本', image: '图片', video: '视频', voice: '配音' };
  const MUSE_STATUS_LABEL = { pending: '待认领', claimed: '已认领生成中', generating: '已认领生成中',
    written_back: '待确认', awaiting_confirm: '待确认', done: '已完成', failed: '失败可重试', cancelled: '已取消' };

  /* Muse 队列单项：队列视图与视频页共用。自动运行开时不给手动认领，避免和巡检抢任务。 */
  function museTaskHtml(t) {
    const kind = MUSE_KIND_LABEL[t.kind] || t.kind || '任务';
    const stage = t.kind === 'text' && t.stage_label ? '·' + t.stage_label : '';
    const node = t.node || {};
    const where = [t.episode || '', node.label && node.label !== t.stage_label ? node.label : '', node.id || '']
      .filter(Boolean).join(' · ');
    const created = String(t.created_at || '').replace('T', ' ').slice(0, 19);
    const claim = !t.claimable ? '' : NODE.museAuto
      ? '<button class="btn btn-ghost btn-sm" disabled title="自动运行已开启，巡检约每1分钟自动认领，无需手动点">自动巡检认领中</button>'
      : '<button class="btn btn-ghost btn-sm" data-task-act="claim" data-task="' + esc(t.task_id) +
        '" data-task-ep="' + esc(t.episode || '') + '" title="手动认领后到旁聊生成：认领只是标记由你接手，页面不会自己生成">认领</button>';
    const act = (action, label, cls) => '<button class="btn ' + (cls || 'btn-ghost') + ' btn-sm" data-task-act="' +
      action + '" data-task="' + esc(t.task_id) + '" data-task-ep="' + esc(t.episode || '') + '">' + label + '</button>';
    /* 队列预览：回写后图片缩略图（点开大图）/视频播放器/配音播放器/文本摘要入口；未回写占位。 */
    const pv = t.preview || {}; const pvPath = pv.path || (t.target || {}).path || '';
    const fileUrl = '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(pvPath);
    let preview = '';
    if (pv.exists && t.kind === 'image') {
      preview = '<div style="margin-top:8px"><a href="' + fileUrl + '" target="_blank" title="点击看大图">' +
        '<img src="' + fileUrl + '" title="点击打开原图大图" style="max-width:520px;width:100%;max-height:420px;object-fit:contain;border-radius:8px;display:block;background:#111;cursor:zoom-in" onerror="this.parentNode.style.display=\'none\'"></a>' +
        '<a href="' + fileUrl + '&download=1" style="font-size:12px">⬇ 下载原图</a></div>';
    } else if (pv.exists && t.kind === 'video') {
      preview = '<div style="margin-top:8px"><video controls preload="metadata" src="' + fileUrl +
        '" style="max-width:420px;width:100%;max-height:360px;object-fit:contain;border-radius:8px;background:#111;display:block"></video>' +
        '<a href="' + fileUrl + '" target="_blank" style="font-size:12px">↗ 打开视频</a> ' +
        '<a href="' + fileUrl + '&download=1" style="font-size:12px">⬇ 下载视频</a></div>';
    } else if (pv.exists && t.kind === 'voice') {
      preview = '<div style="margin-top:8px"><audio controls preload="none" src="' + fileUrl + '"></audio></div>';
    } else if (pv.exists && t.kind === 'text') {
      preview = '<div style="margin-top:8px"><button class="btn btn-ghost btn-sm" data-task-doc="' + esc(pvPath) +
        '">📄 查看文档摘要</button><pre data-task-doc-body style="display:none;white-space:pre-wrap;max-height:240px;overflow:auto;' +
        'background:rgba(127,127,127,.08);border-radius:8px;padding:8px;font-size:12px"></pre></div>';
    } else if (['pending', 'claimed', 'generating'].includes(t.status)) {
      preview = '<div style="margin-top:8px;color:var(--txt2);font-size:12px;border:1px dashed var(--line);' +
        'border-radius:8px;padding:10px">⏳ ' + (t.status === 'pending' ? '待认领' : '生成中') +
        '，生成回写后这里会显示' + (t.kind === 'image' ? '图片预览' : t.kind === 'video' ? '视频预览' : t.kind === 'text' ? '文档摘要' : '预览') + '，看清再确认。</div>';
    }
    /* 所用参考图：视频任务显示 references 第一张图（首帧优先）缩略图供核对；无图明确警告纯文生。 */
    const refImgs = (Array.isArray(t.references) ? t.references : [])
      .filter(r => r && r.path && /\.(png|jpe?g|webp)$/i.test(r.path));
    const refFirst = refImgs.find(r => r.role === 'first_frame') || refImgs[0];
    const ffSource = { tail_frame: '尾帧接力（上一段选定版尾帧）', tail_frame_pending: '尾帧接力·等待上一段选定版尾帧',
      scene_registry: '场景登记图', none: '无（未涉及登记场景且非连贯）',
      manual_first_frame: '指定首帧图' }[t.first_frame_source] || '';
    let refHtml = '';
    if (t.kind === 'video' && ffSource) {
      refHtml += '<div style="margin-top:8px;font-size:12px;color:var(--txt2)">首帧来源：' + esc(ffSource) + '</div>';
    }
    if (t.kind === 'video' && refFirst) {
      const refUrl = '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
        encodeURIComponent(refFirst.path);
      const roleLabel = { first_frame: (refFirst.source === 'tail_frame' ? '尾帧首帧' : '首帧'), scene_reference: '场景参考', scene: '场景参考',
        scene_photo: '场景参考', character: '人物参考', prop: '道具参考', product: '商品参考',
        style_reference: '画风参考', reference_image: '参考图' }[refFirst.role] || refFirst.role || '参考图';
      const refLabel = [refFirst.ref || '', refFirst.name || '', roleLabel].filter(Boolean).join(' · ');
      const fitLabel = { outpaint: '首帧处理：扩图补边到项目画幅后再生成（巡检两步）',
        outpaint_cached: '首帧处理：已扩图补边（复用扩图首帧）',
        pad_blur: '首帧处理：模糊填充到项目画幅', crop: '首帧处理：裁切到项目画幅' }[refFirst.aspect_fit] || '';
      refHtml = '<div style="margin-top:8px"><div style="font-size:12px;color:var(--txt2)">所用参考图：' +
        esc(refLabel) + (refImgs.length > 1 ? '（共 ' + refImgs.length + ' 张参考图）' : '') + '</div>' +
        (fitLabel ? '<div style="font-size:12px;color:var(--txt2)">' + esc(fitLabel) +
          (refFirst.outpaint_target ? ' → ' + esc(refFirst.outpaint_target) : '') + '</div>' : '') +
        '<a href="' + refUrl + '" target="_blank" title="点击打开参考图原图">' +
        '<img src="' + refUrl + '" title="点击打开参考图原图" style="max-width:260px;width:100%;max-height:200px;' +
        'object-fit:contain;border-radius:8px;display:block;background:#111;cursor:zoom-in;margin-top:4px" ' +
        'onerror="this.parentNode.style.display=\'none\'"></a>' +
        '<div style="font-size:12px;color:var(--txt2)">' + esc(refFirst.path) + '</div></div>';
    } else if (t.kind === 'video' && t.chain_prev) {
      refHtml += '<div style="margin-top:8px;font-size:12px;color:var(--txt2)">⛓ 尾帧接力：等待 ' +
        esc(t.chain_prev) + ' 选定版尾帧为首帧（场景登记图不冒充首帧）</div>';
    } else if (t.kind === 'video' && !ffSource) {
      refHtml = '<div style="margin-top:8px;font-size:12px;color:#e5484d">⚠ 无参考图（纯文生）</div>';
    }
    const instr = String((t.params || {}).user_instruction || '').trim();
    const instrHtml = instr
      ? '<div style="margin-top:8px;font-size:12.5px;color:#c4b5fd;background:rgba(139,92,246,.10);' +
        'border:1px solid rgba(139,92,246,.35);border-radius:8px;padding:7px 9px">✏️ 修改意见（最高优先级）：' +
        esc(instr) + '</div>' : '';
    return '<div data-task-card="' + esc(t.task_id) + '" style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;font-size:13px">' +
      '<b>' + esc(kind + stage) + '</b> · <b>' + esc(MUSE_STATUS_LABEL[t.status] || t.status) + '</b>' +
      (where ? ' · ' + esc(where) : '') +
      (t.blocked_by && !t.claimable && t.status === 'pending' ? ' · ⛓ 等待 ' + esc(t.blocked_by) : '') +
      (t.stale ? ' · ⚠ 首帧已过期' : '') + (t.dialogue_voice === false ? ' · 无台词声音' : '') +
      '<br><span style="color:var(--txt2)">' + esc(t.task_id) + ' → ' + esc((t.target || {}).path || '') +
      (created ? ' · 创建 ' + esc(created) : '') + '</span>' +
      '<span style="margin-left:8px;display:inline-flex;gap:4px;flex-wrap:wrap">' + claim +
      (['awaiting_confirm', 'written_back'].includes(t.status) &&
        !(t.mode === 'scene_autofill' || (t.params || {}).scene_autofill ||
          t.mode === 'style_detect' || (t.params || {}).style_detect)
        ? act('confirm', '确认选定', 'btn-primary') : '') +
      (['claimed', 'generating'].includes(t.status) ? act('release', '释放') : '') +
      (['failed', 'cancelled'].includes(t.status) ? act('retry', '重试') : '') +
      (t.status !== 'done' && t.status !== 'cancelled' ? act('cancel', '取消') : '') +
      '</span>' + instrHtml + refHtml + preview + '</div>';
  }

  /* 队列局部更新：签名不变不重绘；有变化只 patch 变化的卡片，
     未变化卡片的 DOM（视频/图片/已展开文档摘要）原地保留，不闪不跳。 */
  function museTaskSig(t) {
    return JSON.stringify([NODE.museAuto, t.task_id, t.kind, t.status, t.claimable, t.stale,
      t.blocked_by, t.chain_prev, t.first_frame_source, !!(t.preview && t.preview.exists),
      (t.preview || {}).path || (t.target || {}).path || '',
      String((t.params || {}).user_instruction || ''),
      (t.references || []).map(r => [(r.path || ''), (r.role || ''), (r.ref || ''), (r.name || ''),
        (r.aspect_fit || ''), (r.outpaint_target || '')].join(':')).join(',')]);
  }
  function museQueueSig(tasks) {
    return JSON.stringify([NODE.museAuto, (tasks || []).map(museTaskSig)]);
  }
  function museQueueSorted(tasks) {
    return (tasks || []).slice().sort((a, b) =>
      String(b.created_at || '').localeCompare(String(a.created_at || '')) ||
      String(b.task_id).localeCompare(String(a.task_id)));
  }
  function museQueueFiltered(tasks) {
    const inStatus = t => NODE.qStatus === 'all' || t.status === NODE.qStatus ||
      (NODE.qStatus === 'active' && ['claimed', 'generating'].includes(t.status)) ||
      (NODE.qStatus === 'confirm' && ['written_back', 'awaiting_confirm'].includes(t.status));
    return museQueueSorted(tasks).filter(t =>
      (NODE.qKind === 'all' || t.kind === NODE.qKind) && inStatus(t));
  }
  function museTaskCardEl(t) {
    const wrap = document.createElement('div');
    wrap.innerHTML = museTaskHtml(t);
    return wrap.firstElementChild;
  }
  function patchMuseQueue() {
    const listEl = document.getElementById('museQueueList');
    if (!listEl || NODE.view !== 'queue') return false;
    const scrollY = window.scrollY;
    const tasks = NODE.queueTasks || (NODE.data && NODE.data.muse_tasks) || [];
    const list = museQueueFiltered(tasks);
    /* 类型计数就地更新，不重绘筛选区 */
    document.querySelectorAll('[data-qkind]').forEach(b => {
      const label = { all: '全部', text: '文本', image: '图片', video: '视频', voice: '配音' }[b.dataset.qkind];
      if (label) b.textContent = label + '（' +
        (b.dataset.qkind === 'all' ? tasks.length : tasks.filter(t => t.kind === b.dataset.qkind).length) + '）';
    });
    const existing = {};
    listEl.querySelectorAll('[data-task-card]').forEach(el => { existing[el.dataset.taskCard] = el; });
    const wanted = new Set(list.map(t => String(t.task_id)));
    Object.keys(existing).forEach(id => {
      if (!wanted.has(id)) { existing[id].remove(); delete NODE.queueCardSig[id]; }
    });
    list.forEach((t, i) => {
      const id = String(t.task_id), sig = museTaskSig(t);
      let card = existing[id];
      if (!card || NODE.queueCardSig[id] !== sig) {
        const fresh = museTaskCardEl(t);
        if (card) {
          /* 变化卡片若文档摘要已展开，保留展开状态与已加载文本 */
          const oldPre = card.querySelector('[data-task-doc-body]');
          const newPre = fresh.querySelector('[data-task-doc-body]');
          if (oldPre && newPre && oldPre.style.display !== 'none') {
            newPre.style.display = 'block';
            newPre.textContent = oldPre.textContent;
            newPre.scrollTop = oldPre.scrollTop;
          }
          card.replaceWith(fresh);
        } else listEl.appendChild(fresh);
        card = fresh;
        NODE.queueCardSig[id] = sig;
      }
      const at = listEl.children[i];
      if (at !== card) listEl.insertBefore(card, at || null);
    });
    let empty = document.getElementById('museQueueEmpty');
    if (!list.length && !empty) {
      empty = document.createElement('p');
      empty.id = 'museQueueEmpty';
      empty.style.color = 'var(--txt2)';
      empty.textContent = '当前筛选下暂无 Muse 任务。切到「全部 / 全部状态」看完整队列。';
      listEl.appendChild(empty);
    } else if (list.length && empty) empty.remove();
    bindNodeView();
    if (window.scrollY !== scrollY) window.scrollTo(0, scrollY);
    return true;
  }

  /* Muse 队列独立视图：全部类型统一列，按类型/状态筛选。 */
  function museQueueHtml() {
    /* 按创建时间稳定排序（新→旧）：确认只改状态，顺序不跳动 */
    const tasks = museQueueSorted(NODE.queueTasks || NODE.data.muse_tasks || []);
    const list = museQueueFiltered(tasks);
    NODE.queueCardSig = {};
    list.forEach(t => { NODE.queueCardSig[String(t.task_id)] = museTaskSig(t); });
    const kindBtn = ([v, label]) => '<button class="btn btn-sm ' + (NODE.qKind === v ? 'btn-primary' : 'btn-ghost') +
      '" data-qkind="' + v + '">' + label + '（' +
      (v === 'all' ? tasks.length : tasks.filter(t => t.kind === v).length) + '）</button>';
    const statusBtn = ([v, label]) => '<button class="btn btn-sm ' + (NODE.qStatus === v ? 'btn-primary' : 'btn-ghost') +
      '" data-qstatus="' + v + '">' + label + '</button>';
    return '<h3 style="margin:4px 0 6px">Muse 队列（全部任务）</h3>' +
      '<p style="color:var(--txt2);font-size:12px;line-height:1.7">文本、图片、视频、配音任务都在这里统一看，不再混在视频创作页。' +
      (NODE.museAuto
        ? '自动运行已开启：巡检约每 1 分钟自动认领待认领任务，所以这里不显示手动认领按钮。'
        : '自动运行未开启：「认领」是手动接手标记——点认领后到旁聊让 Muse 生成并回写，页面本身不会生成；不想手动就到左导航「Muse 自动运行」开启巡检。') +
      '本页每 5 秒自动刷新状态。</p>' +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">' +
      [['all', '全部'], ['text', '文本'], ['image', '图片'], ['video', '视频'], ['voice', '配音']].map(kindBtn).join('') + '</div>' +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px">' +
      [['all', '全部状态'], ['pending', '待认领'], ['active', '已认领生成中'], ['confirm', '待确认'],
       ['done', '已完成'], ['failed', '失败可重试'], ['cancelled', '已取消']].map(statusBtn).join('') +
      '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
      '<div id="museQueueList">' + (list.length ? list.map(museTaskHtml).join('')
        : '<p id="museQueueEmpty" style="color:var(--txt2)">当前筛选下暂无 Muse 任务。切到「全部 / 全部状态」看完整队列。</p>') + '</div>';
  }

  /* 队列轮询：只在队列视图且节点页可见时跑，离开即停；状态没变不重绘防闪烁。 */
  function ensureMuseQueuePoll() {
    const on = NODE.view === 'queue';
    if (!on) { if (NODE.queueTimer) { clearInterval(NODE.queueTimer); NODE.queueTimer = null; } return; }
    const refresh = async () => {
      const page = document.getElementById('page-nodes');
      if (NODE.view !== 'queue' || !page || !page.classList.contains('active')) { ensureMuseQueuePoll(); return; }
      if (document.hidden || !NODE.data) return;
      try {
        const eps = (NODE.data.episodes && NODE.data.episodes.length) ? NODE.data.episodes : [NODE.data.episode];
        const [perEp, auto] = await Promise.all([
          Promise.all(eps.map(ep => api('/api/projects/' + encodeURIComponent(PID) +
            '/muse-tasks?ep=' + encodeURIComponent(ep)).catch(() => []))),
          api('/api/muse-auto').catch(() => null)]);
        const tasks = museQueueSorted(perEp.flat());
        if (auto) NODE.museAuto = !!auto.enabled;
        const sig = museQueueSig(tasks);
        NODE.queueTasks = tasks;
        if (sig === NODE.queueSig) return;  /* 无变化不重渲染 */
        NODE.queueSig = sig;
        /* 有变化也只 patch 变化卡片，保留滚动位置与展开状态 */
        if (!patchMuseQueue()) {
          const view = document.getElementById('nodeView');
          if (view && NODE.view === 'queue') { view.innerHTML = museQueueHtml(); bindNodeView(); }
        }
      } catch (e) { /* 轮询失败静默，下个周期重试 */ }
    };
    if (!NODE.queueTimer) { NODE.queueSig = ''; refresh(); NODE.queueTimer = setInterval(refresh, 5000); }
  }

  function ensureNodePage() {
    if (SHORT_MODE || VIDEO_MODE) return;   // /short、/video 不建节点工作台入口
    if (!document.getElementById('page-nodes')) {
      const sec = document.createElement('section');
      sec.className = 'page'; sec.id = 'page-nodes';
      sec.innerHTML = '<div id="nodesBody"></div>';
      document.getElementById('content').appendChild(sec);
    }
    if (!document.querySelector('.nav-item[data-nav="nodes"]')) {
      // 左导航顺序：民宿/漫剧/商品短剧/节点工作台/Muse自动运行
      const ref = document.querySelector('.nav-item[data-nav="product"]')
        || document.querySelector('.nav-item[data-nav="manju"]');
      const el = document.createElement('div');
      el.className = 'nav-item'; el.setAttribute('data-nav', 'nodes');
      el.innerHTML = '<span class="ico">🧩</span><span class="lbl">节点工作台</span><span class="badge new">2.0</span>';
      el.addEventListener('click', openNodeWorkbench);
      if (ref) ref.after(el);
    }
  }

  /* Muse 自动运行：左主导航同级入口 + 开关页（巡检约每1分钟读开关） */
  function ensureMuseAutoPage() {
    if (SHORT_MODE || VIDEO_MODE) return;   // /short、/video 不建 Muse 自动运行入口（巡检开关回主页面改）
    ensureNodePage();
    if (!document.getElementById('page-muse-auto')) {
      const sec = document.createElement('section');
      sec.className = 'page'; sec.id = 'page-muse-auto';
      sec.innerHTML = '<div id="museAutoBody"></div>';
      document.getElementById('content').appendChild(sec);
    }
    if (!document.querySelector('.nav-item[data-nav="muse-auto"]')) {
      const ref = document.querySelector('.nav-item[data-nav="nodes"]');
      const el = document.createElement('div');
      el.className = 'nav-item'; el.setAttribute('data-nav', 'muse-auto');
      el.innerHTML = '<span class="ico">🤖</span><span class="lbl">Muse 自动运行</span>' +
        '<span class="badge" id="museAutoBadge">关</span>';
      el.addEventListener('click', openMuseAuto);
      if (ref) ref.after(el);
    }
    api('/api/muse-auto').then(d => {
      const b = document.getElementById('museAutoBadge');
      if (b) b.textContent = d.enabled ? '开' : '关';
    }).catch(() => {});
  }

  async function openMuseAuto() {
    if (SHORT_MODE || VIDEO_MODE) { notify('本页只有视频生成，Muse 自动运行请回主页面'); if (VIDEO_MODE) videoLanding(); else showPage('projects'); return; }
    if (NODE.queueTimer) { clearInterval(NODE.queueTimer); NODE.queueTimer = null; }
    ensureMuseAutoPage();
    document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-muse-auto'));
    document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.nav === 'muse-auto'));
    const body = document.getElementById('museAutoBody');
    body.innerHTML = '<p style="color:var(--txt2)">加载自动运行状态…</p>';
    try { renderMuseAuto(await api('/api/muse-auto')); }
    catch (e) { body.innerHTML = '<p>加载失败：' + esc(e.message) + '</p>'; }
  }

  function renderMuseAuto(d) {
    const body = document.getElementById('museAutoBody');
    const badge = document.getElementById('museAutoBadge');
    if (badge) badge.textContent = d.enabled ? '开' : '关';
    const stLabel = { written_back: '已回写待确认', awaiting_confirm: '待确认', done: '已确认完成' };
    const recent = (d.recent_completed || []).map(t =>
      '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;font-size:13px">' +
      esc(t.at || '') + ' · <b>' + esc(t.label) + '</b> · ' + esc(stLabel[t.status] || t.status) +
      '<br><span style="color:var(--txt2)">' + esc(t.project) + ' / ' + esc(t.episode) + ' · ' +
      esc(t.task_id) + ' → ' + esc(t.target) + '</span></div>').join('');
    body.innerHTML =
      '<h2 style="margin:8px 0">Muse 自动运行</h2>' +
      '<div style="border:1px solid var(--line);border-radius:14px;padding:18px;max-width:760px">' +
      '<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">' +
      '<button id="museAutoToggle" class="btn ' + (d.enabled ? 'btn-primary' : 'btn-ghost') + '"' +
      (d.can_edit ? '' : ' disabled title="只有管理员能修改"') + '>' +
      (d.enabled ? '● 已开启（点击关闭）' : '○ 已关闭（点击开启）') + '</button>' +
      '<span style="color:var(--txt2);font-size:13px">巡检间隔约 ' + esc(d.interval_minutes || 1) + ' 分钟</span>' +
      '<button class="btn btn-ghost btn-sm" id="museAutoRefresh">刷新状态</button></div>' +
      (d.can_edit ? '' : '<p style="color:var(--txt2);font-size:12px">当前账号只读，开关只能由管理员修改。</p>') +
      '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-top:16px;font-size:13px">' +
      '<div>待处理任务<br><b style="font-size:22px">' + esc(d.pending_count) + '</b></div>' +
      '<div>待确认回写<br><b style="font-size:22px">' + esc(d.awaiting_confirm_count) + '</b></div>' +
      '<div>上次巡检<br><b>' + esc(d.last_check || '尚未巡检') + '</b></div></div>' +
      '<p style="font-size:13px;color:var(--txt2)">上次巡检结果：' + esc(d.last_result || '—') + '</p>' +
      '<div style="border-top:1px solid var(--line);padding-top:12px;font-size:13px;line-height:1.8;color:var(--txt2)">' +
      '开启后，巡检约每 1 分钟检查一次队列，pending 任务会被自动认领、生成并回写；' +
      '回写后仍需你在页面点「确认」才算完成。关闭时巡检不处理任何任务。<br>' +
      '使用条件：电脑开机、MuseLink 在线（Tailscale 已连接）；视频任务一批最多 6 个，链内串行。</div></div>' +
      '<h3 style="margin:18px 0 10px">最近自动完成 / 已回写</h3>' +
      (recent || '<p style="color:var(--txt2)">暂无已回写任务。</p>');
    const tg = document.getElementById('museAutoToggle');
    if (tg && d.can_edit) tg.onclick = async () => {
      tg.disabled = true;
      try {
        const r = await api('/api/muse-auto', { method: 'PUT',
          body: JSON.stringify({ enabled: !d.enabled }) });
        notify(r.enabled ? 'Muse 自动运行已开启，约每1分钟巡检队列' : 'Muse 自动运行已关闭');
        renderMuseAuto(r);
      } catch (e) { notify('开关修改失败：' + e.message); tg.disabled = false; }
    };
    document.getElementById('museAutoRefresh').onclick = openMuseAuto;
  }

  window.__openCharacters = () => { NODE.view = 'characters'; openNodeWorkbench(); };
  async function openNodeWorkbench() {
    if (VIDEO_MODE) { notify('/video 只有视频生成，节点工作台请回主页面'); videoLanding(); return; }
    if (SHORT_MODE) { notify('/short 只有商品短剧工作室，节点工作台请回主页面'); showPage(PID ? 'product' : 'projects', PID ? { _skipPick: true } : undefined); return; }
    ensureNodePage();
    document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-nodes'));
    document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.nav === 'nodes'));
    const body = document.getElementById('nodesBody');
    const pid = PID || new URLSearchParams(location.search).get('pid');
    if (!pid) {
      const projects = await api('/api/projects').catch(() => []);
      body.innerHTML = '<h2 style="margin:8px 0">节点工作台</h2><p style="color:var(--txt2)">先选一个项目：</p>' +
        projects.map(p => '<button class="btn btn-ghost btn-sm" style="margin:4px" data-npid="' + esc(p.id) + '">' + esc(projLabel(p)) + '</button>').join('');
      body.querySelectorAll('[data-npid]').forEach(b => b.onclick = () => { PID = b.dataset.npid; openNodeWorkbench(); });
      return;
    }
    PID = pid;
    // 与工作室共享当前选中项目：同步 URL pid 与各工作室记忆，切换任一处另一处跟随
    const qs = new URLSearchParams(location.search); qs.set('pid', PID);
    history.replaceState(null, '', location.pathname + '?' + qs.toString());
    if (typeof state !== 'undefined' && state.projects) {
      Object.keys(state.projects).forEach(k => { state.projects[k] = PID; });
    }
    body.innerHTML = '<p style="color:var(--txt2)">加载节点…</p>';
    try {
      if (!_PROJECTS_CACHE.length) _PROJECTS_CACHE = await api('/api/projects').catch(() => []);
      NODE.data = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes' +
        (NODE.ep ? '?ep=' + encodeURIComponent(NODE.ep) : ''));
      NODE.ep = NODE.data.episode;
      NODE.tree = await api('/api/projects/' + encodeURIComponent(PID) + '/video-tree').catch(() => null);
      const auto = await api('/api/muse-auto').catch(() => null);
      NODE.museAuto = auto ? !!auto.enabled : null; NODE.queueTasks = null; NODE.queueSig = '';
      renderNodeWorkbench();
    } catch (e) { body.innerHTML = '<p>加载失败：' + esc(e.message) + '</p>'; }
  }

  function renderNodeWorkbench() {
    const d = NODE.data, body = document.getElementById('nodesBody');
    const suiteBtn = (v, label) => {
      const banned = v === 'api' && !PAID_ENABLED;
      return '<button class="btn btn-sm ' + (d.suite === v ? 'btn-primary' : 'btn-ghost') +
        '" data-suite="' + v + '"' +
        (banned ? ' disabled title="该账号未开通付费功能，请联系管理员开通（Muse ¥0 可用）"' : '') +
        '>' + label + (banned ? '（未开通付费功能）' : '') + '</button>';
    };
    const flow = d.flow || {};
    const studioTag = p => {
      const st = studioOfForm(p.form || '');
      const name = { minsu: '民宿', manju: '漫剧', product: '商品短剧' }[st] || '';
      const drama = p.product_drama && p.product_drama.flow === 'drama10' ? '·五步' : '';
      return name ? '【' + name + drama + '】' : '';
    };
    const projOpts = (_PROJECTS_CACHE.length ? _PROJECTS_CACHE : [{ id: PID, title: PID }])
      .map(p => '<option value="' + esc(p.id) + '"' + (p.id === PID ? ' selected' : '') + '>' +
        esc(studioTag(p) + projLabel(p)) + '</option>').join('');
    const views = (flow.views && flow.views.length)
      ? flow.views.map(v => [v.id, v.label]) : NODE_VIEWS;
    if (!views.some(([v]) => v === NODE.view)) NODE.view = 'texts';
    if (!d.texts.some(t => t.name === NODE.doc) &&
        !(d.other_texts || []).some(t => t.name === NODE.doc) && d.texts.length) {
      NODE.doc = d.texts[0].name;
    }
    let h = '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px">' +
      '<h2 style="margin:0">节点工作台</h2>' +
      (flow.studio_label ? '<span style="background:rgba(139,92,246,.16);border:1px solid rgba(139,92,246,.45);' +
        'border-radius:999px;padding:4px 12px;font-size:13px;font-weight:700">' +
        esc(flow.studio_label) + ' · ' + esc(flow.flow_label || '') + '</span>' : '') +
      '<select id="nodePidSel" title="当前项目（与工作室共享，切换后工作室跟随）" ' +
      'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      projOpts + '</select><select id="nodeEpSel" title="当前剧集" ' +
      'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
      (d.episodes && d.episodes.length ? d.episodes : [d.episode]).map(e =>
        '<option value="' + esc(e) + '"' + (e === d.episode ? ' selected' : '') + '>' + esc(e) + '</option>').join('') +
      '</select>' +
      ((d.style && d.style.current)
        ? '<span title="当前画风：节点页生成设定图/段视频自动带此画风，与工作室右上角同源" ' +
          'style="background:rgba(110,240,194,.10);border:1px solid rgba(110,240,194,.4);' +
          'border-radius:999px;padding:4px 12px;font-size:12.5px">🎨 画风：' +
          esc(d.style.current.name) + '</span>' : '') +
      '<span style="margin-left:auto;display:flex;gap:6px;align-items:center"><span style="color:var(--txt2);font-size:12px">生成套</span>' +
      suiteBtn('api', '原配置') + suiteBtn('muse', 'Muse') + '</span></div>' +
      (d.suite === 'muse'
        ? '<p style="color:var(--txt2);font-size:12px">Muse 套：不产生 API 费用，生成只建任务清单，需到旁聊让 Muse 生成回写。</p>'
        : PAID_ENABLED
          ? '<p style="color:var(--txt2);font-size:12px">原配置套：直接调用 API 生成，付费生成前有计费确认闸门。</p>'
          : '<p style="color:#ff8a8e;font-size:12px">该账号未开通付费功能：原配置套生成会被服务端拦截，请切到 Muse ¥0 或联系管理员开通。</p>') +
      '<div style="display:grid;grid-template-columns:150px minmax(0,1fr);gap:14px;align-items:start">' +
      '<aside style="display:flex;flex-direction:column;gap:4px">' +
      views.map(([v, label]) => '<button class="btn btn-sm ' + (NODE.view === v ? 'btn-primary' : 'btn-ghost') +
        '" style="justify-content:flex-start;text-align:left" data-nview="' + v + '">' + label + '</button>').join('') +
      '</aside><div id="nodeView">' + nodeViewHtml() + '</div></div>';
    body.innerHTML = h;
    const pidSel = document.getElementById('nodePidSel');
    if (pidSel) pidSel.onchange = () => { PID = pidSel.value; NODE.doc = ''; NODE.view = 'texts'; NODE.ep = null; openNodeWorkbench(); };
    const epSel = document.getElementById('nodeEpSel');
    if (epSel) epSel.onchange = () => { NODE.ep = epSel.value; openNodeWorkbench(); };
    body.querySelectorAll('[data-suite]').forEach(b => b.onclick = async () => {
      if (b.dataset.suite === d.suite) return;
      b.disabled = true;
      try {
        // 集级套优先于项目级：只改项目级会被集级覆盖，看起来点了没反应。
        // 顶部切换同时写项目级与当前集级，生效套立即变化。
        await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/suite',
          { method: 'PUT', body: JSON.stringify({ suite: b.dataset.suite, ep: d.episode }) });
        notify('生成套已切到' + (b.dataset.suite === 'muse' ? ' Muse（¥0 建任务）' : '原配置（API 生成，计费确认）'));
        openNodeWorkbench();
      } catch (e) { b.disabled = false; notify('生成套切换失败：' + e.message); }
    });
    body.querySelectorAll('[data-nview]').forEach(b => b.onclick = () => { NODE.view = b.dataset.nview; renderNodeWorkbench(); });
    bindNodeView();
    ensureMuseQueuePoll();
  }

  function dialogueHtml(ep, sg) {
    const lines = ((sg.dialogue || {}).lines || []);
    const row = (l, i) => '<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px">' +
      ['speaker', 'text', 'start', 'end', 'emotion'].map(k =>
        '<input data-dl="' + i + '" data-dk="' + k + '" value="' + esc(l[k] ?? '') + '" placeholder="' +
        ({ speaker: '说话人', text: '台词', start: '起(s)', end: '止(s)', emotion: '情绪' }[k]) +
        '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:6px;padding:5px;width:' +
        (k === 'text' ? '180px' : '70px') + '">').join('') +
      '<label style="font-size:12px"><input type="checkbox" data-dl="' + i + '" data-dk="voiceover"' +
      (l.voiceover ? ' checked' : '') + '> 旁白</label></div>';
    return '<div style="margin-top:10px;border-top:1px solid var(--line);padding-top:8px">' +
      '<b style="font-size:13px">台词轨 ' + esc(sg.seg) + '</b>' +
      ((sg.dialogue || {}).overflow ? ' <span style="color:#f56c6c;font-size:12px">⚠ 台词总时长超段时长</span>' : '') +
      lines.map(row).join('') + row({}, lines.length) +
      '<div style="margin-top:8px;display:flex;gap:6px">' +
      '<button class="btn btn-primary btn-sm" data-dl-save="' + esc(ep) + '|' + esc(sg.seg) + '">保存台词轨</button>' +
      '<button class="btn btn-ghost btn-sm" data-dl-dub="' + esc(ep) + '|' + esc(sg.seg) + '">逐句配音导出(Muse)</button></div></div>';
  }


  function nodeViewHtml() {
    const d = NODE.data;
    const dl = (path, name) => ' <a class="btn btn-ghost btn-sm" href="/api/projects/' + encodeURIComponent(PID) +
      '/nodes/asset/file?path=' + encodeURIComponent(path) + '&download=1&dl_name=' +
      encodeURIComponent(name) + '" download>下载</a>';
    if (NODE.view === 'queue') return museQueueHtml();
    if (NODE.view === 'texts') {
      const allDocs = d.texts.concat(d.other_texts || []);
      const doc = allDocs.find(t => t.name === NODE.doc) || d.texts[0];
      const stageLabel = doc.stage_label || { 'novel-analyze': '原著分析', develop: '分集大纲',
        'product-analyze': '商品剧情分析', write: '剧本', assets: '视觉设定', storyboard: '分镜',
        'image-prompts': '图片提示词', 'video-prompts': '视频提示词',
        'script-source': '剧本来源', 'product-implant': '商品植入',
        'segment-prompts': '段视频提示词' }[doc.stage] || '';
      const flow = d.flow || {};
      const gotoBtn = doc.step ? '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="' +
        esc(flow.studio || '') + '|' + doc.step + '" title="次要入口：工作室全流程自动化页">↗ 工作室第' + doc.step + '步</button>' : '';
      const stageGenBar = doc.stage
        ? '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px;' +
          'border:1px solid var(--line);border-radius:12px;padding:10px">' +
          '<b style="font-size:13px">' + (doc.step_mark || '') + ' ' + esc(stageLabel) + '节点</b>' +
          '<input id="nodeStageInstr" placeholder="修改意见（可选，最高优先级，如：男主改名阿强）" ' +
          'style="flex:1;min-width:220px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<button class="btn btn-primary btn-sm" data-stage-gen="' + esc(doc.stage) + '|' + esc(stageLabel) + '">' +
          (d.suite === 'muse' ? '建 Muse 任务' : '原配置生成') + (doc.exists ? '重新生成' : '生成') + stageLabel + '</button>' +
          (doc.stage === 'segment-prompts'
            ? '<button class="btn btn-ghost btn-sm" data-pd-upload-prompts="1" ' +
              'title="上传 .md/.txt 视频提示词（建议文件名「视频提示词.md」），预览校验后确认导入">⬆ 上传视频提示词</button>'
            : (doc.stage === 'script-source' || doc.stage === 'product-implant')
              ? '<button class="btn btn-ghost btn-sm" data-pd-upload-doc="' + esc(doc.stage) + '" ' +
                'title="上传 .md/.txt ' + (doc.stage === 'script-source' ? '原剧本（建议文件名「原剧本.md」）' : '植入版剧本（建议文件名「剧本.md」）') +
                '，预览统计后确认导入">⬆ 上传' + (doc.stage === 'script-source' ? '原剧本' : '剧本') + '</button>'
              : '') +
          ((doc.stage === 'script-source' || doc.stage === 'product-implant')
            ? '<button class="btn btn-ghost btn-sm" data-char-table-open="1">👥 人物表</button>' : '') +
          gotoBtn + '<span style="color:var(--txt2);font-size:12px">在本页直接生成/编辑，不用跳工作室</span></div>'
        : '';
      const emptyHint = doc.exists ? '' :
        '<div style="border:1px dashed var(--line);border-radius:12px;padding:16px;margin-bottom:10px;color:var(--txt2)">' +
        '<b style="color:var(--txt)">' + esc(doc.name) + ' 还没有内容</b>（' + esc(doc.path || '') + '）<br>' +
        (doc.stage
          ? '对应' + esc(flow.studio_label || '') + '第' + doc.step + '步「' + esc(doc.step_label || '') +
            '」，由「' + stageLabel + '」阶段（' + esc(doc.stage) + '）生成。当前生成套：' +
            (d.suite === 'muse' ? 'Muse 半自动：用上面生成条建任务，巡检自动生成回写后回本页确认。'
                                : '原配置：用上面生成条直接跑文本 API 生成。')
          : '它在生产剪辑阶段生成，或直接在下面编辑保存。') + '</div>';
      const docBtn = t => '<button class="btn btn-sm ' + (t.name === doc.name ? 'btn-primary' : 'btn-ghost') +
        '" data-ndoc="' + esc(t.name) + '" title="对应第' + t.step + '步 ' + esc(t.step_label || '') + '">' +
        esc((t.step_mark || '') + ' ' + t.name) +
        (t.status_label && t.status_label !== '已生成' ? '（' + esc(t.status_label) + '）' : '') + '</button>';
      const otherHtml = (d.other_texts || []).length
        ? '<details style="margin-bottom:8px"><summary style="color:var(--txt2);font-size:12px;cursor:pointer">' +
          '其他文档（不属于本流程，真实存在才显示）</summary>' +
          '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">' +
          d.other_texts.map(t => '<button class="btn btn-sm ' + (t.name === doc.name ? 'btn-primary' : 'btn-ghost') +
            '" data-ndoc="' + esc(t.name) + '">' + esc(t.name) + '</button>').join('') + '</div></details>' : '';
      return '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">' +
        d.texts.map(docBtn).join('') + '</div>' + otherHtml + stageGenBar + emptyHint +
        '<textarea id="nodeText" placeholder="点击这里粘贴全部内容，保存后即可进下一步" style="width:100%;box-sizing:border-box;min-height:420px;max-height:70vh;overflow-y:auto;overflow-x:hidden;font-family:ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:10px;padding:12px 14px">' +
        esc(doc.content) + '</textarea>' +
        '<div style="margin-top:8px"><button class="btn btn-primary btn-sm" id="nodeTextSave">保存回 ' + esc(doc.name) + '</button>' +
        '<span id="nodeMsg" style="margin-left:10px;color:var(--txt2);font-size:12px"></span></div>';
    }
    if (NODE.view === 'shots') {
      if ((d.flow || {}).key === 'product_drama') {
        return '<h3 style="margin:4px 0 6px">③⑤ 段卡片（段提示词 → 段视频生成）</h3>' +
          '<p style="color:var(--txt2);font-size:12px">与商品短剧工作室③段提示词、⑤视频生成同源数据：' +
          '段、上传素材、缺图、版本与选定版都读同一登记。生成走计费确认/Muse 队列，与工作室一致。</p>' +
          '<div id="nodeSegBox"><p style="color:var(--txt2)">加载段数据…</p></div>' +
          '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
      }
      if (!d.shots.length) return '<div style="border:1px dashed var(--line);border-radius:12px;padding:16px;color:var(--txt2)">' +
        '<b style="color:var(--txt)">暂无分镜</b>，在本页直接生成，或到「项目文本」手写 分镜.md。' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">' +
        '<input id="nodeStageInstr" placeholder="修改意见（可选）" style="flex:1;min-width:200px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<button class="btn btn-primary btn-sm" data-stage-gen="storyboard|分镜">' +
        (d.suite === 'muse' ? '建 Muse 任务生成分镜' : '生成分镜') + '</button></div></div>' +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
      const f = (s, k, label) => '<label style="font-size:12px;color:var(--txt2)">' + label +
        '<input data-shot="' + esc(s.id) + '" data-field="' + k + '" value="' + esc(s[k] || '') +
        '" style="width:100%;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>';
      return d.shots.map(s => '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">' +
        '<b>' + esc(s.id) + ' · ' + esc(s.title) + '</b>' +
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:8px">' +
        f(s, 'duration', '时长(秒)') + f(s, 'move', '运镜') + f(s, 'start', '起点') + f(s, 'action', '动作') +
        f(s, 'end', '终点') + f(s, 'dialogue', '台词') + f(s, 'reference', '输入参考图') + '</div>' +
        '<button class="btn btn-primary btn-sm" style="margin-top:8px" data-shot-save="' + esc(s.id) + '">保存此镜</button></div>').join('') +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
    }
    if (NODE.view === 'assets') {
      const isPd = (d.flow || {}).key === 'product_drama';
      const pdBanner = isPd
        ? '<div style="border:1px solid rgba(139,92,246,.45);border-radius:10px;padding:10px;margin-bottom:10px;font-size:13px">' +
          '对应商品短剧<b>第④步「设定图」</b>，在本页独立操作：直接传提示词生成设定图、上传替换、补齐段清单缺图，' +
          '结果登记回项目（工作室④同源可见）。产品包装用上传原图不重画。 ' +
          '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="product|4">↗ 工作室第4步</button>' +
          '<div id="nodePdAssetsBox" style="margin-top:10px"><p style="color:var(--txt2)">加载设定图清单…</p></div></div>' : '';
      const pdCustomForm = isPd
        ? '<div id="nodePdAssetForm" style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px">' +
          '<b>直接传提示词生成设定图</b><span style="color:var(--txt2);font-size:12px">（不用先有段提示词；生成后登记进项目设定图）</span>' +
          '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center">' +
          '<select id="pdKind" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<option value="character">人物</option><option value="scene">场景</option><option value="prop">道具</option>' +
          '<option value="product">产品图（上传原图）</option><option value="product_use">产品使用图</option></select>' +
          '<input id="pdName" placeholder="名称（如：阿强/客厅/湿巾使用）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<input id="pdFileId" placeholder="素材ID/文件名（可选，如 01_阿强.jpg）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px;min-width:200px">' +
          '<select id="pdAspect" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<option value="">比例（默认）</option><option>3:2</option><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option></select>' +
          '<select id="pdChannel" title="生图模型（默认火山 Seedream，选择会记住；付费禁用只能选 Muse）" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          pdChannelOptions(pdImageChannels(d), d.paid_allowed, false).map(op =>
            '<option value="' + esc(op.value) + '"' + (op.disabled ? ' disabled' : '') +
            (op.value === pdDefaultChannel(pdImageChannels(d), d.paid_allowed, false).value ? ' selected' : '') +
            '>' + esc(op.label) + '</option>').join('') + '</select></div>' +
          '<textarea id="pdPrompt" placeholder="设定图提示词（如：阿强，30岁，黑框眼镜，灰色卫衣，三视图+4表情，干净浅灰背景，无文字）" ' +
          'style="width:100%;min-height:76px;margin-top:8px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px"></textarea>' +
          '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center">' +
          '<label style="font-size:12px;color:var(--txt2)">参考图上传（参考图生图）<input type="file" id="pdRefFile" accept="image/*"></label>' +
          '<select id="pdRefPath" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
          '<option value="">或选已有参考图</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
          '<button class="btn btn-ghost btn-sm" id="pdCustomPreview">预览价</button>' +
          '<button class="btn btn-primary btn-sm" id="pdCustomGen">生成设定图</button>' +
          '<label class="btn btn-ghost btn-sm">上传图片作设定图<input type="file" id="pdUploadFile" accept="image/*" style="display:none"></label>' +
          '<span id="pdCustomMsg" style="color:var(--txt2);font-size:12px"></span></div></div>' : '';
      const list = d.assets.filter(a => NODE.cat === 'all' || a.category === NODE.cat);
      const inp = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
      return pdBanner + pdCustomForm + '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">' +
        [['all', '全部'], ['character', '角色创作'], ['scene', '场景创作'], ['prop', '道具创作'], ['product', '商品/产品使用']].map(([v, l]) =>
          '<button class="btn btn-sm ' + (NODE.cat === v ? 'btn-primary' : 'btn-ghost') + '" data-ncat="' + v + '">' + l + '</button>').join('') + '</div>' +
        '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px">' +
        list.map(a => '<div style="border:1px solid var(--line);border-radius:12px;padding:8px">' +
          '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
          '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
          '" style="width:100%;aspect-ratio:3/2;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in" onerror="this.style.display=\'none\'"></a>' +
          '<div style="font-size:12px;margin-top:6px"><b>' + esc(a.name) + '</b> ' + esc(a.look || '') + '<br>' +
          esc(a.ref) + ' · ' + CAT_LABEL[a.category] + ' · v' + a.version + ' · ' + esc(a.source) + (a.locked ? ' · 已锁定' : '') +
          dl(a.path, PID + '_' + a.name + (a.look ? '_' + a.look : '') + '_v' + a.version) +
          ' <button class="btn btn-ghost btn-sm" data-asset-lock="' + esc(a.ref) + '|' + (a.locked ? '0' : '1') + '">' +
          (a.locked ? '解锁' : '选定锁定') + '</button>' +
          ' <button class="btn btn-ghost btn-sm" data-asset-regen="' + esc(a.ref) + '" title="图片有问题时重新生成新版本，旧图保留可回退">重新生成</button>' +
          ((a.versions || []).length > 1 ? (a.versions || []).filter(v => v.version !== a.version).map(v =>
            ' <button class="btn btn-ghost btn-sm" data-asset-version="' + esc(a.ref) + '|' + v.version +
            '" title="回退到旧版本 v' + v.version + '（不删新版）">回退 v' + v.version + '</button>').join('') : '') +
          ' <button class="btn btn-ghost btn-sm" data-asset-del="' + esc(a.ref) + '">删除</button></div></div>').join('') +
        (list.length ? '' : '<p style="color:var(--txt2)">暂无参考图节点，用下面上传或生成。</p>') + '</div>' +
        '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:14px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
        '<select id="naCat" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        Object.keys(CAT_LABEL).map(c => '<option value="' + c + '">' + CAT_LABEL[c] + '</option>').join('') + '</select>' +
        inp('naName', '名称（人物/场景/道具）') + inp('naChar', '所属人物（道具时）') + inp('naLook', '造型（同人不同服装）') +
        '<select id="naSlot" title="人物设定图槽位" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">槽位（人物）</option><option value="turnaround">三视图+4表情</option><option value="expression">表情（补充）</option>' +
        '<option value="closeup">特写</option><option value="identity">身份图</option><option value="look">造型图</option></select>' +
        '<input type="file" id="naFile" accept="image/*"><button class="btn btn-ghost btn-sm" id="naUpload">上传/替换</button></div>' +
        '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
        '<textarea id="naPrompt" placeholder="直接传提示词：文生图/参考图生图（如：女主三视图+4表情，干净背景）" ' +
        'style="flex:1;min-width:260px;min-height:54px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:8px"></textarea>' +
        '<select id="naAspect" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">比例（默认）</option><option>3:2</option><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option></select>' +
        '<label style="font-size:12px;color:var(--txt2)">参考图上传<input type="file" id="naRefFile" accept="image/*"></label>' +
        '<select id="naMode" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="text_to_image">文生图</option><option value="image_to_image">参考图生图（Seedream/Kontext/Muse）</option></select>' +
        '<select id="naRef" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">选参考图</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + (a.look ? '/' + esc(a.look) : '') + '</option>').join('') + '</select>' +
        '<select id="naProvider" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="volcengine">火山 Seedream-5.0-flash · ¥0.12/张</option><option value="siliconflow">硅基流动 Kolors/Kontext</option><option value="minimax">MiniMax Image</option></select>' +
        '<select id="naModel" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></select>' +
        '<select id="naSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">跟随项目套（' + (d.suite === 'muse' ? 'Muse' : '原配置') + '）</option><option value="api">原配置</option><option value="muse">Muse</option></select>' +
        '<button class="btn btn-ghost btn-sm" id="naPreview">预览价</button>' +
        '<button class="btn btn-primary btn-sm" id="naGen">生成设定图/参考图</button><span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>';
    }
    if (NODE.view === 'video') {
      const tasks = (d.muse_tasks || []).filter(t => t.kind === 'video');
      const cap = d.capabilities || {};
      const inp2 = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
      const sel = (id, opts) => '<select id="' + id + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        opts.map(([v, l, dis]) => '<option value="' + v + '"' + (dis ? ' disabled' : '') + '>' + l + '</option>').join('') + '</select>';
      const tree = NODE.tree || { episodes: [] };
      const stColor = { '未生成': '#8a8f98', '生成中': '#f5c542', '待确认': '#4fa3f5', '已选定': '#4ff1a1', '首帧过期': '#f56c6c' };
      const treeHtml = tree.episodes.map(ep => {
        const cards = ep.segments.map(sg => {
          const sel = sg.versions.find(v => v.selected);
          return '<div style="border:1px solid var(--line);border-radius:12px;padding:10px;min-width:190px;flex:1">' +
            (sg.thumbnail ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
              encodeURIComponent(sg.thumbnail) + '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
              encodeURIComponent(sg.thumbnail) + '" style="width:100%;aspect-ratio:16/9;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in"></a>' : '') +
            '<div style="margin-top:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' +
            esc(sg.seg + ' ' + (sg.shots || []).join(',')) + '"><b>' + esc(sg.seg) + '</b> ' +
            esc(listSummaryText(sg.shots || [], '镜')) +
            ' <span style="color:' + (stColor[sg.status] || '#fff') + '">● ' + esc(sg.status) + '</span></div>' +
            '<div style="font-size:12px;color:var(--txt2)">版本 ' + sg.version_count +
            (sel ? ' · ★v' + sel.version + '（' + esc(sel.suite || sel.source || '') + '）' : '') +
            (sg.chain_prev ? ' · ⛓接 ' + esc(sg.chain_prev) : '') + '</div>' +
            sg.versions.map(v => '<div style="font-size:12px;margin-top:4px">' + (v.selected ? '★' : '☆') +
              ' v' + v.version + ' ' + esc(v.suite || v.source || '') +
              (v.exists ? ' <button class="btn btn-ghost btn-sm" data-seg-play="' + esc(v.path) + '">预览</button>' +
                (v.selected ? '' : '<button class="btn btn-ghost btn-sm" data-seg-select="' + esc(ep.episode) + '|' + esc(sg.seg) + '|' + v.version + '">选定</button>') +
                '<button class="btn btn-ghost btn-sm" data-seg-compare="' + esc(v.path) + '">对比</button>' +
                dl(v.path, PID + '_' + ep.episode + '_' + sg.seg + '_v' + v.version) +
                '<button class="btn btn-ghost btn-sm" data-seg-vdel="' + esc(ep.episode) + '|' + esc(sg.seg) + '|' + v.version + '">删除</button>' : '（未回写）') +
              '</div>').join('') +
            '<div style="margin-top:8px;display:flex;gap:4px;flex-wrap:wrap">' +
            '<label class="btn btn-ghost btn-sm">导入视频<input type="file" accept="video/*" style="display:none" data-seg-import="' + esc(ep.episode) + '|' + esc(sg.seg) + '"></label>' +
            '<button class="btn btn-ghost btn-sm" data-seg-dialogue="' + esc(ep.episode) + '|' + esc(sg.seg) + '">台词轨' +
            ((sg.dialogue || {}).overflow ? ' ⚠超长' : '') + '</button>' +
            '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|generate">①关键帧</button>' +
            '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|confirm">②确认关键帧</button>' +
            '<button class="btn btn-ghost btn-sm" data-seg-kf="' + esc(ep.episode) + '|' + esc(sg.seg) + '|video">③生成视频</button>' +
            '<button class="btn btn-ghost btn-sm" data-seg-del="' + esc(ep.episode) + '|' + esc(sg.seg) + '">删段</button></div>' +
            (sg.keyframe ? '<div style="font-size:12px;color:var(--txt2)">关键帧：' + esc(sg.keyframe.status) + ' ' + esc(sg.keyframe.path || '') +
              (sg.keyframe.path ? dl(sg.keyframe.path, PID + '_' + ep.episode + '_' + sg.seg + '_关键帧') : '') + '</div>' : '') +
            (NODE.seg === ep.episode + '|' + sg.seg ? dialogueHtml(ep.episode, sg) : '') +
            '</div>';
        }).join('');
        return '<div style="margin-bottom:16px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">' +
          '<b>' + esc(ep.episode) + '</b><span style="font-size:12px;color:var(--txt2)">剧集级生成套</span>' +
          ['api', 'muse'].map(v => '<button class="btn btn-sm ' + (ep.suite === v ? 'btn-primary' : 'btn-ghost') +
            '" data-ep-suite="' + esc(ep.episode) + '|' + v + '">' + (v === 'api' ? '原配置' : 'Muse') + '</button>').join('') +
          '<button class="btn btn-ghost btn-sm" data-ep-play="' + esc(ep.episode) + '">▶ 按集串看（' + ep.playable.length + '段）</button>' +
          '<button class="btn btn-ghost btn-sm" data-ep-export="' + esc(ep.episode) + '">整集导出 Muse 任务</button>' +
          '<input placeholder="新段号 如 1-2" id="newSeg-' + esc(ep.episode) + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:6px;width:110px">' +
          '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="newSegInsert-' + esc(ep.episode) + '"> 插入重排</label>' +
          '<button class="btn btn-ghost btn-sm" data-ep-newseg="' + esc(ep.episode) + '">新建视频段</button></div>' +
          '<div style="display:flex;gap:10px;flex-wrap:wrap">' + (cards || '<p style="color:var(--txt2)">暂无段，先跑分镜或新建段。</p>') + '</div></div>';
      }).join('');
      return '<h3 style="margin:4px 0 10px">视频工作树（集→段→镜头→版本）</h3>' + treeHtml +
        '<div id="segPlayer"></div>' +
        '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
        inp2('nvShot', '镜头ID 如 SHOT-EP001-01') + inp2('nvPrompt', '视频提示词') +
        sel('nvMode', [['text_to_video', '文生视频'], ['first_frame', '首帧生视频'],
          ['reference_image', '参考图生视频（仅Wan3）'], ['first_last_frame', '首尾帧生视频（仅Wan3）']]) +
        sel('nvProvider', [['wan3', 'Wan3'], ['minimax-h3', 'MiniMax-H3']]) +
        sel('nvSuite', [['', '跟随项目套'], ['api', '原配置'], ['muse', 'Muse']]) +
        inp2('nvChain', '连续上一镜ID（尾帧接力，可空）') +
        '<label style="font-size:12px;color:var(--txt2)">时长s<input id="nvDuration" type="number" min="2" max="30" value="5" style="width:64px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>' +
        sel('nvAspect', [['', '比例（项目）'], ['9:16', '9:16'], ['16:9', '16:9'], ['1:1', '1:1']]) +
        sel('nvRes', [['720P', '720P'], ['480P', '480P'], ['1080P', '1080P']]) +
        '<select id="nvFirst" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">首帧图（首帧/首尾帧模式）</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
        '<select id="nvLast" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">尾帧图（首尾帧模式）</option>' + d.assets.map(a => '<option value="' + esc(a.path) + '">' + esc(a.name) + '</option>').join('') + '</select>' +
        '<span style="font-size:12px;color:var(--txt2)">参考图多选：' +
        (d.assets.length ? d.assets.map(a => '<label style="margin-right:6px"><input type="checkbox" class="nvRef" value="' +
          esc(a.path) + '" data-role="' + esc(a.category) + '"> ' + esc(a.name) + (a.look ? '/' + esc(a.look) : '') + '</label>').join('')
          : '暂无资产') + '</span>' +
        '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="nvDialogue" checked> 台词声音</label>' +
        '<button class="btn btn-ghost btn-sm" id="nvPreview">Preview估价</button>' +
        '<button class="btn btn-primary btn-sm" id="nvGen">生成视频节点</button>' +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
        '<p style="color:var(--txt2)">本页只显示视频任务（链内串行、链间并行，一批最多6个）；' +
        '文本/图片/配音任务在左侧「🤖 Muse 队列」统一看。 ' +
        '<button class="btn btn-ghost btn-sm" data-goto-queue="1">打开 Muse 队列（全部类型）</button></p>' +
        (tasks.length ? tasks.map(museTaskHtml).join('')
          : '<p style="color:var(--txt2)">暂无视频 Muse 任务。</p>');
    }
    if (NODE.view === 'audio') {
      const inp3 = (id, ph) => '<input id="' + id + '" placeholder="' + ph + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">';
      return '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
        inp3('nauText', '配音文本') + inp3('nauShot', '镜头ID（可空）') +
        '<select id="nauProvider" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="minimax">MiniMax Speech</option><option value="siliconflow">硅基流动 CosyVoice2</option></select>' +
        '<select id="nauSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
        '<option value="">跟随项目套</option><option value="api">原配置</option><option value="muse">Muse</option></select>' +
        '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="nauConfirm"> 确认计费（原配置）</label>' +
        '<button class="btn btn-primary btn-sm" id="nauGen">生成配音节点</button>' +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>' +
        '<h3 style="margin:14px 0 8px">配音节点（试听/版本）</h3>' +
        ((d.audio || []).length ? d.audio.map(a => '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">' +
          '<span style="font-size:12px"><b>' + esc(a.name) + '</b>' + (a.version ? ' v' + a.version : '') +
          (a.suite ? ' · ' + esc(a.suite) : '') + (a.status ? ' · ' + esc(a.status) : '') + '</span>' +
          '<audio controls preload="none" src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
          encodeURIComponent(a.path) + '"></audio>' +
          dl(a.path, PID + '_' + a.name + (a.version ? '_v' + a.version : '')) + '</div>').join('')
          : '<p style="color:var(--txt2)">暂无配音产物，用上面表单或台词轨逐句导出生成。</p>');
    }
    if (NODE.view === 'materials') {
      const mats = (d.materials || []).filter(m => m.kind === 'image' && m.path);
      return '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:4px 0 10px">' +
        '<h3 style="margin:0;flex:1;min-width:220px">素材库（本项目图片，共 ' + mats.length + ' 张，可引用到节点）</h3>' +
        matUploadBtnHtml('nodeMatUpload') + '</div>' +
        '<div id="nodeMatUpStatus" style="font-size:12px;color:var(--txt2);margin-bottom:8px"></div>' +
        '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px">' +
        mats.map(m => '<div style="border:1px solid var(--line);border-radius:12px;padding:8px;min-width:0;overflow:hidden">' +
          '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
            encodeURIComponent(m.path) + '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) +
            '/nodes/asset/file?path=' + encodeURIComponent(m.path) + '" loading="lazy" style="width:100%;aspect-ratio:4/3;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in" onerror="this.style.display=\'none\'"></a>' +
          '<div style="font-size:12px;margin-top:6px;line-height:1.5">' +
          '<div title="' + esc(m.name) + '" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><b>' +
          esc(m.name) + '</b> · 图片</div>' +
          '<div title="' + esc(m.path) + '" style="color:var(--txt2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
          esc(m.path) + '</div>' +
          (m.suspect ? '<div title="' + esc(m.suspect_reason || '') + '" style="color:#f5c542;overflow:hidden;' +
            'text-overflow:ellipsis;white-space:nowrap">⚠ 疑似错图待处理：' + esc(m.suspect_reason || '') + '</div>' : '') +
          '<br>' + dl(m.path, PID + '_' + m.name) +
          '<button class="btn btn-ghost btn-sm" data-mat-ref="' + esc(m.path) + '">引用登记…</button>' +
          '</div></div>').join('') + '</div>' +
        (mats.length ? '' : '<p style="color:var(--txt2)">暂无图片，点上方「批量上传」添加（只收图片，③清单同名/词干自动关联④），或在图片节点生成。</p>') +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
    }
    if (NODE.view === 'characters') {
      const chars = d.characters || [];
      const SLOT = { turnaround: '三视图+4表情', expression: '表情（补充）', closeup: '特写', identity: '身份图', look: '造型图' };
      const FIELDS = ['不变特征', '识别标记', '正向提示词块', '负向提示词块', '固定音色（A套）', '固定音色（B套）'];
      const inp3 = (id, ph, val) => '<input id="' + id + '" placeholder="' + ph + '" value="' + esc(val || '') +
        '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px;min-width:180px">';
      const slotOpts = Object.keys(SLOT).map(s => '<option value="' + s + '">' + SLOT[s] + '</option>').join('');
      const card = c => '<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px">' +
        '<b style="font-size:15px">' + esc(c.name) + '</b> <span style="color:var(--txt2);font-size:12px">' +
        esc(c.bible_path) + ' · 已锁定 ' + (c.locked || []).length + ' 张' +
        ((c.looks || []).length ? ' · 造型：' + c.looks.map(esc).join('/') : '') + '</span>' +
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;margin:10px 0">' +
        FIELDS.map(k => '<label style="font-size:12px;color:var(--txt2)">' + k +
          '<input data-char="' + esc(c.name) + '" data-cfield="' + k + '" value="' + esc((c.fields || {})[k] || '') +
          '" style="width:100%;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px"></label>').join('') +
        '</div><button class="btn btn-primary btn-sm" data-char-save="' + esc(c.name) + '">保存人物圣经</button>' +
        Object.keys(SLOT).map(s => {
          const imgs = (c.slots || {})[s] || [];
          return '<div style="margin-top:10px"><b style="font-size:13px">' + SLOT[s] + '</b>' +
            (imgs.length ? '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">' + imgs.map(a =>
              '<div style="width:' + (s === 'turnaround' ? '300px;max-width:100%' : '180px') + '">' +
              '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
              '" target="_blank" title="点击打开原图大图"><img src="/api/projects/' + encodeURIComponent(PID) +
              '/nodes/asset/file?path=' + encodeURIComponent(a.path) +
              '" style="width:100%;aspect-ratio:' + (s === 'turnaround' ? '3/2' : '1/1') + ';object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in"></a>' +
              '<div style="font-size:12px">' + esc(a.ref) + ' v' + a.version + ' ' + esc(a.source) +
              (a.locked ? ' · 🔒已锁定' : '') + '<br><button class="btn btn-ghost btn-sm" data-asset-lock="' +
              esc(a.ref) + '|' + (a.locked ? '0' : '1') + '">' + (a.locked ? '解锁' : '选定锁定') + '</button>' +
              ' <button class="btn btn-ghost btn-sm" data-asset-regen="' + esc(a.ref) +
              '" title="图片有问题时重新生成新版本，旧图保留可回退">重新生成</button>' +
              ((a.versions || []).length > 1 ? (a.versions || []).filter(v => v.version !== a.version).map(v =>
                ' <button class="btn btn-ghost btn-sm" data-asset-version="' + esc(a.ref) + '|' + v.version +
                '" title="回退到旧版本 v' + v.version + '（不删新版）">回退 v' + v.version + '</button>').join('') : '') +
              dl(a.path, PID + '_' + c.name + '_' + SLOT[s] + '_v' + a.version) + '</div></div>').join('') + '</div>'
              : ' <span style="color:var(--txt2);font-size:12px">暂无，用下面上传/生成</span>') + '</div>';
        }).join('') +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:12px">' +
        '<select id="chSlot-' + esc(c.name) + '" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' + slotOpts + '</select>' +
        '<input type="file" id="chFile-' + esc(c.name) + '" accept="image/*">' +
        '<button class="btn btn-ghost btn-sm" data-char-upload="' + esc(c.name) + '">上传设定图</button>' +
        inp3('chPrompt-' + esc(c.name), '生成提示词（主设定图默认三视图+4表情同图，填人物特征/识别标记）') +
        '<label style="font-size:12px;color:var(--txt2)"><input type="checkbox" id="chConfirm-' + esc(c.name) + '"> 确认计费（原配置）</label>' +
        '<button class="btn btn-primary btn-sm" data-char-gen="' + esc(c.name) + '">生成设定图（' +
        (d.suite === 'muse' ? 'Muse建任务' : '原配置') + '）</button></div></div>';
      return '<h3 style="margin:4px 0 6px">人物保存区</h3>' +
        '<p style="color:var(--txt2);font-size:12px">人物设定图统一保存在项目 设定集/人物/&lt;角色&gt;/，登记 REF-CHAR；' +
        '主设定图统一一张图含三视图+4表情（喜/怒/哀/惊），表情槽仅作补充上传。选定锁定后，分镜/视频生成提及人名或指定人物时自动挂锁定设定图作参考。先锁资产再生成，前4镜先测一致性。</p>' +
        (chars.length ? chars.map(card).join('')
          : '<p style="color:var(--txt2)">还没有人物。先在下面新建人物，填识别标记，再上传/生成三视图+4表情设定图并锁定。</p>') +
        '<div style="border:1px dashed var(--line);border-radius:12px;padding:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
        inp3('chNewName', '新人物名') + inp3('chNewMark', '识别标记（如黑框眼镜+左手腕旧手表）') +
        inp3('chNewVoice', '固定音色（B套）') +
        '<button class="btn btn-primary btn-sm" id="chNew">新建人物</button>' +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span></div>';
    }
    if (NODE.view === 'drafts') {
      const items = d.trash || [];
      return '<h3 style="margin:4px 0 10px">草稿箱（软删除，可恢复）</h3>' +
        (items.length ? items.map(i => '<div style="border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:8px">' +
          esc(i.kind) + ' · ' + esc(i.ref || (i.seg + (i.version ? ' v' + i.version : ''))) + ' · ' + esc(i.ep || '') +
          ' <button class="btn btn-primary btn-sm" data-trash-restore="' + esc(i.id) + '">恢复</button></div>').join('')
          : '<p style="color:var(--txt2)">草稿箱为空。删除资产/视频版本/整段会先到这里，可恢复。</p>') +
        '<span id="nodeMsg" style="color:var(--txt2);font-size:12px"></span>';
    }
    return '<p style="color:var(--txt2)"></p>';
  }

  function bindNodeView() {
    const body = document.getElementById('nodesBody'), d = NODE.data;
    const msg = t => { const el = document.getElementById('nodeMsg');
      if (el) { const errN = (String(t).match(/ERROR:/g) || []).length;
        el.textContent = String(t).length > 220
          ? String(t).slice(0, 180) + ' …（共 ' + (errN || '多') + ' 条，点顶部横幅「展开详情」看全文）'
          : t;
        el.style.cssText = 'margin-left:10px;font-size:14px;font-weight:700;color:' +
        (/失败|冲突|未确认|超段/.test(t) ? '#ff7b7b' : '#7ee2b8'); }
      notify(t); };
    body.querySelectorAll('[data-ndoc]').forEach(b => b.onclick = () => { NODE.doc = b.dataset.ndoc; renderNodeWorkbench(); });
    body.querySelectorAll('[data-stage-gen]').forEach(b => b.onclick = () => {
      const [stage, label] = b.dataset.stageGen.split('|');
      const instr = (document.getElementById('nodeStageInstr') || {}).value || '';
      runStage(stage, label, b, { ep: (NODE.data || {}).episode, instruction: instr, suite: (NODE.data || {}).suite })
        .then(() => openNodeWorkbench());
    });
    body.querySelectorAll('[data-pd-upload-prompts]').forEach(b => b.onclick = () =>
      pdUploadSegmentPrompts((NODE.data || {}).episode || 'EP001',
        async () => { NODE.doc = '视频提示词.md'; openNodeWorkbench(); }));
    body.querySelectorAll('[data-char-table-open]').forEach(b => b.onclick = () =>
      openCharacterTable((NODE.data || {}).episode || 'EP001',
        async () => openNodeWorkbench()));
    body.querySelectorAll('[data-pd-upload-doc]').forEach(b => b.onclick = () =>
      pdUploadDoc(b.dataset.pdUploadDoc, (NODE.data || {}).episode || 'EP001',
        async (r) => { NODE.doc = r.save_as; openNodeWorkbench(); }));
    body.querySelectorAll('[data-goto-studio]').forEach(b => b.onclick = () => {
      const [studio, step] = b.dataset.gotoStudio.split('|');
      if (!studio) return;
      if (typeof state !== 'undefined' && state.projects) state.projects[studio] = PID;
      if (typeof window.jump === 'function') window.jump(studio, Number(step) || 1);
      else if (typeof window.showPage === 'function') window.showPage(studio);
    });
    const segBox = document.getElementById('nodeSegBox');
    if (segBox && !segBox.dataset.loaded) {
      segBox.dataset.loaded = '1';
      (async () => {
        const ep = (NODE.data || {}).episode || 'EP001';
        const isMuse = (NODE.data || {}).suite === 'muse';
        const modelOpts = (models, cur) => Object.keys(models || {}).map(k =>
          '<option value="' + k + '"' + (k === cur ? ' selected' : '') + '>' +
          esc(models[k].label) + ' · 段' + models[k].segment_seconds + 's · 参考图≤' +
          models[k].ref_image_max + '</option>').join('');
        try {
          const [sd, settings] = await Promise.all([
            api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/segments?ep=' + encodeURIComponent(ep)),
            api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/settings').catch(() => ({}))]);
          const models = settings.models || {};
          const curModel = 'seedance-2.5'; // 商品短剧固定 Seedance 2.5 480P
          const headBar =
            '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;border:1px solid var(--line);' +
            'border-radius:12px;padding:10px;margin-bottom:10px">' +
            '<b style="font-size:13px">③ 段提示词节点</b>' +
            '<select id="nodeSegModel" title="目标视频模型" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
            modelOpts(models, curModel) + '</select>' +
            '<input id="nodeSegInstr" placeholder="修改意见（可选，生成段提示词/视频时最高优先级）" ' +
            'style="flex:1;min-width:220px;background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
            '<button class="btn btn-primary btn-sm" id="nodeSegGenPrompts">' +
            (isMuse ? '建 Muse 任务' : '原配置') + (sd.segments.length ? '重新生成' : '生成') + '段提示词</button>' +
            '<button class="btn btn-ghost btn-sm" id="nodeSegUploadPrompts" ' +
            'title="上传 .md/.txt 视频提示词（建议文件名「视频提示词.md」），预览校验后确认导入">⬆ 上传视频提示词</button>' +
            '<span style="color:var(--txt2);font-size:12px">在本页直接生成，不用跳工作室；需先有②植入版剧本</span></div>';
          if (!sd.segments.length) {
            segBox.innerHTML = headBar +
              '<p style="color:var(--txt2)">还没有段：选目标模型、填修改意见，点上面在本页生成段提示词；' +
              '设定图可先到左侧「④ 设定图」直接传提示词生成。</p>';
            bindNodeView(); return;
          }
          segBox.innerHTML = headBar +
            '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px">' +
            '<b style="font-size:13px">⑤ 段视频生成</b>' +
            '<select id="nodeSegSuite" style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
            '<option value="">跟随项目套（' + (isMuse ? 'Muse ¥0' : '原配置') + '）</option>' +
            '<option value="muse">Muse ¥0</option><option value="api">原配置 API</option></select>' +
            '<label style="font-size:13px">分辨率 <select id="nodeSegResolution" ' +
            (isMuse ? 'disabled title="Muse ¥0 固定档位，不可选分辨率；切付费模型后可选" ' : 'title="切换分辨率，段价与总价实时联动" ') +
            'style="background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px">' +
            pdResolutionOptions(sd) + '</select></label>' +
            (isMuse ? '<span style="color:var(--txt2);font-size:12px">Muse ¥0 固定档位</span>' : '') +
            '<span style="color:var(--txt2);font-size:12px">模型 ' + esc(sd.model_label) + ' · ' + esc(sd.resolution) +
            ' · 共 ' + sd.segments.length + ' 段 / ' + sd.total_seconds + 's · 可生成段预览总价 ¥' +
            sd.preview_total_cost + (sd.price_estimated ? '（估算）' : '') +
            '<span data-seg-batch>' + esc(segBatchText(sd)) + '</span></span>' +
            '<button class="btn btn-primary btn-sm" id="nodeSegGenAll"' +
            (((sd.running_segments || []).length || (sd.unknown_segments || []).length) ? ' disabled title="已有段在生成中，不要重复提交"' : '') +
            '>' + ((sd.running_segments || []).length ? '⏳ 生成中…' : '一键生成全部') + '</button>' +
            '<button class="btn btn-ghost btn-sm" id="nodeSegSplice">拼接成片</button>' +
            '<button class="btn btn-ghost btn-sm" id="nodeSegDownloadZip" ' +
            'title="打包下载全部已选定版段视频，文件名按段序补零命名，方便剪辑">⬇ 批量下载选定版</button>' +
            (sd.splice ? '<a class="btn btn-ghost btn-sm" href="/api/projects/' +
              encodeURIComponent(PID) + '/nodes/asset/file?path=' +
              encodeURIComponent(sd.splice.path) + '&download=1&dl_name=' +
              encodeURIComponent(sd.splice.download_name) + '" download>⬇ 下载成片</a>' : '') +
            '<button class="btn btn-ghost btn-sm" style="font-size:11px;opacity:.65" data-goto-studio="product|5">↗ 工作室第5步</button></div>' +
            (sd.errors && sd.errors.length
              ? '<p style="color:#ff8a8e;font-size:12px">格式问题：' + esc(sd.errors.slice(0, 5).join('；')) + '</p>' : '') +
            segToolbarHtml(sd.segments) +
            '<div class="seg-grid">' + sd.segments.map(sg => {
              const thumbs = sg.uploads.map(u => '<div style="text-align:center">' + (u.exists
                ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                  encodeURIComponent(u.path) + '" target="_blank" title="图' + u.n + ' ' + esc(u.name) + '">' +
                  '<img src="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                  encodeURIComponent(u.path) + '" style="width:54px;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:6px;display:block"></a>'
                : missingThumbBox(u)) +
                '<div style="font-size:11px;color:var(--txt2);max-width:62px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' +
                esc(u.file) + '">图' + u.n + ' ' + esc(u.name) + '</div>' +
                '<label class="btn btn-ghost btn-sm" title="' + esc('上传任意图片，自动按资产名对应：' + u.file) + '" style="font-size:11px;padding:2px 6px">' + (u.exists ? '换图' : '上传') +
                '<input type="file" accept=".jpg,.jpeg,.png,.webp" style="display:none" data-node-seg-upload="' +
                esc(u.file) + '|' + esc(u.name) + '"></label></div>').join('');
              const sel = sg.versions.find(v => v.version === sg.selected);
              const video = sel ? '<video controls preload="metadata" src="/api/projects/' +
                encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(sel.path) + '"></video>' : '';
              return '<div class="seg-card" data-seg-card data-seg-index="' + sg.index +
                '" data-seg-tags="' + segTags(sg) + '">' +
                '<div class="seg-title"><b title="' + esc(sg.label || ('段' + sg.index)) + '｜' + esc(sg.title) + '">' +
                esc(sg.label || ('段' + sg.index)) + '｜' + esc(sg.title) + '</b><span class="seg-meta">' +
                segDurationText(sg) + '</span></div>' +
                '<div style="display:flex;gap:5px;flex-wrap:wrap">' + thumbs + '</div>' +
                '<div data-seg-status="' + sg.index + '" style="color:var(--txt2);font-size:12px">' + esc(segStatusText(sg)) + '</div>' +
                segMissingHtml(sg, '<button class="btn btn-ghost btn-sm" data-node-go-assets="1">去④补齐</button>') +
                '<details><summary style="color:var(--txt2);font-size:12px;cursor:pointer">提示词（可编辑）</summary>' +
                '<textarea data-node-seg-prompt="' + sg.index + '" style="width:100%;min-height:110px;margin-top:6px;' +
                'background:var(--panel);color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px;font-size:12px">' +
                esc(sg.prompt) + '</textarea>' +
                '<button class="btn btn-ghost btn-sm" style="margin-top:6px" data-node-seg-prompt-save="' +
                sg.index + '">保存本段提示词</button></details>' +
                video +
                '<div class="seg-actions"><div class="seg-act-row seg-act-main">' +
                '<button class="btn btn-primary btn-sm seg-gen-btn" data-node-seg-gen="' + sg.index +
                '" data-node-seg-missing="' + esc(sg.missing.join('、')) + '"' +
                (segJobActive(sg) ? ' disabled title="本段生成中，不要重复提交以免重复扣费"' : '') + '>' +
                (segJobUnknown(sg) ? '⚠ 状态不明' : (segJobActive(sg) ? '⏳ 生成中…' : (sg.versions.length ? '重新生成本段' : '生成本段'))) + '</button>' +
                (sel ? '<a class="btn btn-ghost btn-sm seg-dl-btn" href="' + segDlHref(sel, sg, ep) +
                  '" download title="下载选定版 v' + sel.version + '">下载</a>' : '') +
                '</div><div class="seg-act-row seg-act-sub"' +
                ((sg.versions.length || segJobRecoverable(sg) || segJobUnknown(sg)) ? '' : ' style="display:none"') +
                '><span class="seg-ver-chips">' + segChipsHtml(sg, true, ep) + '</span>' +
                segRecoverHtml(sg, '', 'data-node-seg-recover="' + sg.index + '"') +
                segResolveHtml(sg, '', 'data-node-seg-resolve="' + sg.index + '"') +
                '</div></div></div>';
            }).join('') + '</div>';
          segBox._segments = sd.segments;
          segBox._segEp = ep;
          segBox._segNode = true;
          segBox._segRefresh = () => openNodeWorkbench();
          bindSegToolbar(segBox);
          segPollIfRunning(sd, () => openNodeWorkbench(),
            () => api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/segments?ep=' + encodeURIComponent(ep)),
            segBox, ep);
          const nodeDlZip = segBox.querySelector('#nodeSegDownloadZip');
          if (nodeDlZip) nodeDlZip.onclick = () => downloadSelectedSegs(sd.segments, ep);
          segBox.querySelectorAll('[data-node-go-assets]').forEach(b => b.onclick = () => {
            NODE.view = 'assets'; renderNodeWorkbench(); });
          bindNodeView();
        } catch (e) { segBox.innerHTML = '<p>段数据加载失败：' + esc(e.message) + '</p>'; }
      })();
    }
    const nodeResEl = document.getElementById('nodeSegResolution');
    if (nodeResEl && !nodeResEl.dataset.wired) {
      nodeResEl.dataset.wired = '1';
      nodeResEl.onchange = async () => {
        nodeResEl.disabled = true;
        try {
          await pdSaveSettings({ resolution: nodeResEl.value });
          msg('分辨率已切换 ' + nodeResEl.value + '，段价与总价已更新');
          openNodeWorkbench();
        } catch (e) { msg('切换分辨率失败：' + e.message); nodeResEl.disabled = false; }
      };
    }
    const nodeModelEl = document.getElementById('nodeSegModel');
    if (nodeModelEl && !nodeModelEl.dataset.wired) {
      nodeModelEl.dataset.wired = '1';
      nodeModelEl.onchange = async () => {
        try {
          await pdSaveSettings({ target_model: nodeModelEl.value });
          msg('目标模型已切换，分辨率档位已按新模型刷新');
          openNodeWorkbench();
        } catch (e) { msg('切换模型失败：' + e.message); }
      };
    }
    const segSuiteVal = () => (document.getElementById('nodeSegSuite') || {}).value || null;
    const segResVal = () => (document.getElementById('nodeSegResolution') || {}).value || null;
    const segInstrVal = () => (document.getElementById('nodeSegInstr') || {}).value || '';
    const segModelVal = () => (document.getElementById('nodeSegModel') || {}).value || null;
    const uploadPromptsBtn = document.getElementById('nodeSegUploadPrompts');
    if (uploadPromptsBtn) uploadPromptsBtn.onclick = () =>
      pdUploadSegmentPrompts((NODE.data || {}).episode || 'EP001',
        async () => { openNodeWorkbench(); });
    const genPromptsBtn = document.getElementById('nodeSegGenPrompts');
    if (genPromptsBtn) genPromptsBtn.onclick = async () => {
      genPromptsBtn.disabled = true;
      try {
        const model = segModelVal();
        if (model) await api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/settings',
          { method: 'PUT', body: JSON.stringify({ target_model: model }) });
        await runStage('segment-prompts', '段视频提示词', genPromptsBtn,
          { ep: (NODE.data || {}).episode, instruction: segInstrVal(),
            suite: (NODE.data || {}).suite });
        openNodeWorkbench();
      } catch (e) { msg('生成段提示词失败：' + e.message); genPromptsBtn.disabled = false; }
    };
    body.querySelectorAll('[data-node-seg-prompt-save]').forEach(b => b.onclick = async () => {
      const idx = b.dataset.nodeSegPromptSave;
      const ta = body.querySelector('[data-node-seg-prompt="' + idx + '"]');
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const saved = await api('/api/projects/' + encodeURIComponent(PID) + '/product-drama/segments/' + idx +
          '/prompt?ep=' + encodeURIComponent(ep),
          { method: 'PUT', body: JSON.stringify({ prompt: ta.value }) });
        msg('段' + idx + ' 提示词已保存回 视频提示词.md' +
          (saved.duration_mismatch
            ? '；⏱ ' + saved.duration_mismatch.message : ''));
      } catch (e) { msg('保存提示词失败：' + e.message); }
    });
    body.querySelectorAll('[data-node-seg-upload]').forEach(inp => inp.onchange = async () => {
      const [file, name] = inp.dataset.nodeSegUpload.split('|');
      if (!inp.files[0]) return;
      if (!(await confirmUploadName(inp.files[0].name, file, exists))) { inp.value = ''; msg('已取消上传'); return; }
      const ep = (NODE.data || {}).episode || 'EP001';
      const kind = file.startsWith('s') && /s\d+_/.test(file) ? 'scene'
        : (/使用/.test(name) ? 'product_use' : (/产品|包装/.test(name) ? 'product' : 'prop'));
      try {
        await pdAssetUpload(inp.files[0], kind, name, file, ep);
        msg('已上传/替换 ' + file + '（旧图备份历史）'); openNodeWorkbench();
      } catch (e) { msg('上传失败：' + e.message); inp.value = ''; }
    });
    // 选版/恢复下载/解除拦截由 bindSegToolbar 委托增量处理，不整页刷新
    body.querySelectorAll('[data-node-seg-gen]').forEach(b => b.onclick = async () => {
      const idx = Number(b.dataset.nodeSegGen);
      if (b.dataset.nodeSegMissing) {
        msg('段' + idx + ' 还缺设定图：' + b.dataset.nodeSegMissing +
          '。先在卡片上上传，或到左侧「④ 设定图」补齐，再回来生成本段。');
        return;
      }
      const suite = segSuiteVal();
      const useMuse = suite === 'muse' || (!suite && (NODE.data || {}).suite === 'muse');
      const ep = (NODE.data || {}).episode || 'EP001';
      let seg = null, sd = null;
      try {
        sd = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/segments?ep=' + encodeURIComponent(ep));
        seg = (sd.segments || []).find(x => x.index === idx);
      } catch (e) { msg('段数据加载失败：' + e.message); return; }
      if (!seg) { msg('段' + idx + ' 不存在，刷新后再试'); return; }
      if (seg.ref_over_limit) {
        msg('段' + idx + ' 参考素材超限（图片≤10/视频≤5/音频≤5），回③拆段或减挂后再生成。');
        return;
      }
      const form = await segRegenForm(seg, { isMuse: useMuse, ep,
        modelLabel: sd.model_label, resolution: segResVal() || sd.resolution,
        instruction: segInstrVal(),
        extraWarn: (seg.mount_missing || []).length
          ? ' · 出镜漏挂：' + seg.mount_missing.map(x => x.name + (x.look || '')).join('、') +
            '（不阻断，脸可能不一致）' : '' });
      if (!form) return;
      b.disabled = true;
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/segments/' + idx + '/generate?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: JSON.stringify({ confirm: !useMuse, suite,
            model: segModelVal(), resolution: segResVal(),
            instruction: form.instruction, prompt_override: form.prompt }) });
        msg(useMuse ? '段' + idx + ' 已建 Muse 任务，巡检生成回写后确认选版'
                   : '段' + idx + ' 已提交生成（job ' + r.id + '），段卡显示生成中并自动更新，不要重复点');
        if (segBox) {
          segBox._segEp = ep;
          segBox._segNode = true;
          segBox._segRefresh = () => openNodeWorkbench();
          seg.job = { ...(seg.job || {}), model: sd.model_label,
            resolution: segResVal() || sd.resolution };
          segMarkRunning(segBox, seg);
        } else setTimeout(openNodeWorkbench, 800);
      } catch (e) { msg('生成失败：' + e.message); b.disabled = false; }
    });
    const genAllBtn = document.getElementById('nodeSegGenAll');
    if (genAllBtn) genAllBtn.onclick = async () => {
      const suite = segSuiteVal();
      const useMuse = suite === 'muse' || (!suite && (NODE.data || {}).suite === 'muse');
      if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
        message: 'API 套一键生成全部可生成段，将调用付费模型逐段生成。' }))) return;
      genAllBtn.disabled = true;
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/segments/generate-all?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: JSON.stringify({ confirm: !useMuse, suite,
            model: segModelVal(), resolution: segResVal(), instruction: segInstrVal() }) });
        msg(useMuse ? '已建 ' + r.created.length + ' 个 Muse 段任务（巡检≤6段/批）'
                    : '批量已提交（job ' + r.id + '，共 ' + r.total + ' 段），段卡显示排队/生成中并自动更新');
        setTimeout(openNodeWorkbench, 800);
      } catch (e) { msg('一键生成失败：' + e.message); genAllBtn.disabled = false; }
    };
    const spliceBtn = document.getElementById('nodeSegSplice');
    if (spliceBtn) spliceBtn.onclick = async () => {
      spliceBtn.disabled = true;
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/splice?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: '{}' });
        msg('成片已拼接：' + r.path + '（' + r.segments + ' 段）');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('拼接失败：' + e.message); spliceBtn.disabled = false; }
    };
    // ④设定图节点页内独立操作：清单/补缺图/传提示词生成/上传替换
    const pdBox = document.getElementById('nodePdAssetsBox');
    if (pdBox && !pdBox.dataset.loaded) {
      pdBox.dataset.loaded = '1';
      (async () => {
        const ep = (NODE.data || {}).episode || 'EP001';
        try {
          const d = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/assets?ep=' + encodeURIComponent(ep));
          const kindLabel = { character: '人物', scene: '场景首帧', prop: '道具',
                              product: '产品图（原图）', product_use: '产品使用图' };
          if (!d.assets.length) {
            pdBox.innerHTML = '<p style="color:var(--txt2);font-size:12px">还没有设定图清单：' +
              '用下面表单直接传提示词生成第一张，或生成③段提示词后这里按素材清单列缺图；' +
              '也可以先打开素材库批量上传自己生成的图片。</p>' +
              '<div class="btn-row">' + pdMaterialsBrowserBtn() + '</div>' +
              pdUnreferencedHtml(d);
            bindPdMaterialsBrowser(pdBox, async () => openNodeWorkbench());
            bindPdUnreferenced(pdBox, d, ep, async () => openNodeWorkbench());
            return;
          }
          pdBox.innerHTML = charTableBanner(d) +
            '<p style="color:var(--txt2);font-size:12px"><span data-asset-count>' + esc(assetCountText(d)) + '</span>' +
            ' <button class="btn btn-primary btn-sm" id="nodePdGenMissing"' +
            (((d.batch_job && ['queued', 'running'].includes(d.batch_job.status)) || !assetBatchCount(d))
              ? ' disabled title="没有可生成的缺图或批量生成进行中"' : '') +
            '>' + (assetBatchCount(d)
              ? '批量生成缺图（' + assetBatchCount(d) + ' 张）'
              : '批量生成缺图（无缺图）') + '</button>' +
            ' <label class="btn btn-ghost btn-sm" title="多选任意文件名图片，系统按③资产名自动对应命名；映射先确认">批量上传（自动对应）' +
            '<input type="file" multiple accept=".jpg,.jpeg,.png,.webp" style="display:none" id="nodePdBatchUpload"></label> ' +
            pdAssetsDownloadZipBtn(d, ep) + ' ' + pdMaterialsBrowserBtn() + '</p>' +
            assetProgressHtml(d) +
            '<div data-asset-grid style="display:flex;flex-wrap:wrap;gap:12px">' + d.assets.map(a =>
              '<div data-asset-card="' + esc(a.file) + '" data-asset-kind-text="' + esc((kindLabel[a.kind] || a.kind) + ' · ' + (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : '') + (a.custom ? ' · 自定义' : '')) + '" style="width:150px;display:flex;flex-direction:column;gap:4px' + (a.skip_generate ? ';opacity:.55;filter:grayscale(.6)' : '') + '"><div data-asset-thumb>' + (a.exists
                ? '<a href="/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' +
                  encodeURIComponent(a.path) + '&v=' + (a.mtime || 0) + '-' + (a.size || 0) + '" target="_blank" title="' + esc(a.file) + '"><img src="/api/projects/' +
                  encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.path) + '&v=' + (a.mtime || 0) + '-' + (a.size || 0) +
                  '" style="width:150px;max-width:100%;aspect-ratio:4/3;object-fit:contain;background:#111;border-radius:8px;display:block"></a>'
                : missingAssetBox(a)) + '</div>' +
              '<div data-asset-meta style="font-size:12px;color:var(--txt2);line-height:1.4">' +
              assetCardMeta(a, (kindLabel[a.kind] || a.kind) + ' · ' +
                (a.group || a.name) + (a.role_label ? ' · ' + a.role_label : '') +
                (a.custom ? ' · 自定义' : '')) + '</div>' +
              '<div data-asset-status="' + esc(a.file) + '" style="font-size:12px;line-height:1.5;color:' +
              (a.job && a.job.status === 'error' ? '#ff8a8e' : 'var(--txt2)') + '">' +
              esc(assetStatusText(a)) + '</div>' +
              '<div data-asset-actions style="display:flex;flex-wrap:wrap;gap:4px;margin-top:auto">' +
              (a.kind === 'product'
                ? '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" disabled title="产品图用上传原图，不 AI 重画">产品图用原图</button>'
                : '<button class="btn btn-ghost btn-sm" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px" data-pd-asset-gen="' + esc(a.file) + '|' + esc(a.kind) +
                  '|' + esc(a.name) + '" data-asset-gen-ready="改提示词重生" data-asset-gen-missing="传提示词生成"' + (assetJobActive(a) ? ' disabled title="本图生成中，不要重复提交"' : '') + '>' +
                  (assetJobActive(a) ? (a.job.status === 'queued' ? '⏳ 排队中…' : '⏳ 生成中…')
                    : (a.job && a.job.status === 'error' && !assetDownloadFailed(a) ? '重试生成' : (a.exists ? '改提示词重生' : '传提示词生成'))) + '</button>') +
              pdAssetMoreHtml(a, '<label class="btn btn-ghost btn-sm" title="' + esc('上传任意图片，自动按资产名对应：' + a.file) + '" style="flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-left:4px;padding-right:4px;text-align:center">' +
              (a.exists ? '上传替换' : '上传图片') + '<input type="file" accept=".jpg,.jpeg,.png,.webp" style="display:none" ' +
              'data-pd-asset-upload="' + esc(a.file) + '|' + esc(a.kind) + '|' + esc(a.name) + '|' + (a.exists ? '1' : '') + '"></label>') + '</div></div>').join('') + '</div>' +
            pdUnreferencedHtml(d);
          bindPdRedownload(pdBox, ep, async () => openNodeWorkbench()); bindPdAssetSkip(pdBox, ep, async () => openNodeWorkbench()); bindPdAssetDelete(pdBox, ep, async () => openNodeWorkbench());
          bindPdLibraryPick(pdBox, ep, async () => openNodeWorkbench());
          bindPdMaterialsBrowser(pdBox, async () => openNodeWorkbench());
          bindCharTableGen(pdBox, ep, async () => openNodeWorkbench()); bindCharPrompts(pdBox, ep, async () => openNodeWorkbench(), d);
          bindAssetPromptCards(pdBox, ep, async () => openNodeWorkbench());
          bindPdUnreferenced(pdBox, d, ep, async () => openNodeWorkbench());
          bindAssetCancel(pdBox, ep, async () => openNodeWorkbench(), () =>
            api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/assets?ep=' + encodeURIComponent(ep)));
          assetPollIfRunning(d, async () => openNodeWorkbench(), () =>
            api('/api/projects/' + encodeURIComponent(PID) +
              '/product-drama/assets?ep=' + encodeURIComponent(ep)), ep);
          const batchInp = pdBox.querySelector('#nodePdBatchUpload');
          if (batchInp) batchInp.onchange = async () => {
            if (!batchInp.files.length) return;
            msg('批量上传中（自动对应）…');
            const r = await pdAssetUploadBatch([...batchInp.files], d.assets, ep);
            msg(pdBatchResultText(r)); openNodeWorkbench();
          };
          bindNodeView();
        } catch (e) { pdBox.innerHTML = '<p>设定图清单加载失败：' + esc(e.message) + '</p>'; }
      })();
    }
    const pdChannels = pdImageChannels(d);
    const pdChanSel = document.getElementById('pdChannel');
    const pdCurrentChannel = () => pdChannelOf(pdChannels,
      (pdChanSel && pdChanSel.value) ||
      pdDefaultChannel(pdChannels, d.paid_allowed, false).value);
    if (pdChanSel && !pdChanSel.dataset.wired) {
      pdChanSel.dataset.wired = '1';
      pdChanSel.onchange = () => pdRememberChannel(pdChanSel.value);
    }
    const pdCustomBody = async (preview, confirm, chan) => {
      chan = chan || pdCurrentChannel();
      let refPath = (document.getElementById('pdRefPath') || {}).value || '';
      const refFile = (document.getElementById('pdRefFile') || {}).files;
      if (!preview && refFile && refFile[0]) {
        const fd = new FormData(); fd.append('file', refFile[0]);
        const qs = new URLSearchParams({ category: 'prop',
          name: '参考图_' + ((document.getElementById('pdName') || {}).value || '设定图') });
        const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/upload?' + qs, { method: 'POST', body: fd });
        if (!res.ok) throw new Error('参考图上传失败：' + res.status);
        refPath = (await res.json()).path;
      } else if (preview && refFile && refFile[0] && !refPath) {
        refPath = '输入/参考图/待上传.png';  // 预览只估价，参考图生图能力校验用占位路径
      }
      return { kind: document.getElementById('pdKind').value,
        name: document.getElementById('pdName').value.trim(),
        file_id: document.getElementById('pdFileId').value.trim(),
        prompt: document.getElementById('pdPrompt').value,
        ...pdChannelBody(chan),
        aspect: document.getElementById('pdAspect').value,
        reference_path: refPath, preview, confirm,
        allow_incomplete: !!window.__pdAllowIncomplete };
    };
    const pdMsg = t => { const el = document.getElementById('pdCustomMsg');
      if (el) el.textContent = t; notify(t); };
    const pdPreviewBtn = document.getElementById('pdCustomPreview');
    if (pdPreviewBtn) pdPreviewBtn.onclick = async () => {
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const chan = pdCurrentChannel();
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets/custom?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: JSON.stringify(await pdCustomBody(true, false, chan)) });
        pdMsg('预览价：' + pdChannelCostText(chan, 1) +
          (r.note ? '（' + r.note + '）' : ''));
      } catch (e) { pdMsg('预览失败：' + e.message); }
    };
    const pdGenBtn = document.getElementById('pdCustomGen');
    if (pdGenBtn) pdGenBtn.onclick = async () => {
      const kind = document.getElementById('pdKind').value;
      let chan = pdCurrentChannel();
      if (kind !== 'product') {
        const needsRef = kind === 'product_use' ||
          !!((document.getElementById('pdRefPath') || {}).value) ||
          !!(((document.getElementById('pdRefFile') || {}).files || [])[0]);
        const def = pdChannelUsable(chan, d.paid_allowed, needsRef) ? chan
          : pdDefaultChannel(pdChannels, d.paid_allowed, needsRef);
        const subOf = c => pdChannelCostText(c, 1) + (c.note ? ' · ' + c.note : '') +
          (d.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '');
        const v = await appForm({
          title: '生成设定图', icon: '🖼', sub: subOf(def),
          okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
          fields: [{ key: 'channel', label: '生图模型', type: 'select', value: def.value,
            options: pdChannelOptions(pdChannels, d.paid_allowed, needsRef),
            hint: '默认火山 Seedream；火山欠费时可换 Muse ¥0 或其他通道，选择会记住' }],
          onOpen: helpers => pdBindChannelForm(helpers, pdChannels, 1, subOf),
        });
        if (!v) return;
        chan = pdChannelOf(pdChannels, v.channel);
        pdRememberChannel(chan.value);
        if (pdChanSel) pdChanSel.value = chan.value;
      }
      window.__pdAllowIncomplete = false;
      const promptText = document.getElementById('pdPrompt').value || '';
      if (kind !== 'product' && /道具图[:：]场景首帧|提示词不完整/.test(promptText)) {
        if (!(await appConfirm({ icon: '⛔', title: '提示词不完整',
            msg: '提示词只剩模板空句、没有主体描述，生成会自由发挥。建议补充画面描述再生成。仍要按当前提示词生成吗？',
            okText: '仍要生成' }))) return;
        window.__pdAllowIncomplete = true;
      }
      pdGenBtn.disabled = true;
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets/custom?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: JSON.stringify(
              await pdCustomBody(false, chan.provider !== 'muse', chan)) });
        pdMsg(r.status === 'copied_original' ? '已用上传原图登记产品图 ' + r.file
          : r.suite === 'muse' ? '已提交 Muse 设定图生成，卡片显示排队/等待回写'
          : '已提交生成 ' + r.file + '（' + (r.model_label || '') + '），卡片显示生成中与已用时');
        setTimeout(openNodeWorkbench, 700);
      } catch (e) {
        pdMsg('生成失败：' + e.message + pdRetrySuffix(e.message) +
          '；可在确认框换 Muse ¥0 或其他生图模型重试');
        pdGenBtn.disabled = false;
      }
    };
    const pdUpload = document.getElementById('pdUploadFile');
    if (pdUpload) pdUpload.onchange = async () => {
      if (!pdUpload.files[0]) return;
      const ep = (NODE.data || {}).episode || 'EP001';
      const qs = new URLSearchParams({ kind: document.getElementById('pdKind').value,
        name: document.getElementById('pdName').value.trim() || pdUpload.files[0].name,
        file_id: document.getElementById('pdFileId').value.trim(), ep });
      const fd = new FormData(); fd.append('file', pdUpload.files[0]);
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
        '/product-drama/assets/upload?' + qs, { method: 'POST', body: fd });
      if (!res.ok) { pdMsg('上传失败：' + res.status); return; }
      pdMsg('设定图已上传登记'); openNodeWorkbench();
    };
    body.querySelectorAll('[data-pd-asset-gen]').forEach(b => b.onclick = async () => {
      const [file, kind, name] = b.dataset.pdAssetGen.split('|');
      document.getElementById('pdKind').value = kind;
      document.getElementById('pdName').value = name;
      document.getElementById('pdFileId').value = file;
      const ta = document.getElementById('pdPrompt');
      // 回填按③引用段总结的专属提示词（场景空镜/人物外貌），可改后生成
      try {
        const ep = (NODE.data || {}).episode || 'EP001';
        const dd = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets?ep=' + encodeURIComponent(ep));
        const hit = (dd.assets || []).find(x => x.file === file) || {};
        if (hit.prompt) ta.value = hit.prompt;
        pdMsg('已填入 ' + file + ' 的总结提示词，确认/改后点「生成设定图」' +
          (hit.prompt_note ? '；⚠ ' + hit.prompt_note : ''));
      } catch (e) { pdMsg('已填入 ' + file + '，改提示词后点「生成设定图」'); }
      ta.focus(); ta.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
    body.querySelectorAll('[data-pd-asset-upload]').forEach(inp => inp.onchange = async () => {
      const [file, kind, name, exists] = inp.dataset.pdAssetUpload.split('|');
      if (!inp.files[0]) return;
      if (!(await confirmUploadName(inp.files[0].name, file, exists))) { inp.value = ''; msg('已取消上传'); return; }
      const ep = (NODE.data || {}).episode || 'EP001';
      try {
        await pdAssetUpload(inp.files[0], kind, name, file, ep);
        msg('已上传 ' + file + '（旧图备份历史，工作室④同源可见）'); openNodeWorkbench();
      } catch (e) { msg('上传失败：' + e.message); inp.value = ''; }
    });
    const pdMissingBtn = document.getElementById('nodePdGenMissing');
    if (pdMissingBtn) pdMissingBtn.onclick = async () => {
      const ep = (NODE.data || {}).episode || 'EP001';
      let chan;
      let promptVariableOverrides = {};
      try {
        const dd = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets?ep=' + encodeURIComponent(ep));
        const incomplete = (dd.missing || []).filter(a => a.prompt_incomplete);
        const billable = (dd.missing || []).filter(a => a.kind !== 'product' && !a.prompt_incomplete);
        const channels = pdImageChannels(dd);
        const needsRef = billable.some(a => a.kind === 'product_use' ||
          String(a.prompt_note || '').includes('生成参考'));
        const def = pdDefaultChannel(channels, dd.paid_allowed, needsRef);
        const subOf = c => `生成全部缺图 ${(dd.missing || []).length} 张（其中计费 ${billable.length} 张）· ` +
          pdChannelCostText(c, billable.length) + (c.note ? ' · ' + c.note : '') +
          (incomplete.length ? ` · ⛔ 提示词不完整 ${incomplete.length} 张将跳过不计费（${incomplete.map(a => a.file).join('、')}），补充描述后单张生成` : '') +
          (dd.paid_allowed === false ? ' · 该账号未开通付费功能，只能选 Muse ¥0' : '') +
          ' · 每张提示词双框：固定框折叠只读，差异框可改（改后锁定）';
        const v = await appForm({
          title: '生成全部缺图', icon: '🖼', sub: subOf(def),
          okText: def.provider === 'muse' ? '建 Muse 任务' : '确认计费生成',
          fields: [{ key: 'channel', label: '生图模型（整批统一）', type: 'select',
            value: def.value,
            options: pdChannelOptions(channels, dd.paid_allowed, needsRef),
            hint: '默认火山 Seedream；火山欠费时可换 Muse ¥0 或其他通道，选择会记住' },
            ...billable.flatMap((a, i) => pdDualFields(
              'prompt_' + i, a, { collapseFixed: true, fileLabel: true }))],
          onOpen: helpers => pdBindChannelForm(helpers, channels, billable.length, subOf),
        });
        if (!v) return;
        chan = pdChannelOf(channels, v.channel);
        pdRememberChannel(chan.value);
        billable.forEach((a, i) => {
          const t = String(v['prompt_' + i + '_variable'] || '').trim();
          if (t !== String(a.prompt_variable || '').trim()) {
            promptVariableOverrides[a.file] = t;
          }
        });
      } catch (e) { msg('生成缺图失败：' + e.message); return; }
      pdMissingBtn.disabled = true;
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/assets/generate?ep=' + encodeURIComponent(ep),
          { method: 'POST', body: JSON.stringify({ confirm: chan.provider !== 'muse',
              prompt_variable_overrides: promptVariableOverrides,
              ...pdChannelBody(chan) }) });
        msg('批量生成已提交（共 ' + r.total + ' 张 · ' + (r.model_label || '') +
          '），看进度面板 x/N 与当前张，可取消未开始的');
        setTimeout(openNodeWorkbench, 700);
      } catch (e) {
        msg('生成缺图失败：' + e.message + pdRetrySuffix(e.message) +
          '；可在确认框换 Muse ¥0 或其他生图模型重试');
        pdMissingBtn.disabled = false;
      }
    };
    body.querySelectorAll('[data-ncat]').forEach(b => b.onclick = () => { NODE.cat = b.dataset.ncat; renderNodeWorkbench(); });
    body.querySelectorAll('[data-qkind]').forEach(b => b.onclick = () => { NODE.qKind = b.dataset.qkind; renderNodeWorkbench(); });
    body.querySelectorAll('[data-qstatus]').forEach(b => b.onclick = () => { NODE.qStatus = b.dataset.qstatus; renderNodeWorkbench(); });
    body.querySelectorAll('[data-goto-queue]').forEach(b => b.onclick = () => { NODE.view = 'queue'; renderNodeWorkbench(); });
    body.querySelectorAll('[data-char-save]').forEach(b => b.onclick = async () => {
      const fields = {};
      body.querySelectorAll('[data-char="' + b.dataset.charSave + '"]').forEach(i => { fields[i.dataset.cfield] = i.value; });
      try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/characters',
        { method: 'PUT', body: JSON.stringify({ name: b.dataset.charSave, fields }) }); msg('人物圣经已保存'); }
      catch (e) { msg('保存失败：' + e.message); }
    });
    const chNew = document.getElementById('chNew');
    if (chNew) chNew.onclick = async () => {
      try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/characters',
        { method: 'PUT', body: JSON.stringify({ name: document.getElementById('chNewName').value,
          fields: { '识别标记': document.getElementById('chNewMark').value,
                    '固定音色（B套）': document.getElementById('chNewVoice').value } }) });
        openNodeWorkbench(); } catch (e) { msg('新建失败：' + e.message); }
    };
    body.querySelectorAll('[data-asset-lock]').forEach(b => b.onclick = async () => {
      const [ref, locked] = b.dataset.assetLock.split('|');
      try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/lock?ref=' +
        encodeURIComponent(ref) + '&locked=' + (locked === '1'), { method: 'POST' });
        openNodeWorkbench(); } catch (e) { msg('锁定失败：' + e.message); }
    });
    body.querySelectorAll('[data-asset-regen]').forEach(b => b.onclick = async () => {
      const a = (d.assets || []).find(x => x.ref === b.dataset.assetRegen) || {};
      const v = await appForm({ icon: '🎨', title: '重新生成参考图', okText: '重新生成',
        sub: (a.name || b.dataset.assetRegen) + ' · 当前 v' + (a.version || 1) +
          ' · 新版不覆盖旧图，旧图保留可回退' + (d.suite === 'muse' ? ' · Muse 建任务 ¥0，队列预览确认后登记' : ' · 原配置计费'),
        fields: [
          { key: 'prompt', label: '提示词（可编辑，留空用默认）', type: 'textarea',
            placeholder: '留空则按资产名/槽位与视觉设定生成' },
          { key: 'note', label: '修改意见（可选）', placeholder: '如：眼镜框改细一点、背景换干净浅灰' }] });
      if (!v) return;
      let confirm = false;
      if (d.suite !== 'muse') {
        confirm = await appConfirm({ icon: '🎨', title: '原配置套重新生成',
          message: '将调 ' + ({ volcengine: '火山 Seedream-5.0-flash（¥0.12/张）', siliconflow: '硅基流动', minimax: 'MiniMax Image' }[(d.capabilities || {}).image_provider] || '默认生图通道') +
            ' 计费生成新版本参考图，旧图保留可回退。', okText: '确认出图' });
        if (!confirm) return;
      }
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/regenerate?ep=' + encodeURIComponent(d.episode || 'EP001'),
          { method: 'POST', body: JSON.stringify({ ref: b.dataset.assetRegen,
            prompt: v.prompt, note: v.note, confirm }) });
        msg(r.suite === 'muse' ? '已建重新生成任务 ' + r.task.task_id + '（目标 v' +
          r.task.target.version + '），巡检回写后到 Muse 队列预览确认，旧图保留'
          : '已重新生成新版本并登记，旧图保留可回退');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('重新生成失败：' + e.message); }
    });
    body.querySelectorAll('[data-asset-version]').forEach(b => b.onclick = async () => {
      const [ref, version] = b.dataset.assetVersion.split('|');
      try { await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/select-version?ref=' +
        encodeURIComponent(ref) + '&version=' + version, { method: 'POST' });
        msg('已回退到 v' + version + ' 并锁定（其他版本保留）'); openNodeWorkbench(); }
      catch (e) { msg('回退失败：' + e.message); }
    });
    body.querySelectorAll('[data-char-upload]').forEach(b => b.onclick = async () => {
      const name = b.dataset.charUpload, file = document.getElementById('chFile-' + name).files[0];
      if (!file) { msg('先选图片文件'); return; }
      const fd = new FormData(); fd.append('file', file);
      const qs = new URLSearchParams({ category: 'character', name,
        slot: document.getElementById('chSlot-' + name).value });
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/upload?' + qs,
        { method: 'POST', body: fd });
      if (!res.ok) {
        let detail = '';
        try { detail = (await res.json()).detail || ''; } catch (e) { /* 非 JSON 错误体 */ }
        msg('上传失败：' + (detail || res.status)); return;
      }
      msg('已上传 ' + name + ' 设定图'); openNodeWorkbench();
    });
    body.querySelectorAll('[data-char-gen]').forEach(b => b.onclick = async () => {
      const name = b.dataset.charGen;
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate', { method: 'POST',
          body: JSON.stringify({ kind: 'image', mode: 'text_to_image',
            prompt: document.getElementById('chPrompt-' + name).value,
            category: 'character', name, slot: document.getElementById('chSlot-' + name).value,
            node_type: 'character', fragments: ['asset_first', 'system_overlay', 'clean_bg'],
            confirm: document.getElementById('chConfirm-' + name).checked }) });
        msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已生成并保存到人物保存区');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('生成失败：' + e.message); }
    });
    const save = document.getElementById('nodeTextSave');
    if (save) save.onclick = async () => {
      const doc = d.texts.concat(d.other_texts || []).find(t => t.name === NODE.doc);
      if (!document.getElementById('nodeText').value.trim()) {
        return msg('内容为空，已拦截：不要存空文档覆盖 ' + doc.name + '，粘贴正文后再保存');
      }
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/text', { method: 'PUT',
          body: JSON.stringify({ name: doc.name, content: document.getElementById('nodeText').value, expected_mtime: doc.mtime }) });
        doc.mtime = r.mtime; doc.content = document.getElementById('nodeText').value;
        // 同步共享快照：切回工作室剧本页看到的是同一份最新文档，不再是旧版
        if (window.__REAL__ && window.__REAL__.pid === PID && window.__REAL__.docs) {
          window.__REAL__.docs[doc.name] = doc.content;
          if (window.__REAL__.doc_mtimes) window.__REAL__.doc_mtimes[doc.name] = r.mtime;
        }
        msg('已保存');
      } catch (e) { msg(e.status === 409 ? '冲突：文档已被修改，请刷新后合并' : '保存失败：' + e.message); }
    };
    body.querySelectorAll('[data-shot-save]').forEach(b => b.onclick = async () => {
      const fields = {};
      body.querySelectorAll('[data-shot="' + b.dataset.shotSave + '"]').forEach(i => {
        fields[{ duration: '时长', move: '运镜', start: '起点', action: '动作', end: '终点', dialogue: '台词', reference: '输入参考图' }[i.dataset.field]] = i.value;
      });
      const board = d.texts.find(t => t.name === '分镜.md');
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/shot', { method: 'PUT',
          body: JSON.stringify({ shot: b.dataset.shotSave, fields, expected_mtime: board ? board.mtime : null }) });
        if (board) board.mtime = r.mtime; msg('分镜已同步回 分镜.md');
      } catch (e) { msg(e.status === 409 ? '冲突：分镜已被修改，请刷新' : '保存失败：' + e.message); }
    });
    const up = document.getElementById('naUpload');
    if (up) up.onclick = async () => {
      const file = document.getElementById('naFile').files[0];
      if (!file) { msg('先选图片文件'); return; }
      const fd = new FormData(); fd.append('file', file);
      const qs = new URLSearchParams({ category: document.getElementById('naCat').value,
        name: document.getElementById('naName').value, character: document.getElementById('naChar').value,
        look: document.getElementById('naLook').value, slot: document.getElementById('naSlot').value });
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/upload?' + qs,
        { method: 'POST', body: fd });
      if (!res.ok) {
        let detail = '';
        try { detail = (await res.json()).detail || ''; } catch (e) { /* 非 JSON 错误体 */ }
        msg('上传失败：' + (detail || res.status)); return;
      }
      msg('已上传/替换设定图'); openNodeWorkbench();
    };
    const naBody = async (preview, confirm) => {
      let refPath = document.getElementById('naRef').value;
      const refFile = (document.getElementById('naRefFile') || {}).files;
      if (!preview && refFile && refFile[0]) {
        const fd = new FormData(); fd.append('file', refFile[0]);
        const qs = new URLSearchParams({ category: 'prop',
          name: '参考图_' + (document.getElementById('naName').value || '设定图') });
        const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/upload?' + qs, { method: 'POST', body: fd });
        if (!res.ok) throw new Error('参考图上传失败：' + res.status);
        refPath = (await res.json()).path;
      } else if (preview && refFile && refFile[0] && !refPath) {
        refPath = '输入/参考图/待上传.png';
      }
      const mode = refPath ? 'image_to_image' : document.getElementById('naMode').value;
      return { suite: document.getElementById('naSuite').value || null, kind: 'image',
        mode, prompt: document.getElementById('naPrompt').value,
        references: refPath ? [{ path: refPath, role: 'reference_image' }] : [],
        category: document.getElementById('naCat').value, name: document.getElementById('naName').value,
        character: document.getElementById('naChar').value, look: document.getElementById('naLook').value,
        slot: document.getElementById('naSlot').value,
        node_type: document.getElementById('naCat').value,
        params: { provider: document.getElementById('naProvider').value,
                  model: document.getElementById('naModel').value || null,
                  aspect_ratio: document.getElementById('naAspect').value || null },
        confirm, preview };
    };
    const naPreviewBtn = document.getElementById('naPreview');
    if (naPreviewBtn) naPreviewBtn.onclick = async () => {
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
          { method: 'POST', body: JSON.stringify(await naBody(true, false)) });
        msg('预览价：' + (r.suite === 'muse' ? 'Muse ¥0 建任务' :
          (r.provider || '') + ' ' + (r.model || '') + ' 预估 ¥' + (r.estimated_cost ?? 0)));
      } catch (e) { msg('预览失败：' + e.message); }
    };
    const gen = document.getElementById('naGen');
    if (gen) gen.onclick = async () => {
      const suite = document.getElementById('naSuite').value;
      const useMuse = suite === 'muse' || (!suite && d.suite === 'muse');
      if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
        message: '原配置 API 生成设定图，将调用付费生图模型。' }))) return;
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
          { method: 'POST', body: JSON.stringify(await naBody(false, !useMuse)) });
        msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已生成并保存到项目');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('生成失败：' + e.message); }
    };
    const prov = document.getElementById('naProvider'), modelSel = document.getElementById('naModel');
    if (prov && modelSel) {
      const fillModels = () => {
        const models = (((d.capabilities || {}).image || {})[prov.value] || {}).models || [];
        modelSel.innerHTML = models.map(m => '<option value="' + esc(m) + '">' + esc(m) + '</option>').join('');
      };
      prov.onchange = fillModels; fillModels();
    }
    const nvBody = preview => ({ suite: document.getElementById('nvSuite').value || null,
      kind: 'video', mode: document.getElementById('nvMode').value,
      prompt: document.getElementById('nvPrompt').value,
      node_type: 'shot', node_id: document.getElementById('nvShot').value,
      params: { provider: document.getElementById('nvProvider').value,
        duration: Number(document.getElementById('nvDuration').value || 5),
        ratio: document.getElementById('nvAspect').value || undefined,
        resolution: document.getElementById('nvRes').value,
        first_frame: document.getElementById('nvFirst').value || undefined,
        last_frame: document.getElementById('nvLast').value || undefined,
        dialogue_voice: document.getElementById('nvDialogue').checked,
        chain_prev: document.getElementById('nvChain').value },
      references: [...document.querySelectorAll('.nvRef:checked')].map(c => ({ path: c.value, role: c.dataset.role })),
      confirm: !preview, preview });
    const nvP = document.getElementById('nvPreview');
    if (nvP) nvP.onclick = async () => {
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
          { method: 'POST', body: JSON.stringify(nvBody(true)) });
        msg('Preview：' + (r.provider || r.suite) + ' ' + (r.mode || '') + ' 预估 ¥' + (r.estimated_cost ?? 0));
      } catch (e) { msg('Preview 失败：' + e.message); }
    };
    const nvG = document.getElementById('nvGen');
    if (nvG) nvG.onclick = async () => {
      const suite = document.getElementById('nvSuite').value;
      const useMuse = suite === 'muse' || (!suite && d.suite === 'muse');
      if (!useMuse && !(await appConfirm({ icon: '💰', title: '确认计费生成', okText: '确认计费',
        message: '原配置 API 生成视频，将调用付费视频模型（先点 Preview 可估价）。' }))) return;
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate',
          { method: 'POST', body: JSON.stringify(nvBody(false)) });
        msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '已提交生成');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('生成失败：' + e.message); }
    };
    const nauG = document.getElementById('nauGen');
    if (nauG) nauG.onclick = async () => {
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/generate', { method: 'POST',
          body: JSON.stringify({ suite: document.getElementById('nauSuite').value || null, kind: 'voice',
            mode: 'tts', prompt: document.getElementById('nauText').value, node_type: 'audio',
            node_id: document.getElementById('nauShot').value,
            params: { provider: document.getElementById('nauProvider').value },
            confirm: document.getElementById('nauConfirm').checked }) });
        msg(r.suite === 'muse' ? '已加入 Muse 任务队列：' + r.task.task_id : '配音已生成');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('配音失败：' + e.message); }
    };
    // 第三期视频工作树绑定
    const segApi = (path, opts) => api('/api/projects/' + encodeURIComponent(PID) + '/video-tree' + path, opts);
    body.querySelectorAll('[data-ep-suite]').forEach(b => b.onclick = async () => {
      const [ep, suite] = b.dataset.epSuite.split('|');
      b.disabled = true;
      try {
        await segApi('/episode-suite?ep=' + encodeURIComponent(ep) + '&suite=' + suite, { method: 'PUT' });
        notify(ep + ' 剧集级生成套已切到' + (suite === 'muse' ? ' Muse' : '原配置'));
        openNodeWorkbench();
      } catch (e) { b.disabled = false; msg('剧集级生成套切换失败：' + e.message); }
    });
    body.querySelectorAll('[data-seg-select]').forEach(b => b.onclick = async () => {
      const [ep, seg, v] = b.dataset.segSelect.split('|');
      await segApi('/select?ep=' + ep + '&seg=' + seg + '&version=' + v, { method: 'POST' }); openNodeWorkbench();
    });
    body.querySelectorAll('[data-seg-play]').forEach(b => b.onclick = () => {
      document.getElementById('segPlayer').innerHTML =
        '<video controls autoplay style="width:100%;max-height:420px;border-radius:12px" src="/api/projects/' +
        encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(b.dataset.segPlay) + '"></video>';
    });
    body.querySelectorAll('[data-ep-play]').forEach(b => b.onclick = () => {
      const ep = (NODE.tree.episodes || []).find(e => e.episode === b.dataset.epPlay);
      if (!ep || !ep.playable.length) { msg('本集还没有选定版本可串看'); return; }
      let i = 0;
      const box = document.getElementById('segPlayer');
      const playNext = () => {
        if (i >= ep.playable.length) { box.innerHTML = '<p style="color:var(--txt2)">串看结束</p>'; return; }
        box.innerHTML = '<video controls autoplay style="width:100%;max-height:420px;border-radius:12px" src="/api/projects/' +
          encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(ep.playable[i]) + '"></video>' +
          '<p style="font-size:12px;color:var(--txt2)">串看 ' + (i + 1) + '/' + ep.playable.length + '</p>';
        box.querySelector('video').onended = () => { i++; playNext(); };
      };
      playNext();
    });
    body.querySelectorAll('[data-ep-export]').forEach(b => b.onclick = async () => {
      try {
        const r = await segApi('/export-muse?ep=' + b.dataset.epExport, { method: 'POST' });
        msg('已导出 ' + r.created.length + ' 个 Muse 任务，分 ' + r.batches.length + ' 批（链串行）');
        setTimeout(openNodeWorkbench, 800);
      } catch (e) { msg('导出失败：' + e.message); }
    });
    body.querySelectorAll('[data-ep-newseg]').forEach(b => b.onclick = async () => {
      const ep = b.dataset.epNewseg;
      try {
        await segApi('/segments', { method: 'POST', body: JSON.stringify({
          ep, seg: document.getElementById('newSeg-' + ep).value.trim(),
          insert: document.getElementById('newSegInsert-' + ep).checked }) });
        openNodeWorkbench();
      } catch (e) { msg('新建段失败：' + e.message); }
    });
    body.querySelectorAll('[data-seg-import]').forEach(inp => inp.onchange = async () => {
      const [ep, seg] = inp.dataset.segImport.split('|');
      const fd = new FormData(); fd.append('file', inp.files[0]);
      const res = await fetch('/api/projects/' + encodeURIComponent(PID) +
        '/video-tree/import?ep=' + ep + '&seg=' + seg, { method: 'POST', body: fd });
      if (!res.ok) { msg('导入失败：' + res.status); return; }
      openNodeWorkbench();
    });
    body.querySelectorAll('[data-seg-dialogue]').forEach(b => b.onclick = () => {
      NODE.seg = NODE.seg === b.dataset.segDialogue ? null : b.dataset.segDialogue;
      renderNodeWorkbench();
    });
    body.querySelectorAll('[data-dl-save]').forEach(b => b.onclick = async () => {
      const [ep, seg] = b.dataset.dlSave.split('|');
      const rows = {};
      body.querySelectorAll('[data-dl]').forEach(i => {
        rows[i.dataset.dl] = rows[i.dataset.dl] || {};
        rows[i.dataset.dl][i.dataset.dk] = i.type === 'checkbox' ? i.checked : i.value;
      });
      const lines = Object.values(rows).filter(l => (l.text || '').trim())
        .map(l => ({ ...l, start: parseFloat(l.start) || 0, end: parseFloat(l.end) || 0 }));
      try {
        const r = await segApi('/dialogue', { method: 'PUT', body: JSON.stringify({ ep, seg, lines }) });
        msg(r.overflow ? '已保存，但台词总时长超段时长' : '台词轨已保存');
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('保存失败：' + e.message); }
    });
    body.querySelectorAll('[data-dl-dub]').forEach(b => b.onclick = async () => {
      const [ep, seg] = b.dataset.dlDub.split('|');
      try {
        const r = await segApi('/dubbing?ep=' + ep + '&seg=' + seg, { method: 'POST' });
        msg('已导出 ' + r.tasks.length + ' 句配音任务到 Muse 队列');
      } catch (e) { msg('导出失败：' + e.message); }
    });
    body.querySelectorAll('[data-seg-kf]').forEach(b => b.onclick = async () => {
      const [ep, seg, action] = b.dataset.segKf.split('|');
      try {
        await segApi('/keyframe?ep=' + ep + '&seg=' + seg + '&action=' + action + '&suite=muse', { method: 'POST' });
        msg({ generate: '关键帧任务已建（Muse），回写后点②确认', confirm: '关键帧已确认，可点③生成视频',
              video: '视频任务已建（Muse，关键帧为首帧）' }[action]);
        setTimeout(openNodeWorkbench, 600);
      } catch (e) { msg('关键帧流程失败：' + e.message); }
    });
    body.querySelectorAll('[data-seg-compare]').forEach(b => b.onclick = () => {
      NODE.compare = [...new Set([...NODE.compare, b.dataset.segCompare])].slice(-2);
      document.getElementById('segPlayer').innerHTML =
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px">' +
        NODE.compare.map(path => '<div><video controls style="width:100%;border-radius:12px" src="/api/projects/' +
          encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(path) + '"></video>' +
          '<p style="font-size:12px;color:var(--txt2)">' + esc(path) + '</p></div>').join('') + '</div>' +
        (NODE.compare.length < 2 ? '<p style="font-size:12px;color:var(--txt2)">再点另一个版本的「对比」并排播放</p>' : '');
    });
    const trashDel = async payload => {
      await api('/api/projects/' + encodeURIComponent(PID) + '/trash/delete',
        { method: 'POST', body: JSON.stringify(payload) });
      openNodeWorkbench();
    };
    body.querySelectorAll('[data-asset-del]').forEach(b => b.onclick = () =>
      trashDel({ kind: 'asset', ref: b.dataset.assetDel }).catch(e => msg('删除失败：' + e.message)));
    body.querySelectorAll('[data-seg-vdel]').forEach(b => b.onclick = () => {
      const [ep, seg, v] = b.dataset.segVdel.split('|');
      trashDel({ kind: 'video_version', ep, seg, version: parseInt(v) }).catch(e => msg('删除失败：' + e.message));
    });
    body.querySelectorAll('[data-seg-del]').forEach(b => b.onclick = () => {
      const [ep, seg] = b.dataset.segDel.split('|');
      trashDel({ kind: 'segment', ep, seg }).catch(e => msg('删除失败：' + e.message));
    });
    body.querySelectorAll('[data-trash-restore]').forEach(b => b.onclick = async () => {
      await api('/api/projects/' + encodeURIComponent(PID) + '/trash/' +
        encodeURIComponent(b.dataset.trashRestore) + '/restore', { method: 'POST' });
      openNodeWorkbench();
    });
    const nodeMatUp = body.querySelector('#nodeMatUpload');
    if (nodeMatUp) nodeMatUp.onclick = () => uploadMaterialsBatch(
      t => { const el = body.querySelector('#nodeMatUpStatus');
        if (el) el.textContent = t; },
      async () => { await openNodeWorkbench(); });
    body.querySelectorAll('[data-mat-ref]').forEach(b => b.onclick = () =>
      openMaterialReference(b.dataset.matRef, async r => {
        NODE.view = r.category === 'character' ? 'characters' : 'assets';
        if (r.category !== 'character') NODE.cat = r.category;
        await openNodeWorkbench();
        msg('✅ 已引用登记为 ' + r.ref + '「' + r.name + '」' + (r.locked ? '（已锁定）' : '') +
          '，已跳转到' + (r.category === 'character' ? '人物保存区' : '图片创作') + '查看');
      }));
    body.querySelectorAll('[data-task-doc]').forEach(b => b.onclick = async () => {
      const pre = b.parentElement.querySelector('[data-task-doc-body]');
      if (!pre) return;
      if (pre.style.display !== 'none') { pre.style.display = 'none'; return; }
      pre.style.display = 'block'; pre.textContent = '加载中…';
      try {
        const r = await fetch('/api/projects/' + encodeURIComponent(PID) +
          '/nodes/asset/file?path=' + encodeURIComponent(b.dataset.taskDoc));
        pre.textContent = r.ok ? (await r.text()).slice(0, 3000) : '文档读取失败（' + r.status + '）';
      } catch (e) { pre.textContent = '文档读取失败：' + e.message; }
    });
    body.querySelectorAll('[data-task-act]').forEach(b => b.onclick = async () => {
      const label = b.textContent;
      let regenQs = '';
      if (b.dataset.taskAct === 'confirm') {
        const all = NODE.queueTasks || (NODE.data && NODE.data.muse_tasks) || [];
        const t = all.find(x => String(x.task_id) === String(b.dataset.task));
        const stage = t && t.kind === 'text' && ((t.params || {}).stage || t.stage);
        if (stage) {
          const regen = await askRegenDownstream(stage);
          if (regen === null) return;
          regenQs = '&regen_downstream=' + regen;
        }
      }
      b.disabled = true; b.textContent = '处理中…';
      try {
        const r = await api('/api/projects/' + encodeURIComponent(PID) + '/muse-tasks/' +
          encodeURIComponent(b.dataset.task) + '/' + b.dataset.taskAct +
          '?ep=' + encodeURIComponent(b.dataset.taskEp || (META && META.episode) || 'EP001') + regenQs,
          { method: 'POST' });
        if (b.dataset.taskAct === 'claim') notify('已手动认领：到旁聊让 Muse 生成并回写，页面不会自己生成');
        if (b.dataset.taskAct === 'confirm') notify(r && r.next_task
          ? '已确认；已自动建下一阶段任务：' + (r.next_task.stage_label || r.next_task.stage || '') +
            '（' + r.next_task.task_id + '），巡检会自动生成回写'
          : (r && r.downstream_stale && r.downstream_stale.length
            ? '已确认；下游「' + r.downstream_stale.map(d => d.stage_label).join('、') +
              '」已标记过期需重生（未自动重生）'
            : '已确认选定'));
        /* 局部更新该任务状态，不整表重渲染：合并接口返回的任务，
           队列视图只 patch 变化卡片；视频页只替换这一张卡。 */
        const updated = (r && r.task_id) ? r : null;
        const mergeInto = arr => {
          if (!Array.isArray(arr) || !updated) return;
          const i = arr.findIndex(t => String(t.task_id) === String(updated.task_id));
          if (i >= 0) arr[i] = Object.assign({}, arr[i], updated);
        };
        mergeInto(NODE.queueTasks);
        if (NODE.data) mergeInto(NODE.data.muse_tasks);
        if (NODE.queueTasks) NODE.queueSig = museQueueSig(NODE.queueTasks);
        if (!patchMuseQueue() && updated) {
          const card = body.querySelector('[data-task-card="' + CSS.escape(String(updated.task_id)) + '"]');
          if (card) { card.replaceWith(museTaskCardEl(
            (NODE.data.muse_tasks || []).find(t => String(t.task_id) === String(updated.task_id)) || updated));
            bindNodeView(); }
        }
      } catch (e) {
        b.disabled = false; b.textContent = label;
        msg('队列动作失败：' + e.message);
      }
    });
  }

  ensureNodePage();
  ensureMuseAutoPage();
  bindAccountAvatar();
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
      const ob = bar.querySelector('#logoutBtn'); if (ob) ob.onclick = () => logout().then(() => { const b2 = document.getElementById('adminBar'); if (b2) b2.remove(); showLoginGate(); });
    }
  }

  /** 强制登录门：未登录时背景虚化暗化、不可交互，中央深色登录卡（与系统 UI 一致）。
   *  密码错在卡片内提示不刷新；登录成功移除遮罩并 reload 数据。 */
  function showLoginGate() {
    NEED_LOGIN = true;
    const bb = document.getElementById('backendBanner'); if (bb) bb.remove();
    if (document.getElementById('loginGate')) return;
    if (!document.getElementById('loginGateStyle')) {
      const st = document.createElement('style');
      st.id = 'loginGateStyle';
      st.textContent = `
        #loginGate{position:fixed;inset:0;z-index:2000;display:grid;place-items:center;
          background:rgba(8,10,14,.55);backdrop-filter:blur(14px) saturate(.8);
          -webkit-backdrop-filter:blur(14px) saturate(.8)}
        #loginGate .lg-card{width:min(380px,calc(100vw - 40px));box-sizing:border-box;
          background:var(--panel,#171a21);border:1px solid var(--line,rgba(255,255,255,.12));
          border-radius:16px;padding:28px 26px 24px;color:var(--txt,#e8eaf0);
          box-shadow:0 24px 64px rgba(0,0,0,.55)}
        #loginGate h3{margin:0 0 4px;font-size:17px}
        #loginGate .lg-sub{font-size:12.5px;color:var(--txt2,#9aa3b2);margin-bottom:8px}
        #loginGate label{display:block;font-size:11.5px;color:var(--txt2,#9aa3b2);margin:12px 0 5px}
        #loginGate .input{width:100%;box-sizing:border-box;background:var(--panel2,#0f1216);
          border:1px solid var(--line,rgba(255,255,255,.12));border-radius:9px;padding:10px 12px;
          color:var(--txt,#e8eaf0);font-size:13.5px;font-family:inherit;outline:none}
        #loginGate .input:focus{border-color:rgba(140,175,255,.55)}
        #loginGate .lg-err{display:none;margin-top:12px;padding:8px 11px;border-radius:8px;font-size:12px;
          background:rgba(226,105,95,.10);border:1px solid rgba(226,105,95,.35);color:#f0b6b0}
        #loginGate .lg-btn{width:100%;margin-top:18px;padding:11px;border:0;border-radius:10px;
          font-size:14px;cursor:pointer}
        body.login-locked{overflow:hidden}
      `;
      document.head.appendChild(st);
    }
    const el = document.createElement('div');
    el.id = 'loginGate';
    el.innerHTML = `<div class="lg-card">
        <h3>🔑 登录</h3>
        <div class="lg-sub">AI 视频与漫剧工作台 · 使用管理员分配的账号登录</div>
        <label for="lgUser">用户名</label>
        <input class="input" id="lgUser" placeholder="输入用户名" autocomplete="username">
        <label for="lgPwd">密码</label>
        <input class="input" id="lgPwd" type="password" placeholder="输入密码" autocomplete="current-password">
        <div class="lg-err" id="lgErr"></div>
        <button class="btn btn-primary lg-btn" id="lgBtn">登录</button>
      </div>`;
    document.body.appendChild(el);
    document.body.classList.add('login-locked');
    const err = el.querySelector('#lgErr');
    const submit = async () => {
      const username = el.querySelector('#lgUser').value.trim();
      const password = el.querySelector('#lgPwd').value;
      if (!username || !password) { err.style.display = 'block'; err.textContent = '请输入用户名和密码'; return; }
      const btn = el.querySelector('#lgBtn');
      btn.disabled = true; btn.textContent = '登录中…';
      try {
        const lr = await api('/api/login', { method: 'POST', body: JSON.stringify({ username, password }) });
        setPaidEnabled(lr.paid_enabled); PAID_STATE_LOADED = true;
        NEED_LOGIN = false;
        const bb = document.getElementById('backendBanner'); if (bb) bb.remove();
        el.remove();
        document.body.classList.remove('login-locked');
        notify('登录成功 ✓');
        const bar = document.getElementById('adminBar'); if (bar) bar.remove();
        if (VIDEO_MODE) videoLanding(); else if (SHORT_MODE) shortLanding(); else reload();
        cvPaintRecords();   // 切账号后按当前账号重拉创作记录，不能残留上一账号卡片
      } catch (e) {
        err.style.display = 'block';
        err.textContent = '登录失败：' + e.message;
        btn.disabled = false; btn.textContent = '登录';
      }
    };
    el.querySelector('#lgBtn').onclick = submit;
    el.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); submit(); } });
    setTimeout(() => { try { el.querySelector('#lgUser').focus(); } catch (e) {} }, 30);
  }
  const loginDialog = showLoginGate;

  async function logout() {
    try { await api('/api/logout', { method: 'POST' }); } catch (e) {}
    const box = cvEl('cvResults'); if (box) box.innerHTML = '';   // 登出即清创作卡片，防下一账号看到上一账号作品
  }

  /** 右上角「万」头像菜单：当前账号 / 账号管理（仅管理员）/ 退出登录。 */
  async function accountMenu() {
    let sess = { authed: false };
    try { sess = await api('/api/session'); } catch (e) {}
    if (!sess.authed) { loginDialog(); return; }
    setPaidEnabled(sess.paid_enabled); PAID_STATE_LOADED = true;
    const old = document.getElementById('accountMenu');
    if (old) { old.remove(); return; }
    const m = document.createElement('div');
    m.id = 'accountMenu';
    m.style.cssText = 'position:fixed;top:52px;right:16px;z-index:999;min-width:210px;padding:10px;' +
      'border:1px solid rgba(255,255,255,.12);border-radius:12px;background:#171a21;color:#e8eaf0;' +
      'box-shadow:0 12px 32px rgba(0,0,0,.45);font-size:13px';
    m.innerHTML = `<div style="padding:4px 8px 8px;border-bottom:1px solid rgba(255,255,255,.08)">
        <b>${esc(sess.username)}</b> <span style="color:#9aa3b2">${sess.role === 'admin' ? '管理员' : '普通账号'}</span>
        <div style="margin-top:4px;color:${sess.paid_enabled === false ? '#ff8a8e' : '#9aa3b2'}">付费功能：${sess.role === 'admin' ? '允许（管理员永远允许）' : (sess.paid_enabled === false ? '未开通（Muse ¥0 可用）' : '已开通')}</div></div>
      ${sess.role === 'admin' ? '<button class="btn btn-ghost btn-sm" id="acctAdminBtn" style="display:block;width:100%;text-align:left;margin-top:6px">👥 账号管理</button>' : ''}
      <button class="btn btn-ghost btn-sm" id="acctLogoutBtn" style="display:block;width:100%;text-align:left;margin-top:6px">退出登录</button>`;
    document.body.appendChild(m);
    const ab = m.querySelector('#acctAdminBtn');
    if (ab) ab.onclick = () => { m.remove(); accountAdminDialog(); };
    m.querySelector('#acctLogoutBtn').onclick = () => { m.remove(); logout().then(() => { const b2 = document.getElementById('adminBar'); if (b2) b2.remove(); showLoginGate(); }); };
    setTimeout(() => document.addEventListener('click', function h(ev) {
      if (!m.contains(ev.target)) { m.remove(); document.removeEventListener('click', h); }
    }), 0);
  }

  /** 绑定右上角头像。必须独立于项目数据加载：未选项目/未登录时 reload() 提前返回，
   *  若只在 enhanceHome 里绑，首页点头像会毫无反应。脚本初始化即绑，enhanceHome 兜底重绑。 */
  function bindAccountAvatar() {
    const av = document.getElementById('accountAvatar');
    if (av && !av.dataset.bound) { av.dataset.bound = '1'; av.onclick = () => accountMenu(); }
  }

  /** 账号管理面板（仅管理员）：每行直接操作——付费功能开关/改密码/改级别/删除，
   *  底部新增账号。付费切换即调 PUT /api/admin/users/{username}/paid 并刷新列表；
   *  管理员行付费开关禁用并说明；自己/最后一个管理员的降级与删除禁用并说明。 */
  async function accountAdminDialog() {
    let list = [], me = '';
    try {
      list = await api('/api/admin/users');
      me = (await api('/api/session')).username || '';
    } catch (e) { notify(e.message); return; }
    const old = document.getElementById('accountAdmin');
    if (old) old.remove();
    const el = document.createElement('div');
    el.className = 'modal on';
    el.id = 'accountAdmin';
    el.innerHTML = '<div class="box" style="width:min(720px,100%)">' +
      '<h3>👥 账号管理</h3>' +
      '<div class="sub">每行可直接改密码、改级别、删除，或开关付费功能：关闭后该账号所有付费 API 生成' +
      '（创作页/工作室/节点/画布/商品短剧）都会被服务端拦截，Muse ¥0 通道仍可用。管理员永远允许。' +
      '用户名不能改名（项目归属以用户名为键）。</div>' +
      '<div id="acctList"></div>' +
      '<div class="cf-actions">' +
      '<button class="btn btn-ghost" data-acct="add" style="margin-right:auto">➕ 新增账号</button>' +
      '<button class="btn btn-primary" data-acct="close">关闭</button></div></div>';
    document.body.appendChild(el);
    const listEl = el.querySelector('#acctList');
    const paint = () => {
      if (!list.length) {
        listEl.innerHTML = '<div class="hint">暂无账号</div>';
        return;
      }
      listEl.innerHTML = list.map(u => {
        const isAdmin = u.role === 'admin';
        const allowed = u.paid_enabled !== false;
        const tag = allowed
          ? '<span style="background:rgba(79,241,193,.14);color:#4ff1c1;border-radius:999px;padding:2px 9px;font-size:11.5px">付费功能：允许</span>'
          : '<span style="background:rgba(226,105,95,.16);color:#ff9d94;border-radius:999px;padding:2px 9px;font-size:11.5px">付费功能：禁止</span>';
        const btn = isAdmin
          ? '<button class="btn btn-ghost btn-sm" disabled title="管理员账号的付费功能永远允许，不能关闭">管理员不可关</button>'
          : '<button class="btn ' + (allowed ? 'btn-ghost' : 'btn-primary') + ' btn-sm" data-paid-toggle="' +
            esc(u.username) + '" data-next="' + (allowed ? '0' : '1') + '">' +
            (allowed ? '关闭付费功能' : '开通付费功能') + '</button>';
        const adminCount = list.filter(x => x.role === 'admin').length;
        const isSelf = u.username === me;
        const lastAdmin = isAdmin && adminCount <= 1;
        const roleDis = isSelf || lastAdmin;
        const roleTitle = isSelf ? '不能把自己降级' : (lastAdmin ? '不能降级最后一个管理员' : '');
        const delDis = isSelf || lastAdmin;
        const delTitle = isSelf ? '不能删除自己' : (lastAdmin ? '不能删除最后一个管理员' : '');
        const act = (name, label, dis, title) =>
          '<button class="btn btn-ghost btn-sm" data-acct-action="' + name +
          '" data-username="' + esc(u.username) + '"' +
          (dis ? ' disabled title="' + title + '"' : '') + '>' + label + '</button>';
        const actions = act('password', '改密码', false, '') +
          act('role', isAdmin ? '降为普通' : '升为管理员', roleDis, roleTitle) +
          act('delete', '删除', delDis, delTitle);
        return '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;' +
          'padding:9px 2px;border-bottom:1px solid rgba(255,255,255,.07)">' +
          '<b>' + esc(u.username) + (isSelf ? '（我）' : '') + '</b>' +
          '<span style="color:#9aa3b2;font-size:12px">' + (isAdmin ? '管理员' : '普通账号') + '</span>' +
          tag + '<span style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">' +
          btn + actions + '</span></div>';
      }).join('');
      listEl.querySelectorAll('[data-paid-toggle]').forEach(b => {
        b.onclick = async () => {
          const username = b.dataset.paidToggle;
          const next = b.dataset.next === '1';
          b.disabled = true;
          b.textContent = '切换中…';
          try {
            await api('/api/admin/users/' + encodeURIComponent(username) + '/paid',
              { method: 'PUT', body: JSON.stringify({ paid_enabled: next }) });
            list = await api('/api/admin/users');
            paint();
            notify((next ? '已开通 ' : '已关闭 ') + username + ' 的付费功能 ✓');
          } catch (e) {
            paint();
            notify('权限切换失败：' + e.message);
          }
        };
      });
      listEl.querySelectorAll('[data-acct-action]').forEach(b => {
        b.onclick = async () => {
          const u = list.find(x => x.username === b.dataset.username);
          if (!u) return;
          close();
          let r = '';
          if (b.dataset.acctAction === 'password') r = await accountPasswordForm(u, u.username === me);
          else if (b.dataset.acctAction === 'role') await accountRoleForm(u);
          else await accountDeleteForm(u);
          if (r === 'self') { notify('自己的密码已修改，请用新密码重新登录'); location.reload(); return; }
          accountAdminDialog();  // 操作完回列表，状态一眼可见（取消也回）
        };
      });
    };
    paint();
    const close = () => { document.removeEventListener('keydown', onKey, true); el.remove(); };
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    document.addEventListener('keydown', onKey, true);
    el.onclick = (e) => { if (e.target === el) close(); };
    el.querySelector('[data-acct="close"]').onclick = close;
    el.querySelector('[data-acct="add"]').onclick = async () => {
      close();
      await accountAddForm();
      accountAdminDialog();  // 操作完回列表，状态一眼可见（取消也回）
    };
  }

  /** 新增账号：用户名/密码/级别/付费功能初始开关，重名服务端明确报错。 */
  async function accountAddForm() {
    const v = await appForm({
      icon: '➕', title: '新增账号',
      sub: '用户名创建后不能改名（项目归属以用户名为键），请一次填对。',
      fields: [
        { key: 'username', label: '用户名', placeholder: '新账号用户名' },
        { key: 'pwd', label: '密码', type: 'password', placeholder: '设置登录密码' },
        { key: 'pwd2', label: '确认密码', type: 'password', placeholder: '再输入一次' },
        { key: 'role', label: '级别', type: 'select', value: 'user',
          options: [{ value: 'user', label: '普通账号' }, { value: 'admin', label: '管理员' }] },
        { key: 'paid', label: '付费功能', type: 'select', value: '1',
          options: [{ value: '1', label: '允许' }, { value: '0', label: '禁止（Muse ¥0 仍可用）' }] }
      ],
      okText: '创建账号',
      validate: x => (!x.username.trim() ? '请输入用户名'
        : (!x.pwd ? '请输入密码' : (x.pwd !== x.pwd2 ? '两次输入的密码不一致' : '')))
    });
    if (!v) return;
    try {
      await api('/api/admin/users', { method: 'POST', body: JSON.stringify({
        username: v.username.trim(), password: v.pwd, role: v.role,
        paid_enabled: v.paid === '1' }) });
      notify('账号「' + v.username.trim() + '」已创建 ✓');
    } catch (e) { notify('新增账号失败：' + e.message); }
  }

  /** 改密码：管理员改任意账号；改自己须验当前密码。改完旧会话失效。
   *  返回 'self' 表示改的是自己（当前会话已失效，调用方刷新回登录）。 */
  async function accountPasswordForm(u, isSelf) {
    const fields = [];
    if (isSelf) fields.push({ key: 'cur', label: '当前密码', type: 'password', placeholder: '验证身份' });
    fields.push(
      { key: 'pwd', label: '新密码', type: 'password', placeholder: '设置新密码' },
      { key: 'pwd2', label: '确认新密码', type: 'password', placeholder: '再输入一次' });
    const v = await appForm({
      icon: '🔑', title: '改密码：' + u.username,
      sub: '改完后该账号在所有设备上的旧登录都会失效，须用新密码重新登录。',
      fields, okText: '保存新密码',
      validate: x => ((isSelf && !x.cur) ? '请输入当前密码'
        : (!x.pwd ? '请输入新密码' : (x.pwd !== x.pwd2 ? '两次输入的新密码不一致' : '')))
    });
    if (!v) return '';
    try {
      await api('/api/admin/users/' + encodeURIComponent(u.username) + '/password',
        { method: 'POST', body: JSON.stringify({
          password: v.pwd, current_password: isSelf ? v.cur : null }) });
      notify('「' + u.username + '」密码已修改，旧登录已失效 ✓');
      return isSelf ? 'self' : 'done';
    } catch (e) { notify('改密码失败：' + e.message); return ''; }
  }

  /** 改级别：普通 ↔ 管理员，确认弹窗说明影响；护栏服务端同样拦截。 */
  async function accountRoleForm(u) {
    const toAdmin = u.role !== 'admin';
    const ok = await appConfirm({
      icon: '🎚️', title: (toAdmin ? '升为管理员：' : '降为普通账号：') + u.username,
      message: toAdmin
        ? '升为管理员后：可见全部项目、可管理账号、付费功能永远允许。立即生效。'
        : '降为普通账号后：只能看自己的项目、不能管理账号，付费功能按原开关判定（当前' +
          (u.paid_enabled === false ? '禁止' : '允许') + '）。立即生效。',
      okText: toAdmin ? '升为管理员' : '降为普通账号'
    });
    if (!ok) return;
    try {
      await api('/api/admin/users/' + encodeURIComponent(u.username) + '/role',
        { method: 'PUT', body: JSON.stringify({ role: toAdmin ? 'admin' : 'user' }) });
      notify('「' + u.username + '」已' + (toAdmin ? '升为管理员' : '降为普通账号') + ' ✓');
    } catch (e) { notify('改级别失败：' + e.message); }
  }

  /** 删除账号：二次确认点名账号；项目数据不随账号删除。 */
  async function accountDeleteForm(u) {
    const ok = await appConfirm({
      icon: '🗑️', title: '删除账号：' + u.username, danger: true,
      message: '删除后「' + u.username + '」不能再登录，已登录会话立即失效。' +
        '其项目数据不会随账号删除，项目归属仍记在该用户名下，管理员仍可查看和管理。',
      okText: '删除账号'
    });
    if (!ok) return;
    try {
      await api('/api/admin/users/' + encodeURIComponent(u.username), { method: 'DELETE' });
      notify('账号「' + u.username + '」已删除 ✓');
    } catch (e) { notify('删除账号失败：' + e.message); }
  }

  /** 新建项目对话框：一次收完 4 个字段 → POST /api/projects → 跳转。 */
  async function newProjectDialog() {
    const v = await appForm({
      icon: '➕',
      title: '新建项目',
      sub: '项目会建在 projects/<ID>/ 下，五份 Markdown 由阶段引擎生成',
      okText: '创建',
      fields: [
        { key: 'id', label: '项目 ID', placeholder: 'minsu_xm', hint: '英文小写短名，只能含字母 / 数字 / 下划线 / 短横线，创建后不可改' },
        { key: 'title', label: '项目标题', placeholder: '厦门环岛海景民宿', hint: '显示在项目卡片和工具栏上' },
        {
          key: 'aspect', label: '画幅', type: 'select', value: '9:16',
          options: [{ value: '9:16', label: '9:16 竖屏（抖音/小红书）' }, { value: '16:9', label: '16:9 横屏（B站/YouTube）' }]
        },
        { key: 'target', label: '单集目标时长（秒）', type: 'number', value: '22', hint: '4–15 秒/镜的整数时长，整集会按这个总时长排镜头' }
      ],
      validate: x => {
        if (!x.id) return '项目 ID 不能为空';
        if (!/^[a-z0-9_-]+$/.test(x.id)) return 'ID 只允许小写字母 / 数字 / 下划线 / 短横线';
        if (!x.title) return '项目标题不能为空';
        const t = parseInt(x.target, 10);
        if (!t || t < 4 || t > 300) return '目标时长请填 4–300 之间的整数';
        return '';
      }
    });
    if (!v) return;
    try {
      const created = await api('/api/projects', {
        method: 'POST',
        body: JSON.stringify({
          id: v.id, title: v.title,
          aspect: v.aspect || '9:16',
          target_seconds: parseInt(v.target, 10) || 22
        })
      });
      notify(`项目 ${created.id} 已创建 ✓`);
      location.search = '?p=' + created.id;
    } catch (e) { notify('创建失败：' + e.message); }
  }

  /* ---------------- 样式 ---------------- */
  /** 注入接线专用样式（徽标 / 未接线灰化 / 错误条），只在首次注入。 */
  function ensureStyle() {
    if (document.getElementById('wire-style')) return;
    const s = document.createElement('style');
    s.id = 'wire-style';
    s.textContent = `
      .wired-badge{display:inline-block;margin-left:6px;font-size:10px;line-height:16px;padding:0 6px;
        border-radius:9px;background:rgba(255,255,255,.08);color:#9aa3b2;vertical-align:middle}
      .not-wired{opacity:.45 !important;cursor:not-allowed !important}
      #genErr{white-space:pre-wrap;margin:10px 0 0;padding:10px 12px;border-radius:8px;font-size:12px;
        background:rgba(226,105,95,.10);border:1px solid rgba(226,105,95,.35);color:#f0b6b0;display:none}
      #genBtn{white-space:nowrap}
    `;
    document.head.appendChild(s);
  }

  /* ---------------- 未接线按钮 ----------------
   * 这几项是 vendor CLI 的独立子命令（分辨率档位试片 / 断点续跑 / 挂图工作单导出），
   * 后端目前没有对应 HTTP 接口，只能如实灰化并说明原因，不做假成功提示。 */
  const NOT_WIRED_LABELS = ['先 480p 试构图', '断点续跑 audit', '导出挂图工作单'];
  const NOT_WIRED_REASON = {
    '先 480p 试构图': '当前分辨率由后端 .env 的 MINIMAX_VIDEO_RESOLUTION 决定，界面暂不支持逐镜切换档位',
    '断点续跑 audit': '这是 vendor CLI 的 audit 子命令，后端尚未暴露接口；中断任务可在队列里重新提交',
    '导出挂图工作单': '这是 vendor CLI 的挂图计划导出，后端尚未暴露接口'
  };

  /** 把还没连后端的按钮统一灰化并加 title 提示，避免用户点了没反应。 */
  function markNotWired(root) {
    root.querySelectorAll('button,.chip').forEach(el => {
      const t = (el.textContent || '').trim();
      if (!t) return;
      const hit = NOT_WIRED_LABELS.filter(x => t.includes(x))[0];
      if (hit) {
        el.classList.add('not-wired');
        el.disabled = true;
        el.title = '暂不可用：' + (NOT_WIRED_REASON[hit] || '该功能尚未接入后端');
      }
    });
  }

  /* ---------------- 画风定版：预设库 / 参考图识别 / 当前状态 ---------------- */
  /** 工作室顶部画风按钮：显示当前定版（或视觉设定识别/未定版），点击打开定版弹窗。
   *  视觉设定步（step4）未定版时在标题下挂提示条，先定版再生成设定。 */
  function addStyleButton(root) {
    if (!LIVE || !PID || !root) return;
    const head = root.querySelector('.studio-head .sact');
    if (!head || head.querySelector('#styleBtn, #pdStyleSelect')) return;
    const st = (META && META.style) || {};
    const cur = st.current || null;
    // 商品短剧（drama10）：右上角画风下拉，默认超写实真人剧，五步常驻可切换；
    // 切换不计费（付费禁用账号也能切），已生成的③④⑤会标记过期提示重生。
    if (META && META.product_drama && META.product_drama.flow === 'drama10') {
      const wrap = document.createElement('span');
      wrap.style.cssText = 'display:inline-flex;gap:4px;align-items:center';
      const lab = document.createElement('label');
      lab.textContent = '画风';
      lab.style.cssText = 'font-size:12.5px;color:var(--txt2)';
      const sel = document.createElement('select');
      sel.id = 'pdStyleSelect';
      sel.className = 'select';
      sel.style.cssText = 'width:auto;padding:5px 28px 5px 8px;font-size:12.5px';
      sel.title = '画风贯穿③段提示词/④设定图/⑤视频生成；切换后已生成的③④⑤标记过期需重生';
      const presets = st.presets || [];
      const curId = (cur && cur.style_id) || st.default_style_id || 'photoreal_drama';
      sel.innerHTML = presets.map(s =>
        '<option value="' + esc(s.id) + '"' + (s.id === curId ? ' selected' : '') +
        ' title="' + esc(s.desc || '') + '">' + esc(s.name) + '</option>').join('') +
        (cur && cur.style_id === 'custom'
          ? '<option value="custom" selected>' + esc(cur.name || '自定义画风') + '（自定义）</option>' : '');
      sel.onchange = async () => {
        if (sel.value === 'custom') { sel.value = curId; return openStylePicker(); }
        const name = (presets.find(s => s.id === sel.value) || {}).name || sel.value;
        sel.disabled = true;
        try {
          const r = await api(`/api/projects/${enc(PID)}/style?ep=${META.episode}`,
            { method: 'PUT', body: JSON.stringify({ style_id: sel.value }) });
          if (META) META.style = r.style;
          notify('✅ 画风已切换为「' + name + '」：后续生成自动带此画风，已生成的③段提示词/④设定图/⑤视频已标记过期，可按提示重生');
          await reload();
        } catch (e) {
          sel.value = curId;
          notify('画风切换失败：' + e.message);
        } finally { sel.disabled = false; }
      };
      const btn = document.createElement('button');
      btn.id = 'styleBtn';
      btn.className = 'btn btn-ghost btn-sm';
      btn.textContent = '🎨';
      btn.title = '画风定版详情：上传参考图识别画风 / 自定义画风';
      btn.onclick = () => openStylePicker();
      wrap.append(lab, sel, btn);
      head.appendChild(wrap);
      return;
    }
    const btn = document.createElement('button');
    btn.id = 'styleBtn';
    btn.className = 'btn btn-ghost btn-sm';
    btn.textContent = cur
      ? '🎨 画风：' + cur.name + (cur.locked ? '（已定版）' : '（视觉设定识别，未定版）')
      : '🎨 画风：未定版，点此定版';
    btn.title = cur
      ? '生成提示词自动带此画风；点击可改选预设或上传参考图识别'
      : '先定版画风（超写实/国漫3D/二维动态漫…或上传参考图识别），再生成视觉设定';
    btn.onclick = () => openStylePicker();
    head.appendChild(btn);
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const step = (typeof state !== 'undefined' && state.step) ? (state.step[curPage] || 1) : 1;
    if (step === 4 && !st.locked && !root.querySelector('#styleWarn')) {
      const bar = document.createElement('div');
      bar.id = 'styleWarn';
      bar.style.cssText = 'margin:10px 0;padding:10px 12px;border-radius:10px;font-size:13px;' +
        'background:rgba(240,180,41,.10);border:1px solid rgba(240,180,41,.4);color:#f5cf7a';
      bar.textContent = cur
        ? '⚠ 当前画风「' + cur.name + '」由视觉设定识别、尚未定版：点顶部「🎨 画风」一键定版，后续图片/视频提示词自动带风格块。'
        : '⚠ 画风未定版：先点顶部「🎨 画风」选预设（超写实/国漫3D半写实/二维动态漫…）或上传参考图识别定版，再生成视觉设定，避免全片画风漂移。';
      const headEl = root.querySelector('.studio-head');
      if (headEl && headEl.parentNode) headEl.parentNode.insertBefore(bar, headEl.nextSibling);
    }
  }

  /** 画风定版弹窗：预设单选定版，或上传参考图→Muse 识别→预览确认定版自定义。 */
  async function openStylePicker() {
    if (!LIVE || !PID) return notify('后端未连接，无法定版画风');
    let data;
    try { data = await api(`/api/projects/${enc(PID)}/style?ep=${META.episode}`); }
    catch (e) { return notify('读取画风失败：' + e.message); }
    const cur = data.current || {};
    let detectRef = cur.ref || '';
    const fillDetect = (h, r) => {
      h.set('style_id', 'custom'); h.set('name', r.name || '');
      h.set('prompt', r.prompt || ''); h.set('negative', r.negative || '');
      h.set('color_light', r.color_light || ''); h.set('line_texture', r.line_texture || '');
      detectRef = r.ref || r.file || detectRef;
      h.note('已识别画风「' + (r.name || '') + '」，预览检查/修改后点「定版画风」');
      notify('画风识别完成，检查后点定版');
    };
    const v = await appForm({
      icon: '🎨', title: '画风定版', okText: '定版画风',
      sub: cur.name
        ? '当前：' + cur.name + (cur.locked ? '（已定版）' : '（视觉设定识别，未定版，点定版即锁定）') +
          '。定版后视觉设定/分镜/图片·视频提示词与生成自动带风格块。'
        : '选一个预设，或上传参考图让 Muse 识别风格后定版。定版后全片提示词自动带风格块。',
      extraAction: { label: '🖼 上传参考图识别画风', onClick: async (h) => {
        const files = await new Promise(res => pickFiles('image/*', false, res));
        if (!files || !files.length) return;
        h.note('正在上传并建看图任务，巡检识别中…（约 1-3 分钟，可关弹窗，生成不取消；完成后重新打开画风弹窗自动填入）');
        notify('正在识别参考图画风…');
        const fd = new FormData(); fd.append('file', files[0]);
        const res = await fetch(`/api/projects/${enc(PID)}/style/detect`, { method: 'POST', body: fd });
        const r = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(r.detail || ('上传失败 ' + res.status));
        detectRef = r.file || detectRef;
        if (r.status === 'ready') return fillDetect(h, r);
        for (let i = 0; i < 40 && h.alive(); i++) {
          await sleep(3000);
          const st = await api(`/api/projects/${enc(PID)}/style/detect?file=${enc(r.file)}`);
          if (st.status === 'ready') return fillDetect(h, st);
          if (st.status === 'failed') {
            h.note('画风识别失败：' + (st.error || '任务失败，可重试或选预设'), true);
            return notify('画风识别失败：' + (st.error || '任务失败'));
          }
          h.note('巡检识别中…已等 ' + ((i + 1) * 3) + ' 秒（可关弹窗，生成不取消；完成后重新打开自动填入）');
        }
        if (h.alive()) h.note('还在识别：可先关弹窗，稍后重新打开画风弹窗会自动填入', true);
      } },
      onOpen: async (h) => {
        // 关弹窗重开：上次识别结果自动填入预览（同场景自动填写模式）
        if (!detectRef) return;
        try {
          const st = await api(`/api/projects/${enc(PID)}/style/detect?file=${enc(detectRef)}`);
          if (st.status === 'ready' && h.alive() && !cur.locked) fillDetect(h, st);
        } catch (e) { /* 无识别结果不打扰选预设 */ }
      },
      fields: [
        { key: 'style_id', label: '预设画风（单选定版）', type: 'select',
          value: cur.style_id || 'guoman3d',
          options: (data.presets || []).map(s => ({ value: s.id, label: s.name + ' — ' + s.desc }))
            .concat([{ value: 'custom', label: '自定义（参考图识别结果，见下方字段）' }]),
          hint: '选预设直接定版；选自定义则用下方识别/手填的风格名与提示词块。' },
        { key: 'name', label: '自定义风格名', value: cur.style_id === 'custom' ? (cur.name || '') : '',
          placeholder: '如：国漫3D半写实仿真人' },
        { key: 'prompt', label: '英文风格提示词块', type: 'textarea',
          value: cur.style_id === 'custom' ? (cur.prompt || '') : '',
          placeholder: '上传参考图识别后自动填入，也可手填英文风格块' },
        { key: 'negative', label: '负面词', value: cur.negative || '',
          placeholder: '生成时要避免的风格词' },
        { key: 'color_light', label: '色彩光影', value: cur.color_light || '', placeholder: '识别后自动填入' },
        { key: 'line_texture', label: '线条质感', value: cur.line_texture || '', placeholder: '识别后自动填入' },
      ],
      validate: x => (x.style_id === 'custom' && (!x.name || !x.prompt))
        ? '自定义画风需风格名 + 英文提示词块（或先上传参考图识别）' : '',
    });
    if (!v) return;
    try {
      const body = v.style_id === 'custom'
        ? { style_id: 'custom', name: v.name, prompt: v.prompt, negative: v.negative,
            color_light: v.color_light, line_texture: v.line_texture,
            ref: detectRef, source: detectRef ? 'reference_detect' : 'custom' }
        : { style_id: v.style_id, ref: detectRef };
      const r = await api(`/api/projects/${enc(PID)}/style?ep=${META.episode}`,
        { method: 'PUT', body: JSON.stringify(body) });
      if (META) META.style = r.style;
      notify('✅ 画风已定版：' + ((r.current || {}).name || v.style_id) + '，后续生成自动带风格块');
      await reload();
    } catch (e) { notify('画风定版失败：' + e.message); }
  }

  /* ---------------- 第 1/2/3/4/5 步：生成按钮 ---------------- */
  /** 每个 tab 各自的 step→stage 映射：product 多了 product-analyze(step1) + develop(step2)。 */
  const STEP_STAGE = {
    minsu: { 3: ['write', '剧本.md', '剧本'], 4: ['assets', '视觉设定.md', '视觉设定'], 5: ['storyboard', '分镜.md', '分镜'], 6: ['video-prompts', '视频提示词.md', '视频提示词'] },
    manju: { 1: ['novel-analyze', '项目开发/source-analysis/triage.md', '原著分析'], 2: ['develop', '项目开发/creative-brief.md', '分集'],
             3: ['write', '剧本.md', '剧本'], 4: ['assets', '视觉设定.md', '视觉设定'], 5: ['storyboard', '分镜.md', '分镜'], 6: ['video-prompts', '视频提示词.md', '视频提示词'] },
    product: { 1: ['product-analyze', '项目开发/product-brief.md', '商品剧情分析'], 2: ['develop', '项目开发/creative-brief.md', '分集'],
               3: ['write', '剧本.md', '剧本'], 4: ['assets', '视觉设定.md', '视觉设定'], 5: ['storyboard', '分镜.md', '分镜'], 6: ['video-prompts', '视频提示词.md', '视频提示词'] },
  };

  /** 当前 tab + step → conf。 */
  function curStageConf() {
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const step = (typeof state !== 'undefined' && state.step)
      ? (state.step[curPage] || state.step.minsu || 1) : 1;
    if (curPage === 'product' && META && META.product_drama && META.product_drama.flow === 'drama10') {
      return { 1: ['script-source', '原剧本.md', '原剧本'],
               2: ['product-implant', '剧本.md', '植入版剧本'],
               3: ['segment-prompts', '视频提示词.md', '段提示词'] }[step];
    }
    return (STEP_STAGE[curPage] || STEP_STAGE.minsu)[step];
  }

  /** ①②③顶部文本生成模型选择：方舟 DeepSeek/智谱/Muse ¥0（硅基流动不显示），
   *  选择落盘 product_drama.text_provider，生成按所选通道排链首走。 */
  function ensurePdTextModelSelect(root, head) {
    const textSels = root.querySelectorAll('#pdTextModel');
    textSels.forEach((el, i) => { if (i > 0) (el.closest('span') || el).remove(); });
    if (textSels[0]) return;
    const wrap = document.createElement('span');
    wrap.style.cssText = 'display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap';
    const cur = (META && META.generation_suite === 'muse') ? 'muse'
      : ((META && META.text_provider) || 'ark');
    const opts = ((META && META.text_models) || []).map(o =>
      '<option value="' + esc(o.id) + '"' + (o.id === cur ? ' selected' : '') +
      (o.configured ? '' : ' disabled') + '>' + esc(o.label) +
      (o.configured ? '' : '（未配置）') + '</option>').join('');
    wrap.innerHTML = '<label style="font-size:12.5px;color:var(--txt2)">文本模型</label>' +
      '<select class="select" id="pdTextModel" title="①②③剧本/段提示词的文本生成模型；' +
      'Muse ¥0 建任务巡检回写，付费通道按 token 计费、失败自动切兜底并明示" ' +
      'style="width:auto;padding:5px 28px 5px 8px;font-size:12.5px">' +
      opts + '<option value="muse"' + (cur === 'muse' ? ' selected' : '') +
      '>Muse · ¥0 半自动</option></select>' +
      ((META && META.text_provider_notice)
        ? '<span style="font-size:12px;color:var(--warn,#e0a800)">' + esc(META.text_provider_notice) + '</span>' : '');
    head.insertBefore(wrap, head.firstChild);
    wrap.querySelector('#pdTextModel').onchange = async (ev) => {
      const v = ev.target.value;
      try {
        await api('/api/projects/' + encodeURIComponent(PID) +
          '/product-drama/settings',
          { method: 'PUT', body: JSON.stringify({ text_provider: v }) });
        notify(v === 'muse' ? '文本模型已切 Muse ¥0（建任务巡检回写）'
          : '文本模型已切换，①②③生成按所选通道走');
        await reload();
      } catch (e) { notify('切换文本模型失败：' + e.message); await reload(); }
    };
  }

  /* 阶段运行态单一来源：runStage 本地提交与 checkRunLock 服务端锁都写这里。
     enhance/addGenButton 只读它渲染稳定禁用态，绝不把运行中按钮重置为
     高亮可点（旧逻辑：进度文字变化→MutationObserver→enhance 重置
     disabled=false+原文案，运行锁因状态条已存在不再禁用→按钮闪烁）。 */
  let _stageRunState = null;
  function setTextIfChanged(el, text) {
    if (el && el.textContent !== text) el.textContent = text;
  }
  function stageRunButtonText() {
    if (!_stageRunState) return '';
    const secs = Math.max(0, Math.round(
      (Date.now() - (_stageRunState.startedAt || Date.now())) / 1000));
    return '生成中 · ' + (_stageRunState.label || '阶段') +
      (_stageRunState.turns ? ' · 第' + _stageRunState.turns + '轮' : '') +
      ' · ' + secs + 's';
  }
  function applyStageRunState(btn) {
    if (!btn) return false;
    if (_stageRunState) {
      btn.disabled = true;
      btn.dataset.running = '1';
      btn.title = '正在生成，不要重复提交以免重复扣费；可点取消生成';
      setTextIfChanged(btn, stageRunButtonText());
      return true;
    }
    if (btn.dataset.running) {
      delete btn.dataset.running;
      btn.removeAttribute('title');
    }
    return false;
  }

  /** 在当前步骤的标题栏插入「生成/重新生成」按钮；已有产物时按钮文案换成「重新生成」。 */
  function addGenButton(root) {
    const conf = curStageConf();
    if (!conf) return;
    const head = root.querySelector('.studio-head .sact');
    if (!head) return;
    const [stage, doc, label] = conf;
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const p = PROJ[curPage] || PROJ.minsu;
    // 存在性检查：看 target 文档内容是否非空
    const docContent = (typeof window.__REAL__ !== 'undefined' && window.__REAL__.docs)
      ? (window.__REAL__.docs[doc] || '') : '';
    const exists = docContent.length > 10;
    // 已有按钮（切套/切步未重渲染时）更新文案与动作，不消失也不留旧套文案
    // ①②③按钮下移后不在 head 内，必须全 root 找，否则每次 enhance 都新建一个累积刷屏
    const genBtns = root.querySelectorAll('#genBtn');
    genBtns.forEach((el, i) => { if (i > 0) el.remove(); });
    const btn = genBtns[0] || document.createElement('button');
    btn.id = 'genBtn';
    btn.className = 'btn btn-primary btn-sm';
    const isMuse = META && META.generation_suite === 'muse';
    if (!applyStageRunState(btn)) {
      btn.disabled = false;
      setTextIfChanged(btn, isMuse ? '建 Muse 任务 · ' + label + '（¥0）'
                             : (exists ? '重新生成' : '生成') + label +
                               '（' + ((META && META.llm_model) || '文本模型') + '）');
    }
    btn.onclick = () => runStage(stage, label, btn);
    const dramaStep = curPage === 'product' && META && META.product_drama &&
      META.product_drama.flow === 'drama10' &&
      ['script-source', 'product-implant', 'segment-prompts'].includes(stage);
    if (dramaStep) {
      // ①②③生成按钮下移到该步输入/上传区同行；顶部原位置放文本模型选择
      ensurePdTextModelSelect(root, head);
      const anchor = stage === 'script-source'
        ? (root.querySelector('#pdUploadSourceDoc') || {}).parentElement
        : stage === 'product-implant'
          ? (root.querySelector('#pdSave2') || {}).parentElement
          : (root.querySelector('#pdUploadPrompts') || {}).parentElement;
      // 只在父节点不对时移动 DOM；同父 appendChild 也会摘下重挂造成闪烁/跳位
      if (anchor && btn.parentElement !== anchor) anchor.appendChild(btn);
      else if (!anchor && !btn.parentElement) head.insertBefore(btn, head.firstChild);
      // ①②续写补齐入口：已有文档但场次/段落缺失时只 append 缺失，
      // 不重写已有（③续写入口在完整性横幅 pdContinueSegs）
      const contBtns = root.querySelectorAll('#pdContinueStage');
      contBtns.forEach((el, i) => { if (i > 0) el.remove(); });
      if (exists && stage !== 'segment-prompts') {
        const cbtn = contBtns[0] || document.createElement('button');
        cbtn.id = 'pdContinueStage';
        cbtn.disabled = !!_stageRunState;
        cbtn.className = 'btn btn-ghost btn-sm';
        setTextIfChanged(cbtn, _stageRunState
          ? '生成中，续写暂不可用' : '续写补齐缺失场次（不重写已有）');
        cbtn.title = '只 append 缺失场次/段落，已落盘内容原样保留；' +
          '付费套按 token 计费、费用熔断暂停后确认可续，Muse 套 ¥0';
        cbtn.onclick = () => runStage(stage, label + '续写补齐', cbtn, {
          instruction: '续写补齐：只 append 文档里缺失的场次/段落' +
            '（如已写到场5段落6，就从下一场补齐到目标时长/原剧本' +
            '场次全覆盖），已存在的场号/段落禁止重写/重复追加，' +
            '每批最多1场，场标题带时间码、段落标【段落N｜Xs】' });
        if (btn.parentElement && cbtn.parentElement !== btn.parentElement)
          btn.parentElement.appendChild(cbtn);
        else if (!cbtn.parentElement && btn.parentElement)
          btn.parentElement.appendChild(cbtn);
      } else if (contBtns[0]) contBtns[0].remove();
    } else if (!btn.parentElement) head.insertBefore(btn, head.firstChild);
    checkRunLock(btn, head);
    if (isMuse) checkMuseStageTask(btn, head, stage, label);
  }

  /** 过期步骤横幅：步骤条显示●过期时，本页顶部必须有明确的重新生成入口，
   *  不能只标过期却无按钮。重生带上游一句话指令（如「不要有人物」）继承。 */
  function addStaleBanner(root) {
    const conf = curStageConf();
    if (!conf || root.querySelector('#staleStageBanner')) return;
    const staleMap = (META && META.stage_stale) || {};
    // 提示词步含图片+视频提示词两阶段，任一过期都提示并先重生过期的那个
    const candidates = conf[0] === 'video-prompts' ? ['image-prompts', 'video-prompts'] : [conf[0]];
    const stage = candidates.find(st => staleMap[st] && staleMap[st].stale);
    if (!stage) return;
    const info = staleMap[stage];
    const label = STAGE_LABEL_JS[stage] || conf[2];
    const banner = document.createElement('div');
    banner.id = 'staleStageBanner';
    banner.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 12px;' +
      'padding:10px 14px;border:1px solid rgba(245,179,1,.55);border-radius:10px;' +
      'background:rgba(245,179,1,.10);color:#ffd97a;font-size:13.5px;font-weight:600';
    banner.innerHTML = '<span>⚠ 本阶段已过期：上游「' + esc(info.upstream_label || '上游') +
      '」已变更，当前' + esc(label) + '还是旧版本。</span>';
    const btn = document.createElement('button');
    btn.className = 'btn btn-primary btn-sm';
    btn.textContent = '按新' + (info.upstream_label || '上游') + '重新生成' + label;
    btn.onclick = async () => {
      // 继承上游一句话指令（如无人物），避免重生又把人物写回来
      let instruction = '';
      try {
        const up = await api(`/api/projects/${encodeURIComponent(PID)}/stage-task/write?ep=${META.episode}`);
        instruction = ((up.task || {}).params || {}).user_instruction || '';
      } catch (e) { /* 取不到指令不阻塞重生 */ }
      notify('正在按新' + (info.upstream_label || '上游') + '重新生成' + label +
        (instruction ? '（继承指令：' + instruction + '）' : '') + '…');
      await runStage(stage, label, btn, instruction ? { instruction } : undefined);
    };
    banner.appendChild(btn);
    const main = root.querySelector('.ws-main') || root;
    main.insertBefore(banner, main.firstChild);
  }

  /** 定稿/设定确认按钮：不能只是无反馈跳转。待确认任务先确认（可选一键重生下游），
   *  生成中明确提示等回写，无任务明确提示已定稿再跳转。 */
  function bindConfirmNextButtons(root) {
    root.querySelectorAll('button').forEach(b => {
      if (b.dataset.confirmNextBound) return;
      if (!/定稿|设定确认/.test(b.textContent || '')) return;
      const m = (b.getAttribute('onclick') || '').match(/jump\('([^']+)',(\d+)\)/);
      if (!m) return;
      b.dataset.confirmNextBound = '1';
      b.removeAttribute('onclick');
      b.onclick = async () => {
        const conf = curStageConf();
        const page = m[1], nextStep = Number(m[2]);
        if (!conf || !PID) { jump(page, nextStep); return; }
        const [stage, , label] = conf;
        b.disabled = true;
        try {
          const info = await api(`/api/projects/${encodeURIComponent(PID)}/stage-task/${stage}?ep=${META.episode}`);
          const t = info && info.task;
          if (t && ['written_back', 'awaiting_confirm'].includes(t.status)) {
            const regen = await askRegenDownstream(stage);
            if (regen === null) { notify('已取消确认，仍停留在' + label); return; }
            const r = await api(`/api/projects/${encodeURIComponent(PID)}/muse-tasks/${t.task_id}/confirm?ep=${META.episode}&regen_downstream=${regen}`,
              { method: 'POST' });
            notify(label + '已确认定稿' + (r.next_task
              ? '；已自动建下一阶段任务 ' + r.next_task.task_id + '，巡检会自动生成回写'
              : (r.downstream_stale && r.downstream_stale.length
                ? '；下游已标记过期，可在下一步页顶部一键重新生成' : '')));
            await reload();
            jump(page, nextStep);
          } else if (t && ['pending', 'claimed', 'generating'].includes(t.status)) {
            notify(label + '任务还在生成中（' + t.task_id + '），等回写待确认后再定稿；未跳转');
          } else {
            notify(label + '已定稿（无待确认任务），进入下一步');
            jump(page, nextStep);
          }
        } catch (e) { notify('确认失败：' + e.message); }
        finally { b.disabled = false; }
      };
    });
  }

  /** 运行锁可见化：有阶段在跑时禁用生成、显示阶段/已运行时长/取消按钮，结束自动刷新。
   *  状态条/取消按钮只建一次，轮询只增量更新文字节点，不重建 DOM 防闪烁；
   *  每次调用都重新套用禁用态（旧逻辑状态条存在就 return，按钮被 enhance
   *  重置后无人再禁用，是闪烁根因之一）。 */
  async function checkRunLock(btn, head) {
    if (!LIVE || !PID) return;
    let info;
    try { info = await api(`/api/projects/${encodeURIComponent(PID)}/run-lock`); } catch (e) { return; }
    if (!info || !info.locked) {
      if (_stageRunState && _stageRunState.source === 'run-lock') _stageRunState = null;
      return;
    }
    const tail = (info.events_tail || []).slice(-1)[0];
    const turnMatch = tail && String(tail.chunk || '').match(/第\s*(\d+)\s*轮/);
    _stageRunState = {
      stage: info.stage, label: info.stage_label || info.stage,
      turns: turnMatch ? Number(turnMatch[1]) : ((_stageRunState || {}).turns || 0),
      startedAt: Date.now() - (info.elapsed || 0) * 1000,
      source: 'run-lock', cancelling: !!info.cancelling,
    };
    applyStageRunState(btn);
    const contBtn = document.getElementById('pdContinueStage');
    if (contBtn) { contBtn.disabled = true;
      setTextIfChanged(contBtn, '生成中，续写暂不可用'); }
    let bar = head.querySelector('#runLockBar');
    if (!bar) {
      bar = document.createElement('span');
      bar.id = 'runLockBar';
      bar.style.cssText = 'margin-left:8px;font-size:13px;font-weight:600;color:#f0b429';
      head.appendChild(bar);
    }
    const mins = Math.floor((info.elapsed || 0) / 60);
    setTextIfChanged(bar, info.cancelling
      ? `🛑 ${info.stage_label || info.stage}取消中…已等待 ${Math.round(info.cancel_elapsed || 0)} 秒` +
        `，最长再等 ${Math.ceil(info.cancel_force_in || 0)} 秒自动释放 · 已落盘内容保留不回滚`
      : `⏳ ${info.stage_label || info.stage}（${info.stage}）运行中 · 模型 ${info.model || ''}` +
        ` · 已 ${mins} 分钟${tail ? ' · ' + tail.chunk : ''}` +
        (info.elapsed > 300 ? ' · ⚠ 超过 5 分钟，建议取消重试或查文本 API' : ''));
    let cancel = head.querySelector('#runLockCancel');
    if (!cancel) {
      cancel = document.createElement('button');
      cancel.id = 'runLockCancel';
      cancel.className = 'btn btn-ghost btn-sm';
      cancel.onclick = async () => {
        const label = (_stageRunState && _stageRunState.label) || '阶段';
        const ok = await appConfirm({ icon: '🛑', title: '取消正在运行的生成',
          message: `取消「${label}」？停止后续生成，已落盘内容保留不回滚；` +
            '当前模型调用最长再等 60 秒自动释放，其 token 费用已产生。',
          okText: '取消生成', cancelText: '继续生成', danger: true });
        if (!ok) return;
        cancel.disabled = true; cancel.dataset.cancelling = '1';
        setTextIfChanged(cancel, '取消中…');
        try {
          const r = await api(`/api/projects/${encodeURIComponent(PID)}/run-lock/cancel`, { method: 'POST' });
          setTextIfChanged(bar, '🛑 ' + (r.message || '已请求取消，等待当前调用结束…'));
          notify(r.message || '已请求取消');
          // 不立即 reload：等轮询确认锁释放（线程真正退出）后再刷新
        } catch (e) {
          notify('取消失败：' + e.message);
          cancel.disabled = false; delete cancel.dataset.cancelling;
          setTextIfChanged(cancel, '取消运行');
        }
      };
      head.appendChild(cancel);
    }
    if (!cancel.dataset.cancelling) {
      cancel.disabled = !!info.cancelling;
      setTextIfChanged(cancel, info.cancelling ? '取消中…' : '取消运行');
    }
    // 轮询锁释放后自动刷新页面状态（最多约 10 分钟）；只起一个定时器
    if (head.dataset.runLockWatch) return;
    head.dataset.runLockWatch = '1';
    let tries = 0;
    const timer = setInterval(async () => {
      if (++tries > 200 || !document.body.contains(bar)) {
        clearInterval(timer); delete head.dataset.runLockWatch; return;
      }
      try {
        const now = await api(`/api/projects/${encodeURIComponent(PID)}/run-lock`);
        if (!now.locked) {
          clearInterval(timer); delete head.dataset.runLockWatch;
          if (_stageRunState && _stageRunState.source === 'run-lock')
            _stageRunState = null;
          notify('阶段运行结束'); await reload();
        } else {
          checkRunLock(btn, head);  // 增量更新文字/禁用态，不重建
        }
      } catch (e) { clearInterval(timer); delete head.dataset.runLockWatch; }
    }, 3000);
  }

  /** Muse 文本阶段任务状态条：待认领/生成中/待确认流转可见，可确认/取消/重试，轮询刷新。 */
  async function checkMuseStageTask(btn, head, stage, label) {
    if (!LIVE || !PID || head.querySelector('#museStageBar')) return;
    let info;
    try {
      info = await api(`/api/projects/${encodeURIComponent(PID)}/stage-task/${stage}?ep=${META.episode}`);
    } catch (e) { return; }
    const t = info && info.task;
    if (!t || t.status === 'done' || t.status === 'cancelled') {
      // 当前无进行中任务也轮询：别处建的任务（如确认上游一键重生下游）回写后，
      // 本页要自动出现状态条并刷新文档，不用手动刷新页面。
      if (head.dataset.museStageWatch) return;
      head.dataset.museStageWatch = stage;
      let tries = 0;
      const timer = setInterval(async () => {
        if (++tries > 240 || !document.body.contains(head)) { clearInterval(timer); return; }
        try {
          const now = await api(`/api/projects/${encodeURIComponent(PID)}/stage-task/${stage}?ep=${META.episode}`);
          const nt = now && now.task;
          if (nt && !['done', 'cancelled'].includes(nt.status) &&
              (!t || nt.task_id !== t.task_id)) {
            clearInterval(timer);
            notify(label + '有新的 Muse 任务：' + nt.status);
            await reload();
          }
        } catch (e) { clearInterval(timer); }
      }, 5000);
      return;
    }
    const stLabel = { pending: '已建 Muse 任务，等旁聊生成回写（去旁聊喊「生成队列里的任务」）',
      claimed: 'Muse 已认领，正在旁聊生成', generating: 'Muse 生成中，等回写',
      written_back: '已回写，待确认', awaiting_confirm: '已回写，待确认',
      failed: '任务失败，可重试', cancelled: '任务已取消，可重试' };
    const bar = document.createElement('span');
    bar.id = 'museStageBar';
    bar.style.cssText = 'flex:0 0 100%;order:99;text-align:right;font-size:13px;font-weight:600;color:#c4b5fd';
    bar.textContent = `🟣 ${label}：${stLabel[t.status] || t.status}（${t.task_id} → ${(t.target || {}).path || ''}）`;
    head.appendChild(bar);
    const act = async (action, okMsg) => {
      let regenQs = '';
      if (action === 'confirm') {
        const regen = await askRegenDownstream(stage);
        if (regen === null) return;
        regenQs = '&regen_downstream=' + regen;
      }
      try {
        const r = await api(`/api/projects/${encodeURIComponent(PID)}/muse-tasks/${t.task_id}/${action}?ep=${META.episode}${regenQs}`,
          { method: 'POST' });
        notify(okMsg + (r.next_task ? `；已自动建下一阶段任务 ${r.next_task.task_id}` :
          (r.downstream_stale && r.downstream_stale.length
            ? `；下游「${r.downstream_stale.map(d => d.stage_label).join('、')}」已标记过期需重生` : '')));
        await reload();
      } catch (e) { notify('操作失败：' + e.message); }
    };
    const mk = (text, action, okMsg, primary) => {
      const b = document.createElement('button');
      b.className = 'btn btn-sm ' + (primary ? 'btn-primary' : 'btn-ghost');
      b.textContent = text; b.onclick = () => act(action, okMsg); head.appendChild(b);
    };
    if (['written_back', 'awaiting_confirm'].includes(t.status)) {
      mk('确认回写', 'confirm', label + '已确认', true);
      const note = document.createElement('span');
      note.style.cssText = 'font-size:12px;color:var(--txt2)';
      note.textContent = '已回写不可取消：确认回写，或重新生成覆盖';
      head.appendChild(note);
    }
    if (['failed', 'cancelled'].includes(t.status)) mk('重试', 'retry', '已重试，等旁聊生成');
    if (['pending', 'claimed', 'generating'].includes(t.status)) mk('取消任务', 'cancel', '已取消 Muse 任务');
    if (['pending', 'claimed', 'generating'].includes(t.status)) btn.disabled = true;
    // 轮询状态流转（最多约 10 分钟），变化即刷新页面
    let tries = 0;
    const timer = setInterval(async () => {
      if (++tries > 120 || !document.body.contains(bar)) { clearInterval(timer); return; }
      try {
        const now = await api(`/api/projects/${encodeURIComponent(PID)}/stage-task/${stage}?ep=${META.episode}`);
        if (!now.task || now.task.task_id !== t.task_id || now.task.status !== t.status) {
          clearInterval(timer);
          notify(label + '任务状态更新：' + ((now.task || {}).status || '无'));
          await reload();
        }
      } catch (e) { clearInterval(timer); }
    }, 5000);
  }

  /** 步骤不设门禁、生成时校验前置：任意一步可打开，点生成缺上游内容时
   *  弹明确提示并可一键跳到对应步骤补齐（后端 run 接口同口径校验兜底）。 */
  function curStudioKey() {
    const pg = (typeof state !== 'undefined' && state.page) || '';
    if (['minsu', 'manju', 'product'].includes(pg)) return pg;
    if (META && META.product_drama && META.product_drama.flow === 'drama10') return 'product';
    const form = (META && META.form) || '';
    if (/商品|product/.test(form)) return 'product';
    if (/漫|comic|anime/.test(form)) return 'manju';
    return 'minsu';
  }
  async function showPrereqDialog(pre) {
    const ok = await appConfirm({ icon: '⚠', title: '还缺前置内容',
      message: pre.msg, okText: '去' + pre.stepLabel + '补齐', cancelText: '留在本步' });
    if (ok && typeof jump === 'function') jump(pre.studio, pre.step);
    return false;
  }
  async function checkStagePrereq(stage) {
    const docs = (window.__REAL__ && window.__REAL__.docs) || {};
    const hasDoc = n => (docs[n] || '').trim().length > 10;
    const hasInput = n => !!(docs[n] || '').trim();
    const studio = curStudioKey();
    const miss = (step, stepLabel, msg, st) =>
      ({ studio: st || studio, step, stepLabel, msg });
    try {
      if (stage === 'script-source') {
        const inspEl = document.querySelector('#pdInspiration');
        let insp = inspEl ? inspEl.value.trim() : '';
        if (!insp) {
          const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`)
            .catch(() => null);
          insp = (((d || {}).settings || {}).inspiration || '').trim();
        }
        if (!insp) {
          const ref = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-video`)
            .catch(() => null);
          if (!ref || !ref.exists) return miss(1, '①剧本来源',
            '生成原剧本需要输入：先在①剧本来源上传参考视频，或填写灵感/想法，再生成。', 'product');
        }
        return null;
      }
      if (stage === 'product-implant') {
        if (!hasDoc('原剧本.md')) return miss(1, '①剧本来源',
          '生成植入版剧本需要①原剧本：先去①剧本来源生成原剧本（上传参考视频或填灵感），再回来生成商品植入。', 'product');
        const nameEl = document.querySelector('#pdProdName');
        if (nameEl) {
          // 本步表单有未保存内容时先落盘再校验，避免填了却被误报缺失
          await pdSaveSettings({
            product: { name: nameEl.value,
                       price: (document.querySelector('#pdProdPrice') || {}).value || '',
                       selling_points: (document.querySelector('#pdProdPoints') || {}).value || '' },
            instruction: (document.querySelector('#pdInstruction') || {}).value || '' })
            .catch(() => {});
          if (!nameEl.value.trim()) return miss(2, '②商品植入',
            '还缺产品信息：先在本步填产品名（价格/卖点一并填好），再生成植入版剧本。', 'product');
        } else {
          const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`)
            .catch(() => null);
          const prod = (((d || {}).settings || {}).product || {});
          if (!(prod.name || '').trim()) return miss(2, '②商品植入',
            '还缺产品信息：先去②商品植入填产品名（价格/卖点一并填好），再生成植入版剧本。', 'product');
        }
        return null;
      }
      if (stage === 'segment-prompts' && !hasDoc('剧本.md'))
        return miss(2, '②商品植入',
          '生成段提示词需要②植入版剧本：先去②商品植入生成植入版剧本，再回来生成段提示词。', 'product');
      if (stage === 'product-analyze' && !hasInput('卖点'))
        return miss(1, '①商品图+卖点',
          '生成商品剧情分析需要卖点：先去①上传商品图并填写卖点，再生成。', 'product');
      if (stage === 'novel-analyze' && !hasInput('原著'))
        return miss(1, '①原著',
          '生成原著分析需要原著内容：先去①粘贴或导入原著/一句话点子，再生成。', 'manju');
      if (stage === 'develop' && !(hasInput('原著') || hasInput('卖点') ||
          hasDoc('项目开发/source-analysis/triage.md') || hasDoc('项目开发/product-brief.md')))
        return miss(1, '①输入',
          '生成分集需要上游输入：先去①填写原著/卖点（或先生成原著分析/商品分析），再生成分集。');
      if (stage === 'write' && !(hasDoc('剧本.md') ||
          hasDoc('项目开发/creative-brief.md') ||
          hasDoc('项目开发/source-analysis/triage.md') || hasDoc('项目开发/product-brief.md') ||
          hasInput('原著') || hasInput('卖点') || hasInput('场景登记')))
        return miss(1, '①输入',
          '生成剧本需要上游输入：先去①填写卖点/原著（漫剧/商品先完成②分集更好），再生成剧本。');
      if (stage === 'assets' && !hasDoc('剧本.md'))
        return miss(3, '③剧本', '生成视觉设定需要③剧本：先去③生成剧本，再回来生成视觉设定。');
      if (stage === 'storyboard') {
        if (!hasDoc('剧本.md')) return miss(3, '③剧本',
          '生成分镜需要③剧本：先去③生成剧本，再回来生成分镜。');
        if (!hasDoc('视觉设定.md')) return miss(4, '④视觉设定',
          '生成分镜需要④视觉设定：先去④生成视觉设定，再回来生成分镜。');
      }
      if (stage === 'image-prompts') {
        if (!hasDoc('视觉设定.md')) return miss(4, '④视觉设定',
          '生成图片提示词需要④视觉设定：先去④生成视觉设定，再回来生成。');
        if (!hasDoc('分镜.md')) return miss(5, '⑤分镜',
          '生成图片提示词需要⑤分镜：先去⑤生成分镜，再回来生成。');
      }
      if (stage === 'video-prompts' && !hasDoc('分镜.md'))
        return miss(5, '⑤分镜', '生成视频提示词需要⑤分镜：先去⑤生成分镜，再回来生成视频提示词。');
    } catch (e) { /* 前置检查本身失败不阻塞生成，后端校验兜底 */ }
    return null;
  }

  /** 阶段生成确认框：模型/输入来源/费用/覆盖警告说清，确认后才真正触发。
   *  所有阶段生成按钮（工作室①②③、节点工作台、过期横幅）共用这一套。 */
  async function askStageConfirm(stage, label, btn, opts) {
    const suite = (opts && opts.suite) || (META && META.generation_suite) || 'api';
    const isMuse = suite === 'muse';
    const ep = (opts && opts.ep) || (META && META.episode) || 'EP001';
    const lines = [];
    lines.push('生成内容：' + label + '（' + stage + ' · ' + ep + '）');
    if (isMuse) {
      lines.push('方式：Muse 半自动 —— 只建 Muse 任务（¥0，不调文本 API），巡检生成回写后回本页确认');
    } else {
      lines.push('模型：' + ((META && META.llm_model) || '原配置文本模型') +
        '（原配置文本 API；顶部选的视频模型不写剧本）');
      lines.push('费用：按文本 token 计费（不是视频费用）；②③直调批生成、固定前缀吃隐式缓存命中价，生成中可取消，取消后结果不回写');
    }
    // 商品短剧三阶段：输入来源/目标时长/目标视频模型
    if (['script-source', 'product-implant', 'segment-prompts'].includes(stage) &&
        META && META.product_drama) {
      const pd = META.product_drama;
      try {
        // ①页改了时长/灵感还没失焦保存时，确认框前先落盘，保证显示与生成一致
        const durEl = document.querySelector('#pdTargetMin');
        if (stage === 'script-source' && durEl) {
          const mins = parseFloat(durEl.value);
          await pdSaveSettings({
            target_seconds: mins > 0 ? Math.round(mins * 60) : 0,
            target_seconds_manual: mins > 0,
            inspiration: (document.querySelector('#pdInspiration') || {}).value || '' });
        }
        const d = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/settings`);
        const _de = (!isMuse && d.direct_estimates) ? d.direct_estimates[stage] : null;
        if (_de) lines.push('预计调用：直调批生成约 ' + _de.calls + ' 次（' + _de.units + '），输入约 ' + _de.prompt_tokens + ' tokens、输出约 ' + _de.completion_tokens + ' tokens，费用约 ¥' + _de.cost_min_yuan + '–¥' + _de.cost_max_yuan + '（' + _de.note + '）');
        const cfg = d.settings || {};
        if (stage === 'script-source') {
          const ref = await api(`/api/projects/${encodeURIComponent(PID)}/product-drama/reference-video`)
            .catch(() => null);
          lines.push('输入来源：' + (ref && ref.exists
            ? '参考视频解析（' + ref.file + '，原片 ' + ref.duration + 's）还原剧本'
            : '灵感原创' + (cfg.inspiration ? '：「' + String(cfg.inspiration).slice(0, 60) + '」' : '（未填灵感）')));
          if (!isMuse && ref && ref.exists) {
            const fp = ref.frame_plan || {};
            if (fp.over_limit) {
              lines.push('⚠ 参考视频关键帧 ' + fp.frames_total +
                ' 张超过全发上限 300 张：生成将被拦截（不静默丢帧），请重新上传解析');
            } else if (fp.count) {
              lines.push('真参考：将发送全部关键帧 ' + fp.count +
                ' 张（detail=low，带时间戳）' +
                (fp.has_transcript
                  ? ' + 台词全文 ' + fp.transcript_chars + ' 字（' +
                    fp.transcript_source + '，原句保留）'
                  : '；⚠ 无台词转写，本次只看画面、台词按画面推断') +
                '给 DeepSeek 尽量还原原剧本；输入估算约 ' +
                ((fp.est_image_tokens || 0) + (fp.est_text_tokens || 0)) +
                ' token/轮（约 ¥' + Number(fp.est_cost_per_round || 0).toFixed(3) +
                '/轮，生成多轮重发另计）；主通道拒图明确报错，切兜底时剥图降级并明示');
            } else {
              lines.push('真参考：无可用关键帧，本次纯文本生成（AI 看不到参考视频画面）' +
                (fp.has_transcript ? '，台词文本仍会发送' : ''));
            }
          }
        } else if (stage === 'product-implant') {
          const prod = cfg.product || {};
          lines.push('输入来源：原剧本 + 商品植入（' + (prod.name || '未填产品名') +
            (prod.price ? ' · ' + prod.price : '') + '）');
          // 时长预算明示：原时长/目标/压缩比例，>30%质量风险需确认；
          // 现有②正文实测与页眉自报不一致时明示（页眉非系统校验）
          const ip = d.implant_duration_plan || {};
          if (ip.original_seconds) {
            lines.push('时长预算：①原剧本约' + Math.round(ip.original_seconds) +
              '秒 → ②目标' + Math.round(ip.target_seconds) + '秒' +
              (ip.compression_ratio > 0
                ? '，需在②改写压缩约' + Math.round(ip.compression_ratio * 100) +
                  '%（合并场次/精简台词，不加速语速）'
                : '，正文实测对齐目标'));
            if (ip.needs_confirm) lines.push(
              '⚠ 压缩超过30%：剧情密度与台词质量有风险，确认生成即确认按此目标压缩改写；' +
              '如不想压这么多，先回①改大目标时长');
            const cur = ip.current || {};
            if (cur.estimated_seconds && !cur.complete) lines.push(
              '现有②正文实测约' + cur.estimated_seconds + '秒' +
              (cur.header_claimed_seconds
                ? '（页眉自报' + cur.header_claimed_seconds +
                  '秒，页眉是模型自报不是系统校验）' : '') +
              '，未达预算；重新生成后系统按正文实测校验，偏差>10%只打回超支场');
          }
        } else {
          lines.push('输入来源：植入版剧本 → 按目标模型硬格式拆段提示词');
        }
        const ds = d.duration_source || {};
        const tsec = ds.seconds || cfg.target_seconds || 600;
        lines.push('目标时长：' + (tsec / 60).toFixed(1).replace(/\.0$/, '') + ' 分钟（' + tsec +
          ' 秒，来源：' + (ds.label || '页面设定') + '）' +
          (ds.warning ? '；⚠' + ds.warning : '') +
          ' · 目标视频模型：' + (cfg.target_model || pd.target_model || '未选'));
      } catch (e) { /* 设置拉不到不阻塞确认，基础信息已够 */ }
    }
    if (opts && opts.instruction) lines.push('修改意见（最高优先级）：' + opts.instruction);
    if (opts && /^续写补齐/.test(opts.instruction || '')) {
      lines.push('续写模式：只补缺失场次/段落/段号，已落盘内容原样保留、禁止整篇覆盖（系统后端拦截 overwrite 与重复编号）');
      lines.push(isMuse ? '预计追加费用：¥0（Muse 半自动）'
        : '预计追加费用：按缺失量计文本 token，无法精确预估；单阶段估算超 ¥5 或单次输入超20万token 会费用熔断暂停明示，确认后点续写可继续，不静默结束');
    }
    const exists = /重新生成|重生/.test(btn.textContent || '');
    if (exists) lines.push('⚠ 已有' + label + '：确认后将重新生成并覆盖当前内容（运行前版备份到历史/，取消不回滚已落盘内容）');
    return appConfirm({
      icon: isMuse ? '🟣' : '✨',
      title: (exists ? '重新生成' : '生成') + label,
      sub: isMuse ? 'Muse 任务 · ¥0' : '文本 API 生成 · 按 token 计费',
      message: lines.join('\n'),
      okText: isMuse ? '建 Muse 任务' : '确认生成',
      cancelText: '先不生成',
      danger: exists,
    });
  }

  /** 提交阶段任务：先确认，再 SSE 实时推进度，轮询作兜底；生成中可取消。 */
  async function runStage(stage, label, btn, opts) {
    if (!LIVE) return notify('后端未连接，无法生成');
    const pre = await checkStagePrereq(stage);
    if (pre) return showPrereqDialog(pre);
    if (!(opts && opts.skipConfirm)) {
      const ok = await askStageConfirm(stage, label, btn, opts);
      if (!ok) { notify('已取消，未触发生成'); return false; }
    }
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const body = document.querySelector('#' + curPage + 'Body .ws') || document.getElementById(curPage + 'Body')
      || document.getElementById('minsuBody');
    let err = document.getElementById('genErr');
    if (!err && body) { err = document.createElement('pre'); err.id = 'genErr'; body.prepend(err); }
    if (err) err.style.display = 'none';

    const old = btn.textContent;
    const t0 = Date.now();
    // 运行态单一来源：enhance 重挂时按此渲染稳定禁用态，不重置闪烁
    _stageRunState = { stage, label, turns: 0, startedAt: t0, source: 'local' };
    applyStageRunState(btn);
    const contBtn0 = document.getElementById('pdContinueStage');
    if (contBtn0) { contBtn0.disabled = true;
      setTextIfChanged(contBtn0, '生成中，续写暂不可用'); }
    let stream = null, eventCount = 0, turnsSeen = 0;
    // 进度条：直接在 btn 右边挂一个小 span 显示实时轮数+token
    let live = document.getElementById('genLive');
    if (!live) {
      live = document.createElement('span'); live.id = 'genLive';
      live.style.cssText = 'margin-left:8px;font-size:12px;color:#7a8393';
      btn.parentElement.appendChild(live);
    } else if (live.parentElement !== btn.parentElement) {
      btn.parentElement.appendChild(live);
    }

    try {
      if (stage === 'novel-analyze' && window.__saveNovel) await window.__saveNovel();
      const _instr = (opts && opts.instruction) ? '&instruction=' + encodeURIComponent(opts.instruction) : '';
      const job = await api(`/api/projects/${encodeURIComponent(PID)}/run/${stage}?ep=${(opts && opts.ep) || META.episode}${_instr}`, { method: 'POST' });
      if (job.suite === 'muse' || job.status === 'muse_task') {
        // Muse 套：只建了任务，不调文本 API；状态条接管后续流转显示
        notify(job.created === false
          ? `${label}已有任务 ${job.id}（状态 ${(job.muse_task || {}).status || '进行中'}），未重复建任务；回写后在本页顶部状态条确认`
          : `已建 Muse 文本任务 ${job.id}（${label}，¥0）：巡检会自动生成回写，回写后回本页确认`);
        live.textContent = '🟣 已建 Muse 任务，等旁聊生成回写';
        await reload();
        return;
      }
      notify(`已提交${label}生成（模型 ${job.model || ''}），生成中可点「取消生成」`);
      live.textContent = `⏳ 已提交 · ${job.stage_label || label}（${stage}）· 模型 ${job.model || ''}（原配置文本 API）· 已运行 0s`;
      // 生成中取消按钮：真取消（后端停后续调用、已落盘内容保留不回滚）
      let cancelBtn = document.getElementById('genCancelBtn');
      if (!cancelBtn) {
        cancelBtn = document.createElement('button');
        cancelBtn.id = 'genCancelBtn';
        cancelBtn.className = 'btn btn-ghost btn-sm';
        cancelBtn.style.marginLeft = '8px';
      }
      cancelBtn.disabled = false;
      setTextIfChanged(cancelBtn, '取消生成');
      cancelBtn.onclick = async () => {
        const ok = await appConfirm({ icon: '🛑', title: '取消生成' + label,
          message: '停止后续生成，已落盘内容保留不回滚；当前模型调用最长再等 60 秒自动释放，其 token 费用已产生，后续轮次不再调用。',
          okText: '取消生成', cancelText: '继续生成', danger: true });
        if (!ok) return;
        cancelBtn.disabled = true; setTextIfChanged(cancelBtn, '取消中…');
        try {
          const r = await api(`/api/projects/${encodeURIComponent(PID)}/run-lock/cancel`, { method: 'POST' });
          setTextIfChanged(live, '🛑 ' + (r.message || '已请求取消，等待当前调用结束…'));
          notify(r.message || '已请求取消');
        } catch (e) {
          notify('取消失败：' + e.message);
          cancelBtn.disabled = false; setTextIfChanged(cancelBtn, '取消生成');
        }
      };
      if (cancelBtn.parentElement !== btn.parentElement)
        btn.parentElement.appendChild(cancelBtn);
      // 建 SSE：EventSource 自动重连，失败不影响主流程
      try {
        stream = new EventSource(`/api/jobs/${job.id}/stream`);
        stream.onmessage = (ev) => {
          eventCount++;
          try {
            const e = JSON.parse(ev.data);
            if (e.action === 'start' && e.turn) {
              turnsSeen = Math.max(turnsSeen, e.turn);
              if (_stageRunState) _stageRunState.turns = turnsSeen;
              applyStageRunState(btn);
              const u = e.usage || {};
              setTextIfChanged(live, `⏳ ${label}（${stage}）第 ${e.turn} 轮 · prompt=${u.prompt || 0} · comp=${u.completion || 0}` +
                ` · 已运行 ${Math.round((Date.now() - t0) / 1000)}s`);
            } else if (e.chunk) {
              setTextIfChanged(live, `⏳ ${label}：${e.chunk}`);
            }
          } catch (_) {}
        };
      } catch (_) { /* EventSource 不可用就走纯轮询 */ }

      let j = job;
      while (j.status === 'running') {
        const secs = Math.round((Date.now() - t0) / 1000);
        const tail = (j.events_tail || []).slice(-1)[0] || (j.log_tail || []).slice(-1)[0];
        const turnMatch = tail && String(tail.chunk || tail).match(/第\s*(\d+)\s*轮/);
        if (turnMatch) turnsSeen = Math.max(turnsSeen, Number(turnMatch[1]));
        if (_stageRunState) _stageRunState.turns = turnsSeen;
        applyStageRunState(btn);  // 稳定禁用态，只增量改文字
        setTextIfChanged(live, j.cancelling
          ? `🛑 ${label}取消中…已落盘内容保留不回滚，最长再等 60 秒自动释放`
          : `⏳ ${j.stage_label || label}（${stage}）· 模型 ${j.model || ''} · 已运行 ${secs}s` +
            (tail ? ' · ' + (tail.chunk || tail) : '') +
            (secs > 300 ? ' · ⚠ 超过 5 分钟，建议取消重试或查文本 API' : ''));
        await sleep(2000);
        j = await api('/api/jobs/' + job.id);
      }
      if (stream) { try { stream.close(); } catch (_) {} }
      if (j.status === 'cancelled') {
        await reload();
        notify(`《${label}》已取消：已停止后续生成，已落盘内容保留，可继续操作`);
      } else if (j.status === 'done' && j.ok) {
        await reload();
        notify(`《${label}》已生成并回写 · ${j.turns} 轮 · ${(Date.now() - t0) / 1000 | 0}s`);
      } else if (j.status === 'done') {
        await reload();
        if (err && document.contains(err)) { err.style.display = 'block'; err.textContent = (j.incomplete_reason ? j.incomplete_reason + '\n' : '') + (j.check_output || '校验未通过'); }
        notify(j.incomplete_reason || '校验未通过，错误已显示在页面上');
      } else {
        notify('运行失败：' + (j.error || '未知错误'));
      }
    } catch (e) {
      notify('提交失败：' + e.message);
    } finally {
      if (_stageRunState && _stageRunState.source === 'local')
        _stageRunState = null;
      btn.disabled = false; delete btn.dataset.running;
      btn.removeAttribute('title');
      setTextIfChanged(btn, old);
      setTextIfChanged(live, '');
      const cb = document.getElementById('genCancelBtn');
      if (cb) cb.remove();
      if (stream) try { stream.close(); } catch (_) {}
    }
    return true;
  }

  /* ---------------- 原著输入持久化（漫剧 step1） ---------------- */
  /** 粘贴即存：localStorage 草稿兜底 + 防抖写 输入/原著.md；进入页面回填（草稿优先于服务器旧值）。 */
  function bindNovel(root) {
    const curStep = (typeof state !== 'undefined' && state.step) ? (state.step.manju || 1) : 1;
    if (curStep !== 1 || !PID) return;
    const ta = root.querySelector('#novelInput') || root.querySelector('textarea.input');
    if (!ta || ta.dataset.wiredNovel === PID) return;
    ta.dataset.wiredNovel = PID;
    const key = 'novelDraft:' + PID;
    const stateEl = () => document.getElementById('novelSaveState');
    let timer = null, saving = null;
    const save = async () => {
      const text = ta.value;
      try { localStorage.setItem(key, JSON.stringify({ text, ts: Date.now() })); } catch (e) {}
      if (PROJ.manju) PROJ.manju.brief = text;
      if (!LIVE) return true;
      try {
        await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('原著')}`, {
          method: 'PUT', body: JSON.stringify({ content: text })
        });
        const el = stateEl(); if (el) el.textContent = '已保存 ' + new Date().toLocaleTimeString();
        return true;
      } catch (e) {
        const el = stateEl(); if (el) el.textContent = '保存失败（草稿已留本地）：' + e.message;
        return false;
      }
    };
    window.__saveNovel = () => { clearTimeout(timer); saving = save(); return saving; };
    window.__novelNext = async () => { await window.__saveNovel(); jump('manju', 2); };
    ta.addEventListener('input', () => {
      try { localStorage.setItem(key, JSON.stringify({ text: ta.value, ts: Date.now() })); } catch (e) {}
      if (PROJ.manju) PROJ.manju.brief = ta.value;
      const el = stateEl(); if (el) el.textContent = '保存中…';
      clearTimeout(timer); timer = setTimeout(save, 800);
    });
    ta.addEventListener('change', save);
    ta.addEventListener('blur', save);
    // 回填：本地草稿（未及落盘的粘贴）优先，其次服务器 输入/原著.md
    (async () => {
      let draft = '';
      try { draft = (JSON.parse(localStorage.getItem(key) || '{}').text) || ''; } catch (e) {}
      let server = '';
      if (LIVE) {
        try { server = (await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('原著')}`)).content || ''; }
        catch (e) {}
      }
      const text = draft && draft !== server ? draft : (server || draft);
      if (text && ta.value !== text && document.activeElement !== ta) ta.value = text;
      if (PROJ.manju && text) PROJ.manju.brief = text;
      if (draft && draft !== server) save();  // 草稿补落盘
    })();
  }

  /** 顶部统一模型选择器：muse=全流程半自动¥0；付费模型=api 套，
   * drama10 同步 target_model（③段提示词规格/⑤段生产通道），
   * ①②③文本走原配置文本模型 META.llm_model（不是视频模型写剧本）。 */
  window.__setSuiteModel = async function (k) {
    const names = { muse: 'Muse', wan3: 'Wan3', happywan: 'HappyWan',
                    seedance: 'Seedance 2.0', 'seedance-2.5': 'Seedance 2.5', h3: 'MiniMax H3' };
    if (!names[k] || !LIVE || !PID) { render(); return; }
    if (k !== 'muse') {
      await refreshPaidState();
      if (!PAID_ENABLED) { notify(PAID_DENIED_MSG); render(); enhance(); return; }
    }
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/nodes/suite',
        { method: 'PUT', body: JSON.stringify({ model: k }) });
      if (META) {
        META.generation_suite = r.suite; META.studio_model = r.model;
        META.video_provider = r.provider || META.video_provider;
        if (r.llm_model) META.llm_model = r.llm_model;
        if (META.product_drama && r.target_model) META.product_drama.target_model = r.target_model;
      }
      if (typeof state !== 'undefined') state.model = k;
      notify(k === 'muse'
        ? '已切换 Muse 半自动（全流程）：剧本/图片/视频都只建任务不计费，巡检生成回写后回页面确认'
        : '已切换 ' + names[k] + '：③段提示词与⑤段生产走该模型；剧本由 ' +
          ((META && META.llm_model) || '原配置文本模型') + ' API 生成');
    } catch (e) { notify('切换失败：' + e.message); }
    render(); enhance();
  };

  /* ---------------- 卖点保存（民宿 + 商品短剧共用 textarea） ---------------- */
  /** 卖点 textarea 失焦即保存到 输入/卖点（商品短剧的 step1 和民宿 step1 都用这个）。 */
  function bindBrief(root) {
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const curStep = (typeof state !== 'undefined' && state.step) ? (state.step[curPage] || 1) : 1;
    if (curStep !== 1) return;
    const ta = root.querySelector('textarea.input');
    if (!ta || ta.dataset.wired) return;
    ta.dataset.wired = '1';
    const tag = document.createElement('span');
    tag.className = 'wired-badge';
    tag.textContent = '已接入：失焦即保存';
    ta.parentElement.appendChild(tag);
    ta.addEventListener('change', async () => {
      try {
        await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('卖点')}`, {
          method: 'PUT', body: JSON.stringify({ content: ta.value })
        });
        notify('卖点已保存');
      } catch (e) { notify('保存失败：' + e.message); }
    });
  }

  /* ---------------- step1 项目基础信息：标题 / 画幅 / 时长持久化 ---------------- */
  /** 原型 s1Minsu 里项目名只改内存、画幅/时长硬编码 "9:16 · 22s"——render 后被后端真实数据覆盖。
   *  这里在 enhance 里回填真实值 + 绑 onchange → PATCH /api/projects/{pid}。 */
  function bindStep1Basic(root) {
    if (!LIVE) return;
    const curStep = (typeof state !== 'undefined' && state.step) ? (state.step[state.page] || 1) : 1;
    if (curStep !== 1) return;
    // 用 h3 文本定位 step1 panel（唯一标识：包含 "项目 & 卖点" 或 "原著 / 点子"）
    const h3 = root.querySelector('.panel-box h3');
    if (!h3) return;
    const panel = h3.closest('.panel-box');
    if (!panel || panel.dataset.wiredBasic) return;
    panel.dataset.wiredBasic = '1';

    const cur = window.__REAL__ || {};
    const meta = cur.meta || {};
    const p = window.PROJ && PROJ[state.page] ? PROJ[state.page] : {};
    const pMeta = p.meta || {};

    // 用 .field-label 文本匹配定位字段
    const labels = Array.from(panel.querySelectorAll('.field-label'));
    const findInput = (labelText) => {
      const lab = labels.find(l => l.textContent.trim().indexOf(labelText) === 0);
      if (!lab) return null;
      const box = lab.parentElement;
      return box.querySelector('input.input, select.select') || box.querySelector('input.input');
    };

    // 1. 项目名 → PATCH title
    const nameInput = findInput('项目名');
    if (nameInput) {
      // 回填原始项目名（显示用 name/title 带「（ID）· EP001」，不能回填进可编辑框，
      // 否则改名保存会把 ID 后缀写进项目标题）
      nameInput.value = meta.title || pMeta.rawTitle || nameInput.value;
      nameInput.addEventListener('change', async () => {
        try {
          await api(`/api/projects/${encodeURIComponent(PID)}`, {
            method: 'PATCH', body: JSON.stringify({ title: nameInput.value })
          });
          const label = projLabel({ title: nameInput.value, id: meta.id || PID });
          if (p.meta) {
            p.meta.rawTitle = nameInput.value;
            p.meta.name = label;
            p.meta.title = (state.page === 'manju' || state.page === 'product')
              ? label + ' · EP001' : label;
          }
          if (META) META.title = nameInput.value;
          notify('项目名已保存');
        } catch (e) { notify('保存失败：' + e.message); }
      });
    }

    // 2. 画幅/时长 → PATCH aspect + target_seconds
    //    原型硬编码 "9:16 · 22s"——先用真实值覆盖
    const durInput = findInput('画幅');
    if (durInput) {
      const aspect = pMeta.aspect || meta.aspect || '9:16';
      const dur = pMeta.dur || meta.seconds || 22;
      durInput.value = `${aspect} · ${dur}s`;
      durInput.addEventListener('change', async () => {
        const m = durInput.value.match(/^(\d{1,2}:\d{1,2})\s*[·\-xX]\s*(\d+)\s*s?$/);
        if (!m) return notify('格式应为 "9:16 · 22s"');
        const body = { aspect: m[1], target_seconds: parseInt(m[2], 10) };
        try {
          await api(`/api/projects/${encodeURIComponent(PID)}`, {
            method: 'PATCH', body: JSON.stringify(body)
          });
          if (p.meta) { p.meta.aspect = body.aspect; p.meta.dur = body.target_seconds; }
          notify('画幅/时长已保存');
        } catch (e) { notify('保存失败：' + e.message); }
      });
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
      `段长5–28s由台词量+情绪语速定 · 参考图≤10·视频/音频≤5 · 480P ¥0.18/s</option>`;
  }
  function pdMissingText(c) {
    const m = c.missing_segments || [];
    if (!m.length) return '';
    return m.length > 1 ? '段' + m[0] + '–' + m[m.length - 1] : '段' + m[0];
  }
  /* 一键同步段头（③横幅/⑤确认框共用）：先预览改动段数/总时长
     变化/超28拆段拦截，确认后才写回（备份历史/，正文不动，
     不计费）。取消/无可同步返回 null。 */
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
    const syncState = () => {
      if (!_pdDocEdit || _pdDocEdit.doc !== doc) return;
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
      if (_pdDocEdit && _pdDocEdit.doc === doc) {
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
      let content = (window.__REAL__ && window.__REAL__.docs || {})[doc] || '';
      let mtime = ((window.__REAL__ && window.__REAL__.doc_mtimes) || {})[doc] || 0;
      _pdDocEdit = { doc, original: content, current: content, mtime,
        dirty: false, promptedMtime: null };
      ta.value = content;
      showEditor();
      if (!content) notify('直接粘贴全部内容，保存后即可进下一步');
      try {
        const fresh = await api('/api/projects/' + encodeURIComponent(PID) +
          '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
        // 拉全文期间用户已开始改：不覆盖输入，只校准 mtime 基线
        if (_pdDocEdit && _pdDocEdit.doc === doc && !_pdDocEdit.dirty) {
          _pdDocEdit.original = fresh.content || '';
          _pdDocEdit.current = _pdDocEdit.original;
          _pdDocEdit.mtime = fresh.mtime || 0;
          ta.value = _pdDocEdit.original;
          syncState();
        } else if (_pdDocEdit && _pdDocEdit.doc === doc) {
          _pdDocEdit.mtime = fresh.mtime || 0;
        }
      } catch (e) { /* 拉不到就用内存快照，保存时 mtime 冲突会拦截 */ }
    };
    panel.querySelectorAll('[data-pd-doc-edit]').forEach(el => {
      el.addEventListener('click', enterEdit);
    });
    panel.__pdEnterEdit = enterEdit;
    if (_pdDocEdit && _pdDocEdit.doc === doc) enterEdit();  // 重渲染后恢复编辑态
    ta.addEventListener('input', syncState);
    cancelBtn.onclick = async () => {
      if (_pdDocEdit && _pdDocEdit.dirty) {
        const ok = await appConfirm({ icon: '✏️', title: '放弃未保存改动？',
          message: doc + ' 有未保存的改动，取消编辑会丢弃这些改动，恢复原文。',
          okText: '放弃改动', cancelText: '继续编辑', danger: true });
        if (!ok) return;
      }
      exitEdit();
    };
    saveBtn.onclick = async () => {
      if (!_pdDocEdit || _pdDocEdit.doc !== doc) return;
      const content = ta.value;
      if (!content.trim()) {
        return notify('内容为空，已拦截：不要存空文档覆盖 ' + doc + '，粘贴正文后再保存');
      }
      if (content === _pdDocEdit.original) return notify('无改动，不用保存');
      saveBtn.disabled = true;
      try {
        if (doc === '视频提示词.md') {
          // 保存前轻校验：复用上传预览解析（只解析不落盘），0 段警告确认
          const fd = new FormData();
          fd.append('file', new Blob([content], { type: 'text/markdown' }), '视频提示词.md');
          const pv = await api('/api/projects/' + encodeURIComponent(PID) +
            '/product-drama/segment-prompts/preview-upload?ep=' + encodeURIComponent(ep),
            { method: 'POST', body: fd, headers: {} });
          if (!pv.segment_count) {
            const go = await appConfirm({ icon: '⚠️', title: '解析不到段落',
              message: '这份视频提示词解析不到任何段：' +
                (pv.diagnosis || (pv.errors && pv.errors[0]) ||
                  '支持「段 N｜标题」「段N」「小节N（约Xs）」纯文本或「## 段 N｜场 M｜场景 · 标题」') +
                '。保存后④设定图与⑤段卡片将无段可用。仍要保存吗？',
              okText: '仍要保存', cancelText: '返回修改', danger: true });
            if (!go) { syncState(); return; }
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
        const r = await api('/api/projects/' + encodeURIComponent(PID) +
          '/nodes/text?ep=' + encodeURIComponent(ep),
          { method: 'PUT', body: JSON.stringify({ name: doc, content,
            expected_mtime: _pdDocEdit.mtime }) });
        if (window.__REAL__ && window.__REAL__.pid === PID && window.__REAL__.docs) {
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
        await reload();
      } catch (e) {
        syncState();
        if (e.status === 409) {
          const loadNew = await appConfirm({ icon: '📄', title: doc + ' 已被修改',
            message: '保存冲突：这份文档在你编辑期间被别处写回了新版。' +
              '载入新版会丢弃当前编辑；保留编辑可继续改，再保存时会覆盖新版。',
            okText: '载入新版', cancelText: '保留编辑' });
          if (loadNew) {
            try {
              const fresh = await api('/api/projects/' + encodeURIComponent(PID) +
                '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
              _pdDocEdit.original = fresh.content || '';
              _pdDocEdit.mtime = fresh.mtime || 0;
              ta.value = _pdDocEdit.original;
              syncState();
              notify('已载入最新版 ' + doc);
            } catch (e2) { notify('载入新版失败：' + e2.message); }
          } else {
            try {
              const fresh = await api('/api/projects/' + encodeURIComponent(PID) +
                '/docs/' + encodeURIComponent(doc) + '?ep=' + encodeURIComponent(ep));
              _pdDocEdit.mtime = fresh.mtime || 0;
            } catch (e2) { /* 拿不到新 mtime 就保持原值，下次保存再冲突提示 */ }
            notify('保留你的编辑，再点保存会覆盖新版');
          }
        } else {
          notify('保存失败：' + e.message);
        }
      }
    };
    if (!window.__pdDocUnloadBound) {
      window.__pdDocUnloadBound = true;
      window.addEventListener('beforeunload', (e) => {
        if (_pdDocEdit && _pdDocEdit.dirty) { e.preventDefault(); e.returnValue = ''; }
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

  /** 打开系统文件选择器，选完回调（input 用完即弃，不入 DOM 树）。 */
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

  /* ---------------- 顶栏成本：本项目累计（后端账本为唯一来源） ---------------- */
  /** 顶栏「本项目成本（项目名）」= 该项目累计（不滚动窗口）；无当前项目
      显示全部可见项目合计并明示。点击展开文本/设定图/视频数量×单价明细。 */
  let _costData = null;
  function _costRows(c) {
    const cats = c.categories || {};
    const money = v => '¥' + Number(v || 0).toFixed(2);
    const breakdown = (cat, unit) => Object.values(cat.price_breakdown || {})
      .map(b => unit === 's'
        ? `¥${b.price}/秒×${Math.round(b.seconds)}s（${b.count}段）`
        : `¥${b.price}×${b.count}`).join(' + ');
    const row = (label, detail, total) =>
      `<div style="display:flex;justify-content:space-between;gap:16px;padding:5px 0;border-bottom:1px solid rgba(255,255,255,.07)">
         <span>${label}<div style="color:#7a8393;font-size:12px">${detail}</div></span>
         <b>${money(total)}</b></div>`;
    const t = cats.text || {}, im = cats.image || {}, v = cats.video || {},
          au = cats.audio || {}, mu = cats.muse || {};
    let html = '';
    html += row('文本（①②③等）',
      `${t.count || 0} 次调用 · 输入 ${t.prompt_tokens || 0}（缓存命中 ${t.cached_tokens || 0} / 未命中 ${Math.max(0,(t.prompt_tokens||0)-(t.cached_tokens||0))}）/ 输出 ${t.completion_tokens || 0} tokens（估算）`
      + (t.unknown_price_calls ? ` · ${t.unknown_price_calls} 次单价未登记未计价` : ''), t.total);
    html += row('设定图', `${im.count || 0} 张` + (breakdown(im) ? ' · ' + breakdown(im) : ''), im.total);
    html += row('视频', `${v.count || 0} 段 · ${Math.round(v.seconds || 0)}s`
      + (breakdown(v, 's') ? ' · ' + breakdown(v, 's') : ''), v.total);
    if (au.count) html += row('音频', `${au.count} 条`, au.total);
    html += row('Muse', `${mu.count || 0} 次`, mu.total);
    if (c.pending && c.pending.count)
      html += row('进行中（不计入总价）', `${c.pending.count} 个任务预估`, c.pending.estimated);
    if (c.failed_charged && c.failed_charged.count)
      html += row('失败已扣费（已计入）', `${c.failed_charged.count} 条`, c.failed_charged.total);
    if (c.refunded_total) html += row('退款冲减', '已从总价扣除', -c.refunded_total);
    html += `<div style="display:flex;justify-content:space-between;padding:7px 0 2px">
               <b>合计</b><b>${money(c.total_cost)}</b></div>`;
    (c.notes || []).forEach(n => {
      html += `<div style="color:#7a8393;font-size:12px;margin-top:3px">${esc(n)}</div>`;
    });
    return html;
  }
  async function syncTopbarCost() {
    const el = document.getElementById('tbCostNum');
    const label = document.getElementById('tbCostLabel');
    if (!el || !LIVE) return;
    try {
      const c = await api(PID ? '/api/costs?pid=' + encodeURIComponent(PID) : '/api/costs');
      _costData = c;
      if (label) label.textContent = (c.scope && c.scope.label) || '本项目成本';
      el.textContent = '¥' + Number(c.total_cost || 0).toFixed(2);
      const box = document.getElementById('tbCost');
      if (box) box.title = '点击看文本/设定图/视频成本明细 · 按项目累计';
      const panel = document.getElementById('costPanel');
      if (panel && panel.style.display !== 'none') _paintCostPanel();
    } catch (e) {}
  }
  function _paintCostPanel() {
    const panel = document.getElementById('costPanel');
    if (!panel || !_costData) return;
    panel.innerHTML = `<b>${esc((_costData.scope && _costData.scope.label) || '成本明细')}</b>`
      + `<div style="margin-top:6px">${_costRows(_costData)}</div>`;
  }
  document.addEventListener('click', async e => {
    const box = document.getElementById('tbCost');
    if (!box) return;
    let panel = document.getElementById('costPanel');
    if (box.contains(e.target)) {
      if (!panel) {
        panel = document.createElement('div');
        panel.id = 'costPanel';
        panel.style.cssText = 'position:fixed;top:52px;right:16px;z-index:9999;width:min(430px,92vw);'
          + 'background:#141922;border:1px solid rgba(255,255,255,.14);border-radius:12px;'
          + 'padding:14px 16px;box-shadow:0 12px 40px rgba(0,0,0,.5);font-size:13px';
        document.body.appendChild(panel);
      }
      const open = panel.style.display !== 'none' && panel.innerHTML;
      panel.style.display = open ? 'none' : 'block';
      if (!open) { panel.innerHTML = '加载成本明细…'; await syncTopbarCost(); _paintCostPanel(); }
    } else if (panel && !panel.contains(e.target)) {
      panel.style.display = 'none';
    }
  });

  /* ---------------- 后端不可达时的显式提示 ---------------- */
  /** 以前这里会回落到静态快照让人以为数据是活的；现在直接挂一条红色横幅，说明真实原因。 */
  function showBackendBanner() {
    if (NEED_LOGIN || document.getElementById('loginGate')) return;   // 未登录不展示
    if (document.getElementById('backendBanner')) return;
    const el = document.createElement('div');
    el.id = 'backendBanner';
    el.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:9999;padding:8px 14px;'
      + 'background:#7a1f1f;color:#ffe3e3;font-size:12.5px;display:flex;gap:12px;align-items:center';
    el.innerHTML = '<b>后端未连接</b><span>页面上的数据全部来自接口，此时无法加载任何项目。</span>'
      + '<span style="opacity:.75">' + esc(LAST_ERROR || '请确认 uvicorn 已启动') + '</span>'
      + '<button style="margin-left:auto;background:#00000033;border:none;color:inherit;padding:3px 10px;border-radius:6px;cursor:pointer"'
      + ' onclick="location.reload()">重试</button>';
    document.body.appendChild(el);
  }

  /* ---------------- 单价同步（后端为唯一来源） ---------------- */
  /** 拉 /produce/preview，把后端真实单价写回原型 MODELS 的「当前 provider 档」。
   *  后端 provider=minimax-h3 落到 h3 档（提示词方言选择器不影响计费档）；
   *  provider=wan3 落到 wan3 档（单价按分辨率变：480P 0.3 / 720P 0.6 / 1080P 1.2）。
   *  返回 { pv, changed }；changed=true 时调用方重渲染一次，让 chip 文案刷新。 */
  async function syncModelPrices() {
    if (typeof MODELS === 'undefined' || !LIVE || !PID) return null;
    let pv = null;
    try {
      pv = await api(`/api/projects/${encodeURIComponent(PID)}/produce/preview?ep=${encodeURIComponent(META.episode)}`);
    } catch (e) { return null; }
    if (!pv) return null;
    LAST_PREVIEW = pv;
    let changed = false;
    const price = pv.price_per_second;
    const slot = pv.provider === 'wan3' ? 'wan3' : 'h3';
    const M = MODELS[slot];
    if (!M) return { pv, changed };
    if (price > 0) {
      if (M.price !== price) changed = true;
      M.price = price;
      M.builtin = true;
      M.note = `后端实时价 ${price} 元/秒 · ${pv.model || '模型未配置'} @ ${pv.resolution || '—'}（以平台报价为准）`;
      M.priceFromServer = true;
    } else {
      M.note = '后端未返回单价（模型未配置或未登记报价），费用请以平台账单为准';
    }
    return { pv, changed };
  }

  /* ---------------- 第 7 步生产面板覆盖 ---------------- */
  /** 生产面板：拉真实 /outputs（CLI / 前端生产都在）+ /media/jobs 状态。
   *  原型原生只在 startProd 闸门弹窗里渲染 outputs，CLI 生产的前端"视而不见"——这里补全。 */
  async function renderProducePanel() {
    await sleep(60);
    // 必须取「当前 tab」的步数：原来写成 state.step.product || manju || minsu，
    // 民宿页会被 manju 的步数抢先命中（初始都是 1），第 7 步永远渲染不出真实面板
    const curPage = typeof state !== 'undefined' ? state.page : 'minsu';
    const curStep = (typeof state !== 'undefined' && state.step) ? (state.step[curPage] || 1) : 1;
    if (curStep < 7) return;
    const page = document.getElementById(
      curPage === 'product' ? 'page-product' : curPage === 'manju' ? 'page-manju' : 'page-minsu'
    );
    if (!page) return;
    // 第 7 步的宿主容器由 index.html 的 s7Prod() 提供（只留宿主容器）
    const prodRoot = page.querySelector('#prodHost');
    if (!prodRoot) return;

    try {
      const health = await api('/api/health').catch(() => ({
        speech: { minimax: { enabled: false } }, image: { minimax: { enabled: false } }
      }));
      const speechOn = !!health?.speech?.minimax?.enabled;
      const imageOn = !!(health?.image?.volcengine?.enabled || health?.image?.minimax?.enabled);

      const [outs, jobs] = await Promise.all([
        api(`/api/projects/${encodeURIComponent(PID)}/outputs`).catch(() => []),
        api('/api/media/jobs').catch(() => []),
      ]);
      // 生产预览必须在拼镜头卡之前拉新：旧写法先用上一次 LAST_PREVIEW 拼卡，
      // 队列里确认选定新版后回生产页，卡片仍显示「待生产」（首次进入更为空）。
      const pvFresh = await api(`/api/projects/${encodeURIComponent(PID)}/produce/preview?ep=${META.episode}`).catch(() => null);
      if (pvFresh) LAST_PREVIEW = pvFresh;
      const shotStatus = {};
      // 同一镜可能有多条历史任务（重抽过/失败过）：成功的优先级最高，避免「有片子却显示失败」
      const _rank = st => (st === 'succeeded' || st === 'collected') ? 2 : st === 'failed' ? 1 : 0;
      jobs.filter(j => j.pid === PID).forEach(j => {
        const cur = shotStatus[j.shot];
        if (!cur || _rank(j.status) >= _rank(cur.status)) shotStatus[j.shot] = j;
      });

      // 出图锚点：后端 /produce/anchors 按项目套件/画幅返回状态（Muse 建任务 / 原配置出图）
      let imageBtns = '';
      {
        const anch = await api(`/api/projects/${encodeURIComponent(PID)}/produce/anchors?ep=${META.episode}`).catch(() => null);
        LAST_ANCHORS = anch;
        const list = anch?.anchors || [];
        if (list.length) {
          const muse = anch.suite === 'muse';
          const stTxt = a => a.covered ? ' · ' + (a.covered_reason || '已有实景图·无需出图') + (a.covered_ref ? ' ' + a.covered_ref : '')
            : a.registered ? ' · 已登记' + (a.asset_ref ? ' ' + a.asset_ref : '')
            : a.task_id ? ' · 任务' + ({pending:'待认领',claimed:'生成中',generating:'生成中',written_back:'待确认',awaiting_confirm:'待确认',done:'已完成'}[a.task_status] || a.task_status) : '';
          imageBtns = `<div style="margin-top:10px"><b>🎨 出图锚点</b>（${list.length} 个 · 画幅按类别：人物主设定图3:2/表情道具1:1/特写4:5/场景${esc(anch.aspect || '')} · ${muse ? 'Muse 半自动 ¥0' : '原配置出图'}）
            <button class="btn btn-primary btn-sm" id="anchorAll" style="margin-left:8px">${muse ? '一键建 Muse 出图任务（全部未登记）' : '一键出图（全部未登记，计费确认）'}</button>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">${list.map(a =>
              `<button class="btn btn-ghost btn-sm imgAnchorBtn" data-label="${esc(a.label)}" data-title="${esc(a.title)}"${(a.covered || a.registered || ['pending','claimed','generating','written_back','awaiting_confirm'].includes(a.task_status)) ? ' disabled style="opacity:.55"' : ''} title="${a.covered ? '已有真实照片覆盖此锚点，视频生成直接挂载原图，无需 AI 出图' : ''}">${esc(a.label)}${esc(stTxt(a))}</button>`
            ).join('')}</div>
            <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px">${list.filter(a => a.registered && a.asset_path).map(a => {
              const u = '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(a.asset_path);
              return `<div style="width:240px;max-width:100%"><a href="${u}" target="_blank" title="点击打开原图大图"><img src="${u}" style="width:100%;aspect-ratio:3/2;object-fit:contain;border-radius:8px;background:#111;cursor:zoom-in"></a><div class="sub muted">${esc(a.label)} · ${esc(a.aspect || '')}${a.asset_version ? ' · v' + a.asset_version : ''} <a href="${u}&download=1">⬇下载</a> <button class="btn btn-ghost btn-sm anchorRegenBtn" data-label="${esc(a.label)}" data-title="${esc(a.title)}" title="图片有问题时重新生成新版本，旧图保留可回退">重新生成</button></div></div>`;
            }).join('')}</div><div class="sub muted">${muse
              ? `点击未登记锚点 → 建 Muse 出图任务（画幅按类别，巡检自动生成回写，确认后登记参考图）；图片有问题点卡片「重新生成」建新版本任务，可改提示词/填修改意见，队列预览确认后登记，旧图保留可回退（一键全部只建未登记的）`
              : `点击未登记锚点 → 计费确认后调 ${esc({ volcengine: '火山 Seedream-5.0-flash（¥0.12/张）', siliconflow: '硅基流动', minimax: 'MiniMax Image' }[anch.image_provider] || anch.image_provider || '图片供应商')} 按类别画幅出图并登记参考图；图片有问题点卡片「重新生成」计费出新版本，旧图保留可回退（一键全部只建未登记的）`}</div></div>`;
        } else if (anch) {
          imageBtns = `<div style="margin-top:10px" class="muted">🎨 先跑完图片提示词阶段生成 IMG-* 条目再出图锚点</div>`;
        }
      }

      // 配音按钮：用剧本.md 第一句台词试听
      let voiceBtn = '';
      if (speechOn) {
        const scriptDoc = await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('剧本.md')}?ep=${META.episode}`).catch(() => null);
        const firstLine = (scriptDoc?.content || '').match(/- (?:台词|旁白)\s*[：:]\s*(.+)/);
        voiceBtn = `<div style="margin-top:10px"><b>🔊 一键配音</b>
          <div class="sub" style="margin:4px 0 6px">${firstLine ? `剧本首句：「${esc(firstLine[1].slice(0, 40))}」` : '从剧本.md 里抽台词一键转语音'}</div>
          <button class="btn btn-primary btn-sm" id="oneVoice">🔊 用首句台词试配一条</button></div>`;
      }

      // 漫剧 tab 专用提示（民宿 tab 不显示）
      // 漫剧 / 商品短剧 tab 专用提示
      let tabNote = '';
      if (curPage === 'manju') {
        tabNote = `<div style="margin-top:12px;padding:10px;border-left:3px solid rgba(79,241,193,.6);background:rgba(79,241,193,.06);border-radius:6px">
            <b>🎭 漫剧模式</b> · 7 阶段引擎：novel-analyze → develop → write → assets → storyboard → image-prompts → video-prompts<br>
            <span class="muted">一致性强校验已开启（每镜 REF/GROUP 连戏锁 + LOCK→IMG 跨文档 + MOTION-SHOT 数 = SHOT 数）</span>
          </div>`;
      } else if (curPage === 'product') {
        tabNote = `<div style="margin-top:12px;padding:10px;border-left:3px solid rgba(255,170,80,.7);background:rgba(255,170,80,.06);border-radius:6px">
            <b>🛒 商品短剧模式</b> · 8 阶段引擎：<b>product-analyze</b>（商品图+卖点→剧情brief）→ develop → write → assets → storyboard → image-prompts → video-prompts → 生产剪辑<br>
            <span class="muted">前置校验已开启（商品图 ≥1 张 + 卖点非空）。请在 输入/商品图/ 上传商品图，在 输入/卖点 写核心卖点</span>
          </div>`;
      }

      // ---- 视频面板（三 tab 共用） ----
      const tabKey = curPage === 'product' ? 'product' : curPage === 'manju' ? 'manju' : 'minsu';
      const shots = PROJ[tabKey]?.shots || PROJ.minsu.shots || [];
      // 队列：不依赖原型 .qitem 网格（那套是给固定缩略图写的，塞进 <video> 会塌），用行内样式自己排
      const qRows = shots.map(s => {
        const j = shotStatus[s.id];
        const videoFile = outs.find(o => o.name === s.id + '.mp4');
        const pvShot = (LAST_PREVIEW?.shots || []).find(i => i.shot === s.id);
        const done = !!pvShot?.has_output || !!videoFile || (!!j && (j.status === 'succeeded' || j.status === 'collected'));
        const failed = !done && !pvShot?.in_progress && !!j && j.status === 'failed';
        // 状态以后端段版本登记为准：已出片 v<n>/旧版待重生/新版待确认/生成中/待生产
        const statusText = pvShot?.status || (done ? '已出片' : failed ? '失败' : j ? '生产中' : '待生产');
        const badge = pvShot?.status_key === 'produced' ? 'background:rgba(47,191,113,.14);color:#5bd99a'
          : pvShot?.status_key === 'stale' ? 'background:rgba(245,165,36,.14);color:#f5a524'
          : pvShot?.status_key === 'awaiting' ? 'background:rgba(139,92,246,.16);color:#c4b5fd'
          : pvShot?.status_key === 'generating' ? 'background:rgba(59,130,246,.14);color:#93c5fd'
          : failed ? 'background:rgba(229,72,77,.14);color:#ff8a8d'
          : done ? 'background:rgba(47,191,113,.14);color:#5bd99a'
          : 'background:rgba(255,255,255,.06);color:#98a1ae';
        const pvPath = pvShot?.pending_path || pvShot?.selected_path || '';
        const thumbSrc = pvPath
          ? '/api/projects/' + encodeURIComponent(PID) + '/nodes/asset/file?path=' + encodeURIComponent(pvPath)
          : (videoFile?.url || '');
        const thumb = thumbSrc
          ? `<video controls preload="metadata" src="${thumbSrc}" style="width:176px;height:auto;border-radius:8px;background:#000;display:block"></video>`
          : `<div style="width:176px;height:99px;border-radius:8px;background:#0f1216;display:grid;place-items:center;color:#5d626c;font-size:11.5px">${statusText}</div>`;
        const verLine = pvShot?.selected_version
          ? `段 ${esc(pvShot.seg || '')} · 已选定 v${pvShot.selected_version}` +
            (pvShot.status_key === 'awaiting' && pvShot.pending_version ? ` · 新版 v${pvShot.pending_version} 待确认` : '')
          : (pvShot?.status_key === 'awaiting' && pvShot.pending_version ? `新版 v${pvShot.pending_version} 待确认` : '');
        return `<div style="display:flex;gap:14px;padding:11px 0;border-bottom:1px solid rgba(255,255,255,.06)">
          <div style="flex:0 0 176px">${thumb}</div>
          <div style="flex:1;min-width:0">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <b style="font-family:var(--mono);color:#8fb4ff">${esc(s.id)}</b>
              <span style="color:var(--txt)">${esc(s.title || '')}</span>
              <span style="color:var(--txt3)">${s.dur}s${s.size ? ' · ' + esc(s.size) : ''}</span>
              <span style="margin-left:auto;font-size:11.5px;padding:2px 8px;border-radius:999px;${badge}">${statusText}</span>
            </div>
            ${s.line ? `<div style="color:var(--txt2);margin-top:6px">「${esc(s.line)}」</div>` : ''}
            ${s.first ? `<div style="color:var(--txt3);font-size:11.5px;margin-top:5px">首帧 ${esc(s.first)}</div>` : ''}
            ${verLine ? `<div style="color:var(--txt3);font-size:11.5px;margin-top:3px">${verLine}</div>` : ''}
            ${j && j.cost ? `<div style="color:#ffd08a;font-size:11.5px;margin-top:4px">实扣 ¥${j.cost}</div>` : ''}
            <div style="margin-top:7px"><button class="btn btn-ghost btn-sm shotRegenBtn" data-shot="${esc(s.id)}" data-title="${esc(s.title || '')}"${pvShot?.in_progress ? ' disabled style="opacity:.55"' : ''} title="新版本不覆盖旧片，确认后选定，旧片保留">${pvShot?.in_progress ? statusText + '…' : done ? '重新生成本镜' : '生成本镜'}</button></div>
          </div>
        </div>`;
      }).join('');

      const episodeVideo = outs.find(o => o.kind === 'episode');
      const concatPreview = await api(`/api/projects/${encodeURIComponent(PID)}/edit/preview?ep=${META.episode}`).catch(() => null);
      const gate = !concatPreview ? '' : !concatPreview.ffmpeg_available ? 'ffmpeg 未找到'
        : concatPreview.missing.length ? `还差 ${concatPreview.missing.length} 镜：${concatPreview.missing.join('、')}`
        : '';
      const gateShort = !concatPreview || !concatPreview.missing || !concatPreview.missing.length ? gate
        : `还差 ${concatPreview.missing.length} 镜：${listSummaryText(concatPreview.missing, '镜')}`;
      const concatBtn = gate
        ? `<button class="btn btn-ghost btn-sm" disabled style="opacity:.5;cursor:not-allowed;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(gate)}">${esc(gateShort)}</button>`
        : `<button class="btn btn-primary btn-sm" id="realConcat">拼接成片</button>`;

      let batchHtml = '', costLine = '';
      try {
        // 字段名是 shots（后端 produce_preview 返回 {"shots": [...]}），逐镜带 estimated_cost
        const pv = pvFresh || LAST_PREVIEW;
        if (!pv) throw new Error('produce preview unavailable');
        const list = pv.shots || [];
        const shotCost = it => (it.estimated_cost != null ? it.estimated_cost : pv.price_per_second * (it.seconds || 0));
        // 待建口径以后端预览为准：未出片或分镜/提示词已更新的旧版都算待建
        const pending = list.filter(i => i.needs_build != null ? i.needs_build : !i.has_output);
        const inProgress = list.filter(i => i.in_progress);
        const stalePending = pending.filter(i => i.prompt_newer).length;
        const pendingCost = pending.reduce((s, i) => s + shotCost(i), 0);
        const allCost = list.reduce((s, i) => s + shotCost(i), 0);
        const blockedN = (pending.length ? pending : list).filter(i => !i.ready).length;
        // 主按钮始终在：未出片→生产未出片；全部已出片→重新生成全部（新版本不覆盖旧片）
        const batchBtn = !list.length ? ''
          : blockedN
            ? `<button class="btn btn-ghost btn-sm" disabled style="opacity:.5">有 ${blockedN} 镜缺参考图</button>`
            : pending.length
              ? (pv.suite === 'muse'
                ? `<button class="btn btn-primary btn-sm realBatchBtn" title="新版本不覆盖旧片，确认后选定，旧片保留">${stalePending ? `按新提示词重新生成 ${pending.length} 镜` : `建 Muse 任务 ${pending.length} 镜`} · ¥0（旁聊生成回写）</button>`
                : `<button class="btn btn-primary btn-sm realBatchBtn">${stalePending ? `按新提示词重新生成 ${pending.length} 镜` : `生产 ${pending.length} 镜`} ≈ ¥${pendingCost.toFixed(2)}（计费确认）</button>`)
              : inProgress.length
                ? `<button class="btn btn-ghost btn-sm" disabled style="opacity:.7" title="已在 Muse 队列生成/待确认，不重复建任务">⏳ ${inProgress.length} 镜生成中/待确认 · 队列回写后确认选定</button>`
                : (pv.suite === 'muse'
                ? `<button class="btn btn-primary btn-sm realBatchBtn" data-regen="1" title="新版本不覆盖旧片，确认后选定，旧片保留">重新生成全部 ${list.length} 镜 · 建 Muse 任务 ¥0</button>`
                : `<button class="btn btn-primary btn-sm realBatchBtn" data-regen="1" title="新版本不覆盖旧片">重新生成全部 ${list.length} 镜 ≈ ¥${allCost.toFixed(2)}（计费确认）</button>`);
        batchHtml = batchBtn;
        // 费用行：单价 / 整集 / 待生产金额全部来自后端，页面不再自己硬算
        const blocked = pending.filter(i => !i.ready).length;
        costLine = pv.suite === 'muse'
          ? `<div class="sub" style="margin-top:6px">🟣 Muse 半自动 · ¥0 · 共 ${pv.shot_count} 镜 / ${pv.total_seconds}s，建任务后到旁聊让 Muse 生成回写${inProgress.length ? ` · ⏳ ${inProgress.length} 镜生成中/待确认` : ''}</div>`
          : `<div class="sub" style="margin-top:6px">💰 单价 <b>${pv.price_per_second}</b> 元/秒 · ` +
          `${esc(pv.model || '模型未配置')} @ ${esc(pv.resolution || '—')} · ` +
          `整集 ${pv.shot_count} 镜 / ${pv.total_seconds}s ≈ <b>¥${pv.estimated_cost}</b> · ` +
          `待生产 ${pending.length} 镜 ≈ <b>¥${pendingCost.toFixed(2)}</b>` +
          (blocked ? ` · <span style="color:#f5a524">${blocked} 镜缺参考图</span>` : '') + `</div>`;
      } catch (e) {}

      if (LAST_PREVIEW && LAST_PREVIEW.stale_stages && LAST_PREVIEW.stale_stages.length) {
        costLine += `<div class="sub" style="margin-top:6px;color:#f5a524">⚠ 下游已过期需重生：${LAST_PREVIEW.stale_stages.map(s => esc(s.stage_label) + '（上游「' + esc(s.upstream_label) + '」已变更）').join('、')}。先按顺序重生下游再生产，避免用旧分镜/提示词出片</div>`;
      }
      if (LAST_PREVIEW && LAST_PREVIEW.prompt_newer_count) {
        costLine += `<div class="sub" style="margin-top:6px;color:#f5a524">⚠ 视频提示词已更新（比已出片新 ${LAST_PREVIEW.prompt_newer_count} 镜），已出片仍是旧提示词版本，点主按钮「按新提示词重新生成」或单镜「重新生成本镜」出新版（不覆盖旧片）</div>`;
      }
      const episodePlayer = episodeVideo
        ? `<div style="margin-top:14px;padding:12px;border:1px solid rgba(79,241,193,.25);border-radius:10px;background:rgba(79,241,193,.06)">
          <div class="row" style="justify-content:space-between"><b>🎬 ${META.episode} 成片</b><span class="muted">${(episodeVideo.size/1024/1024).toFixed(1)} MB</span></div>
          <video controls src="${episodeVideo.url}" style="width:100%;max-width:420px;border-radius:8px;margin-top:8px"></video></div>` : '';

      const tabTitle = curPage === 'product' ? ' · 商品短剧' : curPage === 'manju' ? ' · 漫剧' : '';
      prodRoot.innerHTML = `<h2>🎬 生产剪辑${tabTitle}</h2>
        ${tabNote}
        <div class="sub">后端真实产物 · 共 ${shots.length} 镜 · 已出片 ${Math.min(shots.length, LAST_PREVIEW?.produced_count ?? (LAST_PREVIEW?.shots || []).filter(i => i.has_output).length)} 镜</div>
        ${costLine}
        <div class="btn-row" style="margin-top:10px">${batchHtml}</div>
        <div style="margin-top:10px">${qRows || '<div class="muted">分镜为空</div>'}</div>
        <div class="btn-row" style="margin-top:14px">${batchHtml} ${concatBtn} <button class="btn btn-ghost btn-sm" onclick="renderProducePanel()">🔄 刷新</button></div>
        ${episodePlayer}
        ${imageBtns}
        ${voiceBtn}`;

      const cb = prodRoot.querySelector('#realConcat');
      if (cb) cb.onclick = () => concatEpisode(cb);
      prodRoot.querySelectorAll('.realBatchBtn').forEach(bb => {
        bb.onclick = () => batchProduce(bb);
      });
      prodRoot.querySelectorAll('.shotRegenBtn').forEach(bb => {
        bb.onclick = () => batchProduce(bb, bb.dataset.shot);
      });

      // 右侧栏：生产参数全部取后端预览，不再留空白 aside
      const side = page.querySelector('#prodSide');
      if (side) {
        const pv = LAST_PREVIEW;
        side.innerHTML = pv ? `<div class="panel-box" style="margin-bottom:12px"><h3 style="font-size:13px">生产参数</h3>
          <div class="kv"><span class="k">模型</span><span class="v">${esc(pv.model || '未配置')}</span></div>
          <div class="kv"><span class="k">分辨率</span><span class="v">${esc(pv.resolution || '—')}</span></div>
          <div class="kv"><span class="k">单价</span><span class="v">${pv.price_per_second} 元/秒</span></div>
          <div class="kv"><span class="k">整集预估</span><span class="v" style="color:#ffd08a">¥${pv.estimated_cost}</span></div>
          <div class="kv"><span class="k">就绪</span><span class="v">${pv.ready ? '全部可生产' : '有镜头缺参考图'}</span></div>
          <div class="hint" style="margin-top:8px">${esc(pv.price_note || '')}</div></div>` : '';
      }

      // 图片锚点按钮绑定
      prodRoot.querySelectorAll('.imgAnchorBtn').forEach(btn => {
        btn.onclick = () => runImageAnchor(btn.dataset.label, btn.dataset.title);
      });
      prodRoot.querySelectorAll('.anchorRegenBtn').forEach(btn => {
        btn.onclick = () => runImageAnchor(btn.dataset.label, btn.dataset.title, true);
      });
      const ab = prodRoot.querySelector('#anchorAll');
      if (ab) ab.onclick = () => runImageAnchor(null, '全部锚点');
      const vb = prodRoot.querySelector('#oneVoice');
      if (vb) vb.onclick = () => runVoiceSample(vb);
    } catch (e) { }
  }

  /** 锚点出图按套件分流：Muse 建队列任务（巡检回写）；原配置计费确认后出图登记。
   * label=null 一键全部未登记；regen=true 单张重新生成新版本（旧图保留可回退）。 */
  async function runImageAnchor(label, title, regen) {
    const btn = regen ? document.querySelector(`.anchorRegenBtn[data-label="${CSS.escape(label)}"]`)
      : label ? document.querySelector(`.imgAnchorBtn[data-label="${CSS.escape(label)}"]`)
                      : document.querySelector('#anchorAll');
    const btnText = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = '处理中…'; }
    try {
      const anch = LAST_ANCHORS || await api(`/api/projects/${encodeURIComponent(PID)}/produce/anchors?ep=${META.episode}`);
      const covAnchor = label && !regen ? (anch.anchors || []).find(x => x.label === label && x.covered) : null;
      if (covAnchor) {
        notify(`ℹ️ ${label} ${covAnchor.covered_reason || '已有实景图·无需出图'}：视频生成直接挂载原图${covAnchor.covered_ref ? ' ' + covAnchor.covered_ref : ''}，不 AI 重画`);
        if (btn) { btn.disabled = false; btn.textContent = btnText; }
        return;
      }
      let prompt = '', note = '';
      if (regen) {
        const a = (anch.anchors || []).find(x => x.label === label) || {};
        const v = await appForm({ icon: '🎨', title: '重新生成锚点图', okText: '重新生成',
          sub: label + '《' + (title || a.title || '') + '》· 当前 v' + (a.asset_version || 1) +
            ' · 新版不覆盖旧图，旧图保留可回退' + (anch.suite === 'muse' ? ' · Muse 建任务 ¥0' : ' · 原配置计费'),
          fields: [
            { key: 'prompt', label: '提示词（可编辑）', type: 'textarea', value: a.prompt || '',
              placeholder: '锚点原提示词，可直接修改' },
            { key: 'note', label: '修改意见（可选）', placeholder: '如：人物再成熟一点、去掉耳钉' }],
          validate: v => v.prompt ? '' : '提示词不能为空' });
        if (!v) { if (btn) { btn.disabled = false; btn.textContent = btnText; } return; }
        prompt = v.prompt; note = v.note;
      }
      let confirm = false;
      if (anch.suite !== 'muse') {
        confirm = await appConfirm({
          icon: '🎨', title: '原配置套锚点出图',
          sub: '按张计费 · ' + (anch.aspect || ''),
          message: '将调 ' + ({ volcengine: '火山 Seedream-5.0-flash（¥0.12/张）', siliconflow: '硅基流动', minimax: 'MiniMax Image' }[anch.image_provider] || anch.image_provider || '图片供应商') + ' 生成' + (regen ? '锚点 ' + label + ' 的新版本（旧图保留可回退）' : label ? '锚点 ' + label : '全部未登记锚点') + '并登记参考图。',
          okText: '确认出图'
        });
        if (!confirm) { if (btn) { btn.disabled = false; btn.textContent = btnText; } return; }
      }
      const job = await api(`/api/projects/${encodeURIComponent(PID)}/produce/anchors?ep=${META.episode}`, {
        method: 'POST', body: JSON.stringify({ labels: label ? [label] : null, confirm,
          regenerate: !!regen, prompt: prompt || null, note: note || null })
      });
      if (anch.suite === 'muse') {
        const c = (job.created || []).length, sk = (job.skipped || []).length;
        notify(c ? (regen ? `✅ 已建重新生成任务（目标 v${(job.created[0] || {}).version || ''}），巡检回写后到 Muse 队列预览确认登记，旧图保留可回退`
                          : `✅ 已建 Muse 出图任务 ${c} 个（${anch.aspect || ''}），巡检自动生成回写，确认后登记参考图`)
                 : `ℹ️ 无新建任务：${(job.skipped || []).map(x => x.label + ' ' + x.reason).join('；') || sk + ' 个锚点已登记或任务进行中'}`);
        if ((job.failures || []).length) notify('❌ 建任务失败：' + job.failures.map(f => f.label + ' ' + f.error).join('；'));
        renderProducePanel();
        return;
      }
      notify(`已提交锚点出图（${anch.aspect || ''} · ${anch.image_provider || ''}）`);
      let j = { status: 'running' };
      const t0 = Date.now();
      while (j.status === 'running' && Date.now() - t0 < 600000) {
        await sleep(2000);
        j = await api('/api/jobs/' + job.jid);
      }
      if (j.status === 'succeeded' || j.status === 'collected') {
        notify('✅ 锚点出图完成并已登记参考图' + (j.error ? '（部分失败：' + j.error + '）' : ''));
      } else {
        notify('❌ 出图失败：' + (j.error || j.detail || ('任务状态 ' + (j.status || '未知'))));
      }
    } catch (e) { notify('❌ 出图失败：' + (e.message || e)); }
    if (btn) { btn.disabled = false; btn.textContent = btnText; }
    renderProducePanel();
  }

  /** 一键配音：用剧本.md 第一句台词 → POST /produce/voice → 轮询 → 刷新 */
  async function runVoiceSample(btn) {
    btn.disabled = true; btn.textContent = '配音中…';
    try {
      const doc = await api(`/api/projects/${encodeURIComponent(PID)}/docs/${encodeURIComponent('剧本.md')}?ep=${META.episode}`).catch(() => null);
      const firstLine = (doc?.content || '').match(/- (?:台词|旁白)\s*[：:]\s*(.+)/);
      const text = (firstLine?.[1] || '这是一段测试语音。').slice(0, 60);
      const job = await api(`/api/projects/${encodeURIComponent(PID)}/produce/voice?ep=${META.episode}`, {
        method: 'POST', body: JSON.stringify({ text, voice_id: 'male-qn-qingse', confirm: true })
      });
      notify(`已提交配音（${text.length} 字 · speech-2.8-hd）`);
      let j = { status: 'running' };
      while (j.status === 'running') {
        await sleep(1500);
        j = await api('/api/jobs/' + job.jid);
      }
      if (j.status === 'succeeded') {
        notify(`✅ 配音完成 · ${j.seconds}s → ${j.output_path?.split(/[\\\\/]/).pop()}`);
      } else {
        notify('❌ 配音失败：' + (j.error || j.detail || ('任务状态 ' + (j.status || '未知'))));
      }
    } catch (e) { notify('配音提交失败：' + e.message); }
    btn.disabled = false; btn.textContent = '🔊 用首句台词试配一条';
    renderProducePanel();
  }

  /** 拼接成片：后台线程 + 轮询 + 刷新面板。免费（ffmpeg 本地跑）。 */
  async function concatEpisode(btn) {
    btn.disabled = true; btn.textContent = '拼接中…';
    try {
      const job = await api(`/api/projects/${encodeURIComponent(PID)}/edit/run?ep=${META.episode}`,
        { method: 'POST' });
      let j = job, t0 = Date.now();
      while (j.status === 'running') {
        btn.textContent = `拼接中 ${Math.round((Date.now() - t0) / 1000)}s`;
        await sleep(1500);
        j = await api('/api/jobs/' + job.id);
      }
      if (j.status === 'done' && j.ok) {
        notify(`成片已生成 · ${j.edit.seconds}s · ${(j.edit.size / 1024 / 1024).toFixed(1)} MB`);
      } else {
        notify('拼接失败：' + (j.error || '未知错误'));
      }
    } catch (e) { notify('提交失败：' + e.message); }
    renderProducePanel();
  }

  /** 批量生产：confirm gate → POST run-batch → 轮询 done/total → 刷新面板。 */
  async function batchProduce(btn, shot) {
    const origText = btn.textContent;
    const regen = btn.dataset.regen === '1';
    // 重新生成先填修改意见（可选）：确认才建任务，取消不建；同图片重新生成对话框口径。
    // 单镜意见只作用本镜；批量/全部重生填一条统一意见应用于全部待建镜头。
    const pvShot = shot ? (LAST_PREVIEW?.shots || []).find(i => i.shot === shot) : null;
    const v = await appForm({
      icon: '🎬',
      title: shot ? (pvShot?.has_output ? '重新生成本镜' : '生成本镜')
                  : (regen ? '重新生成全部' : '批量生成'),
      sub: shot
        ? shot + '《' + (btn.dataset.title || pvShot?.title || '') + '》· 新版不覆盖旧片，确认后选定，旧片保留'
        : '统一修改意见应用于全部待建镜头 · 新版不覆盖旧片，确认后选定，旧片保留',
      okText: shot && pvShot?.has_output ? '重新生成' : '开始生成',
      fields: [{ key: 'note', label: '修改意见（可选）', type: 'textarea',
        placeholder: '如：不要有人物 / 镜头再慢一点 / 招牌文字保持清晰\n留空 = 按原提示词重新生成',
        hint: '意见会作为最高优先级硬约束写进生成任务（prompt 顶部逐条列出），Muse 队列卡上可核对' }],
    });
    if (!v) return;
    const instruction = (v.note || '').trim();
    if (!(LAST_PREVIEW && LAST_PREVIEW.suite === 'muse')) {
      const confirmed = await confirmGate(btn.textContent, shot ? '单镜' : '批量');
      if (!confirmed) return;
    }
    btn.disabled = true; btn.textContent = '提交中…';
    try {
      const job = shot
        ? await api(`/api/projects/${encodeURIComponent(PID)}/produce/run?ep=${META.episode}`,
            { method: 'POST', body: JSON.stringify({ shot, confirm: true, instruction }) })
        : await api(
            `/api/projects/${encodeURIComponent(PID)}/produce/run-batch?ep=${META.episode}&confirm=true&only_missing=${regen ? 'false' : 'true'}`,
            { method: 'POST', body: JSON.stringify({ instruction }) });
      if (job.suite === 'muse') {
        const sk = job.skipped || [];
        const reasons = [...new Set(sk.map(x => x.reason || '跳过'))]
          .map(r => `${r} ${sk.filter(x => (x.reason || '跳过') === r).length} 段`).join('、');
        notify(job.total
          ? `✅ 已建 ${job.total} 个 Muse 任务（¥0，新版本不覆盖旧片）${instruction ? `，已带修改意见「${instruction.slice(0, 40)}」` : ''}${sk.length ? `，跳过 ${sk.length} 段：${reasons}` : ''}，巡检自动生成回写后到队列确认选定`
          : `⚠️ 未新建任务：跳过 ${sk.length} 段${reasons ? '（' + reasons + '）' : ''}，没有可建的镜头`);
        btn.disabled = false; btn.textContent = origText;
        syncTopbarCost();
        renderProducePanel();
        return;
      }
      notify(`已提交生产：${shot || (job.total + ' 镜')} ≈ ¥${job.total_cost ?? ''}`);
      let j = job;
      while (j.status === 'running') {
        btn.textContent = `生产中 ${j.done}/${j.total}`;
        await sleep(3000);
        j = await api('/api/jobs/' + job.id);
      }
      notify(`批量生产完成：${j.status === 'done' ? `${j.done}/${j.total} 镜` : '异常：' + (j.error || j.detail || ('任务状态 ' + (j.status || '未知')))}`);
    } catch (e) { notify('批量提交失败：' + e.message); }
    btn.disabled = false; btn.textContent = origText;
    syncTopbarCost();
    renderProducePanel();
  }

  /** 确认闸门：真实扣费前的最后一道人工确认（应用内弹窗，非浏览器原生）。 */
  function confirmGate(label, kind) {
    return appConfirm({
      icon: '💸',
      title: (kind === '批量' ? '批量' : '') + '生产确认',
      sub: '真实扣费 · 从 MiniMax 账户余额扣除',
      rows: [{ label: '即将生成', value: label }],
      note: '提交后会立刻开始计费，中途取消不退。成片可在第 7 步队列里查看与取回。',
      okText: '确认生产',
      danger: true
    });
  }

  /** 成本看板 tab：工作台底部悬浮，默认折叠。拉 /api/costs 聚合渲染。 */
  async function renderCostBoard() {
    const page = document.getElementById('page-minsu');
    if (!page) return;
    let board = document.getElementById('costBoard');
    if (!board) {
      board = document.createElement('div');
      board.id = 'costBoard';
      board.style.cssText = 'margin-top:18px;border-top:1px solid rgba(79,241,193,.2);padding-top:10px';
      page.appendChild(board);
      // 折叠头
      board.innerHTML = `<div class="row" style="justify-content:space-between;cursor:pointer" id="costToggle">
        <b>💰 成本看板</b><span class="muted">点击展开/收起</span></div>
        <div id="costBody" style="display:none;margin-top:8px"></div>`;
      board.querySelector('#costToggle').onclick = () => {
        const body = board.querySelector('#costBody');
        body.style.display = body.style.display === 'none' ? 'block' : 'none';
        if (body.style.display === 'block') _renderCostData(body);
      };
    }
  }
  async function _renderCostData(body) {
    let all = null, mine = null;
    try {
      all = await api('/api/costs');
      mine = await api('/api/costs?pid=' + encodeURIComponent(PID));
    } catch (e) { body.innerHTML = `<div class="muted">加载失败：${e.message}</div>`; return; }
    body.innerHTML = `
      <div style="max-width:560px;font-size:13px">
        <b>${esc((mine.scope && mine.scope.label) || '本项目成本')}</b>
        <div style="margin:6px 0 14px">${_costRows(mine)}</div>
        <b>${esc((all.scope && all.scope.label) || '全部项目成本合计')}</b>
        <div style="margin-top:6px">${_costRows(all)}</div>
      </div>
      <div class="sub" style="margin-top:6px">按项目累计（不滚动）；pending 不计入总价，文本按 token 估算</div>`;
  }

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
      el.innerHTML = `<span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M6 2h12l1 4H5z"/><path d="M5 6l1.2 14.4a2 2 0 0 0 2 1.6h7.6a2 2 0 0 0 2-1.6L19 6"/><path d="M9 10.5l1.8 1.8 3.2-3.2"/></svg></span><span class="lbl">商品短剧工作室</span><span class="badge new">New</span>`;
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
        // /short 路由守卫：只允许商品短剧项目列表与五步工作室，其余入口一律回项目列表
        if (VIDEO_MODE) { videoLanding(); return; }
        if (SHORT_MODE && id !== 'projects' && id !== 'product') id = 'projects';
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
          } else if (urlPidOk) {
            // URL 里的项目确实属于本工作室（从项目列表入口 / 带 studio 参数进来）→ 直接进
            state.projects[id] = urlPid;
          } else if (rememberedOk && rememberedPid) {
            // 本工作室上次用的项目仍属于本工作室 — 直接用，不弹选择器
            PID = rememberedPid; window.__REAL__ = { pid: null };
            const qs = new URLSearchParams(location.search); qs.set('pid', rememberedPid); qs.set('studio', id);
            history.replaceState(null, '', location.pathname + '?' + qs.toString());
            reload().then(() => showPage(id, { _skipPick: true }));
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
          if (_pdDocEdit && _pdDocEdit.dirty) {
            const ok = await appConfirm({ icon: '✏️', title: '有未保存改动',
              message: _pdDocEdit.doc + ' 正在编辑且未保存，切换步骤会丢弃这些改动。确定离开吗？',
              okText: '放弃改动离开', cancelText: '留在本步保存', danger: true });
            if (!ok) return;
            _pdDocEdit = null;
          }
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


  // 暴露给原型的 onclick（拼接/批量按钮动态注入，onclick 字符串引用 window.*）
  bindAccountAvatar();   // 页面加载即绑头像，不依赖选项目/登录态
  initCreateVideo();     // 创作页控件页面加载即绑，不依赖选项目/模型接口成功
  window.concatEpisode = concatEpisode;
  window.batchProduce = batchProduce;
  window.renderProducePanel = renderProducePanel;
  if (VIDEO_MODE) videoLanding();
  else if (SHORT_MODE) shortLanding();
})();