/* init: tab DOM injection/showPage patches/short+minsu landing/final triggers (split 3i, verbatim from adapter.js residual, deindented).
   Last adapter script before canvas3; bindAccountAvatar/initCreateVideo/landing fire at original tail position. */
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
        // 单独入口（/short /minsu /manju）只认本入口项目：如 /manju 记忆里
        // 是旧漫剧项目也不直进，回选择器（只列新流程项目）
        const modeOk = pid => {
          const it = _PROJECTS_CACHE.find(x => x.id === pid);
          if (id === 'manju' && it) return isManju10Project(it);  // 旧漫剧不直进
          if (!STUDIO_MODE) return true;
          return !!(it && studioModeProject(it));
        };
        const urlPidOk = urlPid && modeOk(urlPid) &&
          (urlStudio ? urlStudio === id : studioOfPid(urlPid) === id);
        const rememberedOk = rememberedPid && modeOk(rememberedPid) &&
          (!studioOfPid(rememberedPid) || studioOfPid(rememberedPid) === id);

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
        minsu: ['民宿工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds ? META.seconds + 's' : '未设时长') : '—')],
        manju: ['漫剧工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds ? META.seconds + 's' : '未设时长') : '—')],
        product: ['商品短剧工作室', (META && META.aspect ? META.aspect + ' · ' + (META.seconds ? META.seconds + 's' : '未设时长') : '—')],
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
      const manju10 = k === 'manju' && typeof isManju10 === 'function' && isManju10();
      const steps = drama10 ? PD_STEPS : k === 'manju' ? MANJU_STEPS : k === 'minsu' ? M_STEPS : P_STEPS;
      let h = studioHead(k, steps, step);
      if (k === 'manju' && !manju10) {
        h += sManjuLegacyRemoved(p);  // 旧漫剧已下线：只给提示，不渲染旧七步
      } else if (manju10) {
        if (step === 1) h += s1ManjuNew(p);
        else if (step === 2) h += s2ManjuNew(p);
        else h += sManjuPending(p, step);
      } else if (drama10) {
        if (step === 1) h += s1Drama(p);
        if (step === 2) h += s2Drama(p);
        if (step === 3) h += s3Drama(p);
        if (step === 4) h += s4Drama(p);
        if (step === 5) h += s5Drama(p);
      } else {
      if (step === 1) h += k === 'minsu' ? s1Minsu(p) : s1Product(p);
      if (step === 2) h += k === 'minsu' ? s2Minsu(p) : s2Product(p);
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



/* /manju 壳：同主页面顶栏/账号/样式，左导航与移动 tab 只留项目列表+漫剧。 */
function applyManjuChrome() {
  if (!MANJU_MODE) return;
  document.title = '漫剧工作室';
  document.body.classList.add('manju-mode');
  const logoTxt = document.querySelector('.logo .txt');
  if (logoTxt) logoTxt.textContent = '漫剧工作室';
  document.querySelectorAll('.nav-item').forEach(n => {
    if (!['projects', 'manju'].includes(n.dataset.nav)) n.style.display = 'none';
  });
  document.querySelectorAll('.sidebar .nav-sep').forEach(n => { n.style.display = 'none'; });
  const tabs = document.querySelector('.tabbar .tabs');
  if (tabs && !tabs.querySelector('[data-manju-tab]')) {
    tabs.querySelectorAll('.tab').forEach(t => { t.style.display = 'none'; });
    [['projects', '项目'], ['manju', '漫剧']].forEach(([nav, label]) => {
      const t = document.createElement('div');
      t.className = 'tab'; t.dataset.nav = nav; t.dataset.manjuTab = '1';
      t.innerHTML = '<span class="ti">🎭</span>' + label;
      t.addEventListener('click', () => showPage(nav));
      tabs.appendChild(t);
    });
  }
  document.querySelectorAll('.page').forEach(pg =>
    pg.classList.toggle('active', pg.id === 'page-projects'));
}
/* /manju 落地：URL 带漫剧新流程项目直进五步；否则（含新账号空列表、
   旧漫剧项目）进项目列表。未登录 api 401 弹登录卡，登录后会再调一次。 */
async function manjuLanding() {
  if (!MANJU_MODE) return;
  applyManjuChrome();
  try {
    const list = (await api('/api/projects')) || [];
    _PROJECTS_CACHE = list; window.__PROJECTS__ = list;
    const pid = new URLSearchParams(location.search).get('pid');
    const proj = pid && list.find(x => x.id === pid);
    if (proj && isManju10Project(proj)) {
      if (PID && pid !== PID) { _pdDocEdit = null; _nodeTextEdit = null; }
      PID = pid;
      if (typeof state !== 'undefined' && state.projects) state.projects.manju = pid;
      await reload();
      showPage('manju', { _skipPick: true });
      return;
    }
  } catch (e) { /* 401 已弹登录卡；其余错误在项目列表页如实显示加载失败 */ }
  showPage('projects');
}
window.__manjuLanding = manjuLanding;
window.manjuLanding = manjuLanding;  // account段登录落地裸名调用

// 暴露给原型的 onclick（拼接/批量按钮动态注入，onclick 字符串引用 window.*）
bindAccountAvatar();   // 页面加载即绑头像，不依赖选项目/登录态
initCreateVideo();     // 创作页控件页面加载即绑，不依赖选项目/模型接口成功
window.concatEpisode = concatEpisode;
window.batchProduce = batchProduce;
window.renderProducePanel = renderProducePanel;
if (VIDEO_MODE) videoLanding();
else if (SHORT_MODE) shortLanding();
else if (MINSU_MODE) minsuLanding();
else if (MANJU_MODE) manjuLanding();
