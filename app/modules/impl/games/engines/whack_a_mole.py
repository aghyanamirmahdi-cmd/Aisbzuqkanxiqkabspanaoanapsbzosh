"""بازی «مول‌زنی ۹۰ ثانیه‌ای» (whack_a_mole): ۹ سوراخ، اهداف تصویری با امتیاز/وزن قابل‌پیکربندی توسط مالک.

معماری (بدون هیچ درخواست حین بازی):
  * هنگام شروع، سرور فقط از (شناسهٔ Session + زمان شروع) یک «برنامهٔ ظهور» قطعی می‌سازد:
    فهرست (زمان ظهور، سوراخ، هدف، مدت نمایش). همین برنامه با پیکربندی لحظهٔ شروع به مرورگر داده می‌شود.
  * کل ۹۰ ثانیه فقط در مرورگر و با performance.now() اجرا می‌شود؛ هیچ رویداد تکی (ظهور/ضربه/امتیاز) به سرور نمی‌رود.
  * پایان: یک گزارش فشرده {c: اثرانگشت پیکربندی, hits: [[شمارهٔ ظهور، تأخیر ضربه]]} فقط یک‌بار ارسال می‌شود.
  * سرور برنامه را دوباره می‌سازد و هر ضربه را با آن تطبیق می‌دهد؛ امتیاز فقط از جدول امتیاز سمت سرور محاسبه می‌شود
    (امتیاز ارسالی مرورگر اصلاً خوانده نمی‌شود). هر ضربه باید در بازهٔ نمایش همان هدف باشد، شمارهٔ ظهور تکراری یا
    ناموجود رد می‌شود و زمان فعال Session باید دست‌کم ۹۰ ثانیه باشد. بنابراین سقف امتیاز ممکن = مجموع امتیاز اهداف برنامه.
"""
from __future__ import annotations

import hashlib
import json
import random

from sqlalchemy import select
from sqlalchemy.orm import object_session

from ..registry import EngineError, Evaluation, GameEngine, register

KEY = "whack_a_mole"
DURATION_MS = 90_000
DURATION_TOLERANCE_MS = 1_000        # اختلاف مجاز ساعت سرور و مرورگر
HOLES = 9
SLOTS = 12                           # حداکثر تعداد هدف تصویری قابل‌پیکربندی
FIRST_SPAWN_MS = 800
RETREAT_MS = 300                     # فاصلهٔ ایمنی تا استفادهٔ دوبارهٔ همان سوراخ
MIN_REACTION_MS = 60                 # کمتر از این، ضربه معتبر شمرده نمی‌شود (کلاینت هم همین را اعمال می‌کند)
MIN_TAP_GAP_MS = 40                  # حداقل فاصلهٔ دو ضربهٔ پیاپی
LIMITS = {
    "points": (1, 1000), "weight": (1, 100), "name_len": 60,
    "spawn_interval_start_ms": (300, 3000), "spawn_interval_end_ms": (250, 3000),
    "visible_start_ms": (500, 4000), "visible_end_ms": (400, 4000), "max_simultaneous": (1, 4),
}
DEFAULT_DIFFICULTY = {"spawn_interval_start_ms": 900, "spawn_interval_end_ms": 500,
                      "visible_start_ms": 1400, "visible_end_ms": 800, "max_simultaneous": 2}
_DEFAULT_TARGETS = [("هدف الف", 10, 40), ("هدف ب", 20, 30), ("هدف ج", 30, 20), ("هدف د", 50, 10)]


# ---------------------------------------------------------------- پیکربندی
def _is_int(x) -> bool:
    return type(x) is int


def _default_targets() -> list[dict]:
    out = []
    for slot in range(SLOTS):
        if slot < len(_DEFAULT_TARGETS):
            n, p, w = _DEFAULT_TARGETS[slot]
            out.append({"slot": slot, "name": n, "points": p, "weight": w, "active": True})
        else:
            out.append({"slot": slot, "name": f"هدف {slot + 1}", "points": 10, "weight": 10, "active": False})
    return out


def normalize_config(raw) -> dict:
    """پیکربندی خام (یا None=پیش‌فرض) را اعتبارسنجی و کامل می‌کند؛ خروجی همیشه ساختار یکسان دارد."""
    targets = _default_targets()
    diff = dict(DEFAULT_DIFFICULTY)
    if raw is None:
        return {"targets": targets, "difficulty": diff}
    if not isinstance(raw, dict):
        raise EngineError("ساختار پیکربندی نامعتبر است")
    items = raw.get("targets", [])
    if not isinstance(items, list) or len(items) > SLOTS:
        raise EngineError("فهرست اهداف نامعتبر است")
    seen = set()
    for it in items:
        if not isinstance(it, dict) or not _is_int(it.get("slot")) or not 0 <= it["slot"] < SLOTS:
            raise EngineError("شمارهٔ جایگاه هدف نامعتبر است")
        slot = it["slot"]
        if slot in seen:
            raise EngineError("جایگاه هدف تکراری است")
        seen.add(slot)
        cur = targets[slot]
        if "name" in it:
            name = it["name"]
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= LIMITS["name_len"]:
                raise EngineError(f"نام هدف باید ۱ تا {LIMITS['name_len']} نویسه باشد")
            cur["name"] = name.strip()
        for field in ("points", "weight"):
            if field in it:
                lo, hi = LIMITS[field]
                if not _is_int(it[field]) or not lo <= it[field] <= hi:
                    raise EngineError(f"{'امتیاز' if field == 'points' else 'وزن'} هدف باید عددی صحیح بین {lo} تا {hi} باشد")
                cur[field] = it[field]
        if "active" in it:
            if not isinstance(it["active"], bool):
                raise EngineError("وضعیت فعال/غیرفعال هدف نامعتبر است")
            cur["active"] = it["active"]
    d = raw.get("difficulty", {})
    if not isinstance(d, dict):
        raise EngineError("تنظیمات سختی نامعتبر است")
    for field, value in d.items():
        if field not in DEFAULT_DIFFICULTY:
            raise EngineError("تنظیم سختی ناشناخته است")
        lo, hi = LIMITS[field]
        if not _is_int(value) or not lo <= value <= hi:
            raise EngineError(f"مقدار «{field}» باید عددی صحیح بین {lo} تا {hi} باشد")
        diff[field] = value
    if diff["spawn_interval_end_ms"] > diff["spawn_interval_start_ms"]:
        raise EngineError("فاصلهٔ ظهور پایانی نباید بیشتر از فاصلهٔ ظهور آغازین باشد")
    if diff["visible_end_ms"] > diff["visible_start_ms"]:
        raise EngineError("مدت نمایش پایانی نباید بیشتر از مدت نمایش آغازین باشد")
    return {"targets": targets, "difficulty": diff}


def usable_slots(db, game_id: int) -> set[int]:
    """جایگاه‌هایی که تصویر دارند (سفارشی یا پیش‌فرض)."""
    from .. import assets
    from ..models import GameAsset
    custom = set(db.scalars(select(GameAsset.slot).where(GameAsset.game_id == game_id)).all()) if db else set()
    return {s for s in range(SLOTS) if s in custom or assets.default_path(KEY, s)}


def _check_config(db, game_id: int, cfg: dict) -> None:
    usable = usable_slots(db, game_id)
    if not any(t["active"] and t["slot"] in usable for t in cfg["targets"]):
        raise EngineError("دست‌کم یک هدف فعال که تصویر دارد لازم است")


# ---------------------------------------------------------------- برنامهٔ ظهور (قطعی)
def build_schedule(seed: str, targets: list[tuple[int, int]], diff: dict) -> list[list[int]]:
    """targets: [(slot, weight)] ؛ خروجی: [[t_ms, hole, slot, visible_ms], ...] مرتب بر اساس t.
    سختی تدریجی: فاصلهٔ ظهور و مدت نمایش با پیشرفت زمان کم می‌شود؛ ظهور هم‌زمان چندتایی فقط در ادامهٔ بازی."""
    rng = random.Random(seed)
    total_w = sum(w for _, w in targets)
    busy = [0] * HOLES
    spawns: list[list[int]] = []
    t = FIRST_SPAWN_MS
    lerp = lambda a, b, p: a + (b - a) * p  # noqa: E731
    while t <= DURATION_MS - 500:
        p = t / DURATION_MS
        visible = round(lerp(diff["visible_start_ms"], diff["visible_end_ms"], p))
        interval = lerp(diff["spawn_interval_start_ms"], diff["spawn_interval_end_ms"], p)
        cap = 1 if p < 0.2 else (min(2, diff["max_simultaneous"]) if p < 0.55 else diff["max_simultaneous"])
        live = 0
        for s in reversed(spawns):
            if t - s[0] > LIMITS["visible_start_ms"][1]:
                break
            if s[0] + s[3] > t:
                live += 1
        free = [h for h in range(HOLES) if busy[h] <= t]
        if live < cap and free:
            hole = free[int(rng.random() * len(free)) % len(free)]
            pick, slot = rng.random() * total_w, targets[-1][0]
            for sl, w in targets:
                if pick < w:
                    slot = sl
                    break
                pick -= w
            spawns.append([t, hole, slot, visible])
            busy[hole] = t + visible + RETREAT_MS
            t += max(120, round(interval * (0.8 + 0.4 * rng.random())))
        else:
            t += 80
    return spawns


class _Ctx:
    __slots__ = ("targets", "spawns", "fp", "diff", "versions")


def _db_of(session):
    try:
        return object_session(session)
    except Exception:  # noqa: BLE001  (Session بدون ORM، مثلاً در تست واحد)
        return None


def _context(session) -> _Ctx:
    db = _db_of(session)
    gid = getattr(session, "game_id", None)
    if db is not None and gid is not None:
        from ..game_config import load
        cfg = load(db, gid, KEY)
    else:
        cfg = normalize_config(None)
    usable = usable_slots(db, gid) if db is not None and gid is not None else {t["slot"] for t in cfg["targets"] if t["slot"] < len(_DEFAULT_TARGETS)}
    live = [t for t in cfg["targets"] if t["active"] and t["slot"] in usable]
    if not live:
        raise EngineError("برای این بازی هیچ هدف فعالِ دارای تصویر تنظیم نشده است", 409)
    ctx = _Ctx()
    ctx.targets = {t["slot"]: t for t in live}
    ctx.diff = cfg["difficulty"]
    ctx.fp = hashlib.sha256(json.dumps(
        {"t": [[t["slot"], t["points"], t["weight"]] for t in live], "d": ctx.diff},
        separators=(",", ":"), sort_keys=True).encode()).hexdigest()[:16]
    seed = f"{KEY}:{session.id}:{session.started_at.isoformat()}"
    ctx.spawns = build_schedule(seed, [(t["slot"], t["weight"]) for t in live], ctx.diff)
    ctx.versions = {}
    if db is not None and gid is not None:
        from ..models import GameAsset
        for slot, sha in db.execute(select(GameAsset.slot, GameAsset.sha256).where(GameAsset.game_id == gid)).all():
            ctx.versions[slot] = (sha or "")[:8]
    return ctx


def _config(session, now):
    from .. import assets
    ctx = _context(session)
    return {
        "duration_ms": DURATION_MS, "holes": HOLES, "fp": ctx.fp, "spawns": ctx.spawns,
        "min_reaction_ms": MIN_REACTION_MS, "min_tap_gap_ms": MIN_TAP_GAP_MS,
        "targets": {str(s): {"n": t["name"], "p": t["points"],
                             "u": assets.asset_url(session.id, s, ctx.versions.get(s, ""))}
                    for s, t in ctx.targets.items()},
    }


def _evaluate(session, report, now, active_ms):
    if not isinstance(report, dict):
        raise EngineError("گزارش بازی نامعتبر است")
    ctx = _context(session)
    if report.get("c") != ctx.fp:
        raise EngineError("تنظیمات بازی هنگام اجرا تغییر کرده است؛ دوباره بازی کنید", 409)
    hits = report.get("hits")
    if not isinstance(hits, list) or len(hits) > len(ctx.spawns):
        raise EngineError("گزارش ضربه‌ها نامعتبر است")
    if active_ms < DURATION_MS - DURATION_TOLERANCE_MS:
        raise EngineError("زمان فعال بازی کمتر از ۹۰ ثانیه است؛ نتیجه پذیرفته نمی‌شود", 409)
    seen, stamps, score = set(), [], 0
    for item in hits:
        if not (isinstance(item, list) and len(item) == 2 and _is_int(item[0]) and _is_int(item[1])):
            raise EngineError("گزارش شامل ضربهٔ نامعتبر است")
        idx, delay = item
        if not 0 <= idx < len(ctx.spawns) or idx in seen:
            raise EngineError("شمارهٔ ظهور در گزارش نامعتبر یا تکراری است")
        t, _hole, slot, visible = ctx.spawns[idx]
        if not MIN_REACTION_MS <= delay <= visible or t + delay >= DURATION_MS:
            raise EngineError("زمان یکی از ضربه‌ها خارج از بازهٔ نمایش هدف است")
        seen.add(idx)
        stamps.append(t + delay)
        score += ctx.targets[slot]["points"]
    stamps.sort()
    if any(b - a < MIN_TAP_GAP_MS for a, b in zip(stamps, stamps[1:])):
        raise EngineError("فاصلهٔ ضربه‌ها غیرممکن است")
    if score > sum(ctx.targets[s[2]]["points"] for s in ctx.spawns):  # دفاع در عمق؛ از ساختار بالا همیشه برقرار است
        raise EngineError("امتیاز از سقف ممکن بیشتر است")
    return Evaluation("completed", score, "زمان تمام شد!",
                      f"{len(hits)} ضربهٔ موفق از {len(ctx.spawns)} هدف · امتیاز نهایی {score}")


# ---------------------------------------------------------------- رابط بازی (در iframe ایزوله)
CSS = """
html,body{overscroll-behavior:none;touch-action:none;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;overflow:hidden}
body{align-content:center}
main{position:relative;--gap:clamp(6px,2.4vw,14px);width:min(100%,480px,calc(100vh - 150px));width:min(100%,480px,calc(100dvh - 150px));min-width:220px;display:grid;gap:10px;text-align:center}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.stat{background:#1e293b;border-radius:12px;padding:6px 4px;line-height:1.3}
.stat b{display:block;font-size:clamp(18px,6vw,28px);font-variant-numeric:tabular-nums}.stat span{font-size:12px;color:#94a3b8}
#timebox b{font-size:clamp(24px,8vw,38px)}#timebox.low{background:#7f1d1d}#timebox.low b{color:#fecaca}
#msg{margin:0;min-height:22px;font-weight:600;font-size:14px}
#board{display:grid;grid-template-columns:repeat(3,1fr);gap:var(--gap);direction:ltr}
.hole{position:relative;aspect-ratio:1;padding:0;border:0;background:none;cursor:pointer;touch-action:none;-webkit-appearance:none;appearance:none;color:inherit;font:inherit;border-radius:16px}
.hole:focus-visible{outline:3px solid #fff;outline-offset:2px}
.dirt{position:absolute;left:3%;right:3%;bottom:4%;height:36%;border-radius:50%;background:radial-gradient(ellipse at 50% 35%,#120b05 0,#3b2a17 62%,#5a4126 100%);box-shadow:0 3px 0 #2a1d0f}
.clip{position:absolute;left:0;right:0;top:0;bottom:22%;overflow:hidden;pointer-events:none}
.pop{position:absolute;left:17%;right:17%;bottom:0;height:82%;transform:translateY(104%);transition:transform .11s ease-out;will-change:transform}
.pop.up{transform:translateY(0)}
.pop.hit{transform:translateY(10%) scale(1.08,.84);transition:transform .08s;filter:brightness(1.35)}
.face{width:100%;height:100%;object-fit:cover;display:block;border-radius:46% 46% 16% 16%;box-shadow:0 0 0 3px rgba(255,255,255,.85);background:#0f172a;pointer-events:none;-webkit-user-drag:none}
.pop.hit .face{box-shadow:0 0 0 4px #22c55e}
span.face{display:grid;place-items:center;font-size:clamp(18px,7vw,34px);font-weight:800;background:#4338ca;color:#fff}
.lip{position:absolute;left:3%;right:3%;bottom:4%;height:20%;border-radius:0 0 50% 50%/0 0 90% 90%;background:linear-gradient(#4a351e,#2f200e);pointer-events:none}
.fx{position:absolute;left:0;right:0;top:8%;font-weight:800;font-size:clamp(16px,6vw,28px);color:#fde047;text-shadow:0 2px 4px #000;opacity:0;pointer-events:none;z-index:3}
.fx.go{animation:rise .6s ease-out forwards}
@keyframes rise{0%{opacity:1;transform:translateY(0) scale(.8)}100%{opacity:0;transform:translateY(-34px) scale(1.15)}}
#over{position:absolute;inset:0;display:grid;align-content:center;justify-items:center;gap:12px;padding:16px;background:rgba(15,23,42,.9);border-radius:18px;z-index:5}
#over[hidden]{display:none}
#over h1{margin:0;font-size:clamp(20px,6vw,30px)}#over p{margin:0;color:#cbd5e1;line-height:1.7;font-size:14px}
#go{font:inherit;font-weight:800;font-size:clamp(18px,5vw,24px);padding:12px 34px;border:0;border-radius:999px;background:#22c55e;color:#052e16;cursor:pointer;touch-action:manipulation}
#go:disabled{opacity:.5;cursor:default}#go:focus-visible{outline:3px solid #fff;outline-offset:3px}
@media (prefers-reduced-motion:reduce){.pop,.pop.hit{transition-duration:.01s}.fx.go{animation-duration:.2s}}
"""
BODY = """<main>
<div class="stats" aria-label="وضعیت بازی">
<div class="stat" id="timebox"><b id="time" role="timer">۹۰</b><span>ثانیه</span></div>
<div class="stat"><b id="score">۰</b><span>امتیاز</span></div>
<div class="stat"><b id="hits">۰</b><span>ضربهٔ موفق</span></div>
</div>
<p id="msg" role="status" aria-live="polite">در حال بارگذاری تصاویر…</p>
<div id="board" role="group" aria-label="سوراخ‌های بازی"></div>
<div id="over"><h1 id="otitle">مول‌زنی ۹۰ ثانیه‌ای</h1>
<p id="otext">با لمس هر هدف امتیاز همان هدف را بگیرید. هدف‌ها زود ناپدید می‌شوند!</p>
<button id="go" type="button" disabled>شروع بازی</button></div>
</main>"""

SCRIPT = r"""
(() => {
  const cfg = GameSDK.config, DURATION = cfg.duration_ms || 90000, HOLES = cfg.holes || 9;
  const spawns = cfg.spawns || [], targets = cfg.targets || {};
  const MIN_REACT = cfg.min_reaction_ms || 60, MIN_GAP = cfg.min_tap_gap_ms || 40;
  const el = id => document.getElementById(id), fa = n => Number(n).toLocaleString('fa-IR');
  const board = el('board'), msg = el('msg'), over = el('over'), goBtn = el('go');
  const loaded = {}, cells = [], live = new Array(HOLES).fill(null);
  let running = false, ended = false, paused = false, startAt = 0, pausedAt = 0, pausedTotal = 0;
  let nextIdx = 0, score = 0, lastHitE = -1e9, lastSec = -1, raf = 0, watchdog = 0, ready = false;
  const hits = [], now = () => performance.now();
  const elapsed = () => (pausedAt || now()) - startAt - pausedTotal;

  for (let i = 0; i < HOLES; i++) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'hole'; b.dataset.i = String(i);
    b.setAttribute('aria-label', 'سوراخ ' + fa(i + 1));
    b.innerHTML = '<span class="dirt"></span><span class="clip"><span class="pop"></span></span><span class="lip"></span><span class="fx"></span>';
    board.append(b);
    cells.push({b, pop: b.querySelector('.pop'), fx: b.querySelector('.fx'), faces: {}, slot: -1});
  }
  function face(h, slot) {
    const c = cells[h];
    if (c.faces[slot]) return c.faces[slot];
    let node;
    if (loaded[slot]) { node = new Image(); node.src = loaded[slot]; node.alt = ''; node.decoding = 'async'; node.draggable = false; }
    else { node = document.createElement('span'); node.textContent = '🎯'; }
    node.className = 'face';
    return (c.faces[slot] = node);
  }
  const hud = e => {
    const sec = Math.max(0, Math.ceil((DURATION - e) / 1000));
    if (sec !== lastSec) {
      lastSec = sec; el('time').textContent = fa(sec);
      el('timebox').classList.toggle('low', sec <= 10);
    }
  };
  function setStats() { el('score').textContent = fa(score); el('hits').textContent = fa(hits.length); }
  function retire(h) {
    const c = cells[h]; live[h] = null;
    c.pop.classList.remove('up', 'hit'); c.b.setAttribute('aria-label', 'سوراخ ' + fa(h + 1));
  }
  function show(idx, s) {
    const h = s[1], c = cells[h], t = targets[String(s[2])];
    if (live[h]) retire(h);
    if (c.slot !== s[2]) { c.pop.replaceChildren(face(h, s[2])); c.slot = s[2]; }
    live[h] = {idx, t: s[0], vis: s[3], slot: s[2], hit: false};
    c.pop.classList.remove('hit'); c.pop.classList.add('up');
    c.b.setAttribute('aria-label', 'سوراخ ' + fa(h + 1) + '، هدف ' + (t ? t.n : '') + ' ظاهر شده');
  }
  function whack(h) {
    if (!running || ended || paused) return;
    const L = live[h]; if (!L || L.hit) return;           // سوراخ خالی یا هدف قبلاً زده‌شده: بدون امتیاز
    const e = elapsed();
    if (e >= DURATION || e > L.t + L.vis) return;          // پس از مهلت هدف/بازی: بدون امتیاز
    const d = Math.floor(e - L.t);
    if (d < MIN_REACT || e - lastHitE < MIN_GAP) return;
    const t = targets[String(L.slot)]; if (!t) return;
    L.hit = true; lastHitE = e; hits.push([L.idx, d]); score += t.p;
    const c = cells[h];
    c.pop.classList.add('hit'); c.fx.textContent = '+' + fa(t.p);
    c.fx.classList.remove('go'); void c.fx.offsetWidth; c.fx.classList.add('go');
    setStats();
    setTimeout(() => { if (live[h] === L) retire(h); }, 220);
  }
  function tick() {
    if (!running || ended || paused) return;
    const e = elapsed();
    if (e >= DURATION) { finish(); return; }
    for (let h = 0; h < HOLES; h++) { const L = live[h]; if (L && !L.hit && e > L.t + L.vis) retire(h); }
    while (nextIdx < spawns.length && spawns[nextIdx][0] <= e) {
      const idx = nextIdx++, s = spawns[idx];
      if (e <= s[0] + s[3]) show(idx, s);                  // اگر مرورگر کند بوده و مهلت گذشته، آن هدف نمایش داده نمی‌شود
    }
    hud(e);
  }
  function loop() { if (!running || ended) return; tick(); raf = requestAnimationFrame(loop); }
  function finish() {
    if (ended) return;
    ended = true; running = false; cancelAnimationFrame(raf); clearInterval(watchdog);
    for (let h = 0; h < HOLES; h++) if (live[h]) retire(h);
    el('time').textContent = fa(0); el('timebox').classList.add('low');
    el('otitle').textContent = 'زمان تمام شد!';
    el('otext').textContent = 'امتیاز شما: ' + fa(score) + ' (' + fa(hits.length) + ' ضربه) — در حال ثبت نتیجه…';
    goBtn.hidden = true; over.hidden = false; msg.textContent = 'بازی تمام شد. امتیاز شما ' + fa(score);
    GameSDK.finish({c: cfg.fp, hits});
  }
  function start() {
    if (!ready || running || ended || paused) return;
    over.hidden = true; startAt = now(); pausedAt = 0; pausedTotal = 0; running = true;
    msg.textContent = 'بازی شروع شد!'; hud(0);
    raf = requestAnimationFrame(loop); watchdog = setInterval(tick, 200);
  }
  board.addEventListener('pointerdown', e => {
    const b = e.target.closest && e.target.closest('.hole'); if (!b) return;
    e.preventDefault(); whack(Number(b.dataset.i));
  });
  board.addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const b = e.target.closest && e.target.closest('.hole'); if (!b) return;
    e.preventDefault(); whack(Number(b.dataset.i));
  });
  board.addEventListener('contextmenu', e => e.preventDefault());
  goBtn.addEventListener('click', start);

  // پیش‌بارگذاری همهٔ تصاویر پیش از شروع (آدرس امضاشدهٔ Session؛ بدون Base64)
  const preload = Promise.all(Object.keys(targets).map(k => new Promise(res => {
    const img = new Image();
    img.onload = () => { loaded[k] = targets[k].u; if (img.decode) img.decode().catch(() => {}); res(); };
    img.onerror = () => res();
    img.src = targets[k].u;
  })));
  GameSDK.register({
    init() {
      const guard = new Promise(r => setTimeout(r, 10000));
      Promise.race([preload, guard]).then(() => {
        ready = true; goBtn.disabled = false; msg.textContent = 'آماده‌اید؟ دکمهٔ شروع را بزنید.'; GameSDK.ready();
      });
    },
    pause() { if (paused) return; paused = true; if (running && !ended) pausedAt = now(); },
    resume() { if (!paused) return; if (pausedAt) { pausedTotal += now() - pausedAt; pausedAt = 0; } paused = false; },
    destroy() { paused = true; ended = true; running = false; cancelAnimationFrame(raf); clearInterval(watchdog); },
  });
})();
"""

ENGINE = register(GameEngine(
    key=KEY, title="مول‌زنی ۹۰ ثانیه‌ای", score_direction="higher", score_unit="امتیاز",
    seed=dict(slug="whack-a-mole", name="مول‌زنی ۹۰ ثانیه‌ای",
              description="در ۹۰ ثانیه تا می‌توانید به اهداف سرک‌کشیده از سوراخ‌ها ضربه بزنید؛ هر هدف امتیاز خودش را دارد.",
              instructions="دکمهٔ شروع را بزنید. اهداف تصادفی از ۹ سوراخ بیرون می‌آیند و زود ناپدید می‌شوند؛ هر هدف را پیش از رفتن لمس کنید. "
                           "هر هدف امتیاز مخصوص خود را دارد و بازی دقیقاً ۹۰ ثانیه طول می‌کشد. لمس سوراخ خالی امتیازی ندارد.",
              category="سرعت و تمرکز", display_order=32),
    runtime_css=CSS, runtime_body=BODY, runtime_script=SCRIPT,
    runtime_config=_config, evaluate=_evaluate, asset_slots=SLOTS,
    normalize_config=normalize_config, check_config=_check_config,
))
