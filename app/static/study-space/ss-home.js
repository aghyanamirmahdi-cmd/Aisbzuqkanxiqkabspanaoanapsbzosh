// StudySpace — صفحه‌ی اصلی، فهرست/جست‌وجوی اتاق‌ها، ساخت اتاق، ورود با رمز و لینک دعوت.
import { h, toast, guard, fa, ico, badge, field, openModal, empty, errorState, load, skeleton } from '/static/common.js';
import { call, VIS, CATS, catLabel, roomCard, visBadge, avatar, meter } from '/static/study-space/ss-core.js';
import { roomQuery, subHref, fmtMinutes, ago } from '/static/study-space/ss-util.js';

export const go = (...p) => { location.hash = subHref(...p).slice(1); };

// ───── ورود به اتاق (عمومی/رمزدار/درخواستی) ─────
export async function enterRoom(r) {
  if (r.my_role) return go('room', r.id);
  const join = async pw => {
    const res = await call('POST', `/rooms/${r.id}/join`, pw ? { password: pw } : {});
    if (res.status === 'active') { toast('به اتاق پیوستید'); go('room', r.id); }
    else toast('درخواست عضویت برای میزبان ارسال شد؛ پس از تأیید وارد می‌شوید');
    return res;
  };
  if (!r.has_password) return join();
  const pw = h('input', { type: 'password', autocomplete: 'off', maxlength: 64 }), f = field('رمز اتاق', pw);
  const m = openModal('اتاق رمزدار', h('p', { class: 'mut' }, `«${r.title}» با رمز محافظت شده است.`), f,
    h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
      if (!f.setError(pw.value ? '' : 'رمز را وارد کنید')) return;
      try { await join(pw.value); m.close(); } catch (e) { f.setError(e.message); throw e; }
    }) }, 'ورود')));
  pw.focus();
}

// ───── ساخت اتاق ─────
export async function openCreate(me) {
  const cfg = me.settings;
  const title = h('input', { maxlength: 120 }), desc = h('textarea', { rows: 3, maxlength: 1000 });
  const cat = h('select', {}, CATS.map(([v, l]) => h('option', { value: v }, l)));
  const vis = h('select', {}, Object.entries(VIS).filter(([k]) => k !== 'public' || cfg.public_rooms_enabled).map(([k, v]) => h('option', { value: k }, v[0])));
  vis.value = 'private';
  const pol = h('select', {}, h('option', { value: 'open' }, 'ورود مستقیم'), h('option', { value: 'request' }, 'نیازمند تأیید میزبان'));
  const max = h('input', { type: 'number', min: 2, max: cfg.max_members_cap, value: cfg.default_max_members, inputmode: 'numeric' });
  const pw = h('input', { type: 'password', autocomplete: 'new-password', maxlength: 64 });
  const cover = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  const book = h('select', {}, h('option', { value: '' }, 'بدون کتاب (بعداً انتخاب می‌کنم)'));
  const chk = (label, on) => { const i = h('input', { type: 'checkbox' }); i.checked = on; return [i, h('label', { class: 'sw' }, i, label)]; };
  const [chat, chatL] = chk('گفت‌وگوی اتاق فعال باشد', true), [upl, uplL] = chk('اعضا بتوانند کتاب بارگذاری/اشتراک کنند', false);
  const [inv, invL] = chk('اعضا بتوانند عضو جدید دعوت کنند', false), [shr, shrL] = chk('اشتراک‌گذاری صفحه‌ی مطالعه مجاز باشد', true), [tm, tmL] = chk('تایمر گروهی فعال باشد', true);
  const fT = field('نام اتاق', title), fV = field('نوع دسترسی', vis, 'عمومی: در فهرست دیده می‌شود · خصوصی: فقط با دعوت/تأیید · فهرست‌نشده: فقط با لینک اختصاصی');
  const fP = field('رمز ورود (اختیاری)', pw, 'حداقل ۴ نویسه؛ اعضای دعوت‌شده هم باید رمز را بدانند'), fM = field('حداکثر اعضا', max);
  call('GET', '/library/files?scope=all&limit=100').then(r => r.files.filter(f => f.status === 'active' && (f.mine || f.access === 'public'))
    .forEach(f => book.append(h('option', { value: f.id }, `${f.name} (${f.kind === 'pdf' ? 'PDF' : 'HTML'})`)))).catch(() => {});
  const m = openModal('ساخت اتاق مطالعه', h('div', { class: 'ss-form' }, fT, field('توضیحات', desc), h('div', { class: 'grid two' }, field('دسته‌بندی', cat), fV),
    h('div', { class: 'grid two' }, field('شیوه‌ی عضویت (اتاق عمومی)', pol), fM), fP, field('کتاب اولیه', book), field('تصویر کاور (PNG/JPEG/WebP، حداکثر ۱ مگابایت)', cover),
    h('fieldset', { class: 'ss-fs' }, h('legend', {}, 'مجوزهای اعضا'), chatL, uplL, invL, shrL, tmL),
    h('div', { class: 'row end' }, h('button', { class: 'btn sec', type: 'button', onclick: () => m.close() }, 'انصراف'),
      h('button', { class: 'btn', type: 'button' }, 'ساخت اتاق'))));
  const okBtn = m.el.querySelector('.row.end .btn:last-child');
  okBtn.onclick = guard(async () => {
    const ok = [fT.setError(title.value.trim() ? '' : 'نام اتاق را وارد کنید'), fP.setError(!pw.value || pw.value.length >= 4 ? '' : 'رمز حداقل ۴ نویسه باشد')];
    if (ok.includes(false)) return;
    const body = { title: title.value.trim(), description: desc.value, category: cat.value, visibility: vis.value, join_policy: pol.value, max_members: +max.value || null,
      allow_chat: chat.checked, allow_upload: upl.checked, allow_invite: inv.checked, allow_share_page: shr.checked, timer_enabled: tm.checked };
    if (pw.value) body.password = pw.value;
    const { id } = await call('POST', '/rooms', body);
    const warn = [];
    if (cover.files[0]) { const fd = new FormData(); fd.append('file', cover.files[0]); await call('PUT', `/rooms/${id}/cover`, fd, true).catch(e => warn.push('کاور: ' + e.message)); }
    if (book.value) await call('PUT', `/rooms/${id}/book`, { file_id: +book.value }).catch(e => warn.push('کتاب: ' + e.message));
    m.close(); toast(warn.length ? 'اتاق ساخته شد، اما ' + warn.join('؛ ') : 'اتاق ساخته شد', !!warn.length); go('room', id);
  });
  title.focus();
}

// ───── پیوستن با لینک/توکن دعوت ─────
export function openJoinByLink() {
  const i = h('input', { dir: 'ltr', placeholder: 'لینک یا کد دعوت را بچسبانید' }), f = field('لینک دعوت', i);
  const m = openModal('پیوستن با لینک دعوت', f, h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: () => {
    const t = i.value.trim().split(/[/#\s]+/).filter(Boolean).pop() || '';
    if (!f.setError(/^[\w-]{16,128}$/.test(t) ? '' : 'لینک یا کد دعوت معتبر نیست')) return;
    m.close(); go('join', t);
  } }, 'ادامه')));
  i.focus();
}

export async function joinView(box, token) {
  box.replaceChildren(skeleton());
  let info;
  try { info = await call('POST', '/invites/peek', { token }); }
  catch (e) { box.replaceChildren(empty('lock', 'لینک دعوت معتبر نیست', 'این لینک منقضی، لغو یا پر شده است. از میزبان لینک تازه بخواهید.', h('a', { class: 'btn sec', href: subHref() }, 'بازگشت'))); return; }
  const pw = h('input', { type: 'password', autocomplete: 'off', maxlength: 64 }), f = field('رمز اتاق', pw);
  box.replaceChildren(h('div', { class: 'card ss-join' }, h('span', { class: 'ss-eyebrow' }, 'دعوت به اتاق مطالعه'), h('h2', {}, info.title),
    info.description ? h('p', { class: 'mut' }, info.description) : null, h('p', { class: 'mut' }, `${fa(info.members)} عضو از ظرفیت ${fa(info.max_members)}`),
    info.has_password ? f : null, h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
      try { const r = await call('POST', '/invites/join', { token, password: info.has_password ? pw.value : undefined }); toast('به اتاق پیوستید'); go('room', r.room_id); }
      catch (e) { if (info.has_password) f.setError(e.message); throw e; }
    }) }, 'ورود به اتاق'), h('a', { class: 'btn sec', href: subHref() }, 'انصراف'))));
}

// ───── فهرست اتاق‌ها با فیلتر ─────
export function roomsView(box, me, init = {}) {
  const F = { q: '', category: '', visibility: '', has_space: false, live: false, min_members: 0, sort: 'recent', mine: false, saved: false, ...init };
  const grid = h('div', { class: 'grid ss-grid' }), more = h('button', { class: 'btn sec', type: 'button' }, 'نمایش بیشتر'), info = h('span', { class: 'mut', 'aria-live': 'polite' });
  let off = 0, timer = 0, seq = 0, savedIds = new Set();
  const PAGE = 24;
  async function fetchPage(reset) {
    if (reset) { off = 0; grid.replaceChildren(skeleton('grid')); }
    const my = ++seq;
    try {
      const r = await call('GET', '/rooms?' + roomQuery({ ...F, offset: off, limit: PAGE }));
      if (my !== seq) return;
      if (reset) grid.replaceChildren();
      for (const x of r.rooms) grid.append(roomCard(x, { onOpen: guard(() => enterRoom(x)), saved: savedIds.has(x.id), onSave: toggleSave }));
      off += r.rooms.length; more.hidden = r.rooms.length < PAGE;
      if (!grid.children.length) grid.append(empty('search', 'اتاقی پیدا نشد', 'فیلترها را تغییر دهید یا اتاق تازه‌ای بسازید.'));
      info.textContent = r.total != null ? `${fa(r.total)} اتاق` : '';
    } catch (e) { if (my === seq) grid.replaceChildren(errorState(e, () => fetchPage(true))); }
  }
  async function toggleSave(r) {
    const on = !savedIds.has(r.id);
    await call(on ? 'POST' : 'DELETE', `/rooms/${r.id}/save`); on ? savedIds.add(r.id) : savedIds.delete(r.id);
    toast(on ? 'در ذخیره‌شده‌ها قرار گرفت' : 'از ذخیره‌شده‌ها حذف شد'); fetchPage(true);
  }
  const reload = () => { clearTimeout(timer); timer = setTimeout(() => fetchPage(true), 250); };
  const sel = (opts, key) => { const s = h('select', { 'aria-label': key }, opts.map(([v, l]) => h('option', { value: v }, l))); s.value = F[key]; s.onchange = () => { F[key] = s.value; reload(); }; return s; };
  const chk = (label, key) => { const i = h('input', { type: 'checkbox' }); i.checked = !!F[key]; i.onchange = () => { F[key] = i.checked; reload(); }; return h('label', { class: 'sw ss-fchk' }, i, label); };
  const q = h('input', { type: 'search', placeholder: 'جست‌وجو با عنوان اتاق یا نام میزبان…', 'aria-label': 'جست‌وجوی اتاق', value: F.q, oninput: e => { F.q = e.target.value; reload(); } });
  const scope = h('div', { class: 'seg', role: 'group', 'aria-label': 'محدوده' });
  const drawScope = () => scope.replaceChildren(...[['all', 'همه'], ['mine', 'اتاق‌های من'], ['saved', 'ذخیره‌شده']].map(([k, l]) => h('button', { type: 'button',
    'aria-pressed': (k === 'mine' && F.mine) || (k === 'saved' && F.saved) || (k === 'all' && !F.mine && !F.saved), onclick: () => { F.mine = k === 'mine'; F.saved = k === 'saved'; drawScope(); reload(); } }, l)));
  drawScope();
  more.hidden = true; more.onclick = guard(() => fetchPage(false));
  box.replaceChildren(h('div', { class: 'head' }, h('h2', {}, 'اتاق‌های مطالعه'), h('div', { class: 'row' }, info, me.can_create ? h('button', { class: 'btn', type: 'button', onclick: () => openCreate(me) }, ico('plus'), 'ساخت اتاق') : null)),
    h('div', { class: 'card flat ss-filters' }, h('div', { class: 'search' }, ico('search'), q), scope,
      h('div', { class: 'ss-frow' }, sel([['', 'همه‌ی دسته‌ها'], ...CATS], 'category'), sel([['', 'همه‌ی انواع'], ['public', 'عمومی'], ['private', 'خصوصی (من عضو هستم)'], ['unlisted', 'فهرست‌نشده (من عضو هستم)']], 'visibility'),
        sel([['recent', 'تازه‌ترین فعالیت'], ['members', 'بیشترین عضو'], ['new', 'جدیدترین']], 'sort'), sel([['0', 'هر تعداد عضو'], ['2', 'حداقل ۲ عضو'], ['5', 'حداقل ۵ عضو']], 'min_members'),
        chk('دارای ظرفیت خالی', 'has_space'), chk('فقط اتاق‌های فعال', 'live'))),
    grid, h('div', { class: 'row' }, more));
  // ناهماهنگی مقدار select عددی
  box.querySelector('select[aria-label=min_members]').onchange = e => { F.min_members = +e.target.value; reload(); };
  call('GET', '/rooms?saved=true&limit=50').then(r => { savedIds = new Set(r.rooms.map(x => x.id)); fetchPage(true); }).catch(() => fetchPage(true));
}

// ───── صفحه‌ی اصلی ─────
export async function homeView(box, me) {
  const sections = h('div', { class: 'stack' });
  const sec = (title, link, body) => h('section', { class: 'stack' }, h('div', { class: 'head ss-sh' }, h('h3', {}, title), link ? h('a', { href: link[1], class: 'btn ghost sm' }, link[0]) : null), body);
  const strip = (rooms, empt) => rooms.length ? h('div', { class: 'grid ss-grid' }, rooms.map(r => roomCard(r, { onOpen: guard(() => enterRoom(r)) }))) : empty('inbox', empt);
  box.replaceChildren(h('div', { class: 'card ss-hero' }, h('div', { class: 'stack' }, h('span', { class: 'ss-eyebrow' }, 'StudySpace | فضای مطالعه'),
    h('h2', {}, 'مطالعه‌ی متمرکز، تنها یا کنار هم'), h('p', { class: 'mut' }, 'اتاق مطالعه بسازید یا به یکی بپیوندید؛ کتاب را مستقل بخوانید، با تایمر تمرکز هم‌زمان شوید و پیشرفتتان را ببینید. هیچ‌کس بدون رضایت شما صفحه‌ی مطالعه‌تان را نمی‌بیند.'),
    h('div', { class: 'row' }, me.can_create ? h('button', { class: 'btn', type: 'button', onclick: () => openCreate(me) }, ico('plus'), 'ساخت اتاق جدید') : null,
      h('a', { class: 'btn sec', href: subHref('rooms') }, ico('search'), 'جست‌وجوی اتاق‌ها'), h('button', { class: 'btn sec', type: 'button', onclick: openJoinByLink }, ico('link'), 'پیوستن با لینک دعوت')))),
  sections);
  sections.replaceChildren(skeleton('grid'));
  try {
    const [live, mine, saved, st] = await Promise.all([call('GET', '/rooms?live=true&limit=6'), call('GET', '/rooms?mine=true&limit=6'), call('GET', '/rooms?saved=true&limit=6'), call('GET', '/study/stats?days=7')]);
    const hist = st.history.slice(0, 5);
    sections.replaceChildren(
      sec('اتاق‌های در حال برگزاری', ['همه', subHref('rooms')], strip(live.rooms, 'اکنون اتاق فعالی نیست؛ اولین نفر باشید!')),
      sec('اتاق‌های اخیر من', ['اتاق‌های من', subHref('rooms')], strip(mine.rooms, 'هنوز عضو اتاقی نیستید.')),
      saved.rooms.length ? sec('اتاق‌های ذخیره‌شده', null, strip(saved.rooms)) : null,
      sec('جلسات مطالعه‌ی من', ['داشبورد', subHref('dashboard')], h('div', { class: 'card' },
        h('div', { class: 'kv' }, h('div', {}, h('div', { class: 'mut' }, 'مطالعه‌ی ۷ روز اخیر'), h('div', { class: 'stat' }, fmtMinutes(st.minutes))), h('div', {}, h('div', { class: 'mut' }, 'جلسه‌ها'), h('div', { class: 'stat' }, fa(st.sessions))),
          h('div', {}, h('div', { class: 'mut' }, 'روزهای فعال'), h('div', { class: 'stat' }, fa(st.active_days)))),
        h('p'), hist.length ? h('ul', { class: 'ss-list' }, hist.map(x => h('li', {}, h('span', {}, x.source === 'personal' ? 'تایمر شخصی' : 'اتاق مطالعه'), h('span', { class: 'grow' }), h('b', {}, fmtMinutes(x.minutes)), h('span', { class: 'mut' }, ago(x.ended_at)))))
          : h('p', { class: 'mut' }, 'هنوز جلسه‌ای ثبت نشده است.'))));
  } catch (e) { sections.replaceChildren(errorState(e, () => homeView(box, me))); }
}
