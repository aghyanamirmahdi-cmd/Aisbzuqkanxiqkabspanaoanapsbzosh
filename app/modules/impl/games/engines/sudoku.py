"""سودوکو: پازل ۹×۹ از seed ساخته می‌شود؛ سرور فهرست پرکردن‌ها را بازپخش و درستی جدول نهایی را بررسی می‌کند."""
import random
from ..registry import EngineError, Evaluation, GameEngine, register

BLANKS, MAX_FILLS, MS_PER_BLANK = 45, 600, 400

CSS = """
main{width:min(96vw,380px);display:grid;gap:10px;text-align:center}
#msg{margin:0;min-height:26px}#grid{display:grid;grid-template-columns:repeat(9,1fr);direction:ltr;border:2px solid #94a3b8}
.c{aspect-ratio:1;border:1px solid #334155;background:#1e293b;color:#fff;font-size:clamp(16px,5.5vw,24px);padding:0;touch-action:manipulation}
.c.g{color:#93c5fd;font-weight:700}.c.sel{background:#475569}.c.bad{color:#f87171}
.c:nth-child(3n){border-left:2px solid #94a3b8}.c:nth-child(n+19):nth-child(-n+27),.c:nth-child(n+46):nth-child(-n+54){border-bottom:2px solid #94a3b8}
#pad{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;direction:ltr}
#pad button{padding:12px 0;border:0;border-radius:10px;background:#475569;color:#fff;font-size:18px;touch-action:manipulation}
.c:focus-visible,#pad button:focus-visible{outline:3px solid #fff;outline-offset:-2px}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">یک خانه را انتخاب کنید</p><div id="grid"></div><div id="pad"></div></main>"""

SCRIPT = r"""
(() => {
  const puzzle = GameSDK.config.puzzle || [];
  const grid = document.getElementById('grid'), msg = document.getElementById('msg'), pad = document.getElementById('pad');
  const val = puzzle.slice(), fills = []; let sel = -1, paused = false, done = false, timer = null;
  const cells = Array.from({length: 81}, (_, i) => { const b = document.createElement('button'); b.type = 'button';
    b.className = 'c' + (puzzle[i] ? ' g' : ''); b.setAttribute('aria-label', 'خانه ' + (Math.floor(i / 9) + 1) + '،' + (i % 9 + 1));
    b.addEventListener('click', () => { if (!paused && !done) { sel = i; draw(); } }); grid.append(b); return b; });
  const peers = i => { const r = Math.floor(i / 9), c = i % 9, br = r - r % 3, bc = c - c % 3, s = new Set();
    for (let k = 0; k < 9; k++) { s.add(r * 9 + k); s.add(k * 9 + c); s.add((br + Math.floor(k / 3)) * 9 + bc + k % 3); } s.delete(i); return s; };
  const bad = i => val[i] && [...peers(i)].some(p => val[p] === val[i]);
  function draw() {
    cells.forEach((b, i) => { b.textContent = val[i] || ''; b.classList.toggle('sel', i === sel); b.classList.toggle('bad', !puzzle[i] && !!bad(i)); });
    const left = val.filter(v => !v).length; if (!done) msg.textContent = left ? 'خانهٔ خالی: ' + left : 'جدول را بررسی کنید…';
  }
  function put(d) {
    if (paused || done || sel < 0 || puzzle[sel] || GameSDK.state !== 'running') return;
    val[sel] = d; fills.push([sel, d]); draw();
    if (val.every((v, i) => v && !bad(i))) { done = true; msg.textContent = 'حل شد! 🎉'; timer = setTimeout(() => GameSDK.finish({fills}), 700); }
  }
  for (let d = 1; d <= 9; d++) { const b = document.createElement('button'); b.type = 'button'; b.textContent = d; b.addEventListener('click', () => put(d)); pad.append(b); }
  const er = document.createElement('button'); er.type = 'button'; er.textContent = '⌫'; er.setAttribute('aria-label', 'پاک‌کردن'); er.addEventListener('click', () => put(0)); pad.append(er);
  addEventListener('keydown', e => { if (/^[1-9]$/.test(e.key)) put(+e.key); else if (e.key === 'Backspace' || e.key === 'Delete') put(0); });
  draw();
  GameSDK.register({ init() { GameSDK.ready(); }, pause() { paused = true; }, resume() { paused = false; }, destroy() { paused = true; clearTimeout(timer); } });
})();
"""


def _build(session):
    """(جدول کامل، پازل) — هر دو از seed؛ پازل فقط به مرورگر می‌رسد."""
    rng = random.Random(f"sudoku:{session.id}:{session.started_at.isoformat()}")

    def axis():
        bands = rng.sample(range(3), 3)
        return [b * 3 + x for b in bands for x in rng.sample(range(3), 3)]

    rows, cols, digits = axis(), axis(), rng.sample(range(1, 10), 9)
    full = [digits[(3 * (r % 3) + r // 3 + c) % 9] for r in rows for c in cols]
    puzzle = full[:]
    for i in rng.sample(range(81), BLANKS):
        puzzle[i] = 0
    return full, puzzle


def _valid(grid):
    groups = [[r * 9 + c for c in range(9)] for r in range(9)] + [[r * 9 + c for r in range(9)] for c in range(9)] + \
             [[(br * 3 + r) * 9 + bc * 3 + c for r in range(3) for c in range(3)] for br in range(3) for bc in range(3)]
    return all(sorted(grid[i] for i in g) == list(range(1, 10)) for g in groups)


def _config(session, now):
    return {"puzzle": _build(session)[1]}


def _evaluate(session, report, now, active_ms):
    fills = report.get("fills") if isinstance(report, dict) else None
    if (not isinstance(fills, list) or not BLANKS <= len(fills) <= MAX_FILLS
            or any(not isinstance(x, list) or len(x) != 2 or type(x[0]) is not int or type(x[1]) is not int
                   or not 0 <= x[0] < 81 or not 0 <= x[1] <= 9 for x in fills)):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    puzzle = _build(session)[1]
    grid = puzzle[:]
    for cell, digit in fills:
        if puzzle[cell]:
            raise EngineError("گزارش شامل تغییر خانهٔ ثابت است")
        grid[cell] = digit
    if not _valid(grid):
        raise EngineError("جدول نهایی کامل و درست نیست")
    if active_ms < MS_PER_BLANK * BLANKS:
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این جدول معتبر نیست")
    score = max(100, 1000 - active_ms // 1000)
    return Evaluation("win", score, "سودوکو حل شد!", f"امتیاز: {score} (سریع‌تر = بیشتر)")


ENGINE = register(GameEngine(
    key="sudoku", title="سودوکو", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="sudoku", name="سودوکو",
              description="جدول ۹×۹ را طوری کامل کنید که هر عدد در هر سطر، ستون و مربع ۳×۳ فقط یک‌بار بیاید.",
              instructions="یک خانهٔ خالی را انتخاب و عدد را از صفحه‌کلید زیر جدول وارد کنید. خانه‌های آبی ثابت‌اند و عدد تکراری قرمز می‌شود. وقتی جدول کامل و درست شد، بازی تمام می‌شود؛ سریع‌تر = امتیاز بیشتر.",
              category="منطق و استراتژی", display_order=70),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
