import random
from ..registry import EngineError, Evaluation, GameEngine, register

PAIRS = 8
SYMBOLS = ["🍎", "🚀", "🐱", "⚽", "🎸", "🌵", "🍕", "🔥"]

CSS = """
main{width:min(94vw,380px);display:grid;gap:12px;text-align:center}
#msg{margin:0;min-height:26px}
#grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;direction:ltr}
.card{aspect-ratio:1;border:0;border-radius:12px;background:#334155;color:#fff;font-size:clamp(26px,9vw,42px);cursor:pointer;touch-action:manipulation}
.card.up{background:#1d4ed8}.card.done{background:#15803d}.card:disabled{cursor:default}
.card:focus-visible{outline:3px solid #fff;outline-offset:2px}
"""
BODY = """<main><p id="msg" role="status" aria-live="polite">حرکات: ۰</p><div id="grid"></div></main>"""

SCRIPT = r"""
(() => {
  const deck = GameSDK.config.deck || [], symbols = GameSDK.config.symbols || [];
  const grid = document.getElementById('grid'), msg = document.getElementById('msg');
  const flips = [], matched = new Set(); let open = [], paused = false, timer = null, locked = false, moves = 0;
  const cards = deck.map((_, i) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'card'; b.textContent = '?'; b.setAttribute('aria-label', 'کارت ' + (i + 1));
    b.addEventListener('click', () => flip(i)); grid.append(b); return b;
  });
  const hide = i => { cards[i].textContent = '?'; cards[i].className = 'card'; };
  function closeOpen() { open.forEach(hide); open = []; locked = false; timer = null; }
  function flip(i) {
    if (paused || locked || matched.has(i) || open.includes(i) || GameSDK.state !== 'running') return;
    cards[i].textContent = symbols[deck[i]]; cards[i].className = 'card up'; open.push(i); flips.push(i);
    if (open.length < 2) return;
    moves++; msg.textContent = 'حرکات: ' + moves; locked = true;
    const [a, b] = open;
    if (deck[a] === deck[b]) {
      [a, b].forEach(x => { matched.add(x); cards[x].className = 'card done'; cards[x].disabled = true; });
      open = []; locked = false;
      if (matched.size === deck.length) timer = setTimeout(() => GameSDK.finish({flips}), 700);
    } else timer = setTimeout(closeOpen, 700);
  }
  GameSDK.register({
    init() { GameSDK.ready(); },
    pause() { paused = true; clearTimeout(timer); },
    resume() {
      paused = false;
      if (matched.size === deck.length) timer = setTimeout(() => GameSDK.finish({flips}), 300);
      else if (open.length === 2) closeOpen();
    },
    destroy() { paused = true; clearTimeout(timer); },
  });
})();
"""


def _deck(session):
    # دسته فقط از شناسه و زمان شروع Session ساخته می‌شود؛ سرور هنگام پایان دقیقاً همان را بازسازی می‌کند.
    rng = random.Random(f"memory:{session.id}:{session.started_at.isoformat()}")
    deck = list(range(PAIRS)) * 2
    rng.shuffle(deck)
    return deck


def _config(session, now):
    return {"deck": _deck(session), "symbols": SYMBOLS}


def _evaluate(session, report, now, active_ms):
    flips = report.get("flips") if isinstance(report, dict) else None
    if (not isinstance(flips, list) or not 2 * PAIRS <= len(flips) <= 200 or len(flips) % 2
            or any(type(x) is not int or not 0 <= x < 2 * PAIRS for x in flips)):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    deck, matched, moves = _deck(session), set(), len(flips) // 2
    for a, b in zip(flips[::2], flips[1::2]):
        if a == b or a in matched or b in matched:
            raise EngineError("گزارش شامل حرکت نامعتبر است")
        if deck[a] == deck[b]:
            matched.update((a, b))
    if len(matched) != 2 * PAIRS:
        raise EngineError("بازی کامل نشده است")
    if active_ms < 250 * moves:
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    score = max(100, 1000 - (moves - PAIRS) * 60)
    return Evaluation("completed", score, "همهٔ جفت‌ها پیدا شد!", f"{moves} حرکت · امتیاز {score}")


ENGINE = register(GameEngine(
    key="memory", title="کارت‌های حافظه", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="memory-cards", name="کارت‌های حافظه",
              description="جفت کارت‌های یکسان را با کمترین تعداد حرکت پیدا کنید.",
              instructions="کارت‌ها را دو‌به‌دو برگردانید. اگر یکسان بودند می‌مانند، وگرنه دوباره پنهان می‌شوند. با حرکت کمتر امتیاز بیشتری می‌گیرید.",
              category="حافظه و تمرکز", display_order=30),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate,
))
