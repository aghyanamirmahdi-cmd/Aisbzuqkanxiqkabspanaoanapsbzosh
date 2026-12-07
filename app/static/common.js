// ابزارهای مشترک: DOM امن (بدون innerHTML)، کلاینت API با CSRF، و اجزای رابط (آیکن، دیالوگ، جدول، حالت‌ها)
export function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
}
const P = { // مسیرهای آیکن ۲۴×۲۴ (خطی)
  check: 'M5 12l5 5 9-10', star: 'M6 6h12v12H6z M12 2l10 10-10 10L2 12z', home: 'M3 11l9-8 9 8 M5 10v10h5v-6h4v6h5V10', note: 'M6 3h9l4 4v14H6z M14 3v5h5 M9 13h6 M9 17h6',
  file: 'M14 3H6v18h12V7z M14 3v4h4', bell: 'M6 16v-5a6 6 0 0112 0v5l2 2H4z M10 21h4', activity: 'M3 12h4l3-8 4 16 3-8h4',
  settings: 'M4 7h10 M18 7h2 M4 17h2 M10 17h10 M14 4v6 M6 14v6', out: 'M9 4H5v16h4 M16 8l4 4-4 4 M20 12H9', search: 'M11 4a7 7 0 100 14 7 7 0 000-14z M20 20l-4-4',
  sun: 'M12 8a4 4 0 100 8 4 4 0 000-8z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5L19 19 M5 19l1.5-1.5 M17.5 6.5L19 5',
  moon: 'M20 14A8 8 0 0110 4a8 8 0 1010 10z', more: 'M5 12h.01 M12 12h.01 M19 12h.01', menu: 'M4 6h16 M4 12h16 M4 18h16', x: 'M6 6l12 12 M18 6L6 18',
  plus: 'M12 5v14 M5 12h14', trash: 'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13', edit: 'M4 20h4L19 9l-4-4L4 16z', dl: 'M12 4v11 M7 11l5 5 5-5 M5 20h14',
  lock: 'M6 11h12v9H6z M8 11V8a4 4 0 018 0v3', up: 'M12 19V5 M6 11l6-6 6 6', down: 'M12 5v14 M6 13l6 6 6-6', inbox: 'M3 13l3-8h12l3 8v6H3z M3 13h5l1 3h6l1-3h5',
  alert: 'M12 3l10 18H2z M12 10v5 M12 18h.01', refresh: 'M20 11a8 8 0 10-2 6 M20 4v7h-7', grid: 'M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z',
  users: 'M9 11a4 4 0 100-8 4 4 0 000 8z M2 21v-1a6 6 0 0112 0v1 M17 4a4 4 0 010 7 M22 21v-1a6 6 0 00-4-5.6', box: 'M12 3l9 5v8l-9 5-9-5V8z M3 8l9 5 9-5 M12 13v8',
  tag: 'M3 12V3h9l9 9-9 9z M7.5 7.5h.01', card: 'M3 6h18v12H3z M3 10h18', send: 'M21 3L3 11l7 3 3 7z M10 14l11-11', list: 'M5 6h14 M5 12h14 M5 18h9',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z', cap: 'M2 9l10-5 10 5-10 5z M6 11v5c3 2 9 2 12 0v-5', tool: 'M14 6a4 4 0 005 5l-9 9a2 2 0 01-3-3l9-9z', copy: 'M8 8h12v12H8z M16 8V4H4v12h4',
  book: 'M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2z M4 21V5 M8 7h7', timer: 'M12 8v5l3 2 M12 4a8 8 0 100 16 8 8 0 000-16z M9 2h6', chat: 'M4 5h16v11H9l-5 4z',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M12 9a3 3 0 100 6 3 3 0 000-6z', link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1 M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1',
  globe: 'M12 3a9 9 0 100 18 9 9 0 000-18z M3 12h18 M12 3c3 3 3 15 0 18 M12 3c-3 3-3 15 0 18', mark: 'M7 4h10v16l-5-4-5 4z', play: 'M7 5l12 7-12 7z', pause: 'M8 5v14 M16 5v14',
  skip: 'M5 5l10 7-10 7z M19 5v14', flag: 'M5 21V4 M5 4h12l-2 4 2 4H5', upload: 'M12 16V5 M7 9l5-5 5 5 M5 20h14', pin: 'M9 4h6l-1 6 3 3H7l3-3z M12 13v8', chevr: 'M9 6l6 6-6 6', chevl: 'M15 6l-6 6 6 6',
  'gamepad-2': 'M6 8h12a4 4 0 014 4v2a3 3 0 01-5 2l-1-2H8l-1 2a3 3 0 01-5-2v-2a4 4 0 014-4z M8 10v4 M6 12h4 M15 11h.01 M18 13h.01', heart: 'M12 20s-8-5-8-11a4.5 4.5 0 018-2 4.5 4.5 0 018 2c0 6-8 11-8 11z'
};
export function ico(n) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'i'); s.setAttribute('aria-hidden', 'true');
  for (const d of (P[n] || P.box).split(' M')) { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', (d[0] === 'M' ? '' : 'M') + d); s.append(p); }
  return s;
}
export const badge = (t, tone = '', icon) => h('span', { class: 'badge ' + tone }, icon ? ico(icon) : null, t);
let csrf = null, pending = 0, slowT = null, bar = null;
export const state = { user: null }, hooks = { on401: null };
const MSG = { 401: 'برای ادامه باید وارد شوید', 402: 'این ماژول نیاز به اشتراک دارد', 403: 'اجازه دسترسی ندارید', 404: 'مورد پیدا نشد', 413: 'حجم فایل یا سهمیه فضا بیش از حد مجاز است', 429: 'تعداد درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید', 501: 'این قابلیت هنوز فعال نشده است' };
function netStart() { if (pending++ === 0) slowT = setTimeout(() => { bar = h('div', { class: 'netbar', role: 'status' }, 'در حال بیدار شدن سرور… اولین درخواست ممکن است کمی طول بکشد'); document.body.append(bar); }, 3500); }
function netEnd() { if (--pending <= 0) { pending = 0; clearTimeout(slowT); if (bar) bar.remove(); bar = null; } }
async function raw(url, opt) {
  const ac = new AbortController(), t = setTimeout(() => ac.abort(), 60000);
  try { return await fetch(url, { ...opt, signal: ac.signal }); }
  catch (e) { throw new Error(e.name === 'AbortError' ? 'پاسخی از سرور نرسید؛ دوباره تلاش کنید' : 'اتصال به سرور برقرار نشد؛ اینترنت خود را بررسی کنید'); }
  finally { clearTimeout(t); }
}
async function refreshCsrf(force = false) {
  if (csrf && !force) return csrf;
  const r = await raw('/api/auth/csrf', { credentials: 'same-origin', cache: 'no-store' });
  let d = null; try { d = await r.json(); } catch (_) {}
  if (!r.ok || !d || typeof d.csrf !== 'string' || !d.csrf) {
    csrf = null;
    throw new Error('دریافت توکن امنیتی ناموفق بود؛ صفحه را تازه‌سازی و دوباره وارد شوید');
  }
  csrf = d.csrf;
  return csrf;
}
export async function api(method, url, body, isForm) {
  netStart();
  try {
    await refreshCsrf();
    const send = () => {
      const opt = { method, headers: { 'x-csrf-token': csrf }, credentials: 'same-origin' };
      if (body && !isForm) { opt.headers['content-type'] = 'application/json'; opt.body = JSON.stringify(body); }
      if (isForm) opt.body = body;
      return raw(url, opt);
    };
    let r = await send();
    // اگر نشست در تب دیگر تازه شده باشد، فقط خطای مشخص CSRF را یک‌بار با توکن جدید تکرار می‌کنیم.
    if (r.status === 403) {
      let check = null; try { check = await r.clone().json(); } catch (_) {}
      if (check && check.detail === 'CSRF token نامعتبر است') {
        await refreshCsrf(true);
        r = await send();
      }
    }
    if (r.status === 204) return null;
    let d = null; try { d = await r.json(); } catch (_) {}
    if (!r.ok) {
      const m = d && d.detail, e = new Error(typeof m === 'string' ? m : Array.isArray(m) ? m.map(x => x.msg).join('، ') : MSG[r.status] || (r.status >= 500 ? 'خطای سرور؛ کمی بعد دوباره تلاش کنید' : 'خطا'));
      e.status = r.status; e.fields = {};
      if (Array.isArray(m)) for (const x of m) if (x.loc) e.fields[x.loc[x.loc.length - 1]] = x.msg;
      if (r.status === 401 && !url.startsWith('/api/auth/') && hooks.on401) hooks.on401();
      throw e;
    }
    if (d && d.csrf) csrf = d.csrf;
    return d;
  } finally { netEnd(); }
}
let tbox = null;
export function toast(msg, err) {
  if (!tbox) { tbox = h('div', { class: 'toasts', 'aria-live': 'polite' }); document.body.append(tbox); }
  const t = h('div', { class: 'toast' + (err ? ' err' : ''), role: err ? 'alert' : 'status', onclick: () => t.remove() }, msg);
  tbox.append(t); setTimeout(() => t.remove(), err ? 6000 : 3500);
}
// اجرای امن اکشن: دکمه حین کار غیرفعال می‌شود و خطا به toast می‌رود
export const guard = fn => async (e, ...a) => {
  const b = e && e.currentTarget; if (b && b.disabled) return;
  if (b && b.setAttribute) { b.disabled = true; b.setAttribute('aria-busy', 'true'); }
  try { await fn(e, ...a); } catch (x) { toast(x.message, true); }
  finally { if (b && b.removeAttribute) { b.disabled = false; b.removeAttribute('aria-busy'); } }
};
export function applyTheme(t) { document.documentElement.dataset.theme = t || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); }
applyTheme();
const dt = d => { const x = d ? new Date(d + 'Z') : null; return x && !isNaN(x) ? x : null; };
export const fmt = d => dt(d) ? dt(d).toLocaleString('fa-IR') : '—';
export const fmtD = d => dt(d) ? dt(d).toLocaleDateString('fa-IR') : '—';
export const fa = n => n == null || n === '' ? '—' : Number(n).toLocaleString('fa-IR');
export const bytes = n => n > 1048576 ? fa(+(n / 1048576).toFixed(1)) + ' مگابایت' : fa(Math.ceil(n / 1024)) + ' کیلوبایت';
let uid = 0;
export function field(label, input, hint) {
  const id = 'f' + (++uid); input.id = id;
  const err = h('div', { class: 'ferr', id: id + 'e', role: 'alert' });
  const w = h('div', { class: 'field' }, h('label', { for: id }, label), input, hint ? h('div', { class: 'hint', id: id + 'h' }, hint) : null, err);
  if (hint) input.setAttribute('aria-describedby', id + 'h');
  w.setError = m => { err.textContent = m || ''; input.classList.toggle('bad', !!m); if (m) { input.setAttribute('aria-invalid', 'true'); input.setAttribute('aria-describedby', id + 'e'); } else input.removeAttribute('aria-invalid'); return !m; };
  return w;
}
export function openModal(title, ...body) {
  const id = 'm' + (++uid), dlg = h('dialog', { class: 'modal', 'aria-labelledby': id }), box = h('div', { class: 'mbody' }, body);
  dlg.append(h('div', { class: 'mhead' }, h('h2', { id, style: null }, title), h('button', { class: 'btn ghost icon sm', type: 'button', 'aria-label': 'بستن', onclick: () => dlg.close() }, ico('x'))), box);
  dlg.addEventListener('close', () => dlg.remove()); dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  document.body.append(dlg); dlg.showModal();
  return { el: dlg, close: () => dlg.close(), set: (...n) => box.replaceChildren(...n) };
}
export function confirmBox(title, text, ok = 'تایید', danger = true) {
  return new Promise(res => {
    let v = false; const m = openModal(title, h('p', {}, text), h('div', { class: 'row end' },
      h('button', { class: 'btn sec', type: 'button', autofocus: true, onclick: () => m.close() }, 'انصراف'),
      h('button', { class: 'btn' + (danger ? ' dan' : ''), type: 'button', onclick: () => { v = true; m.close(); } }, ok)));
    m.el.addEventListener('close', () => res(v));
  });
}
export const skeleton = (kind = 'rows') => kind === 'grid'
  ? h('div', { class: 'grid' }, [1, 2, 3, 4, 5, 6].map(() => h('div', { class: 'sk card' })), h('span', { class: 'sr' }, 'در حال بارگذاری…'))
  : h('div', {}, [1, 2, 3, 4].map(() => h('div', { class: 'sk line' })), h('span', { class: 'sr' }, 'در حال بارگذاری…'));
export const empty = (icon, title, text, action) => h('div', { class: 'state' }, ico(icon), h('h3', {}, title), text ? h('p', {}, text) : null, action || null);
export const errorState = (e, retry) => h('div', { class: 'state bad', role: 'alert' }, ico('alert'), h('h3', {}, 'خطا در دریافت اطلاعات'), h('p', {}, e.message),
  h('button', { class: 'btn sec', type: 'button', onclick: retry }, ico('refresh'), 'تلاش مجدد'));
export async function load(box, loader, build, skel = 'rows') {
  box.replaceChildren(skeleton(skel)); box.setAttribute('aria-busy', 'true');
  try { const d = await loader(); box.replaceChildren(...[].concat(build(d))); }
  catch (e) { box.replaceChildren(errorState(e, () => load(box, loader, build, skel))); }
  finally { box.removeAttribute('aria-busy'); }
}
// جدول با جست‌وجو و صفحه‌بندی سمت کلاینت؛ cols: [عنوان، (ردیف)=>گره/متن]
export function dataTable({ cols, rows, size = 10, search = true, emptyText = 'موردی برای نمایش نیست', label = 'جدول' }) {
  let q = '', pg = 0; const body = h('tbody'), info = h('span', { class: 'mut', 'aria-live': 'polite' });
  const prev = h('button', { class: 'btn sec sm', type: 'button', onclick: () => { pg--; draw(); } }, 'قبلی'), next = h('button', { class: 'btn sec sm', type: 'button', onclick: () => { pg++; draw(); } }, 'بعدی');
  const wrap = h('div', {}), pager = h('div', { class: 'pager' }, info, h('div', { class: 'row' }, prev, next));
  const hay = r => Object.values(r).filter(v => v == null || typeof v !== 'object').join(' ').toLowerCase();
  function draw() {
    const f = rows.filter(r => !q || hay(r).includes(q)), pages = Math.max(1, Math.ceil(f.length / size)); pg = Math.min(Math.max(pg, 0), pages - 1);
    body.replaceChildren(...f.slice(pg * size, pg * size + size).map(r => h('tr', {}, cols.map(c => h('td', {}, c[1](r))))));
    wrap.replaceChildren(...(f.length ? [h('div', { class: 'scroll' }, h('table', { 'aria-label': label }, h('thead', {}, h('tr', {}, cols.map(c => h('th', { scope: 'col' }, c[0])))), body))] : [empty('inbox', emptyText)]));
    info.textContent = `${fa(f.length)} مورد · صفحه ${fa(pg + 1)} از ${fa(pages)}`; prev.disabled = pg === 0; next.disabled = pg >= pages - 1; pager.hidden = f.length <= size;
  }
  const s = search ? h('div', { class: 'search' }, ico('search'), h('input', { type: 'search', 'aria-label': 'جست‌وجو در جدول', placeholder: 'جست‌وجو…', oninput: e => { q = e.target.value.trim().toLowerCase(); pg = 0; draw(); } })) : null;
  draw(); return h('div', { class: 'card' }, s, s ? h('p') : null, wrap, pager);
}
// پوسته مشترک: منوی کناری (در موبایل کشویی) + نوار بالا + نوار پایین اختیاری
export function shell({ brand, groups, bottom = [], tail = [] }) {
  const side = h('nav', { class: 'side', 'aria-label': 'منوی اصلی' }), scrim = h('div', { class: 'scrim', onclick: () => set(false) }), main = h('main', { class: 'main', id: 'main', tabindex: '-1' });
  const menuBtn = h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'باز کردن منو', 'aria-expanded': 'false', onclick: () => set(!side.classList.contains('open')) }, ico('menu'));
  const set = o => { side.classList.toggle('open', o); scrim.classList.toggle('open', o); menuBtn.setAttribute('aria-expanded', o); if (o) side.querySelector('a,button').focus(); };
  addEventListener('keydown', e => { if (e.key === 'Escape' && side.classList.contains('open')) { set(false); menuBtn.focus(); } });
  const link = it => it.href !== undefined || it.key ? h('a', { class: 'nav', href: it.href ?? '#' + it.key, 'data-k': it.key || '', onclick: () => set(false) }, ico(it.icon), it.label, it.badge ? h('span', { class: 'cnt' }, fa(it.badge)) : null)
    : h('button', { class: 'nav', type: 'button', onclick: guard(async () => { set(false); await it.run(); }) }, ico(it.icon), it.label);
  const themeBtn = h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'تغییر حالت تاریک/روشن', onclick: guard(async () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; applyTheme(t); if (shell.onTheme) await shell.onTheme(t); }) }, ico('moon'));
  const bnav = h('nav', { class: 'bnav', 'aria-label': 'ناوبری سریع' });
  function build(gs, bt, tl) {
    side.replaceChildren(...[h('div', { class: 'brand' }, ico('star'), brand), gs.map(g => [g.title ? h('div', { class: 'grp' }, g.title) : null, g.items.map(link)]), h('div', { class: 'grow' }), tl.map(link)].flat(Infinity).filter(Boolean));
    bnav.replaceChildren(...bt.map(link), h('button', { class: 'nav', type: 'button', onclick: () => set(true) }, ico('more'), 'بیشتر')); bnav.hidden = !bt.length;
  }
  build(groups, bottom, tail);
  const el = h('div', { class: 'app' }, h('div', { class: 'topbar' }, menuBtn, h('div', { class: 'brand' }, ico('star'), brand), h('span', { class: 'grow' }), themeBtn), side, scrim, main, bnav);
  return { el, main, rebuild: build, close: () => set(false), mark(k) { el.querySelectorAll('.nav[data-k]').forEach(a => a.dataset.k === k ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')); }, themeBtn };
}
