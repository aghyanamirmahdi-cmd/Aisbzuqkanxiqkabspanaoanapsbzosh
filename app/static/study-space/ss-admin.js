// StudySpace — داشبورد مدیریت کل سامانه (فقط ادمین/مالک؛ امنیت واقعی در require_staff سمت سرور است).
import { h, toast, guard, fa, ico, badge, field, bytes, fmt, openModal, confirmBox, empty, errorState, skeleton } from '/static/common.js';
import { call, VIS, ROLE, visBadge, tabs } from '/static/study-space/ss-core.js';
import { subHref, ago, fmtMinutes } from '/static/study-space/ss-util.js';

const TABS = [['overview', 'نمای کلی'], ['rooms', 'اتاق‌ها'], ['users', 'کاربران'], ['reports', 'گزارش تخلفات'], ['files', 'فایل‌های در انتظار'], ['settings', 'تنظیمات'], ['activity', 'گزارش فعالیت'], ['health', 'سلامت سامانه']];
const STATUS = { active: ['فعال', 'ok'], closed: ['پایان‌یافته', ''], disabled: ['غیرفعال', 'err'] };
const tbl = (label, heads, rows) => h('div', { class: 'scroll' }, h('table', { 'aria-label': label }, h('thead', {}, h('tr', {}, heads.map(x => h('th', { scope: 'col' }, x)))), h('tbody', {}, rows)));
const pager = (off, n, total, step, on) => h('div', { class: 'pager' }, h('span', { class: 'mut' }, `${fa(Math.min(total, off + 1))}–${fa(Math.min(total, off + n))} از ${fa(total)}`),
  h('div', { class: 'row' }, h('button', { class: 'btn sec sm', type: 'button', disabled: off <= 0, onclick: () => on(Math.max(0, off - step)) }, 'قبلی'), h('button', { class: 'btn sec sm', type: 'button', disabled: off + n >= total, onclick: () => on(off + step) }, 'بعدی')));

export function adminView(box, me, ctx, tab = 'overview') {
  const body = h('div', { class: 'stack' }), nav = tabs(TABS, tab, k => { location.hash = subHref('admin', k).slice(1); });
  box.replaceChildren(h('div', { class: 'head' }, h('h2', {}, 'مدیریت StudySpace')), nav, body);
  const V = { overview, rooms, users, reports, files, settings, activity, health }[tab] || overview;
  body.replaceChildren(skeleton());
  V(body).catch(e => body.replaceChildren(errorState(e, () => adminView(box, me, ctx, tab))));
}

async function overview(b) {
  const o = await call('GET', '/admin/overview'), k = (l, v, s) => h('div', {}, h('div', { class: 'mut' }, l), h('div', { class: 'stat' }, v), s ? h('div', { class: 'mut' }, s) : null);
  b.replaceChildren(h('div', { class: 'card' }, h('div', { class: 'kv' }, k('اتاق‌های فعال', fa(o.rooms.active), `پایان‌یافته ${fa(o.rooms.closed)} · غیرفعال ${fa(o.rooms.disabled)}`),
    k('عمومی / خصوصی / فهرست‌نشده', `${fa(o.rooms.public)} / ${fa(o.rooms.private)} / ${fa(o.rooms.unlisted)}`), k('اعضای فعال', fa(o.members_active), `آنلاین: ${fa(o.online_now)}`),
    k('فایل‌ها', fa(o.files.active), `${bytes(o.files.total_bytes)} · در انتظار تأیید: ${fa(o.files.pending)}`), k('گزارش‌های باز', fa(o.reports_open)),
    k('مطالعه‌ی امروز', fmtMinutes(o.minutes_today), `۷ روز: ${fmtMinutes(o.minutes_7d)}`))),
  o.test_data && Object.values(o.test_data).some(Boolean) ? h('div', { class: 'card flat' }, badge('داده‌ی آزمایشی باقی‌مانده است', 'warn'), h('span', { class: 'mut' }, ' از تب «سلامت سامانه» پاکسازی کنید.')) : null,
  h('div', { class: 'card' }, h('h3', {}, 'نگهداری'), h('p', { class: 'mut' }, 'اتاق‌های بی‌فعالیت (طبق تنظیمات) خودکار پایان می‌یابند؛ سابقه‌ی مطالعه برای گزارش‌ها حفظ می‌شود.'), h('p'),
    h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { const r = await call('POST', '/admin/retention/run'); toast(`${fa(r.closed)} اتاق بی‌فعالیت بسته شد`); }) }, ico('refresh'), 'اجرای پاک‌سازی نگهداری')));
}

async function rooms(b) {
  const F = { q: '', status: '', visibility: '', offset: 0 }, out = h('div'); let t = 0;
  const q = h('input', { type: 'search', placeholder: 'جست‌وجوی عنوان یا مالک…', 'aria-label': 'جست‌وجو', oninput: e => { clearTimeout(t); t = setTimeout(() => { F.q = e.target.value; F.offset = 0; load(); }, 250); } });
  const sel = (k, opts) => { const s = h('select', { 'aria-label': k }, opts.map(([v, l]) => h('option', { value: v }, l))); s.onchange = () => { F[k] = s.value; F.offset = 0; load(); }; return s; };
  async function load() {
    out.replaceChildren(skeleton());
    try {
      const p = new URLSearchParams({ q: F.q, status: F.status, visibility: F.visibility, limit: '25', offset: F.offset }), r = await call('GET', '/admin/rooms?' + p);
      out.replaceChildren(r.rooms.length ? [tbl('اتاق‌ها', ['اتاق', 'مالک', 'نوع', 'وضعیت', 'اعضا', 'گزارش', 'آخرین فعالیت', ''], r.rooms.map(x => h('tr', {},
        h('td', {}, h('b', {}, x.title), x.is_test ? badge('آزمایشی', 'warn') : null, x.live ? badge('زنده', 'ok') : null), h('td', {}, x.owner.name), h('td', {}, visBadge(x.visibility)), h('td', {}, badge(...(STATUS[x.status] || [x.status, '']))),
        h('td', {}, `${fa(x.online)}/${fa(x.members)}`), h('td', {}, x.reports_open ? badge(fa(x.reports_open), 'err') : '—'), h('td', { class: 'mut' }, ago(x.last_active_at)),
        h('td', {}, h('button', { class: 'btn sec sm', type: 'button', onclick: () => detail(x.id) }, 'مدیریت'))))), pager(F.offset, r.rooms.length, r.total, 25, o => { F.offset = o; load(); })] : empty('inbox', 'اتاقی پیدا نشد'));
    } catch (e) { out.replaceChildren(errorState(e, load)); }
  }
  async function detail(id) {
    const d = await call('GET', `/admin/rooms/${id}`), act = (label, fn, cls = 'btn sec sm') => h('button', { class: cls, type: 'button', onclick: guard(async () => { await fn(); m.close(); load(); }) }, label);
    const vis = h('select', {}, Object.entries(VIS).map(([k, v]) => h('option', { value: k }, v[0]))); vis.value = d.visibility;
    const m = openModal(d.title, h('div', { class: 'stack' }, h('div', { class: 'row' }, visBadge(d.visibility), badge(...(STATUS[d.status] || [d.status, ''])), h('span', { class: 'mut' }, 'مالک: ' + d.owner.name)),
      field('تغییر نوع دسترسی', vis), h('div', { class: 'row' },
        act('اعمال نوع', async () => { await call('PATCH', `/admin/rooms/${id}`, { visibility: vis.value }); toast('نوع دسترسی تغییر کرد'); }),
        d.status === 'disabled' ? act('فعال‌سازی مجدد', async () => { await call('PATCH', `/admin/rooms/${id}`, { status: 'active' }); toast('فعال شد'); }) : act('غیرفعال کردن', async () => { if (await confirmBox('غیرفعال‌سازی', 'اتاق غیرفعال و جلسه‌ها بسته می‌شود.', 'غیرفعال')) { await call('PATCH', `/admin/rooms/${id}`, { status: 'disabled' }); toast('غیرفعال شد'); } }),
        act('بستن جلسه‌ی فعال', async () => { const r = await call('POST', `/admin/rooms/${id}/end-session`); toast(`جلسه‌ی ${fa(r.closed_members)} نفر بسته شد`); }),
        act('حذف اتاق', async () => { const t = prompt(`برای حذف، دقیقاً نام اتاق را بنویسید:\n${d.title}`); if (t === null) throw new Error('انصراف'); await call('POST', `/admin/rooms/${id}/delete`, { confirm_title: t }); toast('اتاق حذف شد'); }, 'btn dan sm')),
      h('h4', {}, `اعضا (${fa(d.members.length)})`), h('ul', { class: 'ss-list' }, d.members.map(x => h('li', {}, h('span', {}, x.name), badge(ROLE[x.role] || x.role), x.status !== 'active' ? badge(x.status, 'err') : null, h('span', { class: 'grow' }), x.online ? badge('آنلاین', 'ok') : null))),
      h('h4', {}, 'رویدادهای اخیر'), d.audit.length ? h('ul', { class: 'ss-list' }, d.audit.map(a => h('li', {}, h('span', {}, a.action.replace('study_space.', '')), h('span', { class: 'grow' }), h('span', { class: 'mut' }, `${a.actor || '—'} · ${ago(a.created_at)}`)))) : h('p', { class: 'mut' }, '—')));
    m.el.classList.add('wide');
  }
  b.replaceChildren(h('div', { class: 'card flat ss-filters' }, h('div', { class: 'search' }, ico('search'), q), h('div', { class: 'ss-frow' },
    sel('status', [['', 'همه‌ی وضعیت‌ها'], ['active', 'فعال'], ['closed', 'پایان‌یافته'], ['disabled', 'غیرفعال']]), sel('visibility', [['', 'همه‌ی انواع'], ['public', 'عمومی'], ['private', 'خصوصی'], ['unlisted', 'فهرست‌نشده']]))), out);
  await load();
}

async function users(b) {
  const F = { q: '', offset: 0 }, out = h('div'); let t = 0;
  const q = h('input', { type: 'search', placeholder: 'جست‌وجوی نام یا ایمیل…', 'aria-label': 'جست‌وجو', oninput: e => { clearTimeout(t); t = setTimeout(() => { F.q = e.target.value; F.offset = 0; load(); }, 250); } });
  async function load() {
    out.replaceChildren(skeleton());
    try {
      const r = await call('GET', `/admin/users?${new URLSearchParams({ q: F.q, limit: '25', offset: F.offset })}`);
      out.replaceChildren(r.users.length ? [tbl('کاربران', ['کاربر', 'اتاق‌ها', 'فایل', 'مطالعه', 'وضعیت', ''], r.users.map(u => h('tr', {}, h('td', {}, h('b', {}, u.name), h('div', { class: 'mut', dir: 'ltr' }, u.email)),
        h('td', {}, `${fa(u.rooms_owned)} / ${fa(u.rooms_joined)}`), h('td', {}, fa(u.files)), h('td', {}, fmtMinutes(u.minutes)), h('td', {}, u.limits.banned ? badge('مسدود', 'err') : !u.limits.can_create || !u.limits.can_upload ? badge('محدود', 'warn') : badge('عادی', 'ok')),
        h('td', {}, h('button', { class: 'btn sec sm', type: 'button', onclick: () => detail(u.id) }, 'بررسی'))))), pager(F.offset, r.users.length, r.total, 25, o => { F.offset = o; load(); })] : empty('users', 'کاربری پیدا نشد'));
    } catch (e) { out.replaceChildren(errorState(e, load)); }
  }
  async function detail(id) {
    const u = await call('GET', `/admin/users/${id}`), L = u.limits, chk = (l, v) => { const i = h('input', { type: 'checkbox' }); i.checked = v; return [i, h('label', { class: 'sw' }, i, l)]; };
    const [c1, e1] = chk('اجازه‌ی ساخت اتاق', L.can_create), [c2, e2] = chk('اجازه‌ی بارگذاری فایل', L.can_upload), [c3, e3] = chk('مسدود از ماژول StudySpace', L.banned);
    const quota = h('input', { type: 'number', min: 0, max: 10240, value: L.upload_quota_mb ?? '', placeholder: 'پیش‌فرض سایت' }), reason = h('input', { maxlength: 300, value: L.reason || '' });
    const m = openModal(u.name, h('div', { class: 'stack' }, h('p', { class: 'mut', dir: 'ltr' }, u.email), e1, e2, e3, field('سهمیه‌ی آپلود (مگابایت)', quota), field('دلیل (ثبت می‌شود)', reason),
      h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await call('PUT', `/admin/users/${id}/limits`, { can_create: c1.checked, can_upload: c2.checked, banned: c3.checked, upload_quota_mb: quota.value === '' ? null : +quota.value, reason: reason.value }); toast('ذخیره شد'); m.close(); load(); }) }, 'ذخیره'),
        h('button', { class: 'btn dan', type: 'button', onclick: guard(async () => { if (await confirmBox('لغو دسترسی', 'کاربر مسدود و از همه‌ی اتاق‌های غیرمالک خارج می‌شود.', 'لغو دسترسی')) { const r = await call('POST', `/admin/users/${id}/revoke`); toast(r.owned_rooms.length ? `انجام شد؛ ${fa(r.owned_rooms.length)} اتاق او دست‌نخورده ماند` : 'دسترسی لغو شد'); m.close(); load(); } }) }, 'لغو کامل دسترسی')),
      h('h4', {}, 'اتاق‌های ساخته‌شده'), u.owned_rooms.length ? h('ul', { class: 'ss-list' }, u.owned_rooms.map(r => h('li', {}, h('span', {}, r.title), visBadge(r.visibility), badge(...(STATUS[r.status] || [r.status, ''])), ))) : h('p', { class: 'mut' }, '—'),
      h('h4', {}, 'فعالیت اخیر'), u.audit.length ? h('ul', { class: 'ss-list' }, u.audit.slice(0, 12).map(a => h('li', {}, h('span', {}, a.action.replace('study_space.', '')), h('span', { class: 'grow' }), h('span', { class: 'mut' }, ago(a.created_at))))) : h('p', { class: 'mut' }, '—')));
    m.el.classList.add('wide');
  }
  b.replaceChildren(h('div', { class: 'card flat ss-filters' }, h('div', { class: 'search' }, ico('search'), q)), out); await load();
}

async function reports(b) {
  let st = 'open'; const out = h('div');
  const seg = h('div', { class: 'seg' }), drawSeg = () => seg.replaceChildren(...[['open', 'باز'], ['resolved', 'بسته‌شده'], ['all', 'همه']].map(([k, l]) => h('button', { type: 'button', 'aria-pressed': st === k, onclick: () => { st = k; drawSeg(); load(); } }, l))); drawSeg();
  async function load() {
    out.replaceChildren(skeleton());
    try {
      const r = await call('GET', `/admin/reports?status=${st}&limit=100`);
      out.replaceChildren(r.reports.length ? h('div', { class: 'stack' }, r.reports.map(x => h('article', { class: 'card flat' }, h('div', { class: 'row' }, h('b', {}, x.room_title), badge(x.status === 'open' ? 'باز' : 'بسته', x.status === 'open' ? 'err' : ''), h('span', { class: 'grow' }), h('span', { class: 'mut' }, ago(x.created_at))),
        h('blockquote', { class: 'ss-q' }, x.message_body || 'پیام حذف شده'), h('p', { class: 'mut' }, `نویسنده: ${x.message_author || '—'} · گزارش‌دهنده: ${x.reporter || '—'} · دلیل: ${x.reason || 'بدون توضیح'}`),
        x.status === 'open' ? h('div', { class: 'row' }, ...[['dismiss', 'نادیده', 'btn sec sm'], ['delete_message', 'حذف پیام', 'btn sm'], ['disable_room', 'غیرفعال‌کردن اتاق', 'btn dan sm']].map(([a, l, c]) =>
          h('button', { class: c, type: 'button', onclick: guard(async () => { if (a === 'disable_room' && !(await confirmBox('غیرفعال‌سازی اتاق', 'اتاق این گزارش غیرفعال شود؟', 'غیرفعال'))) return; await call('POST', `/admin/reports/${x.id}/resolve`, { action: a }); toast('انجام شد'); load(); }) }, l))) : null))) : empty('check', 'گزارشی نیست'));
    } catch (e) { out.replaceChildren(errorState(e, load)); }
  }
  b.replaceChildren(seg, out); await load();
}

async function files(b) {
  const r = await call('GET', '/admin/library/pending');
  b.replaceChildren(h('div', { class: 'card flat' }, h('p', { class: 'mut' }, 'فایل‌های HTML تعاملی تا تأیید شما فعال نمی‌شوند. محتوای آن‌ها فقط در iframe ایزوله و بدون دسترسی به نشست سایت اجرا می‌شود؛ ادمین محتوای فایل خصوصی دیگران را نمی‌خواند.')),
    r.files.length ? tbl('فایل‌های در انتظار', ['نام', 'مالک', 'حجم', 'تاریخ', ''], r.files.map(f => h('tr', {}, h('td', {}, f.name), h('td', {}, f.owner), h('td', {}, bytes(f.size)), h('td', { class: 'mut' }, fmt(f.created_at)),
      h('td', {}, h('div', { class: 'row' }, h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await call('POST', `/admin/library/${f.id}/approve`); toast('تأیید شد'); files(b); }) }, 'تأیید'),
        h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('POST', `/admin/library/${f.id}/reject`); toast('رد شد'); files(b); }) }, 'رد')))))) : empty('check', 'فایلی در انتظار نیست'));
}

const SET = [['public_rooms_enabled', 'اتاق‌های عمومی فعال باشد', 'b'], ['user_can_create_rooms', 'کاربران بتوانند اتاق بسازند', 'b'], ['max_rooms_per_user', 'سقف اتاق فعال هر کاربر', 'n', 0, 100],
  ['max_members_cap', 'سقف اعضای هر اتاق', 'n', 2, 500], ['default_max_members', 'ظرفیت پیش‌فرض اتاق', 'n', 2, 500], ['upload_quota_mb', 'سهمیه‌ی آپلود هر کاربر (مگابایت)', 'n', 0, 10240],
  ['max_file_mb', 'حداکثر حجم هر فایل (مگابایت)', 'n', 1, 200], ['allow_html_upload', 'بارگذاری HTML مجاز باشد (با تأیید ادمین)', 'b'], ['inactive_room_days', 'مدت نگهداری اتاق بی‌فعالیت (روز)', 'n', 1, 365],
  ['chat_enabled', 'گفت‌وگو در سامانه فعال باشد', 'b'], ['chat_rate_per_min', 'سقف پیام در دقیقه (ضداسپم)', 'n', 1, 120], ['chat_max_len', 'حداکثر طول پیام', 'n', 50, 4000],
  ['report_policy', 'سیاست گزارش پیام', 's'], ['peek_enabled', 'قابلیت «نگاه زنده» (با رضایت عضو) فعال باشد', 'b']];
async function settings(b) {
  const cur = await call('GET', '/admin/settings'), I = {};
  const rows = SET.map(([k, l, t, lo, hi]) => {
    if (t === 'b') { const i = I[k] = h('input', { type: 'checkbox' }); i.checked = !!cur[k]; return h('label', { class: 'sw' }, i, l); }
    if (t === 's') { const i = I[k] = h('select', {}, h('option', { value: 'review' }, 'بررسی دستی توسط میزبان/ادمین'), h('option', { value: 'auto_hide' }, 'پنهان‌شدن خودکار پیام گزارش‌شده')); i.value = cur[k]; return field(l, i); }
    return field(l, I[k] = h('input', { type: 'number', min: lo, max: hi, value: cur[k], inputmode: 'numeric' }));
  });
  b.replaceChildren(h('form', { class: 'card ss-form', onsubmit: guard(async e => {
    e.preventDefault(); const patch = {};
    for (const [k, , t] of SET) { const v = t === 'b' ? I[k].checked : t === 'n' ? +I[k].value : I[k].value; if (v !== cur[k]) patch[k] = v; }
    if (!Object.keys(patch).length) return toast('تغییری نیست');
    Object.assign(cur, await call('PATCH', '/admin/settings', patch)); toast('تنظیمات ذخیره شد');
  }) }, h('h3', {}, 'تنظیمات عمومی ماژول'), h('p'), ...rows, h('p', { class: 'mut' }, 'دسترسی مهمان‌ها در این نسخه پشتیبانی نمی‌شود: همه‌ی بخش‌ها نیازمند ورود با حساب سایت‌اند.'), h('button', { class: 'btn', type: 'submit' }, 'ذخیره')));
}

async function activity(b) {
  const r = await call('GET', '/admin/activity?limit=150');
  b.replaceChildren(r.activity.length ? h('div', { class: 'card' }, tbl('گزارش فعالیت', ['زمان', 'عملیات', 'هدف', 'کاربر'], r.activity.map(a => h('tr', {}, h('td', { class: 'mut' }, fmt(a.created_at)), h('td', {}, a.action.replace('study_space.', '')), h('td', { dir: 'ltr' }, a.target || '—'), h('td', {}, a.actor || '—'))))) : empty('activity', 'فعالیتی ثبت نشده'));
}

async function health(b) {
  const info = await call('GET', '/admin/health'), out = h('div'), td = h('div');
  const showTd = t => td.replaceChildren(h('p', { class: 'mut' }, `داده‌ی آزمایشی باقی‌مانده — اتاق: ${fa(t.rooms)} · فایل: ${fa(t.files)} · کاربر: ${fa(t.users)} · لاگ: ${fa(t.logs)} · نتیجه: ${fa(t.results)}`));
  const show = r => out.replaceChildren(h('div', { class: 'row' }, badge(r.ok ? 'همه‌ی آزمون‌ها موفق' : 'برخی آزمون‌ها ناموفق', r.ok ? 'ok' : 'err'), h('span', { class: 'mut' }, `${fa(r.results.filter(x => x.ok).length)} از ${fa(r.results.length)} · ${fa(Math.round(r.duration_ms))} میلی‌ثانیه${r.ran_at ? ' · ' + ago(r.ran_at) : ''}`)),
    h('ul', { class: 'ss-list ss-health' }, r.results.map(x => h('li', {}, badge(x.ok ? 'موفق' : 'ناموفق', x.ok ? 'ok' : 'err'), h('b', {}, x.title), h('span', { class: 'grow mut' }, x.detail || ''), h('span', { class: 'mut' }, `${fa(Math.round(x.ms))}ms`)))));
  if (info.last) show(info.last); else out.replaceChildren(h('p', { class: 'mut' }, 'هنوز آزمونی اجرا نشده است.'));
  showTd(info.test_data);
  b.replaceChildren(h('div', { class: 'card' }, h('h3', {}, 'سلامت سامانه'), h('p', { class: 'mut' }, `${fa(info.checks.length)} آزمون واقعی روی منطق اتاق، دعوت، دسترسی، پیام، تایمر، آپلود، اخراج/مسدودسازی و ارتباط زنده. داده‌های آزمایشی با شناسه‌ی مجزا ساخته و پس از اجرا پاک می‌شوند و به داده‌ی واقعی دست نمی‌زنند.`), h('p'),
    h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async e => { out.replaceChildren(skeleton()); const r = await call('POST', '/admin/health/run', {}); show(r); const o = await call('GET', '/admin/health'); showTd(o.test_data); }) }, ico('activity'), 'اجرای همه‌ی آزمون‌ها'),
      h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { if (await confirmBox('پاکسازی داده‌ی آزمایشی', 'فقط داده‌های آزمایشی حذف می‌شوند؛ داده‌ی واقعی دست‌نخورده می‌ماند.', 'پاکسازی', false)) { const r = await call('POST', '/admin/health/cleanup'); toast('پاکسازی شد'); showTd({ rooms: 0, files: 0, users: 0, logs: 0, results: 0 }); void r; } }) }, ico('trash'), 'پاکسازی داده‌ی آزمایشی')), h('p'), td), h('div', { class: 'card' }, out));
}
