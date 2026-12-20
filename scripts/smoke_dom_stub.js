// aivideo 冒烟：Node DOM 桩加载全部 adapter 分段，抓加载期 JS 异常
// （如 _nodeTextEdit is not defined 这类跨段引用断裂）。零费用，只读。
// 用法: node scripts/smoke_dom_stub.js [web目录]
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const web = process.argv[2] || path.join(__dirname, '..', 'app', 'web');
const html = fs.readFileSync(path.join(web, 'index.html'), 'utf8');
// 按页面真实顺序：内联 script 与外链 script 交错执行（esc 等工具函数在内联段）
const scripts = [];
for (const m of html.matchAll(/<script(?: src="([^"?]+\.js)(?:\?[^"]*)?")?>([\s\S]*?)<\/script>/g)) {
  if (m[1]) scripts.push({ name: m[1], file: m[1] });
  else if (m[2].trim()) scripts.push({ name: 'index.html内联', code: m[2] });
}
if (!scripts.length) { console.log('FAIL 未找到 script 标签'); process.exit(1); }

const errors = [];
process.on('unhandledRejection', e => errors.push('unhandledRejection: ' + (e && e.stack || e)));

function makeEl(tag) {
  const el = {
    tagName: (tag || 'div').toUpperCase(), children: [], dataset: {},
    style: new Proxy({}, { get: (t, p) => (p in t ? t[p] : ''), set: (t, p, v) => (t[p] = v, true) }),
    classList: { add() {}, remove() {}, toggle() { return false; }, contains() { return false; } },
    value: '', textContent: '', innerHTML: '', innerText: '', className: '', id: '',
    disabled: false, checked: false, hidden: false, title: '', src: '', href: '',
    options: [], files: [], selectedIndex: 0, length: 0,
    offsetWidth: 0, offsetHeight: 0, scrollTop: 0, scrollHeight: 0, clientWidth: 1280, clientHeight: 800,
    appendChild(c) { this.children.push(c); return c; },
    append(...cs) { this.children.push(...cs); },
    prepend() {}, remove() {}, replaceWith() {}, insertBefore(c) { return c; },
    addEventListener() {}, removeEventListener() {},
    querySelector() { return makeEl('div'); },
    querySelectorAll() { return []; },
    getElementsByTagName() { return []; },
    closest() { return null; },
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, hasAttribute() { return false; },
    focus() {}, blur() {}, click() {}, scrollIntoView() {}, scrollTo() {},
    getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
    cloneNode() { return makeEl(tag); },
    contains() { return false; },
    dispatchEvent() { return true; },
    [Symbol.iterator]() { return [][Symbol.iterator](); },
  };
  return new Proxy(el, {
    get(t, p) {
      if (p in t) return t[p];
      if (typeof p === 'symbol') return undefined;
      return (...a) => makeEl('div'); // 未知方法/属性一律给可调用桩，避免桩本身误报
    },
    set(t, p, v) { t[p] = v; return true; },
  });
}

const byId = {};
const documentStub = {
  body: makeEl('body'), head: makeEl('head'), documentElement: makeEl('html'),
  cookie: '', title: '', readyState: 'complete', hidden: false,
  getElementById(id) { return byId[id] || (byId[id] = makeEl('div')); },
  querySelector() { return makeEl('div'); },
  querySelectorAll() { return []; },
  createElement(tag) { return makeEl(tag); },
  createTextNode(t) { return { textContent: t }; },
  addEventListener() {}, removeEventListener() {},
  getElementsByClassName() { return []; }, getElementsByTagName() { return []; },
};
const storage = { getItem: () => null, setItem() {}, removeItem() {}, clear() {} };
const sandbox = {
  console, document: documentStub,
  location: { pathname: process.env.SMOKE_PATH || '/', href: 'http://127.0.0.1:8001' + (process.env.SMOKE_PATH || '/'), search: '', hash: '', origin: 'http://127.0.0.1:8001', reload() {} },
  navigator: { userAgent: 'smoke', language: 'zh-CN', clipboard: { writeText: async () => {} } },
  localStorage: storage, sessionStorage: storage,
  fetch: async () => ({ ok: false, status: 401, json: async () => ({}), text: async () => '', headers: { get: () => null } }),
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
  requestAnimationFrame: () => 0, cancelAnimationFrame() {},
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  ResizeObserver: class { observe() {} unobserve() {} disconnect() {} },
  MutationObserver: class { observe() {} disconnect() {} },
  Event: class { constructor(type) { this.type = type; } },
  CustomEvent: class { constructor(type, o) { this.type = type; this.detail = o && o.detail; } },
  URL, URLSearchParams, FormData: class { append() {} },
  Blob: class {}, FileReader: class {},
  alert() {}, confirm: () => false, prompt: () => null,
  innerWidth: 1280, innerHeight: 800, devicePixelRatio: 1,
  addEventListener() {}, removeEventListener() {}, dispatchEvent: () => true,
  getComputedStyle: () => new Proxy({}, { get: () => '' }),
  history: { pushState() {}, replaceState() {}, back() {} },
};
sandbox.window = sandbox;
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

let failed = 0;
for (const item of scripts) {
  const name = item.name;
  const code = item.code !== undefined ? item.code : fs.readFileSync(path.join(web, item.file), 'utf8');
  try {
    vm.runInContext(code, sandbox, { filename: name, timeout: 15000 });
    console.log(`PASS 加载 ${name}`);
  } catch (e) {
    failed++;
    console.log(`FAIL 加载 ${name}: ${e && e.stack ? e.stack.split('\n').slice(0, 3).join(' | ') : e}`);
  }
}
// 内联 onclick 处理函数审计：页面里 onclick="fn(...)" 在浏览器按 window 全局
// 解析，fn 若只存在于 adapter.js 残余 IIFE 闭包里没导出，点击就报错无反应。
// 注意这只查处理函数本身；2026-12-20 项目弹窗点不进去是 el.onclick 绑定的
// _pickProject 本身在全局、但它裸名调用的残余闭包函数没导出，由下面第二项查。
{
  const handlers = new Set();
  const sources = [html, ...scripts.filter(i => i.file).map(i => fs.readFileSync(path.join(web, i.file), 'utf8'))];
  for (const src of sources) {
    for (const m of src.matchAll(/\bon(?:click|change|input|submit|keydown|keyup|blur|focus)\s*=\s*\\?["']\s*(?:return\s+)?([A-Za-z_$][\w$]*)\s*\(/g)) {
      if (!['event', 'this', 'if'].includes(m[1])) handlers.add(m[1]);
    }
  }
  const missing = [...handlers].filter(h => typeof sandbox[h] !== 'function');
  if (missing.length) {
    failed++;
    console.log(`FAIL 内联onclick处理函数未导出到全局（点击会无反应）: ${missing.join(', ')}`);
  } else {
    console.log(`PASS 内联onclick处理函数 ${handlers.size} 个全部在全局`);
  }
}

// 抽出段裸名调用审计（与 app/tests/test_adapter_segment_globals.py 同口径）：
// adapter-*.js 里裸名调用的函数，若只定义在 adapter.js 残余 IIFE 内、又没
// window 导出，加载期不报错、点击时才 ReferenceError 无反应。逐段核对。
{
  const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const names = (src, re) => new Set([...src.matchAll(re)].map(m => m[1]));
  const residualPath = path.join(web, 'adapter.js');
  const residual = fs.existsSync(residualPath) ? fs.readFileSync(residualPath, 'utf8') : '';
  const residualFns = names(residual, /^ {2}(?:async function|function)\s+([A-Za-z_$][\w$]*)/gm);
  const exported = names(residual, /window\.([A-Za-z_$][\w$]*)\s*=/g);
  const indexFns = names(html, /(?:function|let|const|var)\s+([A-Za-z_$][\w$]*)/g);
  const extracted = scripts.filter(i => i.file && /^adapter-.+\.js$/.test(i.file));
  const defined = new Set();
  for (const item of extracted) {
    const src = fs.readFileSync(path.join(web, item.file), 'utf8');
    for (const n of names(src, /^(?:async function|function|const|let|var)\s+([A-Za-z_$][\w$]*)/gm)) defined.add(n);
  }
  const unresolved = [];
  for (const item of extracted) {
    const src = fs.readFileSync(path.join(web, item.file), 'utf8');
    for (const name of [...residualFns].sort()) {
      if (defined.has(name) || indexFns.has(name) || exported.has(name)) continue;
      if (new RegExp(`(?<![\\w$.])${escRe(name)}\\s*\\(`).test(src)) {
        unresolved.push(`${item.file}→${name}`);
      }
    }
  }
  if (unresolved.length) {
    failed++;
    console.log(`FAIL 抽出段裸名调用残余IIFE未导出函数（点击会无反应）: ${unresolved.join(', ')}`);
  } else {
    console.log(`PASS 抽出段裸名调用审计 ${extracted.length} 段无未导出残余函数`);
  }
}

// 等微任务（fetch 桩的 then 链）跑完，抓异步初始化异常
setTimeout(() => {
  const real = errors.filter(e => !/401/.test(e));
  if (real.length) {
    failed++;
    console.log('FAIL 异步初始化异常: ' + real.join(' | ').slice(0, 500));
  } else {
    console.log('PASS 异步初始化无异常');
  }
  console.log(failed ? `RESULT FAIL ${failed}` : 'RESULT PASS');
  process.exit(failed ? 1 : 0);
}, 300);
