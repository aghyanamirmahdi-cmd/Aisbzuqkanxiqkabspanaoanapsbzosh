"""۲۰۴۸: صفحهٔ ۴×۴؛ ظهور کاشی‌ها از seed ساخته می‌شود و سرور فهرست حرکت‌ها را بازپخش و امتیاز را خودش می‌شمارد."""
import random
from ..registry import EngineError, Evaluation, GameEngine, register

N, MAX_MOVES, MS_PER_MOVE = 4, 3000, 80
WIN_TILE = 2048

CSS = """
main{width:min(94vw,360px);display:grid;gap:10px;text-align:center}
#msg{margin:0;min-height:26px}#grid{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;direction:ltr;touch-action:none;background:#0f172a;padding:6px;border-radius:12px}
.c{aspect-ratio:1;border-radius:8px;background:#1e293b;display:grid;place-items:center;font-weight:700;font-size:clamp(18px,7vw,30px);color:#0f172a}
.c[data-v="2"]{background:#e2e8f0}.c[data-v="4"]{background:#fde68a}.c[data-v="8"]{background:#fdba74}.c[data-v="16"]{background:#fb923c}
.c[data-v="32"]{background:#f87171}.c[data-v="64"]{background:#ef4444;color:#fff}.c[data-v="128"]{background:#a3e635}.c[data-v="256"]{background:#4ade80}
.c[data-v="512"]{background:#2dd4bf}.c[data-v="1024"]{background:#38bdf8}.c[data-v="2048"]{background:#a78bfa;color:#fff}.c[data-v="4096"]{background:#f472b6;color:#fff}
#pad{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;direction:ltr}
#pad button,#done{padding:12px;border:0;border-radius:10px;background:#475569;color:#fff;font:inherit;font-size:18px;touch-action:manipulation}
#pad button:focus-visible,#done:focus-visible{outline:3px solid #fff}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">امتیاز: ۰</p><div id="grid"></div>
<div id="pad"><span></span><button type="button" data-d="0" aria-label="بالا">▲</button><span></span>
<button type="button" data-d="3" aria-label="چپ">◀</button><button type="button" data-d="2" aria-label="پایین">▼</button><button type="button" data-d="1" aria-label="راست">▶</button></div>
<button id="done" type="button">پایان و ثبت امتیاز</button></main>"""

SCRIPT = r"""
(() => {
  const N = 4, cfg = GameSDK.config, rnd = cfg.rnd || [], vals = cfg.vals || [];
  const grid = document.getElementById('grid'), msg = document.getElementById('msg'), doneBtn = document.getElementById('done');
  const cells = Array.from({length: 16}, () => { const d = document.createElement('div'); d.className = 'c'; grid.append(d); return d; });
  const board = Array(16).fill(0), moves = []; let score = 0, spawnIdx = 0, over = false, paused = false, timer = null;
  function spawn() {
    const empty = board.flatMap((v, i) => v ? [] : [i]); if (!empty.length || spawnIdx >= rnd.length) return;
    board[empty[rnd[spawnIdx] % empty.length]] = vals[spawnIdx]; spawnIdx++;
  }
  function slide(line) {
    const t = line.filter(Boolean), out = []; let gained = 0;
    for (let i = 0; i < t.length; i++) { if (t[i + 1] === t[i]) { out.push(t[i] * 2); gained += t[i] * 2; i++; } else out.push(t[i]); }
    while (out.length < N) out.push(0); return [out, gained];
  }
  const idx = (d, line, k) => d === 3 ? line * N + k : d === 1 ? line * N + N - 1 - k : d === 0 ? k * N + line : (N - 1 - k) * N + line;
  function move(d) {
    let changed = false, gain = 0; const next = board.slice();
    for (let line = 0; line < N; line++) {
      const src = Array.from({length: N}, (_, k) => board[idx(d, line, k)]), [res, g] = slide(src); gain += g;
      res.forEach((v, k) => { if (next[idx(d, line, k)] !== v) changed = true; next[idx(d, line, k)] = v; });
    }
    if (!changed) return false;
    next.forEach((v, i) => board[i] = v); score += gain; moves.push(d); spawn(); return true;
  }
  const canMove = () => board.some((v, i) => !v || (i % N < N - 1 && v === board[i + 1]) || (i < 12 && v === board[i + N]));
  function draw() {
    cells.forEach((c, i) => { c.textContent = board[i] || ''; if (board[i]) c.dataset.v = board[i]; else delete c.dataset.v; });
    if (!over) msg.textContent = 'امتیاز: ' + score;
  }
  function finish(text) { if (over) return; over = true; msg.textContent = text + ' امتیاز: ' + score; timer = setTimeout(() => GameSDK.finish({moves}), 600); }
  function turn(d) {
    if (over || paused || GameSDK.state !== 'running') return;
    if (move(d)) { draw(); if (board.some(v => v >= 2048)) finish('به ۲۰۴۸ رسیدید! 🎉'); else if (!canMove()) finish('حرکتی باقی نمانده.'); }
  }
  document.querySelectorAll('#pad button').forEach(b => b.addEventListener('click', () => turn(+b.dataset.d)));
  addEventListener('keydown', e => { const k = {ArrowUp:0, ArrowRight:1, ArrowDown:2, ArrowLeft:3}[e.key]; if (k !== undefined) { e.preventDefault(); turn(k); } });
  let sx = 0, sy = 0;
  grid.addEventListener('touchstart', e => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, {passive: true});
  grid.addEventListener('touchend', e => { const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 20) return; turn(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 1 : 3) : (dy > 0 ? 2 : 0)); }, {passive: true});
  doneBtn.addEventListener('click', () => { if (!paused && moves.length && GameSDK.state === 'running') finish('بازی پایان یافت.'); });
  spawn(); spawn(); draw();
  GameSDK.register({ init() { GameSDK.ready(); }, pause() { paused = true; }, resume() { paused = false; }, destroy() { over = true; clearTimeout(timer); } });
})();
"""


def _stream(session):
    rng = random.Random(f"g2048:{session.id}:{session.started_at.isoformat()}")
    n = MAX_MOVES + 2
    return [rng.randrange(1_000_000) for _ in range(n)], [4 if rng.random() < 0.1 else 2 for _ in range(n)]


def _slide(line):
    t = [x for x in line if x]
    out, gained, i = [], 0, 0
    while i < len(t):
        if i + 1 < len(t) and t[i] == t[i + 1]:
            out.append(t[i] * 2)
            gained += t[i] * 2
            i += 2
        else:
            out.append(t[i])
            i += 1
    return out + [0] * (N - len(out)), gained


def _idx(d, line, k):
    return (line * N + k if d == 3 else line * N + N - 1 - k if d == 1
            else k * N + line if d == 0 else (N - 1 - k) * N + line)


def _play(session, moves):
    """بازپخش؛ خروجی (امتیاز، بزرگ‌ترین کاشی، بازی تمام شد؟)."""
    rnd, vals = _stream(session)
    board, score, si = [0] * 16, 0, 0

    def spawn():
        nonlocal si
        empty = [i for i, v in enumerate(board) if not v]
        board[empty[rnd[si] % len(empty)]] = vals[si]
        si += 1

    spawn()
    spawn()
    for d in moves:
        nxt, gain = board[:], 0
        for line in range(N):
            res, g = _slide([board[_idx(d, line, k)] for k in range(N)])
            gain += g
            for k in range(N):
                nxt[_idx(d, line, k)] = res[k]
        if nxt == board:
            raise EngineError("گزارش شامل حرکت بی‌اثر است")
        board, score = nxt, score + gain
        spawn()
    return score, max(board)


def _config(session, now):
    rnd, vals = _stream(session)
    return {"rnd": rnd, "vals": vals}


def _evaluate(session, report, now, active_ms):
    moves = report.get("moves") if isinstance(report, dict) else None
    if not isinstance(moves, list) or not 1 <= len(moves) <= MAX_MOVES or any(type(x) is not int or not 0 <= x <= 3 for x in moves):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    if active_ms < MS_PER_MOVE * len(moves):
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    score, top = _play(session, moves)
    if top >= WIN_TILE:
        return Evaluation("win", score, "به ۲۰۴۸ رسیدید!", f"امتیاز: {score}")
    return Evaluation("done", score, "بازی پایان یافت", f"بزرگ‌ترین کاشی: {top} · امتیاز: {score}")


ENGINE = register(GameEngine(
    key="game2048", title="۲۰۴۸", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="game-2048", name="۲۰۴۸",
              description="کاشی‌های هم‌عدد را ادغام کنید و به ۲۰۴۸ برسید.",
              instructions="با کشیدن انگشت، کلیدهای جهت‌دار یا دکمه‌های جهت، همهٔ کاشی‌ها را حرکت دهید؛ دو کاشی هم‌عدد ادغام می‌شوند و امتیازشان به مجموع افزوده می‌شود. بازی با رسیدن به ۲۰۴۸ یا نبود حرکت تمام می‌شود، یا با «پایان و ثبت امتیاز» می‌توانید خودتان آن را ببندید.",
              category="منطق و استراتژی", display_order=80),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
