// StudySpace — محیط داخلی اتاق: مطالعه‌ی مستقل، دنبال‌کردن میزبان، تایمر گروهی، گفت‌وگو، اعضا، فایل‌ها، نگاه سریع.
// اصول: همه‌ی مجوزها را سرور تصمیم می‌گیرد (UI فقط پنهان/آشکار می‌کند)؛ سرور صفحه‌ی هیچ‌کس را عوض نمی‌کند؛
// دنبال‌کردن/اشتراک صفحه/نگاه زنده فقط با رضایت صریح خودِ عضو؛ زمان تایمر از ساعت سرور.
import { h, toast, guard, fa, ico, badge, field, confirmBox, openModal, empty, errorState, skeleton } from '/static/common.js';
import { call, U, L, ROLE, STATE_LABEL, visBadge, avatar, statusDot, memberStatus, timerWidget, clock, syncClock, notify, tabs } from '/static/study-space/ss-core.js';
import { createViewer, createHtmlViewer } from '/static/study-space/ss-viewer.js';
import { createMarks, parsePage, ago, subHref } from '/static/study-space/ss-util.js';
import { settingsPanel, roleDialog } from '/static/study-space/ss-room-manage.js';
import { enterRoom } from '/static/study-space/ss-home.js';

const OWN_ONLY = ['room.transfer', 'room.delete', 'room.close', 'members.set_role'];
const go = (...p) => { location.hash = subHref(...p).slice(1); };

export async function roomView(box, me, ctx, rid) {
  box.replaceChildren(skeleton());
  let d;
  try { d = await call('GET', `/rooms/${rid}`); } catch (e) { return box.replaceChildren(gone(e)); }
  if (!d.member) return box.replaceChildren(preview(d.room));
  document.body.classList.add('ss-immersive'); ctx.onLeave(() => document.body.classList.remove('ss-immersive'));
  return mountRoom(box, me, ctx, rid, d.room);
}

const gone = e => h('div', { class: 'card ss-gone' }, empty('lock', 'اتاق در دسترس نیست', e && e.status === 409 ? 'این اتاق پایان یافته یا غیرفعال شده است.' : 'اتاق وجود ندارد یا شما عضو آن نیستید.',
  h('a', { class: 'btn', href: subHref() }, 'بازگشت به StudySpace')));
function preview(r) {
  return h('div', { class: 'card ss-join' }, h('span', { class: 'ss-eyebrow' }, 'اتاق عمومی'), h('h2', {}, r.title), r.description ? h('p', { class: 'mut' }, r.description) : null,
    h('p', { class: 'mut' }, `میزبان: ${r.owner} · ${fa(r.members)} از ${fa(r.max_members)} عضو`),
    r.my_status === 'pending' ? badge('درخواست شما در انتظار تأیید است', 'warn') : h('button', { class: 'btn', type: 'button', onclick: guard(() => enterRoom({ ...r, my_role: null })) }, r.join_policy === 'request' ? 'درخواست عضویت' : 'پیوستن به اتاق'),
    h('a', { class: 'btn sec', href: subHref('rooms') }, 'بازگشت'));
}

function mountRoom(box, me, ctx, rid, room0) {
  const S = { room: room0, state: null, presence: [], cursor: undefined, v: 0, viewer: null, fileId: null, file: null, myFile: null, page: 1, pages: 0, errors: 0, dead: false,
    unread: 0, tab: '', watchers: [], hbT: 0, pollT: 0, msgs: new Map(), reqs: 0, myUid: ctx.user.id, memSig: '', tabSig: '', chatInit: false };
  const R = { rid, S, canDo, reload, exit: () => go('rooms'), refreshMembers: () => membersTab.paint(), chat: null };
  const follow = L.createFollow();
  function canDo(a) {
    const r = S.room; if (!r) return false;
    if (r.my_role === 'owner') return true;
    if (OWN_ONLY.includes(a)) return false;
    if (r.can && a in r.can) return !!r.can[a];
    if (r.my_role === 'admin') return !!(r.my_perms || {})[a];
    return false;
  }
  const manager = () => ['room.edit', 'invite.manage'].some(canDo) || S.room.my_role === 'owner';

  // ───────── چیدمان ─────────
  const title = h('span', { class: 'ss-rt' }), sub = h('div', { class: 'ss-rsub' }), tmChip = h('button', { class: 'ss-chipbtn', type: 'button', hidden: true, 'aria-label': 'تایمر تمرکز', onclick: () => openPanel('timer') });
  const bPeople = h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'اعضا', onclick: () => openPanel('members') }, ico('users'), h('b', { class: 'ss-bn' }));
  const bChat = h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'گفت‌وگو', onclick: () => openPanel('chat') }, ico('chat'), h('b', { class: 'ss-bn', hidden: true }));
  const bMenu = h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'منوی اتاق', 'aria-haspopup': 'dialog', onclick: () => openPanel(S.tab || 'members') }, ico('menu'));
  const header = h('header', { class: 'ss-rh' }, h('a', { class: 'btn ghost icon', href: subHref(), 'aria-label': 'خروج از صفحه‌ی اتاق' }, ico('out')),
    h('div', { class: 'ss-rtt' }, title, sub), tmChip, bPeople, bChat, bMenu);
  const strip = h('div', { class: 'ss-strip', hidden: true, role: 'status' });
  const host = h('div', { class: 'rv-host ss-host' });
  const bar = h('footer', { class: 'ss-bar-b', hidden: true });
  const panel = h('aside', { class: 'ss-panel', 'aria-label': 'پنل اتاق', hidden: false }), scrim = h('div', { class: 'scrim ss-scrim', onclick: () => closePanel() });
  const mainCol = h('main', { class: 'ss-rmain' }, strip, host, bar);
  const root = h('div', { class: 'ss-room' }, header, h('div', { class: 'ss-rbody' }, mainCol, panel), scrim);
  box.replaceChildren(root);
  const msgBox = h('div', { class: 'ss-live-msg', 'aria-live': 'polite' }); root.append(msgBox);

  // ───────── پنل‌ها ─────────
  const membersTab = { el: h('div', { class: 'stack' }), paint: () => {} };
  const tmw = timerWidget({ title: S.room.title, canControl: () => canDo('timer.control'), send: b => call('POST', `/rooms/${rid}/timer`, b), extra: () => timerExtra() });
  const panes = {};
  let tabBar = null;
  function tabItems() {
    const it = [['members', 'اعضا'], ['chat', 'گفت‌وگو', S.unread], ['timer', 'تمرکز'], ['files', 'فایل‌ها'], ['me', 'جلسه‌ی من']];
    if (canDo('members.approve')) it.splice(1, 0, ['requests', 'درخواست‌ها', S.reqs]);
    if (manager()) it.push(['manage', 'تنظیمات']);
    return it;
  }
  function openPanel(k) {
    S.tab = k; root.classList.add('panel-open'); scrim.classList.add('open');
    tabBar = tabs(tabItems(), k, kk => showTab(kk)); S.tabSig = JSON.stringify(tabItems()) + k; panel.replaceChildren(h('div', { class: 'ss-ph' }, h('strong', {}, 'پنل اتاق'), h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'بستن پنل', onclick: closePanel }, ico('x'))), tabBar, h('div', { class: 'ss-pb' }, panes.cur = h('div')));
    showTab(k);
  }
  function closePanel() { root.classList.remove('panel-open'); scrim.classList.remove('open'); S.tab = ''; bMenu.focus?.(); }
  function showTab(k) {
    S.tab = k; if (k === 'chat') { S.unread = 0; paintBadges(); }
    const f = { members: paintMembers, requests: paintRequests, chat: paintChat, timer: paintTimerTab, files: paintFiles, me: paintMe, manage: paintManage }[k];
    panes.cur.replaceChildren(); if (f) f(panes.cur);
    if (tabBar) tabBar.set(k);
  }
  addEventListener('keydown', onEsc); function onEsc(e) { if (e.key === 'Escape' && S.tab && !document.querySelector('dialog[open]')) closePanel(); }
  // دسکتاپ: پنل همیشه باز (اعضا)
  const desk = matchMedia('(min-width: 980px)');
  const autoOpen = () => { if (desk.matches && !S.tab) { S.tab = 'members'; root.classList.add('panel-open'); openPanel('members'); scrim.classList.remove('open'); } };

  // ───────── سربرگ ─────────
  function paintHeader() {
    const r = S.room; title.textContent = r.title; document.title = r.title + ' | StudySpace';
    sub.replaceChildren(h('span', { class: 'ss-role' }, ROLE[r.my_role] || ''), visBadge(r.visibility), r.has_password ? badge('رمزدار', '', 'lock') : null);
    paintBadges();
  }
  function paintBadges() {
    const on = S.presence.filter(p => p.online).length;
    bPeople.lastChild.textContent = fa(on); bPeople.setAttribute('aria-label', `اعضا — ${fa(on)} نفر حاضر از ${fa(S.presence.length)}`);
    bChat.lastChild.hidden = !S.unread; bChat.lastChild.textContent = fa(S.unread);
    const sig = JSON.stringify(tabItems()) + S.tab; if (tabBar && S.tab && sig !== S.tabSig) { S.tabSig = sig; tabBar.replaceWith(tabBar = tabs(tabItems(), S.tab, showTab)); }
  }

  // ───────── کتاب و نمایش‌دهنده ─────────
  let marks = null, openSeq = 0, progGoto = false;
  const markStore = id => ({ get: () => { try { return JSON.parse(localStorage.getItem(`ss:marks:${ctx.user.id}:${id}`) || '{}'); } catch (_) { return {}; } }, set: o => { try { localStorage.setItem(`ss:marks:${ctx.user.id}:${id}`, JSON.stringify(o)); } catch (_) { /* ignore */ } } });
  const effectiveFile = () => S.myFile || S.state?.book_id || S.room.book_id;
  async function loadBook(force) {
    const fid = effectiveFile();
    if (!force && fid === S.fileId) return;
    const my = ++openSeq; S.fileId = fid;
    if (S.viewer) { S.viewer.destroy(); S.viewer = null; }
    host.replaceChildren(); bar.hidden = true; S.pages = 0; S.page = 1; S.file = null;
    if (!fid) { host.append(h('div', { class: 'ss-nobook' }, empty('book', 'هنوز کتابی برای این اتاق انتخاب نشده', canDo('book.set') ? 'از تب «فایل‌ها» یک کتاب انتخاب کنید.' : 'میزبان به‌زودی کتاب را انتخاب می‌کند؛ تا آن موقع می‌توانید از «فایل‌ها» یکی را مستقل بخوانید.',
      h('button', { class: 'btn', type: 'button', onclick: () => openPanel('files') }, 'فایل‌های اتاق')))); paintStrip(); return; }
    try {
      const f = await call('GET', `/library/files/${fid}`); if (my !== openSeq) return; S.file = f;
      marks = createMarks(markStore(fid));
      const mk = (f.kind === 'html' ? createHtmlViewer : createViewer);
      const mine = S.presence.find(p => p.me); const start = (mine && mine.page) || S.page || 1;
      const v = mk(host, { rtl: true, onChange: st => onViewer(st), onTap: () => root.classList.toggle('focus'),
        onResult: r => call('POST', `/rooms/${rid}/live/result`, { file_id: fid, ...r }).then(x => toast(`نتیجه‌ی آزمون ثبت شد: ${fa(x.percent)}٪`)).catch(() => {}),
        onSnap: sendSnap, onTooBig: () => toast('این فایل برای نگاه زنده بیش از حد بزرگ است', true) });
      S.viewer = v; S.page = start; progGoto = true; try { await v.open(fid, { page: start }); } finally { progGoto = false; } if (my !== openSeq) return;
      bar.hidden = f.kind === 'html'; paintBar(); paintStrip(); sendBeat();
    } catch (e) { if (my === openSeq) host.replaceChildren(h('div', { class: 'ss-nobook' }, errorState(e, () => loadBook(true)))); }
  }
  function onViewer(st) {
    S.pages = st.pages; if (st.page !== S.page) {
      S.page = st.page; const r = follow.navigated(st.page, progGoto);
      if (r.follow === false) { call('PATCH', `/rooms/${rid}/me`, { following: false }).catch(() => {}); toast('دنبال‌کردن میزبان خاموش شد (خودتان ورق زدید)'); paintStrip(); }
      scheduleBeat(1500);
    }
    paintBar();
  }
  const gotoPage = n => { if (!S.viewer) return; progGoto = true; try { S.viewer.goto(n); } finally { progGoto = false; } };

  // نوار پایین مطالعه
  function paintBar() {
    const v = S.viewer; if (!v || v.kind !== 'pdf') return;
    const st = v.state(), inp = h('input', { type: 'text', inputmode: 'numeric', value: fa(st.page), 'aria-label': 'شماره‌ی صفحه', class: 'ss-pg' });
    inp.onchange = () => { const n = parsePage(inp.value, st.pages); n ? v.goto(n) : (inp.value = fa(st.page)); }; inp.onfocus = () => v.setKeys(false); inp.onblur = () => v.setKeys(true);
    const mk = marks && marks.has(st.page);
    bar.replaceChildren(h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'صفحه‌ی قبل', disabled: st.page <= 1, onclick: () => v.prev() }, ico('chevr')),
      h('label', { class: 'ss-pgw' }, inp, h('span', { class: 'mut' }, ' از ' + fa(st.pages))),
      h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'صفحه‌ی بعد', disabled: st.page >= st.pages, onclick: () => v.next() }, ico('chevl')),
      h('span', { class: 'ss-sep' }),
      h('button', { class: 'btn ghost icon', type: 'button', 'aria-pressed': !!mk, 'aria-label': mk ? 'حذف نشانک' : 'نشانک این صفحه', onclick: () => { const on = marks.toggle(st.page); toast(on ? 'نشانک شد' : 'نشانک حذف شد'); paintBar(); } }, ico('mark')),
      h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'بزرگ‌نمایی', onclick: () => v.zoomBy(1.25) }, ico('plus')),
      h('button', { class: 'btn ghost icon', type: 'button', 'aria-label': 'کوچک‌نمایی', onclick: () => v.zoomBy(1 / 1.25) }, h('span', {}, '−')),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: () => v.setFit(st.fit === 'width' ? 'page' : 'width') }, st.fit === 'width' ? 'کل صفحه' : 'عرض صفحه'),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: () => v.setTheme(({ paper: 'night', night: 'plain', plain: 'paper' })[st.theme]) }, ({ paper: 'کاغذی', night: 'شب', plain: 'ساده' })[st.theme]),
      marks && marks.count() ? h('button', { class: 'btn ghost sm', type: 'button', onclick: marksDialog }, `نشانک‌ها (${fa(marks.count())})`) : null);
  }
  function marksDialog() {
    const m = openModal('نشانک‌های من (فقط روی همین دستگاه)', ...(marks.list().length ? [h('ul', { class: 'ss-list' }, marks.list().map(x => h('li', {},
      h('button', { class: 'btn sec sm', type: 'button', onclick: () => { m.close(); S.viewer.goto(x.page); } }, 'صفحه‌ی ' + fa(x.page)), h('span', { class: 'grow mut' }, x.note || ''),
      h('button', { class: 'btn ghost sm', type: 'button', onclick: () => { const n = prompt('یادداشت', x.note); if (n !== null) { marks.setNote(x.page, n); m.close(); marksDialog(); } } }, 'یادداشت'),
      h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'حذف', onclick: () => { marks.remove(x.page); m.close(); paintBar(); } }, ico('trash'))))) ] : [empty('mark', 'نشانکی ندارید')]));
  }

  // ───────── نوار همگام‌سازی ─────────
  function paintStrip() {
    const st = S.state || {}, r = S.room, v = follow.view(), kids = [], pdf = S.viewer && S.viewer.kind === 'pdf';
    if (S.myFile && S.myFile !== (st.book_id || r.book_id)) kids.push(h('span', {}, 'کتاب خودتان را می‌خوانید.'), h('button', { class: 'btn sec sm', type: 'button', onclick: () => { S.myFile = null; loadBook(); } }, 'بازگشت به کتاب اتاق'));
    else if (pdf && (st.group_on || r.group_on) && st.allow_share_page !== false && r.allow_share_page) {
      kids.push(h('span', {}, ico('users'), ` مطالعه‌ی گروهی — میزبان در صفحه‌ی ${fa(st.host_page || r.host_page || 1)} است`),
        h('button', { class: 'btn sm' + (v.follow ? '' : ' sec'), type: 'button', 'aria-pressed': v.follow, onclick: guard(() => setFollow(!v.follow)) }, v.follow ? 'دنبال می‌کنم ✓' : 'دنبال کردن میزبان'));
    }
    if (pdf && canDo('group.offer') && r.allow_share_page) {
      kids.push(h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await call('PUT', `/rooms/${rid}/host-page`, { page: S.page }); toast('صفحه‌ی ' + fa(S.page) + ' برای اعضا نمایش داده شد'); }) }, 'نمایش این صفحه به همه'),
        h('button', { class: 'btn sec sm', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/group`, { on: !(st.group_on ?? r.group_on) }); }) }, (st.group_on ?? r.group_on) ? 'پایان مطالعه‌ی گروهی' : 'شروع مطالعه‌ی گروهی'));
    }
    if (S.watchers.length) kids.push(h('span', { class: 'ss-watch' }, ico('eye'), ` ${S.watchers.join('، ')} در حال نگاه‌کردن به فایل شماست`,
      h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(() => setPrefs({ share_live: false })) }, 'خاموش‌کردن نگاه زنده')));
    strip.replaceChildren(...kids); strip.hidden = !kids.length;
  }
  async function setFollow(on) {
    if (on && !S.room.me.share_page) { /* دنبال‌کردن فقط ترجیح خود کاربر است؛ نیازی به اشتراک صفحه‌ی خودش نیست */ }
    await call('PATCH', `/rooms/${rid}/me`, { following: on }); S.room.me.following = on;
    const act = follow.set(on); if (act.goto) gotoPage(act.goto); paintStrip();
  }
  async function setPrefs(p) {
    const r = await call('PATCH', `/rooms/${rid}/me`, p); Object.assign(S.room.me, r);
    if ('share_live' in p) applyWatch(); paintStrip(); if (S.tab === 'me') showTab('me'); return r;
  }

  // ───────── حضور (heartbeat) ─────────
  function sendBeat() {
    if (S.dead) return; clearTimeout(S.hbT);
    const tv = tmw.view(); const mineP = S.presence.find(p => p.me);
    const state = document.hidden ? 'away' : (mineP && mineP.timer === 'break') ? 'break' : 'reading';
    const bookId = S.state?.book_id ?? S.room.book_id;
    call('POST', `/rooms/${rid}/presence`, { state, page: S.page || 1, file_id: S.fileId && S.fileId === bookId ? S.fileId : undefined })
      .then(r => { S.watchers = r.watchers || []; S.watched = !!r.watched; applyWatch(); paintStrip(); }).catch(e => { if ([403, 404, 409].includes(e.status)) onErr(e); });
    S.hbT = setTimeout(sendBeat, 15000);
  }
  const scheduleBeat = ms => { clearTimeout(S.hbT); S.hbT = setTimeout(sendBeat, ms); };
  document.addEventListener('visibilitychange', onVis); function onVis() { if (!S.dead) { sendBeat(); if (!document.hidden) poll(true); } }
  function applyWatch() { const v = S.viewer; if (v && v.kind === 'html') v.watch(!!(S.room.me.share_live && S.watched)); }
  let lastSnap = 0;
  function sendSnap(s) {
    if (!S.room.me.share_live || !S.watched || Date.now() - lastSnap < 900) return; lastSnap = Date.now();
    call('PUT', `/rooms/${rid}/live/snap`, { file_id: S.fileId, ...s }).catch(() => {});
  }

  // ───────── polling ─────────
  async function poll(now) {
    if (S.dead) return; clearTimeout(S.pollT);
    let r;
    try {
      const sent = Date.now();
      r = await call('GET', `/rooms/${rid}/poll?${S.cursor === undefined ? '' : 'cursor=' + S.cursor + '&'}v=${S.v}`);
      clock.sample(sent, Date.now(), r.now_ms); S.errors = 0;
    } catch (e) { return onErr(e); }
    S.cursor = r.cursor; S.presence = r.presence.map(p => ({ ...p, me: p.user_id === S.myUid }));
    if (r.state) { const prev = S.state; S.state = r.state; S.v = r.state.v; applyState(prev); }
    if (r.timer) { tmw.apply(r.timer); paintTimerChip(); }
    for (const ev of r.events) handleEvent(ev);
    paintBadges(); const sig = JSON.stringify(S.presence.map(p => [p.user_id, p.online, p.state, p.page, p.timer, p.role, p.sharing_live]));
    if (sig !== S.memSig) { S.memSig = sig; if (S.tab === 'members') showTab('members'); }
    S.pollT = setTimeout(() => poll(), L.nextDelay(r, { hidden: document.hidden }));
  }
  function applyState(prev) {
    const st = S.state; Object.assign(S.room, { book_id: st.book_id, host_page: st.host_page, group_on: st.group_on, allow_chat: st.allow_chat, allow_share_page: st.allow_share_page, timer_enabled: st.timer_enabled });
    if (!prev || prev.book_id !== st.book_id) { S.myFile = null; loadBook(true); }
    const a = follow.onState(st); if (a.goto && S.viewer && S.viewer.kind === 'pdf') gotoPage(a.goto);
    if (prev && !prev.group_on && st.group_on) notify('میزبان مطالعه‌ی گروهی را شروع کرد', 'می‌توانید صفحه‌ی او را دنبال کنید');
    paintStrip();
  }
  function handleEvent(ev) {
    switch (ev.kind) {
      case 'chat': chat.sync(); break;
      case 'chat.deleted': chat.sync(true); break;
      case 'member.request': S.reqs++; if (S.tab === 'requests') showTab('requests'); break;
      case 'room.updated': reload(); break;
      case 'timer': break;
      case 'room.files': if (S.tab === 'files') showTab('files'); break;
      default: break;
    }
  }
  function onErr(e) {
    if (S.dead) return;
    if (e && [403, 404, 409].includes(e.status)) { teardown(); box.replaceChildren(gone(e)); return; }
    S.errors++; toast('ارتباط با اتاق برقرار نیست؛ تلاش مجدد…', true);
    S.pollT = setTimeout(() => poll(), L.nextDelay(null, { errors: S.errors }));
  }
  async function reload() {
    const d = await call('GET', `/rooms/${rid}`); if (!d.member) return teardown(), box.replaceChildren(gone());
    const old = S.room; S.room = d.room; paintHeader(); if (S.tab) showTab(S.tab);
    if (old.book_id !== d.room.book_id) loadBook(true);
  }
  function teardown() {
    S.dead = true; clearTimeout(S.pollT); clearTimeout(S.hbT); clearInterval(S.tick); S.viewer && S.viewer.destroy(); removeEventListener('keydown', onEsc); document.removeEventListener('visibilitychange', onVis);
    call('POST', `/rooms/${rid}/presence`, { state: 'away', page: S.page || 1 }).catch(() => {});
    document.body.classList.remove('ss-immersive'); document.title = 'StudySpace';
  }
  ctx.onLeave(teardown);

  // ───────── تب اعضا ─────────
  function paintMembers(el) {
    const ps = [...S.presence].sort((a, b) => (b.online - a.online) || a.name.localeCompare(b.name, 'fa'));
    const canKick = canDo('members.kick'), canBan = canDo('members.ban'), owner = S.room.my_role === 'owner';
    el.append(h('p', { class: 'mut' }, `${fa(ps.filter(p => p.online).length)} نفر حاضر از ${fa(ps.length)} عضو`), h('ul', { class: 'ss-members' }, ps.map(p => {
      const st = memberStatus(p), self = p.me, pdf = S.viewer && S.viewer.kind === 'pdf';
      return h('li', { class: 'ss-mem' + (p.online ? '' : ' off') }, avatar(p.name, p.user_id), h('div', { class: 'grow' },
        h('div', { class: 'row' }, h('b', {}, p.name + (self ? ' (شما)' : '')), p.role !== 'member' ? badge(ROLE[p.role], p.role === 'owner' ? 'pri' : '') : null),
        h('div', { class: 'mut ss-ms' }, statusDot(st), STATE_LABEL[st] || '', p.page ? ` · صفحه‌ی ${fa(p.page)}` : '', S.pages && p.page ? ` (${fa(Math.round(100 * p.page / S.pages))}٪)` : '')),
      !self ? h('div', { class: 'row ss-ma' },
        p.page && pdf ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'نگاه سریع به مطالعه‌ی ' + p.name, onclick: () => peekPdf(p) }, ico('eye')) : null,
        p.sharing_live && S.viewer && S.viewer.kind === 'html' ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'نگاه زنده به ' + p.name, onclick: () => peekLive(p) }, ico('eye')) : null,
        p.role !== 'owner' && (canKick || canBan || owner) ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'مدیریت ' + p.name, onclick: () => memberMenu(p) }, ico('more')) : null) : null);
    })));
  }
  membersTab.paint = () => S.tab === 'members' && showTab('members');
  function memberMenu(p) {
    const owner = S.room.my_role === 'owner', act = (label, fn, cls = 'btn sec') => h('button', { class: cls, type: 'button', onclick: guard(async () => { m.close(); await fn(); }) }, label);
    const base = `/rooms/${rid}/members/${p.user_id}`;
    const m = openModal(p.name, h('div', { class: 'stack' }, canDo('members.kick') ? act('اخراج از اتاق', async () => { if (await confirmBox('اخراج', `${p.name} از اتاق اخراج شود؟`, 'اخراج')) { await call('POST', base + '/kick'); toast('اخراج شد'); } }) : null,
      canDo('members.ban') ? act('مسدود کردن', async () => { if (await confirmBox('مسدودسازی', `${p.name} مسدود شود و دیگر نتواند وارد اتاق شود؟`, 'مسدود')) { await call('POST', base + '/ban'); toast('مسدود شد'); } }, 'btn dan') : null,
      owner ? act('تغییر نقش و دسترسی‌ها', async () => roleDialog(R, p)) : null));
  }

  // نگاه سریع: PDF همان کتاب روی صفحه‌ی عضو (با رضایت خودش که page را به اشتراک گذاشته)
  function peekPdf(p) {
    const hostEl = h('div', { class: 'rv-host ss-peekhost' }); let pv = null;
    const pg = h('span', { class: 'mut' }), fid = S.state?.book_id ?? S.room.book_id;
    const m = openModal('نگاه سریع: ' + p.name, h('p', { class: 'mut' }, 'فقط‌خواندنی؛ با پیشرفت او هم‌گام می‌شود و روی مطالعه‌ی شما اثری ندارد.'), pg, hostEl); m.el.classList.add('wide');
    pv = createViewer(hostEl, { rtl: true, keys: false }); pv.open(fid, { page: p.page }).catch(() => {});
    const iv = setInterval(() => { const q = S.presence.find(x => x.user_id === p.user_id); if (!q || !q.page) return pg.textContent = 'او صفحه‌اش را به اشتراک نمی‌گذارد'; pg.textContent = `صفحه‌ی ${fa(q.page)}`; pv.goto(q.page); }, 4000);
    m.el.addEventListener('close', () => { clearInterval(iv); pv.destroy(); });
  }
  // نگاه زنده به فایل HTML (فقط اگر فرستنده خودش روشن کرده): عکس لحظه‌ای پاک‌سازی‌شده در iframe ایزوله
  async function peekLive(p) {
    await call('POST', `/rooms/${rid}/live/watch`, { user_id: p.user_id, on: true });
    const fr = h('iframe', { class: 'rv-frame ss-liveframe', sandbox: '', referrerpolicy: 'no-referrer', title: 'نگاه زنده' }), note = h('p', { class: 'mut' }, 'در حال دریافت…');
    const m = openModal('نگاه زنده: ' + p.name, note, fr); m.el.classList.add('wide'); let last = '';
    const tick = async () => { try { const r = await call('GET', `/rooms/${rid}/live/${p.user_id}`);
      if (!r.snap) { note.textContent = 'هنوز تصویری ارسال نشده'; return; } note.textContent = 'آخرین به‌روزرسانی: ' + ago(r.snap.at);
      if (r.snap.h !== last) { last = r.snap.h; fr.src = `${U}/rooms/${rid}/live/${p.user_id}/view?h=${encodeURIComponent(r.snap.h)}`; } } catch (e) { note.textContent = e.message; } };
    tick(); const iv = setInterval(tick, 2500);
    m.el.addEventListener('close', () => { clearInterval(iv); call('POST', `/rooms/${rid}/live/watch`, { user_id: p.user_id, on: false }).catch(() => {}); });
  }

  // ───────── درخواست‌های عضویت ─────────
  async function paintRequests(el) {
    S.reqs = 0; paintBadges(); el.replaceChildren(skeleton());
    try {
      const ms = (await call('GET', `/rooms/${rid}/members`)).members.filter(m => m.status === 'pending');
      el.replaceChildren(ms.length ? h('ul', { class: 'ss-members' }, ms.map(m => h('li', { class: 'ss-mem' }, avatar(m.name, m.user_id), h('b', { class: 'grow' }, m.name),
        h('button', { class: 'btn sm', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/members/${m.user_id}/approve`); toast('پذیرفته شد'); showTab('requests'); }) }, 'پذیرش'),
        h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/members/${m.user_id}/reject`); showTab('requests'); }) }, 'رد')))) : empty('inbox', 'درخواستی نیست'));
    } catch (e) { el.replaceChildren(errorState(e, () => showTab('requests'))); }
  }

  // ───────── گفت‌وگو ─────────
  const chat = (() => {
    let list = null, ta = null, replyTo = null, enabled = true, replyBar = null, busy = false;
    const lineEl = m => {
      const mine = m.mine, par = m.reply_to && S.msgs.get(m.reply_to);
      return h('div', { class: 'ss-msg' + (mine ? ' mine' : '') + (m.system ? ' sys' : ''), 'data-id': m.id },
        !m.system ? avatar(m.name, m.user_id, 'sm') : null, h('div', { class: 'ss-mb' },
          !m.system ? h('div', { class: 'ss-mh' }, h('b', {}, m.name), h('span', { class: 'mut' }, ago(m.created_at))) : null,
          par ? h('blockquote', { class: 'ss-q' }, par.deleted ? 'پیام حذف شده' : par.body.slice(0, 80)) : null,
          m.deleted ? h('i', { class: 'mut' }, 'این پیام حذف شده است') : h('div', { class: 'ss-mt' }, m.body),
          !m.deleted && !m.system ? h('div', { class: 'ss-mact' },
            h('button', { class: 'btn ghost sm', type: 'button', onclick: () => setReply(m) }, 'پاسخ'),
            mine || canDo('chat.delete_any') ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('DELETE', `/rooms/${rid}/messages/${m.id}`); sync(true); }) }, 'حذف') : null,
            !mine ? h('button', { class: 'btn ghost sm', type: 'button', onclick: () => reportDlg(m) }, 'گزارش') : null) : null));
    };
    const setReply = m => { replyTo = m; replyBar.hidden = false; replyBar.firstChild.textContent = `پاسخ به ${m.name}: ${m.body.slice(0, 50)}`; ta.focus(); };
    const reportDlg = m => { const r = h('input', { maxlength: 500, placeholder: 'دلیل گزارش (اختیاری)' });
      const d = openModal('گزارش پیام نامناسب', field('دلیل', r), h('div', { class: 'row end' }, h('button', { class: 'btn dan', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/messages/${m.id}/report`, { reason: r.value }); d.close(); toast('گزارش شما برای بررسی ثبت شد'); }) }, 'ارسال گزارش'))); };
    async function sync(full) {
      if (busy) return; busy = true;
      try {
        if (full) S.msgs.clear();
        const last = S.msgs.size ? Math.max(...S.msgs.keys()) : 0;
        const r = await call('GET', `/rooms/${rid}/messages${last ? '?after=' + last : ''}`); enabled = r.chat_enabled;
        r.messages.forEach(m => S.msgs.set(m.id, m));
        if (S.chatInit && S.tab !== 'chat') { S.unread += r.messages.filter(m => !m.mine).length; paintBadges(); }
        S.chatInit = true; if (list && (r.messages.length || full)) draw();
      } catch (_) { /* ignore */ } finally { busy = false; }
    }
    const draw = () => { if (!list) return; const near = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
      list.replaceChildren(...[...S.msgs.values()].map(lineEl)); if (near) list.scrollTop = list.scrollHeight; };
    const refresh = () => sync(true);
    function paint(el) {
      list = h('div', { class: 'ss-msgs', role: 'log', 'aria-live': 'polite' }); ta = h('textarea', { rows: 2, maxlength: 1000, placeholder: 'پیام…', 'aria-label': 'متن پیام' });
      replyBar = h('div', { class: 'ss-replybar', hidden: true }, h('span'), h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'لغو پاسخ', onclick: () => { replyTo = null; replyBar.hidden = true; } }, ico('x')));
      const send = guard(async () => { const t = ta.value.trim(); if (!t) return; const m = await call('POST', `/rooms/${rid}/messages`, { body: t, reply_to: replyTo ? replyTo.id : null }); ta.value = ''; replyTo = null; replyBar.hidden = true; S.msgs.set(m.id, m); draw(); list.scrollTop = list.scrollHeight; });
      ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send({ currentTarget: null }); } });
      const dis = !S.room.allow_chat;
      el.append(h('div', { class: 'ss-chat' }, list, dis ? h('p', { class: 'mut ss-dis' }, 'گفت‌وگو در این اتاق غیرفعال است.') : [replyBar, h('div', { class: 'ss-send' }, ta, h('button', { class: 'btn icon', type: 'button', 'aria-label': 'ارسال', onclick: send }, ico('send')))]));
      if (S.msgs.size) draw(); else refresh();
      setTimeout(() => list && (list.scrollTop = list.scrollHeight), 0);
    }
    return { paint, sync, refresh };
  })();
  R.chat = chat; const paintChat = el => chat.paint(el);

  // ───────── تایمر گروهی ─────────
  function timerExtra() {
    const joined = S.presence.filter(p => p.timer), meP = S.presence.find(p => p.me), tj = S.room.me.timer_joined || (meP && !!meP.timer);
    const v = tmw.view();
    return [h('div', { class: 'row' }, S.room.timer_enabled ? h('button', { class: 'btn' + (tj ? ' sec' : ''), type: 'button', onclick: guard(async () => { await setPrefs({ timer_joined: !tj }); tmw.apply(tmw.raw()); sendBeat(); }) }, tj ? 'خروج از جلسه‌ی تمرکز' : 'پیوستن به جلسه') : null,
      h('span', { class: 'mut' }, `${fa(joined.length)} نفر در جلسه`)),
    joined.length && v && v.phase !== 'idle' ? h('ul', { class: 'ss-list' }, joined.map(p => h('li', {}, statusDot(memberStatus(p)), h('span', {}, p.name), h('span', { class: 'grow' }), h('span', { class: 'mut' }, STATE_LABEL[memberStatus(p)])))) : null];
  }
  function paintTimerTab(el) {
    if (!S.room.timer_enabled) return el.append(empty('timer', 'تایمر گروهی غیرفعال است', 'میزبان تایمر گروهی را برای این اتاق خاموش کرده است.'));
    el.append(tmw.el); tmw.apply(tmw.raw());
  }
  function paintTimerChip() {
    const v = tmw.tick(); const on = ['focus', 'short', 'long'].includes(v.phase);
    tmChip.hidden = !on; if (on) tmChip.textContent = `${v.phase === 'focus' ? '⏱' : '☕'} ${L.fmt(v.left)}`;
  }
  S.tick = setInterval(() => { if (S.dead) return; paintTimerChip(); if (tmw.expired()) poll(true); }, 1000);

  // ───────── فایل‌ها ─────────
  async function paintFiles(el) {
    el.replaceChildren(skeleton());
    try {
      const r = await call('GET', `/rooms/${rid}/files`), cur = S.state?.book_id ?? S.room.book_id, allow = S.room.allow_upload || canDo('book.set');
      el.replaceChildren(h('p', { class: 'mut' }, 'هر عضو می‌تواند هر فایل اتاق را مستقل بخواند؛ فقط «کتاب اتاق» برای همه‌ی اعضا پیش‌فرض است.'),
        r.files.length ? h('ul', { class: 'ss-list ss-flist' }, r.files.map(f => h('li', {}, h('span', { class: 'grow' }, h('b', {}, f.name), h('span', { class: 'mut' }, ` · ${f.kind === 'pdf' ? 'PDF' : 'HTML'} · ${f.owner}`), f.id === cur ? badge('کتاب اتاق', 'ok') : null),
          h('button', { class: 'btn sec sm', type: 'button', onclick: () => { S.myFile = f.id === cur ? null : f.id; loadBook(); closeIfMobile(); } }, 'مطالعه'),
          canDo('book.set') && f.id !== cur ? h('button', { class: 'btn ghost sm', type: 'button', onclick: guard(async () => { await call('PUT', `/rooms/${rid}/book`, { file_id: f.id }); toast('کتاب اتاق تغییر کرد'); }) }, 'کتاب اتاق') : null,
          f.mine || canDo('book.set') ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-label': 'جدا کردن از اتاق', onclick: guard(async () => { await call('DELETE', `/rooms/${rid}/files/${f.id}`); showTab('files'); }) }, ico('trash')) : null)))
        : empty('file', 'فایلی در اتاق نیست'),
        allow ? h('button', { class: 'btn', type: 'button', onclick: addFileDlg }, ico('plus'), 'افزودن از کتابخانه‌ی من') : null,
        canDo('book.set') && cur ? h('button', { class: 'btn ghost', type: 'button', onclick: guard(async () => { await call('DELETE', `/rooms/${rid}/book`); }) }, 'برداشتن کتاب اتاق') : null);
    } catch (e) { el.replaceChildren(errorState(e, () => showTab('files'))); }
  }
  async function addFileDlg() {
    const fs = (await call('GET', '/library/files?scope=mine&limit=100')).files.filter(f => f.status === 'active');
    if (!fs.length) return toast('ابتدا فایلی در کتابخانه‌ی خود بارگذاری کنید', true);
    const sel = h('select', {}, fs.map(f => h('option', { value: f.id }, f.name))), up = h('input', { type: 'file', accept: '.pdf' });
    const m = openModal('افزودن فایل به اتاق', h('p', { class: 'mut' }, 'سطح دسترسی فایل به «اعضای اتاق» تغییر می‌کند.'), field('از کتابخانه', sel),
      h('div', { class: 'row end' }, h('button', { class: 'btn', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/files`, { file_id: +sel.value }); m.close(); toast('اضافه شد'); showTab('files'); }) }, 'افزودن')));
  }
  const closeIfMobile = () => { if (!desk.matches) closePanel(); };

  // ───────── جلسه‌ی من (رضایت‌ها) ─────────
  async function paintMe(el) {
    const r = S.room, m = r.me, sw = (label, key, hint, disabled) => { const i = h('input', { type: 'checkbox', disabled: !!disabled }); i.checked = !!m[key];
      i.onchange = guard(async () => { try { await setPrefs({ [key]: i.checked }); } catch (e) { i.checked = !i.checked; throw e; } }); return h('label', { class: 'sw ss-pref' }, i, h('span', {}, label, hint ? h('small', { class: 'hint' }, hint) : null)); };
    const html = S.viewer && S.viewer.kind === 'html';
    el.append(h('div', { class: 'stack' }, h('h4', {}, 'حریم خصوصی و همگام‌سازی'),
      sw('شماره‌ی صفحه‌ی مطالعه‌ام را به اعضا نشان بده', 'share_page', 'پیش‌فرض خاموش است. فقط شماره‌ی صفحه نمایش داده می‌شود، نه محتوای شما.', !r.allow_share_page),
      html ? sw('اجازه‌ی «نگاه زنده» به فایل تعاملی من', 'share_live', 'فقط وقتی کسی تماشا کند تصویر لحظه‌ای ارسال می‌شود و نام تماشاگران را می‌بینید. هر لحظه قابل خاموش‌کردن است.', !r.allow_share_page) : null,
      !r.allow_share_page ? h('p', { class: 'mut' }, 'میزبان اشتراک‌گذاری صفحه را در این اتاق غیرفعال کرده است.') : null,
      html ? h('div', {}, h('h4', {}, 'نتیجه‌ی آزمون‌ها'), resultsBox()) : null,
      h('h4', {}, 'اتاق'), h('div', { class: 'row' }, h('button', { class: 'btn sec', type: 'button', onclick: guard(async () => { await call('POST', `/rooms/${rid}/save`); toast('ذخیره شد'); }) }, ico('mark'), 'ذخیره‌ی اتاق'),
        r.my_role !== 'owner' ? h('button', { class: 'btn dan', type: 'button', onclick: guard(async () => { if (await confirmBox('خروج از اتاق', 'از این اتاق خارج می‌شوید.', 'خروج')) { await call('POST', `/rooms/${rid}/leave`); teardown(); go('rooms'); } }) }, ico('out'), 'ترک اتاق') : null)));
  }
  function resultsBox() { const b = h('div'); call('GET', `/rooms/${rid}/results`).then(r => b.replaceChildren(r.results.length ? h('ul', { class: 'ss-list' }, r.results.slice(0, 10).map(x =>
    h('li', {}, h('span', {}, x.mine ? 'شما' : x.name), h('span', { class: 'grow' }), h('b', {}, `${fa(x.correct)}/${fa(x.total)} (${fa(x.percent)}٪)`), h('span', { class: 'mut' }, ago(x.at))))) : h('p', { class: 'mut' }, 'هنوز نتیجه‌ای ثبت نشده.'))).catch(() => {}); return b; }

  // ───────── تنظیمات (مدیریت) ─────────
  let setPanel = null;
  function paintManage(el) { setPanel = settingsPanel(R); el.append(setPanel.el); }

  // ───────── شروع ─────────
  paintHeader(); syncClock().catch(() => {});
  (async () => {
    await poll(true); chat.sync();
    autoOpen(); desk.addEventListener('change', autoOpen);
    sendBeat();
  })();
}
