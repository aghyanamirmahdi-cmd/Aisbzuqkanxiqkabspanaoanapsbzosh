// StudySpace | فضای مطالعه — نقطه‌ی ورود ماژول. با احراز هویت، نقش‌ها و دیتابیس اصلی سایت یکپارچه است (هیچ ورود مجزایی ندارد).
// مسیرها (hash برای هماهنگی با روتر سایت؛ آدرس‌های /study-space/... هم به همین‌ها نگاشت می‌شوند):
//   #m:study_space  ·  /rooms  ·  /room/{id}  ·  /join/{token}  ·  /library  ·  /dashboard  ·  /admin[/tab]
import { h, errorState, empty, skeleton, ico } from '/static/common.js';
import { call } from '/static/study-space/ss-core.js';
import { parseSub, subHref } from '/static/study-space/ss-util.js';

export async function mount(box, ctx = {}) {
  if (!document.getElementById('ss-css')) document.head.append(h('link', { id: 'ss-css', rel: 'stylesheet', href: '/static/study-space/ss.css' }));
  box.classList.add('ss');
  box.replaceChildren(skeleton());
  const route = parseSub(ctx.sub), staff = ['admin', 'owner'].includes(ctx.user?.role);
  let me;
  try { me = await call('GET', '/me'); } catch (e) { box.replaceChildren(errorState(e, () => mount(box, ctx))); return; }
  if (me.banned) { box.replaceChildren(h('div', { class: 'card' }, empty('lock', 'دسترسی شما به فضای مطالعه محدود شده است', 'برای اطلاعات بیشتر با مدیر سایت تماس بگیرید.'))); return; }
  const C = { onLeave: ctx.onLeave || (() => {}), user: ctx.user };

  if (route.view === 'room') {                       // محیط اتاق تمام‌صفحه است و منوی ماژول ندارد
    const { roomView } = await import('/static/study-space/ss-room.js');
    return roomView(box, me, C, route.id);
  }
  const items = [['home', 'خانه', subHref(), 'home'], ['rooms', 'اتاق‌ها', subHref('rooms'), 'grid'], ['library', 'کتابخانه', subHref('library'), 'book'], ['dashboard', 'داشبورد من', subHref('dashboard'), 'activity']];
  if (staff) items.push(['admin', 'مدیریت', subHref('admin'), 'shield']);
  const cur = route.view === 'join' ? 'home' : route.view;
  const nav = h('nav', { class: 'ss-nav', 'aria-label': 'بخش‌های فضای مطالعه' }, items.map(([k, l, href, ic]) => h('a', { class: 'ss-navi', href, 'aria-current': k === cur ? 'page' : null }, ico(ic), l)));
  const view = h('div', { class: 'stack' });
  box.replaceChildren(nav, view);
  view.replaceChildren(skeleton());
  try {
    if (route.view === 'rooms') { const m = await import('/static/study-space/ss-home.js'); m.roomsView(view, me); }
    else if (route.view === 'join') { const m = await import('/static/study-space/ss-home.js'); await m.joinView(view, route.token); }
    else if (route.view === 'library') { const m = await import('/static/study-space/ss-library.js'); await m.libraryView(view, me); }
    else if (route.view === 'dashboard') { const m = await import('/static/study-space/ss-dashboard.js'); await m.dashboardView(view, me, C); }
    else if (route.view === 'admin' && staff) { const m = await import('/static/study-space/ss-admin.js'); m.adminView(view, me, C, route.tab); }
    else if (route.view === 'admin') view.replaceChildren(empty('lock', 'دسترسی ندارید', 'این بخش فقط برای مدیران سایت است.'));
    else { const m = await import('/static/study-space/ss-home.js'); await m.homeView(view, me); }
  } catch (e) { view.replaceChildren(errorState(e, () => mount(box, ctx))); }
}
