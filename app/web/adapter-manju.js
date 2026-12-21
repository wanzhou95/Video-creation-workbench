/* manju：漫剧五步（第1a步地基+①原著来源/分集规划）。
   漫剧只剩新流程：项目 manju_drama.flow='manju10'；旧漫剧七步页面
   已下线（2026-12-22 用户确认旧项目删除、旧页面不保留），无此标记的
   旧 form 项目只给下线提示，不进旧页面。
   ①全程系统确定性计算、零费用、无模型调用；②-⑤未开放时
   诚实标注状态与原因，不做点了没反应的死按钮、不假生成。 */
const MANJU_STEPS = ['原著来源', '改编剧本', '段提示词', '设定图', '逐段生成'];
function isManju10() {
  const m = window.__REAL__ && window.__REAL__.meta;
  return !!(m && m.manju_drama && m.manju_drama.flow === 'manju10');
}
let _manjuState = { pid: null, data: null, filename: '' };

function _manjuFmtSec(sec) {
  sec = Math.round(Number(sec) || 0);
  return Math.floor(sec / 60) + '分' + String(sec % 60).padStart(2, '0') + '秒';
}

function s1ManjuNew(p) {
  setTimeout(() => _loadManjuSource(), 0);
  return '<div class="ws"><div class="ws-main">' +
    '<div class="panel-box"><h3>① 原著来源 <span class="r">完整剧本/小说 · 系统分集规划 · 零费用</span></h3>' +
    '<div class="hint" style="margin-bottom:8px">粘贴或上传（txt/md）完整剧本/小说，保存后系统立即按混合口径分集：' +
    '以章节/场次为界，单集超 15 分钟自动再拆，短于 3 分钟相邻合并，章内场次打包约 8 分钟一集；' +
    '时长按台词量估算（情绪语速 5.6 字/秒 + 停顿 ×1.35 动作反应，叙述按 15 字/秒折算），' +
    '全程系统计算、无模型调用、零费用。手动时长默认空，集时长以选中集实际为准。</div>' +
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
    _manjuState = { pid, data, filename: data.source_filename || '' };
    _paintManjuSource();
  } catch (e) {
    if (PID === pid) box.innerHTML = '<div class="hint" style="color:#ff9d94">加载失败：' +
      esc(e.message) + ' <button class="btn btn-ghost btn-sm" onclick="_loadManjuSource()">重试</button></div>';
  }
}

function _paintManjuSource() {
  const box = document.getElementById('manjuSourceBox');
  const data = _manjuState.data;
  if (!box || !data) return;
  const plan = data.plan;
  const selected = data.selected_episodes || [];
  let h = '';
  h += '<div class="field-label">原文' + (data.source_exists
    ? '（已保存 ' + data.source_chars + ' 字' +
      (data.source_filename ? ' · ' + esc(data.source_filename) : '') + '）'
    : '（还没有原文）') + '</div>';
  h += '<textarea class="input" id="manjuSourceText" spellcheck="false" ' +
    'placeholder="粘贴完整剧本/小说全文（可达一两小时全剧），或用下方上传 txt/md 文件" ' +
    'style="width:100%;box-sizing:border-box;min-height:260px;max-height:55vh;overflow-y:auto;' +
    'padding:12px 14px;font-size:13px;line-height:1.7;white-space:pre-wrap">' +
    esc(data.source_text || '') + '</textarea>';
  h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:8px">' +
    '<input type="file" id="manjuSourceFile" accept=".txt,.md,text/plain,text/markdown">' +
    '<button class="btn btn-primary btn-sm" id="manjuSaveBtn">保存原文并分集规划（零费用）</button>' +
    (data.source_exists
      ? '<button class="btn btn-ghost btn-sm" id="manjuReplanBtn">重新规划</button>' : '') +
    '<span class="hint" id="manjuStatus" style="margin:0"></span></div>';
  if (plan && plan.episodes && plan.episodes.length) {
    h += '<div class="field-label" style="margin-top:14px">分集清单（' + plan.episode_count +
      ' 集 · 预估总时长 ' + _manjuFmtSec(plan.total_estimated_seconds) + ' · 台词共 ' +
      plan.total_dialogue_lines + ' 句 · ' + esc(plan.source || '') + '）</div>';
    h += '<div class="hint" style="margin-bottom:6px">' + esc((plan.rules || {}).estimate_note || '') +
      ' 勾选本次制作的 1–2 集（逐集独立制作、人物共享），未选集不进入后续步骤、不显示段。</div>';
    h += '<div style="display:flex;flex-direction:column;gap:6px">' + plan.episodes.map(e => {
      const checked = selected.includes(e.episode) ? ' checked' : '';
      const notes = (e.notes || []).length
        ? ' <span style="color:#ffd08a">⚠ ' + esc(e.notes.join('；')) + '</span>' : '';
      return '<label class="panel-box" style="display:flex;gap:10px;align-items:flex-start;cursor:pointer;margin:0">' +
        '<input type="checkbox" class="manjuEpCheck" value="' + e.episode + '"' + checked +
        ' style="margin-top:3px;width:16px;height:16px">' +
        '<span style="flex:1;min-width:0"><b>' + esc(e.ep_id) + ' · ' + esc(e.title) + '</b>' +
        '<span class="muted" style="font-size:12px"> · 预估 ' + _manjuFmtSec(e.estimated_seconds) +
        ' · 台词 ' + e.dialogue_lines + ' 句 · ' + esc(e.source_range) + '</span>' + notes +
        ((e.unit_titles || []).length > 1
          ? '<br><span class="muted" style="font-size:11.5px">含：' +
            esc(e.unit_titles.join(' / ')) + '</span>' : '') +
        '</span></label>';
    }).join('') + '</div>';
    h += '<div class="btn-row" style="align-items:center;gap:8px;margin-top:10px">' +
      '<button class="btn btn-primary btn-sm" id="manjuSelectBtn">保存勾选（1–2 集）</button>' +
      '<span class="hint" style="margin:0">' + (selected.length
        ? '已勾选第 ' + selected.join('、') + ' 集，下一步②改编剧本（第1b步开放）'
        : '尚未勾选，勾选后才能进入②改编剧本') + '</span></div>';
  } else {
    h += '<div class="hint" style="margin-top:10px">保存原文后这里显示分集清单（集号/标题/预估时长/台词句数/来源范围），再勾选 1–2 集。</div>';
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
      '会重新分集并清掉勾选（原文与已生成内容不删），确认继续？',
    okText: '确认' + action });
}

function _bindManjuSource() {
  const file = document.getElementById('manjuSourceFile');
  if (file) file.onchange = () => {
    const f = file.files && file.files[0];
    if (!f) return;
    if (!/\.(txt|md)$/i.test(f.name)) {
      _manjuStatus('只支持 txt/md 文件，未读取「' + f.name + '」', true); file.value = ''; return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const ta = document.getElementById('manjuSourceText');
      if (ta) ta.value = String(reader.result || '');
      _manjuState.filename = f.name;
      _manjuStatus('已读入「' + f.name + '」' + (ta ? ta.value.length : 0) +
        ' 字，点「保存原文并分集规划」落盘');
    };
    reader.onerror = () => _manjuStatus('读取文件失败，请重试或直接粘贴文本', true);
    reader.readAsText(f, 'utf-8');
  };
  const saveBtn = document.getElementById('manjuSaveBtn');
  if (saveBtn) saveBtn.onclick = async () => {
    const ta = document.getElementById('manjuSourceText');
    const text = ta ? ta.value : '';
    if (!text.trim()) { _manjuStatus('原文为空：先粘贴全文或上传 txt/md', true); return; }
    if (!(await _manjuConfirmOverwrite('保存原文'))) return;
    saveBtn.disabled = true; _manjuStatus('保存并分集规划中…');
    try {
      const data = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/source', {
        method: 'PUT',
        body: JSON.stringify({ text, filename: _manjuState.filename || '粘贴文本',
                               confirm_overwrite: true }) });
      _manjuState.data = data;
      _paintManjuSource();
      _manjuStatus(data.message || '已保存并完成分集规划');
      if (typeof reload === 'function') reload();
    } catch (e) { saveBtn.disabled = false; _manjuStatus('保存失败：' + e.message, true); }
  };
  const replanBtn = document.getElementById('manjuReplanBtn');
  if (replanBtn) replanBtn.onclick = async () => {
    if (!(await _manjuConfirmOverwrite('重新规划'))) return;
    replanBtn.disabled = true; _manjuStatus('重新规划中…');
    try {
      const data = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/plan', {
        method: 'POST', body: JSON.stringify({ confirm_overwrite: true }) });
      _manjuState.data = data;
      _paintManjuSource();
      _manjuStatus(data.message || '已重新规划');
      if (typeof reload === 'function') reload();
    } catch (e) { replanBtn.disabled = false; _manjuStatus('重新规划失败：' + e.message, true); }
  };
  document.querySelectorAll('.manjuEpCheck').forEach(cb => cb.onchange = () => {
    const checked = document.querySelectorAll('.manjuEpCheck:checked');
    if (checked.length > 2) {
      cb.checked = false;
      _manjuStatus('一次最多勾选 2 集制作（逐集独立），已取消刚勾的这一集', true);
    }
  });
  const selBtn = document.getElementById('manjuSelectBtn');
  if (selBtn) selBtn.onclick = async () => {
    const eps = Array.from(document.querySelectorAll('.manjuEpCheck:checked'))
      .map(cb => Number(cb.value));
    if (eps.length < 1 || eps.length > 2) {
      _manjuStatus('请勾选 1–2 集再保存（当前 ' + eps.length + ' 集）', true); return;
    }
    selBtn.disabled = true;
    try {
      const data = await api('/api/projects/' + encodeURIComponent(PID) + '/manju/selection', {
        method: 'PUT', body: JSON.stringify({ episodes: eps }) });
      _manjuState.data = data;
      _paintManjuSource();
      _manjuStatus(data.message || '已保存勾选');
      if (typeof reload === 'function') reload();
    } catch (e) { selBtn.disabled = false; _manjuStatus('保存勾选失败：' + e.message, true); }
  };
}

function sManjuPending(p, step) {
  const names = { 2: '② 改编剧本', 3: '③ 段提示词', 4: '④ 设定图', 5: '⑤ 逐段生成' };
  const meta = window.__REAL__ && window.__REAL__.meta;
  const selected = (meta && meta.manju_drama && meta.manju_drama.selected_episodes) || [];
  return '<div class="ws"><div class="ws-main"><div class="panel-box">' +
    '<h3>' + (names[step] || '') + ' <span class="r">漫剧新流程 · 本步未开放</span></h3>' +
    '<div class="hint" style="line-height:1.8">第1a步只落地地基与①原著来源/分集规划，' +
    '本步将在后续步骤开放（②改编剧本为第1b步，③④⑤复用商品短剧共用模块）。' +
    '这里不做假生成、不扣费。' +
    (selected.length
      ? '当前已勾选第 ' + selected.join('、') + ' 集（逐集独立制作、人物共享）。'
      : '当前尚未勾选集，请先回①保存原文、完成分集并勾选 1–2 集。') +
    '</div><div class="btn-row" style="margin-top:10px">' +
    '<button class="btn btn-primary btn-sm" onclick="jump(\'manju\',1)">← 回①原著来源</button>' +
    '</div></div></div></div>';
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
