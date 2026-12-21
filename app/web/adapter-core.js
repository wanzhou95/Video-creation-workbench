/* core：模式判定/共享状态/api/notify/助手（架构拆分3a自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，顶层声明进全局词法环境，裸名引用不变。 */
const _qs = new URLSearchParams(location.search);
/* /short 独立路由：与主页面同一壳/同一代码，只保留商品短剧工作室。
   前端按 pathname 判模式（后端 /short 返回同一 index.html），不复制页面。 */
const SHORT_MODE = /^\/short\/?$/.test(location.pathname);
window.__SHORT_MODE__ = SHORT_MODE;
/* /minsu 独立路由：同壳/同代码，只保留民宿工作室（照 /short 模式，架构拆分3b）。 */
const MINSU_MODE = /^\/minsu\/?$/.test(location.pathname);
window.__MINSU_MODE__ = MINSU_MODE;
/* /manju 独立路由：同壳/同代码，只保留漫剧（五步）项目。 */
const MANJU_MODE = /^\/manju\/?$/.test(location.pathname);
window.__MANJU_MODE__ = MANJU_MODE;
/* 单独入口模式：/short='product'、/minsu='minsu'、/manju='manju'、主页面=null。 */
const STUDIO_MODE = SHORT_MODE ? 'product' : (MINSU_MODE ? 'minsu' : (MANJU_MODE ? 'manju' : null));
window.__STUDIO_MODE__ = STUDIO_MODE;
/* /video 独立路由：同壳/同代码，只保留项目列表+图片管理+逐段视频生成。 */
const VIDEO_MODE = /^\/video\/?$/.test(location.pathname);
window.__VIDEO_MODE__ = VIDEO_MODE;
const isDrama10Project = p => !!(p && p.product_drama && p.product_drama.flow === 'drama10');
const isManju10Project = p => !!(p && p.manju_drama && p.manju_drama.flow === 'manju10');
/* 项目是否属于当前单独入口工作室（主页面全属于）；studioOfForm 在 projects 段，调用时已加载。 */
function studioModeProject(p) {
  if (SHORT_MODE) return isDrama10Project(p);
  if (MANJU_MODE) return isManju10Project(p);
  if (MINSU_MODE) return studioOfForm(p && p.form) === 'minsu';
  return true;
}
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
