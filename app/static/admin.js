import { h, api, state, toast, guard, applyTheme, fmt, bytes } from '/static/common.js';
const root = document.getElementById('root');
let tab = 'stats';
const TABS = [['stats', 'داشبورد'], ['users', 'کاربران'], ['modules', 'ماژول‌ها'], ['plans', 'پلن‌ها و تخفیف'], ['payments', 'پرداخت‌ها'], ['files', 'فایل‌ها'],
  ['notify', 'اعلان‌ها'], ['audit', 'تغییرات مدیریتی'], ['activity', 'فعالیت کاربران'], ['errors', 'خطاها'], ['security', 'رویدادهای امنیتی'], ['settings', 'تنظیمات']];

const table = (cols, rows) => h('div', { class: 'card scroll' }, h('table', {}, h('tr', {}, cols.map(c => h('th', {}, c[0]))),
  rows.map(r => h('tr', {}, cols.map(c => h('td', {}, c[1](r)))))));
const inp = (ph, type = 'text') => h('input', { placeholder: ph, type });

async function boot() {
  try { state.user = (await api('GET', '/api/auth/me')).user; } catch (_) { location.href = '/'; return; }
  if (state.user.role !== 'owner') { location.href = '/'; return; }
  applyTheme(state.user.prefs.theme); render();
}
async function render() {
  const main = h('main', { class: 'main' });
  root.replaceChildren(h('div', { class: 'layout' }, h('nav', { class: 'side' }, h('h1', {}, '⚙️ پنل سازنده'),
    TABS.map(([k, t]) => h('a', { class: tab === k ? 'on' : '', onclick: () => { tab = k; render(); } }, t)),
    h('div', { class: 'grow' }), h('a', { href: '/' }, '← فضای کاربری')), main));
  try { await V[tab](main); } catch (e) { toast(e.message, true); }
}
const logView = (url, cols) => async main => main.append(table(cols, await api('GET', url)));

const V = {
  async stats(main) {
    const s = await api('GET', '/api/admin/stats');
    const L = { users: 'کاربران', active_users: 'کاربران فعال', new_users_7d: 'جدید (۷ روز)', modules: 'ماژول‌ها', active_modules: 'ماژول فعال', files: 'فایل‌ها',
      active_subscriptions: 'اشتراک فعال', activity_24h: 'فعالیت ۲۴ ساعت', errors_24h: 'خطای ۲۴ ساعت' };
    main.append(h('div', { class: 'grid' }, Object.entries(L).map(([k, t]) => h('div', { class: 'card' }, h('div', { class: 'mut' }, t), h('div', { class: 'stat' }, s[k]))),
      h('div', { class: 'card' }, h('div', { class: 'mut' }, 'حجم ذخیره‌سازی'), h('div', { class: 'stat' }, bytes(s.storage_bytes)))));
  },
  async users(main) {
    const q = inp('جست‌وجوی ایمیل یا نام'), box = h('div'), detail = h('div');
    const load = async () => box.replaceChildren(table([['ایمیل', u => u.email], ['نام', u => u.name], ['نقش', u => u.role], ['آخرین ورود', u => fmt(u.last_login_at)],
      ['وضعیت', u => u.is_active ? 'فعال' : 'مسدود'], ['', u => u.role === 'owner' ? '' : h('div', { class: 'row' },
        h('button', { class: u.is_active ? 'danger' : '', onclick: guard(async () => { await api('PATCH', '/api/admin/users/' + u.id, { is_active: !u.is_active }); load(); }) }, u.is_active ? 'مسدود' : 'آزاد'),
        h('button', { class: 'sec', onclick: guard(async () => { await api('PATCH', '/api/admin/users/' + u.id, { role: u.role === 'admin' ? 'user' : 'admin' }); load(); }) }, u.role === 'admin' ? 'کاربر عادی' : 'مدیر'),
        h('button', { class: 'sec', onclick: guard(() => overview(u.id)) }, 'نمای مدیریتی'))]], await api('GET', '/api/admin/users?q=' + encodeURIComponent(q.value))));
    async function overview(id) {
      const o = await api('GET', `/api/admin/users/${id}/overview`);
      const mk = inp('کلید ماژول'), days = inp('روز (خالی=دائمی)', 'number'), pk = inp('کلید پلن');
      detail.replaceChildren(h('div', { class: 'card' }, h('h3', {}, o.user.email), h('p', { class: 'mut' }, `یادداشت: ${o.notes_count} · فایل: ${o.files_count} (${bytes(o.files_bytes)}) — محتوای خصوصی نمایش داده نمی‌شود`),
        h('b', {}, 'مجوزهای اختصاصی'), o.entitlements.map(e => h('div', { class: 'row' }, `${e.module} (${e.source}) تا ${e.expires_at ? fmt(e.expires_at) : 'دائمی'}`,
          h('button', { class: 'danger', onclick: guard(async () => { await api('DELETE', `/api/admin/users/${id}/grants/${e.id}`); overview(id); }) }, 'لغو'))),
        h('div', { class: 'row' }, mk, days, h('button', { onclick: guard(async () => { await api('POST', `/api/admin/users/${id}/grants`, { module_key: mk.value, days: days.value ? +days.value : null }); overview(id); }) }, 'اعطای دسترسی')),
        h('b', {}, 'اشتراک‌ها'), o.subscriptions.map(s => h('div', {}, `${s.plan} — ${s.status} تا ${fmt(s.expires_at)}`)),
        h('div', { class: 'row' }, pk, h('button', { onclick: guard(async () => { await api('POST', `/api/admin/users/${id}/subscription`, { plan_key: pk.value }); overview(id); }) }, 'اعطای اشتراک')),
        h('b', {}, 'فعالیت اخیر'), o.recent_activity.map(a => h('div', { class: 'mut' }, a.action + ' · ' + fmt(a.created_at)))));
    }
    main.append(h('div', { class: 'top' }, q, h('button', { onclick: load }, 'جست‌وجو')), box, h('p'), detail); await load();
  },
  async modules(main) {
    const box = h('div'), F = { key: inp('کلید (انگلیسی)'), name: inp('نام'), description: inp('توضیحات'), icon: inp('آیکون (ایموجی)'), image_url: inp('آدرس تصویر (https)'),
      category: inp('دسته‌بندی'), version: inp('نسخه'), route: inp('مسیر') }, paid = h('input', { type: 'checkbox' }), role = h('select', {}, h('option', { value: 'user' }, 'کاربر'), h('option', { value: 'admin' }, 'مدیر'));
    const load = async () => box.replaceChildren(table([['', m => m.icon], ['کلید', m => m.key], ['نام', m => m.name], ['نسخه', m => m.version], ['نوع', m => m.is_paid ? 'پولی' : 'رایگان'],
      ['پیاده‌سازی', m => m.implemented ? 'دارد' : 'ندارد'], ['', m => h('div', { class: 'row' },
        h('button', { class: m.is_active ? 'danger' : '', onclick: guard(async () => { await api('PATCH', '/api/admin/modules/' + m.id, { is_active: !m.is_active }); load(); }) }, m.is_active ? 'غیرفعال' : 'فعال'),
        h('button', { class: 'sec', onclick: guard(async () => { await api('PATCH', '/api/admin/modules/' + m.id, { is_paid: !m.is_paid }); load(); }) }, m.is_paid ? 'رایگان کن' : 'پولی کن'))]], await api('GET', '/api/admin/modules')));
    main.append(box, h('p'), h('div', { class: 'card' }, h('h3', {}, 'ثبت ماژول جدید'), h('p', { class: 'mut' }, 'ماژولی که پیاده‌سازی کدی ندارد فقط ثبت می‌شود و قابل فعال‌سازی نیست.'),
      Object.values(F), h('label', {}, 'پولی'), paid, h('label', {}, 'حداقل نقش'), role, h('p', {}, h('button', { onclick: guard(async () => {
        const b = Object.fromEntries(Object.entries(F).filter(([, v]) => v.value).map(([k, v]) => [k, v.value])); b.is_paid = paid.checked; b.min_role = role.value;
        await api('POST', '/api/admin/modules', b); toast('ثبت شد'); load(); }) }, 'ثبت'))));
    await load();
  },
  async plans(main) {
    const F = { key: inp('کلید'), name: inp('نام'), price: inp('قیمت', 'number'), mods: inp('کلید ماژول‌ها با ویرگول') }, iv = h('select', {}, h('option', { value: 'month' }, 'ماهانه'), h('option', { value: 'year' }, 'سالانه'));
    const C = { code: inp('کد تخفیف'), percent: inp('درصد', 'number'), max: inp('حداکثر استفاده', 'number') };
    const box = h('div'), cbox = h('div');
    const load = async () => { box.replaceChildren(table([['کلید', p => p.key], ['نام', p => p.name], ['دوره', p => p.interval], ['قیمت', p => p.price], ['ماژول‌ها', p => p.modules.join('، ')],
      ['', p => h('button', { class: 'sec', onclick: guard(async () => { await api('PATCH', '/api/admin/plans/' + p.id, { is_active: !p.is_active }); load(); }) }, p.is_active ? 'غیرفعال' : 'فعال')]], await api('GET', '/api/admin/plans')));
      cbox.replaceChildren(table([['کد', c => c.code], ['درصد', c => c.percent], ['استفاده', c => `${c.used}/${c.max_uses ?? '∞'}`]], await api('GET', '/api/admin/coupons'))); };
    main.append(box, h('div', { class: 'card' }, h('h3', {}, 'پلن جدید'), Object.values(F), iv, h('p', {}, h('button', { onclick: guard(async () => {
      await api('POST', '/api/admin/plans', { key: F.key.value, name: F.name.value, price: +F.price.value, interval: iv.value, module_keys: F.mods.value.split(',').map(s => s.trim()).filter(Boolean) }); load(); }) }, 'ساخت'))),
      h('p'), cbox, h('div', { class: 'card' }, h('h3', {}, 'کد تخفیف'), Object.values(C), h('p', {}, h('button', { onclick: guard(async () => {
        await api('POST', '/api/admin/coupons', { code: C.code.value, percent: +C.percent.value, max_uses: C.max.value ? +C.max.value : null }); load(); }) }, 'ساخت'))));
    await load();
  },
  payments: logView('/api/admin/payments', [['#', r => r.id], ['کاربر', r => r.user_id], ['نوع', r => r.kind], ['مبلغ', r => r.amount], ['وضعیت', r => r.status], ['زمان', r => fmt(r.created_at)]]),
  async files(main) {
    const box = h('div'), load = async () => box.replaceChildren(table([['کاربر', f => f.user_id], ['نام', f => f.name], ['حجم', f => bytes(f.size)], ['زمان', f => fmt(f.created_at)],
      ['', f => h('button', { class: 'danger', onclick: guard(async () => { if (confirm('حذف شود؟')) { await api('DELETE', '/api/admin/files/' + f.id); load(); } }) }, 'حذف')]], await api('GET', '/api/admin/files')));
    main.append(h('p', { class: 'mut' }, 'فقط فراداده نمایش داده می‌شود؛ محتوای فایل‌های خصوصی در دسترس نیست.'), box); await load();
  },
  async notify(main) {
    const t = inp('عنوان'), b = h('textarea', { rows: 4, placeholder: 'متن' }), u = inp('شناسه کاربر (خالی = همه)', 'number');
    main.append(h('div', { class: 'card' }, t, h('p'), b, h('p'), u, h('p', {}, h('button', { onclick: guard(async () => {
      await api('POST', '/api/admin/notifications', { title: t.value, body: b.value, user_id: u.value ? +u.value : null }); toast('ارسال شد'); t.value = b.value = ''; }) }, 'ارسال'))));
  },
  audit: logView('/api/admin/logs/audit', [['اقدام', r => r.action], ['هدف', r => r.target], ['مدیر', r => r.actor_id], ['IP', r => r.ip], ['زمان', r => fmt(r.created_at)]]),
  activity: logView('/api/admin/logs/activity', [['کاربر', r => r.user_id], ['اقدام', r => r.action], ['زمان', r => fmt(r.created_at)]]),
  errors: logView('/api/admin/logs/errors', [['مسیر', r => r.path], ['پیام', r => r.message], ['زمان', r => fmt(r.created_at)]]),
  security: logView('/api/admin/logs/security', [['نوع', r => r.kind], ['ایمیل', r => r.email], ['IP', r => r.ip], ['زمان', r => fmt(r.created_at)]]),
  async settings(main) {
    const s = await api('GET', '/api/admin/settings'), open = h('input', { type: 'checkbox', checked: s.registration_open !== false }), name = h('input', { value: s.platform_name || '' });
    main.append(h('div', { class: 'card' }, h('label', {}, 'ثبت‌نام باز باشد'), open, h('label', {}, 'نام پلتفرم'), name, h('p', {}, h('button', { onclick: guard(async () => {
      await api('PUT', '/api/admin/settings/registration_open', { value: open.checked }); await api('PUT', '/api/admin/settings/platform_name', { value: name.value }); toast('ذخیره شد'); }) }, 'ذخیره'))));
  },
};
boot();
