/* manju：漫剧五步（①原著来源/分集规划+长剧情持续编辑窗口：版本历史/
   逐场 diff 预览/纯增量追加新集/修改标过期/系统续写草稿确认）。
   漫剧只剩新流程：项目 manju_drama.flow='manju10'；旧漫剧七步页面
   已下线（2026-12-22 用户确认旧项目删除、旧页面不保留），无此标记的
   旧 form 项目只给下线提示，不进旧页面。
   ①全程系统确定性计算、零费用、无模型调用；②改编剧本第1b步开放
   （复用商品文本通道/队列/校验）；③段提示词开放（逐集、复用
   商品③段规则/校验）；④设定图开放（项目级共享资产、复用商品④
   组件）；⑤逐段生成开放（逐集段卡、挂载共享设定图、尾帧衔接，
   复用商品⑤段卡组件 paintPdSegmentsBox）。 */
const MANJU_STEPS = ['原著来源', '改编剧本', '段提示词', '设定图', '逐段生成'];
function isManju10() {
  const m = window.__REAL__ && window.__REAL__.meta;
  return !!(m && m.manju_drama && m.manju_drama.flow === 'manju10');
}
let _manjuState = { pid: null, data: null, filename: '', editText: undefined,
  preview: null, previewAction: null, viewing: null,
  continueInstruction: undefined, targetChars: 6000, provider: '' };

function _manjuFmtSec(sec) {
  sec = Math.round(Number(sec) || 0);
  return Math.floor(sec / 60) + '分' + String(sec % 60).padStart(2, '0') + '秒';
}

function s1ManjuNew(p) {
  setTimeout(() => _loadManjuSource(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>① 原著来源 · 长剧情持续编辑窗口 <span class="r">版本历史 · 增量识别 · 系统续写</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">这是①原文的版本化编辑层（不是新步骤）：首次放入完整剧本/小说后系统按混合口径分集' +
    '（章节/场次为界，单集超 15 分钟自动再拆，短于 3 分钟相邻合并，章内打包约 8 分钟；时长按台词量估算、零费用）。' +
    '后续延长剧情可手动编辑/上传新版/系统续写：保存前先逐场 diff 预览与影响确认，纯尾部追加只对新增部分分集并追加新集' +
    '（已有集、勾选、②–⑤产物不动），修改已制作集只标过期、不清勾选不清已生成视频；新集进入下方分集清单，' +
    '勾选 1–2 集后走②改编→③段提示词→④设定图→⑤逐段生成。每次保存留版本，可查看/回滚任一版。</div>' +
    '<div id="manjuSourceBox"><div class="hint">加载原文与分集清单…</div></div>' +
    '</div></div></div>';
}

async function _loadManjuSource() {
  const box = document.getElementById('manjuSourceBox');
  if (!box || !PID) return;
  const pid = PID;
  try {
    const data = await api('/api/projects/' + encodeURIComponent(pid) + '/manju/source');
    if (PID !== pid) return;   // 已切项目，旧数据不渲染到新项目
    const keep = (_manjuState.pid === pid) ? _manjuState : {};
    _manjuState = { pid, data, filename: data.source_filename || '',
      editText: keep.editText, preview: keep.preview || null,
      previewAction: keep.previewAction || null,
      viewing: keep.viewing || null,
      continueInstruction: keep.continueInstruction,
      targetChars: keep.targetChars, provider: keep.provider };
    _paintManjuSource();
    if (data.source_migrated) _manjuStatus(data.source_migrated);
  } catch (e) {
    if (PID === pid) box.innerHTML = '<div class="hint" style="color:#ff9d94">加载失败：' +
      esc(e.message) + ' <button class="btn btn-ghost btn-sm" onclick="_loadManjuSource()">重试</button></div>';
  }
}

function _manjuPreviewHtml(preview) {
  const d = preview.diff || {};
  const changeColor = { added: '#7ee2a0', modified: '#ffd08a', deleted: '#ff9d94' };
  let h = '<div class="panel-box" id="manjuPreviewBox" style="margin-top:12px;border:1px solid var(--border,#444)">';
  h += '<div class="field-label">保存前预览：' + esc(d.kind_label || '') +
    '（确认后才写回，取消不落盘）</div>';
  h += '<div class="hint" style="line-height:1.8">场次变化：新增 ' + d.scenes_added +
    ' 场 · 修改 ' + d.scenes_modified + ' 场 · 删除 ' + d.scenes_deleted +
    ' 场；台词 ' + d.dialogue_old + ' → ' + d.dialogue_new + ' 句（' +
    (d.dialogue_delta >= 0 ? '+' : '') + d.dialogue_delta + ' 句）；字数 ' +
    d.chars_old + ' → ' + d.chars_new + ' 字。<br>' + esc(preview.plan_note || '') +
    '<br>' + esc(preview.selection_note || '') + '</div>';
  if ((d.scenes || []).length) {
    h += '<div style="max-height:240px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;margin-top:6px">' +
      d.scenes.map(s => '<div class="hint" style="margin:0"><span style="color:' +
        (changeColor[s.change] || '') + '"><b>[' + esc(s.change_label) + ']</b></span> ' +
        esc(s.title) + ' <span class="muted">台词 ' + s.dialogue_old + ' → ' +
        s.dialogue_new + ' 句 · ' + esc(s.snippet) + '</span></div>').join('') +
      (d.scenes_truncated ? '<div class="hint">另有 ' + d.scenes_truncated + ' 场变化未逐条列出</div>' : '') +
      '</div>';
  }
  if ((preview.new_episodes || []).length) {
    h += '<div class="field-label" style="margin-top:10px">将追加的新集（集号续排）</div>' +
      preview.new_episodes.map(e => '<div class="hint" style="margin:2px 0"><b>' +
        esc(e.ep_id) + ' · ' + esc(e.title) + '</b> <span style="color:#7ee2a0">[新增·' +
        esc(e.origin || '') + ']</span> 预估 ' + _manjuFmtSec(e.estimated_seconds) +
        '（' + esc(e.duration_source || '') + '）· 台词 ' + e.dialogue_lines +
        ' 句 · ' + esc(e.source_range) + '</div>').join('');
  }
  if ((preview.affected_episodes || []).length) {
    h += '<div class="field-label" style="margin-top:10px">影响范围（以下集将标过期，产物保留）</div>' +
      preview.affected_episodes.map(a => {
        const pr = a.products || {};
        return '<div class="hint" style="margin:2px 0"><b>' + esc(a.ep_id) + ' · ' +
          esc(a.title) + '</b>' + (a.selected ? ' <span style="color:#ffd08a">[已勾选，保留勾选]</span>' : '') +
          '：②改编稿 ' + pr.adapt_doc + ' 份 · ③段提示词 ' + pr.segment_count +
          ' 段 · ④引用设定图 ' + pr.asset_ref_count + ' 张（已生成 ' +
          pr.asset_ready_count + ' 张）· ⑤视频版本 ' + pr.video_versions +
          ' 个（已选定 ' + pr.video_selected_segments + ' 段' +
          (pr.splice_exists ? '，已有拼接成片' : '，无拼接成片') +
          '）将标过期；已生成视频登记与保留段不清除</div>';
      }).join('');
  }
  h += '<div class="btn-row" style="gap:8px;margin-top:10px">' +
    '<button class="btn btn-primary btn-sm" id="manjuPreviewConfirmBtn">确认写回并留新版本</button>' +
    '<button class="btn btn-ghost btn-sm" id="manjuPreviewCancelBtn">取消（不落盘）</button>' +
    '<span class="hint" id="manjuPreviewStatus" style="margin:0"></span></div></div>';
  return h;
}

function _paintManjuSource() {
  const box = document.getElementById('manjuSourceBox');
  const data = _manjuState.data;
  if (!box || !data) return;
  const plan = data.plan;
  const selected = data.selected_episodes || [];
  const versions = data.source_versions || [];
  let h = '';
  // 第二季关联横幅：继承清单计数（单位标注）+ 原文空起步明示
  if (data.season_label) {
    const ss = data.season_source || {};
    h += '<div class="panel-box" style="margin-bottom:10px;border:1px solid rgba(255,208,138,.45)">' +
      '<div style="font-weight:600">🎬 ' + esc(data.season_label) + '</div>' +
      '<div class="hint" style="margin-top:4px;line-height:1.8">已继承复制：人物表 ' +
      (ss.character_count || 0) + ' 人 · 共享设定图 ' + (ss.image_count || 0) + ' 张' +
      (ss.doc_count ? ' · 世界观/设定文档 ' + ss.doc_count + ' 份' : '') +
      (ss.style_name ? ' · 画风「' + esc(ss.style_name) + '」' : '') +
      (ss.inherited_at ? '（继承于 ' + esc(ss.inherited_at) + '）' : '') +
      '。副本独立演进，改人物表/新增造型不回写原项目，同脸参考挂继承设定图；' +
      '本季原文版本窗口空起步，默认不带剧本（下方放入本季原文），分集/②–⑤/费用账本独立。</div></div>';
  }
  if (!data.source_exists) {
    h += '<div class="hint" style="line-height:1.8;margin-bottom:8px">还没有原文：把首版完整剧本/小说粘贴到下方，' +
      '或上传 txt/md 文件，预览确认后保存为 v1 并系统分集；之后延长剧情都在这个窗口增量编辑。</div>';
  }
  h += '<div class="field-label">原文' + (data.source_exists
    ? '（当前 v' + data.source_version + ' · 已保存 ' + data.source_chars + ' 字' +
      (data.source_filename ? ' · ' + esc(data.source_filename) : '') + '）'
    : '（还没有原文）') + '</div>';
  const editText = _manjuState.editText !== undefined
    ? _manjuState.editText : (data.source_text || '');
  h += '<textarea class="input" id="manjuSourceText" spellcheck="false" ' +
    'placeholder="粘贴完整剧本/小说全文（可达一两小时全剧），或用下方上传 txt/md 文件；延长剧情可直接在尾部续写后预览保存" ' +
    'style="width:100%;box-sizing:border-box;min-height:260px;max-height:55vh;overflow-y:auto;' +
    'padding:12px 14px;font-size:13px;line-height:1.7;white-space:pre-wrap">' +
    esc(editText) + '</textarea>';
  h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
    '<input type="file" id="manjuSourceFile" accept=".txt,.md,text/plain,text/markdown">' +
    '<button class="btn btn-primary btn-sm" id="manjuSaveBtn">预览 diff 后保存原文（零费用）</button>' +
    (data.source_exists
      ? '<button class="btn btn-ghost btn-sm" id="manjuReplanBtn">整剧重新规划</button>' : '') +
    '<span class="hint" id="manjuStatus" style="margin:0"></span></div>' +
    '<div class="hint" style="margin-top:4px">保存前必先预览逐场 diff 与影响范围，确认后才写回并留新版本；' +
    '纯尾部追加识别为纯增量，只追加新集。整剧重新规划会重排集号并清勾选（需再次确认），增量延长不要用它。</div>';
  if (_manjuState.preview) h += _manjuPreviewHtml(_manjuState.preview);
  // 版本历史
  h += '<div class="field-label" style="margin-top:16px">版本历史（' + versions.length + ' 版）</div>';
  if (!versions.length) {
    h += '<div class="hint">尚无版本：保存首版原文后这里列出每一版，可查看全文、回滚到任一版（回滚生成新版本，不丢历史）。</div>';
  } else {
    h += '<div style="display:flex;flex-direction:column;gap:6px">' +
      versions.slice().reverse().map(v =>
        '<div class="panel-box" style="display:flex;gap:10px;align-items:center;margin:0">' +
        '<span style="flex:1;min-width:0"><b>v' + v.version + '</b>' +
        (v.is_current ? ' <span style="color:#7ee2a0">[当前版]</span>' : '') +
        ' <span class="muted" style="font-size:12px">' + esc(v.at || '') + ' · ' +
        esc(v.source || '') + (v.filename ? ' · ' + esc(v.filename) : '') +
        ' · ' + v.chars + ' 字 · 台词 ' + v.dialogue_lines + ' 句</span></span>' +
        '<button class="btn btn-ghost btn-sm" data-manju-version-view="' + v.version + '">查看</button>' +
        (v.is_current ? '' :
          '<button class="btn btn-ghost btn-sm" data-manju-version-rollback="' + v.version + '">回滚到此版</button>') +
        '</div>').join('') + '</div>';
  }
  if (_manjuState.viewing) {
    const vw = _manjuState.viewing;
    h += '<div class="panel-box" style="margin-top:10px"><div class="field-label">查看 v' +
      vw.version + ' 全文（只读，不改当前版 v' + data.source_version + '）</div>' +
      '<pre style="white-space:pre-wrap;max-height:40vh;overflow-y:auto;font-size:13px;line-height:1.7;margin:6px 0">' +
      esc(vw.text || '') + '</pre>' +
      '<div class="btn-row" style="gap:8px">' +
      (vw.version === data.source_version ? '' :
        '<button class="btn btn-ghost btn-sm" data-manju-version-rollback="' + vw.version + '">回滚到 v' + vw.version + '（先预览影响）</button>') +
      '<button class="btn btn-ghost btn-sm" id="manjuViewCloseBtn">关闭查看</button></div></div>';
  }
  // 系统续写
  h += '<div class="field-label" style="margin-top:16px">系统续写下一段剧情（只追加尾部）</div>';
  if (!data.source_exists) {
    h += '<div class="hint">先放入首版原文，才能续写下一段剧情。</div>';
  } else {
    const draft = data.continue_draft || {};
    const provider = _manjuState.provider ||
      (data.suite === 'muse' ? 'muse' : (data.text_provider || 'ark'));
    const instr = _manjuState.continueInstruction !== undefined
      ? _manjuState.continueInstruction : (data.continue_instruction || '');
    h += '<div class="hint" style="margin-bottom:6px">依据当前 v' + data.source_version +
      ' 结尾与共享人物表续写，台词格式与原文一致；产出先回 diff 预览，确认后才追加并留版本，取消不落盘。' +
      '付费通道按 token 计费（确认框明示费用区间），Muse ¥0 建任务巡检回写草稿、回本页确认。</div>' +
      '<textarea class="input" id="manjuContinueInstruction" spellcheck="false" ' +
      'placeholder="续写修改意见（最高优先级硬约束，按项目保存）：如 下一段让主角与反派正面冲突，结尾留悬念" ' +
      'style="width:100%;box-sizing:border-box;min-height:56px;padding:10px 12px;font-size:13px;line-height:1.6">' +
      esc(instr) + '</textarea>' +
      '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
      '<label class="hint" style="margin:0">目标字数 <input class="input" id="manjuContinueChars" type="number" ' +
      'min="500" max="30000" step="500" value="' + (_manjuState.targetChars || 6000) +
      '" style="width:100px"></label>' +
      '<select class="input" id="manjuContinueModel" style="max-width:320px">' +
      (data.text_models || []).map(m =>
        '<option value="' + esc(m.id) + '"' +
        (provider === m.id ? ' selected' : '') + (m.configured ? '' : ' disabled') + '>' +
        esc(m.label) + (m.configured ? '' : '（未配置）') + '</option>').join('') +
      '<option value="muse"' + (provider === 'muse' ? ' selected' : '') +
      '>Muse · ¥0（半自动队列）</option></select>' +
      '<button class="btn btn-primary btn-sm" id="manjuContinueBtn">续写下一段剧情</button>' +
      '<span class="hint" id="manjuContinueStatus" style="margin:0">' +
      (data.paid_allowed === false && provider !== 'muse'
        ? '当前账号付费功能已禁用，付费续写将被拦截（403），可选 Muse ¥0' : '') +
      '</span></div>';
    if (draft.task_id || draft.exists) {
      h += '<div class="hint" style="margin-top:8px;line-height:1.8">Muse 续写草稿：任务 ' +
        esc(draft.task_id || '—') + ' · 状态 ' + esc(draft.task_status || '—') +
        ' · 依据 v' + (draft.based_on_version || '?') +
        (draft.based_on_stale ? ' <span style="color:#ffd08a">（当前已是 v' +
          draft.current_version + '，衔接可能过期，追加前请核对预览）</span>' : '') +
        (draft.exists ? ' · 草稿已回写 ' + draft.chars + ' 字，预览确认后才追加'
          : ' · 草稿尚未回写，等巡检生成后刷新') + '</div>' +
        '<div class="btn-row" style="gap:8px;margin-top:6px">' +
        (draft.exists
          ? '<button class="btn btn-primary btn-sm" id="manjuDraftPreviewBtn">预览草稿追加（diff）</button>' : '') +
        '<button class="btn btn-ghost btn-sm" id="manjuDraftRefreshBtn">刷新草稿状态</button>' +
        '<button class="btn btn-ghost btn-sm" id="manjuDraftDiscardBtn">放弃草稿</button></div>';
    }
  }
  // 分集清单
  if (plan && plan.episodes && plan.episodes.length) {
    h += '<div class="field-label" style="margin-top:16px">分集清单（' + plan.episode_count +
      ' 集 · 预估总时长 ' + _manjuFmtSec(plan.total_estimated_seconds) + ' · 台词共 ' +
      plan.total_dialogue_lines + ' 句 · ' + esc(plan.source || '') +
      (plan.source_version ? ' · 依据原文 v' + plan.source_version : '') + '）</div>';
    h += '<div class="hint" style="margin-bottom:6px">' + esc((plan.rules || {}).estimate_note || '') +
      ' 勾选本次制作的 1–2 集（逐集独立制作、人物共享），未选集不进入后续步骤、不显示段；' +
      '勾增量新集时与已有勾选合计仍最多 2 集，超限请先取消一集。</div>';
    h += '<div style="display:flex;flex-direction:column;gap:6px">' + plan.episodes.map(e => {
      const checked = selected.includes(e.episode) ? ' checked' : '';
      const notes = (e.notes || []).length
        ? ' <span style="color:#ffd08a">⚠ ' + esc(e.notes.join('；')) + '</span>' : '';
      const isNew = e.added_in_version && e.added_in_version === data.source_version &&
        String(e.origin || '').indexOf('增量') === 0;
      const badges = (isNew ? ' <span style="color:#7ee2a0">[新增·' + esc(e.origin) + ']</span>' : '') +
        (e.origin && !isNew ? ' <span class="muted" style="font-size:11.5px">来源：' + esc(e.origin) + '</span>' : '') +
        (e.source_changed_in_version
          ? ' <span style="color:#ffd08a">[原文 v' + e.source_changed_in_version + ' 已修改·②–⑤过期]</span>' : '');
      return '<label class="panel-box" style="display:flex;gap:10px;align-items:flex-start;cursor:pointer;margin:0">' +
        '<input type="checkbox" class="manjuEpCheck" value="' + e.episode + '"' + checked +
        ' style="margin-top:3px;width:16px;height:16px">' +
        '<span style="flex:1;min-width:0"><b>' + esc(e.ep_id) + ' · ' + esc(e.title) + '</b>' + badges +
        '<span class="muted" style="font-size:12px"> · 预估 ' + _manjuFmtSec(e.estimated_seconds) +
        (e.duration_source ? '（' + esc(e.duration_source) + '）' : '') +
        ' · 台词 ' + e.dialogue_lines + ' 句 · ' + esc(e.source_range) + '</span>' + notes +
        ((e.unit_titles || []).length > 1
          ? '<br><span class="muted" style="font-size:11.5px">含：' +
            esc(e.unit_titles.join(' / ')) + '</span>' : '') +
        '</span></label>';
    }).join('') + '</div>';
    h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:10px">' +
      '<button class="btn btn-primary btn-sm" id="manjuSelectBtn">保存勾选（1–2 集）</button>' +
      '<span class="hint" style="margin:0">' + (selected.length
        ? '已勾选第 ' + selected.join('、') + ' 集，下一步②改编剧本'
        : '尚未勾选，勾选后才能进入②改编剧本') + '</span></div>';
  } else {
    h += '<div class="hint" style="margin-top:14px">保存原文后这里显示分集清单（集号/标题/预估时长/台词句数/来源范围），再勾选 1–2 集。</div>';
  }
  box.innerHTML = h;
  _bindManjuSource();
}

function _manjuStatus(msg, isErr) {
  const el = document.getElementById('manjuStatus');
  if (el) { el.textContent = msg || ''; el.style.color = isErr ? '#ff9d94' : ''; }
  if (msg) notify(msg);
}

async function _manjuConfirmOverwrite(action) {
  const selected = (_manjuState.data || {}).selected_episodes || [];
  if (!selected.length) return true;
  return appConfirm({ icon: '⚠️', title: action + '将清掉已有勾选',
    message: '已有勾选集 ' + selected.join('、') + '。' + action +
      '会整剧重新分集并清掉勾选（原文与已生成内容不删），确认继续？' +
      '增量延长剧情请用「预览 diff 后保存原文」，不清勾选。',
    okText: '确认' + action });
}

function _manjuExpected() {
  const data = _manjuState.data || {};
  return { expected_version: data.source_version || 0,
           expected_mtime: data.source_mtime || null };
}

async function _manjuShowPreview(preview, action) {
  _manjuState.preview = preview;
  _manjuState.previewAction = action;
  _paintManjuSource();
  const box = document.getElementById('manjuPreviewBox');
  if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
  _manjuStatus('已生成 diff 预览，确认后才写回；取消不落盘');
}

function _bindManjuSource() {
  const pid = _manjuState.pid;
  const ta = document.getElementById('manjuSourceText');
  if (ta) ta.oninput = () => { _manjuState.editText = ta.value; };
  const file = document.getElementById('manjuSourceFile');
  if (file) file.onchange = () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (!/\\.(txt|md)$/i.test(f.name)) {
      _manjuStatus('只支持 txt/md 文件，未读取「' + f.name + '」', true); file.value = ''; return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const area = document.getElementById('manjuSourceText');
      if (area) area.value = String(reader.result || '');
      _manjuState.editText = area ? area.value : '';
      _manjuState.filename = f.name;
      _manjuStatus('已读入「' + f.name + '」' + (area ? area.value.length : 0) +
        ' 字，点「预览 diff 后保存原文」看增量/影响再确认写回');
    };
    reader.onerror = () => _manjuStatus('读取文件失败，请重试或直接粘贴文本', true);
    reader.readAsText(f, 'utf-8');
  };
  const saveBtn = document.getElementById('manjuSaveBtn');
  if (saveBtn) saveBtn.onclick = async () => {
    const area = document.getElementById('manjuSourceText');
    const text = area ? area.value : '';
    if (!text.trim()) { _manjuStatus('原文为空：先粘贴全文或上传 txt/md', true); return; }
    saveBtn.disabled = true; _manjuStatus('生成 diff 预览中…');
    try {
      const preview = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/preview', { method: 'POST',
          body: JSON.stringify({ text, ..._manjuExpected() }) });
      if (PID !== pid) return;
      if (preview.diff && preview.diff.unchanged) {
        saveBtn.disabled = false;
        _manjuStatus('原文无变化，不生成新版本'); return;
      }
      const uploaded = _manjuState.filename &&
        _manjuState.filename !== (_manjuState.data || {}).source_filename;
      await _manjuShowPreview(preview, { type: 'save', text,
        filename: _manjuState.filename || '',
        source_kind: uploaded ? '上传新版' : '手动编辑' });
    } catch (e) { saveBtn.disabled = false; _manjuStatus('预览失败：' + e.message, true); }
  };
  const confirmBtn = document.getElementById('manjuPreviewConfirmBtn');
  if (confirmBtn) confirmBtn.onclick = async () => {
    const action = _manjuState.previewAction || {};
    confirmBtn.disabled = true;
    const st = document.getElementById('manjuPreviewStatus');
    if (st) st.textContent = '写回中…';
    const body = { confirm: true, ..._manjuExpected() };
    if (action.type === 'save') {
      body.text = action.text; body.filename = action.filename || '';
      body.source_kind = action.source_kind || '手动编辑';
    } else if (action.type === 'rollback') {
      body.rollback_of = action.rollback_of;
    } else if (action.type === 'append_paid') {
      body.append_text = action.append_text;
      body.source_kind = '系统续写';
      body.model_label = action.model_label || '';
    } else if (action.type === 'append_draft') {
      body.append_draft = true;
    }
    try {
      const data = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/apply', { method: 'POST', body: JSON.stringify(body) });
      if (PID !== pid) return;
      _manjuState.data = data;
      _manjuState.preview = null; _manjuState.previewAction = null;
      _manjuState.editText = undefined; _manjuState.viewing = null;
      _manjuState.filename = data.source_filename || '';
      _paintManjuSource();
      _manjuStatus(data.message || '已写回并留新版本');
      if (typeof reload === 'function') reload();
    } catch (e) {
      confirmBtn.disabled = false;
      if (st) { st.textContent = '写回失败：' + e.message; st.style.color = '#ff9d94'; }
      _manjuStatus('写回失败：' + e.message, true);
    }
  };
  const cancelBtn = document.getElementById('manjuPreviewCancelBtn');
  if (cancelBtn) cancelBtn.onclick = () => {
    _manjuState.preview = null; _manjuState.previewAction = null;
    _paintManjuSource();
    _manjuStatus('已取消，原文与版本历史未改动（续写草稿未落盘）');
  };
  document.querySelectorAll('[data-manju-version-view]').forEach(b => b.onclick = async () => {
    const version = Number(b.dataset.manjuVersionView);
    b.disabled = true;
    try {
      const out = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/versions/' + version);
      if (PID !== pid) return;
      _manjuState.viewing = { version, text: out.text };
      _paintManjuSource();
      _manjuStatus('正在查看 v' + version + ' 全文（只读）');
    } catch (e) { b.disabled = false; _manjuStatus('查看失败：' + e.message, true); }
  });
  document.querySelectorAll('[data-manju-version-rollback]').forEach(b => b.onclick = async () => {
    const version = Number(b.dataset.manjuVersionRollback);
    b.disabled = true;
    try {
      const preview = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/preview', { method: 'POST',
          body: JSON.stringify({ rollback_of: version, ..._manjuExpected() }) });
      if (PID !== pid) return;
      await _manjuShowPreview(preview, { type: 'rollback', rollback_of: version });
      _manjuStatus('回滚到 v' + version + ' 的影响预览已生成，确认后生成新版本（历史不丢）');
    } catch (e) { b.disabled = false; _manjuStatus('回滚预览失败：' + e.message, true); }
  });
  const viewClose = document.getElementById('manjuViewCloseBtn');
  if (viewClose) viewClose.onclick = () => {
    _manjuState.viewing = null; _paintManjuSource(); _manjuStatus('已关闭版本查看');
  };
  const replanBtn = document.getElementById('manjuReplanBtn');
  if (replanBtn) replanBtn.onclick = async () => {
    if (!(await _manjuConfirmOverwrite('整剧重新规划'))) return;
    replanBtn.disabled = true; _manjuStatus('整剧重新规划中…');
    try {
      const data = await api('/api/projects/' + encodeURIComponent(pid) + '/manju/plan', {
        method: 'POST', body: JSON.stringify({ confirm_overwrite: true }) });
      if (PID !== pid) return;
      _manjuState.data = data; _manjuState.preview = null;
      _manjuState.previewAction = null; _manjuState.editText = undefined;
      _paintManjuSource();
      _manjuStatus(data.message || '已整剧重新规划');
      if (typeof reload === 'function') reload();
    } catch (e) { replanBtn.disabled = false; _manjuStatus('重新规划失败：' + e.message, true); }
  };
  // 系统续写
  const instrArea = document.getElementById('manjuContinueInstruction');
  if (instrArea) instrArea.oninput = () => {
    _manjuState.continueInstruction = instrArea.value;
  };
  const charsInput = document.getElementById('manjuContinueChars');
  if (charsInput) charsInput.oninput = () => {
    _manjuState.targetChars = Number(charsInput.value) || 6000;
  };
  const modelSel = document.getElementById('manjuContinueModel');
  if (modelSel) modelSel.onchange = () => {
    _manjuState.provider = modelSel.value;
    _paintManjuSource();
    _manjuStatus(modelSel.value === 'muse'
      ? '续写模型已切 Muse · ¥0（建任务巡检回写草稿）'
      : '续写模型已切换，生成时按所选通道走、失败自动切兜底并明示');
  };
  const continueBtn = document.getElementById('manjuContinueBtn');
  if (continueBtn) continueBtn.onclick = async () => {
    const provider = modelSel ? modelSel.value : 'ark';
    const targetChars = charsInput ? Number(charsInput.value) || 6000 : 6000;
    const instruction = instrArea ? instrArea.value.trim() : '';
    _manjuState.provider = provider;
    _manjuState.targetChars = targetChars;
    _manjuState.continueInstruction = instruction;
    continueBtn.disabled = true;
    const cst = document.getElementById('manjuContinueStatus');
    if (cst) cst.textContent = '估算续写费用中…';
    try {
      await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/continue/instruction',
        { method: 'PUT', body: JSON.stringify({ instruction }) });
      const pre = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/continue/preview', { method: 'POST',
          body: JSON.stringify({ target_chars: targetChars,
            instruction, text_provider: provider }) });
      if (PID !== pid) return;
      const est = pre.estimate || {};
      const isMuse = provider === 'muse';
      const lines = [
        '依据版本：原文 v' + est.based_on_version + '（结尾 ' +
          est.context_chars + ' 字 + 人物表 ' + est.character_table_chars +
          ' 字注入防改名，不假装读过全文）',
        '目标：续写约 ' + est.target_chars + ' 字，只追加尾部、不改已有剧情',
        '模型：' + pre.model,
        isMuse ? '费用：¥0，建 Muse 任务巡检回写草稿，回本页 diff 预览确认后才追加'
          : '预计费用 ¥' + Number(est.cost_min_yuan || 0).toFixed(2) + '–' +
            Number(est.cost_max_yuan || 0).toFixed(2) +
            '（估算口径：输入 ' + est.prompt_tokens + ' token、输出 ' +
            est.completion_tokens + ' token，实际扣费平台流水为准）',
        '覆盖警告：无（不覆盖原文；产出先预览，取消不落盘）',
      ];
      if (instruction) lines.push('修改意见（最高优先级）：' + instruction);
      if (est.fuse_warning) lines.push(
        '⚠ 费用熔断：估算超 ¥5 或单次输入超 20 万 token，确认即同意继续');
      if (!isMuse && pre.paid_allowed === false) lines.push(
        '⚠ 当前账号付费功能已禁用，确认后将被拦截（403）不产生费用，可改选 Muse ¥0');
      const ok = await appConfirm({ icon: isMuse ? '🟣' : '✨',
        title: '续写下一段剧情', sub: isMuse ? 'Muse 任务 · ¥0' : '文本 API 生成 · 按 token 计费',
        message: lines.join('\\n'),
        okText: isMuse ? '建 Muse 任务' : '确认生成续写',
        cancelText: '先不续写' });
      if (!ok) {
        continueBtn.disabled = false;
        if (cst) cst.textContent = '已取消，未触发生成';
        notify('已取消，未触发生成'); return;
      }
      if (cst) cst.textContent = isMuse ? '建 Muse 续写任务中…' : '续写生成中…';
      const out = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/continue/generate', { method: 'POST',
          body: JSON.stringify({ target_chars: targetChars, instruction,
            text_provider: provider, confirm: true,
            confirm_fuse: !!est.fuse_warning }) });
      if (PID !== pid) return;
      if (isMuse) {
        _manjuStatus('Muse 续写任务已建（' + out.task_id +
          '），巡检回写草稿后回本页预览确认追加；不会自动确认');
        await _loadManjuSource();
      } else {
        continueBtn.disabled = false;
        await _manjuShowPreview(out.preview, { type: 'append_paid',
          append_text: out.draft_text, model_label: out.model || '' });
        _manjuStatus('续写已生成（' + (out.model || '') +
          '），请核对 diff 预览后确认追加；取消不落盘');
      }
    } catch (e) {
      continueBtn.disabled = false;
      if (cst) { cst.textContent = '续写失败：' + e.message; cst.style.color = '#ff9d94'; }
      _manjuStatus('续写失败：' + e.message, true);
    }
  };
  const draftPreviewBtn = document.getElementById('manjuDraftPreviewBtn');
  if (draftPreviewBtn) draftPreviewBtn.onclick = async () => {
    draftPreviewBtn.disabled = true;
    try {
      const out = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/continue/draft/preview', { method: 'POST', body: '{}' });
      if (PID !== pid) return;
      await _manjuShowPreview(out.preview, { type: 'append_draft' });
      if (out.draft && out.draft.based_on_stale)
        _manjuStatus('草稿依据 v' + out.draft.based_on_version +
          '、当前 v' + out.draft.current_version +
          '，衔接可能过期，请核对预览再确认');
    } catch (e) {
      draftPreviewBtn.disabled = false;
      _manjuStatus('草稿预览失败：' + e.message, true);
    }
  };
  const draftRefreshBtn = document.getElementById('manjuDraftRefreshBtn');
  if (draftRefreshBtn) draftRefreshBtn.onclick = async () => {
    draftRefreshBtn.disabled = true;
    await _loadManjuSource();
    _manjuStatus('续写草稿状态已刷新');
  };
  const draftDiscardBtn = document.getElementById('manjuDraftDiscardBtn');
  if (draftDiscardBtn) draftDiscardBtn.onclick = async () => {
    const ok = await appConfirm({ icon: '⚠️', title: '放弃续写草稿',
      message: '放弃后草稿删除、Muse 任务取消，原文与版本历史不改动。确认放弃？',
      okText: '确认放弃', danger: true });
    if (!ok) return;
    draftDiscardBtn.disabled = true;
    try {
      const data = await api('/api/projects/' + encodeURIComponent(pid) +
        '/manju/source/continue/draft/discard',
        { method: 'POST', body: '{}' });
      if (PID !== pid) return;
      _manjuState.data = data; _manjuState.preview = null;
      _manjuState.previewAction = null;
      _paintManjuSource();
      _manjuStatus(data.message || '续写草稿已放弃');
    } catch (e) {
      draftDiscardBtn.disabled = false;
      _manjuStatus('放弃草稿失败：' + e.message, true);
    }
  };
  document.querySelectorAll('.manjuEpCheck').forEach(cb => cb.onchange = () => {
    const checked = document.querySelectorAll('.manjuEpCheck:checked');
    if (checked.length > 2) {
      cb.checked = false;
      _manjuStatus('一次最多勾选 2 集制作（逐集独立），已取消刚勾的这一集；勾新集请先取消一集', true);
    }
  });
  const selBtn = document.getElementById('manjuSelectBtn');
  if (selBtn) selBtn.onclick = async () => {
    const eps = Array.from(document.querySelectorAll('.manjuEpCheck:checked'))
      .map(cb => Number(cb.value));
    if (eps.length < 1 || eps.length > 2) {
      _manjuStatus('请勾选 1–2 集再保存（当前 ' + eps.length + ' 集）；勾新集请先取消一集', true); return;
    }
    selBtn.disabled = true;
    try {
      const data = await api('/api/projects/' + encodeURIComponent(pid) + '/manju/selection', {
        method: 'PUT', body: JSON.stringify({ episodes: eps }) });
      if (PID !== pid) return;
      _manjuState.data = data;
      _paintManjuSource();
      _manjuStatus(data.message || '已保存勾选');
      if (typeof reload === 'function') reload();
    } catch (e) { selBtn.disabled = false; _manjuStatus('保存勾选失败：' + e.message, true); }
  };
}

function sManjuPending(p, step) {
  if (step === 3) return s3ManjuNew(p);   // ③已开放（adapter-init 路由未改，经此分发）
  if (step === 4) return s4ManjuNew(p);   // ④已开放（共享设定图）
  if (step === 5) return s5ManjuNew(p);   // ⑤已开放（逐集段卡+共享挂载+尾帧）
  if (step === 6) return sManjuAds(p);    // 剧内独立广告（独立区，不占五步条）
  return s5ManjuNew(p);
}
/* 旧漫剧（无 manju10 标记）下线提示页：不渲染旧七步，只说明并给去向。 */
function sManjuLegacyRemoved(p) {
  return '<div class="ws"><div class="ws-main"><div class="panel-box">' +
    '<h3>漫剧工作室 <span class="r">旧流程已下线</span></h3>' +
    '<div class="hint" style="line-height:1.8">当前项目是旧漫剧流程项目，旧七步页面已下线，' +
    '漫剧现在只有新五步（①原著来源 → ②改编剧本 → ③段提示词 → ④设定图 → ⑤逐段生成）。' +
    '请新建漫剧项目走新流程；旧项目可在项目列表删除。</div>' +
    '<div class="btn-row" style="margin-top:10px">' +
    '<button class="btn btn-primary btn-sm" onclick="showPage(\'projects\')">← 回项目列表</button>' +
    '</div></div></div></div>';
}
window._loadManjuSource = _loadManjuSource;  // ①加载失败重试按钮 onclick 全局可达

/* ------------------------------------------------ ②改编剧本（第1b步）
   选中集逐集独立：原文切片→改编稿 剧集/EP00X/改编剧本.md；
   人物表项目级共享合并（新增/冲突明示）；画风推荐为规则匹配明示来源；
   生成复用通用 runStage（确认/取消/SSE/Muse队列/付费闸门同商品）。 */
let _manjuAdapt = { pid: null, data: null, ep: null, edits: {} };

function s2ManjuNew(p) {
  setTimeout(() => _loadManjuAdapt(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>② 改编剧本 <span class="r">选中集逐集改编 · 台词逐句保留 · 人物表跨集共享</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">每集按①分集规划切原文独立改编（两集互不覆盖），' +
    '台词逐句保留原文原句并与原文覆盖校验，缺句/改句不标完成、给缺失清单续写只补缺失；' +
    '人物表五列（人物/年龄/身份/造型/性格功能）合并进全剧共享人物表，同名不静默覆盖。无商品植入。</div>' +
    '<div id="manjuAdaptBox"><div class="hint">加载②状态…</div></div>' +
    '</div></div></div>';
}

async function _loadManjuAdapt() {
  const box = document.getElementById('manjuAdaptBox');
  if (!box || !PID) return;
  const pid = PID;
  try {
    const data = await api('/api/projects/' + encodeURIComponent(pid) + '/manju/adapt');
    if (PID !== pid) return;
    if (_manjuAdapt.pid !== pid) _manjuAdapt = { pid, data, ep: null, edits: {}, rw: null };
    _manjuAdapt.data = data;
    if (!_manjuAdapt.ep || !(data.selected_episodes || []).includes(_manjuAdapt.ep))
      _manjuAdapt.ep = (data.selected_episodes || [])[0] || null;
    _paintManjuAdapt();
  } catch (e) {
    if (PID === pid) box.innerHTML = '<div class="hint" style="color:#ff9d94">加载失败：' +
      esc(e.message) + ' <button class="btn btn-ghost btn-sm" onclick="_loadManjuAdapt()">重试</button></div>';
  }
}

function _manjuAdaptEp() {
  const d = _manjuAdapt.data || {};
  return (d.episodes || []).find(e => e.episode === _manjuAdapt.ep) || null;
}

function _paintManjuAdapt() {
  const box = document.getElementById('manjuAdaptBox');
  const d = _manjuAdapt.data;
  if (!box || !d) return;
  const eps = d.episodes || [];
  if (!eps.length) {
    box.innerHTML = '<div class="hint" style="line-height:1.8">尚未勾选集：先回①保存原文、' +
      '完成分集规划并勾选 1–2 集，再来②改编（未选集不进入后续步骤）。</div>' +
      '<div class="btn-row" style="margin-top:10px">' +
      '<button class="btn btn-primary btn-sm" onclick="jump(\'manju\',1)">← 回①勾选集</button></div>';
    return;
  }
  const ep = _manjuAdaptEp();
  const rec = d.style_recommendation || {};
  const style = d.style || {};
  const cur = style.current || {};
  const ct = d.character_table || {};
  const merge = ct.merge_report || {};
  let h = '';
  // 画风：推荐（规则匹配明示）+ 定版/改选
  h += '<div class="field-label">画风（贯穿③④⑤）</div>' +
    '<div class="hint" style="margin-bottom:6px">推荐：<b>' + esc(rec.style_name || '') +
    '</b>（' + esc(rec.source || '') + (rec.matched && rec.matched.length
      ? '，命中「' + esc(rec.matched.join('、')) + '」' : '') + '；' + esc(rec.reason || '') + '）' +
    (cur.style_id ? '；当前定版：<b>' + esc(cur.name || cur.style_id) + '</b>'
      : '；尚未定版，请确认推荐或改选') +
    '。切换画风后已有③段提示词、④设定图与⑤成片标过期需重生，' +
    '已有②不回滚。</div>' +
    '<div class="btn-row" style="align-items:center;gap:8px">' +
    '<select class="input" id="manjuStyleSel" style="max-width:280px">' +
    (style.presets || []).map(s =>
      '<option value="' + esc(s.id) + '"' +
      ((cur.style_id || rec.style_id) === s.id ? ' selected' : '') + '>' +
      esc(s.name) + (s.id === rec.style_id ? '（推荐）' : '') + '</option>').join('') +
    '</select>' +
    '<button class="btn btn-primary btn-sm" id="manjuStyleBtn">确认画风</button>' +
    '<span class="hint" id="manjuStyleStatus" style="margin:0"></span></div>';
  // 文本模型：实际模型标注，与商品同口径
  const isMuse = d.suite === 'muse';
  h += '<div class="field-label" style="margin-top:14px">文本模型（②改编实际使用）</div>' +
    '<div class="btn-row" style="align-items:center;gap:8px">' +
    '<select class="input" id="manjuTextModel" style="max-width:340px">' +
    (d.text_models || []).map(m =>
      '<option value="' + esc(m.id) + '"' +
      (!isMuse && d.text_provider === m.id ? ' selected' : '') + '>' +
      esc(m.label) + '</option>').join('') +
    '<option value="muse"' + (isMuse ? ' selected' : '') + '>Muse · ¥0（半自动队列）</option>' +
    '</select><span class="hint" style="margin:0" id="manjuModelStatus">' +
    (isMuse ? '当前：Muse ¥0，建任务后巡检回写、回本页确认'
      : '当前：' + esc(d.llm_model || '') + '（失败自动切兜底并在日志明示）') +
    '</span></div>';
  h += _manjuIdeaGlobalHtml(d);
  // 逐集 tab
  h += '<div class="btn-row" style="gap:8px;margin-top:14px">' + eps.map(e =>
    '<button class="btn btn-sm ' + (e.episode === _manjuAdapt.ep
      ? 'btn-primary' : 'btn-ghost') + '" data-manju-ep="' + e.episode + '">' +
    esc(e.ep_id) + ' · ' + esc(e.title) + ' · ' + esc(e.status_label) + '</button>'
  ).join('') + '</div>';
  if (ep) {
    const est = ep.estimate || {};
    const val = ep.validation;
    h += '<div class="hint" style="margin-top:8px">' + esc(ep.ep_id) + ' 原文切片 ' +
      est.input_chars + ' 字 · 台词 ' + est.dialogue_lines + ' 句 · 预估时长 ' +
      _manjuFmtSec(ep.estimated_seconds) + ' · 来源 ' + esc(ep.source_range) +
      (ep.slice_error ? ' <span style="color:#ff9d94">⚠ ' + esc(ep.slice_error) + '</span>' : '') +
      (ep.stale_reason ? '<br><span style="color:#ffd08a">⚠ 已过期：' + esc(ep.stale_reason) + '</span>' : '') +
      '</div>';
    if (val) {
      h += '<div class="hint" style="margin-top:6px;line-height:1.7">' +
        (val.ok ? '✅ 校验通过：' + val.scenes + ' 场，台词覆盖 ' +
           val.coverage.covered_lines + '/' + val.coverage.total_lines + ' 句'
          : '⚠ 校验未过（不标完成）：<br>' + val.errors.map(esc).join('<br>')) +
        '</div>';
      if (!val.ok && val.missing && val.missing.length)
        h += '<div class="hint" style="margin-top:4px">缺失台词前 ' + val.missing.length +
          ' 句：' + val.missing.map(m => esc((m.speaker ? m.speaker + '：' : '') + m.text)).join(' / ') +
          '</div>';
    }
    h += '<div class="field-label" style="margin-top:12px">修改意见（最高优先级硬约束，按集保存）</div>' +
      '<textarea class="input" id="manjuInstruction" spellcheck="false" ' +
      'placeholder="如：保留全部台词；第2场节奏放慢（与台词逐句保留冲突时以本意见为准并在稿中注明）" ' +
      'style="width:100%;box-sizing:border-box;min-height:56px;padding:10px 12px;font-size:13px;line-height:1.6">' +
      esc(ep.instruction || '') + '</textarea>';
    h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
      '<button class="btn btn-primary btn-sm" id="manjuGenBtn">' +
      (ep.doc_exists ? '重新生成' : '生成') + esc(ep.ep_id) + '改编剧本</button>' +
      (ep.doc_exists && ep.status !== 'done'
        ? '<button class="btn btn-ghost btn-sm" id="manjuContinueBtn">续写补齐（只补缺失）</button>' : '') +
      '<span class="hint" style="margin:0">' +
      (isMuse ? 'Muse ¥0：建任务巡检回写，确认时校验台词覆盖'
        : '预计费用 ¥' + Number(est.cost_min_yuan || 0).toFixed(2) + '–' +
          Number(est.cost_max_yuan || 0).toFixed(2) +
          '（估算，平台流水为准；超¥5/单输入超20万token熔断暂停）') +
      '；生成中可取消，已落盘不回滚</span></div>';
    h += _manjuRwHtml(ep, d);
    // 手动查看/编辑/粘贴/上传
    const editKey = _manjuAdapt.pid + ':' + ep.episode;
    const editText = _manjuAdapt.edits[editKey] !== undefined
      ? _manjuAdapt.edits[editKey] : (ep.doc_text || '');
    h += '<div class="field-label" style="margin-top:14px">' + esc(ep.ep_id) +
      ' 改编剧本（剧集/' + esc(ep.ep_id) + '/改编剧本.md，可编辑/粘贴/上传）</div>' +
      '<textarea class="input" id="manjuAdaptText" spellcheck="false" ' +
      'placeholder="生成后显示全文；也可手动粘贴/上传改编稿，保存前先解析预览" ' +
      'style="width:100%;box-sizing:border-box;min-height:320px;max-height:60vh;overflow-y:auto;' +
      'padding:12px 14px;font-size:13px;line-height:1.7;white-space:pre-wrap">' +
      esc(editText) + '</textarea>' +
      '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
      '<input type="file" id="manjuAdaptFile" accept=".txt,.md,text/plain,text/markdown">' +
      '<button class="btn btn-ghost btn-sm" id="manjuPreviewBtn">解析预览</button>' +
      '<button class="btn btn-primary btn-sm" id="manjuSaveDocBtn">保存改编稿（免费）</button>' +
      '<span class="hint" id="manjuDocStatus" style="margin:0"></span></div>' +
      '<div class="hint" id="manjuPreviewBox" style="margin-top:6px;line-height:1.7"></div>';
  }
  if (ep) h += _manjuVersionsHtml(ep);
  // 共享人物表
  h += '<div class="field-label" style="margin-top:16px">人物表（全剧共享，跨集复用 · ' +
    (ct.rows ? ct.rows.length : 0) + ' 人）</div>';
  if (merge && (merge.added || merge.conflicts)) {
    h += '<div class="hint" style="margin-bottom:6px">最近合并（' + esc(merge.ep_id || '') +
      '）：新增 ' + esc((merge.added || []).join('、') || '无') +
      '；补全字段 ' + ((merge.filled || []).length) + ' 处' +
      ((merge.conflicts || []).length
        ? '；<span style="color:#ffd08a">同名冲突保留原值 ' +
          merge.conflicts.map(c => esc(c.name + '·' + c.field)).join('、') +
          '（未静默覆盖，需改请在下方手动编辑）</span>' : '') + '</div>';
  }
  h += '<textarea class="input" id="manjuCharText" spellcheck="false" ' +
    'placeholder="②生成/保存后自动合并到这里（五列：人物|年龄|身份|造型|性格/功能）；也可手动编辑" ' +
    'style="width:100%;box-sizing:border-box;min-height:140px;max-height:40vh;overflow-y:auto;' +
    'padding:12px 14px;font-size:13px;line-height:1.7;white-space:pre-wrap">' +
    esc(ct.text || '') + '</textarea>' +
    '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
    '<button class="btn btn-ghost btn-sm" id="manjuCharBtn">保存共享人物表（免费）</button>' +
    '<span class="hint" id="manjuCharStatus" style="margin:0"></span></div>';
  h += '<div class="btn-row" style="gap:8px;margin-top:16px">' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',1)">← 回①原著来源</button>' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',3)">③段提示词 →</button></div>';
  box.innerHTML = h;
  _bindManjuAdapt();
}

function _manjuDocStatus(msg, isErr) {
  const el = document.getElementById('manjuDocStatus');
  if (el) { el.textContent = msg || ''; el.style.color = isErr ? '#ff9d94' : ''; }
  if (msg) notify(msg);
}

async function _manjuSaveInstruction() {
  const ep = _manjuAdaptEp();
  const ta = document.getElementById('manjuInstruction');
  if (!ep || !ta) return '';
  const instruction = ta.value.trim();
  if (instruction !== (ep.instruction || '')) {
    await api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/adapt/' + ep.episode + '/instruction',
      { method: 'PUT', body: JSON.stringify({ instruction }) });
    ep.instruction = instruction;
  }
  return instruction;
}

async function _manjuGenerate(btn, continueMode) {
  const ep = _manjuAdaptEp();
  const d = _manjuAdapt.data || {};
  if (!ep || !btn) return;
  let instruction = '';
  try { instruction = await _manjuSaveInstruction(); }
  catch (e) { _manjuDocStatus('修改意见保存失败：' + e.message, true); return; }
  const est = ep.estimate || {};
  const isMuse = d.suite === 'muse';
  const missing = (ep.validation && ep.validation.missing) || [];
  const lines = [
    '集：' + ep.ep_id + ' · ' + ep.title + '（逐集独立，不影响其它集）',
    '模型：' + (isMuse ? 'Muse ¥0 半自动队列（建任务巡检回写，确认时校验）'
      : (d.llm_model || '文本 API') + '（失败自动切兜底并明示）'),
    '输入：本集原文切片 ' + est.input_chars + ' 字 · 台词 ' + est.dialogue_lines +
      ' 句 · 预估时长 ' + _manjuFmtSec(ep.estimated_seconds) + ' · 来源 ' + ep.source_range,
    '要求：台词逐句保留原文原句、人物表五列、无商品植入；校验不过不标完成',
  ];
  if (instruction) lines.push('修改意见（最高优先级）：' + instruction);
  if (continueMode) {
    lines.push('续写模式：只补缺失场次/台词（缺 ' +
      ((ep.validation || {}).coverage || {}).missing_count + ' 句），已落盘原样保留、禁止整篇覆盖');
    lines.push(isMuse ? '预计追加费用：¥0（Muse 半自动）'
      : '预计追加费用：按缺失量计 token；单阶段估算超¥5或单次输入超20万token费用熔断暂停明示');
  } else {
    lines.push(isMuse ? '预计费用：¥0（Muse 半自动）'
      : '预计费用：¥' + Number(est.cost_min_yuan || 0).toFixed(2) + '–' +
        Number(est.cost_max_yuan || 0).toFixed(2) +
        '（估算口径：多轮往返另计，实际扣费平台流水为准；' +
        '单阶段估算超¥5或单次输入超20万token费用熔断暂停确认）');
    if (est.fuse_warning) lines.push('⚠ 本集输入预估超 20 万 token，生成将触发费用熔断暂停明示，确认后点续写补齐继续');
    if (ep.doc_exists) lines.push('⚠ 已有改编稿：重新生成将覆盖（运行前版备份到历史/，取消不回滚已落盘）');
  }
  const ok = await appConfirm({
    icon: isMuse ? '🟣' : '✨',
    title: (continueMode ? '续写补齐' : ep.doc_exists ? '重新生成' : '生成') +
      ep.ep_id + '改编剧本',
    sub: isMuse ? 'Muse 任务 · ¥0' : '文本 API 生成 · 按 token 计费',
    message: lines.join('\n'),
    okText: isMuse ? '建 Muse 任务' : '确认生成',
    cancelText: '先不生成', danger: !!ep.doc_exists && !continueMode });
  if (!ok) { notify('已取消，未触发生成'); return; }
  const runInstruction = continueMode
    ? '续写补齐：只 append 缺失场次/台词，禁止重写已有内容。缺失台词：' +
      missing.map(m => m.text).join(' / ') +
      (instruction ? '\n修改意见：' + instruction : '')
    : instruction;
  await runStage('manju-adapt', '②改编剧本 ' + ep.ep_id, btn,
    { ep: ep.ep_id, instruction: runInstruction, skipConfirm: true });
  delete _manjuAdapt.edits[_manjuAdapt.pid + ':' + ep.episode];
  _loadManjuAdapt();
}

/* ------------------------------------------------ ②剧本灵活改写
   想法两级（全局全剧 / 局部指定集·场，持久化可见可清空，最高
   优先级硬约束）+ 四种改动（整集重写/指定场重写/续写下一集/
   按建议局部修改，只改指定范围其余逐字保留）+ 草稿 diff 预览
   确认写回留版本（手动/AI 统一版本历史）。 */
function _manjuRw() {
  if (!_manjuAdapt.rw) _manjuAdapt.rw = { mode: 'episode', scene: null,
    ideaScope: 'episode', preview: null, appendText: '', modelLabel: '',
    viewing: null, targetChars: 6000 };
  return _manjuAdapt.rw;
}
function _manjuRwStatus(msg, isErr) {
  const el = document.getElementById('manjuRwStatus');
  if (el) { el.textContent = msg || ''; el.style.color = isErr ? '#ff9d94' : ''; }
  if (msg) notify(msg);
}
function _stashManjuRw() {
  const ep = _manjuAdaptEp();
  const g = document.getElementById('manjuIdeaGlobal');
  if (g) _manjuAdapt.edits[_manjuAdapt.pid + ':idea:global'] = g.value;
  const l = document.getElementById('manjuIdeaLocal');
  if (l && ep) _manjuAdapt.edits[_manjuAdapt.pid + ':idea:local:' +
    ep.episode + ':' + _manjuRw().ideaScope + ':' +
    (_manjuRw().scene || '')] = l.value;
  const ta = document.getElementById('manjuAdaptText');
  if (ta && ep) _manjuAdapt.edits[_manjuAdapt.pid + ':' + ep.episode] = ta.value;
}
function _manjuIdeaGlobalHtml(d) {
  const key = _manjuAdapt.pid + ':idea:global';
  const val = _manjuAdapt.edits[key] !== undefined
    ? _manjuAdapt.edits[key] : ((d.ideas || {}).global || '');
  return '<div class="field-label" style="margin-top:14px">全局想法' +
    '（全剧走向 / 人物关系 / 结局 · 最高优先级硬约束，按项目保存）</div>' +
    '<textarea class="input" id="manjuIdeaGlobal" spellcheck="false" ' +
    'placeholder="如：结局改为林小满离开县城；陈大山中段倒向主角。保存后整集/指定场/局部/续写都注入" ' +
    'style="width:100%;box-sizing:border-box;min-height:52px;padding:10px 12px;' +
    'font-size:13px;line-height:1.6">' + esc(val) + '</textarea>' +
    '<div class="btn-row" style="align-items:center;gap:8px;margin-top:6px">' +
    '<button class="btn btn-ghost btn-sm" id="manjuIdeaGlobalSave">保存全局想法</button>' +
    '<button class="btn btn-ghost btn-sm" id="manjuIdeaGlobalClear">清空全局想法</button>' +
    '<span class="hint" style="margin:0">' +
    (((d.ideas || {}).global) ? '已保存，后续改写注入' : '尚未保存全局想法（不注入）') +
    '</span></div>';
}
function _manjuRwHtml(ep, d) {
  const rw = _manjuRw();
  const scenes = ep.scenes || [];
  if (rw.scene === null || !scenes.some(s => s.scene === rw.scene))
    rw.scene = scenes.length ? scenes[0].scene : null;
  const localMap = (d.ideas || {}).local || {};
  const localKey = rw.ideaScope === 'scene' && rw.scene
    ? ep.ep_id + ':' + rw.scene : ep.ep_id;
  const stashKey = _manjuAdapt.pid + ':idea:local:' + ep.episode + ':' +
    rw.ideaScope + ':' + (rw.scene || '');
  const localVal = _manjuAdapt.edits[stashKey] !== undefined
    ? _manjuAdapt.edits[stashKey] : (localMap[localKey] || '');
  const scopeHint = { episode: '范围：' + ep.ep_id + ' 整集（其它集/原文不动）',
    scene: '范围：' + ep.ep_id + ' 第' + (rw.scene || '?') + '场整场重写（其它场逐字保留，系统拼接校验）',
    local: '范围：' + ep.ep_id + ' 第' + (rw.scene || '?') + '场最小改动（只改建议涉及句，其余逐字保留）',
    continue: '范围：原文尾部追加下一集（走长剧情增量，已有集/产物不动）' }[rw.mode];
  const draft = rw.mode === 'continue' ? (d.continue_draft || {})
    : (ep.rewrite_draft || {});
  let h = '<div class="field-label" style="margin-top:16px">剧本灵活改写' +
    '（想法驱动 · 只改指定范围 · 草稿 diff 预览确认写回留版本）</div>';
  h += '<div class="btn-row" style="align-items:center;gap:8px">' +
    '<span class="hint" style="margin:0">局部想法范围</span>' +
    '<select class="input" id="manjuIdeaScope" style="max-width:190px">' +
    '<option value="episode"' + (rw.ideaScope === 'episode' ? ' selected' : '') +
    '>本集（' + esc(ep.ep_id) + '）</option>' +
    '<option value="scene"' + (rw.ideaScope === 'scene' ? ' selected' : '') +
    '>指定场</option></select>' +
    '<span class="hint" style="margin:0">改动方式</span>' +
    '<select class="input" id="manjuRwMode" style="max-width:220px">' +
    [['episode', '整集重写'], ['scene', '指定场重写'],
     ['continue', '续写下一集'], ['local', '按建议局部修改']].map(m =>
      '<option value="' + m[0] + '"' + (rw.mode === m[0] ? ' selected' : '') +
      '>' + m[1] + '</option>').join('') + '</select>';
  if (rw.mode === 'scene' || rw.mode === 'local' || rw.ideaScope === 'scene') {
    h += '<span class="hint" style="margin:0">指定场</span>' +
      (scenes.length
        ? '<select class="input" id="manjuRwScene" style="max-width:300px">' +
          scenes.map(s => '<option value="' + s.scene + '"' +
            (rw.scene === s.scene ? ' selected' : '') + '>' +
            esc(s.title) + '</option>').join('') + '</select>'
        : '<span class="hint" style="margin:0;color:#ffd08a">本集改编稿暂无场次，先生成/保存②</span>');
  }
  if (rw.mode === 'continue')
    h += '<span class="hint" style="margin:0">目标字数</span>' +
      '<input class="input" id="manjuRwChars" type="number" min="500" max="30000" ' +
      'value="' + (rw.targetChars || 6000) + '" style="max-width:110px">';
  h += '</div>';
  h += '<textarea class="input" id="manjuIdeaLocal" spellcheck="false" ' +
    'placeholder="局部想法（最高优先级硬约束）：' +
    (rw.ideaScope === 'scene' ? '只针对指定场，如：第' + (rw.scene || '?') +
      '场让林小满当场揭穿账本' : '只针对本集，如：本集结尾留悬念') + '" ' +
    'style="width:100%;box-sizing:border-box;min-height:52px;padding:10px 12px;' +
    'font-size:13px;line-height:1.6;margin-top:8px">' + esc(localVal) + '</textarea>' +
    '<div class="btn-row" style="align-items:center;gap:8px;margin-top:6px">' +
    '<button class="btn btn-ghost btn-sm" id="manjuIdeaLocalSave">保存局部想法</button>' +
    '<button class="btn btn-ghost btn-sm" id="manjuIdeaLocalClear">清空局部想法</button>' +
    '<span class="hint" style="margin:0">' +
    (localMap[localKey] ? '已保存（' + esc(localKey) + '），改写注入'
      : '该范围尚未保存局部想法（不注入）') + '</span></div>';
  const isMuse = d.suite === 'muse';
  h += '<div class="hint" style="margin-top:8px">' + esc(scopeHint) +
    '；模型：' + (isMuse ? 'Muse ¥0 半自动队列（回写草稿，不自确认）'
      : esc(d.llm_model || '文本 API')) +
    '；产出只回草稿，预览 diff 后确认才写回，取消不落盘。</div>' +
    '<div class="btn-row" style="align-items:center;gap:8px;margin-top:6px">' +
    '<button class="btn btn-primary btn-sm" id="manjuRwGenBtn">生成改写草稿</button>' +
    (draft.exists || draft.task_id
      ? '<button class="btn btn-ghost btn-sm" id="manjuRwDraftPreviewBtn">预览草稿 diff</button>' +
        '<button class="btn btn-ghost btn-sm" id="manjuRwDraftDiscardBtn">放弃草稿</button>' +
        '<span class="hint" style="margin:0">草稿：' +
        esc(draft.mode_label || (rw.mode === 'continue' ? '续写下一集' : '')) +
        (draft.exists ? ' 已回写 ' + (draft.chars || 0) + ' 字'
          : ' 等待回写（任务 ' + esc(draft.task_status || 'pending') + '）') +
        (draft.based_on_stale ? ' ⚠ 依据版本已变化' : '') + '</span>'
      : '<span class="hint" style="margin:0">暂无改写草稿</span>') +
    '<span class="hint" id="manjuRwStatus" style="margin:0"></span></div>' +
    '<div id="manjuRwPreviewBox" style="margin-top:8px"></div>';
  return h;
}
function _manjuVersionsHtml(ep) {
  const hist = ep.adapt_versions || {};
  const versions = hist.versions || [];
  let h = '<div class="field-label" style="margin-top:14px">' + esc(ep.ep_id) +
    ' 改编稿版本（手动编辑与 AI 改动统一历史 · 当前 v' +
    (hist.current_version || 0) + '）</div>';
  if (!versions.length)
    return h + '<div class="hint">暂无版本：保存/生成②后自动留首版。</div>';
  h += '<div class="hint" style="line-height:1.9">' + versions.slice().reverse().map(v =>
    'v' + v.version + (v.is_current ? '（当前）' : '') + ' · ' + esc(v.at || '') +
    ' · ' + esc(v.source || '') + (v.model ? ' · ' + esc(v.model) : '') +
    ' · ' + (v.chars || 0) + ' 字 · 台词 ' + (v.dialogue_lines || 0) + ' 句 ' +
    '<button class="btn btn-ghost btn-sm" data-manju-ver-view="' + v.version +
    '">查看</button>' +
    (v.is_current ? '' : ' <button class="btn btn-ghost btn-sm" ' +
      'data-manju-ver-rollback="' + v.version + '">回滚到此版</button>')
  ).join('<br>') + '</div><div id="manjuVerViewBox"></div>';
  return h;
}
function _manjuRwPreviewHtml(r) {
  const pv = (r.preview && r.preview.diff) ? r.preview : r;
  const diff = pv.diff || {};
  const impact = pv.impact || {};
  const val = pv.validation || {};
  let h = '<div class="hint" style="line-height:1.8;border:1px solid ' +
    'rgba(128,128,128,.35);border-radius:8px;padding:10px 12px">' +
    '<b>diff 预览（未写回）</b>：' + esc(diff.kind_label || '') +
    ' · 新增 ' + (diff.scenes_added || 0) + ' 场 · 修改 ' +
    (diff.scenes_modified || 0) + ' 场 · 删除 ' + (diff.scenes_deleted || 0) +
    ' 场 · 台词 ' + (diff.dialogue_old || 0) + '→' + (diff.dialogue_new || 0) +
    ' 句（' + ((diff.dialogue_delta || 0) >= 0 ? '+' : '') +
    (diff.dialogue_delta || 0) + '）';
  if (pv.dialogue_added !== undefined)
    h += ' · 台词新增 ' + pv.dialogue_added + ' 句 / 删除 ' + pv.dialogue_removed + ' 句';
  if (pv.scope) h += '<br>范围：' + esc(pv.scope.scope || pv.scope) +
    (pv.scope.outside_note ? '；' + esc(pv.scope.outside_note) : '');
  if (impact && impact.note)
    h += '<br>影响：③段提示词 ' + (impact.segment_count || 0) + ' 段 · ④设定图 ' +
      (impact.asset_ready_count || 0) + '/' + (impact.asset_ref_count || 0) +
      ' 张 · ⑤已选定 ' + (impact.video_selected_segments || 0) + ' 段将标过期；' +
      esc(impact.note);
  if (pv.new_episodes && pv.new_episodes.length)
    h += '<br>新增集：' + pv.new_episodes.map(e => esc(e.ep_id) + ' ' +
      esc(e.title || '')).join('、') + '（增量新集，已有集不动）';
  if (val.blockers && val.blockers.length)
    h += '<br><span style="color:#ff9d94">一致性校验未过（拦截确认写回）：' +
      val.blockers.map(esc).join('；') + '</span>';
  if (val.warnings && val.warnings.length)
    h += '<br><span style="color:#ffd08a">' + val.warnings.map(esc).join('<br>') + '</span>';
  if (diff.scenes && diff.scenes.length)
    h += '<br>' + diff.scenes.slice(0, 20).map(s =>
      esc(s.change_label) + '「' + esc(s.title) + '」台词 ' + s.dialogue_old +
      '→' + s.dialogue_new + ' 句').join('<br>');
  const draftText = r.draft_text || pv.draft_text || '';
  if (draftText)
    h += '<textarea class="input" readonly spellcheck="false" ' +
      'style="width:100%;box-sizing:border-box;min-height:180px;max-height:40vh;' +
      'overflow-y:auto;padding:10px 12px;font-size:13px;line-height:1.6;margin-top:8px">' +
      esc(draftText) + '</textarea>';
  h += '<div class="btn-row" style="gap:8px;margin-top:8px">' +
    '<button class="btn btn-primary btn-sm" id="manjuRwApplyBtn"' +
    ((val.blockers && val.blockers.length) ? ' disabled' : '') +
    '>确认写回并留版本</button>' +
    '<button class="btn btn-ghost btn-sm" id="manjuRwCancelBtn">先不写回（保留草稿）</button>' +
    '</div></div>';
  return h;
}
async function _manjuSaveIdea(scope, text) {
  const ep = _manjuAdaptEp();
  const rw = _manjuRw();
  const r = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/ideas',
    { method: 'PUT', body: JSON.stringify({ scope,
        episode: scope === 'global' ? null : (ep && ep.episode),
        scene: scope === 'scene' ? rw.scene : null, text }) });
  _manjuAdapt.data.ideas = r.ideas;
  return r;
}
async function _manjuRwGenerate(btn) {
  const ep = _manjuAdaptEp();
  const d = _manjuAdapt.data || {};
  const rw = _manjuRw();
  if (!ep || !btn) return;
  _stashManjuRw();
  btn.disabled = true;
  try {
    // 先保存两级想法（页面可见即注入），再估算确认
    const g = document.getElementById('manjuIdeaGlobal');
    if (g && g.value.trim() !== ((d.ideas || {}).global || ''))
      await _manjuSaveIdea('global', g.value);
    const l = document.getElementById('manjuIdeaLocal');
    const localMap = ((_manjuAdapt.data.ideas || {}).local || {});
    const localKey = rw.ideaScope === 'scene' && rw.scene
      ? ep.ep_id + ':' + rw.scene : ep.ep_id;
    if (l && l.value.trim() !== (localMap[localKey] || ''))
      await _manjuSaveIdea(rw.ideaScope, l.value);
    const charsEl = document.getElementById('manjuRwChars');
    if (charsEl) rw.targetChars = Number(charsEl.value) || 6000;
    const provider = d.suite === 'muse' ? 'muse' : (d.text_provider || 'ark');
    const body = { mode: rw.mode, scene: rw.scene, text_provider: provider,
      target_chars: rw.mode === 'continue' ? rw.targetChars : null };
    const pre = await api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/adapt/' + ep.episode + '/rewrite/estimate',
      { method: 'POST', body: JSON.stringify(body) });
    const est = pre.estimate || {};
    const isMuse = provider === 'muse';
    const lines = ['方式：' + pre.mode_label, '范围：' + pre.scope,
      '模型：' + pre.model,
      '输入：' + ((est.inputs || []).join('、')) + '（约 ' +
        (est.input_chars || 0) + ' 字）',
      isMuse ? '费用：¥0，建 Muse 任务回写草稿，回本页预览确认后才写回'
        : '预计费用 ¥' + Number(est.cost_min_yuan || 0).toFixed(2) + '–' +
          Number(est.cost_max_yuan || 0).toFixed(2) +
          '（估算，实际扣费平台流水为准）',
      '产出只回草稿：预览 diff 后确认才写回并留版本，取消不落盘'];
    const ideas = pre.ideas || {};
    if (ideas.global) lines.push('全局想法（最高优先级）：' + ideas.global);
    if (ideas.local_episode) lines.push('局部想法（本集）：' + ideas.local_episode);
    if (ideas.local_scene) lines.push('局部想法（指定场）：' + ideas.local_scene);
    if (est.fuse_warning) lines.push('⚠ 费用熔断：估算超 ¥5 或单次输入超 20 万 token，确认即同意继续');
    if (!isMuse && pre.paid_allowed === false)
      lines.push('⚠ 当前账号付费功能已禁用，确认后将被拦截（403）不产生费用，可改选 Muse ¥0');
    const ok = await appConfirm({ icon: isMuse ? '🟣' : '✨',
      title: pre.mode_label + ' · ' + ep.ep_id,
      sub: isMuse ? 'Muse 任务 · ¥0' : '文本 API 生成 · 按 token 计费',
      message: lines.join('\n'),
      okText: isMuse ? '建 Muse 任务' : '确认生成草稿', cancelText: '先不改写' });
    if (!ok) { btn.disabled = false; _manjuRwStatus('已取消，未触发生成'); return; }
    _manjuRwStatus(isMuse ? '建 Muse 改写任务中…' : '改写生成中…');
    const out = await api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/adapt/' + ep.episode + '/rewrite/generate',
      { method: 'POST', body: JSON.stringify({ ...body, confirm: true,
          confirm_fuse: !!est.fuse_warning }) });
    if (isMuse) {
      _manjuRwStatus('Muse 改写任务已建（' + out.task_id +
        '），巡检回写草稿后回本页预览确认；不会自动确认');
      await _loadManjuAdapt();
    } else {
      rw.preview = out;
      rw.appendText = rw.mode === 'continue' ? (out.draft_text || '') : '';
      rw.modelLabel = out.model || '';
      btn.disabled = false;
      const box = document.getElementById('manjuRwPreviewBox');
      if (box) box.innerHTML = _manjuRwPreviewHtml(out);
      _bindManjuRwPreview(ep);
      _manjuRwStatus('改写草稿已生成（' + (out.model || '') +
        '），请核对 diff 预览后确认写回；取消不落盘');
    }
  } catch (e) {
    btn.disabled = false;
    _manjuRwStatus('改写失败：' + e.message, true);
  }
}
function _bindManjuRwPreview(ep) {
  const rw = _manjuRw();
  const applyBtn = document.getElementById('manjuRwApplyBtn');
  if (applyBtn) applyBtn.onclick = async () => {
    applyBtn.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/rewrite/draft/apply',
        { method: 'POST', body: JSON.stringify({ mode: rw.mode,
            confirm: true, append_text: rw.appendText || '',
            model_label: rw.modelLabel || '' }) });
      rw.preview = null; rw.appendText = '';
      delete _manjuAdapt.edits[_manjuAdapt.pid + ':' + ep.episode];
      notify(r.message || '已确认写回并留版本');
      await _loadManjuAdapt();
      if (typeof reload === 'function') reload();
    } catch (e) {
      applyBtn.disabled = false;
      _manjuRwStatus('写回失败：' + e.message, true);
    }
  };
  const cancelBtn = document.getElementById('manjuRwCancelBtn');
  if (cancelBtn) cancelBtn.onclick = () => {
    rw.preview = null;
    const box = document.getElementById('manjuRwPreviewBox');
    if (box) box.innerHTML = '';
    _manjuRwStatus('已取消写回，②/原文与版本历史未改动（草稿保留，可放弃）');
  };
}
function _bindManjuRewrite(ep, d) {
  const rw = _manjuRw();
  const repaint = () => { _stashManjuRw(); _paintManjuAdapt(); };
  const gSave = document.getElementById('manjuIdeaGlobalSave');
  if (gSave) gSave.onclick = async () => {
    try {
      const r = await _manjuSaveIdea('global',
        document.getElementById('manjuIdeaGlobal').value);
      delete _manjuAdapt.edits[_manjuAdapt.pid + ':idea:global'];
      notify(r.message); _paintManjuAdapt();
    } catch (e) { notify('全局想法保存失败：' + e.message); }
  };
  const gClear = document.getElementById('manjuIdeaGlobalClear');
  if (gClear) gClear.onclick = async () => {
    try {
      const r = await _manjuSaveIdea('global', '');
      delete _manjuAdapt.edits[_manjuAdapt.pid + ':idea:global'];
      notify(r.message); _paintManjuAdapt();
    } catch (e) { notify('全局想法清空失败：' + e.message); }
  };
  if (!ep) return;
  const scopeSel = document.getElementById('manjuIdeaScope');
  if (scopeSel) scopeSel.onchange = () => { rw.ideaScope = scopeSel.value; repaint(); };
  const modeSel = document.getElementById('manjuRwMode');
  if (modeSel) modeSel.onchange = () => { rw.mode = modeSel.value; rw.preview = null; repaint(); };
  const sceneSel = document.getElementById('manjuRwScene');
  if (sceneSel) sceneSel.onchange = () => { rw.scene = Number(sceneSel.value); repaint(); };
  const lSave = document.getElementById('manjuIdeaLocalSave');
  if (lSave) lSave.onclick = async () => {
    try {
      const r = await _manjuSaveIdea(rw.ideaScope,
        document.getElementById('manjuIdeaLocal').value);
      notify(r.message); _paintManjuAdapt();
    } catch (e) { _manjuRwStatus('局部想法保存失败：' + e.message, true); }
  };
  const lClear = document.getElementById('manjuIdeaLocalClear');
  if (lClear) lClear.onclick = async () => {
    try {
      const r = await _manjuSaveIdea(rw.ideaScope, '');
      notify(r.message); _paintManjuAdapt();
    } catch (e) { _manjuRwStatus('局部想法清空失败：' + e.message, true); }
  };
  const genBtn = document.getElementById('manjuRwGenBtn');
  if (genBtn) genBtn.onclick = () => _manjuRwGenerate(genBtn);
  const draftPreviewBtn = document.getElementById('manjuRwDraftPreviewBtn');
  if (draftPreviewBtn) draftPreviewBtn.onclick = async () => {
    draftPreviewBtn.disabled = true;
    try {
      const out = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/rewrite/draft/preview',
        { method: 'POST', body: JSON.stringify({ mode: rw.mode }) });
      rw.preview = out; rw.appendText = '';
      const box = document.getElementById('manjuRwPreviewBox');
      if (box) box.innerHTML = _manjuRwPreviewHtml(out);
      _bindManjuRwPreview(ep);
      _manjuRwStatus('草稿 diff 预览已生成，确认后才写回');
    } catch (e) { _manjuRwStatus('草稿预览失败：' + e.message, true); }
    draftPreviewBtn.disabled = false;
  };
  const discardBtn = document.getElementById('manjuRwDraftDiscardBtn');
  if (discardBtn) discardBtn.onclick = async () => {
    const ok = await appConfirm({ icon: '⚠️', title: '放弃改写草稿',
      message: '放弃后草稿删除、Muse 任务取消，②/原文与版本历史不改动。确认放弃？',
      okText: '确认放弃', danger: true });
    if (!ok) return;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/rewrite/draft/discard',
        { method: 'POST', body: JSON.stringify({ mode: rw.mode }) });
      rw.preview = null; rw.appendText = '';
      notify(r.message);
      await _loadManjuAdapt();
    } catch (e) { _manjuRwStatus('放弃草稿失败：' + e.message, true); }
  };
  document.querySelectorAll('[data-manju-ver-view]').forEach(b => b.onclick = async () => {
    const version = Number(b.dataset.manjuVerView);
    try {
      const out = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/versions/' + version);
      const box = document.getElementById('manjuVerViewBox');
      if (box) box.innerHTML = '<div class="hint" style="margin-top:6px">' +
        esc(ep.ep_id) + ' 改编稿 v' + version + ' 全文（只读）</div>' +
        '<textarea class="input" readonly spellcheck="false" ' +
        'style="width:100%;box-sizing:border-box;min-height:180px;max-height:40vh;' +
        'overflow-y:auto;padding:10px 12px;font-size:13px;line-height:1.6">' +
        esc(out.text) + '</textarea>';
    } catch (e) { _manjuRwStatus('查看版本失败：' + e.message, true); }
  });
  document.querySelectorAll('[data-manju-ver-rollback]').forEach(b => b.onclick = async () => {
    const version = Number(b.dataset.manjuVerRollback);
    const impact = ep.impact || {};
    const ok = await appConfirm({ icon: '⚠️',
      title: '回滚 ' + ep.ep_id + ' 改编稿到 v' + version,
      message: '回滚内容写回为新版本（历史不丢）。影响：③段提示词 ' +
        (impact.segment_count || 0) + ' 段、④设定图 ' +
        (impact.asset_ready_count || 0) + ' 张、⑤已选定 ' +
        (impact.video_selected_segments || 0) + ' 段将标过期，产物保留。',
      okText: '确认回滚', danger: true });
    if (!ok) return;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/versions/' + version + '/rollback',
        { method: 'POST', body: JSON.stringify({ confirm: true }) });
      delete _manjuAdapt.edits[_manjuAdapt.pid + ':' + ep.episode];
      notify(r.message);
      await _loadManjuAdapt();
      if (typeof reload === 'function') reload();
    } catch (e) { _manjuRwStatus('回滚失败：' + e.message, true); }
  });
}

function _bindManjuAdapt() {
  const d = _manjuAdapt.data || {};
  document.querySelectorAll('[data-manju-ep]').forEach(b => b.onclick = () => {
    _stashManjuRw();
    _manjuAdapt.ep = Number(b.dataset.manjuEp);
    _paintManjuAdapt();
  });
  const styleBtn = document.getElementById('manjuStyleBtn');
  if (styleBtn) styleBtn.onclick = async () => {
    const sel = document.getElementById('manjuStyleSel');
    styleBtn.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/style',
        { method: 'PUT', body: JSON.stringify({ style_id: sel.value }) });
      d.style = r.style;
      notify(r.message);
      if (typeof reload === 'function') reload();
      _paintManjuAdapt();
    } catch (e) { styleBtn.disabled = false; notify('画风保存失败：' + e.message); }
  };
  const modelSel = document.getElementById('manjuTextModel');
  if (modelSel) modelSel.onchange = async () => {
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/settings',
        { method: 'PUT', body: JSON.stringify({ text_provider: modelSel.value }) });
      d.text_provider = r.text_provider; d.suite = r.suite; d.llm_model = r.llm_model;
      notify(r.message);
      if (typeof reload === 'function') reload();
      _paintManjuAdapt();
    } catch (e) {
      notify('文本模型切换失败：' + e.message);
      _paintManjuAdapt();
    }
  };
  const genBtn = document.getElementById('manjuGenBtn');
  if (genBtn) genBtn.onclick = () => _manjuGenerate(genBtn, false);
  const contBtn = document.getElementById('manjuContinueBtn');
  if (contBtn) contBtn.onclick = () => _manjuGenerate(contBtn, true);
  const ep = _manjuAdaptEp();
  const file = document.getElementById('manjuAdaptFile');
  if (file) file.onchange = () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (!/\.(txt|md)$/i.test(f.name)) {
      _manjuDocStatus('只支持 txt/md 文件，未读取「' + f.name + '」', true); file.value = ''; return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const ta = document.getElementById('manjuAdaptText');
      if (ta) ta.value = String(reader.result || '');
      _manjuDocStatus('已读入「' + f.name + '」，先点解析预览再保存');
    };
    reader.onerror = () => _manjuDocStatus('读取文件失败，请重试或直接粘贴', true);
    reader.readAsText(f, 'utf-8');
  };
  const previewBtn = document.getElementById('manjuPreviewBtn');
  if (previewBtn && ep) previewBtn.onclick = async () => {
    const ta = document.getElementById('manjuAdaptText');
    previewBtn.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/preview',
        { method: 'POST', body: JSON.stringify({ text: ta ? ta.value : '' }) });
      const box = document.getElementById('manjuPreviewBox');
      if (box) box.innerHTML = '解析预览：' + r.scenes + ' 场 · 台词 ' +
        r.dialogue_lines + ' 句 · 人物表 ' + (r.has_character_table
          ? r.characters + ' 人（' + esc((r.character_names || []).join('、')) + '）' : '无') +
        (r.blockers && r.blockers.length
          ? '<br><span style="color:#ff9d94">不可保存：' + r.blockers.map(esc).join('；') + '</span>'
          : '<br>可保存' + (r.validation_ok ? '，校验通过' : '（校验未过，存为未完成草稿）')) +
        (r.errors && r.errors.length ? '<br>' + r.errors.map(esc).join('<br>') : '');
    } catch (e) { _manjuDocStatus('解析预览失败：' + e.message, true); }
    previewBtn.disabled = false;
  };
  const saveBtn = document.getElementById('manjuSaveDocBtn');
  if (saveBtn && ep) saveBtn.onclick = async () => {
    const ta = document.getElementById('manjuAdaptText');
    saveBtn.disabled = true;
    try {
      await _manjuSaveInstruction();
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/adapt/' + ep.episode + '/doc',
        { method: 'PUT', body: JSON.stringify({
            text: ta ? ta.value : '', expected_mtime: ep.doc_mtime || null }) });
      delete _manjuAdapt.edits[_manjuAdapt.pid + ':' + ep.episode];
      notify(r.message);
      await _loadManjuAdapt();
      if (typeof reload === 'function') reload();
    } catch (e) { saveBtn.disabled = false; _manjuDocStatus('保存失败：' + e.message, true); }
  };
  const charBtn = document.getElementById('manjuCharBtn');
  if (charBtn) charBtn.onclick = async () => {
    const ta = document.getElementById('manjuCharText');
    charBtn.disabled = true;
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/character-table',
        { method: 'PUT', body: JSON.stringify({ text: ta ? ta.value : '' }) });
      d.character_table = r.character_table;
      notify(r.message);
      _paintManjuAdapt();
    } catch (e) {
      charBtn.disabled = false;
      const el = document.getElementById('manjuCharStatus');
      if (el) { el.textContent = '保存失败：' + e.message; el.style.color = '#ff9d94'; }
      notify('共享人物表保存失败：' + e.message);
    }
  };
  _bindManjuRewrite(_manjuAdaptEp(), d);
}
window._loadManjuAdapt = _loadManjuAdapt;  // ②加载失败重试按钮 onclick 全局可达

/* ------------------------------------------------ ③段提示词
   选中集逐集独立：②改编稿→段提示词（5–28秒/段、台词逐句完整保留、
   时长随台词量与情绪语速浮动、总时长是结果不是配额）；
   生成复用通用 runStage（stage=manju-segments，确认/取消/SSE/
   Muse队列/付费闸门同②）；手动保存先解析预览、解析不到拒绝保存。 */
let _manjuSeg = { pid: null, data: null, ep: null, edits: {}, instrEdits: {}, model: null };

function s3ManjuNew(p) {
  setTimeout(() => _loadManjuSeg(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>③ 段提示词 <span class="r">选中集逐集分段 · 5–28秒/段 · 台词逐句完整保留</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">每集按②改编稿独立分段：台词逐句完整保留原文原句' +
    '（只在自然停顿处拆段），段时长随台词量与情绪语速在 5–28 秒浮动，不为凑总时长放慢或压缩台词；' +
    '缺句/超段长不标完成，给缺失清单续写只补缺失。②未完成的集不能生成，先回②完成改编。</div>' +
    '<div id="manjuSegBox"><div class="hint">加载③状态…</div></div>' +
    '</div></div></div>';
}

async function _loadManjuSeg() {
  const box = document.getElementById('manjuSegBox');
  if (!box || !PID) return;
  const pid = PID;
  const base = '/api/projects/' + encodeURIComponent(pid) + '/manju/';
  // segments 契约不含模型字段：模型选择器复用②的 adapt 数据与 settings
  const [segRes, adaptRes] = await Promise.allSettled([
    api(base + 'segments'), api(base + 'adapt')]);
  if (PID !== pid) return;   // 已切项目，旧数据不渲染到新项目
  if (segRes.status !== 'fulfilled') {
    box.innerHTML = '<div class="hint" style="color:#ff9d94">加载失败：' +
      esc(segRes.reason && segRes.reason.message || segRes.reason) +
      ' <button class="btn btn-ghost btn-sm" onclick="_loadManjuSeg()">重试</button></div>';
    return;
  }
  const data = segRes.value;
  const adapt = adaptRes.status === 'fulfilled' ? adaptRes.value : null;
  if (_manjuSeg.pid !== pid)
    _manjuSeg = { pid, data, ep: null, edits: {}, instrEdits: {}, model: null };
  _manjuSeg.data = data;
  _manjuSeg.model = (data.text_models || data.suite)
    ? { suite: data.suite, text_provider: data.text_provider,
        llm_model: data.llm_model, text_models: data.text_models || [] }
    : adapt ? { suite: adapt.suite, text_provider: adapt.text_provider,
        llm_model: adapt.llm_model, text_models: adapt.text_models || [] }
    : null;
  // adapt_status 缺失时用②状态兜底（done=complete），不猜完成
  (data.episodes || []).forEach(e => {
    if (!e.adapt_status && adapt) {
      const a = (adapt.episodes || []).find(x => x.episode === e.episode);
      if (a) e.adapt_status = a.status === 'done' ? 'complete' : 'incomplete';
    }
  });
  if (!_manjuSeg.ep || !(data.selected_episodes || []).includes(_manjuSeg.ep))
    _manjuSeg.ep = (data.selected_episodes || [])[0] || null;
  _paintManjuSeg();
}

function _manjuSegEp() {
  const d = _manjuSeg.data || {};
  return (d.episodes || []).find(e => e.episode === _manjuSeg.ep) || null;
}
function _manjuSegEpId(e) {
  return e.ep || ('EP' + String(e.episode).padStart(3, '0'));
}
function _manjuSegStatusLabel(e) {
  return { not_started: '未生成', incomplete: '未完成',
           complete: '已完成', stale: '已过期' }[e.status] || e.status || '未生成';
}
function _manjuSegItemText(m) {
  if (m == null) return '';
  if (typeof m === 'string') return m;
  if (m.speaker || m.text) return (m.speaker ? m.speaker + '：' : '') + (m.text || '');
  return m.message || m.detail || m.reason || JSON.stringify(m);
}
function _manjuSegCostRange(ep, continueMode) {
  const est = ep.estimate || {};
  if (est.cost_min_yuan != null && est.cost_max_yuan != null)
    return '¥' + Number(est.cost_min_yuan).toFixed(2) + '–' +
      Number(est.cost_max_yuan).toFixed(2) + '（后端估算）';
  const plan = ep.plan || {};
  let segs = Number(plan.segment_count || ep.segment_count || 0);
  const dlg = ep.dialogue || {};
  if (continueMode && dlg.total && (dlg.missing || []).length)
    segs = Math.max(1, Math.round(segs * dlg.missing.length / dlg.total));
  const lo = Math.max(0.05, segs * 0.01), hi = Math.max(0.15, segs * 0.05);
  return '¥' + lo.toFixed(2) + '–' + hi.toFixed(2) +
    '（前端粗估：按预估段数×每段文本量折算，非平台报价）';
}
/* 步条③完成态与③实际状态一致：全部选中集 complete 才打勾，任一 stale 标过期 */
function _syncManjuSegStepBar(eps) {
  const sts = document.querySelectorAll('.steps .st');
  const el = sts && sts[2];
  if (!el || !eps.length) return;
  const allDone = eps.every(e => e.status === 'complete');
  const anyStale = eps.some(e => e.status === 'stale');
  const n = el.querySelector('.n');
  if (n) n.textContent = allDone ? '✓' : '3';
  el.classList.toggle('done', allDone && !el.classList.contains('on'));
  let tag = el.querySelector('[data-manju-seg-stale]');
  if (anyStale && !tag) {
    tag = document.createElement('span');
    tag.setAttribute('data-manju-seg-stale', '1');
    tag.style.cssText = 'color:#f5b301;font-weight:700';
    tag.textContent = '●过期';
    el.appendChild(tag);
  } else if (!anyStale && tag) tag.remove();
  if (anyStale) {
    const reasons = eps.filter(e => e.status === 'stale')
      .map(e => _manjuSegEpId(e) + '：' + (e.stale_reason || '上游已变更'));
    el.title = '已过期需重生：' + reasons.join('；');
  }
}

function _paintManjuSeg() {
  const box = document.getElementById('manjuSegBox');
  const d = _manjuSeg.data;
  if (!box || !d) return;
  const eps = d.episodes || [];
  if (!eps.length) {
    box.innerHTML = '<div class="hint" style="line-height:1.8">尚未勾选集：先回①保存原文、' +
      '完成分集规划并勾选 1–2 集，再经②改编后到③分段（未选集不进入后续步骤）。</div>' +
      '<div class="btn-row" style="margin-top:10px">' +
      '<button class="btn btn-primary btn-sm" onclick="jump(\'manju\',1)">← 回①勾选集</button></div>';
    return;
  }
  _syncManjuSegStepBar(eps);
  const ep = _manjuSegEp();
  const model = _manjuSeg.model;
  const isMuse = model && model.suite === 'muse';
  let h = '';
  // 文本模型：与②同一选择器/settings，标注实际模型
  h += '<div class="field-label">文本模型（③分段实际使用，与②同一设置）</div>' +
    '<div class="btn-row" style="align-items:center;gap:8px">' +
    (model
      ? '<select class="input" id="manjuSegTextModel" style="max-width:340px">' +
        (model.text_models || []).map(m =>
          '<option value="' + esc(m.id) + '"' +
          (!isMuse && model.text_provider === m.id ? ' selected' : '') + '>' +
          esc(m.label) + '</option>').join('') +
        '<option value="muse"' + (isMuse ? ' selected' : '') +
        '>Muse · ¥0（半自动队列）</option></select>' +
        '<span class="hint" style="margin:0" id="manjuSegModelStatus">' +
        (isMuse ? '当前：Muse ¥0，建任务后巡检回写、回本页确认'
          : '当前：' + esc(model.llm_model || '') + '（失败自动切兜底并在日志明示）') +
        '</span>'
      : '<span class="hint" style="margin:0;color:#ff9d94">模型信息加载失败，生成已禁用，' +
        '<button class="btn btn-ghost btn-sm" onclick="_loadManjuSeg()">重试加载</button></span>') +
    '</div>';
  // 逐集 tab（只显示勾选集）：状态 + 段数/总秒（带单位）+ 台词覆盖句数
  h += '<div class="btn-row" style="gap:8px;margin-top:14px">' + eps.map(e => {
    const dlg = e.dialogue || {};
    return '<button class="btn btn-sm ' + (e.episode === _manjuSeg.ep
      ? 'btn-primary' : 'btn-ghost') + '" data-manju-seg-ep="' + e.episode + '">' +
      esc(_manjuSegEpId(e)) + (e.title ? ' · ' + esc(e.title) : '') + ' · ' +
      esc(_manjuSegStatusLabel(e)) + ' · ' + (e.segment_count || 0) + '段·共' +
      Math.round(e.total_seconds || 0) + '秒 · 台词 ' + (dlg.covered || 0) + '/' +
      (dlg.total || 0) + '句</button>';
  }).join('') + '</div>';
  if (ep) {
    const epId = _manjuSegEpId(ep);
    const dlg = ep.dialogue || {};
    const missing = dlg.missing || [];
    const plan = ep.plan || null;
    const adaptDone = ep.adapt_status === 'complete';
    const canContinue = adaptDone && ep.status === 'incomplete' && missing.length > 0;
    const recoverBtns = () =>
      (canContinue
        ? '<button class="btn btn-ghost btn-sm" data-manju-seg-action="continue">续写补齐</button>' : '') +
      '<button class="btn btn-ghost btn-sm" data-manju-seg-action="back2">回②改编剧本</button>' +
      '<button class="btn btn-ghost btn-sm" data-manju-seg-action="edit">手动编辑</button>';
    h += '<div class="hint" style="margin-top:8px">' + esc(epId) + ' 状态：<b>' +
      esc(_manjuSegStatusLabel(ep)) + '</b> · ' + (ep.segment_count || 0) + '段·共' +
      Math.round(ep.total_seconds || 0) + '秒 · 台词覆盖 ' + (dlg.covered || 0) + '/' +
      (dlg.total || 0) + '句' +
      (plan ? ' · 系统预估 ' + (plan.segment_count || 0) + '段·共' +
        Math.round(plan.total_seconds || 0) + '秒·台词 ' + (plan.dialogue_count || 0) + '句'
        : ' · 暂无系统预估（②完成后按台词量规划）') + '</div>';
    if (ep.status === 'stale')
      h += '<div class="hint" style="margin-top:6px;color:#ffd08a">⚠ 已过期：' +
        esc(ep.stale_reason || '上游（②改编/画风）已变更，段提示词仍是旧版本') +
        '。重新生成按最新②分段，旧段保留到新结果落盘。</div>';
    if (!adaptDone)
      h += '<div class="hint" style="margin-top:6px;line-height:1.8;color:#ffd08a">' +
        '⚠ ' + esc(epId) + ' 的②改编剧本尚未完成（adapt_status=' +
        esc(ep.adapt_status || '未知') + '），③不能生成：先回②完成改编' +
        '（台词覆盖校验通过）再来分段。</div>' +
        '<div class="btn-row" style="margin-top:6px">' +
        '<button class="btn btn-primary btn-sm" onclick="jump(\'manju\',2)">← 回②完成改编</button></div>';
    // 警告横幅：逐条 + 每条恢复入口
    (ep.warnings || []).forEach(w => {
      h += '<div class="hint" style="margin-top:6px;line-height:1.7">⚠ ' +
        esc(_manjuSegItemText(w)) +
        ' <span class="btn-row" style="display:inline-flex;gap:6px;vertical-align:middle">' +
        recoverBtns() + '</span></div>';
    });
    if (missing.length) {
      h += '<div class="field-label" style="margin-top:12px">缺失台词 ' + missing.length +
        ' 句（未覆盖，不标完成）</div>' +
        '<div style="display:flex;flex-direction:column;gap:4px">' + missing.map(m =>
          '<div class="hint" style="margin:0;line-height:1.6">· ' + esc(_manjuSegItemText(m)) +
          ' <span class="btn-row" style="display:inline-flex;gap:6px;vertical-align:middle">' +
          recoverBtns() + '</span></div>').join('') + '</div>';
    }
    const key = _manjuSeg.pid + ':' + ep.episode;
    const instrText = _manjuSeg.instrEdits[key] !== undefined
      ? _manjuSeg.instrEdits[key] : (ep.instruction || '');
    h += '<div class="field-label" style="margin-top:12px">修改意见（最高优先级硬约束，按集保存）</div>' +
      '<textarea class="input" id="manjuSegInstruction" spellcheck="false" ' +
      'placeholder="如：打斗场拆细一点；与台词逐句保留/5–28秒冲突时以本意见为准并在稿中注明" ' +
      'style="width:100%;box-sizing:border-box;min-height:56px;padding:10px 12px;font-size:13px;line-height:1.6">' +
      esc(instrText) + '</textarea>' +
      '<div class="btn-row" style="align-items:center;gap:8px;margin-top:6px">' +
      '<button class="btn btn-ghost btn-sm" id="manjuSegSaveInstructionBtn">保存修改意见（按集）</button>' +
      '<span class="hint" id="manjuSegInstrStatus" style="margin:0">' +
      (ep.instruction ? '已保存（本集）：' + esc(ep.instruction) : '本集尚未保存修改意见') +
      '</span></div>';
    const genDisabled = !adaptDone || !model;
    const genReason = !adaptDone ? '②未完成，生成禁用：先回②完成改编'
      : !model ? '模型信息未加载，生成禁用：重试加载' : '';
    h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
      '<button class="btn btn-primary btn-sm" id="manjuSegGenBtn"' +
      (genDisabled ? ' disabled title="' + esc(genReason) + '"' : '') + '>' +
      ((ep.segment_count || ep.doc) ? '重新生成' : '生成') + esc(epId) + '段提示词</button>' +
      (canContinue
        ? '<button class="btn btn-ghost btn-sm" id="manjuSegContinueBtn">续写补齐（只补缺失）</button>' : '') +
      '<span class="hint" style="margin:0">' +
      (genReason ? esc(genReason) + '；'
        : isMuse ? 'Muse ¥0：建任务巡检回写，确认时校验台词覆盖；'
        : '预计费用 ' + _manjuSegCostRange(ep, false) +
          '，实际扣费平台流水为准，超¥5/单输入超20万token熔断暂停；') +
      '生成中可取消，已落盘不回滚</span></div>';
    // 手动查看/编辑/粘贴/上传：保存前解析预览，解析不到拒绝（无强制保存）
    const editText = _manjuSeg.edits[key] !== undefined
      ? _manjuSeg.edits[key] : (ep.doc || '');
    h += '<div class="field-label" style="margin-top:14px">' + esc(epId) +
      ' 段提示词（可编辑/粘贴/上传 txt/md，保存前先解析预览）</div>' +
      '<textarea class="input" id="manjuSegText" spellcheck="false" ' +
      'placeholder="生成后显示全文；也可手动粘贴/上传段提示词。段标题格式如「## 段1｜开场（0:00-0:12，12秒）」，每段含台词原句" ' +
      'style="width:100%;box-sizing:border-box;min-height:320px;max-height:60vh;overflow-y:auto;' +
      'padding:12px 14px;font-size:13px;line-height:1.7;white-space:pre-wrap">' +
      esc(editText) + '</textarea>' +
      '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
      '<input type="file" id="manjuSegFile" accept=".txt,.md,text/plain,text/markdown">' +
      '<button class="btn btn-ghost btn-sm" id="manjuSegPreviewBtn">解析预览</button>' +
      '<button class="btn btn-primary btn-sm" id="manjuSegSaveBtn">保存段提示词（免费）</button>' +
      '<span class="hint" id="manjuSegDocStatus" style="margin:0"></span></div>' +
      '<div class="hint" id="manjuSegPreviewBox" style="margin-top:6px;line-height:1.7"></div>';
  }
  h += '<div class="btn-row" style="gap:8px;margin-top:16px">' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',2)">← 回②改编剧本</button>' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',4)">④设定图 →</button></div>';
  box.innerHTML = h;
  _bindManjuSeg();
}

function _manjuSegDocStatus(msg, isErr) {
  const el = document.getElementById('manjuSegDocStatus');
  if (el) { el.textContent = msg || ''; el.style.color = isErr ? '#ff9d94' : ''; }
  if (msg) notify(msg);
}
function _stashManjuSegEdits() {
  const ep = _manjuSegEp();
  if (!ep || _manjuSeg.pid !== PID) return;
  const key = _manjuSeg.pid + ':' + ep.episode;
  const ta = document.getElementById('manjuSegText');
  if (ta) _manjuSeg.edits[key] = ta.value;
  const ins = document.getElementById('manjuSegInstruction');
  if (ins) _manjuSeg.instrEdits[key] = ins.value;
}

async function _manjuSegSaveInstruction() {
  const ep = _manjuSegEp();
  const ta = document.getElementById('manjuSegInstruction');
  if (!ep || !ta || _manjuSeg.pid !== PID) return '';
  const instruction = ta.value.trim();
  if (instruction !== (ep.instruction || '')) {
    await api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/segments/' + ep.episode + '/instruction',
      { method: 'PUT', body: JSON.stringify({ instruction }) });
    ep.instruction = instruction;
  }
  delete _manjuSeg.instrEdits[_manjuSeg.pid + ':' + ep.episode];
  const el = document.getElementById('manjuSegInstrStatus');
  if (el) el.textContent = instruction
    ? '已保存（本集）：' + instruction : '本集尚未保存修改意见';
  return instruction;
}

async function _manjuSegGenerate(btn, continueMode) {
  const ep = _manjuSegEp();
  const model = _manjuSeg.model;
  if (!ep || !btn || _manjuSeg.pid !== PID) return;
  if (ep.adapt_status !== 'complete') {
    _manjuSegDocStatus('②改编未完成，不能生成③：先回②完成改编', true); return;
  }
  if (!model) { _manjuSegDocStatus('模型信息未加载，不能生成：重试加载', true); return; }
  let instruction = '';
  try { instruction = await _manjuSegSaveInstruction(); }
  catch (e) { _manjuSegDocStatus('修改意见保存失败：' + e.message, true); return; }
  const epId = _manjuSegEpId(ep);
  const dlg = ep.dialogue || {};
  const missing = dlg.missing || [];
  const plan = ep.plan || {};
  const isMuse = model.suite === 'muse';
  const lines = [
    '集：' + epId + (ep.title ? ' · ' + ep.title : '') + '（逐集独立，不影响其它集）',
    '模型：' + (isMuse ? 'Muse ¥0 半自动队列（建任务巡检回写，确认时校验）'
      : (model.llm_model || '文本 API') + '（失败自动切兜底并明示）'),
    '台词：' + (plan.dialogue_count != null ? plan.dialogue_count : (dlg.total || 0)) +
      ' 句，逐句完整保留原文原句，只在自然停顿处拆段',
    '预估：' + (plan.segment_count || 0) + '段·共' +
      Math.round(plan.total_seconds || 0) + '秒（5–28秒/段，时长随台词量与情绪语速浮动，' +
      '总时长是结果不是配额；实际以生成校验为准）',
    '校验：缺句/超段长不标完成，给缺失清单续写只补缺失',
  ];
  if (instruction) lines.push('修改意见（最高优先级）：' + instruction);
  if (continueMode) {
    lines.push('续写模式：只补缺失台词 ' + missing.length +
      ' 句对应的段，已落盘原样保留、禁止整篇覆盖');
    lines.push(isMuse ? '预计追加费用：¥0（Muse 半自动）'
      : '预计追加费用：' + _manjuSegCostRange(ep, true) +
        '，按缺失量计 token；单阶段估算超¥5或单次输入超20万token费用熔断暂停明示');
  } else {
    lines.push(isMuse ? '预计费用：¥0（Muse 半自动）'
      : '预计费用区间：' + _manjuSegCostRange(ep, false) +
        '；多轮往返另计，实际扣费平台流水为准；' +
        '单阶段估算超¥5或单次输入超20万token费用熔断暂停确认');
    if (ep.segment_count || ep.doc)
      lines.push('⚠ 已有段提示词（' + (ep.segment_count || 0) + '段·共' +
        Math.round(ep.total_seconds || 0) + '秒）：重新生成将覆盖' +
        (ep.status === 'stale' ? '（当前已过期：' + (ep.stale_reason || '上游已变更') + '）' : '') +
        '，取消不回滚已落盘');
  }
  const ok = await appConfirm({
    icon: isMuse ? '🟣' : '✨',
    title: (continueMode ? '续写补齐' : (ep.segment_count || ep.doc)
      ? '重新生成' : '生成') + epId + '段提示词',
    sub: isMuse ? 'Muse 任务 · ¥0' : '文本 API 生成 · 按 token 计费',
    message: lines.join('\n'),
    okText: isMuse ? '建 Muse 任务' : '确认生成',
    cancelText: '先不生成', danger: !!(ep.segment_count || ep.doc) && !continueMode });
  if (!ok) { notify('已取消，未触发生成'); return; }
  const runInstruction = continueMode
    ? '续写补齐：只补缺失台词对应的段，禁止重写已有段。缺失台词：' +
      missing.map(_manjuSegItemText).join(' / ') +
      (instruction ? '\n修改意见：' + instruction : '')
    : instruction;
  await runStage('manju-segments', '③段提示词 ' + epId, btn,
    { ep: epId, instruction: runInstruction, skipConfirm: true });
  delete _manjuSeg.edits[_manjuSeg.pid + ':' + ep.episode];
  _loadManjuSeg();
}

function _paintManjuSegPreview(r) {
  const box = document.getElementById('manjuSegPreviewBox');
  if (!box) return;
  const dlg = r.dialogue || {};
  const missing = dlg.missing || [];
  let h = '解析预览：' + (r.segment_count || 0) + '段·共' +
    Math.round(r.total_seconds || 0) + '秒 · 台词覆盖 ' + (dlg.covered || 0) + '/' +
    (dlg.total || 0) + '句' +
    (missing.length ? ' · 缺 ' + missing.length + ' 句' : '');
  if (r.can_save) h += '<br>✅ 可保存' +
    (missing.length ? '（台词未全覆盖，存为未完成，可续写补齐）' : '，台词全覆盖');
  else h += '<br><span style="color:#ff9d94">⛔ 解析不到段落/不可保存，已拒绝保存' +
    '（无强制保存）：段标题格式如「## 段1｜开场（0:00-0:12，12秒）」，每段 5–28 秒并含台词原句，' +
    '改好格式后重新解析预览。</span>';
  if (r.diagnosis) h += '<br>诊断：' + esc(_manjuSegItemText(r.diagnosis));
  (r.errors || []).forEach(e => { h += '<br><span style="color:#ff9d94">' +
    esc(_manjuSegItemText(e)) + '</span>'; });
  (r.warnings || []).forEach(w => { h += '<br>⚠ ' + esc(_manjuSegItemText(w)); });
  if (missing.length) h += '<br>缺失台词：' +
    missing.map(m => esc(_manjuSegItemText(m))).join(' / ');
  box.innerHTML = h;
}

async function _manjuSegPreview() {
  const ep = _manjuSegEp();
  const ta = document.getElementById('manjuSegText');
  if (!ep || _manjuSeg.pid !== PID) return null;
  const r = await api('/api/projects/' + encodeURIComponent(PID) +
    '/manju/segments/' + ep.episode + '/preview',
    { method: 'POST', body: JSON.stringify({ text: ta ? ta.value : '' }) });
  _paintManjuSegPreview(r);
  return r;
}

function _bindManjuSeg() {
  document.querySelectorAll('[data-manju-seg-ep]').forEach(b => b.onclick = () => {
    _stashManjuSegEdits();   // 编辑绑定项目+集，切换不串
    _manjuSeg.ep = Number(b.dataset.manjuSegEp);
    _paintManjuSeg();
  });
  document.querySelectorAll('[data-manju-seg-action]').forEach(b => b.onclick = () => {
    const act = b.dataset.manjuSegAction;
    if (act === 'back2') jump('manju', 2);
    else if (act === 'edit') {
      const ta = document.getElementById('manjuSegText');
      if (ta) { ta.scrollIntoView({ block: 'center' }); ta.focus(); }
    } else if (act === 'continue') _manjuSegGenerate(b, true);
  });
  const modelSel = document.getElementById('manjuSegTextModel');
  if (modelSel) modelSel.onchange = async () => {
    _stashManjuSegEdits();
    try {
      const r = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/settings',
        { method: 'PUT', body: JSON.stringify({ text_provider: modelSel.value }) });
      _manjuSeg.model = { suite: r.suite, text_provider: r.text_provider,
        llm_model: r.llm_model, text_models: (_manjuSeg.model || {}).text_models || [] };
      notify(r.message);
      if (typeof reload === 'function') reload();
      _paintManjuSeg();
    } catch (e) {
      notify('文本模型切换失败：' + e.message);
      _paintManjuSeg();
    }
  };
  const instrBtn = document.getElementById('manjuSegSaveInstructionBtn');
  if (instrBtn) instrBtn.onclick = async () => {
    instrBtn.disabled = true;
    try {
      await _manjuSegSaveInstruction();
      notify('修改意见已按集保存');
    } catch (e) { _manjuSegDocStatus('修改意见保存失败：' + e.message, true); }
    instrBtn.disabled = false;
  };
  const genBtn = document.getElementById('manjuSegGenBtn');
  if (genBtn && !genBtn.disabled) genBtn.onclick = () => _manjuSegGenerate(genBtn, false);
  const contBtn = document.getElementById('manjuSegContinueBtn');
  if (contBtn) contBtn.onclick = () => _manjuSegGenerate(contBtn, true);
  const ep = _manjuSegEp();
  const file = document.getElementById('manjuSegFile');
  if (file) file.onchange = () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (!/\.(txt|md)$/i.test(f.name)) {
      _manjuSegDocStatus('只支持 txt/md 文件，未读取「' + f.name + '」', true);
      file.value = ''; return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const ta = document.getElementById('manjuSegText');
      if (ta) ta.value = String(reader.result || '');
      _manjuSegDocStatus('已读入「' + f.name + '」，先点解析预览再保存');
    };
    reader.onerror = () => _manjuSegDocStatus('读取文件失败，请重试或直接粘贴', true);
    reader.readAsText(f, 'utf-8');
  };
  const previewBtn = document.getElementById('manjuSegPreviewBtn');
  if (previewBtn && ep) previewBtn.onclick = async () => {
    previewBtn.disabled = true;
    try { await _manjuSegPreview(); }
    catch (e) { _manjuSegDocStatus('解析预览失败：' + e.message, true); }
    previewBtn.disabled = false;
  };
  const saveBtn = document.getElementById('manjuSegSaveBtn');
  if (saveBtn && ep) saveBtn.onclick = async () => {
    const ta = document.getElementById('manjuSegText');
    saveBtn.disabled = true;
    try {
      await _manjuSegSaveInstruction();
      const r = await _manjuSegPreview();   // 保存前必先解析预览
      if (!r || !r.can_save) {
        saveBtn.disabled = false;
        _manjuSegDocStatus('不可保存，已拒绝保存（无强制保存），见上方诊断/错误改后重试', true);
        return;
      }
      const saved = await api('/api/projects/' + encodeURIComponent(PID) +
        '/manju/segments/' + ep.episode + '/doc',
        { method: 'PUT', body: JSON.stringify({
            text: ta ? ta.value : '', expected_mtime: ep.mtime || null }) });
      delete _manjuSeg.edits[_manjuSeg.pid + ':' + ep.episode];
      notify(saved.message || '段提示词已保存');
      await _loadManjuSeg();
      if (typeof reload === 'function') reload();
    } catch (e) { saveBtn.disabled = false; _manjuSegDocStatus('保存失败：' + e.message, true); }
  };
}
window._loadManjuSeg = _loadManjuSeg;  // ③加载失败重试按钮 onclick 全局可达

/* ------------------------------------------------ ④设定图（第3步）
   项目级共享资产：选中集③合并解析汇总，落项目级 设定图/（文件名=
   资产ID供⑤挂载），同文件跨集一张卡；主列表只显当前集③引用，
   其他选中集引用折叠单列不计当前集缺图；人物表用项目级共享
   人物表.md 驱动；无产品图/产品使用图（③引用则警告排除）。
   卡片/双框确认框/批量/上传/素材库/进度与商品④共用
   paintPdAssetsBox（adapter-pd-assets.js），漫剧差异走参数。 */
let _manjuAssets = { pid: null, ep: null, data: null };

function s4ManjuNew(p) {
  setTimeout(() => _loadManjuAssets(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>④ 设定图 <span class="r">选中集共享资产 · 人物每造型一卡 · 无产品图</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">资产落项目级共享目录「设定图/」，' +
    '选中集③合并汇总：同文件跨集只一张卡，卡上标注引用集与引用段数；' +
    '主列表只显当前集③引用，其他选中集引用折叠在下方、不计当前集缺图。' +
    '人物表用全剧共享人物表（在②查看/编辑）；漫剧无产品图/产品使用图，' +
    '③若引用此类资产会被警告排除。通道只在生成确认框内选：' +
    'Seedream ¥0.12/张 或 Muse ¥0。</div>' +
    '<div id="manjuAssetsBox"><div class="hint">加载④设定图清单…</div></div>' +
    '</div></div></div>';
}

async function _loadManjuAssets(ep) {
  const box = document.getElementById('manjuAssetsBox');
  if (!box || !PID) return;
  const pid = PID;
  if (ep) _manjuAssets.ep = ep;
  const want = _manjuAssets.pid === pid ? _manjuAssets.ep : null;
  try {
    const d = await api('/api/projects/' + encodeURIComponent(pid) +
      '/manju/assets' + (want ? '?episode=' + want : ''));
    if (PID !== pid) return;   // 已切项目，旧数据不渲染到新项目
    _manjuAssets = { pid, ep: d.current_episode || want, data: d };
    _paintManjuAssets(box, d);
  } catch (e) {
    if (PID !== pid) return;
    box.innerHTML = '<div class="hint" style="color:#f0a0a0">④加载失败：' +
      esc(e.message) + '</div><div class="btn-row">' +
      '<button class="btn btn-primary btn-sm" onclick="_loadManjuAssets()">重试加载④</button></div>';
  }
}
window._loadManjuAssets = _loadManjuAssets;

function _manjuAssetsHeader(d) {
  const sel = d.selected_episodes || [];
  const cur = d.current_episode;
  const epBtns = sel.map(n => {
    const st = (Array.isArray(d.episode_states)
      ? d.episode_states.find(x => x.episode === n)
      : (d.episode_states || {})[String(n)]) || {};
    const segN = (d.episode_segment_counts || {})[String(n)];
    const label = 'EP' + String(n).padStart(3, '0') +
      (segN != null ? '（③' + segN + '段）' : '') +
      (st.status && st.status !== 'complete' ? '·③未完成' : '');
    return '<button class="btn btn-sm ' + (n === cur ? 'btn-primary' : 'btn-ghost') +
      '" data-manju-asset-ep="' + n + '">' + esc(label) + '</button>';
  }).join(' ');
  const warns = (d.warnings || []).map(w =>
    '<div class="hint" style="color:#e8c476;margin:6px 0;line-height:1.6">⚠ ' +
    esc(w) + '</div>').join('');
  const excl = (d.excluded_assets || []).length
    ? '<div class="hint" style="color:#f0a0a0;margin:6px 0;line-height:1.6">⛔ 已排除 ' +
      d.excluded_assets.length + ' 项产品类引用（漫剧无产品图/产品使用图）：' +
      esc(d.excluded_assets.map(a => a.file + '（' + a.name + '）').join('、')) +
      '。请回③把这类挂载改成人物/场景/道具或删掉。</div>' : '';
  return (sel.length
    ? '<div class="btn-row" style="margin:4px 0 8px;align-items:center">' +
      '<span class="hint">当前集（主列表口径）：</span>' + epBtns +
      '<span class="hint">共享目录：设定图/ · 已选 ' + sel.length +
      ' 集合并汇总 ' + (d.all_assets || []).length + ' 张卡</span></div>'
    : '') + warns + excl;
}

function _manjuOtherAssetsHtml(d) {
  const others = d.other_episode_assets || [];
  if (!others.length) return '';
  const missing = others.filter(a => !a.exists && !a.skipped).length;
  const cards = others.map(a =>
    '<div style="display:inline-block;vertical-align:top;width:150px;margin:4px;' +
    'border:1px solid #333;border-radius:8px;padding:6px">' +
    (a.exists && a.url
      ? '<img src="' + esc(a.url) + '" style="width:100%;height:84px;object-fit:contain;background:#111;border-radius:6px">'
      : '<div class="hint" style="height:84px;display:flex;align-items:center;justify-content:center">缺图</div>') +
    '<div style="font-size:12px;margin-top:4px">' + esc(a.name || a.file) + '</div>' +
    '<div class="hint" style="font-size:11px">' + esc(a.file) + '</div>' +
    '<div class="hint" style="font-size:11px;color:#8ab4ff">引用：' +
    esc((a.reference_episodes || []).map(r =>
      r.ep_id + ' ' + r.segment_count + '段').join(' · ')) + '</div></div>').join('');
  return '<details style="margin-top:12px"><summary class="hint" style="cursor:pointer">' +
    '其他选中集引用（' + others.length + ' 张，缺图 ' + missing +
    ' 张；不计当前集缺图、不进当前集批量，共享文件生成一次跨集复用）</summary>' +
    '<div class="hint" style="margin:6px 0">切到对应集（上方集按钮）即可在主列表生成/上传这些图。</div>' +
    '<div>' + cards + '</div></details>';
}

function _paintManjuAssets(box, d) {
  const cur = d.current_episode;
  const header = _manjuAssetsHeader(d);
  const footer = _manjuOtherAssetsHtml(d) +
    '<div class="btn-row" style="margin-top:12px">' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',3)">← 回③段提示词</button>' +
    '<button class="btn btn-primary btn-sm" onclick="jump(\'manju\',5)">⑤逐段生成 →</button>' +
    '<span class="hint">改④设定图后⑤对应段标图已更新，不清空已生成视频。</span></div>';
  const apiOpts = { base: '/manju/assets', qs: 'episode=' + cur };
  let emptyHtml = null;
  if (!(d.selected_episodes || []).length) {
    emptyHtml = '<div class="hint" style="line-height:1.8">' +
      esc(d.empty_reason || '尚未勾选集。') + '</div>' +
      '<div class="btn-row"><button class="btn btn-primary btn-sm" ' +
      'onclick="jump(\'manju\',1)">← 回①勾选集</button></div>';
  } else if (!d.assets.length) {
    emptyHtml = '<div class="hint" style="line-height:1.8">' +
      esc(d.empty_reason ||
        '当前集③还没有素材清单：先回③生成段提示词，再回本步生成设定图。') +
      '</div><div class="btn-row">' +
      '<button class="btn btn-primary btn-sm" id="pdGoStep3">去③生成/检查段提示词</button>' +
      '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',5)">⑤逐段生成 →</button></div>';
  }
  paintPdAssetsBox(box, d, {
    ep: 'EP' + String(cur || 1).padStart(3, '0'),
    studio: 'manju', scene: 'manju', apiOpts,
    reload: () => _loadManjuAssets(),
    fetchFresh: () => api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/assets?episode=' + cur),
    headerHtml: header, footerHtml: footer, emptyHtml,
    downloadZip: false,
    charTableOpts: { manju: true },
    charPromptsOpts: { charPromptsBase: '/manju/assets/character-prompts',
                       qs: 'episode=' + cur },
    batchScopeNote: '只生成当前集缺图，共享资产跨集复用',
    onGoStep3: () => jump('manju', 3),
    onPaint: (b) => {
      b.querySelectorAll('[data-manju-asset-ep]').forEach(btn =>
        btn.onclick = () => _loadManjuAssets(Number(btn.dataset.manjuAssetEp)));
      b.querySelectorAll('[data-manju-char-table]').forEach(btn =>
        btn.onclick = () => jump('manju', 2));
    },
  });
}

/* ------------------------------------------------ ⑤逐段生成（第4步·五步收官）
   逐集独立段卡：按当前集③段落挂载项目级共享设定图（出镜必挂
   对应造型、缺人物/场景图拦截、道具缺图降级文字确认），同场
   连续段尾帧衔接（上一段选定版尾帧作首帧，未选定明示等待）；
   通道只 Muse ¥0 + Seedance 2.5 480P（0.17积分/s 估算口径，
   平台流水为准）；生成缺失预览与提交同口径、状态不明段排除
   明示；版本/选版/批量下载/拼接逐集独立，改③不清空⑤。
   段卡整页与商品⑤共用 paintPdSegmentsBox，漫剧差异走参数。 */
let _manjuVideo = { pid: null, ep: null, data: null };

function s5ManjuNew(p) {
  setTimeout(() => _loadManjuVideo(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>⑤ 逐段生成 <span class="r">逐集独立段卡 · 共享设定图挂载 · 尾帧衔接</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">按当前集③段落逐段生成，挂载④项目级共享设定图' +
    '（同图跨集复用不重复计费）；同场连续段用上一段选定版尾帧作首帧，未选定明示等待。' +
    '通道只 Muse ¥0 与 Seedance 2.5 480P（RXMF-seedance2.5-flash，0.17积分/s 为估算口径、' +
    '实际扣费以平台流水为准；720P/旧模型拦截不收费），顶部模型选择器全步同步。' +
    '改③不清空⑤：对不上段保留显示并手动处理。</div>' +
    '<div class="btn-row" style="margin-bottom:8px"><button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',6)">📺 剧内独立广告（独立区，不占五步）</button></div>' +
    '<div id="manjuVideoBox"><div class="hint">加载⑤段卡…</div></div>' +
    '</div></div></div>';
}

async function _loadManjuVideo(ep) {
  const box = document.getElementById('manjuVideoBox');
  if (!box || !PID) return;
  const pid = PID;
  if (ep) _manjuVideo.ep = ep;
  const want = _manjuVideo.pid === pid ? _manjuVideo.ep : null;
  try {
    const d = await api('/api/projects/' + encodeURIComponent(pid) +
      '/manju/video/segments' + (want ? '?episode=' + want : ''));
    if (PID !== pid) return;   // 已切项目，旧数据不渲染到新项目
    _manjuVideo = { pid, ep: d.current_episode || want, data: d };
    _paintManjuVideo(box, d);
  } catch (e) {
    if (PID !== pid) return;
    box.innerHTML = '<div class="hint" style="color:#f0a0a0">⑤加载失败：' +
      esc(e.message) + '</div><div class="btn-row">' +
      '<button class="btn btn-primary btn-sm" onclick="_loadManjuVideo()">重试加载⑤</button></div>';
  }
}
window._loadManjuVideo = _loadManjuVideo;

function _manjuVideoHeader(d) {
  const sel = d.selected_episodes || [];
  const cur = d.current_episode;
  const states = Array.isArray(d.episode_states) ? d.episode_states : [];
  const epBtns = sel.map(n => {
    const st = states.find(x => x.episode === n) || {};
    const label = 'EP' + String(n).padStart(3, '0') +
      (st.status && st.status !== 'complete' ? '·③未完成' : '');
    return '<button class="btn btn-sm ' + (n === cur ? 'btn-primary' : 'btn-ghost') +
      '" data-manju-video-ep="' + n + '">' + esc(label) + '</button>';
  }).join(' ');
  return sel.length
    ? '<div class="btn-row" style="margin:4px 0 8px;align-items:center">' +
      '<span class="hint">当前集（段卡/版本/成片逐集独立）：</span>' + epBtns +
      '<span class="hint">设定图共享目录：' + esc(d.asset_home || '设定图') +
      '/ · 已选 ' + sel.length + ' 集</span></div>'
    : '';
}

function _paintManjuVideo(box, d) {
  const cur = d.current_episode;
  const header = _manjuVideoHeader(d);
  const footer = '<div class="btn-row" style="margin-top:12px">' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',4)">← 回④设定图</button>' +
    '<button class="btn btn-ghost btn-sm" onclick="jump(\'manju\',3)">回③段提示词</button>' +
    '<span class="hint">拼接/批量下载只认当前集选定版；改③保留已生成段。</span></div>';
  let emptyHtml = null;
  if (!(d.selected_episodes || []).length) {
    emptyHtml = '<div class="hint" style="line-height:1.8">' +
      esc(d.empty_reason || '尚未勾选集。') + '</div>' +
      '<div class="btn-row"><button class="btn btn-primary btn-sm" ' +
      'onclick="jump(\'manju\',1)">← 回①勾选集</button></div>';
  } else if (!d.segments.length && !(d.orphan_segments || []).length) {
    emptyHtml = '<div class="hint" style="line-height:1.8">' +
      esc(d.empty_reason ||
        '当前集还没有③段提示词：先回③生成段提示词，再回④补齐设定图，最后回⑤逐段生成。') +
      '</div><div class="btn-row">' +
      '<button class="btn btn-primary btn-sm" id="pdGoStep3">去③生成段提示词</button>' +
      '<button class="btn btn-ghost btn-sm" id="pdGoStep4">去④设定图</button></div>';
  }
  paintPdSegmentsBox(box, d, {
    ep: 'EP' + String(cur || 1).padStart(3, '0'),
    studio: 'manju', apiBase: '/manju/video',
    apiQs: '?episode=' + (cur || 1),
    hideResolution: true, repairFormat: false, syncDurations: false,
    reload: () => _loadManjuVideo(),
    fetchFresh: () => api('/api/projects/' + encodeURIComponent(PID) +
      '/manju/video/segments?episode=' + cur),
    headerHtml: header, footerHtml: footer, emptyHtml,
    onGoStep: n => jump('manju', n),
    onPaint: (b) => {
      b.querySelectorAll('[data-manju-video-ep]').forEach(btn =>
        btn.onclick = () => _loadManjuVideo(Number(btn.dataset.manjuVideoEp)));
    },
  });
}

// ------------------------------------------------ 剧内独立广告单元
// 独立区（内部 step=6，不进五步条/分集清单）：广告段组独立存在，
// 不改主线剧本/分集/已制作集；费用单独统计（广告 vs 正剧）。
let _manjuAds = { pid: '', data: null, adId: '', edits: {} };

function _adApi(path) {
  return '/api/projects/' + encodeURIComponent(_manjuAds.pid) + '/manju/ads' + path;
}
function _adCur() {
  const d = _manjuAds.data;
  if (!d || !d.ads.length) return null;
  return d.ads.find(a => a.id === _manjuAds.adId) || d.ads[0];
}
function _adEditKey(adId, doc) { return _manjuAds.pid + '|' + adId + '|' + doc; }

function sManjuAds(p) {
  const pid = p.id;
  _manjuAds = { pid, data: null, adId: _manjuAds.pid === pid ? _manjuAds.adId : '', edits: _manjuAds.edits || {} };
  setTimeout(() => _adLoad(), 0);
  return '<div class="ws"><div class="ws-main"><div id="manjuAdsRoot">' +
    '<div class="card"><h3>📺 剧内独立广告</h3>' +
    '<div class="hint">加载广告单元…</div></div></div></div></div>';
}

async function _adLoad(keepAdId) {
  const pid = _manjuAds.pid;
  try {
    const data = await api(_adApi(''));
    if (PID !== pid) return;
    _manjuAds.data = data;
    if (keepAdId) _manjuAds.adId = keepAdId;
    if (!_adCur() && data.ads.length) _manjuAds.adId = data.ads[0].id;
    _adPaint();
  } catch (e) {
    const root = document.getElementById('manjuAdsRoot');
    if (root) root.innerHTML = '<div class="card"><h3>📺 剧内独立广告</h3>' +
      '<div class="hint" style="color:#ff9d94">广告区加载失败：' + esc(e.message) +
      '</div><div class="btn-row"><button class="btn btn-ghost btn-sm" ' +
      'onclick="jump(\'manju\',6)">重试</button></div></div>';
  }
}

function _adPaint() {
  const root = document.getElementById('manjuAdsRoot');
  if (!root || !_manjuAds.data) return;
  const d = _manjuAds.data, ad = _adCur();
  const list = d.ads.map(a =>
    '<button class="btn btn-sm ' + (ad && a.id === ad.id ? 'btn-primary' : 'btn-ghost') +
    '" data-ad-pick="' + a.id + '">' + a.id + '「' + esc(a.name) + '」' +
    (a.segments.exists ? ' · ' + a.segments.segment_count + '段' : ' · 未出段') +
    (a.insert ? ' · 插入EP' + String(a.insert.episode).padStart(3, '0') +
      '段' + a.insert.after_segment + '后' : '') + '</button>').join(' ');
  let html = '<div class="card"><h3>📺 剧内独立广告（独立区，不占五步）</h3>' +
    '<div class="hint">广告段组独立存在：不改主线剧本/分集/已制作集，不进分集清单；' +
    '可指定插入某集某段之后（拼接生成单独含广告成片）或单独导出。' +
    '产品包装用上传原图绝不 AI 重绘；出镜人物复用共享人物表/④设定图保同脸；' +
    '费用单独统计（成本板分「广告」与「正剧」，估算、平台流水为准）。' +
    '文本模型：' + esc(d.text_model_label || '') + '；视频：Muse ¥0 / Seedance 2.5 · 480P。</div>' +
    '<div class="btn-row" style="flex-wrap:wrap">' + list +
    '<button class="btn btn-primary btn-sm" id="adNewBtn">＋ 新建广告单元</button>' +
    '<button class="btn btn-ghost btn-sm" id="adBack5">← 回⑤逐段生成</button></div>' +
    '<div id="adNewBox"></div>' +
    (d.ads.length ? '' : '<div class="hint" style="margin-top:8px">' +
      esc(d.empty_reason || '') + '</div>') + '</div>';
  if (ad) html += _adDetailHtml(ad, d);
  root.innerHTML = html;
  _adBind(ad, d);
}

function _adDetailHtml(ad, d) {
  const chars = (d.character_options || []).map(c => {
    const sel = (ad.characters || []).find(x => x.name === c.name);
    const looks = (c.looks || []).map(l =>
      '<option value="' + esc(l.look || '') + '"' +
      (sel && (sel.look || '') === (l.look || '') ? ' selected' : '') + '>' +
      esc(l.look || '默认造型') + (l.exists ? '' : '（缺设定图）') + '</option>').join('');
    return '<label style="display:inline-flex;gap:4px;align-items:center;margin:2px 10px 2px 0">' +
      '<input type="checkbox" data-ad-char="' + esc(c.name) + '"' + (sel ? ' checked' : '') + '> ' +
      esc(c.name) + (c.looks && c.looks.length > 1
        ? ' <select class="select" data-ad-look="' + esc(c.name) + '">' + looks + '</select>' : '') +
      (c.exists ? '' : ' <span style="color:#ffb86b">缺设定图，去④补齐</span>') + '</label>';
  }).join('') || '<span class="hint">共享人物表还没有人物：先到②确认人物表、④生成设定图，再回来选出镜人物（不静默替代）</span>';
  const dur = ad.duration || {};
  const imgState = (label, im) => '<div class="hint">' + label + '：' +
    (im && im.exists ? esc(im.file) + '（上传原图，sha256 ' +
      esc((im.sha256 || '').slice(0, 12)) + '…）' : '<span style="color:#ffb86b">未上传</span>') + '</div>';
  const draftBtn = (kind, label) => {
    const dr = (ad.drafts || {})[kind] || {};
    return dr.exists
      ? '<button class="btn btn-primary btn-sm" data-ad-draft="' + kind + '">' +
        label + '草稿已回写：预览确认生效</button>'
      : (dr.task ? '<span class="hint">' + label + ' Muse 任务 ' +
          esc(dr.task.id) + '（' + esc(dr.task.status) + '），巡检回写后刷新</span>' : '');
  };
  const copyEdit = _manjuAds.edits[_adEditKey(ad.id, 'copy')];
  const segEdit = _manjuAds.edits[_adEditKey(ad.id, 'segments')];
  return '<div class="card"><h3>' + ad.id + '「' + esc(ad.name) + '」</h3>' +
    '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px">' +
    '<label>广告名称<input class="input" id="adName" value="' + esc(ad.name) + '"></label>' +
    '<label>产品<input class="input" id="adProduct" value="' + esc(ad.product) + '" placeholder="如 丝瓜抹布"></label>' +
    '<label>卖点<input class="input" id="adSelling" value="' + esc(ad.selling_points) + '" placeholder="如 去油不伤手"></label>' +
    '<label>价格口径<input class="input" id="adPrice" value="' + esc(ad.price_text) + '" placeholder="如 9.9元3片（照此口径不改价）"></label>' +
    '<label>目标时长（秒，默认空）<input class="input" id="adTarget" type="number" min="1" value="' +
      (ad.target_seconds == null ? '' : ad.target_seconds) + '" placeholder="空=按文案实际"></label></div>' +
    '<div class="hint">时长来源：' + esc(dur.source_label || '') +
      (dur.warning ? ' <span style="color:#ffb86b">⚠ ' + esc(dur.warning) + '</span>' : '') + '</div>' +
    '<div style="margin:6px 0"><b>出镜人物</b>（共享人物表/设定图，造型可选）<br>' + chars + '</div>' +
    ((ad.character_state || []).filter(c => !c.exists).map(c =>
      '<div class="hint" style="color:#ffb86b">⚠ ' + esc(c.name) + (c.look || '') +
      ' 缺设定图（' + esc(c.file) + '）：<button class="btn btn-ghost btn-sm" data-ad-go4="1">去④补齐</button> 不静默替代造型</div>').join('')) +
    '<div class="btn-row"><button class="btn btn-primary btn-sm" id="adSaveBtn">保存广告设置</button>' +
    '<button class="btn btn-ghost btn-sm" id="adDeleteBtn" style="color:#ff9d94">删除广告单元…</button></div>' +
    '<hr><b>产品图 / 场景图（上传原图）</b>' +
    imgState('产品原图（包装锚点，绝不 AI 重绘）', ad.product_image) +
    imgState('广告场景图（段挂载场景）', ad.scene_image) +
    '<div class="btn-row"><button class="btn btn-ghost btn-sm" data-ad-upload="product">上传产品原图</button>' +
    '<button class="btn btn-ghost btn-sm" data-ad-upload="scene">上传广告场景图</button></div>' +
    '<hr><b>广告文案</b> <span class="hint">两路：灵感生成（' + esc(d.text_model_label || '') +
    '）或粘贴/上传文案解析预览；格式：#### 第1场｜场景名 + **人物**：（语气）台词</span>' +
    '<div class="btn-row"><input class="input" id="adInspiration" style="flex:1;min-width:200px" placeholder="灵感/要求（可选）：如 厨房去油对比，婆婆夸好用">' +
    '<select class="select" id="adTextProvider">' +
    (d.text_providers || []).map(pr => '<option value="' + pr.value + '"' +
      (pr.value === d.text_provider ? ' selected' : '') + '>' + esc(pr.label) + '</option>').join('') +
    '</select><button class="btn btn-primary btn-sm" id="adCopyGenBtn">灵感生成文案</button>' +
    draftBtn('copy', '文案') + '</div>' +
    '<textarea class="input" id="adCopyText" rows="8" style="width:100%" placeholder="粘贴广告文案（场标题+台词格式）">' +
    esc(copyEdit != null ? copyEdit : (ad.copy.text || '')) + '</textarea>' +
    '<div class="hint" id="adCopyState">' + (ad.copy.exists
      ? '已保存文案：' + ad.copy.preview.dialogue_count + ' 句台词、估算 ' +
        ad.copy.preview.estimated_seconds + ' 秒 / 约 ' + ad.copy.preview.planned_segments + ' 段（来源：' +
        esc(ad.copy.source || '') + '）' : '还没有文案') + '</div>' +
    '<div class="btn-row"><button class="btn btn-ghost btn-sm" id="adCopyPreviewBtn">解析预览</button>' +
    '<button class="btn btn-primary btn-sm" id="adCopySaveBtn">保存文案</button>' +
    '<button class="btn btn-ghost btn-sm" id="adCopyUploadBtn">上传文案文件</button></div>' +
    '<hr><b>广告段提示词</b> <span class="hint">复用③格式与校验：段长5–28秒跟台词量+情绪语速、台词逐句覆盖、每段必挂出镜人物造型+产品原图、图≤10/视频≤5/音频≤5；系统规划段分配，模型只填分镜</span>' +
    '<div class="btn-row"><button class="btn btn-primary btn-sm" id="adSegGenBtn">生成段提示词（' +
    esc(d.text_model_label || '') + '）</button>' + draftBtn('segments', '段提示词') + '</div>' +
    '<textarea class="input" id="adSegText" rows="8" style="width:100%" placeholder="段提示词（③格式，手动编辑/粘贴后解析预览再保存）">' +
    esc(segEdit != null ? segEdit : (ad.segments.text || '')) + '</textarea>' +
    '<div class="hint" id="adSegState">' + (ad.segments.exists
      ? '已保存：' + ad.segments.segment_count + ' 段 / ' + ad.segments.total_seconds + ' 秒' +
        ((ad.segments.errors || []).length ? '；⚠ ' + esc(ad.segments.errors.slice(0, 3).join('；')) : '；校验通过')
      : '还没有段提示词') + '</div>' +
    '<div class="btn-row"><button class="btn btn-ghost btn-sm" id="adSegPreviewBtn">解析预览</button>' +
    '<button class="btn btn-primary btn-sm" id="adSegSaveBtn">保存段提示词</button></div>' +
    '<hr><b>广告段生成</b> <span class="hint">复用⑤机制：Muse ¥0 / Seedance 2.5 · 480P，确认框明示广告段数/费用单独统计不混正剧</span>' +
    '<div id="adSegBox"><div class="hint">加载广告段卡…</div></div>' +
    '<hr><b>插入与导出</b>' +
    '<div class="hint">' + (ad.insert
      ? '插入点：EP' + String(ad.insert.episode).padStart(3, '0') + ' 段' +
        ad.insert.after_segment + ' 之后（仅记录，拼接时按序拼入）'
      : '未设插入点：可单独导出广告成片，或指定插入某集某段之后') +
      (ad.with_ad_splice ? '；含广告成片：' + esc(ad.with_ad_splice.path) : '') + '</div>' +
    '<div class="btn-row"><label>集 <input class="input" id="adInsEp" type="number" min="1" style="width:70px" value="' +
      (ad.insert ? ad.insert.episode : '') + '"></label>' +
    '<label>段后 <input class="input" id="adInsSeg" type="number" min="1" style="width:70px" value="' +
      (ad.insert ? ad.insert.after_segment : '') + '"></label>' +
    '<button class="btn btn-ghost btn-sm" id="adInsSaveBtn">保存插入点</button>' +
    '<button class="btn btn-ghost btn-sm" id="adInsClearBtn">清除插入点</button>' +
    '<button class="btn btn-primary btn-sm" id="adSpliceWithBtn">拼接含广告成片（单独文件）</button></div>' +
    '<div class="hint">单独导出广告成片/批量下载在上方段卡「拼接成片 / 批量下载选定版」（顺序命名）；含广告成片明示含广告版，不覆盖正剧成片。</div>' +
    '</div>';
}

function _adCollectChars(root) {
  const out = [];
  root.querySelectorAll('[data-ad-char]').forEach(cb => {
    if (!cb.checked) return;
    const look = root.querySelector('[data-ad-look="' + cb.dataset.adChar + '"]');
    out.push({ name: cb.dataset.adChar, look: look ? look.value : '' });
  });
  return out;
}

function _adBind(ad, d) {
  const root = document.getElementById('manjuAdsRoot');
  root.querySelectorAll('[data-ad-pick]').forEach(b => b.onclick = () => {
    _manjuAds.adId = b.dataset.adPick; _adPaint();
  });
  const back = root.querySelector('#adBack5');
  if (back) back.onclick = () => jump('manju', 5);
  const nb = root.querySelector('#adNewBtn');
  if (nb) nb.onclick = async () => {
    nb.disabled = true;
    try {
      const r = await api(_adApi(''), { method: 'POST', body: JSON.stringify({}) });
      notify(r.message);
      await _adLoad(r.ad.id);
    } catch (e) { notify('新建广告失败：' + e.message); nb.disabled = false; }
  };
  if (!ad) return;
  const adId = ad.id;
  const saveBtn = root.querySelector('#adSaveBtn');
  if (saveBtn) saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      const target = root.querySelector('#adTarget').value.trim();
      const r = await api(_adApi('/' + adId), { method: 'PUT', body: JSON.stringify({
        name: root.querySelector('#adName').value,
        product: root.querySelector('#adProduct').value,
        selling_points: root.querySelector('#adSelling').value,
        price_text: root.querySelector('#adPrice').value,
        target_seconds: target === '' ? null : Number(target),
        characters: _adCollectChars(root) }) });
      notify(r.message);
      await _adLoad(adId);
    } catch (e) { notify('保存失败：' + e.message); saveBtn.disabled = false; }
  };
  root.querySelectorAll('[data-ad-go4]').forEach(b => b.onclick = () => jump('manju', 4));
  const delBtn = root.querySelector('#adDeleteBtn');
  if (delBtn) delBtn.onclick = async () => {
    try {
      const imp = await api(_adApi('/' + adId + '/delete-impact'));
      const ok = await appConfirm({ icon: '🗑', title: '删除广告单元 ' + adId,
        message: imp.message, okText: '确认删除', danger: true });
      if (!ok) { notify('已取消删除'); return; }
      const r = await api(_adApi('/' + adId + '/delete'),
        { method: 'POST', body: JSON.stringify({ confirm: true }) });
      notify(r.message);
      _manjuAds.adId = '';
      await _adLoad();
    } catch (e) { notify('删除失败：' + e.message); }
  };
  root.querySelectorAll('[data-ad-upload]').forEach(b => b.onclick = () => {
    const kind = b.dataset.adUpload;
    pickFiles('image/*', false, async (files) => {
      if (!files || !files.length) return;
      const send = (confirmOverwrite) => {
        const fd = new FormData();
        fd.append('file', files[0], files[0].name);
        return api(_adApi('/' + adId + '/image?kind=' + kind +
          '&confirm_overwrite=' + (confirmOverwrite ? 'true' : 'false')),
          { method: 'POST', body: fd, headers: {} });
      };
      try {
        const r = await send(false);
        notify(r.message); await _adLoad(adId);
      } catch (e) {
        if (/confirm_overwrite/.test(e.message)) {
          const ok = await appConfirm({ icon: '⚠️', title: '覆盖已有图片',
            message: e.message, okText: '备份旧图并覆盖' });
          if (!ok) { notify('已取消覆盖，旧图保留'); return; }
          try {
            const r = await send(true);
            notify(r.message); await _adLoad(adId);
          } catch (e2) { notify('上传失败：' + e2.message); }
        } else notify('上传失败：' + e.message);
      }
    });
  });
  const copyTa = root.querySelector('#adCopyText');
  if (copyTa) copyTa.oninput = () => {
    _manjuAds.edits[_adEditKey(adId, 'copy')] = copyTa.value;
  };
  const segTa = root.querySelector('#adSegText');
  if (segTa) segTa.oninput = () => {
    _manjuAds.edits[_adEditKey(adId, 'segments')] = segTa.value;
  };
  const provider = () => (root.querySelector('#adTextProvider') || {}).value || '';
  const genConfirm = async (what, estimatePath, body) => {
    const pre = await api(_adApi('/' + adId + estimatePath),
      { method: 'POST', body: JSON.stringify(body) });
    const est = pre.estimate || {}, isMuse = pre.provider === 'muse';
    const lines = ['模型：' + pre.model,
      isMuse ? '费用：¥0，建 Muse 任务巡检回写草稿，回广告区预览确认后才生效'
        : '预计费用 ¥' + Number(est.cost_min_yuan || 0).toFixed(2) + '–' +
          Number(est.cost_max_yuan || 0).toFixed(2) + '（输入 ' + est.prompt_tokens +
          ' token、输出 ' + est.completion_tokens + ' token，估算，平台流水为准；广告单独统计不混正剧）',
      '产出先预览，取消不落盘；不改主线剧本/分集'];
    if (est.fuse_warning) lines.push('⚠ 费用熔断：估算超 ¥5 或单次输入超 20 万 token，确认即同意继续');
    if (!isMuse && pre.paid_allowed === false)
      lines.push('⚠ 当前账号付费功能已禁用，确认后将被拦截不产生费用，可改选 Muse ¥0');
    const ok = await appConfirm({ icon: isMuse ? '🟣' : '✨', title: what,
      message: lines.join('\\n'), okText: isMuse ? '建 Muse 任务' : '确认生成',
      cancelText: '先不生成' });
    return ok ? { pre, isMuse, est } : null;
  };
  const copyGen = root.querySelector('#adCopyGenBtn');
  if (copyGen) copyGen.onclick = async () => {
    copyGen.disabled = true;
    try {
      const body = { inspiration: root.querySelector('#adInspiration').value,
        text_provider: provider() };
      const g = await genConfirm('灵感生成广告文案', '/copy/estimate', body);
      if (!g) { notify('已取消，未触发生成'); copyGen.disabled = false; return; }
      const out = await api(_adApi('/' + adId + '/copy/generate'),
        { method: 'POST', body: JSON.stringify({ ...body, confirm: true,
          confirm_fuse: !!g.est.fuse_warning }) });
      if (g.isMuse) {
        notify(out.message); await _adLoad(adId);
      } else {
        copyTa.value = out.draft_text;
        _manjuAds.edits[_adEditKey(adId, 'copy')] = out.draft_text;
        root.querySelector('#adCopyState').textContent =
          '草稿已生成（' + out.model + '）：' + out.preview.dialogue_count +
          ' 句台词、估算 ' + out.preview.estimated_seconds + ' 秒，核对后点「保存文案」生效';
        notify('文案草稿已生成，未保存；核对后保存');
        copyGen.disabled = false;
      }
    } catch (e) { notify('生成文案失败：' + e.message); copyGen.disabled = false; }
  };
  const copyPv = root.querySelector('#adCopyPreviewBtn');
  if (copyPv) copyPv.onclick = async () => {
    copyPv.disabled = true;
    try {
      const pv = await api(_adApi('/' + adId + '/copy/preview'),
        { method: 'POST', body: JSON.stringify({ text: copyTa.value }) });
      root.querySelector('#adCopyState').textContent = pv.ok
        ? '解析预览：' + pv.dialogue_count + ' 句台词（' + pv.speakers.join('、') +
          '）、' + pv.scene_count + ' 场、估算 ' + pv.estimated_seconds +
          ' 秒 / 约 ' + pv.planned_segments + ' 段' +
          ((pv.warnings || []).length ? '；⚠ ' + pv.warnings.join('；') : '')
        : '解析不到台词：' + (pv.errors || []).join('；');
      notify(pv.ok ? '文案解析预览完成' : '文案解析失败，见下方说明');
    } catch (e) { notify('解析预览失败：' + e.message); }
    copyPv.disabled = false;
  };
  const copySave = root.querySelector('#adCopySaveBtn');
  if (copySave) copySave.onclick = async () => {
    copySave.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/copy'),
        { method: 'PUT', body: JSON.stringify({ text: copyTa.value,
          expected_mtime: ad.copy.mtime || null, source: '手动编辑/粘贴' }) });
      delete _manjuAds.edits[_adEditKey(adId, 'copy')];
      notify(r.message); await _adLoad(adId);
    } catch (e) { notify('保存文案失败：' + e.message); copySave.disabled = false; }
  };
  const copyUp = root.querySelector('#adCopyUploadBtn');
  if (copyUp) copyUp.onclick = () => pickFiles('.md,.txt,text/*', false, async (files) => {
    if (!files || !files.length) return;
    copyTa.value = await files[0].text();
    _manjuAds.edits[_adEditKey(adId, 'copy')] = copyTa.value;
    notify('已读入文案文件，点「解析预览」核对后保存');
    copyPv && copyPv.click();
  });
  const segGen = root.querySelector('#adSegGenBtn');
  if (segGen) segGen.onclick = async () => {
    segGen.disabled = true;
    try {
      const body = { text_provider: provider() };
      const g = await genConfirm('生成广告段提示词', '/segments/estimate', body);
      if (!g) { notify('已取消，未触发生成'); segGen.disabled = false; return; }
      const out = await api(_adApi('/' + adId + '/segments/generate'),
        { method: 'POST', body: JSON.stringify({ ...body, confirm: true,
          confirm_fuse: !!g.est.fuse_warning }) });
      if (g.isMuse) {
        notify(out.message); await _adLoad(adId);
      } else {
        segTa.value = out.draft_text;
        _manjuAds.edits[_adEditKey(adId, 'segments')] = out.draft_text;
        root.querySelector('#adSegState').textContent =
          '草稿已生成（' + out.model + '）：' + out.preview.segment_count + ' 段 / ' +
          out.preview.total_seconds + ' 秒' +
          ((out.preview.errors || []).length
            ? '；⚠ ' + out.preview.errors.slice(0, 3).join('；') : '；校验通过') +
          '，核对后点「保存段提示词」生效';
        notify('段提示词草稿已生成，未保存；核对后保存');
        segGen.disabled = false;
      }
    } catch (e) { notify('生成段提示词失败：' + e.message); segGen.disabled = false; }
  };
  const segPv = root.querySelector('#adSegPreviewBtn');
  if (segPv) segPv.onclick = async () => {
    segPv.disabled = true;
    try {
      const pv = await api(_adApi('/' + adId + '/segments/preview'),
        { method: 'POST', body: JSON.stringify({ text: segTa.value }) });
      root.querySelector('#adSegState').textContent =
        '解析预览：' + pv.segment_count + ' 段 / ' + pv.total_seconds + ' 秒' +
        ((pv.errors || []).length ? '；⛔ ' + pv.errors.slice(0, 4).join('；') : '；校验通过') +
        ((pv.warnings || []).length ? '；⚠ ' + pv.warnings.slice(0, 2).join('；') : '');
      notify(pv.can_save ? '段提示词解析预览完成' : '段提示词有校验问题，见下方说明');
    } catch (e) { notify('解析预览失败：' + e.message); }
    segPv.disabled = false;
  };
  const segSave = root.querySelector('#adSegSaveBtn');
  if (segSave) segSave.onclick = async () => {
    segSave.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/segments/doc'),
        { method: 'PUT', body: JSON.stringify({ text: segTa.value,
          expected_mtime: ad.segments.mtime || null }) });
      delete _manjuAds.edits[_adEditKey(adId, 'segments')];
      notify(r.message); await _adLoad(adId);
    } catch (e) { notify('保存段提示词失败：' + e.message); segSave.disabled = false; }
  };
  root.querySelectorAll('[data-ad-draft]').forEach(b => b.onclick = async () => {
    const kind = b.dataset.adDraft;
    const dr = (ad.drafts || {})[kind] || {};
    const ok = await appConfirm({ icon: '🟣',
      title: (kind === 'copy' ? '文案' : '段提示词') + ' Muse 草稿确认生效',
      message: '草稿预览（前 800 字）：\\n' + (dr.text || '').slice(0, 800) +
        '\\n确认后保存生效（校验不通过会拒绝并说明），不改主线。',
      okText: '确认保存草稿' });
    if (!ok) { notify('已取消，草稿保留'); return; }
    b.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/draft/apply'),
        { method: 'POST', body: JSON.stringify({ kind, confirm: true }) });
      notify(r.message || '草稿已确认保存');
      await _adLoad(adId);
    } catch (e) { notify('草稿生效失败：' + e.message); b.disabled = false; }
  });
  const insSave = root.querySelector('#adInsSaveBtn');
  if (insSave) insSave.onclick = async () => {
    insSave.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/insert'),
        { method: 'PUT', body: JSON.stringify({
          episode: Number(root.querySelector('#adInsEp').value) || null,
          after_segment: Number(root.querySelector('#adInsSeg').value) || null }) });
      notify(r.message); await _adLoad(adId);
    } catch (e) { notify('保存插入点失败：' + e.message); insSave.disabled = false; }
  };
  const insClear = root.querySelector('#adInsClearBtn');
  if (insClear) insClear.onclick = async () => {
    insClear.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/insert'),
        { method: 'PUT', body: JSON.stringify({ episode: null, after_segment: null }) });
      notify(r.message); await _adLoad(adId);
    } catch (e) { notify('清除插入点失败：' + e.message); insClear.disabled = false; }
  };
  const spliceWith = root.querySelector('#adSpliceWithBtn');
  if (spliceWith) spliceWith.onclick = async () => {
    const ok = await appConfirm({ icon: '🎬', title: '拼接含广告成片',
      message: '按插入点把广告段拼入正剧，生成单独含广告成片文件（明示含广告版），' +
        '不覆盖正剧成片、不改主线登记。确认拼接？', okText: '确认拼接' });
    if (!ok) { notify('已取消拼接'); return; }
    spliceWith.disabled = true;
    try {
      const r = await api(_adApi('/' + adId + '/splice-with-ad'),
        { method: 'POST', body: '{}' });
      notify(r.message); await _adLoad(adId);
    } catch (e) { notify('含广告拼接失败：' + e.message); spliceWith.disabled = false; }
  };
  _adLoadSegBox(ad);
}

async function _adLoadSegBox(ad) {
  const box = document.getElementById('adSegBox');
  if (!box) return;
  const pid = _manjuAds.pid, adId = ad.id;
  try {
    const d = await api(_adApi('/' + adId + '/video/segments'));
    if (PID !== pid || !_adCur() || _adCur().id !== adId) return;
    if (typeof paintPdSegmentsBox !== 'function') {
      box.innerHTML = '<div class="hint">段卡组件未加载，刷新页面重试</div>';
      return;
    }
    paintPdSegmentsBox(box, d, {
      ep: adId, studio: 'manju',
      apiBase: '/manju/ads/' + adId + '/video', apiQs: '',
      hideResolution: true, repairFormat: false, syncDurations: false,
      scopeLabel: '广告段 ' + adId + '「' + ad.name + '」（单独统计不混正剧）',
      emptyHtml: '<div class="hint">还没有广告段：先在上方保存广告文案并生成/保存段提示词，' +
        '段卡会出现在这里逐段生成（产品原图+人物设定图挂载）。</div>',
      reload: () => _adLoadSegBox(_adCur() || ad),
      fetchFresh: () => api(_adApi('/' + adId + '/video/segments')),
      onGoStep: (n) => {
        if (n === 4) jump('manju', 4);
        else {
          const ta = document.getElementById('adSegText');
          if (ta) { ta.scrollIntoView({ behavior: 'smooth' }); ta.focus(); }
          notify('广告段提示词在本页上方编辑（复用③格式校验）');
        }
      },
    });
  } catch (e) {
    box.innerHTML = '<div class="hint" style="color:#ff9d94">广告段卡加载失败：' +
      esc(e.message) + '</div>';
  }
}
