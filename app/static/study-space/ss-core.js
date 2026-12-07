// StudySpace — هسته‌ی مشترک رابط: API، برچسب‌ها، اجزای کوچک. بدون innerHTML و بدون style درون‌خطی (CSP پلتفرم).
import { h, api, toast, ico, badge, fa } from '/static/common.js';
import '/static/study-space/live-core.js';
import { hueOf, initials, memberStatus, STATE_LABEL } from '/static/study-space/ss-util.js';

// replaceChildren/append بومی null و آرایه را «رشته» می‌کنند؛ در این ماژول آن‌ها را مثل h() تحمل‌پذیر می‌کنیم (فقط حذف null/false و تخت‌کردن آرایه).
if (!Element.prototype.__ssPatched) {
  for (const k of ['replaceChildren', 'append']) {
    const orig = Element.prototype[k];
    Element.prototype[k] = function (...a) { return orig.apply(this, a.flat(Infinity).filter(x => x != null && x !== false)); };
  }
  Element.prototype.__ssPatched = true;
}
export const L = self.SSLive;                       // هسته‌ی زنده (ساعت سرور، تایمر، دنبال‌کردن، اعتبارسنجی پل)
export const U = '/api/m/study-space';
export const call = (m, p, b, form) => api(m, U + p, b, form);

export const VIS = { public: ['عمومی', 'ok', 'globe'], private: ['خصوصی', 'warn', 'lock'], unlisted: ['فهرست‌نشده', 'pri', 'link'] };
export const ROLE = { owner: 'مالک', admin: 'مدیر', moderator: 'ناظر', member: 'عضو' };
export const CATS = [['general', 'عمومی'], ['exam', 'کنکور و آزمون'], ['math', 'ریاضی'], ['physics', 'فیزیک'], ['chemistry', 'شیمی'], ['biology', 'زیست'],
  ['medicine', 'پزشکی'], ['engineering', 'مهندسی'], ['programming', 'برنامه‌نویسی'], ['language', 'زبان'], ['humanities', 'علوم انسانی'], ['research', 'پژوهش و پایان‌نامه']];
export const catLabel = c => (CATS.find(x => x[0] === c) || [0, c || 'عمومی'])[1];
export const PERM_LABEL = { 'room.edit': 'ویرایش اتاق', 'invite.manage': 'مدیریت دعوت‌ها', 'book.set': 'انتخاب کتاب', 'timer.control': 'کنترل تایمر', 'group.offer': 'مطالعه‌ی گروهی',
  'chat.toggle': 'تنظیم چت', 'members.ban': 'مسدودسازی', 'members.kick': 'اخراج', 'members.approve': 'تأیید عضویت', 'chat.delete_any': 'حذف پیام‌ها' };

export const visBadge = v => { const x = VIS[v] || [v, '']; return badge(x[0], x[1], x[2]); };
export const catChip = c => h('span', { class: 'ss-chip' }, catLabel(c));

export function avatar(name, id, size = '') {
  const a = h('span', { class: 'ss-av ' + size, 'aria-hidden': 'true' }, initials(name));
  a.style.setProperty('--hue', hueOf(id));
  return a;
}
export function statusDot(st) {
  return h('span', { class: 'ss-st ' + st, role: 'img', 'aria-label': STATE_LABEL[st] || 'خارج از جلسه', title: STATE_LABEL[st] || 'خارج از جلسه' });
}
export { memberStatus, STATE_LABEL };

export function meter(pct, warn) {
  const b = h('div', { class: 'bar' + (warn ? ' warn' : ''), role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(pct) }, h('i'));
  b.firstChild.style.width = Math.max(0, Math.min(100, pct)) + '%';
  return b;
}
export const tabs = (items, cur, on) => {
  const box = h('div', { class: 'ss-tabs', role: 'tablist' });
  const draw = k => box.replaceChildren(...items.map(([key, label, n]) => h('button', {
    class: 'ss-tab', type: 'button', role: 'tab', 'aria-selected': key === k, onclick: () => { draw(key); on(key); } },
  label, n ? h('span', { class: 'cnt ss-n' }, fa(n)) : null)));
  draw(cur); box.set = draw; return box;
};

// ───── کپی امن ─────
export async function copyText(t) {
  try { await navigator.clipboard.writeText(t); toast('کپی شد'); }
  catch (_) { toast('کپی خودکار ممکن نشد؛ متن را دستی انتخاب کنید', true); }
}

// ───── ساعت سرور (مشترک بین اتاق و داشبورد) ─────
export const clock = L.createClock();
export async function syncClock(n = 3) {
  for (let i = 0; i < n; i++) {
    const s = Date.now(); const r = await call('GET', '/time'); clock.sample(s, Date.now(), r.now_ms);
  }
}

// ───── بوق کوتاه پایان فاز (WebAudio؛ ممکن است قبل از تعامل کاربر مجاز نباشد) ─────
export function beep() {
  try {
    const C = window.AudioContext || window.webkitAudioContext; if (!C) return;
    const c = new C(), o = c.createOscillator(), g = c.createGain();
    o.frequency.value = 660; g.gain.value = .08; o.connect(g); g.connect(c.destination); o.start();
    setTimeout(() => { o.stop(); c.close(); }, 350);
  } catch (_) { /* ignore */ }
}
export function notify(title, body) {
  beep(); toast(title + (body ? ' — ' + body : ''));
  try { if ('Notification' in window && Notification.permission === 'granted' && document.hidden) new Notification(title, { body }); } catch (_) { /* ignore */ }
}
export const askNotify = () => { try { if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission(); } catch (_) { /* ignore */ } };

// ───── کنترل تایمر پومودورو (مشترک: گروهی و شخصی) ─────
// cfg: {title, canControl, fetch(): {timer,...}, send(body): {timer}, extra(view): Node|null}
export function timerWidget(cfg) {
  const disp = L.createTimerDisplay();
  let last = null, view = null;
  const time = h('div', { class: 'ss-tm-t', role: 'timer', 'aria-live': 'off' }, '۰۰:۰۰');
  const phase = h('div', { class: 'ss-tm-p' }), cyc = h('div', { class: 'mut' });
  const ring = h('div', { class: 'ss-ring' }, time);
  const ctrl = h('div', { class: 'row ss-tm-c' }), ext = h('div');
  const num = (v, d) => h('input', { type: 'number', min: d[0], max: d[1], value: d[2], inputmode: 'numeric' });
  const iF = num(0, [5, 120, 25]), iS = num(0, [1, 30, 5]), iL = num(0, [5, 60, 15]), iC = num(0, [1, 12, 4]);
  const form = h('div', { class: 'ss-tm-f' },
    h('label', {}, 'تمرکز (دقیقه)', iF), h('label', {}, 'استراحت کوتاه', iS), h('label', {}, 'استراحت بلند', iL), h('label', {}, 'تعداد دور', iC));
  const PH = { idle: 'آماده', focus: 'تمرکز', short: 'استراحت کوتاه', long: 'استراحت بلند', done: 'جلسه پایان یافت' };
  const send = async (action, withParams) => {
    const b = { action };
    if (withParams) { b.focus_s = +iF.value * 60; b.short_s = +iS.value * 60; b.long_s = +iL.value * 60; b.cycles = +iC.value; }
    const r = await cfg.send(b); apply(r.timer);
  };
  const B = (label, icon, action, cls = 'btn', params) => h('button', { class: cls, type: 'button', onclick: async e => {
    const el = e.currentTarget; el.disabled = true;
    try { if (action === 'start') askNotify(); await send(action, params); } catch (x) { toast(x.message, true); } finally { el.disabled = false; }
  } }, ico(icon), label);
  function paintCtrl(v) {
    const can = typeof cfg.canControl === 'function' ? cfg.canControl() : cfg.canControl;
    if (!can) { ctrl.replaceChildren(); form.hidden = true; return; }
    const idle = v.phase === 'idle' || v.phase === 'done';
    form.hidden = !idle;
    ctrl.replaceChildren(...(idle ? [B('شروع', 'play', 'start', 'btn', true)]
      : [v.paused ? B('ادامه', 'play', 'resume') : B('توقف', 'pause', 'pause', 'btn sec'), B('رد کردن', 'skip', 'skip', 'btn sec'), B('پایان', 'x', 'reset', 'btn sec')]));
  }
  function apply(t) {
    const prev = last; disp.update(t, Date.now()); view = t;
    const v = disp.view(Date.now()), ch = L.phaseChanged(prev, v);
    if (ch && prev && prev.phase !== 'idle') notify(ch.finished ? 'جلسه‌ی تمرکز تمام شد 🎉' : ch.to === 'focus' ? 'زمان تمرکز' : 'زمان استراحت', cfg.title);
    if (!prev || prev.key !== v.key) paintCtrl(v);
    last = v; tick();
    if (cfg.extra) ext.replaceChildren(...[cfg.extra(v)].flat().filter(Boolean));
  }
  function tick() {
    const v = disp.view(Date.now());
    time.textContent = L.fmt(v.phase === 'idle' || v.phase === 'done' ? 0 : v.left);
    phase.textContent = PH[v.phase] + (v.paused ? ' (متوقف)' : '');
    cyc.textContent = v.cycles ? `دور ${fa(v.cycle)} از ${fa(v.cycles)}` : '';
    ring.dataset.phase = v.phase; ring.classList.toggle('paused', v.paused);
    return v;
  }
  const el = h('div', { class: 'ss-tm' }, phase, ring, cyc, form, ctrl, ext);
  return { el, apply, tick, expired: () => tick().expired, view: () => last, raw: () => view };
}

// ───── کارت اتاق ─────
export function roomCard(r, { onOpen, onSave, saved } = {}) {
  const full = r.members >= r.max_members;
  const cover = h('div', { class: 'ss-cover' }, r.cover ? h('img', { src: r.cover, alt: '', loading: 'lazy', decoding: 'async' }) : ico('book'));
  cover.style.setProperty('--hue', hueOf(r.id));
  const live = r.online > 0;
  return h('article', { class: 'card ss-rc' }, cover,
    h('div', { class: 'ss-rc-b' },
      h('div', { class: 'row' }, visBadge(r.visibility), catChip(r.category), r.has_password ? badge('رمزدار', '', 'lock') : null,
        live ? h('span', { class: 'ss-live' }, h('i'), 'در حال مطالعه') : null),
      h('h3', { class: 'ss-rc-t' }, r.title),
      r.description ? h('p', { class: 'mut ss-clamp' }, r.description) : null,
      h('div', { class: 'row mut' }, avatar(r.owner, r.id, 'sm'), h('span', {}, r.owner), h('span', { class: 'grow' }),
        h('span', { title: 'حاضر / عضو / ظرفیت' }, ico('users'), ` ${fa(r.online)} / ${fa(r.members)} / ${fa(r.max_members)}`)),
      h('div', { class: 'row' },
        h('button', { class: 'btn sm', type: 'button', onclick: () => onOpen(r) }, r.my_role ? 'ورود به اتاق' : full ? 'ظرفیت تکمیل' : r.join_policy === 'request' ? 'درخواست عضویت' : 'پیوستن', ),
        h('span', { class: 'grow' }),
        onSave ? h('button', { class: 'btn ghost sm icon', type: 'button', 'aria-pressed': !!saved, 'aria-label': saved ? 'حذف از ذخیره‌شده‌ها' : 'ذخیره اتاق', onclick: () => onSave(r) }, ico('mark')) : null)));
}
