import { h, api, state, toast, guard, applyTheme, fmt, fa, bytes, ico, badge, field, openModal, confirmBox, empty, load, dataTable, shell, hooks } from '/static/common.js';
const root = document.getElementById('root');
document.documentElement.dataset.app = 'admin';
hooks.on401 = () => { location.href = '/'; };
const G = [['نمای کلی', [['stats', 'داشبورد', 'grid']]], ['مدیریت', [['users', 'کاربران', 'users'], ['modules', 'ماژول‌ها', 'box'], ['plans', 'پلن‌ها و تخفیف', 'tag'], ['payments', 'پرداخت‌ها', 'card'], ['files', 'فایل‌ها', 'file'], ['notify', 'اعلان‌ها', 'send']]],
  ['گزارش‌ها', [['audit', 'تغییرات مدیریتی', 'list'], ['activity', 'فعالیت کاربران', 'activity'], ['errors', 'خطاها', 'alert'], ['security', 'رویدادهای امنیتی', 'shield']]], ['', [['settings', 'تنظیمات', 'settings']]]];
let sh, cur = 'stats', gen = 0;
async function boot() {
  try { state.user = (await api('GET', '/api/auth/me')).user; } catch (_) { location.href = '/'; return; }
  if (state.user.role !== 'owner') { location.href = '/'; return; }
  applyTheme(state.user.prefs.theme); shell.onTheme = t => api('PATCH', '/api/me/settings', { theme: t });
  sh = shell({ brand: 'پنل سازنده', groups: G.map(([title, items]) => ({ title, items: items.map(([key, label, icon]) => ({ key, label, icon })) })), tail: [
    { icon: 'moon', label: 'حالت تاریک/روشن', run: async () => sh.themeBtn.click() }, { href: '/', icon: 'home', label: 'فضای کاربری' }] });
  root.replaceChildren(sh.el); addEventListener('hashchange', route); route();
}
const head = (t, ...x) => h('div', { class: 'head' }, h('h2', {}, t), ...x), TITLE = Object.fromEntries(G.flatMap(g => g[1]).map(([k, t]) => [k, t]));
async function route() {
  cur = location.hash.slice(1); if (!V[cur]) cur = 'stats'; sh.mark(cur); const my = ++gen, box = h('div', { class: 'stack' }); sh.main.replaceChildren(head(TITLE[cur]), box);
  if (my === gen) { try { await V[cur](box); } catch (e) { toast(e.message, true); } } sh.main.focus({ preventScroll: true });
}
// کمکی: بارگذاری با اسکلت و خطا + جدول
const tbl = (box, url, cols, o = {}) => load(box, () => api('GET', url), rows => dataTable({ cols, rows, label: TITLE[cur], ...o }));
const logView = (url, cols) => box => tbl(box, url, cols);
const inp = (type = 'text', o = {}) => h('input', { type, ...o });
const F = (label, type, o) => { const i = inp(type, o); return Object.assign(field(label, i), { i }); };
const tone = (ok, a, b) => badge(ok ? a : b, ok ? 'ok' : 'err');

const V = {
  async stats(box) {
    await load(box, () => api('GET', '/api/admin/stats'), s => {
      const kpi = (t, v, ic) => h('div', { class: 'card' }, h('div', { class: 'row mut' }, ico(ic), t), h('div', { class: 'stat' }, v)),
        ratio = (t, a, b) => { const p = b ? Math.round(a / b * 100) : 0, bar = h('div', { class: 'bar', role: 'progressbar', 'aria-label': t, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': p }, h('i')); bar.firstChild.style.width = p + '%';
          return h('div', {}, h('div', { class: 'row' }, h('span', {}, t), h('span', { class: 'grow' }), h('b', {}, `${fa(a)} از ${fa(b)}`)), h('p'), bar); },
        mx = Math.max(s.activity_24h, s.errors_24h, 1), pair = (t, v, w) => { const bar = h('div', { class: 'bar' + (w ? ' warn' : '') }, h('i')); bar.firstChild.style.width = Math.max(2, v / mx * 100) + '%'; return h('div', {}, h('div', { class: 'row' }, h('span', {}, t), h('span', { class: 'grow' }), h('b', {}, fa(v))), h('p'), bar); };
      return [h('div', { class: 'grid' }, kpi('کاربران', fa(s.users), 'users'), kpi('جدید (۷ روز)', fa(s.new_users_7d), 'plus'), kpi('اشتراک فعال', fa(s.active_subscriptions), 'card'), kpi('فایل‌ها', fa(s.files), 'file'), kpi('حجم ذخیره‌سازی', bytes(s.storage_bytes), 'box')),
        h('div', { class: 'grid two' }, h('div', { class: 'card stack' }, h('h3', {}, 'وضعیت'), ratio('کاربران فعال', s.active_users, s.users), ratio('ماژول‌های فعال', s.active_modules, s.modules)),
          h('div', { class: 'card stack' }, h('h3', {}, '۲۴ ساعت گذشته'), pair('فعالیت کاربران', s.activity_24h, false), pair('خطاهای سرور', s.errors_24h, true)))];
    }, 'grid');
  },
  async users(box) {
    const q = inp('search', { 'aria-label': 'جست‌وجوی ایمیل یا نام', placeholder: 'جست‌وجوی ایمیل یا نام…' }), res = h('div'); let t;
    const loadU = () => load(res, () => api('GET', '/api/admin/users?q=' + encodeURIComponent(q.value)), rows => dataTable({ search: false, rows, label: 'کاربران', cols: [['ایمیل', u => u.email], ['نام', u => u.name], ['نقش', u => badge(u.role === 'owner' ? 'مالک' : u.role === 'admin' ? 'مدیر' : 'کاربر', u.role === 'user' ? '' : 'pri')],
      ['آخرین ورود', u => fmt(u.last_login_at)], ['وضعیت', u => tone(u.is_active, 'فعال', 'مسدود')], ['', u => u.role === 'owner' ? '' : h('div', { class: 'row' },
        h('button', { class: 'btn sm ' + (u.is_active ? 'dan' : ''), type: 'button', onclick: guard(async () => { if (u.is_active && !await confirmBox('مسدودسازی کاربر', `${u.email} مسدود شود؟`, 'مسدود')) return; await api('PATCH', '/api/admin/users/' + u.id, { is_active: !u.is_active }); loadU(); }) }, u.is_active ? 'مسدود' : 'آزادسازی'),
        h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('PATCH', '/api/admin/users/' + u.id, { role: u.role === 'admin' ? 'user' : 'admin' }); loadU(); }) }, u.role === 'admin' ? 'کاربر عادی' : 'مدیر'),
        h('button', { class: 'btn sm sec', type: 'button', onclick: guard(() => overview(u.id)) }, 'نمای مدیریتی'))]] }));
    async function overview(id, m) {
      const o = await api('GET', `/api/admin/users/${id}/overview`), mk = F('کلید ماژول', 'text', { dir: 'ltr' }), days = F('مدت (روز؛ خالی = دائمی)', 'number', { min: 1 }), pk = F('کلید پلن', 'text', { dir: 'ltr' });
      const body = [h('p', { class: 'mut' }, `یادداشت: ${fa(o.notes_count)} · فایل: ${fa(o.files_count)} (${bytes(o.files_bytes)}) — محتوای خصوصی نمایش داده نمی‌شود`),
        h('h3', {}, 'مجوزهای اختصاصی'), ...(o.entitlements.length ? o.entitlements.map(e => h('div', { class: 'row' }, `${e.module} (${e.source}) تا ${e.expires_at ? fmt(e.expires_at) : 'دائمی'}`, h('span', { class: 'grow' }),
          h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('DELETE', `/api/admin/users/${id}/grants/${e.id}`); overview(id, mm); }) }, 'لغو'))) : [h('p', { class: 'mut' }, 'مجوزی ثبت نشده.')]),
        h('div', { class: 'grid two' }, mk, days), h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { if (!mk.setError(mk.i.value.trim() ? '' : 'کلید ماژول لازم است')) return;
          await api('POST', `/api/admin/users/${id}/grants`, { module_key: mk.i.value.trim(), days: days.i.value ? +days.i.value : null }); toast('مجوز ثبت شد'); overview(id, mm); }) }, 'اعطای دسترسی')),
        h('h3', {}, 'اشتراک‌ها'), ...(o.subscriptions.length ? o.subscriptions.map(s => h('div', {}, `${s.plan} — ${s.status} تا ${fmt(s.expires_at)}`)) : [h('p', { class: 'mut' }, 'اشتراکی ثبت نشده.')]), pk,
        h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { if (!pk.setError(pk.i.value.trim() ? '' : 'کلید پلن لازم است')) return; await api('POST', `/api/admin/users/${id}/subscription`, { plan_key: pk.i.value.trim() }); toast('اشتراک ثبت شد'); overview(id, mm); }) }, 'اعطای اشتراک')),
        h('h3', {}, 'فعالیت اخیر'), ...(o.recent_activity.length ? o.recent_activity.map(a => h('div', { class: 'mut' }, a.action + ' · ' + fmt(a.created_at))) : [h('p', { class: 'mut' }, 'فعالیتی نیست.')])];
      var mm = m || openModal(o.user.email, ...body); if (m) m.set(...body);
    }
    q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(loadU, 350); });
    box.append(h('div', { class: 'search' }, ico('search'), q), res); loadU();
  },
  async modules(box) {
    const fs = { key: F('کلید (انگلیسی)', 'text', { dir: 'ltr' }), name: F('نام'), description: F('توضیحات'), icon: F('آیکون (ایموجی)'), image_url: F('آدرس تصویر (https)', 'url', { dir: 'ltr' }), category: F('دسته‌بندی'), version: F('نسخه', 'text', { dir: 'ltr' }), route: F('مسیر', 'text', { dir: 'ltr' }) };
    const paid = inp('checkbox'), role = h('select', {}, h('option', { value: 'user' }, 'کاربر'), h('option', { value: 'admin' }, 'مدیر')), list = h('div');
    const loadM = () => tbl(list, '/api/admin/modules', [['', m => m.icon], ['کلید', m => m.key], ['نام', m => m.name], ['نسخه', m => m.version], ['نوع', m => badge(m.is_paid ? 'پولی' : 'رایگان', m.is_paid ? 'pri' : 'ok')], ['پیاده‌سازی', m => tone(m.implemented, 'دارد', 'ندارد')], ['وضعیت', m => tone(m.is_active, 'فعال', 'غیرفعال')],
      ['', m => h('div', { class: 'row' }, h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('PATCH', '/api/admin/modules/' + m.id, { is_active: !m.is_active }); loadM(); }) }, m.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی'),
        h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('PATCH', '/api/admin/modules/' + m.id, { is_paid: !m.is_paid }); loadM(); }) }, m.is_paid ? 'رایگان کن' : 'پولی کن'))]]);
    box.append(list, h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const a = fs.key.setError(fs.key.i.value.trim() ? '' : 'کلید لازم است'), b = fs.name.setError(fs.name.i.value.trim() ? '' : 'نام لازم است'); if (!a || !b) return;
      const b2 = Object.fromEntries(Object.entries(fs).filter(([, v]) => v.i.value).map(([k, v]) => [k, v.i.value])); b2.is_paid = paid.checked; b2.min_role = role.value;
      await api('POST', '/api/admin/modules', b2); toast('ثبت شد'); loadM(); }) }, h('h3', {}, 'ثبت ماژول جدید'), h('p', { class: 'mut' }, 'ماژولی که پیاده‌سازی کدی ندارد فقط ثبت می‌شود و قابل فعال‌سازی نیست.'), h('p'),
      h('div', { class: 'grid two' }, Object.values(fs)), h('div', { class: 'sw' }, paid, h('label', { for: (paid.id = 'paid') }, 'ماژول پولی')), field('حداقل نقش', role), h('button', { class: 'btn', type: 'submit' }, 'ثبت'))); loadM();
  },
  async plans(box) {
    const fs = { key: F('کلید', 'text', { dir: 'ltr' }), name: F('نام'), price: F('قیمت', 'number', { min: 0 }), mods: F('کلید ماژول‌ها (با ویرگول)', 'text', { dir: 'ltr' }) }, C = { code: F('کد تخفیف', 'text', { dir: 'ltr' }), percent: F('درصد', 'number', { min: 1, max: 100 }), max: F('حداکثر استفاده (اختیاری)', 'number', { min: 1 }) };
    const iv = h('select', {}, h('option', { value: 'month' }, 'ماهانه'), h('option', { value: 'year' }, 'سالانه')), pb = h('div'), cb = h('div');
    const loadP = () => { tbl(pb, '/api/admin/plans', [['کلید', p => p.key], ['نام', p => p.name], ['دوره', p => p.interval === 'year' ? 'سالانه' : p.interval === 'month' ? 'ماهانه' : p.interval], ['قیمت', p => fa(p.price)], ['ماژول‌ها', p => p.modules.join('، ')], ['وضعیت', p => tone(p.is_active, 'فعال', 'غیرفعال')],
      ['', p => h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('PATCH', '/api/admin/plans/' + p.id, { is_active: !p.is_active }); loadP(); }) }, p.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی')]]);
      tbl(cb, '/api/admin/coupons', [['کد', c => c.code], ['درصد', c => fa(c.percent) + '٪'], ['استفاده', c => `${fa(c.used)}/${c.max_uses == null ? '∞' : fa(c.max_uses)}`]], { search: false }); };
    box.append(h('h3', {}, 'پلن‌ها'), pb, h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const ok = [fs.key, fs.name, fs.price].map(f => f.setError(f.i.value.trim() ? '' : 'این فیلد لازم است')); if (ok.includes(false)) return;
      await api('POST', '/api/admin/plans', { key: fs.key.i.value.trim(), name: fs.name.i.value.trim(), price: +fs.price.i.value, interval: iv.value, module_keys: fs.mods.i.value.split(',').map(s => s.trim()).filter(Boolean) }); toast('پلن ساخته شد'); loadP(); }) },
      h('h3', {}, 'پلن جدید'), h('p'), h('div', { class: 'grid two' }, Object.values(fs), field('دوره', iv)), h('button', { class: 'btn', type: 'submit' }, 'ساخت پلن')),
      h('h3', {}, 'کدهای تخفیف'), cb, h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const ok = [C.code, C.percent].map(f => f.setError(f.i.value.trim() ? '' : 'این فیلد لازم است')); if (ok.includes(false)) return;
        await api('POST', '/api/admin/coupons', { code: C.code.i.value.trim(), percent: +C.percent.i.value, max_uses: C.max.i.value ? +C.max.i.value : null }); toast('کد تخفیف ساخته شد'); loadP(); }) },
        h('h3', {}, 'کد تخفیف جدید'), h('p'), h('div', { class: 'grid two' }, Object.values(C)), h('button', { class: 'btn', type: 'submit' }, 'ساخت کد'))); loadP();
  },
  payments: logView('/api/admin/payments', [['#', r => fa(r.id)], ['کاربر', r => fa(r.user_id)], ['نوع', r => r.kind], ['مبلغ', r => fa(r.amount)], ['وضعیت', r => badge(r.status)], ['زمان', r => fmt(r.created_at)]]),
  async files(box) {
    const list = h('div'), loadF = () => tbl(list, '/api/admin/files', [['کاربر', f => fa(f.user_id)], ['نام', f => f.name], ['حجم', f => bytes(f.size)], ['زمان', f => fmt(f.created_at)],
      ['', f => h('button', { class: 'btn sm ghost', type: 'button', onclick: guard(async () => { if (await confirmBox('حذف فایل', `فایل «${f.name}» حذف شود؟`, 'حذف')) { await api('DELETE', '/api/admin/files/' + f.id); loadF(); } }) }, ico('trash'), 'حذف')]]);
    box.append(h('p', { class: 'mut' }, 'فقط فراداده نمایش داده می‌شود؛ محتوای فایل‌های خصوصی در دسترس نیست.'), list); loadF();
  },
  async notify(box) {
    const t = F('عنوان'), u = F('شناسه کاربر (خالی = همه کاربران)', 'number', { min: 1 }), ta = h('textarea', { rows: 4 }), fb = field('متن', ta);
    box.append(h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => { e.preventDefault(); const a = t.setError(t.i.value.trim() ? '' : 'عنوان لازم است'), c = fb.setError(ta.value.trim() ? '' : 'متن لازم است'); if (!a || !c) return;
      if (!u.i.value && !await confirmBox('ارسال به همه', 'این اعلان برای همه کاربران ارسال می‌شود. ادامه می‌دهید؟', 'ارسال', false)) return;
      await api('POST', '/api/admin/notifications', { title: t.i.value.trim(), body: ta.value, user_id: u.i.value ? +u.i.value : null }); toast('ارسال شد'); t.i.value = ta.value = ''; }) }, t, fb, u, h('button', { class: 'btn', type: 'submit' }, ico('send'), 'ارسال')));
  },
  audit: logView('/api/admin/logs/audit', [['اقدام', r => r.action], ['هدف', r => r.target], ['مدیر', r => fa(r.actor_id)], ['IP', r => h('span', { dir: 'ltr' }, r.ip)], ['زمان', r => fmt(r.created_at)]]),
  activity: logView('/api/admin/logs/activity', [['کاربر', r => fa(r.user_id)], ['اقدام', r => r.action], ['زمان', r => fmt(r.created_at)]]),
  errors: logView('/api/admin/logs/errors', [['مسیر', r => h('span', { dir: 'ltr' }, r.path)], ['پیام', r => r.message], ['زمان', r => fmt(r.created_at)]]),
  security: logView('/api/admin/logs/security', [['نوع', r => r.kind], ['ایمیل', r => h('span', { dir: 'ltr' }, r.email)], ['IP', r => h('span', { dir: 'ltr' }, r.ip)], ['زمان', r => fmt(r.created_at)]]),
  async settings(box) {
    await load(box, () => api('GET', '/api/admin/settings'), s => { const open = inp('checkbox', { id: 'reg' }), name = F('نام پلتفرم', 'text', { value: s.platform_name || '' }); open.checked = s.registration_open !== false;
      return h('form', { class: 'card', onsubmit: guard(async e => { e.preventDefault(); await api('PUT', '/api/admin/settings/registration_open', { value: open.checked }); await api('PUT', '/api/admin/settings/platform_name', { value: name.i.value }); toast('ذخیره شد'); }) },
        h('div', { class: 'sw' }, open, h('label', { for: 'reg' }, 'ثبت‌نام کاربران جدید باز باشد')), name, h('button', { class: 'btn', type: 'submit' }, 'ذخیره')); });
  },
};
boot();
