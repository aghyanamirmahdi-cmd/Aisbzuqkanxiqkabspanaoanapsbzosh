import random
from ..registry import EngineError, Evaluation, GameEngine, register

N, MINES = 6, 6

CSS = """
main{width:min(94vw,360px);display:grid;gap:10px;text-align:center}
#msg{margin:0;min-height:26px}#grid{display:grid;grid-template-columns:repeat(6,1fr);gap:5px;direction:ltr}
.c{aspect-ratio:1;border:0;border-radius:8px;background:#334155;color:#fff;font-size:clamp(16px,6vw,26px);font-weight:700;cursor:pointer;touch-action:manipulation}
.c.o{background:#1e293b;cursor:default}.c.m{background:#b91c1c}.c:focus-visible{outline:3px solid #fff;outline-offset:2px}
#mode{padding:10px;border:0;border-radius:10px;background:#475569;color:#fff;font:inherit;cursor:pointer}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">با لمس خانه‌ها را باز کنید</p><div id="grid"></div>
<button id="mode" type="button" aria-pressed="false">حالت پرچم: خاموش</button></main>"""

SCRIPT = r"""
(() => {
  const N = 6, mines = new Set(GameSDK.config.mines || []);
  const grid = document.getElementById('grid'), msg = document.getElementById('msg'), modeBtn = document.getElementById('mode');
  const opened = new Set(), flags = new Set(), taps = []; let flagMode = false, paused = false, done = false, timer = null;
  const near = i => { const r = Math.floor(i / N), c = i % N, out = [];
    for (let dr = -1; dr <= 1; dr++) for (let dc = -1; dc <= 1; dc++) { const a = r + dr, b = c + dc;
      if ((dr || dc) && a >= 0 && a < N && b >= 0 && b < N) out.push(a * N + b); } return out; };
  const count = i => near(i).filter(x => mines.has(x)).length;
  const cells = Array.from({length: N * N}, (_, i) => { const b = document.createElement('button');
    b.type = 'button'; b.className = 'c'; b.setAttribute('aria-label', 'خانه ' + (i + 1));
    b.addEventListener('click', () => tap(i)); grid.append(b); return b; });
  function open(i) {
    const stack = [i];
    while (stack.length) { const x = stack.pop(); if (opened.has(x) || mines.has(x)) continue;
      opened.add(x); flags.delete(x); const n = count(x); cells[x].className = 'c o'; cells[x].textContent = n || '';
      if (!n) near(x).forEach(y => stack.push(y)); }
  }
  function tap(i) {
    if (paused || done || GameSDK.state !== 'running' || opened.has(i)) return;
    if (flagMode) { if (flags.has(i)) { flags.delete(i); cells[i].textContent = ''; } else { flags.add(i); cells[i].textContent = '🚩'; } return; }
    if (flags.has(i)) return;
    taps.push(i);
    if (mines.has(i)) { done = true; mines.forEach(m => { cells[m].className = 'c m'; cells[m].textContent = '💣'; }); msg.textContent = 'روی مین رفتید!';
      timer = setTimeout(() => GameSDK.finish({taps}), 900); return; }
    open(i);
    if (opened.size === N * N - mines.size) { done = true; msg.textContent = 'همهٔ خانه‌های امن باز شد 🎉'; timer = setTimeout(() => GameSDK.finish({taps}), 700); }
  }
  modeBtn.addEventListener('click', () => { flagMode = !flagMode; modeBtn.setAttribute('aria-pressed', String(flagMode)); modeBtn.textContent = 'حالت پرچم: ' + (flagMode ? 'روشن' : 'خاموش'); });
  GameSDK.register({ init() { GameSDK.ready(); }, pause() { paused = true; }, resume() { paused = false; }, destroy() { paused = true; clearTimeout(timer); } });
})();
"""


def _mines(session):
    rng = random.Random(f"mines:{session.id}:{session.started_at.isoformat()}")
    return sorted(rng.sample(range(N * N), MINES))


def _near(i):
    r, c = divmod(i, N)
    return [a * N + b for a in range(max(0, r - 1), min(N, r + 2)) for b in range(max(0, c - 1), min(N, c + 2)) if a * N + b != i]


def _play(mines, taps):
    """بازپخش؛ خروجی ('win'|'loss'|'incomplete', تعداد خانهٔ باز)."""
    ms, opened = set(mines), set()
    for index, tap in enumerate(taps):
        if tap in opened:
            raise EngineError("گزارش شامل حرکت تکراری است")
        if tap in ms:
            if index != len(taps) - 1:
                raise EngineError("گزارش شامل حرکت پس از پایان بازی است")
            return "loss", len(opened)
        stack = [tap]
        while stack:
            x = stack.pop()
            if x in opened or x in ms:
                continue
            opened.add(x)
            if not any(y in ms for y in _near(x)):
                stack.extend(_near(x))
        if len(opened) == N * N - MINES and index != len(taps) - 1:
            raise EngineError("گزارش شامل حرکت پس از پایان بازی است")
    return ("win" if len(opened) == N * N - MINES else "incomplete"), len(opened)


def _config(session, now):
    return {"mines": _mines(session)}


def _evaluate(session, report, now, active_ms):
    taps = report.get("taps") if isinstance(report, dict) else None
    if not isinstance(taps, list) or not 1 <= len(taps) <= N * N or any(type(x) is not int or not 0 <= x < N * N for x in taps):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    state, _ = _play(_mines(session), taps)
    if active_ms < 200 * len(taps):
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    if state == "incomplete":
        raise EngineError("بازی کامل نشده است")
    if state == "loss":
        return Evaluation("loss", 0, "روی مین رفتید", "برای دور بعد دوباره تلاش کنید")
    score = max(100, 1000 - (active_ms // 1000) * 5)
    return Evaluation("win", score, "برنده شدید!", f"امتیاز: {score} (سریع‌تر = بیشتر)")


ENGINE = register(GameEngine(
    key="minesweeper", title="مین‌یاب", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="minesweeper", name="مین‌یاب",
              description="خانه‌های امن را بدون برخورد با مین باز کنید.",
              instructions="روی خانه‌ها بزنید تا باز شوند؛ عدد، تعداد مین‌های همسایه است. با «حالت پرچم» می‌توانید خانه‌های مشکوک را علامت بزنید. ۶ مین در صفحهٔ ۶×۶ هست؛ سریع‌تر تمام کنید تا امتیاز بیشتری بگیرید.",
              category="منطق و استراتژی", display_order=50),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
