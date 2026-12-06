import { h, api, state, toast, guard, applyTheme, fmt, fmtD, fa, bytes, ico, badge, field, confirmBox, empty, errorState, load, shell, hooks } from '/static/common.js?v=20261206-2';
const root = document.getElementById('root');
let mods = [], dash = null, sh = null, q = '';

hooks.on401 = () => { toast('نشست شما پایان یافته است؛ دوباره وارد شوید', true); authView(); };
async function boot() {
  try { state.user = (await api('GET', '/api/auth/me')).user; applyTheme(state.user.prefs.theme); await start(); }
  catch (e) { applyTheme(); if (e.status && e.status !== 401) toast(e.message, true); authView(); }
}

function authView(mode = 'login') {
  const reg = mode === 'register', pw = h('input', { type: 'password', autocomplete: reg ? 'new-password' : 'current-password' });
  const F = { email: h('input', { type: 'email', autocomplete: 'email', dir: 'ltr' }), password: pw };
  if (reg) F.name = h('input', { autocomplete: 'name' });
  const W = { name: reg && field('نام', F.name), email: field('ایمیل', F.email), password: field('رمز عبور', pw, reg ? 'حداقل ۱۰ کاراکتر با حروف بزرگ، کوچک و عدد' : null) };
  const submit = guard(async e => {
    e.preventDefault?.();
    const email = F.email.value.trim(), ok = [W.email.setError(/^\S+@\S+\.\S+$/.test(email) ? '' : 'ایمیل معتبر وارد کنید'), W.password.setError(pw.value ? '' : 'رمز عبور را وارد کنید')];
    if (reg) ok.push(W.name.setError(F.name.value.trim() ? '' : 'نام را وارد کنید'));
    if (ok.includes(false)) return;
    const body = { email, password: pw.value }; if (reg) body.name = F.name.value.trim();
    try { state.user = (await api('POST', '/api/auth/' + mode, body)).user; }
    catch (x) { for (const [k, m] of Object.entries(x.fields || {})) W[k]?.setError(m); if (!Object.keys(x.fields || {}).length) W.password.setError(x.message); throw x; }
    applyTheme(state.user.prefs.theme); await start();
  });
  const form = h('form', { novalidate: true, onsubmit: submit }, reg ? W.name : null, W.email, W.password,
    h('button', { class: 'btn wide', type: 'submit' }, reg ? 'ساخت حساب' : 'ورود'));
  root.replaceChildren(h('div', { class: 'auth' }, h('div', { class: 'card' }, h('div', { class: 'brand' }, ico('star'), 'پلتفرم من'), h('h2', {}, reg ? 'ثبت‌نام' : 'ورود به حساب'), h('p'), form,
    h('p', { class: 'mut' }, reg ? 'حساب دارید؟ ' : 'حساب ندارید؟ ', h('a', { href: '#', onclick: e => { e.preventDefault(); authView(reg ? 'login' : 'register'); } }, reg ? 'ورود' : 'ثبت‌نام')))));
  F.email.focus();
}

const VIEWS = {}; let cur = 'home', gen = 0;
const leaving = [], onLeave = f => leaving.push(f);   // پاک‌سازی ماژول‌ها هنگام خروج از صفحه
async function start() {
  shell.onTheme = t => api('PATCH', '/api/me/settings', { theme: t });
  sh = shell({ brand: 'پلتفرم من', groups: [], bottom: [] }); root.replaceChildren(sh.el);
  addEventListener('hashchange', route); await route();
}
async function refreshDash() {
  dash = await api('GET', '/api/me/dashboard'); mods = dash.modules;
  const own = state.user.role === 'owner', run = async () => { await api('POST', '/api/auth/logout'); location.reload(); };
  const ms = mods.filter(m => m.access && VIEWS['m:' + m.key]).map(m => ({ key: 'm:' + m.key, icon: m.key === 'study' ? 'cap' : m.key === 'mindtrack' ? 'activity' : m.key === 'anki' ? 'card' : m.key === 'smart_screen' ? 'search' : m.key === 'question_bank' ? 'file' : 'tool', label: m.name }));
  const core = [{ key: 'home', icon: 'home', label: 'داشبورد' }, { key: 'notes', icon: 'note', label: 'یادداشت‌ها' }, { key: 'files', icon: 'file', label: 'فایل‌ها' }, { key: 'notifs', icon: 'bell', label: 'اعلان‌ها', badge: dash.unread }];
  sh.rebuild([{ items: core }, ms.length ? { title: 'ماژول‌ها', items: ms } : { items: [] }, { title: 'حساب', items: [{ key: 'activity', icon: 'activity', label: 'فعالیت‌ها' }, { key: 'settings', icon: 'settings', label: 'تنظیمات' }] }],
    core, [{ icon: 'moon', label: 'حالت تاریک/روشن', run: async () => sh.themeBtn.click() }, ...(own ? [{ href: '/admin', icon: 'shield', label: 'پنل سازنده' }] : []), { icon: 'out', label: 'خروج', run }]);
  sh.mark(cur);
}
async function route() {
  for (const f of leaving.splice(0)) { try { f(); } catch (_) { /* ignore */ } }
  const my = ++gen; cur = decodeURIComponent(location.hash.slice(1)) || 'home'; if (!VIEWS[cur]) cur = 'home';
  sh.main.replaceChildren(h('div', { class: 'sk card' })); sh.mark(cur);
  await load(sh.main, async () => { await refreshDash(); return dash; }, d => {
    if (my !== gen) return []; const box = h('div', { class: 'stack' }); VIEWS[cur](box, d); return box; }, 'grid');
  sh.main.focus({ preventScroll: true });
}
const head = (t, ...x) => h('div', { class: 'head' }, h('h2', {}, t), ...x);
const nameOf = m => m.name;

VIEWS.home = (main, d) => {
  const grid = h('div', { class: 'grid' }), s = d.subscription[0], tiles = m => m.image_url ? h('img', { src: m.image_url, alt: '', onerror: e => e.target.replaceWith(m.icon || '🧩') }) : m.icon;
  const move = async (m, dir) => { const i = mods.indexOf(m), j = i + dir; if (j < 0 || j >= mods.length) return; [mods[i], mods[j]] = [mods[j], mods[i]];
    await api('PATCH', '/api/me/settings', { module_order: mods.map(x => x.key) }); draw(); };
  function draw() {
    const list = mods.filter(m => ((m.name || '') + (m.description || '') + (m.category || '')).includes(q));
    grid.replaceChildren(...(list.length ? list.map(m => {
      const open = m.access ? (VIEWS['m:' + m.key] ? h('a', { class: 'btn sm', href: '#m:' + m.key }, 'باز کردن') : badge('به‌زودی', 'warn'))
        : m.reason === 'payment_required' ? h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('POST', '/api/subscriptions/trial', { module_key: m.key }); toast('دوره آزمایشی فعال شد'); await route(); }) }, 'شروع دوره آزمایشی') : badge('دسترسی ندارید', '', 'lock');
      return h('article', { class: 'card mod' + (m.access ? '' : ' lock') }, h('div', { class: 'row' }, h('div', { class: 'tile', 'aria-hidden': 'true' }, tiles(m)), h('div', { class: 'grow' }, h('h3', {}, nameOf(m)), h('div', { class: 'row' }, m.is_paid ? badge(m.access ? 'پولی' : 'قفل', m.access ? 'pri' : 'warn', m.access ? null : 'lock') : badge('رایگان', 'ok'), m.category ? badge(m.category) : null))),
        h('p', { class: 'mut' }, m.description || ''), h('div', { class: 'row' }, open, h('span', { class: 'grow' }),
          h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'انتقال ' + m.name + ' به قبل', onclick: guard(() => move(m, -1)) }, ico('up')), h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'انتقال ' + m.name + ' به بعد', onclick: guard(() => move(m, 1)) }, ico('down'))));
    }) : [empty('inbox', mods.length ? 'ماژولی با این عبارت پیدا نشد' : 'هنوز ماژولی برای شما فعال نیست', mods.length ? 'عبارت دیگری را جست‌وجو کنید.' : 'پس از فعال‌شدن ماژول‌ها اینجا نمایش داده می‌شوند.')]));
  }
  main.append(head('سلام ' + state.user.name, h('div', { class: 'row' }, badge(s && s.active ? `اشتراک ${s.plan} تا ${fmtD(s.expires_at)}` : 'بدون اشتراک فعال', s && s.active ? 'ok' : ''), badge(fa(d.notes) + ' یادداشت'))),
    h('div', { class: 'search' }, ico('search'), h('input', { type: 'search', 'aria-label': 'جست‌وجوی ماژول', placeholder: 'جست‌وجوی ماژول…', value: q, oninput: e => { q = e.target.value; draw(); } })), grid); draw();
};

VIEWS.notes = main => {
  let eid = null; const t = h('input'), b = h('textarea', { rows: 5 }), list = h('div', { class: 'grid' }), ft = field('عنوان', t), fb = field('متن یادداشت', b), title = h('h3', {}, 'یادداشت جدید');
  const cancel = h('button', { class: 'btn sec', type: 'button', hidden: true, onclick: () => reset() }, 'انصراف');
  const reset = () => { eid = null; t.value = b.value = ''; title.textContent = 'یادداشت جدید'; cancel.hidden = true; };
  const draw = items => list.replaceChildren(...(items.length ? items.map(n => h('article', { class: 'card' }, h('h3', {}, n.title), h('p', { class: 'mut note' }, n.body),
    h('p'), h('div', { class: 'row' }, h('button', { class: 'btn sec sm', type: 'button', onclick: () => { eid = n.id; t.value = n.title; b.value = n.body; title.textContent = 'ویرایش یادداشت'; cancel.hidden = false; t.focus(); } }, ico('edit'), 'ویرایش'),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { if (await confirmBox('حذف یادداشت', `«${n.title}» حذف شود؟ این کار قابل بازگشت نیست.`, 'حذف')) { await api('DELETE', '/api/me/notes/' + n.id); if (eid === n.id) reset(); await refresh(); toast('حذف شد'); } }) }, ico('trash'), 'حذف')))) : [empty('note', 'یادداشتی ندارید', 'اولین یادداشت خود را از فرم بالا بنویسید.')]));
  const holder = h('div'), refresh = () => load(holder, () => api('GET', '/api/me/notes'), items => (draw(items), list), 'grid');
  const save = h('button', { class: 'btn', type: 'submit' }, 'ذخیره');
  main.append(head('یادداشت‌ها'), h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault();
    if (!ft.setError(t.value.trim() ? '' : 'عنوان را وارد کنید')) return; const body = { title: t.value.trim(), body: b.value };
    eid ? await api('PUT', '/api/me/notes/' + eid, body) : await api('POST', '/api/me/notes', body); reset(); toast('ذخیره شد'); await refresh(); }) }, title, h('p'), ft, fb, h('div', { class: 'row' }, save, cancel)), holder);
  refresh();
};

VIEWS.files = main => {
  const file = h('input', { type: 'file' }), cat = h('input', { value: 'general', dir: 'ltr' }), ff = field('فایل', file), fc = field('دسته‌بندی', cat), body = h('div');
  const draw = r => { const pct = r.quota ? Math.min(100, r.used / r.quota * 100) : 0, meter = h('div', { class: 'bar' + (pct > 90 ? ' warn' : ''), role: 'progressbar', 'aria-label': 'فضای مصرفی', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(pct) }, h('i'));
    meter.firstChild.style.width = pct + '%';
    return h('div', { class: 'stack' }, h('div', { class: 'card flat' }, h('p', { class: 'mut' }, `فضای مصرفی: ${bytes(r.used)} از ${bytes(r.quota)}`), h('p'), meter),
      r.files.length ? h('div', { class: 'card scroll' }, h('table', { 'aria-label': 'فایل‌ها' }, h('thead', {}, h('tr', {}, ['نام', 'دسته', 'حجم', 'تاریخ', ''].map(x => h('th', { scope: 'col' }, x)))),
        h('tbody', {}, r.files.map(f => h('tr', {}, h('td', {}, f.name), h('td', {}, f.category), h('td', {}, bytes(f.size)), h('td', {}, fmt(f.created_at)), h('td', {}, h('div', { class: 'row' },
          h('a', { class: 'btn sec sm', href: `/api/files/${f.id}/download` }, ico('dl'), 'دانلود'),
          h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف ' + f.name, onclick: guard(async () => { if (await confirmBox('حذف فایل', `فایل «${f.name}» حذف شود؟`, 'حذف')) { await api('DELETE', '/api/files/' + f.id); await refresh(); } }) }, ico('trash')))))))))
        : empty('file', 'فایلی بارگذاری نشده', 'فایل‌های خود را از بخش بالا اضافه کنید.')); };
  const refresh = () => load(body, () => api('GET', '/api/files'), draw);
  main.append(head('فایل‌ها'), h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); if (!ff.setError(file.files[0] ? '' : 'ابتدا یک فایل انتخاب کنید')) return;
    const fd = new FormData(); fd.append('file', file.files[0]); fd.append('category', cat.value || 'general'); await api('POST', '/api/files', fd, true); file.value = ''; toast('بارگذاری شد'); await refresh(); }) },
    h('div', { class: 'grid two' }, ff, fc), h('button', { class: 'btn', type: 'submit' }, ico('plus'), 'بارگذاری')), body); refresh();
};

VIEWS.notifs = main => {
  const box = h('div', { class: 'stack' });
  load(box, () => api('GET', '/api/notifications'), items => items.length ? items.map(n => h('article', { class: 'card' }, h('div', { class: 'row' }, n.read ? null : h('span', { class: 'dot', role: 'img', 'aria-label': 'خوانده‌نشده' }), h('h3', {}, n.title), h('span', { class: 'grow' }),
    n.read ? null : h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await api('POST', `/api/notifications/${n.id}/read`); await route(); }) }, ico('check'), 'خوانده شد')), h('p', {}, n.body), h('p', { class: 'mut' }, fmt(n.created_at))))
    : [empty('bell', 'اعلانی ندارید', 'اعلان‌های جدید اینجا نمایش داده می‌شوند.')]);
  main.append(head('اعلان‌ها'), box);
};

VIEWS.activity = main => {
  const box = h('div'); main.append(head('فعالیت‌ها'), box);
  load(box, () => api('GET', '/api/me/activity'), rows => rows.length ? h('div', { class: 'card scroll' }, h('table', { 'aria-label': 'فعالیت‌ها' }, h('tbody', {}, rows.map(r => h('tr', {}, h('td', {}, r.action), h('td', { class: 'mut' }, fmt(r.created_at)))))))
    : empty('activity', 'فعالیتی ثبت نشده'));
};

VIEWS.settings = main => {
  const name = h('input', { value: state.user.name, autocomplete: 'name' }), cur = h('input', { type: 'password', autocomplete: 'current-password' }), nw = h('input', { type: 'password', autocomplete: 'new-password' });
  const fn = field('نام', name), fcu = field('رمز فعلی', cur), fnw = field('رمز جدید', nw, 'حداقل ۱۰ کاراکتر با حروف بزرگ، کوچک و عدد');
  const dark = () => document.documentElement.dataset.theme === 'dark', seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'پوسته' });
  const setT = guard(async (e, t) => { applyTheme(t); await api('PATCH', '/api/me/settings', { theme: t }); drawSeg(); });
  const drawSeg = () => seg.replaceChildren(h('button', { type: 'button', 'aria-pressed': !dark(), onclick: e => setT(e, 'light') }, 'روشن'), h('button', { type: 'button', 'aria-pressed': dark(), onclick: e => setT(e, 'dark') }, 'تاریک')); drawSeg();
  main.append(head('تنظیمات'), h('div', { class: 'grid two' },
    h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); if (!fn.setError(name.value.trim() ? '' : 'نام را وارد کنید')) return; await api('PATCH', '/api/me/settings', { name: name.value.trim() }); state.user.name = name.value.trim(); toast('ذخیره شد'); }) },
      h('h3', {}, 'پروفایل'), h('p'), fn, h('div', { class: 'field' }, h('label', {}, 'ظاهر'), seg), h('button', { class: 'btn', type: 'submit' }, 'ذخیره')),
    h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const p = nw.value;
      const ok = [fcu.setError(cur.value ? '' : 'رمز فعلی را وارد کنید'), fnw.setError(p.length >= 10 && /[a-z]/.test(p) && /[A-Z]/.test(p) && /\d/.test(p) ? '' : 'رمز جدید باید حداقل ۱۰ کاراکتر با حروف بزرگ، کوچک و عدد باشد')]; if (ok.includes(false)) return;
      try { await api('POST', '/api/auth/change-password', { current_password: cur.value, new_password: p }); } catch (x) { fcu.setError(x.message); throw x; }
      cur.value = nw.value = ''; toast('رمز عبور تغییر کرد'); }) }, h('h3', {}, 'تغییر رمز عبور'), h('p'), fcu, fnw, h('button', { class: 'btn', type: 'submit' }, 'تغییر رمز'))));
};

VIEWS['m:study'] = main => {
  const rev = h('div', { class: 'card' }), list = h('div'), f = h('input'), bk = h('input'), ff = field('روی کارت', f), fb = field('پشت کارت', bk);
  const grade = (c, ok) => guard(async () => { await api('POST', `/api/m/study/cards/${c.id}/review`, { correct: ok }); await refresh(); });
  async function refresh() {
    const [due, all] = await Promise.all([api('GET', '/api/m/study/due'), api('GET', '/api/m/study/cards')]), c = due[0];
    const back = h('p', { class: 'flip mut', 'aria-live': 'polite' }), acts = h('div', { class: 'row' });
    const show = h('button', { class: 'btn sec', type: 'button', onclick: () => { back.textContent = c.back; back.classList.remove('mut'); acts.replaceChildren(h('button', { class: 'btn', type: 'button', onclick: grade(c, true) }, 'بلد بودم'), h('button', { class: 'btn dan', type: 'button', onclick: grade(c, false) }, 'بلد نبودم')); back.focus?.(); } }, 'نمایش پاسخ');
    acts.append(show);
    rev.replaceChildren(h('div', { class: 'row' }, h('h3', {}, 'مرور امروز'), h('span', { class: 'grow' }), badge(fa(due.length) + ' کارت در صف')),
      c ? [h('p', { class: 'flip' }, c.front), back, acts] : empty('check', 'کارتی برای مرور نیست', 'آفرین! کارت جدید اضافه کنید یا بعداً برگردید.'));
    list.replaceChildren(all.length ? h('div', { class: 'card scroll' }, h('table', { 'aria-label': 'کارت‌ها' }, h('thead', {}, h('tr', {}, ['روی کارت', 'پشت کارت', 'جعبه', ''].map(x => h('th', { scope: 'col' }, x)))),
      h('tbody', {}, all.map(x => h('tr', {}, h('td', {}, x.front), h('td', {}, x.back), h('td', {}, badge('جعبه ' + fa(x.box))), h('td', {}, h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف کارت', onclick: guard(async () => {
        if (await confirmBox('حذف کارت', 'این کارت حذف شود؟', 'حذف')) { await api('DELETE', '/api/m/study/cards/' + x.id); await refresh(); } }) }, ico('trash')))))))) : empty('cap', 'هنوز کارتی نساخته‌اید'));
  }
  const body = h('div', { class: 'stack' }); main.append(head('فلش‌کارت'), body);
  body.append(rev, h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const a = ff.setError(f.value.trim() ? '' : 'متن روی کارت لازم است'), b = fb.setError(bk.value.trim() ? '' : 'متن پشت کارت لازم است'); if (!a || !b) return;
    await api('POST', '/api/m/study/cards', { front: f.value.trim(), back: bk.value.trim() }); f.value = bk.value = ''; toast('کارت اضافه شد'); await refresh(); }) }, h('h3', {}, 'کارت جدید'), h('p'), h('div', { class: 'grid two' }, ff, fb), h('button', { class: 'btn', type: 'submit' }, ico('plus'), 'افزودن')), list);
  rev.append(h('div', { class: 'sk line' }));
  const run = () => refresh().catch(e => rev.replaceChildren(errorState(e, run))); run();
};

VIEWS['m:mindtrack'] = main => {
  const wrap = h('div', {}, h('div', { class: 'sk line' }), h('span', { class: 'sr' }, 'در حال بارگذاری…'));
  const run = () => import('/static/mindtrack/mindtrack.js').then(m => m.mount(wrap, { userName: state.user.name, isOwner: state.user.role === 'owner', onLeave }))
    .catch(e => wrap.replaceChildren(errorState(e, () => { wrap.replaceChildren(h('div', { class: 'sk line' })); run(); })));
  main.append(wrap); run();
};

VIEWS['m:anki'] = main => {
  const wrap = h('div', {}, h('div', { class: 'sk line' }), h('span', { class: 'sr' }, 'در حال بارگذاری…'));
  const run = () => import('/static/anki/anki.js').then(m => m.mount(wrap, { onLeave }))
    .catch(e => wrap.replaceChildren(errorState(e, () => { wrap.replaceChildren(h('div', { class: 'sk line' })); run(); })));
  main.append(wrap); run();
};

VIEWS['m:smart_screen'] = main => {
  if (!document.getElementById('ss-css')) document.head.append(h('link', { id: 'ss-css', rel: 'stylesheet', href: '/static/smart-screen/smart-screen.css' }));
  const wrap = h('div', {}, h('div', { class: 'sk line' }), h('span', { class: 'sr' }, 'در حال بارگذاری…'));
  const run = () => import('/static/smart-screen/smart-screen.js').then(m => m.mount(wrap, { onLeave }))
    .catch(e => wrap.replaceChildren(errorState(e, () => { wrap.replaceChildren(h('div', { class: 'sk line' })); run(); })));
  main.append(wrap); run();
};

VIEWS['m:question_bank'] = main => {
  if (!document.getElementById('qb-css')) document.head.append(h('link', { id: 'qb-css', rel: 'stylesheet', href: '/static/question-bank/question-bank.css' }));
  const wrap = h('div', {}, h('div', { class: 'sk line' }), h('span', { class: 'sr' }, 'در حال بارگذاری…'));
  const run = () => import('/static/question-bank/question-bank.js?v=20261206-2').then(m => m.mount(wrap, { user: state.user }))
    .catch(e => wrap.replaceChildren(errorState(e, () => { wrap.replaceChildren(h('div', { class: 'sk line' })); run(); })));
  main.append(wrap); run();
};

VIEWS['m:tools'] = main => {
  const t = h('textarea', { rows: 8, dir: 'auto' }), out = h('div', { class: 'card flat out', 'aria-live': 'polite' }, 'نتیجه اینجا نمایش داده می‌شود.'), L = { chars: 'کاراکتر', chars_no_space: 'بدون فاصله', words: 'کلمه', lines: 'خط' };
  const op = o => guard(async () => { const r = await api('POST', '/api/m/tools/text', { op: o, text: t.value });
    if (r.result !== undefined) { out.textContent = r.result; out.dataset.v = r.result; } else out.replaceChildren(h('div', { class: 'kv' }, Object.entries(r).map(([k, v]) => h('div', {}, h('div', { class: 'mut' }, L[k] || k), h('div', { class: 'stat' }, fa(v)))))); });
  const B = (l, o) => h('button', { class: 'btn sec', type: 'button', onclick: op(o) }, l);
  main.append(head('ابزارهای متن'), h('div', { class: 'card' }, field('متن ورودی', t), h('div', { class: 'row' }, B('آمار متن', 'stats'), B('ارقام انگلیسی', 'to_english_digits'), B('ارقام فارسی', 'to_persian_digits'), B('پاکسازی فاصله‌ها', 'clean_whitespace'))),
    h('div', { class: 'row end' }, h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await navigator.clipboard.writeText(out.dataset.v || out.textContent); toast('کپی شد'); }) }, ico('copy'), 'کپی نتیجه')), out);
};
boot();
