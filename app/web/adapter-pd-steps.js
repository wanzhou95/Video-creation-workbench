/* pd-steps（第一刀）：商品短剧设置/上传/完整性横幅/自动化/①②③文档编辑——自 adapter.js 残余逐字搬出（去一层缩进），
   classic script 全局词法作用域，裸名引用 core/confirm/pd-assets 等先加载段；bindProductDrama 五步接线留第二刀。 */
/* 编辑态声明随本段全局化：残余 fetchAll/守卫/切项目与本段 bindPdDocEditor 双方重赋值同一 let，
   只导出 window 快照会失同步（同 _nodeTextEdit 先例）。 */
let _pdDocEdit = null;  // 商品短剧①②③文档编辑态 {pid, ep, doc, original, current, mtime, dirty, promptedMtime, save}
// 编辑态必须绑定打开时的项目/剧集/文档：同名文档跨项目绝不恢复旧内容，
// 保存目标只认绑定项目，绝不把 A 项目内容保存到 B 项目。
const _pdDocEditFor = (doc, ep) => !!(_pdDocEdit && _pdDocEdit.pid === PID &&
  _pdDocEdit.ep === ep && _pdDocEdit.doc === doc);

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
