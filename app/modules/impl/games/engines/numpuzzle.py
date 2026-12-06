import random
from ..registry import EngineError, Evaluation, GameEngine, register

SOLVED = [1, 2, 3, 4, 5, 6, 7, 8, 0]

CSS = """
main{width:min(92vw,340px);display:grid;gap:12px;text-align:center}
#msg{margin:0;min-height:26px}
#grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;direction:ltr}
.t{aspect-ratio:1;border:0;border-radius:12px;background:#1d4ed8;color:#fff;font-size:clamp(28px,10vw,46px);font-weight:700;cursor:pointer;touch-action:manipulation}
.t.blank{background:transparent;cursor:default}.t:focus-visible{outline:3px solid #fff;outline-offset:2px}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">حرکات: ۰</p><div id="grid"></div></main>"""

SCRIPT = r"""
(() => {
  const board = (GameSDK.config.board || []).slice(), moves = [];
  const grid = document.getElementById('grid'), msg = document.getElementById('msg');
  let paused = false, timer = null;
  const adj = (a, b) => Math.abs(Math.floor(a / 3) - Math.floor(b / 3)) + Math.abs((a % 3) - (b % 3)) === 1;
  const solved = () => board.every((v, i) => v === (i === 8 ? 0 : i + 1));
  const cells = board.map((_, i) => {
    const b = document.createElement('button'); b.type = 'button';
    b.addEventListener('click', () => tap(i)); grid.append(b); return b;
  });
  function draw() { cells.forEach((c, i) => { c.textContent = board[i] || ''; c.className = 't' + (board[i] ? '' : ' blank'); c.setAttribute('aria-label', board[i] ? 'قطعه ' + board[i] : 'خانهٔ خالی'); }); }
  function tap(i) {
    if (paused || GameSDK.state !== 'running' || timer) return;
    const blank = board.indexOf(0);
    if (!board[i] || !adj(i, blank)) return;
    board[blank] = board[i]; board[i] = 0; moves.push(i); msg.textContent = 'حرکات: ' + moves.length; draw();
    if (solved()) timer = setTimeout(() => GameSDK.finish({moves}), 500);
  }
  draw();
  GameSDK.register({
    init() { GameSDK.ready(); },
    pause() { paused = true; },
    resume() { paused = false; },
    destroy() { paused = true; clearTimeout(timer); },
  });
})();
"""


def _adjacent(a, b):
    return abs(a // 3 - b // 3) + abs(a % 3 - b % 3) == 1


def _board(session):
    rng = random.Random(f"numpuzzle:{session.id}:{session.started_at.isoformat()}")
    board, blank = SOLVED[:], 8
    for _ in range(80):  # حرکت‌های تصادفی از حالت حل‌شده؛ همیشه قابل‌حل است
        nxt = rng.choice([i for i in range(9) if _adjacent(i, blank)])
        board[blank], board[nxt], blank = board[nxt], 0, nxt
    if board == SOLVED:  # بسیار نادر: یک حرکت قانونی انجام می‌دهیم
        board[8], board[7] = board[7], 0
    return board


def _config(session, now):
    return {"board": _board(session)}


def _evaluate(session, report, now, active_ms):
    moves = report.get("moves") if isinstance(report, dict) else None
    if not isinstance(moves, list) or not 1 <= len(moves) <= 500 or any(type(x) is not int or not 0 <= x <= 8 for x in moves):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    board = _board(session)
    for cell in moves:
        blank = board.index(0)
        if not board[cell] or not _adjacent(cell, blank):
            raise EngineError("گزارش شامل حرکت نامعتبر است")
        board[blank], board[cell] = board[cell], 0
    if board != SOLVED:
        raise EngineError("پازل حل نشده است")
    if active_ms < 120 * len(moves):
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    score = max(100, 1000 - 5 * len(moves))
    return Evaluation("completed", score, "پازل حل شد!", f"{len(moves)} حرکت · امتیاز {score}")


ENGINE = register(GameEngine(
    key="numpuzzle", title="پازل عددی", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="number-puzzle", name="پازل عددی",
              description="قطعه‌های ۱ تا ۸ را با کمترین حرکت مرتب کنید.",
              instructions="قطعه‌های کنار خانهٔ خالی را لمس کنید تا جابه‌جا شوند. هدف چیدن اعداد از ۱ تا ۸ به‌ترتیب است؛ حرکت کمتر امتیاز بیشتر دارد.",
              category="منطق و استراتژی", display_order=40),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
