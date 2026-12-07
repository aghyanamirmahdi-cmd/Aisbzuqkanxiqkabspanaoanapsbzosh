// StudySpace — داشبورد شخصی: آمار مطالعه، تایمر تمرکز شخصی (روی ساعت سرور)، تاریخچه‌ی جلسه‌ها.
import { h, toast, fa, ico, badge, fmt, empty, errorState, skeleton } from '/static/common.js';
import { call, timerWidget, syncClock, L } from '/static/study-space/ss-core.js';
import { fmtMinutes, dailySeries, ago, faNum } from '/static/study-space/ss-util.js';
import { fileHistory } from '/static/study-space/ss-library.js';

export async function dashboardView(box, me, ctx) {
  let days = 30, stop = false;
  ctx.onLeave(() => { stop = true; });
  const body = h('div', { class: 'stack' }), tmBox = h('div', { class: 'card' });
  // ───── تایمر شخصی ─────
  const w = timerWidget({ title: 'تایمر شخصی', canControl: true, send: b => call('POST', '/study/timer', b) });
  tmBox.append(h('h3', {}, ico('timer'), ' تایمر تمرکز من'), h('p', { class: 'mut' }, 'تمرکزهای کامل‌شده به‌صورت خودکار در آمار شما ثبت می‌شود؛ زمان را سرور حساب می‌کند، نه مرورگر.'), w.el);
  const pull = async () => { try { w.apply((await call('GET', '/study/timer')).timer); } catch (_) { /* ignore */ } };
  pull(); const iv = setInterval(() => { if (stop) return clearInterval(iv); if (w.expired()) pull(); else w.tick(); }, 1000);
  const iv2 = setInterval(() => { if (stop) return clearInterval(iv2); if (!document.hidden) pull(); }, 30000);
  ctx.onLeave(() => { clearInterval(iv); clearInterval(iv2); });

  async function paint() {
    body.replaceChildren(skeleton());
    try {
      const s = await call('GET', '/study/stats?days=' + days), ser = dailySeries(s.daily, Math.min(days, 14));
      const kpi = (l, v, sub) => h('div', {}, h('div', { class: 'mut' }, l), h('div', { class: 'stat' }, v), sub ? h('div', { class: 'mut' }, sub) : null);
      const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'بازه' }, [[7, '۷ روز'], [30, '۳۰ روز'], [90, '۹۰ روز']].map(([d, l]) =>
        h('button', { type: 'button', 'aria-pressed': days === d, onclick: () => { days = d; paint(); } }, l)));
      const bars = h('div', { class: 'ss-bars', role: 'img', 'aria-label': 'نمودار مطالعه‌ی روزانه' }, ser.map(x => {
        const i = h('i', { title: `${new Date(x.date).toLocaleDateString('fa-IR')}: ${fmtMinutes(x.minutes)}` }); i.style.height = x.pct + '%';
        return h('div', { class: 'ss-bar' }, i, h('span', { class: 'mut' }, new Date(x.date).toLocaleDateString('fa-IR', { day: 'numeric' }))); }));
      body.replaceChildren(
        h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', {}, 'آمار مطالعه'), h('span', { class: 'grow' }), seg), h('p'),
          h('div', { class: 'kv' }, kpi('مجموع زمان مطالعه', fmtMinutes(s.minutes), `کل دوران: ${fmtMinutes(s.all_time.minutes)}`), kpi('تعداد جلسات', fa(s.sessions), `کل: ${fa(s.all_time.sessions)}`),
            kpi('میانگین هر جلسه', fmtMinutes(s.avg_minutes)), kpi('روزهای فعالیت', fa(s.active_days)), kpi('اتاق‌های ساخته‌شده', fa(s.rooms_created)), kpi('اتاق‌های عضوشده', fa(s.rooms_joined)),
            kpi('کتاب‌های مطالعه‌شده', fa(s.books)), kpi('آزمون‌های تعاملی', fa(s.tests.count), s.tests.count ? `میانگین ${faNum(s.tests.avg_percent)}٪` : ''))),
        h('div', { class: 'card' }, h('h3', {}, 'مطالعه‌ی ۱۴ روز اخیر'), h('p'), bars),
        h('div', { class: 'card' }, h('h3', {}, 'تاریخچه‌ی جلسه‌ها'), h('p'), s.history.length ? h('div', { class: 'scroll' }, h('table', { 'aria-label': 'تاریخچه‌ی جلسه‌ها' },
          h('thead', {}, h('tr', {}, ['نوع', 'مدت', 'صفحه‌ها', 'پایان'].map(x => h('th', { scope: 'col' }, x)))),
          h('tbody', {}, s.history.map(x => h('tr', {}, h('td', {}, x.source === 'personal' ? 'تایمر شخصی' : x.room_id ? h('a', { href: '#m:study_space/room/' + x.room_id }, 'اتاق مطالعه') : 'اتاق (حذف‌شده)'),
            h('td', {}, fmtMinutes(x.minutes)), h('td', {}, x.page_from ? `${fa(x.page_from)} تا ${fa(x.page_to)}` : '—'), h('td', { class: 'mut' }, ago(x.ended_at))))))) : empty('activity', 'هنوز جلسه‌ای ثبت نشده')),
        h('div', { class: 'card' }, h('h3', {}, 'حریم خصوصی آمار'), h('p', { class: 'mut' }, 'آمار شما عمومی نیست و در پروفایل دیگران نمایش داده نمی‌شود. میزبان هر اتاق فقط دقیقه‌های مطالعه‌ی «داخل همان اتاق» را می‌بیند؛ مطالعه‌ی شخصی و اتاق‌های دیگر شما برای او قابل مشاهده نیست.')),
        h('div', { class: 'card' }, h('h3', {}, 'تاریخچه‌ی بارگذاری و حذف فایل‌ها'), h('p'), await fileHistory().catch(() => h('p', { class: 'mut' }, 'در دسترس نیست'))));
    } catch (e) { body.replaceChildren(errorState(e, paint)); }
  }
  box.replaceChildren(h('div', { class: 'head' }, h('h2', {}, 'داشبورد StudySpace')), h('div', { class: 'grid two' }, tmBox, h('div', {})), body);
  box.querySelector('.grid.two').lastChild.replaceWith(h('div', { class: 'card' }, h('h3', {}, 'نکته'), h('p', { class: 'mut' }, 'برای مطالعه‌ی گروهی، وارد یک اتاق شوید؛ میزبان می‌تواند تایمر گروهی را شروع کند و شما با یک کلیک به جلسه ملحق می‌شوید.')));
  syncClock().catch(() => {}); paint();
}
