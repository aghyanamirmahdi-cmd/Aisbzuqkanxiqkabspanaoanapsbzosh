"""بازی «حافظهٔ تصویری»: ۱۶ کارت، ۸ تصویر سفارشی که مالک پلتفرم تعیین می‌کند (هر تصویر دقیقاً دو بار).

منطق بازی در مرورگر اجرا می‌شود؛ تنها گزارش نهایی (ترتیب برگرداندن کارت‌ها) یک‌بار ارسال و سمت سرور
بازپخش و اعتبارسنجی می‌شود. تصاویر با آدرس امضاشدهٔ مخصوص Session بارگذاری می‌شوند (نه Base64).
"""
import random
from ..registry import EngineError, Evaluation, GameEngine, register

PAIRS = 8
CARDS = PAIRS * 2
BASE_SCORE = 1000
PENALTY_PER_MISS = 50
MIN_SCORE = 100
MIN_MS_PER_MOVE = 250

CSS = """
html,body{overscroll-behavior:none;touch-action:manipulation;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
body{align-content:center;overflow:hidden}
main{--gap:clamp(6px,2vw,12px);width:min(100%,460px,calc((100vh - 118px) * 1));width:min(100%,460px,calc((100dvh - 118px) * 1));min-width:200px;display:grid;gap:10px;text-align:center}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.stat{background:#1e293b;border-radius:12px;padding:6px 4px;line-height:1.3}
.stat b{display:block;font-size:clamp(16px,5vw,22px)}.stat span{font-size:12px;color:#94a3b8}
#msg{margin:0;min-height:24px;font-weight:600}
#grid{display:grid;grid-template-columns:repeat(4,1fr);gap:var(--gap);direction:ltr;perspective:900px}
.card{position:relative;aspect-ratio:1;padding:0;border:0;background:none;cursor:pointer;border-radius:14px;touch-action:manipulation;-webkit-appearance:none;appearance:none;color:inherit;font:inherit}
.card:focus-visible{outline:3px solid #fff;outline-offset:2px}
.inner{position:absolute;inset:0;border-radius:14px;transform-style:preserve-3d;transition:transform .45s cubic-bezier(.4,.2,.2,1)}
.card.up .inner,.card.done .inner{transform:rotateY(180deg)}
.face{position:absolute;inset:0;border-radius:14px;overflow:hidden;-webkit-backface-visibility:hidden;backface-visibility:hidden;display:grid;place-items:center}
.back{background:radial-gradient(circle at 30% 25%,#6366f1,#3730a3 70%);box-shadow:inset 0 0 0 3px rgba(255,255,255,.18),0 3px 8px rgba(0,0,0,.35);font-size:clamp(24px,9vw,40px);font-weight:800;color:#e0e7ff}
.back::before{content:'';position:absolute;inset:7px;border-radius:9px;border:2px dashed rgba(255,255,255,.28)}
.front{transform:rotateY(180deg);background:#0f172a;box-shadow:inset 0 0 0 3px rgba(255,255,255,.25)}
.front img{width:100%;height:100%;object-fit:cover;display:block;pointer-events:none;-webkit-user-drag:none}
.front .ph{font-size:clamp(20px,8vw,34px);font-weight:800}
.card.done .front{box-shadow:inset 0 0 0 4px #22c55e}
.card.done::after{content:'✓';position:absolute;top:4px;right:4px;width:22px;height:22px;border-radius:50%;background:#22c55e;color:#fff;font-size:14px;line-height:22px;text-align:center;z-index:2;pointer-events:none}
.card.done{cursor:default}
#load{margin:0;color:#94a3b8}
@media (prefers-reduced-motion:reduce){.inner{transition-duration:.01s}}
"""
BODY = """<main>
<div class="stats" aria-label="وضعیت بازی">
<div class="stat"><b id="moves">۰</b><span>حرکت</span></div>
<div class="stat"><b id="found">۰</b><span>جفت پیداشده</span></div>
<div class="stat"><b id="left">۸</b><span>جفت باقی‌مانده</span></div>
</div>
<p id="msg" role="status" aria-live="polite">در حال بارگذاری تصاویر…</p>
<div id="grid" role="group" aria-label="کارت‌های بازی"></div>
</main>"""

SCRIPT = r"""
(() => {
  const cfg = GameSDK.config, deck = cfg.deck || [], images = cfg.images || [], pairs = cfg.pairs || 8;
  const grid = document.getElementById('grid'), msg = document.getElementById('msg');
  const el = id => document.getElementById(id), fa = n => Number(n).toLocaleString('fa-IR');
  const flips = [], matched = new Set(), loaded = [];
  let open = [], paused = false, timer = null, locked = false, moves = 0, started = false, done = false;
  const cards = deck.map((_, i) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'card'; b.setAttribute('aria-label', 'کارت ' + fa(i + 1) + '، پنهان');
    b.innerHTML = '<span class="inner"><span class="face back" aria-hidden="true">؟</span><span class="face front"></span></span>';
    b.addEventListener('click', () => flip(i)); grid.append(b); return b;
  });
  function paintFront(i) {
    const front = cards[i].querySelector('.front'), src = loaded[deck[i]];
    front.textContent = '';
    if (src) { const img = new Image(); img.src = src; img.alt = ''; img.decoding = 'async'; img.draggable = false; front.append(img); }
    else { const s = document.createElement('span'); s.className = 'ph'; s.textContent = fa(deck[i] + 1); front.append(s); }
  }
  const label = (i, state) => cards[i].setAttribute('aria-label', 'کارت ' + fa(i + 1) + '، ' + state);
  const stats = () => { el('moves').textContent = fa(moves); el('found').textContent = fa(matched.size / 2); el('left').textContent = fa(pairs - matched.size / 2); };
  function hide(i) { cards[i].classList.remove('up'); label(i, 'پنهان'); }
  function closeOpen() { open.forEach(hide); open = []; locked = false; timer = null; }
  function complete() {
    done = true; msg.textContent = '🎉 تبریک! همهٔ جفت‌ها را در ' + fa(moves) + ' حرکت پیدا کردید.';
    timer = setTimeout(() => GameSDK.finish({flips}), 1100);
  }
  function flip(i) {
    if (!started || paused || locked || done || matched.has(i) || open.includes(i) || GameSDK.state !== 'running') return;
    paintFront(i);
    cards[i].classList.add('up'); label(i, 'نمایش تصویر ' + fa(deck[i] + 1)); open.push(i); flips.push(i);
    if (open.length < 2) return;
    moves++; locked = true;
    const [a, b] = open;
    if (deck[a] === deck[b]) {
      [a, b].forEach(x => { matched.add(x); cards[x].classList.add('done'); label(x, 'جفت‌شده'); });
      open = []; locked = false; stats(); msg.textContent = 'عالی! یک جفت پیدا شد.';
      if (matched.size === deck.length) complete();
    } else { stats(); msg.textContent = 'یکسان نبودند؛ دوباره تلاش کنید.'; timer = setTimeout(closeOpen, 800); }
  }
  // پیش‌بارگذاری همهٔ تصاویر پیش از شروع (بدون Base64؛ URL امضاشدهٔ Session)
  const preload = Promise.all(images.map((url, k) => new Promise(res => {
    const img = new Image();
    img.onload = () => { loaded[k] = url; res(); };
    img.onerror = () => res();
    img.src = url;
  })));
  GameSDK.register({
    init() {
      stats();
      const guard = new Promise(r => setTimeout(r, 8000));
      Promise.race([preload, guard]).then(() => {
        started = true; msg.textContent = 'کارت‌ها را بزنید و جفت‌های یکسان را پیدا کنید.'; GameSDK.ready();
      });
    },
    pause() { paused = true; clearTimeout(timer); },
    resume() {
      paused = false;
      if (done) timer = setTimeout(() => GameSDK.finish({flips}), 300);
      else if (open.length === 2) closeOpen();
    },
    destroy() { paused = true; clearTimeout(timer); },
  });
})();
"""


def _deck(session):
    # دسته فقط از شناسه و زمان شروع Session ساخته می‌شود؛ سرور هنگام پایان دقیقاً همان را بازسازی می‌کند.
    rng = random.Random(f"memory_images:{session.id}:{session.started_at.isoformat()}")
    deck = list(range(PAIRS)) * 2
    rng.shuffle(deck)
    return deck


def score_for(moves: int) -> int:
    misses = max(0, moves - PAIRS)
    return max(MIN_SCORE, BASE_SCORE - misses * PENALTY_PER_MISS)


def _config(session, now):
    from .. import assets
    # آدرس‌ها امضاشدهٔ همین Session هستند؛ تصویر جایگزین‌شده با پارامتر v کش‌شکنی می‌شود.
    return {"deck": _deck(session), "pairs": PAIRS,
            "images": [assets.asset_url(session.id, slot) for slot in range(PAIRS)]}


def _evaluate(session, report, now, active_ms):
    flips = report.get("flips") if isinstance(report, dict) else None
    if (not isinstance(flips, list) or not CARDS <= len(flips) <= 200 or len(flips) % 2
            or any(type(x) is not int or not 0 <= x < CARDS for x in flips)):
        raise EngineError("گزارش حرکت‌ها نامعتبر است")
    deck, matched, moves = _deck(session), set(), len(flips) // 2
    for a, b in zip(flips[::2], flips[1::2]):
        if a == b or a in matched or b in matched:
            raise EngineError("گزارش شامل حرکت نامعتبر است")
        if deck[a] == deck[b]:
            matched.update((a, b))
    if len(matched) != CARDS:
        raise EngineError("بازی کامل نشده است")
    if active_ms < MIN_MS_PER_MOVE * moves:
        raise EngineError("زمان ثبت‌شدهٔ بازی برای این تعداد حرکت معتبر نیست")
    score = score_for(moves)
    return Evaluation("completed", score, "همهٔ جفت‌ها پیدا شد!",
                      f"{moves} حرکت ({moves - PAIRS} اشتباه) · امتیاز {score}")


ENGINE = register(GameEngine(
    key="memory_images", title="حافظهٔ تصویری", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="memory-image-match", name="حافظهٔ تصویری",
              description="۸ جفت تصویر را با کمترین تعداد حرکت پیدا کنید.",
              instructions="کارت‌ها را دو‌به‌دو برگردانید. اگر تصویرها یکسان بودند می‌مانند، وگرنه دوباره پنهان می‌شوند. "
                           "امتیاز پایه ۱۰۰۰ است و هر اشتباه ۵۰ امتیاز کم می‌کند.",
              category="حافظه و تمرکز", display_order=31),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate, asset_slots=PAIRS,
))
