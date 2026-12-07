// StudySpace — پنل مدیریت اتاق (مالک/مدیر): مشخصات، کاور، دعوت‌ها، آمار گروهی، گزارش پیام‌ها، پایان/انتقال/حذف.
// هیچ مجوزی اینجا تصمیم‌گیری نمی‌شود؛ دکمه‌ها فقط بر اساس can{} سرور نمایش داده می‌شوند و سرور دوباره بررسی می‌کند.
import { h, toast, guard, fa, ico, badge, field, confirmBox, openModal, empty } from '/static/common.js';
import { call, VIS, CATS, copyText, ROLE, PERM_LABEL } from '/static/study-space/ss-core.js';
import { fmtMinutes, ago } from '/static/study-space/ss-util.js';

const sec = (title, ...kids) => h('section', { class: 'ss-sec' }, h('h4', {}, title), ...kids);
const chkBox = (label, on) => { const i = h('input', { type: 'checkbox' }); i.checked = !!on; return { i, el: h('label', { class: 'sw' }, i, label) }; };

export function settingsPanel(R) {
  const box = h('div', { class: 'stack' });
  const room = () => R.S.room, can = a => R.canDo(a);
  const paint = () => {
    const r = room(), kids = [];
    if (can('room.edit')) kids.push(editSection(r), coverSection(r));
    if (can('invite.manage')) kids.push(inviteSection());
    if (can('room.edit')) kids.push(statsSection());
    if (can('chat.delete_any')) kids.push(reportSection());
    kids.push(dangerSection(r));
    box.replaceChildren(...kids);
  };

  function editSection(r) {
    const title = h('input', { value: r.title, maxlength: 120 }), desc = h('textarea', { rows: 3, maxlength: 1000 }, r.description || '');
    const cat = h('select', {}, CATS.map(([v, l]) => h('option', { value: v }, l))); cat.value = CATS.some(c => c[0] === r.category) ? r.category : 'general';
    const vis = h('select', {}, Object.entries(VIS).map(([k, v]) => h('option', { value: k }, v[0]))); vis.value = r.visibility;
    const pol = h('select', {}, h('option', { value: 'open' }, 'ورود مستقیم'), h('option', { value: 'request' }, 'نیازمند تأیید')); pol.value = r.join_policy;
    const max = h('input', { type: 'number', min: 2, max: 500, value: r.max_members }), pw = h('input', { type: 'password', autocomplete: 'new-password', maxlength: 64, placeholder: r.has_password ? 'رمز فعلی تنظیم است؛ برای تغییر رمز تازه بنویسید' : 'بدون رمز' });
    const clr = chkBox('حذف رمز ورود', false);
    const F = { chat: chkBox('گفت‌وگو فعال', r.allow_chat), up: chkBox('اعضا بتوانند فایل اشتراک کنند', r.allow_upload), inv: chkBox('اعضا بتوانند دعوت کنند', r.allow_invite), sh: chkBox('اشتراک‌گذاری صفحه‌ی مطالعه', r.allow_share_page), tm: chkBox('تایمر گروهی', r.timer_enabled) };
    const ft = field('نام اتاق', title);
    return sec('مشخصات اتاق', ft, field('توضیحات', desc), h('div', { class: 'grid two' }, field('دسته‌بندی', cat), field('نوع دسترسی', vis, 'تغییر نوع، ورود افراد جدید را بلافاصله تحت تأثیر قرار می‌دهد')),
      h('div', { class: 'grid two' }, field('شیوه‌ی عضویت', pol), field('حداکثر اعضا', max)), field('رمز ورود', pw), r.has_password ? clr.el : null,
      h('fieldset', { class: 'ss-fs' }, h('legend', {}, 'مجوزها'), ...Object.values(F).map(x => x.el)),
      h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
        if (!ft.setError(title.value.trim() ? '' : 'نام اتاق لازم است')) return;
        const b = { title: title.value, description: desc.value, category: cat.value, visibility: vis.value, join_policy: pol.value, max_members: +max.value, allow_chat: F.chat.i.checked,
          allow_upload: F.up.i.checked, allow_invite: F.inv.i.checked, allow_share_page: F.sh.i.checked, timer_enabled: F.tm.i.checked };
        if (clr.i.checked) b.clear_password = true; else if (pw.value) b.password = pw.value;
        await call('PATCH', `/rooms/${R.rid}`, b); toast('ذخیره شد'); await R.reload();
      }) }, 'ذخیره‌ی تغییرات'));
  }

  function coverSection(r) {
    const f = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
    return sec('تصویر کاور', r.cover ? h('img', { class: 'ss-cover-prev', src: r.cover, alt: 'کاور فعلی' }) : h('p', { class: 'mut' }, 'کاوری تنظیم نشده است.'), f,
      h('div', { class: 'row' }, h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => {
        if (!f.files[0]) throw new Error('یک تصویر انتخاب کنید'); const fd = new FormData(); fd.append('file', f.files[0]); await call('PUT', `/rooms/${R.rid}/cover`, fd, true); toast('کاور تغییر کرد'); await R.reload(); }) }, ico('upload'), 'بارگذاری'),
      r.cover ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('DELETE', `/rooms/${R.rid}/cover`); toast('کاور حذف شد'); await R.reload(); }) }, 'حذف کاور') : null));
  }

  function inviteSection() {
    const list = h('div'), uses = h('input', { type: 'number', min: 1, max: 1000, placeholder: 'نامحدود' }), hrs = h('input', { type: 'number', min: 1, max: 8760, placeholder: 'بدون انقضا' });
    const role = h('select', {}, h('option', { value: 'member' }, 'عضو'), h('option', { value: 'moderator' }, 'ناظر'));
    const inviteUrl = tok => location.origin + location.pathname + '#m:study_space/join/' + tok;
    const showNew = r => { const url = inviteUrl(r.token), i = h('input', { readonly: true, dir: 'ltr', value: url });
      const m = openModal('لینک دعوت', h('p', { class: 'mut' }, 'این لینک فقط همین یک بار کامل نمایش داده می‌شود؛ روی سرور فقط نسخه‌ی هش‌شده نگه‌داری می‌شود.'), i,
        h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: () => copyText(url) }, ico('copy'), 'کپی لینک'), h('button', { class: 'btn sec', type: 'button', onclick: () => m.close() }, 'بستن'))); i.select(); };
    const body = () => ({ max_uses: +uses.value || null, expires_hours: +hrs.value || null, role: role.value });
    const refresh = async () => {
      const r = await call('GET', `/rooms/${R.rid}/invites`);
      list.replaceChildren(r.invites.length ? h('ul', { class: 'ss-list' }, r.invites.map(i => h('li', {}, badge(i.usable ? 'فعال' : i.revoked ? 'لغوشده' : 'غیرقابل‌استفاده', i.usable ? 'ok' : 'err'), h('span', {}, ROLE[i.role]),
        h('span', { class: 'mut' }, `${fa(i.uses)}${i.max_uses ? ' از ' + fa(i.max_uses) : ''} بار`), h('span', { class: 'mut' }, i.expires_at ? 'انقضا: ' + ago(i.expires_at) : 'بدون انقضا'), h('span', { class: 'grow' }),
        i.usable ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('DELETE', `/rooms/${R.rid}/invites/${i.id}`); toast('لینک لغو شد'); refresh(); }) }, 'لغو') : null)))
        : h('p', { class: 'mut' }, 'لینک فعالی وجود ندارد.'));
    };
    refresh().catch(e => list.replaceChildren(h('p', { class: 'ferr' }, e.message)));
    return sec('لینک‌های دعوت', h('div', { class: 'grid two' }, field('تعداد دفعات استفاده', uses), field('انقضا (ساعت)', hrs)), field('نقش عضو جدید', role),
      h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { showNew(await call('POST', `/rooms/${R.rid}/invites`, body())); refresh(); }) }, ico('plus'), 'ساخت لینک'),
        h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
          if (await confirmBox('ساخت مجدد لینک', 'همه‌ی لینک‌های فعلی لغو و یک لینک تازه ساخته می‌شود.', 'ادامه', false)) { showNew(await call('POST', `/rooms/${R.rid}/invites/regenerate`, body())); refresh(); } }) }, ico('refresh'), 'لغو همه و ساخت جدید')), h('p'), list);
  }

  function statsSection() {
    const b = h('div'); call('GET', `/rooms/${R.rid}/stats?days=30`).then(s => b.replaceChildren(s.members.length ? h('div', { class: 'scroll' }, h('table', { 'aria-label': 'آمار گروهی' },
      h('thead', {}, h('tr', {}, ['عضو', 'جلسه', 'زمان مطالعه'].map(x => h('th', { scope: 'col' }, x)))), h('tbody', {}, s.members.map(m => h('tr', {}, h('td', {}, m.name), h('td', {}, fa(m.sessions)), h('td', {}, fmtMinutes(m.minutes)))))))
      : h('p', { class: 'mut' }, 'در ۳۰ روز اخیر جلسه‌ای در این اتاق ثبت نشده.'), h('p', { class: 'mut' }, `مجموع: ${fmtMinutes(s.total_minutes)} — فقط مطالعه‌ی داخل همین اتاق.`))).catch(() => {});
    return sec('آمار گروهی (۳۰ روز)', b);
  }

  function reportSection() {
    const b = h('div'), load = () => call('GET', `/rooms/${R.rid}/reports`).then(r => b.replaceChildren(r.reports.length ? h('ul', { class: 'ss-list' }, r.reports.map(x => h('li', {},
      h('span', {}, `پیام #${fa(x.message_id)}: ${x.reason || 'بدون توضیح'}`), h('span', { class: 'grow' }), h('span', { class: 'mut' }, ago(x.created_at)),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('DELETE', `/rooms/${R.rid}/messages/${x.message_id}`).catch(() => {}); await call('POST', `/rooms/${R.rid}/reports/${x.id}/resolve`); R.chat && R.chat.refresh(); load(); }) }, 'حذف پیام'),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${R.rid}/reports/${x.id}/resolve`); load(); }) }, 'نادیده'))))
      : h('p', { class: 'mut' }, 'گزارش بازِ بررسی‌نشده‌ای وجود ندارد.'))).catch(() => {});
    load(); return sec('گزارش پیام‌های نامناسب', b);
  }

  function dangerSection(r) {
    const k = [];
    if (can('room.transfer')) k.push(h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
      const ms = (await call('GET', `/rooms/${R.rid}/members`)).members.filter(m => m.status === 'active' && m.role !== 'owner');
      if (!ms.length) throw new Error('عضو دیگری برای انتقال وجود ندارد');
      const sel = h('select', {}, ms.map(m => h('option', { value: m.user_id }, m.name)));
      const m = openModal('انتقال مالکیت', h('p', { class: 'mut' }, 'پس از انتقال، شما مدیر اتاق می‌شوید و این کار را فقط مالک جدید می‌تواند برگرداند.'), field('مالک جدید', sel),
        h('div', { class: 'row end' }, h('button', { class: 'btn dan', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${R.rid}/transfer`, { user_id: +sel.value }); m.close(); toast('مالکیت منتقل شد'); await R.reload(); }) }, 'انتقال')));
    }) }, 'انتقال مالکیت'));
    if (can('room.close')) k.push(h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => {
      if (await confirmBox('پایان دادن به اتاق', 'جلسه‌ها بسته می‌شود و اعضا دیگر نمی‌توانند وارد شوند. آمار مطالعه حفظ می‌شود.', 'پایان اتاق')) { await call('POST', `/rooms/${R.rid}/close`); toast('اتاق پایان یافت'); R.exit(); } }) }, 'پایان دادن به اتاق'));
    if (can('room.delete')) k.push(h('button', { class: 'btn dan', type: 'button', onclick: () => {
      const i = h('input', { placeholder: r.title }), f = field('برای تأیید، نام اتاق را بنویسید', i);
      const m = openModal('حذف اتاق', h('p', {}, 'گفت‌وگو، دعوت‌ها و فایل‌های اشتراکی این اتاق برای همیشه حذف می‌شود. این کار قابل بازگشت نیست.'), f,
        h('div', { class: 'row end' }, h('button', { class: 'btn dan', type: 'button', onclick: guard(async () => {
          try { await call('POST', `/rooms/${R.rid}/delete`, { confirm_title: i.value }); } catch (e) { f.setError(e.message); throw e; } m.close(); toast('اتاق حذف شد'); R.exit(); }) }, 'حذف دائمی'))); i.focus();
    } }, 'حذف اتاق'));
    return sec('عملیات حساس', k.length ? h('div', { class: 'row' }, k) : h('p', { class: 'mut' }, 'عملیات حساس فقط برای مالک اتاق در دسترس است.'));
  }
  paint();
  return { el: box, paint };
}

// گفت‌وگوی تعیین مجوزهای مدیر (فقط مالک)
export function roleDialog(R, mem) {
  const sel = h('select', {}, ['admin', 'moderator', 'member'].map(k => h('option', { value: k }, ROLE[k]))); sel.value = mem.role;
  const P = {}, pbox = h('fieldset', { class: 'ss-fs' }, h('legend', {}, 'دسترسی‌های مدیر'));
  for (const [k, l] of Object.entries(PERM_LABEL)) { const c = chkBox(l, false); P[k] = c.i; pbox.append(c.el); }
  sel.onchange = () => { pbox.hidden = sel.value !== 'admin'; }; pbox.hidden = sel.value !== 'admin';
  const m = openModal('نقش ' + mem.name, field('نقش', sel), pbox, h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => {
    const perms = {}; for (const k in P) perms[k] = P[k].checked;
    await call('POST', `/rooms/${R.rid}/members/${mem.user_id}/role`, { role: sel.value, perms: sel.value === 'admin' ? perms : {} }); m.close(); toast('نقش تغییر کرد'); R.refreshMembers();
  }) }, 'ذخیره')));
}
