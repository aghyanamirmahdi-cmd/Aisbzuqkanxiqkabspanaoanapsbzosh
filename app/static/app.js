import { h, api, state, toast, guard, applyTheme, fmt, bytes } from '/static/common.js';
const root = document.getElementById('root');
let page = 'home', mods = [], q = '';

async function boot() {
  try { state.user = (await api('GET', '/api/auth/me')).user; applyTheme(state.user.prefs.theme); await render(); }
  catch (_) { applyTheme(); authView(); }
}

function authView(mode = 'login') {
  const f = {};
  const field = (id, label, type = 'text') => [h('label', {}, label), (f[id] = h('input', { type, autocomplete: id === 'password' ? (mode === 'login' ? 'current-password' : 'new-password') : id }))];
  const go = guard(async () => {
    const body = { email: f.email.value, password: f.password.value };
    if (mode === 'register') body.name = f.name.value;
    state.user = (await api('POST', '/api/auth/' + mode, body)).user; applyTheme(state.user.prefs.theme); await render();
  });
  root.replaceChildren(h('div', { class: 'auth card' }, h('h2', {}, mode === 'login' ? 'ورود' : 'ثبت‌نام'),
    mode === 'register' ? field('name', 'نام') : null, field('email', 'ایمیل', 'email'), field('password', 'رمز عبور', 'password'),
    mode === 'register' ? h('p', { class: 'mut' }, 'حداقل ۱۰ کاراکتر با حروف بزرگ، کوچک و عدد') : null,
    h('p', {}, h('button', { onclick: go }, mode === 'login' ? 'ورود' : 'ساخت حساب')),
    h('a', { href: '#', onclick: e => { e.preventDefault(); authView(mode === 'login' ? 'register' : 'login'); } },
      mode === 'login' ? 'حساب ندارید؟ ثبت‌نام' : 'حساب دارید؟ ورود')));
}

const NAV = [['home', 'داشبورد'], ['notes', 'یادداشت‌ها'], ['files', 'فایل‌ها'], ['notifs', 'اعلان‌ها'], ['activity', 'فعالیت‌ها'], ['settings', 'تنظیمات']];

async function render() {
  const d = await api('GET', '/api/me/dashboard'); mods = d.modules;
  const nav = h('nav', { class: 'side' }, h('h1', {}, '✨ پلتفرم من'),
    NAV.map(([k, t]) => h('a', { class: page === k ? 'on' : '', onclick: () => { page = k; render(); } }, t, k === 'notifs' && d.unread ? ` (${d.unread})` : '')),
    mods.filter(m => m.access && VIEWS['m:' + m.key]).map(m => h('a', { class: page === 'm:' + m.key ? 'on' : '', onclick: () => { page = 'm:' + m.key; render(); } }, m.icon + ' ' + m.name)),
    h('div', { class: 'grow' }),
    state.user.role === 'owner' ? h('a', { href: '/admin' }, '⚙️ پنل سازنده') : null,
    h('a', { onclick: guard(async () => { await api('POST', '/api/auth/logout'); location.reload(); }) }, 'خروج'));
  const main = h('main', { class: 'main' });
  root.replaceChildren(h('div', { class: 'layout' }, nav, main));
  await (VIEWS[page] || VIEWS.home)(main, d);
}

const VIEWS = {
  async home(main, d) {
    const grid = h('div', { class: 'grid' });
    const draw = () => {
      grid.replaceChildren(...mods.filter(m => (m.name + m.description + m.category).includes(q)).map((m, i) => h('div', { class: 'card' },
        h('div', { class: 'ico' }, m.icon), h('h3', {}, m.name), h('div', { class: 'mut' }, m.description),
        h('p', {}, h('span', { class: 'badge' }, m.is_paid ? 'پولی' : 'رایگان'), ' ', h('span', { class: 'badge' }, m.category)),
        h('div', { class: 'row' },
          m.access ? (VIEWS['m:' + m.key] ? h('button', { onclick: () => { page = 'm:' + m.key; render(); } }, 'باز کردن') : h('span', { class: 'mut' }, 'رابط این ماژول هنوز اضافه نشده'))
            : m.reason === 'payment_required' ? h('button', { onclick: guard(async () => { await api('POST', '/api/subscriptions/trial', { module_key: m.key }); toast('دوره آزمایشی فعال شد'); render(); }) }, 'دوره آزمایشی') : h('span', { class: 'mut' }, 'دسترسی ندارید'),
          h('button', { class: 'sec', title: 'بالا', onclick: guard(() => move(i, -1)) }, '↑'), h('button', { class: 'sec', title: 'پایین', onclick: guard(() => move(i, 1)) }, '↓')))));
    };
    async function move(i, dir) { const j = i + dir; if (j < 0 || j >= mods.length) return; [mods[i], mods[j]] = [mods[j], mods[i]]; await api('PATCH', '/api/me/settings', { module_order: mods.map(m => m.key) }); draw(); }
    const s = d.subscription[0];
    main.append(h('div', { class: 'top' }, h('input', { placeholder: 'جست‌وجوی ماژول…', oninput: e => { q = e.target.value; draw(); } })),
      h('p', { class: 'mut' }, `سلام ${state.user.name} · اشتراک: ${s && s.active ? s.plan + ' تا ' + fmt(s.expires_at) : 'ندارید'} · یادداشت‌ها: ${d.notes}`), grid);
    draw();
  },
  async notes(main) {
    const list = h('div', { class: 'grid' }), t = h('input', { placeholder: 'عنوان' }), b = h('textarea', { rows: 4, placeholder: 'متن' });
    const load = async () => list.replaceChildren(...(await api('GET', '/api/me/notes')).map(n => h('div', { class: 'card' }, h('h3', {}, n.title), h('div', { class: 'mut' }, n.body.slice(0, 300)),
      h('p', { class: 'row' }, h('button', { class: 'sec', onclick: () => { t.value = n.title; b.value = n.body; save.dataset.id = n.id; } }, 'ویرایش'),
        h('button', { class: 'danger', onclick: guard(async () => { await api('DELETE', '/api/me/notes/' + n.id); load(); }) }, 'حذف')))));
    const save = h('button', { onclick: guard(async () => { const id = save.dataset.id; const body = { title: t.value, body: b.value };
      id ? await api('PUT', '/api/me/notes/' + id, body) : await api('POST', '/api/me/notes', body); delete save.dataset.id; t.value = b.value = ''; load(); }) }, 'ذخیره');
    main.append(h('div', { class: 'card' }, t, h('p'), b, h('p', {}, save)), h('p'), list); await load();
  },
  async files(main) {
    const body = h('div'), file = h('input', { type: 'file' }), cat = h('input', { value: 'general', placeholder: 'دسته‌بندی' });
    const load = async () => { const r = await api('GET', '/api/files'); body.replaceChildren(h('p', { class: 'mut' }, `فضای مصرفی: ${bytes(r.used)} از ${bytes(r.quota)}`),
      h('div', { class: 'scroll' }, h('table', {}, h('tr', {}, ['نام', 'دسته', 'حجم', 'تاریخ', ''].map(x => h('th', {}, x))),
        r.files.map(f => h('tr', {}, h('td', {}, f.name), h('td', {}, f.category), h('td', {}, bytes(f.size)), h('td', {}, fmt(f.created_at)),
          h('td', { class: 'row' }, h('a', { class: 'btn', href: `/api/files/${f.id}/download` }, 'دانلود'),
            h('button', { class: 'danger', onclick: guard(async () => { await api('DELETE', '/api/files/' + f.id); load(); }) }, 'حذف'))))))); };
    main.append(h('div', { class: 'card row' }, file, cat, h('button', { onclick: guard(async () => { const fd = new FormData(); fd.append('file', file.files[0]); fd.append('category', cat.value);
      await api('POST', '/api/files', fd, true); file.value = ''; toast('بارگذاری شد'); load(); }) }, 'بارگذاری')), h('p'), body); await load();
  },
  async notifs(main) {
    const items = await api('GET', '/api/notifications');
    main.append(...(items.length ? items.map(n => h('div', { class: 'card' }, h('b', {}, n.title, n.read ? '' : ' •'), h('div', { class: 'mut' }, n.body, ' · ', fmt(n.created_at)),
      n.read ? null : h('button', { class: 'sec', onclick: guard(async () => { await api('POST', `/api/notifications/${n.id}/read`); render(); }) }, 'خوانده شد'))) : [h('p', { class: 'mut' }, 'اعلانی نیست')]));
  },
  async activity(main) {
    const rows = await api('GET', '/api/me/activity');
    main.append(h('div', { class: 'card scroll' }, h('table', {}, rows.map(r => h('tr', {}, h('td', {}, r.action), h('td', {}, fmt(r.created_at)))))));
  },
  async settings(main) {
    const name = h('input', { value: state.user.name }), cur = h('input', { type: 'password' }), nw = h('input', { type: 'password' });
    main.append(h('div', { class: 'card' }, h('label', {}, 'نام'), name,
      h('p', { class: 'row' }, h('button', { onclick: guard(async () => { await api('PATCH', '/api/me/settings', { name: name.value }); toast('ذخیره شد'); }) }, 'ذخیره نام'),
        h('button', { class: 'sec', onclick: guard(async () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; applyTheme(t); await api('PATCH', '/api/me/settings', { theme: t }); }) }, 'حالت تاریک/روشن'))),
      h('p'), h('div', { class: 'card' }, h('h3', {}, 'تغییر رمز عبور'), h('label', {}, 'رمز فعلی'), cur, h('label', {}, 'رمز جدید'), nw,
        h('p', {}, h('button', { onclick: guard(async () => { await api('POST', '/api/auth/change-password', { current_password: cur.value, new_password: nw.value }); cur.value = nw.value = ''; toast('رمز تغییر کرد'); }) }, 'تغییر'))));
  },
  async 'm:study'(main) {
    const list = h('div'), f = h('input', { placeholder: 'روی کارت' }), bk = h('input', { placeholder: 'پشت کارت' }), rev = h('div', { class: 'card' });
    const load = async () => {
      const due = await api('GET', '/api/m/study/due'), all = await api('GET', '/api/m/study/cards');
      const c = due[0]; let shown = false;
      const back = h('div', { class: 'mut' }, '');
      rev.replaceChildren(h('h3', {}, 'مرور امروز'), c ? [h('p', {}, c.front), back, h('p', { class: 'row' },
        h('button', { class: 'sec', onclick: () => { back.textContent = c.back; } }, 'نمایش پاسخ'),
        h('button', { onclick: guard(async () => { await api('POST', `/api/m/study/cards/${c.id}/review`, { correct: true }); load(); }) }, 'بلد بودم'),
        h('button', { class: 'danger', onclick: guard(async () => { await api('POST', `/api/m/study/cards/${c.id}/review`, { correct: false }); load(); }) }, 'نبودم'))] : h('p', { class: 'mut' }, 'کارتی برای مرور نیست 🎉'));
      list.replaceChildren(h('div', { class: 'scroll' }, h('table', {}, all.map(x => h('tr', {}, h('td', {}, x.front), h('td', {}, x.back), h('td', {}, 'جعبه ' + x.box),
        h('td', {}, h('button', { class: 'danger', onclick: guard(async () => { await api('DELETE', '/api/m/study/cards/' + x.id); load(); }) }, 'حذف')))))));
    };
    main.append(h('h2', {}, '🎓 فلش‌کارت'), rev, h('p'), h('div', { class: 'card row' }, f, bk, h('button', { onclick: guard(async () => {
      await api('POST', '/api/m/study/cards', { front: f.value, back: bk.value }); f.value = bk.value = ''; load(); }) }, 'افزودن')), h('p'), list);
    await load();
  },
  async 'm:tools'(main) {
    const t = h('textarea', { rows: 8 }), out = h('pre', { class: 'card' });
    const op = o => guard(async () => { const r = await api('POST', '/api/m/tools/text', { op: o, text: t.value }); out.textContent = r.result ?? JSON.stringify(r, null, 1); });
    main.append(h('h2', {}, '🛠️ ابزارهای متن'), t, h('p', { class: 'row' }, h('button', { onclick: op('stats') }, 'آمار'),
      h('button', { onclick: op('to_english_digits') }, 'ارقام انگلیسی'), h('button', { onclick: op('to_persian_digits') }, 'ارقام فارسی'),
      h('button', { onclick: op('clean_whitespace') }, 'پاکسازی فاصله‌ها')), out);
  },
};
boot();
