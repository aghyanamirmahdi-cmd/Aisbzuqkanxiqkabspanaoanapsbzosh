// تست منطق جاوااسکریپت «مول‌زنی» در DOM شبیه‌سازی‌شده با ساعت جعلی (بدون مرورگر).
// استفاده: node js_whack_a_mole_harness.js <sdk.js> <game.js> <config.json> <scenario>
// خروجی: یک خط JSON {posted, T0, Tend, ...}. pytest همین گزارش را به ارزیاب سمت سرور می‌دهد.
const fs = require('fs');
const [sdkPath, gamePath, cfgPath, scenario] = process.argv.slice(2);
const sdk = fs.readFileSync(sdkPath, 'utf8'), game = fs.readFileSync(gamePath, 'utf8');
const config = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));

let T = 1000; const timers = []; let rafs = [], rafId = 0, tid = 0;
global.performance = { now: () => T };
global.setTimeout = (f, ms = 0) => { const t = { id: ++tid, at: T + ms, f, every: 0 }; timers.push(t); return t.id; };
global.setInterval = (f, ms) => { const t = { id: ++tid, at: T + ms, f, every: ms }; timers.push(t); return t.id; };
global.clearTimeout = global.clearInterval = id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); };
global.requestAnimationFrame = cb => { rafs.push({ id: ++rafId, cb }); return rafId; };
global.cancelAnimationFrame = id => { rafs = rafs.filter(r => r.id !== id); };

class El {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.cls = new Set(); this.listeners = {}; this.dataset = {};
    this.textContent = ''; this.hidden = false; this.disabled = false; this.offsetWidth = 0; this._q = {};
    this.classList = { add: c => this.cls.add(c), remove: (...c) => c.forEach(x => this.cls.delete(x)), contains: c => this.cls.has(c),
      toggle: (c, on) => { (on === undefined ? !this.cls.has(c) : on) ? this.cls.add(c) : this.cls.delete(c); } }; }
  set className(v) { this.cls = new Set(String(v).split(' ').filter(Boolean)); }
  set innerHTML(v) { this._q = {}; }
  setAttribute(k, v) { this.attrs[k] = v; }
  append(...c) { this.children.push(...c); }
  replaceChildren(...c) { this.children = c; }
  addEventListener(e, f) { this.listeners[e] = f; }
  querySelector(sel) { return this._q[sel] || (this._q[sel] = new El('span')); }
  closest(sel) { return sel === '.hole' && this.cls.has('hole') ? this : null; }
  dispatch(type, extra = {}) { this.listeners[type] && this.listeners[type]({ target: this, preventDefault() {}, key: '', ...extra }); }
}
const byId = {};
for (const id of ['board', 'msg', 'over', 'go', 'time', 'timebox', 'score', 'hits', 'otitle', 'otext']) byId[id] = new El('div');
global.document = { body: { dataset: { config: JSON.stringify(config) } }, documentElement: { dataset: {} },
  getElementById: id => byId[id], createElement: t => new El(t) };
global.window = global;
global.Image = class { constructor() { this.cls = new Set(); } set src(v) { this._s = v; setTimeout(() => this.onload && this.onload(), 0); } get src() { return this._s; } decode() { return Promise.resolve(); } };
const posted = []; global.parent = { postMessage: m => posted.push({ ...m, at: T }) };
const listeners = {}; global.addEventListener = (e, f) => { listeners[e] = f; };
(0, eval)(sdk); (0, eval)(game);
const send = (type) => listeners.message({ source: global.parent, data: { channel: 'games-v1', nonce: 'n'.repeat(20), type } });

function step(dt) {
  T += dt;
  for (;;) { const due = timers.filter(t => t.at <= T).sort((a, b) => a.at - b.at)[0]; if (!due) break;
    if (due.every) due.at += due.every; else timers.splice(timers.indexOf(due), 1); due.f(); }
  const r = rafs; rafs = []; r.forEach(x => x.cb(T));
}
const advanceTo = abs => { while (T < abs) step(Math.min(16, abs - T)); };
const holes = () => byId.board.children;
const tap = h => byId.board.dispatch('pointerdown', { target: holes()[h] });   // رویداد روی board با target=سوراخ (delegation)
const isUp = h => holes()[h].querySelector('.pop').cls.has('up');
const finishes = () => posted.filter(m => m.type === 'game:finish');

(async () => {
  assertEq(holes().length, 9, '9 holes rendered');
  send('game:init'); for (let i = 0; i < 6; i++) { step(1); await new Promise(r => setImmediate(r)); }
  assertEq(posted.some(m => m.type === 'game:ready'), true, 'ready after preload');
  tap(0); byId.go.dispatch('click'); // اولی بی‌اثر است (قبل از شروع)؛ دومی بازی را شروع می‌کند
  const T0 = T, S = config.spawns, out = { early_taps: 0 };
  const at = (t, h) => { advanceTo(T0 + t); tap(h); };
  if (scenario === 'perfect' || scenario === 'duplicates') {
    for (const [t, h] of S) { at(t + 150, h); if (scenario === 'duplicates') { at(t + 200, h); at(t + 260, h); } }
  } else if (scenario === 'empty') {
    for (let t = 0; t < 91000; t += 50) {
      const h = (t / 50) % 9;
      if (!S.some(s => s[1] === h && t >= s[0] - 100 && t <= s[0] + s[3] + 500)) at(t, h);
    }
  } else if (scenario === 'pause') {
    const mid = S.filter(s => s[0] < 40000);
    for (const [t, h] of mid) at(t + 150, h);
    advanceTo(T0 + 41000); send('game:pause'); const pa = T; advanceTo(T + 30000); send('game:resume'); out.paused_ms = T - pa;
    for (const [t, h] of S.filter(s => s[0] >= 42000)) at(t + 150 + out.paused_ms, h);
  } else if (scenario === 'slow') {
    while (!finishes().length && T < T0 + 100000) { step(700); for (let h = 0; h < 9; h++) if (isUp(h)) tap(h); }
  } else if (scenario === 'spam') {
    // بازیکن بی‌وقفه همهٔ سوراخ‌ها را می‌زند؛ فقط هدف‌های ظاهرشده می‌توانند امتیاز بدهند
    while (!finishes().length && T < T0 + 100000) { step(25); for (let h = 0; h < 9; h++) tap(h); }
  }
  advanceTo(T0 + 91000 + (out.paused_ms || 0));
  out.Tend = T; out.T0 = T0;
  const nFinish = finishes().length;
  for (let h = 0; h < 9; h++) tap(h); advanceTo(T + 500);          // پس از پایان: نباید چیزی ثبت شود
  out.finish_count = nFinish; out.finish_count_after = finishes().length;
  out.report = nFinish ? finishes()[0].report : null;
  out.local_score = byId.score.textContent; out.local_hits = byId.hits.textContent;
  out.time_text = byId.time.textContent; out.overlay_hidden = byId.over.hidden;
  out.finish_at = nFinish ? finishes()[0].at - T0 : null;
  console.log(JSON.stringify(out));
})();
function assertEq(a, b, m) { if (a !== b) { console.error('FAIL:', m, a, b); process.exit(1); } }
