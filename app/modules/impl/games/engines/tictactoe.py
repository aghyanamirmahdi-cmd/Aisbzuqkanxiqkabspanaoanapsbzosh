from ..registry import EngineError, Evaluation, GameEngine, register

LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
SCORE_WIN_BASE, SCORE_DRAW, SCORE_LOSS = 100, 40, 0

CSS = """
main{width:min(92vw,360px);display:grid;gap:14px;text-align:center}
#msg{margin:0;min-height:28px;font-size:18px}
#board{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;direction:ltr}
.cell{aspect-ratio:1;border:0;border-radius:14px;background:#334155;color:#fff;font-size:clamp(34px,12vw,56px);font-weight:700;cursor:pointer;touch-action:manipulation}
.cell:disabled{cursor:default}.cell[data-v="X"]{color:#60a5fa}.cell[data-v="O"]{color:#fbbf24}.cell.win{background:#15803d}
.cell:focus-visible{outline:3px solid #fff;outline-offset:2px}
"""

BODY = """<main><p id="msg" role="status" aria-live="polite">نوبت شماست (X)</p>
<div id="board" role="grid" aria-label="صفحهٔ بازی دوز"></div></main>"""

SCRIPT = r"""
(() => {
  const LINES = [[0,1,2],[3,4,5],[6,7,8],[0,3,6],[1,4,7],[2,5,8],[0,4,8],[2,4,6]];
  const boardEl = document.getElementById('board'), msg = document.getElementById('msg');
  const board = Array(9).fill(null), moves = [];
  let over = false, paused = false, aiTimer = null, endTimer = null;
  const cells = Array.from({length: 9}, (_, i) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'cell'; b.setAttribute('aria-label', 'خانه ' + (i + 1));
    b.addEventListener('click', () => humanMove(i));
    boardEl.append(b); return b;
  });
  const winnerLine = b => LINES.find(([a, c, d]) => b[a] && b[a] === b[c] && b[a] === b[d]) || null;
  const empties = () => board.flatMap((v, i) => v ? [] : [i]);
  function place(i, who) {
    board[i] = who; moves.push(i);
    cells[i].textContent = who; cells[i].dataset.v = who; cells[i].disabled = true;
  }
  function findWin(who) {
    for (const i of empties()) { board[i] = who; const line = winnerLine(board); board[i] = null; if (line) return i; }
    return -1;
  }
  function aiPick() {
    let m = findWin('O');
    if (m < 0 && Math.random() < 0.8) m = findWin('X');
    if (m >= 0) return m;
    const free = empties();
    if (board[4] === null && Math.random() < 0.7) return 4;
    const corners = [0, 2, 6, 8].filter(i => board[i] === null);
    if (corners.length && Math.random() < 0.7) return corners[Math.floor(Math.random() * corners.length)];
    return free[Math.floor(Math.random() * free.length)];
  }
  function checkEnd() {
    const line = winnerLine(board);
    if (line) {
      over = true; line.forEach(i => cells[i].classList.add('win'));
      msg.textContent = board[line[0]] === 'X' ? 'برنده شدید! 🎉' : 'این دور را باختید';
    } else if (!empties().length) { over = true; msg.textContent = 'مساوی شد'; }
    if (over) { cells.forEach(c => c.disabled = true); endTimer = setTimeout(() => GameSDK.finish({moves}), 900); }
    return over;
  }
  function scheduleAi() {
    if (over || paused) return;
    msg.textContent = 'نوبت رقیب…';
    aiTimer = setTimeout(() => {
      aiTimer = null; if (over || paused) return;
      place(aiPick(), 'O');
      if (!checkEnd()) msg.textContent = 'نوبت شماست (X)';
    }, 450);
  }
  function humanMove(i) {
    if (over || paused || aiTimer || board[i] || moves.length % 2 !== 0) return;
    place(i, 'X');
    if (!checkEnd()) scheduleAi();
  }
  GameSDK.register({
    init() { GameSDK.ready(); },
    pause() { paused = true; clearTimeout(aiTimer); aiTimer = null; },
    resume() { paused = false; if (!over && moves.length % 2 === 1) scheduleAi(); },
    destroy() { over = true; clearTimeout(aiTimer); clearTimeout(endTimer); },
  });
})();
"""


def _winner(board):
    for a, b, c in LINES:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a]
    return None


def _replay(moves):
    board = [None] * 9
    winner = None
    for index, cell in enumerate(moves):
        if winner:
            raise EngineError("گزارش بازی شامل حرکت پس از پایان بازی است")
        if board[cell]:
            raise EngineError("گزارش بازی شامل حرکت تکراری است")
        board[cell] = "X" if index % 2 == 0 else "O"
        winner = _winner(board)
    return winner


def _evaluate(session, report, now, active_ms):
    moves = (report or {}).get("moves") if isinstance(report, dict) else None
    if (not isinstance(moves, list) or not 5 <= len(moves) <= 9
            or any(type(x) is not int or not 0 <= x <= 8 for x in moves)):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    if len(set(moves)) != len(moves):
        raise EngineError("گزارش بازی شامل حرکت تکراری است")
    human_moves = (len(moves) + 1) // 2
    if active_ms < 150 * human_moves:
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    # سرور بازی را بازپخش می‌کند؛ نتیجه فقط از قواعد بازی و فهرست حرکت‌ها استخراج می‌شود.
    winner = _replay(moves)
    if winner == "X":
        score = max(SCORE_DRAW + 1, SCORE_WIN_BASE - (len(moves) - 5) * 10)
        return Evaluation("win", score, "برنده شدید!", f"امتیاز این دور: {score}")
    if winner == "O":
        return Evaluation("loss", SCORE_LOSS, "این دور را باختید", "برای دور بعد دوباره تلاش کنید")
    if len(moves) == 9:
        return Evaluation("draw", SCORE_DRAW, "مساوی شد", f"امتیاز این دور: {SCORE_DRAW}")
    raise EngineError("بازی کامل نشده است")


ENGINE = register(GameEngine(
    key="tictactoe", title="دوز (Tic-Tac-Toe)", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="tic-tac-toe", name="دوز",
              description="بازی کلاسیک دوز در برابر رقیب رایانه‌ای؛ هر چه زودتر ببرید امتیاز بیشتری می‌گیرید.",
              instructions="شما X هستید و بازی را شروع می‌کنید. با لمس هر خانهٔ خالی حرکت کنید و سه خانه را در یک ردیف کامل کنید. برد سریع‌تر امتیاز بیشتر دارد؛ مساوی ۴۰ و باخت صفر امتیاز دارد.",
              category="منطق و استراتژی", display_order=20),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT, evaluate=_evaluate,
))
