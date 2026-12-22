/* cost-produce：顶栏成本/单价同步/第7步生产面板/拼接（架构拆分3c自adapter-scenes-boot.js逐字搬出，去一层缩进）。
   classic script顺序加载，裸名引用不变；renderProducePanel供adapter-scenes-boot.js残余启动段调用，须排在其前。 */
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
  // 设定图 N 是付费生成次数（含重生/失败已扣），不是④当前就绪图数
  html += row('设定图', `付费生成 ${im.count || 0} 次（含重生/失败已扣）`
    + (breakdown(im) ? ' · ' + breakdown(im) : ''), im.total);
  html += row('视频', `${v.count || 0} 段 · ${Math.round(v.seconds || 0)}s · 历史累计生成（含已保留/对不上段）`
    + (breakdown(v, 's') ? ' · ' + breakdown(v, 's') : ''), v.total);
  if (au.count) html += row('音频', `${au.count} 条`, au.total);
  html += row('Muse', `${mu.count || 0} 次`, mu.total);
  if (c.pending && c.pending.count)
    html += row('进行中（不计入总价）', `${c.pending.count} 个任务预估`, c.pending.estimated);
  if (c.failed_charged && c.failed_charged.count)
    html += row('失败已扣费（已计入）', `${c.failed_charged.count} 条`, c.failed_charged.total);
  if (c.refunded_total) html += row('退款冲减', '已从总价扣除', -c.refunded_total);
  // 漫剧广告单独统计：正剧 vs 广告（数量×总价，估算/平台流水为准）
  const bs = c.by_source || {};
  if (bs.ad && (bs.ad.count || bs.ad.total)) {
    const srcDetail = s => `视频 ${s.video_count || 0} 段/${Math.round(s.seconds || 0)}s · 文本 ${s.text_count || 0} 次 · 共 ${s.count || 0} 条`;
    html += row('其中：正剧', srcDetail(bs.drama || {}), (bs.drama || {}).total);
    html += row('其中：广告（单独统计，不混正剧）', srcDetail(bs.ad), bs.ad.total);
    Object.values(bs.by_ad || {}).forEach(a => {
      html += row('　广告 ' + esc(a.ad_id), srcDetail(a), a.total);
    });
  }
  html += `<div style="display:flex;justify-content:space-between;padding:7px 0 2px">
             <b>合计（估算）</b><b>${money(c.total_cost)}</b></div>`;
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
    if (box) box.title = '点击看文本/设定图/视频成本明细 · 按项目累计 · 账本为提交时估算，实际扣费以平台流水为准'
      + ((c.scope && c.scope.environment) === 'dev' ? ' · 测试环境账本，与线上不互通' : '');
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
    <div class="sub" style="margin-top:6px">账本为提交时估算价，实际扣费以平台流水为准；按项目累计（不滚动）；pending 不计入总价，文本按 token 估算</div>`;
}
