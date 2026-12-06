// harness: اجرای اسکریپت runtime در DOM جعلی؛ ورودی stdin: {config, moves}. خروجی: {board, score-text, report}
const fs = require('fs');
const {config, moves, script} = JSON.parse(fs.readFileSync(0, 'utf8'));
const mk = () => ({children: [], dataset: {}, textContent: '', className: '', append(c) { this.children.push(c); }, addEventListener(t, f) { (this.h ||= {})[t] = f; }, setAttribute() {}});
const els = {grid: mk(), msg: mk(), done: mk(), pad: mk()};
let keydown, finished = null; const created = [];
global.document = {getElementById: id => els[id], createElement: () => { const e = mk(); created.push(e); return e; },
  querySelectorAll: () => [], body: {dataset: {}}};
global.addEventListener = (t, f) => { if (t === 'keydown') keydown = f; };
global.setTimeout = f => 0; global.clearTimeout = () => {};
let impl = null;
global.GameSDK = {config, state: 'running', register: o => { impl = o; }, ready() {}, finish: r => { finished = r; }};
eval(script);
const key = ['ArrowUp', 'ArrowRight', 'ArrowDown', 'ArrowLeft'];
for (const d of moves) keydown({key: key[d], preventDefault() {}});
console.log(JSON.stringify({board: els.grid.children.map(c => +c.textContent || 0), msg: els.msg.textContent, report: finished}));
