import { h, api, state, toast, guard, applyTheme, fmt, fa, bytes, ico, badge, field, openModal, confirmBox, empty, load, dataTable, shell, hooks } from '/static/common.js';
const root = document.getElementById('root');
document.documentElement.dataset.app = 'admin';
hooks.on401 = () => { location.href = '/'; };
const G = [['نمای کلی', [['stats', 'داشبورد', 'grid']]], ['مدیریت', [['users', 'کاربران', 'users'], ['modules', 'ماژول‌ها', 'box'], ['plans', 'پلن‌ها و تخفیف', 'tag'], ['payments', 'پرداخت‌ها', 'card'], ['files', 'فایل‌ها', 'file'], ['games', 'مرکز بازی‌ها', 'gamepad-2'], ['notify', 'اعلان‌ها', 'send']]],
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
    const modules = await api('GET', '/api/admin/available-modules');
    let page = 1, totalPages = 1, qTimer = null, templates = [], lastRows = [];
    const selected = new Set(), q = inp('search', { placeholder: 'جست‌وجو با نام، ایمیل یا شناسه…', 'aria-label': 'جست‌وجوی کاربر' });
    const status = h('select', {}, h('option', { value: 'all' }, 'همه وضعیت‌ها'), h('option', { value: 'active' }, 'فعال'), h('option', { value: 'blocked' }, 'مسدود'));
    const role = h('select', {}, h('option', { value: 'all' }, 'همه نقش‌ها'), h('option', { value: 'user' }, 'کاربر'), h('option', { value: 'admin' }, 'مدیر'));
    const has = h('select', {}, h('option', { value: 'all' }, 'همه دسترسی‌ها'), h('option', { value: 'true' }, 'دارای grant'), h('option', { value: 'false' }, 'بدون grant'));
    const sort = h('select', {}, h('option', { value: 'created_at' }, 'تاریخ ثبت‌نام'), h('option', { value: 'last_login_at' }, 'آخرین ورود'), h('option', { value: 'name' }, 'نام'), h('option', { value: 'email' }, 'ایمیل'));
    const direction = h('select', {}, h('option', { value: 'desc' }, 'نزولی'), h('option', { value: 'asc' }, 'صعودی'));
    const summary = h('div', { class: 'grid' }), table = h('div'), info = h('span', { class: 'mut' });
    const prev = h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { page = Math.max(1, page - 1); await loadUsers(); }) }, 'قبلی');
    const next = h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { page = Math.min(totalPages, page + 1); await loadUsers(); }) }, 'بعدی');
    const pageSize = h('select', {}, h('option', { value: '15' }, '۱۵ ردیف'), h('option', { value: '25', selected: true }, '۲۵ ردیف'), h('option', { value: '50' }, '۵۰ ردیف'), h('option', { value: '100' }, '۱۰۰ ردیف'));
    const createBtn = h('button', { class: 'btn', type: 'button', onclick: guard(() => createAccount()) }, ico('plus'), 'ساخت حساب جدید');
    const bulkDays = inp('number', { min: 1, max: 3650, value: '30', style: 'max-width:110px' });
    const bulkModules = h('select', { multiple: true, size: 3, 'aria-label': 'ماژول‌های تمدید گروهی' }, modules.map(m => h('option', { value: m.key }, `${m.icon} ${m.name}`)));
    const bulkBtn = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
      const ids = [...selected], keys = [...bulkModules.selectedOptions].map(x => x.value);
      if (!ids.length || !keys.length || !(+bulkDays.value >= 1)) { toast('کاربر، ماژول و مدت معتبر انتخاب کنید', true); return; }
      if (!await confirmBox('تمدید گروهی', `برای ${fa(ids.length)} کاربر، دسترسی ${keys.length} ماژول به مدت ${fa(+bulkDays.value)} روز تمدید شود؟`, 'تمدید', false)) return;
      const r = await api('POST', '/api/admin/users/bulk-renew', { user_ids: ids, module_keys: keys, days: +bulkDays.value, extend_existing: true });
      toast(`تمدید انجام شد؛ ${fa(r.grants_updated)} دسترسی به‌روزرسانی شد`); selected.clear(); await loadUsers();
    }) }, ico('refresh'), 'تمدید کاربران انتخاب‌شده');

    box.append(summary,
      h('div', { class: 'card stack' }, h('div', { class: 'row' }, createBtn, h('span', { class: 'grow' }), info),
        h('div', { class: 'grid two' }, field('جست‌وجو', q), field('وضعیت', status), field('نقش', role), field('دسترسی اختصاصی', has), field('مرتب‌سازی بر اساس', sort), field('ترتیب', direction)),
        h('div', { class: 'row' }, field('تعداد ردیف', pageSize), h('span', { class: 'grow' }), prev, next)),
      h('div', { class: 'card stack' }, h('h3', {}, 'تمدید گروهی دسترسی‌ها'), h('p', { class: 'mut' }, 'ابتدا کاربران را از جدول انتخاب کنید؛ دسترسی دائمی کاهش پیدا نمی‌کند.'),
        h('div', { class: 'grid two' }, field('ماژول‌ها (با انتخاب چندگانه)', bulkModules), field('مدت تمدید به روز', bulkDays)), bulkBtn), table);

    function summaryCard(label, value, icon) { return h('div', { class: 'card' }, h('div', { class: 'row mut' }, ico(icon), label), h('div', { class: 'stat' }, fa(value))); }
    function draw(resp) {
      summary.replaceChildren(summaryCard('کل کاربران', resp.summary.total, 'users'), summaryCard('حساب فعال', resp.summary.active, 'check'), summaryCard('مسدود', resp.summary.blocked, 'lock'));
      totalPages = Math.max(1, resp.total_pages); info.textContent = `${fa(resp.total)} کاربر · صفحه ${fa(resp.page)} از ${fa(totalPages)}`;
      prev.disabled = page <= 1; next.disabled = page >= totalPages;
      lastRows = resp.items;
      const body = h('tbody');
      body.replaceChildren(...resp.items.map(u => {
        const check = inp('checkbox', { checked: selected.has(u.id), 'aria-label': `انتخاب ${u.email}` });
        check.addEventListener('change', () => { if (check.checked) selected.add(u.id); else selected.delete(u.id); });
        return h('tr', {},
          h('td', {}, check), h('td', {}, fa(u.id)), h('td', {}, h('b', {}, u.name), h('div', { class: 'mut', dir: 'ltr' }, u.email)),
          h('td', {}, badge(u.role === 'admin' ? 'مدیر' : 'کاربر', u.role === 'admin' ? 'pri' : '')),
          h('td', {}, tone(u.is_active, 'فعال', 'مسدود')),
          h('td', {}, fa(u.active_module_count || 0)), h('td', {}, fa(u.expired_grant_count || 0)),
          h('td', {}, fmt(u.created_at)), h('td', {}, fmt(u.last_login_at)),
          h('td', {}, h('div', { class: 'row' },
            h('button', { class: 'btn sm sec', type: 'button', onclick: guard(() => detail(u.id)) }, 'جزئیات و ماژول‌ها'),
            h('button', { class: 'btn sm ' + (u.is_active ? 'dan' : 'sec'), type: 'button', onclick: guard(async () => {
              if (u.is_active && !await confirmBox('مسدودسازی حساب', `${u.email} مسدود شود؟ نشست‌های قبلی باطل می‌شوند.`, 'مسدودسازی')) return;
              await api('PATCH', `/api/admin/users/${u.id}`, { is_active: !u.is_active }); toast('وضعیت حساب تغییر کرد'); await loadUsers();
            }) }, u.is_active ? 'مسدودسازی' : 'فعال‌سازی'))));
      }));
      table.replaceChildren(h('div', { class: 'card scroll' }, h('table', { 'aria-label': 'فهرست کاربران' },
        h('thead', {}, h('tr', {}, ['انتخاب', 'شناسه', 'کاربر', 'نقش', 'وضعیت', 'ماژول فعال', 'منقضی', 'ثبت‌نام', 'آخرین ورود', 'عملیات'].map(x => h('th', { scope: 'col' }, x)))), body)));
    }
    async function loadUsers() {
      const params = new URLSearchParams({ q: q.value.trim(), page: String(page), page_size: pageSize.value, status: status.value, role: role.value, sort: sort.value, direction: direction.value });
      if (has.value !== 'all') params.set('has_grants', has.value);
      const resp = await api('GET', '/api/admin/users?' + params.toString()); draw(resp);
    }
    q.addEventListener('input', () => { clearTimeout(qTimer); qTimer = setTimeout(() => { page = 1; loadUsers().catch(e => toast(e.message, true)); }, 350); });
    for (const control of [status, role, has, pageSize, sort, direction]) control.addEventListener('change', () => { page = 1; loadUsers().catch(e => toast(e.message, true)); });

    function moduleCards(moduleRows, createMode = false, onRenew = null) {
      const entries = [];
      for (const m of moduleRows) {
        const check = inp('checkbox', { checked: !createMode && m.assigned, disabled: m.is_active === false || m.implemented === false });
        const days = inp('number', { min: 1, max: 3650, placeholder: 'خالی = دائمی', value: m.expires_at ? String(Math.max(1, Math.ceil((new Date(m.expires_at + 'Z') - Date.now()) / 86400000))) : '' });
        const renewDays = inp('number', { min: 1, max: 3650, value: '30', style: 'max-width:100px' });
        const renew = h('button', { class: 'btn sec sm', type: 'button', disabled: m.is_active === false || m.implemented === false || !onRenew, onclick: guard(async () => {
          if (!(+renewDays.value >= 1 && +renewDays.value <= 3650)) { toast('مدت تمدید باید بین ۱ تا ۳۶۵۰ روز باشد', true); return; }
          await onRenew(m, +renewDays.value);
        }) }, 'تمدید');
        const line = h('div', { class: 'card stack' }, h('div', { class: 'row' }, check, h('span', {}, m.icon || '🧩'), h('b', {}, m.name), h('span', { class: 'grow' }), m.expired ? badge('منقضی', 'warn') : m.access ? badge('دارای دسترسی', 'ok') : badge('بدون دسترسی')),
          h('p', { class: 'mut' }, [m.is_active === false ? 'ماژول در حال حاضر غیرفعال است' : (m.description || m.category || ''), m.expires_at ? `پایان دسترسی: ${fmt(m.expires_at)}` : (m.grant_exists ? 'اعتبار: دائمی' : ''), m.granted_by ? `اعطاکننده: شناسه ${fa(m.granted_by)}` : ''].filter(Boolean).join(' · ')), field('مدت اعتبار به روز؛ خالی = دائمی', days));
        if (m.grant_exists || m.assigned) line.append(h('div', { class: 'row' }, field('افزودن اعتبار از پایان فعلی (روز)', renewDays), renew));
        entries.push({ key: m.key || m.module_key, check, days, line });
      }
      return { entries, node: h('div', { class: 'grid two' }, entries.map(x => x.line)) };
    }

    async function detail(id) {
      const modal = openModal('جزئیات حساب کاربری', h('div', { class: 'sk card' }, 'در حال دریافت اطلاعات…'));
      modal.el.classList.add('wide');
      try {
        const [u, mdata, hist] = await Promise.all([
          api('GET', `/api/admin/users/${id}`), api('GET', `/api/admin/users/${id}/modules`), api('GET', `/api/admin/users/${id}/history?limit=30`)
        ]);
        const allMods = mdata.modules.map(m => ({ ...m, key: m.module_key }));
        const cards = moduleCards(allMods, false, async (module, days) => {
          const r = await api('POST', `/api/admin/users/${id}/modules/${module.key}/renew?days=${days}`);
          toast(r.permanent ? 'این دسترسی دائمی است و نیازی به تمدید ندارد' : 'اعتبار ماژول تمدید شد'); modal.close(); await loadUsers();
        });
        const name = inp('text', { value: u.name, maxlength: 120 }), email = inp('email', { value: u.email, dir: 'ltr' }), roleSelect = h('select', {}, h('option', { value: 'user', selected: u.role === 'user' }, 'کاربر'), h('option', { value: 'admin', selected: u.role === 'admin' }, 'مدیر'));
        const templateSelect = h('select', {}, h('option', { value: '' }, 'انتخاب قالب دسترسی'), templates.map(t => h('option', { value: t.id }, t.name)));
        const templateName = inp('text', { placeholder: 'نام قالب جدید', maxlength: 120 });
        const sourceId = inp('number', { min: 1, placeholder: 'شناسه کاربر مبدأ', style: 'max-width:180px' });
        const statusBtn = h('button', { class: 'btn ' + (u.is_active ? 'dan' : 'sec'), type: 'button', onclick: guard(async () => {
          if (u.is_active && !await confirmBox('مسدودسازی حساب', 'حساب مسدود و نشست‌های فعال باطل شود؟', 'مسدودسازی')) return;
          await api('PATCH', `/api/admin/users/${id}`, { is_active: !u.is_active }); toast('وضعیت حساب تغییر کرد'); modal.close(); await loadUsers();
        }) }, u.is_active ? 'مسدودسازی حساب' : 'فعال‌سازی حساب');
        const saveProfile = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (!name.value.trim()) { toast('نام را وارد کنید', true); return; }
          if (!/^\S+@\S+\.\S+$/.test(email.value.trim())) { toast('ایمیل معتبر وارد کنید', true); return; }
          await api('PATCH', `/api/admin/users/${id}`, { name: name.value.trim(), email: email.value.trim(), role: roleSelect.value }); toast('اطلاعات حساب ذخیره شد؛ در صورت تغییر ایمیل، نشست‌های قبلی باطل شدند'); modal.close(); await loadUsers();
        }) }, 'ذخیره اطلاعات حساب');
        const saveModules = h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
          const items = cards.entries.filter(x => x.check.checked && !x.check.disabled).map(x => ({ module_key: x.key, days: x.days.value ? +x.days.value : null }));
          if (cards.entries.some(x => x.check.checked && x.days.value && !(+x.days.value >= 1 && +x.days.value <= 3650))) { toast('مدت اعتبار باید بین ۱ تا ۳۶۵۰ روز باشد', true); return; }
          await api('PUT', `/api/admin/users/${id}/modules`, { items }); toast('دسترسی ماژول‌ها ذخیره شد'); modal.close(); await loadUsers();
        }) }, 'ذخیره تغییرات ماژول‌ها');
        const reset = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (!await confirmBox('بازنشانی رمز عبور', 'رمز جدید تولید و نشست‌های قبلی باطل می‌شوند. کاربر در ورود بعدی باید رمز را تغییر دهد.', 'تولید رمز جدید')) return;
          const r = await api('POST', `/api/admin/users/${id}/reset-password`);
          const pw = inp('text', { value: r.temporary_password, readonly: true, dir: 'ltr' }); pw.select();
          modal.set(h('h3', {}, 'رمز موقت جدید'), h('p', { class: 'mut' }, 'این رمز فقط همین یک‌بار نمایش داده می‌شود. آن را امن در اختیار کاربر قرار دهید.'), pw,
            h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await navigator.clipboard.writeText(r.temporary_password); toast('رمز کپی شد'); }) }, 'کپی رمز'), h('button', { class: 'btn sec', type: 'button', onclick: () => modal.close() }, 'بستن')));
        }) }, 'بازنشانی رمز');
        const logout = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (!await confirmBox('خروج از تمام دستگاه‌ها', 'همه نشست‌های کاربر باطل شوند؟', 'خروج اجباری')) return;
          await api('POST', `/api/admin/users/${id}/force-logout`); toast('تمام نشست‌ها باطل شدند');
        }) }, 'خروج از تمام دستگاه‌ها');
        const copy = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (!(+sourceId.value > 0)) { toast('شناسه کاربر مبدأ را وارد کنید', true); return; }
          if (!await confirmBox('کپی دسترسی‌ها', `مجوزهای اختصاصی کاربر ${sourceId.value} جایگزین مجوزهای این حساب شوند؟`, 'کپی')) return;
          await api('POST', `/api/admin/users/${id}/copy-modules`, { source_user_id: +sourceId.value }); toast('دسترسی‌ها کپی شدند'); modal.close(); await loadUsers();
        }) }, 'کپی دسترسی‌ها');
        const applyTemplate = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (!templateSelect.value) { toast('قالبی انتخاب نشده است', true); return; }
          await api('POST', `/api/admin/users/${id}/apply-template/${templateSelect.value}`); toast('قالب اعمال شد'); modal.close(); await loadUsers();
        }) }, 'اعمال قالب');
        const saveTemplate = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          const items = cards.entries.filter(x => x.check.checked && !x.check.disabled).map(x => ({ module_key: x.key, days: x.days.value ? +x.days.value : null }));
          if (!templateName.value.trim()) { toast('نام قالب را وارد کنید', true); return; }
          await api('POST', '/api/admin/module-access-templates', { name: templateName.value.trim(), items });
          templates = await api('GET', '/api/admin/module-access-templates'); templateSelect.replaceChildren(h('option', { value: '' }, 'انتخاب قالب دسترسی'), ...templates.map(t => h('option', { value: t.id }, t.name)));
          templateName.value = ''; toast('قالب ذخیره شد');
        }) }, 'ذخیره به‌عنوان قالب');
        const historyBox = h('div', { class: 'stack' }, ...(hist.length ? hist.slice(0, 15).map(x => h('div', { class: 'row' }, badge(x.kind === 'admin' ? 'مدیریتی' : 'کاربر'), h('b', {}, x.action), h('span', { class: 'grow' }), h('span', { class: 'mut' }, fmt(x.created_at)))) : [empty('list', 'تاریخچه‌ای وجود ندارد', 'هنوز رویدادی برای این حساب ثبت نشده است.') ]));
        modal.set(
          h('div', { class: 'grid two' }, h('div', { class: 'card stack' }, h('h3', {}, u.name), h('div', { dir: 'ltr' }, u.email), h('div', {}, `شناسه: ${fa(u.id)} · ایجاد: ${fmt(u.created_at)}`), h('div', {}, `آخرین ورود: ${fmt(u.last_login_at)}`), h('div', {}, `آخرین تغییر رمز: ${fmt(u.last_password_change_at)}`), badge(u.module_access_managed ? 'کنترل اختصاصی ماژول‌ها فعال' : 'دسترسی پیش‌فرض'), h('div', { class: 'row' }, statusBtn)),
            h('div', { class: 'card stack' }, h('h3', {}, 'اطلاعات و امنیت'), field('نام', name), field('ایمیل', email), field('نقش', roleSelect), h('div', { class: 'row' }, saveProfile, reset, logout))),
          h('div', { class: 'card stack' }, h('div', { class: 'row' }, h('h3', {}, 'دسترسی اختصاصی ماژول‌ها'), h('span', { class: 'grow' }), badge(`${fa(cards.entries.filter(x => x.check.checked).length)} انتخاب`)),
            h('p', { class: 'mut' }, 'با ذخیره، grantهای اختصاصی جایگزین و کنترل اختصاصی حساب فعال می‌شود؛ ماژول‌های خریداری‌شده/اشتراک حذف نمی‌شوند. فقط ماژول فعال و پیاده‌سازی‌شده قابل تخصیص است. مدت خالی یعنی دائمی.'), cards.node,
            h('div', { class: 'row' }, saveModules)),
          h('div', { class: 'card stack' }, h('h3', {}, 'قالب‌های دسترسی'), h('div', { class: 'row' }, templateSelect, applyTemplate), h('div', { class: 'row' }, templateName, saveTemplate),
            h('h3', {}, 'کپی تنظیمات کاربر دیگر'), h('div', { class: 'row' }, sourceId, copy)),
          h('div', { class: 'card stack' }, h('h3', {}, 'تاریخچه فعالیت و دسترسی'), historyBox));
      } catch (e) { modal.set(h('p', { class: 'mut' }, e.message)); }
    }

    async function createAccount() {
      const name = inp('text', { maxlength: 120 }), email = inp('email', { dir: 'ltr' }), password = inp('password', { autocomplete: 'new-password' }), passwordConfirm = inp('password', { autocomplete: 'new-password' });
      const generate = inp('checkbox', { checked: true }), forceChange = inp('checkbox', { checked: true, disabled: true }), active = inp('checkbox', { checked: true });
      const templateSelect = h('select', {}, h('option', { value: '' }, 'بدون قالب'), templates.map(t => h('option', { value: t.id }, t.name)));
      const entries = modules.map(m => {
        const check = inp('checkbox'), days = inp('number', { min: 1, max: 3650, placeholder: 'خالی = دائمی' });
        return { key: m.key, check, days,
          node: h('div', { class: 'card stack' }, h('div', { class: 'row' }, check, m.icon, h('b', {}, m.name)),
            h('p', { class: 'mut' }, m.description), field('مدت اعتبار به روز', days)) };
      });
      const modal = openModal('ساخت حساب اختصاصی', h('div', { class: 'sk card' }, 'فرم ساخت حساب'));
      modal.el.classList.add('wide');
      password.disabled = true; passwordConfirm.disabled = true;
      generate.addEventListener('change', () => { password.disabled = generate.checked; passwordConfirm.disabled = generate.checked; forceChange.checked = generate.checked; forceChange.disabled = generate.checked; if (generate.checked) { password.value = ''; passwordConfirm.value = ''; } });
      templateSelect.addEventListener('change', () => {
        const t = templates.find(x => String(x.id) === templateSelect.value); if (!t) {
          for (const e of entries) { e.check.checked = false; e.days.value = ''; }
          return;
        }
        for (const e of entries) { const i = t.items.find(x => x.module_key === e.key); e.check.checked = !!i; e.days.value = i && i.days != null ? String(i.days) : ''; }
      });
      const submit = guard(async () => {
        if (!name.value.trim() || !/^\S+@\S+\.\S+$/.test(email.value.trim())) { toast('نام و ایمیل معتبر لازم است', true); return; }
        if (!generate.checked && password.value.length < 10) { toast('رمز باید حداقل ۱۰ کاراکتر باشد', true); return; }
        if (!generate.checked && password.value !== passwordConfirm.value) { toast('تکرار رمز عبور یکسان نیست', true); return; }
        if (entries.some(x => x.check.checked && x.days.value && !(+x.days.value >= 1 && +x.days.value <= 3650))) {
          toast('مدت اعتبار هر ماژول باید بین ۱ تا ۳۶۵۰ روز باشد', true); return;
        }
        const payload = { name: name.value.trim(), email: email.value.trim(), generate_password: generate.checked, require_password_change: forceChange.checked, is_active: active.checked,
          modules: entries.filter(x => x.check.checked).map(x => ({ module_key: x.key, days: x.days.value ? +x.days.value : null })) };
        if (!generate.checked) { payload.password = password.value; payload.password_confirm = passwordConfirm.value; }
        const r = await api('POST', '/api/admin/users', payload);
        toast('حساب کاربری ساخته شد'); await loadUsers();
        if (r.temporary_password) {
          const pw = inp('text', { value: r.temporary_password, readonly: true, dir: 'ltr' });
          modal.set(h('h3', {}, 'حساب ساخته شد'), h('p', {}, `شناسه کاربر: ${fa(r.id)} · ${r.email}`),
            h('p', { class: 'mut' }, 'رمز موقت فقط همین یک‌بار نمایش داده می‌شود. آن را امن نگهداری کنید.'), pw,
            h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await navigator.clipboard.writeText(r.temporary_password); toast('رمز کپی شد'); }) }, 'کپی رمز'),
              h('button', { class: 'btn sec', type: 'button', onclick: () => modal.close() }, 'بستن')));
        } else modal.close();
      });
      modal.set(
        h('div', { class: 'grid two' }, field('نام کامل', name), field('ایمیل', email)),
        h('div', { class: 'card stack' }, h('h3', {}, 'رمز عبور'), h('div', { class: 'row' }, generate, h('label', {}, 'تولید خودکار رمز امن و الزام تغییر آن در اولین ورود')), field('رمز عبور دلخواه', password), field('تکرار رمز عبور', passwordConfirm), h('div', { class: 'row' }, forceChange, h('label', {}, 'الزام تغییر رمز در اولین ورود'))),
        h('div', { class: 'card stack' }, h('h3', {}, 'قالب دسترسی'), templateSelect),
        h('div', { class: 'card stack' }, h('h3', {}, 'ماژول‌های اولیه'), h('div', { class: 'grid two' }, entries.map(x => x.node))),
        h('div', { class: 'row' }, active, h('label', {}, 'حساب از ابتدا فعال باشد'), h('span', { class: 'grow' }),
          h('button', { class: 'btn', type: 'button', onclick: submit }, 'ایجاد حساب')));
    }

    try { templates = await api('GET', '/api/admin/module-access-templates'); } catch (_) { templates = []; }
    await loadUsers();
  },
  async modules(box) {
    const fs = { key: F('کلید (انگلیسی)', 'text', { dir: 'ltr' }), name: F('نام'), description: F('توضیحات'), icon: F('آیکون (ایموجی)'), image_url: F('آدرس تصویر (https)', 'url', { dir: 'ltr' }), category: F('دسته‌بندی'), version: F('نسخه', 'text', { dir: 'ltr' }), route: F('مسیر', 'text', { dir: 'ltr' }) };
    const paid = inp('checkbox'), role = h('select', {}, h('option', { value: 'user' }, 'کاربر'), h('option', { value: 'admin' }, 'مدیر')), list = h('div');
    const loadM = () => tbl(list, '/api/admin/modules', [['', m => m.icon], ['کلید', m => m.key], ['نام', m => m.name], ['نسخه', m => m.version], ['نوع', m => badge(m.is_paid ? 'پولی' : 'رایگان', m.is_paid ? 'pri' : 'ok')], ['پیاده‌سازی', m => tone(m.implemented, 'دارد', 'ندارد')], ['وضعیت', m => tone(m.is_active, 'فعال', 'غیرفعال')],
      ['', m => h('div', { class: 'row' }, m.key === 'study_space' ? h('a', { class: 'btn sm', href: '/#m:study_space/admin' }, 'مدیریت StudySpace') : null, h('button', { class: 'btn sm sec', type: 'button', onclick: guard(async () => { await api('PATCH', '/api/admin/modules/' + m.id, { is_active: !m.is_active }); loadM(); }) }, m.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی'),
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
  async games(box) {
    const API = '/api/m/games';
    const summary = h('div', { class: 'grid' });
    const perGameStats = h('div');
    const list = h('div', { class: 'stack' });
    const activityBox = h('div');
    let renderGameRows = () => {};
    const gameSearch = h('input', { type: 'search', class: 'input', placeholder: 'جست‌وجوی نام، شناسه یا دسته‌بندی بازی…',
      'aria-label': 'جست‌وجوی بازی', oninput: () => renderGameRows() });
    const gameStatus = h('select', { class: 'input', 'aria-label': 'فیلتر وضعیت بازی', onchange: () => renderGameRows() },
      h('option', { value: 'all' }, 'همه وضعیت‌ها'), h('option', { value: 'draft' }, 'پیش‌نویس'),
      h('option', { value: 'published' }, 'منتشرشده'), h('option', { value: 'archived' }, 'بایگانی‌شده'),
      h('option', { value: 'disabled' }, 'غیرفعال'));
    const userId = inp('number', { min: '1', placeholder: 'شناسه کاربر برای مشاهده فعالیت' });
    const loadActivity = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
      if (!(+userId.value > 0)) { toast('شناسه کاربر معتبر وارد کنید', true); return; }
      const rows = await api('GET', API + '/admin/users/' + userId.value + '/activity');
      activityBox.replaceChildren(rows.length ? dataTable({ rows, search: false, cols: [
        ['بازی', r => r.game_name], ['وضعیت', r => r.status], ['امتیاز', r => r.score == null ? '—' : fa(r.score)],
        ['مدت', r => fa(r.duration_seconds) + ' ثانیه'], ['زمان شروع', r => fmt(r.started_at)],
      ] }) : empty('activity', 'فعالیتی ثبت نشده است'));
    }) }, 'نمایش فعالیت');
    box.append(h('div', { class: 'card stack' }, h('h3', {}, 'گزارش کلی بازی‌ها'), summary,
      h('h4', {}, 'آمار به‌ازای هر بازی'), perGameStats),
      h('div', { class: 'card stack' }, h('h3', {}, 'فعالیت یک کاربر'), h('div', { class: 'row' }, field('شناسه کاربر', userId), loadActivity), activityBox));

    const createFields = () => ({
      slug: F('شناسه انگلیسی (slug)', 'text', { dir: 'ltr', placeholder: 'reaction-challenge' }),
      name: F('نام بازی'), description: F('توضیح کوتاه'), instructions: F('راهنمای بازی'),
      category: F('دسته‌بندی'), thumbnail_url: F('نشانی تصویر (اختیاری)', 'url', { dir: 'ltr' }),
      version: F('نسخه', 'text', { value: '1.0.0', dir: 'ltr' }),
      display_order: F('ترتیب نمایش', 'number', { min: 0, value: '100' }),
      supported_devices: h('select', { multiple: true, size: 4, 'aria-label': 'دستگاه‌های پشتیبانی‌شده' },
        ...[['android', 'اندروید'], ['ios', 'iOS'], ['desktop', 'رایانه'], ['tablet', 'تبلت']].map(([value, label]) =>
          h('option', { value, selected: true }, label))),
    });
    const create = h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
      const fs = createFields();
      const entryPoints = await api('GET', API + '/admin/entrypoints');
      fs.entry_point = h('select', { class: 'input', 'aria-label': 'موتور بازی داخلی' },
        ...entryPoints.map(e => h('option', { value: e.key }, e.title + ' (' + e.key + ')')));
      const modal = openModal('افزودن بازی داخلی', h('p', { class: 'mut' }, 'در این نسخه فقط بازی‌های داخلی تأییدشده قابل ثبت هستند. بارگذاری و اجرای فایل اجرایی آزاد پشتیبانی نمی‌شود.'));
      const form = h('form', { class: 'stack', onsubmit: guard(async e => {
        e.preventDefault();
        const valid = [fs.slug, fs.name].map(f => f.setError(f.i.value.trim() ? '' : 'این فیلد لازم است'));
        if (valid.includes(false)) return;
        await api('POST', API + '/admin/games', {
          slug: fs.slug.i.value.trim(), name: fs.name.i.value.trim(), description: fs.description.i.value,
          instructions: fs.instructions.i.value, category: fs.category.i.value || 'عمومی',
          thumbnail_url: fs.thumbnail_url.i.value.trim(), version: fs.version.i.value.trim() || '1.0.0',
          entry_point: fs.entry_point.value, supported_devices: [...fs.supported_devices.selectedOptions].map(o => o.value),
          display_order: Number(fs.display_order.i.value || 100)
        });
        toast('بازی به‌صورت پیش‌نویس ثبت شد'); modal.close(); await refreshGames();
      }) },
        field('موتور بازی (فهرست تأییدشدهٔ برنامه)', fs.entry_point),
        h('div', { class: 'grid two' }, fs.slug, fs.name, fs.category, fs.version, fs.thumbnail_url, fs.display_order),
        fs.description, fs.instructions, field('دستگاه‌های پشتیبانی‌شده (چند انتخاب)', fs.supported_devices),
        h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'submit' }, 'ثبت پیش‌نویس')));
      modal.set(form);
    }) }, ico('plus'), 'افزودن بازی');
    box.append(h('div', { class: 'row' }, h('h3', {}, 'فهرست بازی‌ها'), h('span', { class: 'grow' }), create),
      h('div', { class: 'row wrap' }, field('جست‌وجو', gameSearch), field('فیلتر وضعیت', gameStatus)), list);

    async function refreshGames() {
      const [games, stats] = await Promise.all([api('GET', API + '/admin/games'), api('GET', API + '/admin/statistics')]);
      const kpi = (label, value) => h('div', { class: 'card' }, h('div', { class: 'mut' }, label), h('div', { class: 'stat' }, fa(value)));
      summary.replaceChildren(kpi('کل بازی‌ها', stats.games), kpi('منتشرشده', stats.published),
        kpi('فعال', stats.active), kpi('جلسه‌های ثبت‌شده', stats.sessions),
        kpi('زمان کل (ثانیه)', stats.total_duration_seconds));
      perGameStats.replaceChildren(stats.per_game.length ? dataTable({ rows: stats.per_game, search: false, cols: [
        ['بازی', r => r.game_name], ['جلسه‌ها', r => fa(r.sessions)],
        ['زمان کل (ثانیه)', r => fa(r.duration_seconds)],
      ] }) : empty('gamepad-2', 'هنوز آماری ثبت نشده است'));
      function editGame(game) {
        const fs = {
          slug: F('شناسه', 'text', { dir: 'ltr', value: game.slug }), name: F('نام', 'text', { value: game.name }),
          description: F('توضیح کوتاه', 'text', { value: game.description }),
          instructions: F('راهنما', 'text', { value: game.instructions }),
          category: F('دسته‌بندی', 'text', { value: game.category }),
          thumbnail_url: F('نشانی تصویر', 'url', { dir: 'ltr', value: game.thumbnail_url }),
          version: F('نسخه', 'text', { dir: 'ltr', value: game.version }),
          display_order: F('ترتیب نمایش', 'number', { min: 0, value: String(game.display_order) }),
          supported_devices: h('select', { multiple: true, size: 4, 'aria-label': 'دستگاه‌های پشتیبانی‌شده' },
            ...[['android', 'اندروید'], ['ios', 'iOS'], ['desktop', 'رایانه'], ['tablet', 'تبلت']].map(([value, label]) =>
              h('option', { value, selected: game.supported_devices.includes(value) }, label))),
          availability_mode: h('select', {}, h('option', { value: 'selected', selected: game.availability_mode === 'selected' }, 'کاربران انتخاب‌شده'), h('option', { value: 'all', selected: game.availability_mode === 'all' }, 'همه کاربران واجد شرایط')),
          is_active: inp('checkbox', { checked: game.is_active }),
        };
        const modal = openModal('ویرایش بازی: ' + game.name);
        const form = h('form', { class: 'stack', onsubmit: guard(async e => {
          e.preventDefault();
          const data = Object.fromEntries(['slug', 'name', 'description', 'instructions', 'category', 'thumbnail_url', 'version', 'display_order'].map(k => [k, fs[k].i.value]));
          data.display_order = Number(data.display_order || 100); data.availability_mode = fs.availability_mode.value; data.is_active = fs.is_active.checked;
          data.supported_devices = [...fs.supported_devices.selectedOptions].map(o => o.value);
          await api('PATCH', API + '/admin/games/' + game.id, data); toast('اطلاعات بازی ذخیره شد'); modal.close(); await refreshGames();
        }) }, field('موتور بازی (فهرست تأییدشدهٔ برنامه)', fs.entry_point),
        h('div', { class: 'grid two' }, fs.slug, fs.name, fs.category, fs.version, fs.thumbnail_url, fs.display_order),
          fs.description, fs.instructions, field('دستگاه‌های پشتیبانی‌شده (چند انتخاب)', fs.supported_devices), field('نحوه تخصیص دسترسی', fs.availability_mode),
          h('div', { class: 'sw' }, fs.is_active, h('label', {}, 'بازی فعال باشد')),
          h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'submit' }, 'ذخیره تغییرات')));
        modal.set(form);
      }
      function accessGame(game) {
        const picked = new Map(); let upage = 1, utotal = 1;
        const selectUsers = h('select', { multiple: true, size: 8, 'aria-label': 'انتخاب چند کاربر' });
        const uq = inp('search'); uq.placeholder = 'جست‌وجوی نام یا ایمیل';
        const pickInfo = h('p', { class: 'mut', role: 'status' }), pageInfo = h('span', { class: 'mut' });
        const prevBtn = h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => loadUserPage(upage - 1)) }, 'قبلی');
        const nextBtn = h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => loadUserPage(upage + 1)) }, 'بعدی');
        selectUsers.addEventListener('change', () => {
          [...selectUsers.options].forEach(o => o.selected ? picked.set(o.value, o.textContent) : picked.delete(o.value));
          pickInfo.textContent = `${fa(picked.size)} کاربر انتخاب شده (در همهٔ صفحه‌ها)`;
        });
        async function loadUserPage(n) {
          const params = new URLSearchParams({ q: uq.value.trim(), page: String(n), page_size: '25' });
          const resp = await api('GET', '/api/admin/users?' + params.toString());
          upage = resp.page; utotal = Math.max(1, resp.total_pages || 1);
          selectUsers.replaceChildren(...(resp.items || []).map(u => { const o = h('option', { value: String(u.id) }, `${u.name} — ${u.email} (#${u.id})`); o.selected = picked.has(String(u.id)); return o; }));
          pageInfo.textContent = `صفحهٔ ${fa(upage)} از ${fa(utotal)}`; prevBtn.disabled = upage <= 1; nextBtn.disabled = upage >= utotal;
        }
        let uTimer = null; uq.addEventListener('input', () => { clearTimeout(uTimer); uTimer = setTimeout(() => guard(() => loadUserPage(1))(), 350); });
        const expiry = inp('datetime-local');
        const modal = openModal('مدیریت دسترسی: ' + game.name,
          h('p', { class: 'mut' }, 'در حالت «همه کاربران»، هر کاربری که مجوز مرکز بازی‌ها را داشته باشد بازی را می‌بیند. در حالت اختصاصی، فقط کاربران انتخاب‌شده دسترسی دارند.'));
        const grantBtn = h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
          const ids = [...picked.keys()].map(Number);
          if (!ids.length) { toast('حداقل یک کاربر انتخاب کنید', true); return; }
          const expires_at = expiry.value ? new Date(expiry.value).toISOString() : null;
          const result = await api('POST', API + '/admin/games/' + game.id + '/access', { user_ids: ids, expires_at });
          toast(`${fa(result.granted)} مجوز ثبت شد`); modal.close(); await refreshGames();
        }) }, 'اعطای دسترسی به کاربران انتخاب‌شده');
        const allBtn = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          await api('PATCH', API + '/admin/games/' + game.id, { availability_mode: 'all' });
          toast('دسترسی برای همه کاربران واجد شرایط فعال شد'); modal.close(); await refreshGames();
        }) }, 'دسترسی همه کاربران');
        const selectedBtn = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          await api('PATCH', API + '/admin/games/' + game.id, { availability_mode: 'selected' });
          toast('حالت دسترسی اختصاصی فعال شد'); await refreshGames();
        }) }, 'فقط کاربران انتخاب‌شده');
        const grantsList = h('div', { class: 'stack' });
        async function refreshGrants() {
          const grants = await api('GET', API + '/admin/games/' + game.id + '/access');
          grantsList.replaceChildren(...(grants.length ? grants.map(grant => {
            const state = !grant.is_active ? 'لغوشده' : grant.is_expired ? 'منقضی' : 'فعال';
            return h('div', { class: 'row wrap card' },
              h('div', { class: 'grow' }, h('strong', {}, grant.name || 'کاربر'),
                h('p', { class: 'mut' }, `${grant.email} · شناسه ${fa(grant.user_id)} · ${state}`),
                h('p', { class: 'mut' }, grant.expires_at ? `انقضا: ${fmt(grant.expires_at)}` : 'دسترسی دائمی')),
              grant.is_active ? h('button', { class: 'btn dan sm', type: 'button', onclick: guard(async () => {
                if (!await confirmBox('لغو دسترسی', `دسترسی ${grant.name} به این بازی لغو شود؟`, 'لغو دسترسی')) return;
                await api('DELETE', API + '/admin/games/' + game.id + '/access/' + grant.user_id);
                toast('دسترسی کاربر لغو شد'); await refreshGrants();
              }) }, 'لغو دسترسی') : null);
          }) : [empty('users', 'مجوز اختصاصی ثبت نشده است')]),
          h('p', { class: 'mut' }, grants.length >= 500 ? 'نمایش فهرست به ۵۰۰ مجوز محدود شده است.' : 'فهرست مجوزهای اختصاصی این بازی'));
        }
        modal.set(h('div', { class: 'stack' }, field('جست‌وجوی کاربر', uq), field('کاربران (برای چند انتخاب Ctrl یا لمس چندگانه)', selectUsers),
          h('div', { class: 'row' }, prevBtn, pageInfo, nextBtn), pickInfo, field('انقضای اختیاری (خالی = دائمی)', expiry),
          h('div', { class: 'row' }, grantBtn), h('div', { class: 'row' }, allBtn, selectedBtn),
          h('h4', {}, 'مجوزهای فعلی'), grantsList));
        guard(() => loadUserPage(1))();
        refreshGrants().catch(e => grantsList.replaceChildren(empty('alert', 'دریافت مجوزها ناموفق بود', e.message)));
      }
      async function assetsGame(game) {
        const modal = openModal('تصاویر بازی «' + game.name + '»',
          h('p', { class: 'mut' }, 'هر جایگاه مستقل است. فرمت JPEG/PNG/WebP، حداکثر ۳ مگابایت، ابعاد ۶۴ تا ۴۰۹۶ پیکسل. تصویر بزرگ پیش از ارسال در مرورگر بهینه می‌شود. جایگاه بدون تصویر سفارشی از تصویر پیش‌فرض استفاده می‌کند.'));
        const grid = h('div', { class: 'grid', style: 'grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:12px' });
        // کاهش حجم سمت مرورگر (بدون وابستگی سرور): بزرگ‌ترین ضلع حداکثر ۹۰۰ پیکسل، خروجی WebP
        async function optimise(file) {
          if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return file;
          try {
            const bmp = await createImageBitmap(file), k = Math.min(1, 900 / Math.max(bmp.width, bmp.height));
            if (k === 1 && file.size <= 400 * 1024) return file;
            const c = document.createElement('canvas'); c.width = Math.max(64, Math.round(bmp.width * k)); c.height = Math.max(64, Math.round(bmp.height * k));
            c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
            const blob = await new Promise(r => c.toBlob(r, 'image/webp', 0.85));
            return blob && blob.size < file.size ? new File([blob], 'image.webp', { type: 'image/webp' }) : file;
          } catch (e) { return file; }
        }
        async function load() {
          const data = await api('GET', API + '/admin/games/' + game.id + '/assets');
          grid.replaceChildren(...data.assets.map(a => {
            const picker = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', hidden: true,
              onchange: guard(async e => {
                const f = e.target.files[0]; if (!f) return;
                const fd = new FormData(); fd.append('file', await optimise(f)); fd.append('label', (a.label || ''));
                await api('PUT', API + '/admin/games/' + game.id + '/assets/' + a.slot, fd, true);
                toast('تصویر ' + fa(a.slot + 1) + ' ذخیره شد'); await load();
              }) });
            const badgeLabel = a.source === 'custom' ? badge('سفارشی', 'ok') : a.source === 'default' ? badge('پیش‌فرض') : badge('خالی', 'warn');
            return h('div', { class: 'card stack', style: 'padding:8px;text-align:center' },
              h('div', { class: 'row' }, h('b', {}, 'تصویر ' + fa(a.slot + 1)), h('span', { class: 'grow' }), badgeLabel),
              a.source === 'missing' ? h('div', { class: 'mut', style: 'aspect-ratio:1;display:grid;place-items:center;border:1px dashed var(--line);border-radius:10px' }, 'بدون تصویر')
                : h('img', { src: a.preview_url, alt: 'پیش‌نمایش تصویر ' + (a.slot + 1), loading: 'lazy', style: 'width:100%;aspect-ratio:1;object-fit:cover;border-radius:10px' }),
              picker,
              h('button', { class: 'btn sec sm', type: 'button', onclick: () => picker.click() }, a.source === 'custom' ? 'جایگزینی' : 'بارگذاری'),
              a.source === 'custom' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => {
                if (!await confirmBox('حذف تصویر سفارشی', 'تصویر پیش‌فرض این جایگاه برمی‌گردد. ادامه؟', 'حذف')) return;
                await api('DELETE', API + '/admin/games/' + game.id + '/assets/' + a.slot); toast('تصویر سفارشی حذف شد'); await load();
              }) }, 'بازگشت به پیش‌فرض') : null);
          }));
        }
        modal.set(h('div', { class: 'stack' }, grid));
        await load();
      }
      // «مول‌زنی»: تصویر + نام + امتیاز + وزن + فعال/غیرفعال برای هر هدف، و پارامترهای سختی. بدون تغییر کد قابل‌ویرایش است.
      async function targetsGame(game) {
        const modal = openModal('اهداف و تنظیمات بازی «' + game.name + '»',
          h('p', { class: 'mut' }, 'هر هدف تصویر، نام، امتیاز و وزن ظهور مستقل دارد. تصویر بلافاصله ذخیره می‌شود؛ نام، امتیاز، وزن، وضعیت و سختی با «ذخیرهٔ تنظیمات» ثبت می‌شوند. هدف فعال بدون تصویر در بازی نمایش داده نمی‌شود. تغییرات روی دورهای تازه اعمال می‌شود.'));
        const grid = h('div', { class: 'grid', style: 'grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px' });
        const diffBox = h('div', { class: 'grid two' });
        async function optimise(file) {
          if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return file;
          try {
            const bmp = await createImageBitmap(file), k = Math.min(1, 900 / Math.max(bmp.width, bmp.height));
            if (k === 1 && file.size <= 400 * 1024) return file;
            const c = document.createElement('canvas'); c.width = Math.max(64, Math.round(bmp.width * k)); c.height = Math.max(64, Math.round(bmp.height * k));
            c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
            const blob = await new Promise(r => c.toBlob(r, 'image/webp', 0.85));
            return blob && blob.size < file.size ? new File([blob], 'image.webp', { type: 'image/webp' }) : file;
          } catch (e) { return file; }
        }
        let inputs = [], diffInputs = {};
        const num = (v, min, max) => inp('number', { value: String(v), min: String(min), max: String(max), step: '1', inputmode: 'numeric' });
        async function load() {
          const [conf, imgs] = await Promise.all([api('GET', API + '/admin/games/' + game.id + '/config'), api('GET', API + '/admin/games/' + game.id + '/assets')]);
          const L = conf.limits; inputs = [];
          grid.replaceChildren(...conf.config.targets.map(t => {
            const a = imgs.assets[t.slot];
            const name = inp('text', { value: t.name, maxlength: String(L.name_len) });
            const points = num(t.points, L.points[0], L.points[1]), weight = num(t.weight, L.weight[0], L.weight[1]);
            const active = inp('checkbox'); active.checked = !!t.active;
            inputs.push({ slot: t.slot, name, points, weight, active });
            const picker = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', hidden: true,
              onchange: guard(async e => {
                const f = e.target.files[0]; if (!f) return;
                const fd = new FormData(); fd.append('file', await optimise(f)); fd.append('label', name.value.trim());
                await api('PUT', API + '/admin/games/' + game.id + '/assets/' + t.slot, fd, true);
                toast('تصویر هدف ' + fa(t.slot + 1) + ' ذخیره شد'); await load();
              }) });
            const src = a.source === 'custom' ? badge('سفارشی', 'ok') : a.source === 'default' ? badge('پیش‌فرض') : badge('بدون تصویر', 'warn');
            return h('div', { class: 'card stack', style: 'padding:8px;text-align:center' },
              h('div', { class: 'row' }, h('b', {}, 'هدف ' + fa(t.slot + 1)), h('span', { class: 'grow' }), src),
              a.source === 'missing' ? h('div', { class: 'mut', style: 'aspect-ratio:1;display:grid;place-items:center;border:1px dashed var(--line);border-radius:10px' }, 'بدون تصویر')
                : h('img', { src: a.preview_url, alt: 'پیش‌نمایش هدف ' + (t.slot + 1), loading: 'lazy', style: 'width:100%;aspect-ratio:1;object-fit:cover;border-radius:10px' }),
              picker,
              h('div', { class: 'row wrap' },
                h('button', { class: 'btn sec sm', type: 'button', onclick: () => picker.click() }, a.source === 'custom' ? 'جایگزینی تصویر' : 'بارگذاری تصویر'),
                a.source === 'custom' ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => {
                  if (!await confirmBox('حذف تصویر سفارشی', a.source === 'custom' && t.slot < 4 ? 'تصویر پیش‌فرض این هدف برمی‌گردد. ادامه؟' : 'این هدف بدون تصویر می‌شود و در بازی نمایش داده نخواهد شد. ادامه؟', 'حذف')) return;
                  await api('DELETE', API + '/admin/games/' + game.id + '/assets/' + t.slot); toast('تصویر سفارشی حذف شد'); await load();
                }) }, 'حذف تصویر') : null),
              field('نام هدف', name), field('امتیاز هر ضربه', points), field('وزن ظهور (بیشتر = بیشتر ظاهر می‌شود)', weight),
              h('div', { class: 'sw' }, active, h('label', { for: (active.id = 'act' + t.slot) }, 'فعال')));
          }));
          const dl = { spawn_interval_start_ms: 'فاصلهٔ ظهور در شروع (میلی‌ثانیه)', spawn_interval_end_ms: 'فاصلهٔ ظهور در پایان بازی (میلی‌ثانیه)',
            visible_start_ms: 'مدت نمایش هدف در شروع (میلی‌ثانیه)', visible_end_ms: 'مدت نمایش هدف در پایان بازی (میلی‌ثانیه)', max_simultaneous: 'حداکثر هدف هم‌زمان' };
          diffInputs = {};
          diffBox.replaceChildren(...Object.keys(dl).map(k => { diffInputs[k] = num(conf.config.difficulty[k], L[k][0], L[k][1]); return field(dl[k], diffInputs[k]); }));
        }
        const saveBtn = h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
          const config = {
            targets: inputs.map(i => ({ slot: i.slot, name: i.name.value.trim(), points: Number(i.points.value), weight: Number(i.weight.value), active: i.active.checked })),
            difficulty: Object.fromEntries(Object.entries(diffInputs).map(([k, v]) => [k, Number(v.value)])),
          };
          await api('PUT', API + '/admin/games/' + game.id + '/config', { config }); toast('تنظیمات بازی ذخیره شد'); await load();
        }) }, 'ذخیرهٔ تنظیمات');
        modal.set(h('div', { class: 'stack' }, h('h4', {}, 'اهداف'), grid, h('h4', {}, 'سختی بازی'), diffBox, h('div', { class: 'row end' }, saveBtn)));
        await load();
      }
      function row(game) {
        const statusLabel = game.publication_status === 'published' ? 'منتشرشده' : game.publication_status === 'archived' ? 'بایگانی' : 'پیش‌نویس';
        return h('article', { class: 'card stack' },
          h('div', { class: 'row' }, h('div', { class: 'grow' }, h('h3', {}, game.name), h('p', { class: 'mut' }, `${game.slug} · ${game.category} · نسخه ${game.version}`)),
            badge(statusLabel, game.publication_status === 'published' ? 'ok' : game.publication_status === 'archived' ? 'warn' : ''),
            tone(game.is_active, 'فعال', 'غیرفعال')),
          h('p', {}, game.description || 'بدون توضیح'),
          h('p', { class: 'mut' }, `دستگاه‌ها: ${game.supported_devices.join('، ')} · دسترسی: ${game.availability_mode === 'all' ? 'همه کاربران واجد شرایط' : 'اختصاصی'}`),
          h('div', { class: 'row wrap' },
            h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => editGame(game)) }, 'ویرایش'),
            h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/games/' + game.id + (game.publication_status === 'published' ? '/unpublish' : '/publish')); toast('وضعیت انتشار تغییر کرد'); await refreshGames(); }) }, game.publication_status === 'published' ? 'لغو انتشار' : 'انتشار'),
            h('button', { class: 'btn sec sm', type: 'button', disabled: game.publication_status !== 'published', onclick: guard(async () => { await api('POST', API + '/admin/games/' + game.id + (game.is_active ? '/disable' : '/activate')); toast('وضعیت فعال‌سازی تغییر کرد'); await refreshGames(); }) }, game.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی'),
            h('button', { class: 'btn sec sm', type: 'button', onclick: () => accessGame(game) }, 'مدیریت دسترسی'),
            game.config_kind === 'whack_a_mole' ? h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => targetsGame(game)) }, 'اهداف و تنظیمات') : null,
            game.asset_slots && !game.config_kind ? h('button', { class: 'btn sec sm', type: 'button', onclick: guard(() => assetsGame(game)) }, 'تصاویر بازی') : null,
            h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await api('POST', API + '/admin/games/' + game.id + '/archive'); toast('بازی بایگانی شد'); await refreshGames(); }) }, 'بایگانی'),
            h('button', { class: 'btn dan sm', type: 'button', onclick: guard(async () => { if (!await confirmBox('حذف بازی', `«${game.name}» فقط در صورت نداشتن سابقه حذف می‌شود. ادامه؟`, 'حذف')) return; await api('DELETE', API + '/admin/games/' + game.id); toast('بازی حذف شد'); await refreshGames(); }) }, 'حذف امن')));
      }
      renderGameRows = () => {
        const q = gameSearch.value.trim().toLocaleLowerCase();
        const status = gameStatus.value;
        const filtered = games.filter(game => {
          const matchesQuery = !q || `${game.name} ${game.slug} ${game.category}`.toLocaleLowerCase().includes(q);
          const matchesStatus = status === 'all' || game.publication_status === status || (status === 'disabled' && !game.is_active);
          return matchesQuery && matchesStatus;
        });
        list.replaceChildren(...(filtered.length ? filtered.map(row) : [empty('gamepad-2', 'بازی‌ای پیدا نشد', 'عبارت جست‌وجو یا فیلتر وضعیت را تغییر دهید.')]));
      };
      renderGameRows();
    }
    await refreshGames();
  },
  async settings(box) {
    await load(box, () => api('GET', '/api/admin/settings'), s => { const open = inp('checkbox', { id: 'reg' }), name = F('نام پلتفرم', 'text', { value: s.platform_name || '' }); open.checked = s.registration_open !== false;
      const general = h('form', { class: 'card', onsubmit: guard(async e => { e.preventDefault(); await api('PUT', '/api/admin/settings/registration_open', { value: open.checked }); await api('PUT', '/api/admin/settings/platform_name', { value: name.i.value }); toast('ذخیره شد'); }) },
        h('div', { class: 'sw' }, open, h('label', { for: 'reg' }, 'ثبت‌نام کاربران جدید باز باشد')), name, h('button', { class: 'btn', type: 'submit' }, 'ذخیره'));
      const telegram = h('div', { class: 'card stack' }, h('h3', {}, 'ذخیره‌سازی تلگرام'), h('p', { class: 'mut' }, 'توکن ربات هرگز در پنل نمایش داده نمی‌شود. فعال‌سازی اصلی از طریق متغیرهای محیطی سرور انجام می‌شود.'), h('div', { class: 'mut' }, 'در حال بررسی وضعیت…'));
      api('GET', '/api/admin/storage/telegram/status').then(st => {
        const enabled = inp('checkbox', { checked: st.enabled, disabled: !st.environment_enabled });
        const toggle = h('button', { class: 'btn sec', type: 'button', disabled: !st.environment_enabled, onclick: guard(async () => { await api('PUT', '/api/admin/storage/telegram/enabled', { enabled: enabled.checked }); toast(enabled.checked ? 'ذخیره‌سازی تلگرام فعال شد' : 'ذخیره‌سازی تلگرام غیرفعال شد'); }) }, 'ذخیره وضعیت');
        const info = h('div', { class: 'stack' }, h('div', { class: 'sw' }, enabled, h('label', {}, 'فعال بودن ذخیره‌سازی تلگرام')), h('div', {}, `Backend انتخاب‌شده: ${st.backend_selected ? 'telegram' : 'سایر'}`), h('div', {}, `توکن: ${st.token_configured ? 'تنظیم شده' : 'تنظیم نشده'} · گروه: ${st.chat_configured ? 'تنظیم شده' : 'تنظیم نشده'}`));
        const test = h('button', { class: 'btn sec', type: 'button', disabled: !st.enabled, onclick: guard(async () => { const r = await api('POST', '/api/admin/storage/telegram/test'); toast(`اتصال برقرار است · ${r.bot} · ${r.chat_title}`); }) }, 'تست اتصال ربات و گروه');
        const testUpload = h('button', { class: 'btn sec', type: 'button', disabled: !st.enabled, onclick: guard(async () => { await api('POST', '/api/admin/storage/telegram/test-upload'); toast('آپلود آزمایشی موفق بود'); }) }, 'تست آپلود');
        telegram.replaceChildren(h('h3', {}, 'ذخیره‌سازی تلگرام'), h('p', { class: 'mut' }, 'توکن ربات هرگز در پنل نمایش داده نمی‌شود. برای روشن کردن این گزینه باید TELEGRAM_STORAGE_ENABLED=true در محیط سرور باشد.'), info, h('div', { class: 'row' }, toggle, test, testUpload));
      }).catch(e => { telegram.lastChild.textContent = `وضعیت در دسترس نیست: ${e.message}`; });

      const botlink = h('div', { class: 'card stack' }, h('h3', {}, 'اتصال ربات ↔ سایت'), h('p', { class: 'mut' }, 'ربات به سایت و سایت به ربات به‌صورت دوره‌ای درخواست می‌فرستند تا هیچ‌کدام نخوابند. مقدار BOT_LINK_SECRET هرگز نمایش داده نمی‌شود.'), h('div', { class: 'mut' }, 'در حال بررسی وضعیت…'));
      const fmtAge = v => v == null ? 'هنوز ثبت نشده' : (v < 90 ? `${v} ثانیه پیش` : `${Math.round(v / 60)} دقیقه پیش`);
      const loadBotLink = () => api('GET', '/api/admin/bot-link/status').then(st => {
        const dot = ok => (ok ? '🟢 برقرار' : '🔴 قطع/نامشخص');
        const lines = h('div', { class: 'stack' },
          h('div', {}, `کلید مشترک: ${st.secret_configured ? 'تنظیم شده' : 'تنظیم نشده (BOT_LINK_SECRET)'} · آدرس ربات: ${st.bot_url_configured ? 'تنظیم شده' : 'تنظیم نشده (BOT_PUBLIC_URL)'} · فاصله: ${Math.round(st.interval_seconds / 60 * 10) / 10} دقیقه`),
          h('div', {}, `ربات → سایت: ${dot(st.bot_to_site.alive)} · آخرین تماس: ${fmtAge(st.bot_to_site.last_seen_seconds_ago)}${st.bot_to_site.bot_name ? ' · ' + st.bot_to_site.bot_name : ''}`),
          h('div', {}, `سایت → ربات: ${dot(st.site_to_bot.alive)} · آخرین موفقیت: ${fmtAge(st.site_to_bot.last_ok_seconds_ago)}`),
          h('div', {}, `Telegram Bot API: ${st.telegram ? (st.telegram.ok ? '🟢 ' + (st.telegram.username ? '@' + st.telegram.username : 'برقرار') : '🔴 ' + (st.telegram.error || st.telegram.status || 'خطا')) : 'بررسی نشده'}`),
          h('div', { class: 'mut', dir: 'ltr' }, `کلید سایت (اثر انگشت): ${st.fingerprint || '—'} — باید با مقدار لاگ ربات یا دستور /status یکی باشد`),
          ...(st.hints || []).map(x => h('div', {}, (x.level === 'error' ? '🔴 ' : x.level === 'warn' ? '🟠 ' : 'ℹ️ ') + x.text)));
        const run = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { const r = await api('POST', '/api/admin/bot-link/test'); toast(`ربات: ${r.result.bot ? (r.result.bot.ok ? 'OK' : 'ناموفق (' + (r.result.bot.error || r.result.bot.status) + ')') : '—'} · تلگرام: ${r.result.telegram ? (r.result.telegram.ok ? 'OK' : 'ناموفق (' + (r.result.telegram.error || r.result.telegram.status) + ')') : '—'}`); await loadBotLink(); }) }, 'تست همین حالا');
        botlink.replaceChildren(h('h3', {}, 'اتصال ربات ↔ سایت'), lines, h('div', { class: 'row' }, run));
      }).catch(e => { botlink.lastChild.textContent = `وضعیت در دسترس نیست: ${e.message}`; });
      loadBotLink();
      const backupCard = h('div', { class: 'card stack' }, h('h3', {}, 'بک‌آپ خودکار تلگرام'), h('p', { class: 'mut' }, 'به‌طور دوره‌ای یک زیپ کامل از همهٔ داده‌ها در گروه تلگرام ارسال و پین می‌شود. اگر دیتابیس خالی بالا بیاید، پیام پین‌شده پیش از هر کاری با داده‌های فعلی ادغام می‌شود. بک‌آپ شامل اطلاعات کاربران است؛ گروه باید خصوصی باشد.'), h('div', { class: 'mut' }, 'در حال بررسی وضعیت…'));
      const fmtSize = n => n == null ? '—' : (n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB');
      const loadBackup = () => api('GET', '/api/admin/backup/status').then(st => {
        const lb = st.last_backup;
        const rows = [
          h('div', {}, `وضعیت: ${st.healthy ? '🟢 سالم' : (st.configured && st.enabled ? '🟠 در انتظار یا ناموفق' : '🔴 غیرفعال یا پیکربندی ناقص')} · فاصله: ${st.interval_seconds} ثانیه · گروه: …${st.chat_tail || '—'}`),
          h('div', {}, lb ? `آخرین بک‌آپ: ${fmtAge(st.last_ok_seconds_ago)} · ${fmtSize(lb.bytes)} · ${lb.parts} بخش · ${lb.rows} ردیف · ${lb.files} فایل · پین: ${lb.pin_ok ? 'بله' : 'خیر'}` : 'هنوز بک‌آپی ارسال نشده'),
        ];
        if (st.restored) rows.push(h('div', {}, `آخرین ادغام از پین: ${st.restored.at} · ${st.restored.rows_inserted} ردیف افزوده شد`));
        if (st.last_error) rows.push(h('div', {}, `🔴 آخرین خطا: ${st.last_error.code} (${fmtAge(st.last_error_seconds_ago)})`));
        (st.hints || []).forEach(x => rows.push(h('div', {}, (x.level === 'error' ? '🔴 ' : x.level === 'warn' ? '🟠 ' : 'ℹ️ ') + x.text)));
        const runBtn = h('button', { class: 'btn sec', type: 'button', disabled: !st.configured || !st.enabled, onclick: guard(async () => { const r = await api('POST', '/api/admin/backup/run'); toast(r.ok ? (r.skipped ? 'بدون تغییر؛ ارسال نشد' : `بک‌آپ ارسال شد · ${fmtSize(r.bytes)}${r.pinned ? ' · پین شد' : ' · پین نشد'}`) : `ناموفق: ${r.error || r.skipped}`); await loadBackup(); }) }, 'بک‌آپ همین حالا');
        const mergeBtn = h('button', { class: 'btn sec', type: 'button', disabled: !st.configured || !st.enabled, onclick: guard(async () => { if (!window.confirm('پیام پین‌شدهٔ گروه با داده‌های فعلی ادغام شود؟ ردیف‌های موجود بازنویسی نمی‌شوند و فقط موارد گم‌شده اضافه می‌شوند.')) return; const r = await api('POST', '/api/admin/backup/restore'); toast(r.status === 'restored' ? `ادغام شد · ${r.rows_inserted} ردیف افزوده شد` : (r.status === 'no_pinned_backup' ? 'پیام پین‌شدهٔ بک‌آپ پیدا نشد' : r.status)); await loadBackup(); }) }, 'ادغام از پیام پین‌شده');
        backupCard.replaceChildren(h('h3', {}, 'بک‌آپ خودکار تلگرام'), h('div', { class: 'stack' }, ...rows), h('div', { class: 'row' }, runBtn, mergeBtn));
      }).catch(e => { backupCard.lastChild.textContent = `وضعیت در دسترس نیست: ${e.message}`; });
      loadBackup();
      return [general, telegram, botlink, backupCard]; });
  },
};
boot();
