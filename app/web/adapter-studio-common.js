/* studio-common???????????/?????/????/????/????/??????????3g?adapter.js????????????
   classic script????????????????????enc/enhance/pdSaveSettings/pickFiles/reload??????window??????? */
/** 强制登录门：未登录时背景虚化暗化、不可交互，中央深色登录卡（与系统 UI 一致）。
 *  密码错在卡片内提示不刷新；登录成功移除遮罩并 reload 数据。 */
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
    const dur = pMeta.dur || meta.seconds || null;
    durInput.value = dur ? `${aspect} · ${dur}s` : `${aspect} · 未设时长`;
    durInput.addEventListener('change', async () => {
      const m = durInput.value.match(/^(\d{1,2}:\d{1,2})\s*[·\-xX]\s*(?:(\d+)\s*s?|未设时长)$/);
      if (!m) return notify('格式应为 "9:16 · 22s" 或 "9:16 · 未设时长"');
      const body = { aspect: m[1], target_seconds: m[2] ? parseInt(m[2], 10) : null };
      try {
        await api(`/api/projects/${encodeURIComponent(PID)}`, {
          method: 'PATCH', body: JSON.stringify(body)
        });
        if (p.meta) { p.meta.aspect = body.aspect; p.meta.dur = body.target_seconds; }
        if (META) META.seconds = body.target_seconds;
        notify('画幅/时长已保存');
      } catch (e) { notify('保存失败：' + e.message); }
    });
  }
}
