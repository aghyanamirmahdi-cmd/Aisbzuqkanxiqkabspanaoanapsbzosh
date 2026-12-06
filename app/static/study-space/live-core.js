// StudySpace S4 — هسته‌ی سمت کلاینت (بدون DOM و بدون شبکه؛ در Node هم قابل آزمون: tests/live-core.test.js).
// UI (S5) فقط این توابع را به DOM/fetch وصل می‌کند. در مرورگر: window.SSLive ؛ در Node: module.exports.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.SSLive = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  var HASH = /^[0-9a-z]{1,16}$/, SNAP_MAX = 700000;
  var isInt = function (x, a, b) { return typeof x === 'number' && isFinite(x) && Math.floor(x) === x && x >= a && x <= b; };

  // ---- ۱) اعتبارسنجی پیام‌های پل (bridge.js) — محتوای iframe کاملاً غیرقابل‌اعتماد است ----
  // e: MessageEvent؛ frameWindow: contentWindow همان iframe. پیام از هر منبع دیگری یا با شکل نادرست = null.
  function fromFrame(e, frameWindow) {
    if (!e || !frameWindow || e.source !== frameWindow) return null;
    var d = e.data;
    if (!d || typeof d !== 'object' || typeof d.ss !== 'string') return null;
    switch (d.ss) {
      case 'ready': return { type: 'ready' };
      case 'toobig': return { type: 'toobig' };
      case 'snap':
        if (typeof d.h !== 'string' || !HASH.test(d.h) || typeof d.html !== 'string' || !d.html.length || d.html.length > SNAP_MAX) return null;
        return { type: 'snap', h: d.h, html: d.html,
                 vw: isInt(d.vw, 1, 5000) ? d.vw : 390, vh: isInt(d.vh, 1, 5000) ? d.vh : 700,
                 sy: isInt(d.sy, 0, 1e7) ? d.sy : 0, dh: isInt(d.dh, 0, 1e7) ? d.dh : 0 };
      case 'result':
        // همان قواعد سرور؛ سرور دوباره اعتبارسنجی می‌کند و درصد را خودش می‌سازد
        if (!isInt(d.total, 1, 10000) || !isInt(d.correct, 0, d.total) || !isInt(d.seconds, 0, 172800)) return null;
        return { type: 'result', correct: d.correct, total: d.total, seconds: d.seconds };
      default: return null;
    }
  }
  // والد → فرزند: فقط وقتی تماشاگر هست روشن می‌شود (target '*' چون iframe sandbox مبدأ ندارد؛ فقط دستور on/off می‌فرستیم)
  function watchCommand(on) { return { ss: 'watch', on: !!on }; }

  // ---- ۲) ساعت سرور: نمونه‌ای با کمترین RTT برنده است؛ اختلاف ساعت گوشی‌ها اثری ندارد ----
  function createClock() {
    var best = null;
    return {
      // sent/recv ساعت محلی (ms) قبل/بعد از درخواست؛ serverNow = now_ms پاسخ
      sample: function (sent, recv, serverNow) {
        if (!(recv >= sent) || !(serverNow > 0)) return false;
        var rtt = recv - sent, offset = serverNow - (sent + rtt / 2);
        if (!best || rtt <= best.rtt) best = { rtt: rtt, offset: offset };
        return true;
      },
      now: function (local) { return (local == null ? Date.now() : local) + (best ? best.offset : 0); },
      ready: function () { return !!best; },
      rtt: function () { return best ? best.rtt : null; }
    };
  }

  // ---- ۳) نمایش تایمر: سرور `left` (ثانیه) و `now_ms` می‌دهد؛ کلاینت فقط شمارش معکوس محلی نشان می‌دهد ----
  function createTimerDisplay() {
    var t = null, at = 0;
    return {
      update: function (view, recvLocalMs) { t = view || null; at = recvLocalMs == null ? Date.now() : recvLocalMs; },
      view: function (localNow) {
        if (!t) return { phase: 'idle', left: 0, paused: false, key: 'idle' };
        var running = !t.paused && (t.phase === 'focus' || t.phase === 'short' || t.phase === 'long');
        var left = running ? Math.max(0, t.left - ((localNow == null ? Date.now() : localNow) - at) / 1000) : t.left;
        return { phase: t.phase, left: Math.ceil(left), paused: !!t.paused, key: t.key, cycle: t.cycle, cycles: t.cycles,
                 expired: running && left <= 0 };       // expired = باید poll فوری بگیرد تا فاز بعدی از سرور بیاید
      }
    };
  }
  function fmt(sec, fa) {
    sec = Math.max(0, Math.ceil(sec)); var h = Math.floor(sec / 3600); sec -= h * 3600;
    var m = Math.floor(sec / 60); sec -= m * 60; var p = function (n) { return (n < 10 ? '0' : '') + n; };
    var s = (h ? h + ':' : '') + p(m) + ':' + p(sec);
    return fa === false ? s : s.replace(/\d/g, function (d) { return '۰۱۲۳۴۵۶۷۸۹'.charAt(d); });
  }
  // تغییر فاز بین دو نمای متوالی ⇒ اعلان پایان جلسه/استراحت (فقط وقتی key عوض شده و فاز تازه idle نیست)
  function phaseChanged(prev, next) {
    if (!prev || !next || prev.key === next.key) return null;
    return { from: prev.phase, to: next.phase, finished: next.phase === 'done' };
  }

  // ---- ۴) سیاست فاصله‌ی polling: سریع‌تر با رویداد، کندتر در تب پنهان، backoff نمایی هنگام خطا ----
  function nextDelay(resp, o) {
    o = o || {};
    if (o.errors) return Math.min(60000, 2000 * Math.pow(2, Math.min(o.errors, 5)));
    var base = Math.max(1, Math.min(30, (resp && resp.next_in) || 6)) * 1000;
    if (o.hidden) base = Math.max(base * 4, 15000);
    if (resp && resp.more) base = 500;
    return Math.min(60000, base);
  }

  // ---- ۵) دنبال‌کردن میزبان (اختیاری): سرور صفحه‌ی کسی را عوض نمی‌کند؛ فقط خود کلاینتِ کاربرِ رضایت‌داده می‌رود ----
  function createFollow() {
    var S = { follow: false, host: 0, mine: 0 };
    return {
      set: function (on) { S.follow = !!on; return S.follow && S.host && S.host !== S.mine ? { goto: S.host } : {}; },
      onState: function (st) {                           // st = پاسخ poll.state
        if (!st || !isInt(st.host_page, 1, 100000)) return {};
        var moved = st.host_page !== S.host; S.host = st.host_page;
        return S.follow && moved && S.mine !== S.host ? { goto: S.host } : {};
      },
      // ورق‌زدن دستی دنبال‌کردن را خاموش می‌کند (مثل peek نمونه)؛ programmatic=true یعنی خودِ دنبال‌کردن
      navigated: function (page, programmatic) {
        if (!isInt(page, 1, 100000)) return {};
        S.mine = page;
        if (!programmatic && S.follow && page !== S.host) { S.follow = false; return { follow: false }; }
        return {};
      },
      view: function () { return { follow: S.follow, host: S.host, mine: S.mine }; }
    };
  }

  return { fromFrame: fromFrame, watchCommand: watchCommand, createClock: createClock, createTimerDisplay: createTimerDisplay,
           fmt: fmt, phaseChanged: phaseChanged, nextDelay: nextDelay, createFollow: createFollow, SNAP_MAX: SNAP_MAX };
});
