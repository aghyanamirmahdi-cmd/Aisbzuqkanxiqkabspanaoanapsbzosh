// StudySpace — توابع خالص (بدون DOM و شبکه) تا در Node هم تست شوند: tests/ss-util.test.mjs
// مسیریابی زیرمسیرها، قالب‌بندی، ساخت کوئری فهرست، نشانک‌های شخصی و آمار هفتگی.

const FA = '۰۱۲۳۴۵۶۷۸۹', AR = '٠١٢٣٤٥٦٧٨٩';
export const toEn = s => String(s ?? '').replace(/[۰-۹]/g, d => FA.indexOf(d)).replace(/[٠-٩]/g, d => AR.indexOf(d));
export const faNum = n => String(n).replace(/\d/g, d => FA[d]);

// «۱۲ دقیقه»، «۲ ساعت و ۱۵ دقیقه»
export function fmtMinutes(m) {
  m = Math.max(0, Math.round(+m || 0));
  const h = Math.floor(m / 60), r = m % 60;
  if (!h) return faNum(r) + ' دقیقه';
  return faNum(h) + ' ساعت' + (r ? ' و ' + faNum(r) + ' دقیقه' : '');
}

// زمان نسبی فارسی؛ iso با پسوند Z (UTC) یا بدون آن (نسخه‌ی naive سرور = UTC)
export function ago(iso, now = Date.now()) {
  if (!iso) return '—';
  const t = Date.parse(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z');
  if (!Number.isFinite(t)) return '—';
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 45) return 'همین الان';
  if (s < 3600) return faNum(Math.round(s / 60)) + ' دقیقه پیش';
  if (s < 86400) return faNum(Math.round(s / 3600)) + ' ساعت پیش';
  if (s < 86400 * 30) return faNum(Math.round(s / 86400)) + ' روز پیش';
  return new Date(t).toLocaleDateString('fa-IR');
}

export const hueOf = id => (Math.imul(Math.abs(+id || 0) + 7, 2654435761) >>> 0) % 360;
export function initials(name) {
  const p = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (!p.length) return '؟';
  return p.length === 1 ? [...p[0]].slice(0, 2).join('') : [...p[0]][0] + '‌' + [...p[p.length - 1]][0];
}

// شماره‌ی صفحه از ورودی کاربر (ارقام فارسی/عربی پذیرفته می‌شود)؛ null اگر نامعتبر
export function parsePage(v, max) {
  const n = parseInt(toEn(v).replace(/[^\d]/g, ''), 10);
  if (!Number.isFinite(n) || n < 1) return null;
  return max ? Math.min(n, max) : n;
}

// ───────── مسیریابی زیرمسیر: «#m:study_space/room/12» ─────────
// ورودی: رشته‌ی بعد از «m:study_space/» (می‌تواند خالی باشد). خروجی: {view, id?, token?, tab?}
export function parseSub(sub) {
  const p = String(sub || '').split('/').filter(Boolean).map(decodeURIComponent);
  const [a, b, c] = p;
  if (!a || a === 'home') return { view: 'home' };
  if (a === 'rooms') return { view: 'rooms' };
  if (a === 'room' && /^\d{1,9}$/.test(b || '')) return { view: 'room', id: +b };
  if (a === 'join' && /^[\w-]{16,128}$/.test(b || '')) return { view: 'join', token: b };
  if (a === 'library') return { view: 'library' };
  if (a === 'dashboard') return { view: 'dashboard' };
  if (a === 'admin') return { view: 'admin', tab: ['overview', 'rooms', 'users', 'reports', 'files', 'settings', 'activity', 'health'].includes(b) ? b : 'overview', id: /^\d+$/.test(c || '') ? +c : undefined };
  return { view: 'home' };
}
export const subHref = (...parts) => '#m:study_space' + (parts.length ? '/' + parts.map(encodeURIComponent).join('/') : '');

// کوئری فهرست اتاق‌ها از وضعیت فیلترها؛ فقط مقدارهای معنادار فرستاده می‌شوند
export function roomQuery(f = {}) {
  const q = new URLSearchParams();
  const s = String(f.q || '').trim();
  if (s) q.set('q', s.slice(0, 80));
  if (f.category) q.set('category', f.category);
  if (['public', 'private', 'unlisted'].includes(f.visibility)) q.set('visibility', f.visibility);
  if (f.mine) q.set('mine', 'true');
  if (f.saved) q.set('saved', 'true');
  if (f.has_space) q.set('has_space', 'true');
  if (f.live) q.set('live', 'true');
  if (+f.min_members > 0) q.set('min_members', String(Math.min(500, +f.min_members | 0)));
  if (+f.max_members > 0) q.set('max_members', String(Math.min(500, +f.max_members | 0)));
  if (['recent', 'members', 'new'].includes(f.sort)) q.set('sort', f.sort);
  q.set('limit', String(Math.max(1, Math.min(50, f.limit || 24))));
  q.set('offset', String(Math.max(0, f.offset | 0)));
  return q;
}

// آمار روزانه → آرایه‌ی N روز آخر با صفر برای روزهای خالی (تاریخ‌ها ISO محلی)
export function dailySeries(daily, days = 14, today = new Date()) {
  const by = new Map((daily || []).map(d => [d.date, d.minutes]));
  const out = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - i));
    const k = d.toISOString().slice(0, 10);
    out.push({ date: k, minutes: by.get(k) || 0 });
  }
  const max = Math.max(1, ...out.map(x => x.minutes));
  return out.map(x => ({ ...x, pct: x.minutes ? Math.max(6, Math.round(100 * x.minutes / max)) : 0 }));
}

// ───────── نشانک‌های شخصی (روی همین دستگاه، به‌ازای کاربر و کتاب) ─────────
export const MAX_MARKS = 300, MAX_NOTE = 300;
const okPage = p => Number.isInteger(p) && p >= 1 && p <= 100000;
const cleanNote = t => String(t ?? '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f‪-‮⁦-⁩]/g, '').slice(0, MAX_NOTE);
// store = {get(): object, set(object)}
export function createMarks(store) {
  const read = () => { const o = store.get(); return o && typeof o === 'object' && !Array.isArray(o) ? o : {}; };
  const has = p => okPage(+p) && Object.prototype.hasOwnProperty.call(read(), String(p));
  const list = () => Object.keys(read()).map(Number).filter(okPage).sort((a, b) => a - b)
    .map(p => ({ page: p, note: cleanNote(read()[p]?.n), t: +read()[p]?.t || 0 }));
  function toggle(p) {
    p = +p; if (!okPage(p)) return false;
    const o = read();
    if (has(p)) { delete o[p]; store.set(o); return false; }
    if (Object.keys(o).length >= MAX_MARKS) return false;
    o[p] = { n: '', t: Date.now() }; store.set(o); return true;
  }
  function setNote(p, text) {
    p = +p; if (!okPage(p)) return false;
    const o = read();
    if (!has(p) && Object.keys(o).length >= MAX_MARKS) return false;
    o[p] = { n: cleanNote(text), t: Date.now() }; store.set(o); return true;
  }
  const remove = p => { const o = read(); if (!has(p)) return false; delete o[p]; store.set(o); return true; };
  return { list, has, toggle, setNote, remove, count: () => list().length };
}

// ───────── رنگ/وضعیت‌ها ─────────
export const STATE_LABEL = { reading: 'در حال مطالعه', break: 'در استراحت', away: 'خارج از جلسه', done: 'پایان جلسه' };
// وضعیت نمایشی یک عضو: اگر در جلسه‌ی تمرکز گروهی است، وضعیت تایمر؛ وگرنه وضعیت حضور
export function memberStatus(p) {
  if (!p.online) return 'away';
  if (p.timer) return p.timer;
  return p.state === 'reading' || p.state === 'break' ? p.state : 'away';
}
