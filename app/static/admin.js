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
          h('div', {}, `Telegram Bot API: ${st.telegram ? (st.telegram.ok ? '🟢 ' + (st.telegram.username ? '@' + st.telegram.username : 'برقرار') : '🔴 ' + (st.telegram.error || st.telegram.status || 'خطا')) : 'بررسی نشده'}`));
        const run = h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { const r = await api('POST', '/api/admin/bot-link/test'); toast(`ربات: ${r.result.bot ? (r.result.bot.ok ? 'OK' : 'ناموفق') : '—'} · تلگرام: ${r.result.telegram ? (r.result.telegram.ok ? 'OK' : 'ناموفق') : '—'}`); await loadBotLink(); }) }, 'تست همین حالا');
        botlink.replaceChildren(h('h3', {}, 'اتصال ربات ↔ سایت'), lines, h('div', { class: 'row' }, run));
      }).catch(e => { botlink.lastChild.textContent = `وضعیت در دسترس نیست: ${e.message}`; });
      loadBotLink();
      return [general, telegram, botlink]; });
  },
};
boot();
