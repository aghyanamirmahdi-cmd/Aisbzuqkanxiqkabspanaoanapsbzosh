// اجرا: node --test tests/live-core.test.js
const test = require('node:test'), assert = require('node:assert');
const L = require('../app/static/study-space/live-core.js');
const win = {};

test('fromFrame: فقط از همان iframe و با شکل درست', () => {
  const ok = { source: win, data: { ss: 'snap', h: 'abc1', html: '<p>x</p>', vw: 390, vh: 700, sy: 5, dh: 900 } };
  assert.deepStrictEqual(L.fromFrame(ok, win), { type: 'snap', h: 'abc1', html: '<p>x</p>', vw: 390, vh: 700, sy: 5, dh: 900 });
  assert.strictEqual(L.fromFrame({ ...ok, source: {} }, win), null);                 // منبع دیگر
  assert.strictEqual(L.fromFrame({ source: win, data: { rr: 'snap' } }, win), null);  // پروتکل قدیمی/ناشناس
  for (const bad of [{ h: 'BAD!' }, { html: '' }, { html: 'a'.repeat(L.SNAP_MAX + 1) }, { h: 5 }])
    assert.strictEqual(L.fromFrame({ source: win, data: { ss: 'snap', h: 'a', html: 'x', ...bad } }, win), null);
});

test('fromFrame: نتیجه‌ی تست اعتبارسنجی می‌شود', () => {
  const r = (d) => L.fromFrame({ source: win, data: { ss: 'result', ...d } }, win);
  assert.deepStrictEqual(r({ correct: 7, total: 9, seconds: 120 }), { type: 'result', correct: 7, total: 9, seconds: 120 });
  for (const bad of [{ correct: 10, total: 9, seconds: 1 }, { correct: -1, total: 9, seconds: 1 }, { correct: 1, total: 0, seconds: 1 },
    { correct: 1.5, total: 9, seconds: 1 }, { correct: 1, total: 9, seconds: 999999 }, { correct: '1', total: 9, seconds: 1 }])
    assert.strictEqual(r(bad), null);
  assert.deepStrictEqual(L.watchCommand(1), { ss: 'watch', on: true });
});

test('clock: کمترین RTT برنده است و اختلاف ساعت جبران می‌شود', () => {
  const c = L.createClock();
  assert.strictEqual(c.sample(100, 90, 5), false);              // recv < sent
  c.sample(1000, 1400, 51_000);                                  // rtt 400
  c.sample(2000, 2020, 52_010 + 5);                              // rtt 20 ⇒ offset = 52015-2010 = 50005
  c.sample(3000, 3500, 99_999);                                  // rtt بزرگ‌تر نادیده
  assert.strictEqual(c.rtt(), 20);
  assert.strictEqual(c.now(10_000), 60_005);
});

test('timer display: شمارش معکوس محلی، مکث، و expired', () => {
  const d = L.createTimerDisplay();
  d.update({ phase: 'focus', paused: false, left: 100, key: '1:focus', cycle: 1, cycles: 4 }, 1000);
  assert.strictEqual(d.view(31_000).left, 70);
  assert.strictEqual(d.view(200_000).expired, true);
  d.update({ phase: 'focus', paused: true, left: 100, key: '1:focus:p' }, 1000);
  assert.strictEqual(d.view(999_999).left, 100);                // در مکث ثابت می‌ماند
  assert.strictEqual(L.createTimerDisplay().view().phase, 'idle');
});

test('fmt و phaseChanged', () => {
  assert.strictEqual(L.fmt(125, false), '02:05');
  assert.strictEqual(L.fmt(3725, false), '1:02:05');
  assert.strictEqual(L.fmt(65), '۰۱:۰۵');
  assert.strictEqual(L.phaseChanged({ key: '1:focus', phase: 'focus' }, { key: '1:focus', phase: 'focus' }), null);
  assert.deepStrictEqual(L.phaseChanged({ key: '1:focus', phase: 'focus' }, { key: '1:short', phase: 'short' }),
    { from: 'focus', to: 'short', finished: false });
  assert.strictEqual(L.phaseChanged({ key: '2:focus', phase: 'focus' }, { key: '2:done', phase: 'done' }).finished, true);
});

test('nextDelay: رویداد سریع‌تر، تب پنهان کندتر، خطا backoff', () => {
  assert.strictEqual(L.nextDelay({ next_in: 3 }), 3000);
  assert.strictEqual(L.nextDelay({ next_in: 3 }, { hidden: true }), 15000);
  assert.strictEqual(L.nextDelay({ more: true, next_in: 1 }), 500);
  assert.strictEqual(L.nextDelay(null, { errors: 1 }), 4000);
  assert.strictEqual(L.nextDelay(null, { errors: 99 }), 60000);
  assert.strictEqual(L.nextDelay({}), 6000);
});

test('follow: اختیاری است و ورق‌زدن دستی آن را خاموش می‌کند', () => {
  const f = L.createFollow();
  assert.deepStrictEqual(f.onState({ host_page: 5 }), {});          // دنبال نمی‌کند ⇒ جابه‌جایی نیست
  assert.deepStrictEqual(f.navigated(2, false), {});
  assert.deepStrictEqual(f.set(true), { goto: 5 });                 // با رضایت: برو به صفحه‌ی میزبان
  assert.deepStrictEqual(f.navigated(5, true), {});
  assert.deepStrictEqual(f.onState({ host_page: 8 }), { goto: 8 });
  assert.deepStrictEqual(f.navigated(3, false), { follow: false });  // ورق دستی
  assert.deepStrictEqual(f.onState({ host_page: 9 }), {});
  assert.deepStrictEqual(f.onState({ host_page: 0 }), {});           // مقدار نامعتبر
});
