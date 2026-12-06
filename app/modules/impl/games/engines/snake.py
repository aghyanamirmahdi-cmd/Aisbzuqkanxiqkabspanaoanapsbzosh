"""مار (Snake): صفحهٔ ۱۰×۱۰؛ سرور فهرست جهت‌های هر تیک را بازپخش و نتیجه را خودش تعیین می‌کند."""
import random
from ..registry import EngineError, Evaluation, GameEngine, register

N, TARGET, TICK_MS = 10, 10, 220
DIRS = [(-1, 0), (0, 1), (1, 0), (0, -1)]      # بالا، راست، پایین، چپ
START = [54, 53, 52]                           # سر اول؛ جهت اولیه: راست
MAX_TICKS = 400

CSS = """
main{width:min(94vw,360px);display:grid;gap:10px;text-align:center}
#msg{margin:0;min-height:26px}#grid{display:grid;grid-template-columns:repeat(10,1fr);gap:2px;direction:ltr;touch-action:none}
.c{aspect-ratio:1;border-radius:4px;background:#1e293b}.c.s{background:#22c55e}.c.h{background:#86efac}.c.f{background:#ef4444;border-radius:50%}
#pad{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;direction:ltr}
#pad button{padding:12px;border:0;border-radius:10px;background:#475569;color:#fff;font-size:20px;touch-action:manipulation}
#pad button:focus-visible{outline:3px solid #fff}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">غذا: ۰ از ۱۰</p><div id="grid"></div>
<div id="pad"><span></span><button type="button" data-d="0" aria-label="بالا">▲</button><span></span>
<button type="button" data-d="3" aria-label="چپ">◀</button><button type="button" data-d="2" aria-label="پایین">▼</button><button type="button" data-d="1" aria-label="راست">▶</button></div></main>"""

SCRIPT = r"""
(() => {
  const N = 10, TARGET = 10, TICK = 220, D = [[-1,0],[0,1],[1,0],[0,-1]];
  const order = GameSDK.config.order || [];
  const grid = document.getElementById('grid'), msg = document.getElementById('msg');
  const cells = Array.from({length: N * N}, () => { const d = document.createElement('div'); d.className = 'c'; grid.append(d); return d; });
  let snake = [54, 53, 52], dir = 1, want = null, ptr = 0, food = -1, eaten = 0, over = false, paused = false, timer = null;
  const dirs = [];
  function placeFood() {
    while (ptr < order.length && snake.includes(order[ptr])) ptr++;
    food = ptr < order.length ? order[ptr++] : -1;
  }
  function draw() {
    cells.forEach(c => c.className = 'c');
    snake.forEach((x, i) => cells[x].className = 'c ' + (i ? 's' : 'h'));
    if (food >= 0) cells[food].className = 'c f';
    msg.textContent = 'غذا: ' + eaten + ' از ' + TARGET;
  }
  function end(text) { over = true; clearInterval(timer); msg.textContent = text; setTimeout(() => GameSDK.finish({dirs}), 700); }
  function tick() {
    if (over || paused) return;
    let d = want === null ? dir : want; want = null;
    if (d === (dir + 2) % 4) d = dir;
    dirs.push(d); dir = d;
    const r = Math.floor(snake[0] / N) + D[d][0], c = snake[0] % N + D[d][1];
    if (r < 0 || r >= N || c < 0 || c >= N) return end('به دیوار خوردید');
    const n = r * N + c, grow = n === food;
    if (snake.slice(0, grow ? snake.length : -1).includes(n)) return end('به خودتان خوردید');
    snake.unshift(n); if (!grow) snake.pop();
    if (grow) { eaten++; if (eaten >= TARGET) { draw(); return end('برنده شدید! 🎉'); } placeFood(); }
    draw();
  }
  const turn = d => { if (!over && !paused && GameSDK.state === 'running') want = d; };
  document.querySelectorAll('#pad button').forEach(b => b.addEventListener('click', () => turn(+b.dataset.d)));
  addEventListener('keydown', e => { const k = {ArrowUp:0, ArrowRight:1, ArrowDown:2, ArrowLeft:3}[e.key]; if (k !== undefined) { e.preventDefault(); turn(k); } });
  let sx = 0, sy = 0;
  grid.addEventListener('touchstart', e => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, {passive: true});
  grid.addEventListener('touchend', e => { const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 20) return;
    turn(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 1 : 3) : (dy > 0 ? 2 : 0)); }, {passive: true});
  placeFood(); draw();
  GameSDK.register({
    init() { GameSDK.ready(); timer = setInterval(tick, TICK); },
    pause() { paused = true; }, resume() { paused = false; },
    destroy() { over = true; clearInterval(timer); },
  });
})();
"""


def _order(session):
    rng = random.Random(f"snake:{session.id}:{session.started_at.isoformat()}")
    cells = [i for i in range(N * N) if i not in START]
    rng.shuffle(cells)
    return cells


def _play(order, dirs):
    """بازپخش؛ خروجی ('win'|'loss'|'incomplete', تعداد غذای خورده‌شده)."""
    snake, direction, ptr, eaten = list(START), 1, 0, 0

    def next_food():
        nonlocal ptr
        while ptr < len(order) and order[ptr] in snake:
            ptr += 1
        ptr += 1
        return order[ptr - 1] if ptr <= len(order) else -1

    food = next_food()
    for index, d in enumerate(dirs):
        if d == (direction + 2) % 4:
            d = direction
        direction = d
        r, c = divmod(snake[0], N)
        r, c = r + DIRS[d][0], c + DIRS[d][1]
        last = index == len(dirs) - 1
        if not (0 <= r < N and 0 <= c < N) or (r * N + c) in (snake if food == r * N + c else snake[:-1]):
            if not last:
                raise EngineError("گزارش شامل حرکت پس از پایان بازی است")
            return "loss", eaten
        cell = r * N + c
        grow = cell == food
        snake.insert(0, cell)
        if not grow:
            snake.pop()
        else:
            eaten += 1
            if eaten >= TARGET:
                if not last:
                    raise EngineError("گزارش شامل حرکت پس از پایان بازی است")
                return "win", eaten
            food = next_food()
    return "incomplete", eaten


def _config(session, now):
    return {"order": _order(session)}


def _evaluate(session, report, now, active_ms):
    dirs = report.get("dirs") if isinstance(report, dict) else None
    if not isinstance(dirs, list) or not 1 <= len(dirs) <= MAX_TICKS or any(type(x) is not int or not 0 <= x <= 3 for x in dirs):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    state, eaten = _play(_order(session), dirs)
    if active_ms < (TICK_MS - 40) * len(dirs):
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    if state == "incomplete":
        raise EngineError("بازی کامل نشده است")
    if state == "loss":
        return Evaluation("loss", eaten * 10, "بازی تمام شد", f"{eaten} غذا خوردید؛ امتیاز: {eaten * 10}")
    score = max(100, 1000 - (active_ms // 1000) * 5)
    return Evaluation("win", score, "برنده شدید!", f"امتیاز: {score} (سریع‌تر = بیشتر)")


ENGINE = register(GameEngine(
    key="snake", title="مار (Snake)", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="snake", name="مار",
              description="مار را هدایت کنید، غذاها را بخورید و به دیوار یا خودتان نخورید.",
              instructions="با دکمه‌های جهت، کشیدن انگشت روی صفحه یا کلیدهای جهت‌دار مار را بچرخانید. ۱۰ غذا بخورید تا ببرید؛ سریع‌تر = امتیاز بیشتر. برخورد با دیوار یا بدن، بازی را تمام می‌کند و ۱۰ امتیاز به‌ازای هر غذا می‌گیرید.",
              category="سرعت و تمرکز", display_order=60),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
