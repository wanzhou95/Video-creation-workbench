/* confirm：统一确认/表单/提示弹窗（架构拆分3a自adapter.js逐字搬出，去一层缩进）。
   classic script顺序加载，顶层声明进全局词法环境，裸名引用不变。 */
/* =========================================================
   统一确认框：替掉浏览器原生确认弹窗（那玩意儿是浏览器 chrome，
   跟这套深色 UI 完全不搭，也无法换按钮文案）
   ========================================================= */
let _cfStyleDone = false;
function _ensureConfirmStyle() {
  if (_cfStyleDone) return;
  _cfStyleDone = true;
  const s = document.createElement('style');
  s.textContent = `
    #appConfirm .box,#appForm .box{padding:22px 22px 18px}
    #appConfirm .box{width:min(500px,100%)}
    #appConfirm h3,#appForm h3{font-size:16px;font-weight:650;margin-bottom:4px}
    #appConfirm .sub,#appForm .sub{font-size:12px;color:var(--txt2);margin-bottom:14px;
      line-height:1.65;padding:8px 11px;border-radius:9px;
      background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.06)}
    #appConfirm .cf-msg{font-size:13px;line-height:1.7;color:var(--txt);white-space:pre-wrap}
    .cf-rows{display:flex;flex-direction:column;gap:2px;margin:4px 0 2px;
      background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);
      border-radius:12px;padding:8px 12px}
    .cf-row{display:grid;grid-template-columns:88px minmax(0,1fr);gap:12px;
      padding:6px 0;font-size:13px;line-height:1.6;align-items:start}
    .cf-row+.cf-row{border-top:1px solid rgba(255,255,255,.05)}
    .cf-row .cf-k{color:var(--txt2);font-size:12px;padding-top:1px;white-space:nowrap}
    .cf-row .cf-v{color:var(--txt);word-break:break-word;min-width:0}
    .cf-row .cf-v.cf-trunc{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .cf-row.cf-cost .cf-v{color:#ffd08a;font-weight:600}
    .cf-note{margin-top:10px;padding:9px 12px;border-radius:10px;font-size:12.5px;
      line-height:1.65;color:var(--txt2);background:rgba(120,160,255,.08);
      border:1px solid rgba(120,160,255,.22);white-space:pre-wrap;word-break:break-word}
    .cf-note.cf-warn{color:#f5c98a;background:rgba(245,179,1,.08);
      border-color:rgba(245,179,1,.30)}
    .cf-note.cf-danger-note{color:#f0b6b0;background:rgba(226,105,95,.10);
      border-color:rgba(226,105,95,.35)}
    @media (max-width:560px){
      #appConfirm .box,#appForm .box{padding:18px 16px 14px}
      .cf-row{grid-template-columns:72px minmax(0,1fr);gap:9px}
      .cf-actions{flex-wrap:wrap}
      .cf-actions .btn{flex:1 1 auto}
    }
    #appConfirm .cf-detail{margin-top:10px;padding:9px 11px;border-radius:9px;font-size:11.5px;line-height:1.6;
      background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.07);color:var(--txt2);
      max-height:132px;overflow:auto;word-break:break-word}
    /* .cf-actions 两套弹窗共用，不能只挂在 #appConfirm 上，否则表单弹窗的按钮会跑到左边 */
    .cf-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:18px}
    .cf-actions .btn{min-height:44px;padding:10px 22px;font-size:14px;font-weight:600;border-radius:10px}
    #appConfirm .cf-danger{background:linear-gradient(135deg,#e5484d,#c93b40);color:#fff}
    #appConfirm .cf-danger:hover{filter:brightness(1.08)}
    #appConfirm .btn:focus-visible,#appForm .btn:focus-visible{
      outline:2px solid rgba(140,175,255,.35);outline-offset:2px}
    #appConfirm .cf-danger:focus-visible{outline-color:rgba(229,72,77,.45)}
  `;
  document.head.appendChild(s);
}

/* 确认框结构化信息行：rows=[{label,value,tone:'cost'|''}] 渲染标签-值两列；
   长值（路径/文件名）单行截断、悬停 title 看全。message 里「标签：值」行
   自动结构化（旧调用不用改），⚠/⛔ 行进警告色块，其余行进说明色块。 */
function _cfRowHtml(r) {
  const v = String(r.value == null ? '' : r.value);
  const trunc = r.trunc || v.length > 52;
  return '<div class="cf-row' + (r.tone === 'cost' ? ' cf-cost' : '') + '">' +
    '<span class="cf-k">' + esc(r.label) + '</span>' +
    '<span class="cf-v' + (trunc ? ' cf-trunc' : '') + '"' +
    (trunc ? ' title="' + esc(v) + '"' : '') + '>' + esc(v) + '</span></div>';
}
function _cfRowsHtml(rows) {
  const list = (rows || []).filter(r => r && r.label && String(r.value == null ? '' : r.value) !== '');
  return list.length ? '<div class="cf-rows">' + list.map(_cfRowHtml).join('') + '</div>' : '';
}
function _cfMessageHtml(message) {
  const lines = String(message || '').split('\n').map(x => x.trim()).filter(Boolean);
  if (!lines.length) return '';
  let html = '', rows = [];
  const flush = () => { html += _cfRowsHtml(rows); rows = []; };
  lines.forEach(ln => {
    const m = ln.match(/^([^\s：:，。；、⚠⛔]{2,14}(?:（[^）]{1,10}）)?)[：:]\s*(.+)$/);
    if (/^[⚠⛔]/.test(ln)) {
      flush();
      html += '<div class="cf-note ' + (ln.startsWith('⛔') ? 'cf-danger-note' : 'cf-warn') +
        '">' + esc(ln) + '</div>';
    } else if (m) {
      rows.push({ label: m[1], value: m[2],
        tone: /费用|总价|价格|预计|预估/.test(m[1]) ? 'cost' : '' });
    } else {
      flush();
      html += '<div class="cf-note">' + esc(ln) + '</div>';
    }
  });
  flush();
  return html;
}

/**
 * 应用内确认框。用法：const ok = await appConfirm({title, message, okText, danger});
 * 支持 rows 结构化信息行、note 说明色块；Enter 确认 / Esc 取消 / 点遮罩取消。
 */
function _appConfirmOnce(opts) {
  const o = Object.assign({
    title: '确认操作', sub: '', message: '', detail: '',
    okText: '确定', cancelText: '取消', danger: false, icon: '⚠️'
  }, opts || {});
  _ensureConfirmStyle();
  return new Promise(resolve => {
    const prevFocus = document.activeElement;
    const el = document.createElement('div');
    el.className = 'modal on';
    el.id = 'appConfirm';
    el.innerHTML = '<div class="box">' +
      '<h3>' + o.icon + ' ' + esc(o.title) + '</h3>' +
      (o.sub ? '<div class="sub">' + esc(o.sub) + '</div>' : '') +
      _cfRowsHtml(o.rows) +
      (o.message ? _cfMessageHtml(o.message) : '') +
      (o.note ? '<div class="cf-note' + (o.danger ? ' cf-warn' : '') + '">' +
        esc(o.note) + '</div>' : '') +
      (o.detail ? '<div class="cf-detail">' + esc(o.detail) + '</div>' : '') +
      '<div class="cf-actions">' +
        (o.extraAction ? '<button class="btn btn-ghost" data-cf="extra" style="margin-right:auto">' +
          esc(o.extraAction.label) + '</button>' : '') +
        (o.hideCancel ? '' : '<button class="btn btn-ghost" data-cf="0">' + esc(o.cancelText) + '</button>') +
        '<button class="btn ' + (o.danger ? 'cf-danger' : 'btn-primary') + '" data-cf="1">' + esc(o.okText) + '</button>' +
      '</div></div>';
    document.body.appendChild(el);

    const okBtn = el.querySelector('[data-cf="1"]');
    let settled = false;
    const finish = (v) => {
      if (settled) return;
      settled = true;
      document.removeEventListener('keydown', onKey, true);
      el.remove();
      if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) {} }
      resolve(v);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); finish(false); }
      else if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    };
    el.querySelectorAll('[data-cf]').forEach(b => {
      b.onclick = () => finish(b.dataset.cf === 'extra' ? 'extra' : b.dataset.cf === '1');
    });
    el.onclick = (e) => { if (e.target === el) finish(false); };
    document.addEventListener('keydown', onKey, true);
    setTimeout(() => { try { okBtn.focus(); } catch (e) {} }, 30);
  });
}


/**
 * 应用内表单弹窗：替掉原生 prompt 链（新建项目原来要连点 4 次 prompt）。
 * const v = await appForm({title, fields:[{key,label,type,value,placeholder,hint,options}], validate});
 * 返回字段对象；取消返回 null。
 */
function _appFormOnce(opts) {
  const o = Object.assign({ title: '填写信息', icon: '✏️', sub: '', okText: '确定', cancelText: '取消', fields: [] }, opts || {});
  _ensureConfirmStyle();
  if (!document.getElementById('appFormStyle')) {
    const s = document.createElement('style');
    s.id = 'appFormStyle';
    s.textContent = `
      #appForm .box{width:min(520px,100%)}
      #appForm .cf-field{margin-top:12px}
      #appForm .cf-field label{display:block;font-size:11.5px;color:var(--txt2);margin-bottom:5px}
      #appForm .cf-field .input,#appForm .cf-field select{width:100%;box-sizing:border-box;
        background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:9px 11px;
        color:var(--txt);font-size:13px;font-family:inherit;outline:none}
      #appForm .cf-field .input::placeholder{color:rgba(255,255,255,.22)}
      #appForm .cf-field .input:focus,#appForm .cf-field select:focus{border-color:rgba(140,175,255,.55)}
      #appForm .cf-hint{font-size:11px;color:var(--txt3);margin-top:4px}
      #appForm .cf-imgs{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
      #appForm .cf-img{position:relative;aspect-ratio:4/3;border-radius:8px;overflow:hidden;
        border:2px solid transparent;background:#0f1216;cursor:pointer}
      #appForm .cf-img img{width:100%;height:100%;object-fit:contain;display:block}
      #appForm .cf-img.on{border-color:rgba(140,175,255,.9)}
      #appForm .cf-img span{position:absolute;left:0;right:0;bottom:0;font-size:10px;padding:2px 4px;
        background:rgba(0,0,0,.66);color:#cfd6e0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      #appForm .cf-img .tick{position:absolute;top:4px;right:4px;width:16px;height:16px;border-radius:50%;
        background:#4a7dff;color:#fff;font-size:11px;display:none;place-items:center}
      #appForm .cf-img.on .tick{display:grid}
      #appForm .cf-err{display:none;position:sticky;bottom:56px;z-index:3;margin-top:12px;padding:8px 11px;border-radius:8px;font-size:12px;
        background:rgba(226,105,95,.10);border:1px solid rgba(226,105,95,.35);color:#f0b6b0}
      #appForm .cf-actions{position:sticky;bottom:-18px;background:#12151a;padding:12px 0 2px;
        margin-top:16px;z-index:2}
    `;
    document.head.appendChild(s);
  }
  return new Promise(resolve => {
    const prevFocus = document.activeElement;
    const el = document.createElement('div');
    el.className = 'modal on';
    el.id = 'appForm';
    const body = o.fields.map(f => {
      const id = 'cf_' + f.key;
      let ctrl;
      if (f.type === 'images') {
        // 缩略图单选：登记实景时直接从已上传的图里挑，比让人手打文件名靠谱
        ctrl = '<div class="cf-imgs" id="' + id + '" data-value="' + esc(f.value || '') + '">' +
          (f.options || []).map(op =>
            '<div class="cf-img' + (op.value === f.value ? ' on' : '') + '" data-v="' + esc(op.value) + '">' +
              '<img src="' + esc(op.url || '') + '" alt="" loading="lazy">' +
              '<div class="tick">✓</div>' +
              '<span>' + esc(op.label || op.value) + '</span>' +
            '</div>').join('') + '</div>';
      } else if (f.type === 'textarea') {
        const pv = f.previewOf
          ? ' data-pv-fixed="cf_' + esc(f.previewOf.fixed || '') +
            '" data-pv-variable="cf_' + esc(f.previewOf.variable || '') +
            '" data-pv-instruction="cf_' +
            esc(f.previewOf.instruction || '') + '"' : '';
        ctrl = '<textarea class="input" id="' + id + '" rows="' +
          (f.rows || 5) + '"' + (f.readonly ? ' readonly' : '') + pv +
          ' placeholder="' + esc(f.placeholder || '') + '">' +
          esc(f.value || '') + '</textarea>';
        if (f.collapsed) {
          ctrl = '<details' + (f.open ? ' open' : '') +
            '><summary style="cursor:pointer;font-size:12px;' +
            'color:var(--txt2)">' + esc(f.summary || '展开查看') +
            '</summary>' + ctrl + '</details>';
        }
      } else if (f.type === 'select') {
        ctrl = '<select id="' + id + '">' + (f.options || []).map(op =>
          '<option value="' + esc(op.value) + '"' + (op.value === f.value ? ' selected' : '') +
          (op.disabled ? ' disabled' : '') + '>' + esc(op.label) + '</option>'
        ).join('') + '</select>';
      } else {
        ctrl = '<input class="input" id="' + id + '" type="' + (f.type || 'text') + '" value="' + esc(f.value || '') +
          '" placeholder="' + esc(f.placeholder || '') + '"' + (f.type === 'number' ? ' min="1" max="300"' : '') + '>';
      }
      return '<div class="cf-field"><label for="' + id + '">' + esc(f.label) + '</label>' + ctrl +
        (f.hint ? '<div class="cf-hint">' + esc(f.hint) + '</div>' : '') + '</div>';
    }).join('');
    el.innerHTML = '<div class="box">' +
      '<h3>' + o.icon + ' ' + esc(o.title) + '</h3>' +
      (o.sub ? '<div class="sub">' + esc(o.sub) + '</div>' : '') +
      '<div class="cf-rows-slot">' + _cfRowsHtml(o.rows) + '</div>' +
      body +
      '<div class="cf-err" id="cfErr"></div>' +
      '<div class="cf-actions">' +
        (o.extraAction ? '<button class="btn btn-ghost" data-cf="extra" style="margin-right:auto">' +
          esc(o.extraAction.label) + '</button>' : '') +
        '<button class="btn btn-ghost" data-cf="0">' + esc(o.cancelText) + '</button>' +
        '<button class="btn btn-primary" data-cf="1">' + esc(o.okText) + '</button>' +
      '</div></div>';
    document.body.appendChild(el);

    const errBox = el.querySelector('#cfErr');
    const collect = () => {
      const v = {};
      o.fields.forEach(f => {
        const n = el.querySelector('#cf_' + f.key);
        if (f.type === 'images') v[f.key] = ((n && n.dataset.value) || '').trim();
        else v[f.key] = n ? n.value.trim() : '';
      });
      return v;
    };
    // 缩略图点选
    el.querySelectorAll('.cf-imgs').forEach(box => {
      box.addEventListener('click', ev2 => {
        const cell = ev2.target.closest('.cf-img');
        if (!cell) return;
        box.querySelectorAll('.cf-img').forEach(c => c.classList.remove('on'));
        cell.classList.add('on');
        box.dataset.value = cell.dataset.v;
      });
    });
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      document.removeEventListener('keydown', onKey, true);
      el.remove();
      if (prevFocus && prevFocus.focus) { try { prevFocus.focus(); } catch (e) {} }
      resolve(val);
    };
    const submit = () => {
      const v = collect();
      const msg = typeof o.validate === 'function' ? o.validate(v) : '';
      if (msg) {
        errBox.style.display = 'block';
        errBox.textContent = msg;
        return;
      }
      finish(v);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); finish(null); }
      else if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
    };
    const helpers = {
      el,
      collect,
      setSub: (t) => { const n = el.querySelector('.sub'); if (n) n.textContent = t; },
      setRows: (rows) => { const n = el.querySelector('.cf-rows-slot');
        if (n) n.innerHTML = _cfRowsHtml(rows); },
      setOkText: (t) => { const n = el.querySelector('[data-cf="1"]'); if (n) n.textContent = t; },
      set: (k, val) => { const n = el.querySelector('#cf_' + k); if (n && 'value' in n) n.value = val; },
      note: (msg, isErr) => { errBox.style.display = msg ? 'block' : 'none'; errBox.textContent = msg || '';
        errBox.style.background = isErr ? 'rgba(226,105,95,.10)' : 'rgba(120,160,255,.10)';
        errBox.style.borderColor = isErr ? 'rgba(226,105,95,.35)' : 'rgba(120,160,255,.35)';
        errBox.style.color = isErr ? '#f0b6b0' : '#bcd2ff';
        if (msg) { try { errBox.scrollIntoView({ block: 'nearest' }); } catch (e) {} } },
      alive: () => !settled,
      close: (val) => finish(val === undefined ? null : val)
    };
    /* 双框全文预览：固定框+差异框(+修改意见)实时拼接，
       与后端 _assemble_asset_prompt 同口径，预览=提交 */
    el.querySelectorAll('[data-pv-fixed]').forEach(pvEl => {
      const upd = () => {
        const g = id2 => {
          const n = id2 && el.querySelector('#' + id2);
          return n ? n.value.trim() : '';
        };
        let full = g(pvEl.dataset.pvFixed);
        const varText = g(pvEl.dataset.pvVariable);
        if (varText) full = full ? full + '\n' + varText : varText;
        const instr = g(pvEl.dataset.pvInstruction);
        if (instr) full += '\n【修改意见·最高优先级，必须遵守】' + instr;
        pvEl.value = full;
      };
      [pvEl.dataset.pvFixed, pvEl.dataset.pvVariable,
       pvEl.dataset.pvInstruction].forEach(id2 => {
        const n = id2 && el.querySelector('#' + id2);
        if (n) n.addEventListener('input', upd);
      });
      upd();
    });
    el.querySelectorAll('[data-cf]').forEach(b => {
      b.onclick = async () => {
        if (b.dataset.cf === 'extra') {
          const label = b.textContent;
          b.disabled = true; b.textContent = '⏳ 生成中…';
          try { await o.extraAction.onClick(helpers); }
          catch (e) { helpers.note('自动填写失败：' + e.message, true);
            notify('自动填写失败：' + e.message); }
          b.disabled = false; b.textContent = label;
        } else if (b.dataset.cf === '1') submit();
        else finish(null);
      };
    });
    if (typeof o.onOpen === 'function') { try { o.onOpen(helpers); } catch (e) {} }
    el.onclick = (e) => { if (e.target === el) finish(null); };
    document.addEventListener('keydown', onKey, true);
    setTimeout(() => {
      const first = el.querySelector('.cf-field .input, .cf-field select');
      if (first) { try { first.focus(); if (first.value && first.select) first.select(); } catch (e) {} }
    }, 30);
  });
}
/* 弹窗串行队列（2026-12-19 遮罩残留修复）：差异化自动确认与
   批量计费确认曾叠开两个 .modal.on，关掉上层后下层遮罩残留
   整页变暗、Enter 还会同时结算两个。现在同一时刻只开一个，
   后到的排队；每个弹窗结算时清掉同名残留遮罩。 */
let _dialogChain = Promise.resolve();
const _queueDialog = fn => {
  const run = () => Promise.resolve().then(fn).finally(() => {
    document.querySelectorAll('#appConfirm,#appForm').forEach(el => el.remove());
  });
  const p = _dialogChain.then(run, run);
  _dialogChain = p.catch(() => {});
  return p;
};
function appConfirm(opts) { return _queueDialog(() => _appConfirmOnce(opts)); }
function appForm(opts) { return _queueDialog(() => _appFormOnce(opts)); }
window.appConfirm = appConfirm;
window.appForm = appForm;

/**
 * 应用内输入弹窗。const v = await appPrompt({title, message, value, options, placeholder});
 * options 给了就渲染下拉选择；取消返回 null，确认返回输入/选中字符串。
 */
async function appPrompt(opts) {
  const o = Object.assign({ title: '请输入', icon: '✏️', message: '', value: '',
    placeholder: '', options: null, okText: '确定', cancelText: '取消', label: '' }, opts || {});
  const r = await appForm({ title: o.title, icon: o.icon, sub: o.message,
    okText: o.okText, cancelText: o.cancelText,
    fields: [{ key: 'v', label: o.label || o.title,
      type: o.options ? 'select' : 'text', value: o.value,
      placeholder: o.placeholder, options: o.options || undefined }] });
  return r ? r.v : null;
}
window.appPrompt = appPrompt;

/** 应用内提示弹窗（重要结果用；轻提示走 toast）。 */
function appAlert(opts) {
  const o = typeof opts === 'string' ? { message: opts } : (opts || {});
  return appConfirm(Object.assign({ icon: 'ℹ️', title: '提示', okText: '知道了',
    hideCancel: true }, o));
}
window.appAlert = appAlert;

/** 按地点名猜封面插图类型（beach/street/balcony/room），仅用于原型占位图。 */
function guessKind(place) {
  if (/沙滩|海边/.test(place)) return 'beach';
  if (/街|巷|路/.test(place)) return 'street';
  if (/阳台|露台|天台/.test(place)) return 'balcony';
  return 'room';
}
