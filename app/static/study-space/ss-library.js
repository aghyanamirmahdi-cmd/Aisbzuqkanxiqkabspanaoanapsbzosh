// StudySpace — کتابخانه‌ی شخصی/مشترک: بارگذاری، دسته‌بندی، سطح دسترسی، اشتراک با اتاق، مطالعه‌ی آزمایشی.
import { h, api, toast, guard, fa, ico, badge, field, bytes, fmt, openModal, confirmBox, empty, errorState, skeleton } from '/static/common.js';
import { call, CATS, catLabel, catChip, meter } from '/static/study-space/ss-core.js';
import { createViewer, createHtmlViewer } from '/static/study-space/ss-viewer.js';

const ACC = { private: ['خصوصی (فقط من)', ''], room: ['اعضای اتاق‌های مجاز', 'pri'], public: ['عمومی (کاربران سایت)', 'ok'] };
const STAT = { pending: ['در انتظار تأیید ادمین', 'warn'], rejected: ['ردشده', 'err'] };

// خواندن یک فایل در پنجره‌ی مطالعه (برای مالک/اعضای مجاز؛ همان لینک امضاشده‌ی کوتاه‌عمر)
export function openReader(f) {
  const host = h('div', { class: 'ss-reader' });
  const m = openModal(f.name, host); m.el.classList.add('wide');
  const v = (f.kind === 'html' ? createHtmlViewer : createViewer)(host, { rtl: true });
  v.open(f.id).catch(() => {});
  m.el.addEventListener('close', () => v.destroy());
  return v;
}

export async function libraryView(box, me) {
  const st = { scope: 'all', q: '', category: '' };
  const list = h('div'), meterBox = h('div');
  let rooms = [];
  const refresh = async () => {
    list.replaceChildren(skeleton());
    try {
      const qs = new URLSearchParams({ scope: st.scope, limit: '100' }); if (st.q) qs.set('q', st.q); if (st.category) qs.set('category', st.category);
      const r = await call('GET', '/library/files?' + qs);
      const pct = r.quota ? r.used / r.quota * 100 : 0;
      meterBox.replaceChildren(h('p', { class: 'mut' }, `فضای مصرفی: ${bytes(r.used)} از ${bytes(r.quota)}`), meter(pct, pct > 90));
      list.replaceChildren(r.files.length ? h('div', { class: 'ss-files' }, r.files.map(row)) : empty('file', 'فایلی پیدا نشد', 'فایل PDF بارگذاری کنید یا فیلترها را تغییر دهید.'));
    } catch (e) { list.replaceChildren(errorState(e, refresh)); }
  };
  const row = f => h('article', { class: 'card flat ss-file' },
    h('div', { class: 'ss-file-i' }, ico(f.kind === 'pdf' ? 'file' : 'tool')),
    h('div', { class: 'grow ss-file-b' }, h('h3', {}, f.name),
      h('div', { class: 'row' }, badge(f.kind === 'pdf' ? 'PDF' : 'HTML'), catChip(f.category), badge(ACC[f.access][0], ACC[f.access][1]), STAT[f.status] ? badge(STAT[f.status][0], STAT[f.status][1]) : null,
        h('span', { class: 'mut' }, bytes(f.size)), h('span', { class: 'mut' }, f.mine ? 'مالک: شما' : 'مالک: ' + f.owner), h('span', { class: 'mut' }, fmt(f.created_at)))),
    h('div', { class: 'row' },
      f.status === 'active' || f.mine ? h('button', { class: 'btn sec sm', type: 'button', onclick: () => openReader(f) }, ico('eye'), 'مطالعه') : null,
      f.mine && f.status === 'active' ? h('button', { class: 'btn sec sm', type: 'button', onclick: () => shareDlg(f) }, ico('send'), 'اشتراک با اتاق') : null,
      f.mine ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'ویرایش ' + f.name, onclick: () => editDlg(f) }, ico('edit')) : null,
      f.mine || f.allow_download ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'دانلود', hidden: !(f.mine || f.allow_download), onclick: guard(async () => {
        const u = await call('POST', `/library/files/${f.id}/url`); const a = h('a', { href: u.url + '?dl=true' }); document.body.append(a); a.click(); a.remove(); }) }, ico('dl')) : null,
      f.mine ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف ' + f.name, onclick: guard(async () => {
        if (await confirmBox('حذف فایل', `فایل «${f.name}» برای همیشه حذف و از همه‌ی اتاق‌ها جدا می‌شود.`, 'حذف')) { await call('DELETE', `/library/files/${f.id}`); toast('حذف شد'); refresh(); } }) }, ico('trash')) : null));

  function editDlg(f) {
    const name = h('input', { value: f.name, maxlength: 255 }), cat = h('select', {}, CATS.map(([v, l]) => h('option', { value: v }, l))), acc = h('select', {}, Object.entries(ACC).map(([k, v]) => h('option', { value: k }, v[0])));
    cat.value = CATS.some(c => c[0] === f.category) ? f.category : 'general'; acc.value = f.access;
    const dl = h('input', { type: 'checkbox' }); dl.checked = f.allow_download;
    const m = openModal('ویرایش فایل', field('نام', name), field('دسته‌بندی', cat), field('سطح دسترسی', acc, 'خصوصی‌کردن، فایل را فوراً از اتاق‌ها جدا می‌کند'),
      h('label', { class: 'sw' }, dl, 'دیگران اجازه‌ی دانلود داشته باشند'),
      h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
        await call('PATCH', `/library/files/${f.id}`, { name: name.value, category: cat.value, access: acc.value, allow_download: dl.checked }); m.close(); toast('ذخیره شد'); refresh(); }) }, 'ذخیره')));
  }
  async function shareDlg(f) {
    const mine = rooms.length ? rooms : (rooms = (await call('GET', '/rooms?mine=true&limit=50')).rooms);
    if (!mine.length) return toast('ابتدا عضو یک اتاق شوید', true);
    const sel = h('select', {}, mine.map(r => h('option', { value: r.id }, r.title)));
    const m = openModal('اشتراک‌گذاری با اتاق', h('p', { class: 'mut' }, 'سطح دسترسی فایل به «اعضای اتاق» تغییر می‌کند. فقط اتاق‌هایی که اجازه‌ی اشتراک می‌دهند پذیرفته می‌شوند.'), field('اتاق', sel),
      h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${sel.value}/files`, { file_id: f.id }); m.close(); toast('با اتاق به اشتراک گذاشته شد'); refresh(); }) }, 'اشتراک')));
  }

  // فرم بارگذاری
  const file = h('input', { type: 'file', accept: me.settings.allow_html_upload ? '.pdf,.html,.htm' : '.pdf' });
  const cat = h('select', {}, CATS.map(([v, l]) => h('option', { value: v }, l))), acc = h('select', {}, Object.entries(ACC).map(([k, v]) => h('option', { value: k }, v[0])));
  const ff = field('فایل', file, `حداکثر ${fa(me.settings.max_file_mb)} مگابایت · ${me.settings.allow_html_upload ? 'PDF و HTML (HTML پس از تأیید ادمین فعال می‌شود)' : 'فقط PDF'}`);
  const up = me.can_upload ? h('form', { class: 'card', novalidate: true, onsubmit: guard(async e => {
    e.preventDefault(); if (!ff.setError(file.files[0] ? '' : 'یک فایل انتخاب کنید')) return;
    const fd = new FormData(); fd.append('file', file.files[0]); fd.append('category', cat.value); fd.append('access', acc.value);
    const r = await call('POST', '/library/files', fd, true); file.value = ''; toast(r.status === 'pending' ? 'بارگذاری شد؛ منتظر تأیید ادمین است' : 'بارگذاری شد'); refresh();
  }) }, h('h3', {}, 'بارگذاری فایل'), h('p'), h('div', { class: 'grid two' }, ff, field('دسته‌بندی', cat)), field('سطح دسترسی', acc),
  h('button', { class: 'btn', type: 'submit' }, ico('upload'), 'بارگذاری')) : h('div', { class: 'card flat' }, badge('بارگذاری برای شما محدود شده است', 'warn'));

  const q = h('input', { type: 'search', placeholder: 'جست‌وجو در کتابخانه…', 'aria-label': 'جست‌وجو در کتابخانه' });
  let t = 0; q.oninput = () => { clearTimeout(t); t = setTimeout(() => { st.q = q.value.trim(); refresh(); }, 250); };
  const scope = h('div', { class: 'seg' }), drawS = () => scope.replaceChildren(...[['all', 'همه'], ['mine', 'فایل‌های من'], ['rooms', 'اتاق‌های من'], ['public', 'عمومی']].map(([k, l]) =>
    h('button', { type: 'button', 'aria-pressed': st.scope === k, onclick: () => { st.scope = k; drawS(); refresh(); } }, l)));
  drawS();
  const cf = h('select', { 'aria-label': 'دسته‌بندی' }, h('option', { value: '' }, 'همه‌ی دسته‌ها'), CATS.map(([v, l]) => h('option', { value: v }, l))); cf.onchange = () => { st.category = cf.value; refresh(); };
  box.replaceChildren(h('div', { class: 'head' }, h('h2', {}, 'کتابخانه')), h('div', { class: 'grid two' }, up, h('div', { class: 'card' }, h('h3', {}, 'سهمیه‌ی من'), h('p'), meterBox)),
    h('div', { class: 'card flat ss-filters' }, h('div', { class: 'search' }, ico('search'), q), scope, cf), list);
  refresh();
}

// تاریخچه‌ی بارگذاری و حذف خود کاربر (از گزارش فعالیت‌های حساب)
export async function fileHistory() {
  const rows = (await api('GET', '/api/me/activity')).filter(r => /^study_space\.file\./.test(r.action)).slice(0, 15);
  return rows.length ? h('ul', { class: 'ss-list' }, rows.map(r => h('li', {}, h('span', {}, ({ 'study_space.file.upload': 'بارگذاری', 'study_space.file.delete': 'حذف', 'study_space.file.share': 'اشتراک', 'study_space.file.access': 'تغییر دسترسی' })[r.action] || r.action),
    h('span', { class: 'grow' }), h('span', { class: 'mut' }, fmt(r.created_at))))) : h('p', { class: 'mut' }, 'سابقه‌ای ثبت نشده است.');
}
