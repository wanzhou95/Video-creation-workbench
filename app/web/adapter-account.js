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
    <button class="btn btn-ghost btn-sm" id="acctLogoutBtn" style="display:block;width:100%;text-align:left;margin-top:6px">退出登录</button>`;
  document.body.appendChild(m);
  const ab = m.querySelector('#acctAdminBtn');
  if (ab) ab.onclick = () => { m.remove(); accountAdminDialog(); };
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
