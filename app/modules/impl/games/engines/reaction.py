import secrets
from datetime import timedelta
from ..registry import EngineError, Evaluation, GameEngine, register

CSS = """
#stage{width:100%;height:100%;min-height:220px;border:0;border-radius:20px;display:grid;place-content:center;text-align:center;gap:14px;background:#334155;touch-action:manipulation;user-select:none;cursor:pointer}
#stage[data-mode="ready"]{background:#15803d}#stage[data-mode="early"]{background:#b91c1c}#stage[data-mode="done"]{background:#1d4ed8}
h1{font-size:clamp(28px,6vw,48px);margin:0}p{font-size:clamp(14px,2.4vw,18px);margin:0;opacity:.9}
"""

BODY = """<main id="stage" data-mode="waiting" role="button" tabindex="0" aria-label="صفحهٔ واکنش">
<h1 id="title">آماده باش…</h1><p id="help">منتظر سبز شدن صفحه بمان</p></main>"""

SCRIPT = r"""
(() => {
  const stage = document.getElementById('stage');
  const title = document.getElementById('title');
  const help = document.getElementById('help');
  let ready = false, finished = false, paused = false, timer = null, remaining = 0, armedAt = 0;
  function show(mode) {
    stage.dataset.mode = mode;
    if (mode === 'waiting') { title.textContent = 'آماده باش…'; help.textContent = 'به محض سبز شدن صفحه، سریع لمس کن'; }
    else if (mode === 'ready') { title.textContent = 'حالا!'; help.textContent = 'همین حالا لمس کن'; }
    else if (mode === 'early') { title.textContent = 'زود بود!'; help.textContent = 'نتیجه در حال ثبت است'; }
    else if (mode === 'done') { title.textContent = 'ثبت شد'; help.textContent = 'نتیجه در حال ذخیره‌سازی است'; }
  }
  function arm(ms) {
    clearTimeout(timer);
    remaining = Math.max(0, ms); armedAt = performance.now();
    timer = setTimeout(() => { if (finished || paused) return; ready = true; show('ready'); GameSDK.ready(); }, remaining);
  }
  function finishChallenge() {
    if (finished || paused || GameSDK.state !== 'running') return;
    finished = true; clearTimeout(timer);
    show(ready ? 'done' : 'early');
    GameSDK.finish({});
  }
  stage.addEventListener('click', finishChallenge);
  stage.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); finishChallenge(); }
  });
  GameSDK.register({
    init(cfg) { show('waiting'); arm(Math.min(7000, Number(cfg.wait_ms) || 0)); },
    pause() {
      paused = true;
      if (!ready && !finished) { remaining = Math.max(0, remaining - (performance.now() - armedAt)); clearTimeout(timer); }
    },
    resume() { paused = false; if (!ready && !finished) arm(remaining); },
    destroy() { finished = true; clearTimeout(timer); },
  });
  show('waiting');
})();
"""


def _on_start(session, now):
    wait_ms = secrets.randbelow(3001) + 2000
    session.challenge_ready_at = now + timedelta(milliseconds=wait_ms)


def _config(session, now):
    remaining = 0
    if session.challenge_ready_at:
        remaining = max(0, min(7000, int((session.challenge_ready_at - now).total_seconds() * 1000)))
    return {"wait_ms": remaining}


def _evaluate(session, report, now, active_ms):
    # امتیاز فقط از ساعت سرور و challenge_ready_at محاسبه می‌شود؛ گزارش مرورگر نادیده گرفته می‌شود.
    if session.challenge_ready_at is None:
        raise EngineError("چالش معتبر برای این جلسه ثبت نشده است", 409)
    elapsed_ms = int((now - session.challenge_ready_at).total_seconds() * 1000)
    if elapsed_ms < 0:
        return Evaluation("false_start", None, "این بار زودتر از موعد لمس کردی",
                          "لمس زودهنگام؛ نتیجه ثبت نشد")
    score = min(elapsed_ms, 120000)
    return Evaluation("completed", score, "بازی تمام شد", f"زمان واکنش: {score} میلی‌ثانیه")


ENGINE = register(GameEngine(
    key="reaction", title="آزمون سرعت واکنش", score_direction="lower", score_unit="ms",
    seed=dict(slug="reaction-challenge", name="آزمون سرعت واکنش",
              description="زمان واکنش خود را با یک چالش کوتاه و زمان‌سنجی سمت سرور بسنجید.",
              instructions="روی شروع بازی بزنید؛ منتظر سبز شدن صفحه بمانید و سپس در سریع‌ترین زمان ممکن لمس کنید. لمس زودهنگام نتیجهٔ معتبر ندارد.",
              category="سرعت و تمرکز", display_order=10),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    on_start=_on_start, runtime_config=_config, evaluate=_evaluate,
))
