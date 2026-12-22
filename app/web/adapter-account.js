/* account：登录门/账号菜单/管理员/新建项目弹窗（架构拆分3a自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，顶层声明进全局词法环境，裸名引用不变。 */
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
      if (VIDEO_MODE) videoLanding(); else if (SHORT_MODE) shortLanding(); else if (MINSU_MODE) minsuLanding(); else if (MANJU_MODE) manjuLanding(); else reload();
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
  // 有未保存编辑先三选（保存/放弃/取消登出），绝不带旧账号编辑态进新账号
  if (window.__confirmLeavePdDocEdit &&
      !(await window.__confirmLeavePdDocEdit(null, '退出登录'))) return false;
  if (window.__confirmLeaveNodeText &&
      !(await window.__confirmLeaveNodeText(null))) return false;
  try { await api('/api/logout', { method: 'POST' }); } catch (e) {}
  const box = cvEl('cvResults'); if (box) box.innerHTML = '';   // 登出即清创作卡片，防下一账号看到上一账号作品
  return true;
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
    ${sess.role === 'admin' ? '<button class="btn btn-ghost btn-sm" id="acctKeyPoolBtn" style="display:block;width:100%;text-align:left;margin-top:6px">🔐 Key 池管理</button>' : ''}
    <button class="btn btn-ghost btn-sm" id="acctLogoutBtn" style="display:block;width:100%;text-align:left;margin-top:6px">退出登录</button>`;
  document.body.appendChild(m);
  const ab = m.querySelector('#acctAdminBtn');
  if (ab) ab.onclick = () => { m.remove(); accountAdminDialog(); };
  const kb = m.querySelector('#acctKeyPoolBtn');
  if (kb) kb.onclick = () => { m.remove(); keyPoolAdminDialog(); };
  m.querySelector('#acctLogoutBtn').onclick = () => { m.remove(); logout().then(ok => { if (!ok) return; const b2 = document.getElementById('adminBar'); if (b2) b2.remove(); showLoginGate(); }); };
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


/** Key 池管理面板（仅管理员，2026-12-21 定版批2）：增/删/换 key（只显尾号）、
 *  按账号+通道指派、全局回落开关、审计查看、零费用探活（GET /models）。
 *  普通账号菜单无入口、接口 403；key 明文只在新增/换 key 表单里出现一次，
 *  提交后不回显、不存前端状态。 */
async function keyPoolAdminDialog() {
  let state = null, users = [];
  try {
    state = await api('/api/admin/key-pool');
    users = await api('/api/admin/users');
  } catch (e) { notify(e.message); return; }
  const old = document.getElementById('keyPoolAdmin');
  if (old) old.remove();
  const el = document.createElement('div');
  el.className = 'modal on';
  el.id = 'keyPoolAdmin';
  el.innerHTML = '<div class="box" style="width:min(860px,100%);max-height:88vh;overflow:auto">' +
    '<h3>🔐 Key 池管理</h3>' +
    '<div class="sub">管理员统一配 key：给每个账号按通道指派用哪把 key，普通账号只选通道、看不到 key。' +
    '生成按项目主人账号的指派取 key，账本记 key 标签。探活是零费用 GET /models，不生成不扣费。</div>' +
    '<div id="kpBody"></div>' +
    '<div class="cf-actions">' +
    '<button class="btn btn-ghost" data-kp="add" style="margin-right:auto">➕ 新增 key</button>' +
    '<button class="btn btn-primary" data-kp="close">关闭</button></div></div>';
  document.body.appendChild(el);
  const bodyEl = el.querySelector('#kpBody');
  const chanLabel = id => {
    const c = (state.channels || []).find(x => x.id === id);
    return c ? c.label : id;
  };
  const fmtTs = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) : '';
  const paint = () => {
    const fb = state.fallback_enabled;
    let h = '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:9px 2px;' +
      'border-bottom:1px solid rgba(255,255,255,.07)">' +
      '<b>全局回落</b><span style="color:#9aa3b2;font-size:12px">' +
      (fb ? '开：未指派账号用 .env 全局 key（账本标 global）'
          : '关：未指派账号付费生成被拦截，不用全局/他人 key') + '</span>' +
      '<span style="margin-left:auto"><button class="btn ' + (fb ? 'btn-ghost' : 'btn-primary') +
      ' btn-sm" data-kp-fallback="' + (fb ? '0' : '1') + '">' +
      (fb ? '关闭回落' : '开启回落') + '</button></span></div>';
    h += '<h4 style="margin:14px 0 4px">池内 key（只显尾号）</h4>';
    if (!state.keys.length) {
      h += '<div class="hint">池内暂无 key，点左下「新增 key」录入后给账号指派。</div>';
    } else {
      h += state.keys.map(k =>
        '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:9px 2px;' +
        'border-bottom:1px solid rgba(255,255,255,.07)">' +
        '<b>' + esc(k.label) + '</b>' +
        '<span style="color:#9aa3b2;font-size:12px">' + esc(chanLabel(k.channel)) + '</span>' +
        '<span style="font-family:monospace;font-size:12px">…' + esc(k.tail || '') + '</span>' +
        '<span style="color:#9aa3b2;font-size:12px">已指派：' +
        esc((k.assigned_accounts || []).join('、') || '无') + '</span>' +
        '<span style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap">' +
        '<button class="btn btn-ghost btn-sm" data-kp-action="probe" data-id="' + esc(k.id) + '">探活</button>' +
        '<button class="btn btn-ghost btn-sm" data-kp-action="edit" data-id="' + esc(k.id) + '">换 key/改标签</button>' +
        '<button class="btn btn-ghost btn-sm" data-kp-action="delete" data-id="' + esc(k.id) + '">删除</button>' +
        '</span></div>').join('');
    }
    h += '<h4 style="margin:16px 0 4px">按账号指派</h4>' +
      '<div class="hint" style="margin-bottom:4px">每账号每通道选一把 key；选「未指派」按上方回落规则处理。改动立即生效。</div>';
    h += users.map(u => {
      const row = (state.assignments || {})[u.username] || {};
      const sel = ch => {
        const opts = ['<option value="">未指派</option>'].concat(
          state.keys.filter(k => k.channel === ch).map(k =>
            '<option value="' + esc(k.id) + '"' +
            (row[ch] === k.id ? ' selected' : '') + '>' +
            esc(k.label) + ' …' + esc(k.tail || '') + '</option>'));
        const dangling = row[ch] && !state.keys.some(k => k.id === row[ch]);
        return '<label style="font-size:12px;color:#9aa3b2">' + esc(chanLabel(ch)) +
          (dangling ? ' <span style="color:#ff9d94">（指派的 key 已删，生成会被拦截，请重新指派）</span>' : '') +
          '<select class="input" data-kp-assign="' + esc(u.username) + '" data-chan="' + ch +
          '" style="display:block;margin-top:4px;min-width:200px">' + opts.join('') + '</select></label>';
      };
      return '<div style="display:flex;align-items:flex-start;gap:14px;flex-wrap:wrap;padding:9px 2px;' +
        'border-bottom:1px solid rgba(255,255,255,.07)">' +
        '<b style="min-width:110px">' + esc(u.username) +
        '<span style="color:#9aa3b2;font-size:12px;font-weight:normal"> ' +
        (u.role === 'admin' ? '管理员' : '普通账号') + '</span></b>' +
        sel('ark') + sel('ciyuan') + '</div>';
    }).join('');
    h += '<h4 style="margin:16px 0 4px">审计（最近 50 条）</h4>';
    if (!state.audit || !state.audit.length) {
      h += '<div class="hint">暂无审计记录</div>';
    } else {
      h += '<div style="font-size:12px;color:#9aa3b2;line-height:1.9">' + state.audit.map(a => {
        const bits = [a.label, a.account, a.channel, a.tail ? '…' + a.tail : '',
          a.ok === undefined ? '' : (a.ok ? '探活通过' : '探活未通过'),
          a.enabled === undefined ? '' : ('回落=' + (a.enabled ? '开' : '关'))]
          .filter(Boolean).join(' · ');
        return '<div>' + esc(fmtTs(a.ts)) + ' · ' + esc(a.actor || '') + ' · ' +
          esc(a.action || '') + (bits ? ' · ' + esc(bits) : '') + '</div>';
      }).join('') + '</div>';
    }
    bodyEl.innerHTML = h;
    const fbBtn = bodyEl.querySelector('[data-kp-fallback]');
    if (fbBtn) fbBtn.onclick = async () => {
      const next = fbBtn.dataset.kpFallback === '1';
      const ok = await appConfirm({
        icon: '🔐', title: next ? '开启全局回落？' : '关闭全局回落？',
        message: next
          ? '开启后：未指派 key 的账号付费生成改用 .env 全局 key（账本标 global）。已指派账号不受影响。'
          : '关闭后：未指派 key 的账号付费生成会被拦截（Muse ¥0 仍可用），不会用全局或他人 key。' +
            '请先确认要用的账号都已指派。已指派账号不受影响。',
        okText: next ? '开启回落' : '关闭回落', danger: !next
      });
      if (!ok) return;
      try {
        await api('/api/admin/key-pool/fallback',
          { method: 'PUT', body: JSON.stringify({ enabled: next }) });
        state = await api('/api/admin/key-pool');
        paint();
        notify('全局回落已' + (next ? '开启' : '关闭') + ' ✓');
      } catch (e) { notify('切换回落失败：' + e.message); }
    };
    bodyEl.querySelectorAll('[data-kp-assign]').forEach(selEl => {
      selEl.onchange = async () => {
        const account = selEl.dataset.kpAssign;
        const channel = selEl.dataset.chan;
        selEl.disabled = true;
        try {
          await api('/api/admin/key-pool/assignments', { method: 'PUT',
            body: JSON.stringify({ account, channel,
              key_id: selEl.value || null }) });
          state = await api('/api/admin/key-pool');
          paint();
          notify('已更新 ' + account + ' 的 ' + chanLabel(channel) + ' 指派 ✓');
        } catch (e) {
          state = await api('/api/admin/key-pool').catch(() => state);
          paint();
          notify('指派失败：' + e.message);
        }
      };
    });
    bodyEl.querySelectorAll('[data-kp-action]').forEach(b => {
      b.onclick = async () => {
        const k = state.keys.find(x => x.id === b.dataset.id);
        if (!k) return;
        if (b.dataset.kpAction === 'probe') {
          b.disabled = true; b.textContent = '探活中…';
          try {
            const r = await api('/api/admin/key-pool/keys/' +
              encodeURIComponent(k.id) + '/probe', { method: 'POST' });
            notify('「' + k.label + '」' + r.message);
          } catch (e) { notify('探活失败：' + e.message); }
          state = await api('/api/admin/key-pool').catch(() => state);
          paint();
          return;
        }
        close();
        if (b.dataset.kpAction === 'edit') await keyPoolEditForm(k);
        else await keyPoolDeleteForm(k);
        keyPoolAdminDialog();  // 操作完回面板，状态一眼可见（取消也回）
      };
    });
  };
  paint();
  const close = () => { document.removeEventListener('keydown', onKey, true); el.remove(); };
  const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
  document.addEventListener('keydown', onKey, true);
  el.onclick = (e) => { if (e.target === el) close(); };
  el.querySelector('[data-kp="close"]').onclick = close;
  el.querySelector('[data-kp="add"]').onclick = async () => {
    close();
    await keyPoolAddForm(state.channels || []);
    keyPoolAdminDialog();
  };
}

/** 新增 key：标签+通道+明文（密码框），可选保存前零费用探活，探活不过不保存。 */
async function keyPoolAddForm(channels) {
  const v = await appForm({
    icon: '🔐', title: '新增 key',
    sub: 'key 加密存服务端，保存后只显示尾号、不能回读。标签要唯一（如 Ark-1、次元-主号）。',
    fields: [
      { key: 'label', label: '标签', placeholder: '如 Ark-1 / 次元-主号' },
      { key: 'channel', label: '通道', type: 'select', value: 'ark',
        options: channels.map(c => ({ value: c.id, label: c.label })) },
      { key: 'secret', label: 'key 明文', type: 'password', placeholder: '粘贴 API key' },
      { key: 'probe', label: '保存前探活（零费用 GET /models）', type: 'select', value: '1',
        options: [{ value: '1', label: '探活通过才保存（推荐）' },
                  { value: '0', label: '不探活直接保存' }] }
    ],
    okText: '保存 key',
    validate: x => (!x.label.trim() ? '请输入标签' : (!x.secret.trim() ? '请输入 key 明文' : ''))
  });
  if (!v) return;
  try {
    if (v.probe === '1') {
      const r = await api('/api/admin/key-pool/probe', { method: 'POST',
        body: JSON.stringify({ channel: v.channel, secret: v.secret.trim() }) });
      if (!r.ok) { notify('探活未通过，未保存：' + r.message); return; }
      notify(r.message);
    }
    await api('/api/admin/key-pool/keys', { method: 'POST', body: JSON.stringify({
      label: v.label.trim(), channel: v.channel, secret: v.secret.trim() }) });
    notify('key「' + v.label.trim() + '」已保存 ✓（到面板给账号指派）');
  } catch (e) { notify('新增 key 失败：' + e.message); }
}

/** 换 key 明文 / 改标签：新明文留空=只改标签；换明文后旧异步任务会明示报错。 */
async function keyPoolEditForm(k) {
  const v = await appForm({
    icon: '🔐', title: '换 key/改标签：' + k.label,
    sub: '当前尾号 …' + (k.tail || '') + '。新明文留空只改标签；换明文后，' +
      '用旧 key 提交的在途视频任务查不到结果会明示报错（不会自动重生扣费）。',
    fields: [
      { key: 'label', label: '标签', value: k.label },
      { key: 'secret', label: '新 key 明文（留空不换）', type: 'password',
        placeholder: '粘贴新 API key' },
      { key: 'probe', label: '保存前探活（填了新明文时）', type: 'select', value: '1',
        options: [{ value: '1', label: '探活通过才保存（推荐）' },
                  { value: '0', label: '不探活直接保存' }] }
    ],
    okText: '保存',
    validate: x => (!x.label.trim() ? '标签不能为空' : '')
  });
  if (!v) return;
  try {
    if (v.secret.trim() && v.probe === '1') {
      const r = await api('/api/admin/key-pool/probe', { method: 'POST',
        body: JSON.stringify({ channel: k.channel, secret: v.secret.trim() }) });
      if (!r.ok) { notify('探活未通过，未保存：' + r.message); return; }
      notify(r.message);
    }
    await api('/api/admin/key-pool/keys/' + encodeURIComponent(k.id),
      { method: 'PUT', body: JSON.stringify({
        label: v.label.trim(), secret: v.secret.trim() || null }) });
    notify('key「' + v.label.trim() + '」已更新 ✓');
  } catch (e) { notify('更新 key 失败：' + e.message); }
}

/** 删除 key：二次确认；指派保留悬空并拦截生成，等重新指派，不静默回落。 */
async function keyPoolDeleteForm(k) {
  const assigned = (k.assigned_accounts || []).join('、');
  const ok = await appConfirm({
    icon: '🗑️', title: '删除 key：' + k.label, danger: true,
    message: '删除后尾号 …' + (k.tail || '') + ' 的 key 不能恢复。' +
      (assigned
        ? '当前已指派给：' + assigned + '。删除后这些账号该通道生成会被拦截（不用全局/他人 key），须重新指派。'
        : '当前未指派给任何账号。') +
      '用它提交的在途视频任务将无法查询（明示报错，不自动重生）。',
    okText: '删除 key'
  });
  if (!ok) return;
  try {
    await api('/api/admin/key-pool/keys/' + encodeURIComponent(k.id),
      { method: 'DELETE' });
    notify('key「' + k.label + '」已删除 ✓');
  } catch (e) { notify('删除 key 失败：' + e.message); }
}
