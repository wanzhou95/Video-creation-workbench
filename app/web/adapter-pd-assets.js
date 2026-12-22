/* pd-assets：④设定图卡片/双框/差异化/素材库前端（架构拆分3e自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；pickFiles/reload仍在adapter-init.js残余IIFE，由残余导出window供本段裸名调用。*/
/* ④接口参数化（商品/漫剧共用组件）：opts={base:'/manju/assets',
   qs:'episode=1'} 时走漫剧共享④接口；不传默认商品短剧接口，
   商品行为零变化。 */
const pdAssetEndpoint = (opts, suffix, ep) =>
  '/api/projects/' + encodeURIComponent(PID) +
  ((opts && opts.base) || '/product-drama/assets') + suffix + '?' +
  ((opts && opts.qs) || ('ep=' + encodeURIComponent(ep)));
const confirmUploadName = async (picked, expected, exists) => !exists ||
  await appConfirm({ icon: '⬆️', title: '覆盖已有设定图', okText: '覆盖上传',
    cancelText: '取消',
    message: '「' + expected + '」已有图片，上传「' + picked +
      '」会按资产名覆盖它（旧图自动备份到历史/，可找回）。继续？' });
/* 上传一张设定图到既有接口（旧图备份历史、登记同源）；失败抛后端原文 */
const pdAssetUpload = async (picked, kind, name, fileId, ep, opts) => {
  const qs = new URLSearchParams({ kind, name, file_id: fileId, ep });
  const fd = new FormData(); fd.append('file', picked);
  const res = await fetch(pdAssetEndpoint(opts, '/upload', ep) +
    '&' + qs, { method: 'POST', body: fd });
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
const pdAssetUploadBatch = async (files, assets, ep, opts) => {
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
    try { await pdAssetUpload(f, a.kind, a.name, a.file, ep, opts); done.push(a.file); }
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
const bindPdLibraryPick = (scope, ep, reload, opts) => {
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
          const r = await api(pdAssetEndpoint(opts, '/from-library', ep),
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
const bindPdAssetSkip = (scope, ep, refresh, opts) => {
  if (!scope) return;
  scope.querySelectorAll('[data-pd-asset-skip]').forEach(btn => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = '1';
    btn.onclick = async () => {
      const [file, skip] = btn.dataset.pdAssetSkip.split('|');
      btn.disabled = true;
      try {
        const r = await api(pdAssetEndpoint(opts, '/skip', ep),
          { method: 'PUT', body: JSON.stringify({ file, skip: skip === '1' }) });
        notify(r.note || file);
        if (refresh) await refresh();
      } catch (e) { notify('操作失败：' + e.message); btn.disabled = false; }
    };
  });
};
const bindPdAssetDelete = (scope, ep, refresh, opts) => {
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
        const r = await api(pdAssetEndpoint(opts, '/delete', ep),
          { method: 'POST', body: JSON.stringify({ file }) });
        notify(r.note || '已删除图片（移入备份）');
        if (refresh) await refresh();
      } catch (e) { notify('删除失败：' + e.message); btn.disabled = false; }
    };
  });
};
const bindPdRedownload = (scope, ep, refresh, opts) => {
  if (!scope) return;
  scope.querySelectorAll('[data-pd-asset-redownload]').forEach(btn => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = '1';
    btn.onclick = async () => {
      const [file, kind, name] = btn.dataset.pdAssetRedownload.split('|');
      btn.disabled = true; btn.textContent = '重新下载中…';
      try {
        const r = await api(pdAssetEndpoint(opts, '/redownload', ep),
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
const bindAssetCancel = (scope, ep, refresh, fetchFresh, opts) => {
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
        const r = await api(pdAssetEndpoint(opts, '/generate/cancel', ep),
          { method: 'POST', body: JSON.stringify({ job_id: btn.dataset.assetCancel }) });
        notify(r.note || '已取消批量生成');
        if (fetchFresh) await refreshAssetCards(ep, fetchFresh, refresh, opts);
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
const updateAssetCards = (fresh, ep, fetchFresh, opts) => {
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
            if (fetchFresh) await refreshAssetCards(ep, fetchFresh, null, opts);
          }, opts);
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
    if (ep) bindAssetCancel(document, ep, null, fetchFresh, opts);
  } else if (panel) {
    panel.remove();
  }
};
const refreshAssetCards = async (ep, fetchFresh, fallback, opts) => {
  try {
    const fresh = await fetchFresh();
    updateAssetCards(fresh, ep, fetchFresh, opts);
    assetPollIfRunning(fresh, fallback, fetchFresh, ep, opts);
    return fresh;
  } catch (e) {
    if (fallback) await fallback();
    return null;
  }
};
const assetPollIfRunning = (data, refresh, fetchFresh, ep, opts) => {
  if (_assetPollTimer) { clearTimeout(_assetPollTimer); _assetPollTimer = null; }
  const active = (data.assets || []).some(assetJobActive) ||
    (data.batch_job && ['queued', 'running'].includes(data.batch_job.status));
  if (!active) return;
  _assetPollTimer = setTimeout(async () => {
    let fresh;
    try { fresh = await fetchFresh(); }
    catch (e) { assetPollIfRunning(data, refresh, fetchFresh, ep, opts); return; }
    updateAssetCards(fresh, ep, fetchFresh, opts);
    assetPollIfRunning(fresh, refresh, fetchFresh, ep, opts);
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
const pdChannelCostText = (c, count, opts) => c.provider === 'muse'
  ? 'Muse 队列 · ¥0（建 ' + count + ' 个任务，巡检生成回写后确认登记）'
  : c.label + ' · 同步生成 · 预计 ¥' + ((c.price || 0) * count).toFixed(2) +
    '（¥' + (c.price ?? 0) + '/张 × ' + count + ' 张' +
    ((opts && opts.noProduct) ? '）' : '，产品图复制原图不计费）');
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
const bindPdUnreferenced = (box, d, ep, reloadFn, opts) => {
  if (!box) return;
  const list = (d && d.unreferenced) || [];
  const cleanup = async (body, label) => {
    const r = await api(pdAssetEndpoint(opts, '/cleanup-unreferenced', ep),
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
const charTableBanner = (d, opts) => {
  const manju = !!(opts && opts.manju);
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
    (manju
      ? '<button class="btn btn-ghost btn-sm" data-manju-char-table="1">' +
        '查看 / 编辑共享人物表（在②）</button>'
      : '<button class="btn btn-ghost btn-sm" data-char-table-open="1">' +
        (ct.found ? '查看 / 编辑人物表' : '新建人物表') + '</button>' +
        (needGen
          ? '<button class="btn btn-primary btn-sm" data-char-table-gen="1">补生成人物表</button>' : '')) +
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
      (manju
        ? '。共享人物表在②查看/编辑（跨集复用），补齐后已生成的人物图' +
          '可能标过期需重新生成（费用另计，不自动重生）</div>'
        : '。点上方「补生成人物表」只补年龄+造型（保留已有身份/性格，' +
          '生成独立人物表.md 不覆盖剧本），或「查看 / 编辑人物表」手动补；' +
          '补齐后已生成的人物图可能标过期需重新生成（费用另计，不自动重生）</div>')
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
  const pidAtOpen = PID;  // 弹窗打开即绑定项目：切换项目后绝不把本表保存到新项目
  let view;
  try {
    view = await api('/api/projects/' + encodeURIComponent(pidAtOpen) +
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
        if (PID !== pidAtOpen) return err('项目已切换，人物表未保存到新项目；请回原项目重新打开再编辑');
        b.disabled = true; b.textContent = '保存中…';
        try {
          const r = await api('/api/projects/' + encodeURIComponent(pidAtOpen) +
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
  const pidAtBind = PID;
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
        if (PID !== pidAtBind) return notify('项目已切换，人物表补生成已取消，未对新项目操作');
      const base = '/api/projects/' + encodeURIComponent(pidAtBind) +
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
const bindCharPrompts = (root, ep, onDone, d, opts) => {
  const cpBase = () => (opts && opts.charPromptsBase)
    ? '/api/projects/' + encodeURIComponent(PID) + opts.charPromptsBase +
      '?' + (opts.qs || '')
    : '/api/projects/' + encodeURIComponent(PID) +
      '/product-drama/character-prompts?ep=' + encodeURIComponent(ep);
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
          const base = cpBase().replace('?', '/generate?');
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
        const base = cpBase().replace('?', '/generate?');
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
        const cur = await api(cpBase());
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
        await api(cpBase(),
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
const bindAssetPromptCards = (root, ep, onDone, opts) => {
  if (!root) return;
  const pidAtBind = PID;  // 双框绑定打开时项目：切换后绝不把差异框保存到新项目
  const base = '/api/projects/' + encodeURIComponent(pidAtBind) +
    ((opts && opts.base) || '/product-drama/assets') + '/prompt-manual';
  const qs = '?' + ((opts && opts.qs) || ('ep=' + encodeURIComponent(ep)));
  root.querySelectorAll('[data-pd-asset-prompt-restore]').forEach(btn => {
    if (btn.dataset.pdPromptBound) return;
    btn.dataset.pdPromptBound = '1';
    btn.onclick = async () => {
      const file = btn.dataset.pdAssetPromptRestore;
      if (PID !== pidAtBind) return notify('项目已切换，恢复汇总已取消，未对新项目操作');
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
        const d = await api('/api/projects/' + encodeURIComponent(pidAtBind) +
          ((opts && opts.base) || '/product-drama/assets') + qs);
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
        if (PID !== pidAtBind) return notify('项目已切换，差异框未保存到新项目；请回原项目重新打开再编辑');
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
  const refEps = (a.reference_episodes || []).map(r =>
    (r.ep_id || ('EP' + r.episode)) + ' ' + r.segment_count + '段');
  const refLine = refEps.length
    ? '引用：' + refEps.join(' · ') +
      (a.shared_across_episodes ? '（跨集共享）' : '') : '';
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
    (a.stale_reasons && a.stale_reasons.length && !a.style_stale &&
     !a.character_table_stale && !a.reference_stale)
      ? ['⚠已过期', '⚠ ' + a.stale_reasons.join('；')] : null,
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
    (refLine ? truncLine(refLine, ';color:#8ab4ff') : '') +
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
/* ④设定图页共享渲染（商品工作室/漫剧共享④同源）：卡片网格/双框
   确认框（通道只在确认框选 Seedream/Muse、张数总价明示）/批量/
   上传/素材库/进度轮询全共用；漫剧差异走 opts（apiOpts 接口、
   scene、header/footer/empty、共享标注），不复制整页逻辑。 */
const paintPdAssetsBox = (box, d, opts) => {
  opts = opts || {};
  const ep = opts.ep || 'EP001';
  const reload = opts.reload;
  const fetchFresh = opts.fetchFresh;
  const apiOpts = opts.apiOpts;
  const manju = opts.studio === 'manju';
  const scene = opts.scene || 'studio';
  const costOpts = manju ? { noProduct: true } : null;
  const channelHint = manju
    ? '漫剧④只保留 Seedream / Muse；火山欠费时可换 Muse ¥0，选择会记住'
    : '工作室只保留 Seedream / Muse；火山欠费时可换 Muse ¥0，选择会记住';
  const kindLabel = { character: '人物', scene: '场景首帧', prop: '道具', product: '产品图（原图）', product_use: '产品使用图' };
  if (!d.assets.length) {
    if (opts.emptyHtml != null) {
      box.innerHTML = (opts.headerHtml || '') + opts.emptyHtml +
        pdUnreferencedHtml(d) + (opts.footerHtml || '');
      const go3e = box.querySelector('#pdGoStep3');
      if (go3e) go3e.onclick = () => (opts.onGoStep3 || (() => jump('product', 3)))();
      bindPdMaterialsBrowser(box, reload);
      bindPdUnreferenced(box, d, ep, reload, apiOpts);
      if (opts.onPaint) opts.onPaint(box, d);
      return;
    }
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
    if (go3) go3.onclick = () => (opts.onGoStep3 || (() => jump('product', 3)))();
    bindPdMaterialsBrowser(box, reload);
    bindPdUnreferenced(box, d, ep, reload, apiOpts);
    return;
  }
  box.innerHTML = (opts.headerHtml || '') +
    (!d.segment_count
      ? '<div class="hint">还没有③段提示词，下方是节点工作台独立生成的设定图；段提示词生成后这里会按素材清单补齐缺图。</div>'
      : '') +
    charTableBanner(d, opts.charTableOpts) +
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
    (opts.downloadZip === false ? '' : pdAssetsDownloadZipBtn(d, ep) + ' ') +
    pdMaterialsBrowserBtn() + '</div>' +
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
    pdUnreferencedHtml(d) + (opts.footerHtml || '');
  bindPdRedownload(box, ep, reload, apiOpts); bindPdAssetSkip(box, ep, reload, apiOpts); bindPdAssetDelete(box, ep, reload, apiOpts);
  bindPdLibraryPick(box, ep, reload, apiOpts);
  bindPdMaterialsBrowser(box, reload);
  if (!manju) bindCharTableGen(box, ep, reload);
  bindCharPrompts(box, ep, async () => { await refreshAssetCards(ep, fetchFresh, null, apiOpts); }, d, opts.charPromptsOpts);
  bindAssetPromptCards(box, ep, reload, apiOpts);
  bindPdUnreferenced(box, d, ep, reload, apiOpts);
  if (opts.onPaint) opts.onPaint(box, d);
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
      const subOf = c => `${name}（${file}）· ${pdChannelCostText(c, 1, costOpts)}` +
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
            hint: channelHint },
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
      const r = await api(pdAssetEndpoint(apiOpts, '/custom', ep),
        { method: 'POST', body: JSON.stringify({ kind, name, file_id: file,
            prompt_variable: variable,
            instruction: (v.instruction || '').trim(),
            confirm: chan.provider !== 'muse', scene: scene,
            allow_incomplete: allowIncomplete, ...pdChannelBody(chan) }) });
      notify(r.suite === 'muse'
        ? '已提交 Muse 设定图生成，卡片显示排队/等待回写，巡检回写后回④确认登记'
        : '已提交生成 ' + r.file + '（' + (r.model_label || '') + '），卡片显示生成中与已用时，不要重复点');
      await refreshAssetCards(ep, fetchFresh, reload, apiOpts);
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
      await pdAssetUpload(inp.files[0], kind, name, file, ep, apiOpts);
      notify('已上传 ' + file + '（旧图备份历史，节点工作台④同源可见）');
      await reload();
    } catch (e) { notify('上传失败：' + e.message); inp.value = ''; }
  });
  const batchInp = box.querySelector('#pdBatchUpload');
  if (batchInp) batchInp.onchange = async () => {
    if (!batchInp.files.length) return;
    notify('批量上传中（自动对应）…');
    const r = await pdAssetUploadBatch([...batchInp.files], d.assets, ep, apiOpts);
    notify(pdBatchResultText(r));
    await reload();
  };
  box.querySelectorAll('.pdGenAssetsBtn').forEach(genBtn => genBtn.onclick = async () => {
    // 生成时校验前置：缺商品图先去①上传（产品图用原图不 AI 重画），
    // 不先建一批其他设定图任务再报错
    const needProduct = !manju && d.missing.some(a => a.kind === 'product');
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
      pdChannelCostText(c, billable.length, costOpts) + (c.note ? ' · ' + c.note : '') +
      (opts.batchScopeNote ? ' · ' + opts.batchScopeNote : '') +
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
        hint: channelHint },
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
      const r = await api(pdAssetEndpoint(apiOpts, '/generate', ep),
        { method: 'POST', body: JSON.stringify({ confirm: chan.provider !== 'muse',
            scene: scene,
            prompt_variable_overrides: promptVariableOverrides,
            ...pdChannelBody(chan) }) });
      notify('批量生成已提交（共 ' + r.total + ' 张 · ' +
        (r.model_label || '') + '），看④顶部进度面板 x/N 与当前张，可取消未开始的');
      await refreshAssetCards(ep, fetchFresh, reload, apiOpts);
    } catch (e) {
      notify('生成失败：' + e.message + pdRetrySuffix(e.message) +
        '；可在确认框换 Muse ¥0 或其他生图模型重试');
      genBtn.disabled = false;
    }
  });
  bindAssetCancel(box, ep, reload, fetchFresh, apiOpts);
  assetPollIfRunning(d, reload, fetchFresh, ep, apiOpts);
};
