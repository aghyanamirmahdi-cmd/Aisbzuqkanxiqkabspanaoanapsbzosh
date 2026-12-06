"""ماشین‌حالت خالص تایمر پومودورو (بدون DB/شبکه، کاملاً تست‌پذیر).

اصول (مطابق نمونه‌ی timer.js):
  ۱) وضعیت یک رکورد مشترک است؛ مرحله‌ی فعلی و زمان باقی‌مانده «محاسبه» می‌شود، نه ذخیره. ترافیک ثانیه‌ای نداریم.
  ۲) همه‌ی زمان‌ها ساعت سرور (UTC)؛ مرورگر فقط نمایش می‌دهد و با `now` پاسخ سرور هم‌زمان می‌شود.
  ۳) فازها: idle → focus → short|long → focus → … → focus آخر → done (بعد از دور آخر استراحت نیست).
     پس از هر ۴ تمرکز استراحت بلند، در غیر این صورت کوتاه.
هر تابع روی «شیء با فیلدهای timer» (مدل ORM یا SimpleNamespace) کار می‌کند و آن را در جا تغییر می‌دهد."""
from dataclasses import dataclass
from datetime import datetime, timedelta

FOCUS_RANGE, SHORT_RANGE, LONG_RANGE, CYCLES_RANGE = (300, 7200), (60, 1800), (300, 3600), (1, 12)
LONG_EVERY = 4
ACTIONS = ("start", "pause", "resume", "skip", "reset")


@dataclass
class Completed:
    """یک بخش تمرکزِ تمام‌شده (برای ثبت در آمار تایمر شخصی)."""
    start: datetime
    end: datetime
    seconds: int


def _clamp(v, lo_hi, default):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo_hi[0], min(lo_hi[1], v))


def normalize(focus_s=None, short_s=None, long_s=None, cycles=None) -> dict:
    return {"focus_s": _clamp(focus_s, FOCUS_RANGE, 1500), "short_s": _clamp(short_s, SHORT_RANGE, 300),
            "long_s": _clamp(long_s, LONG_RANGE, 900), "cycles": _clamp(cycles, CYCLES_RANGE, 4)}


def _break_after(t) -> tuple[str, int]:
    return ("long", t.long_s) if t.cycle_no % LONG_EVERY == 0 else ("short", t.short_s)


def _end(t) -> datetime:
    return t.phase_started_at + timedelta(seconds=t.phase_seconds)


def running(t) -> bool:
    return t.phase in ("focus", "short", "long") and t.paused_left is None


def settle(t, now: datetime) -> list[Completed]:
    """جلو بردن تایمر تا `now`؛ شیء را تغییر می‌دهد و بخش‌های تمرکزِ کاملاً تمام‌شده را برمی‌گرداند.
    مرز هر فاز از «پایان فاز قبل» ساخته می‌شود، پس حتی اگر ساعت‌ها هیچ‌کس نپرسیده باشد دقیق می‌ماند."""
    done: list[Completed] = []
    guard = 0
    while running(t) and now >= _end(t) and guard < 200:
        guard += 1
        end = _end(t)
        if t.phase == "focus":
            done.append(Completed(t.phase_started_at, end, t.phase_seconds))
            if t.cycle_no >= t.cycles:
                t.phase, t.phase_seconds, t.phase_started_at = "done", 0, end
                break
            t.phase, t.phase_seconds = _break_after(t)
        else:
            t.cycle_no += 1
            t.phase, t.phase_seconds = "focus", t.focus_s
        t.phase_started_at = end
    return done


def view(t, now: datetime) -> dict:
    """نمای فقط‌خواندنی (بدون تغییر شیء). `key` برای تشخیص عوض‌شدن فاز در کلاینت است."""
    c = _Snap(t)
    settle(c, now)
    left = 0
    if c.phase in ("focus", "short", "long"):
        left = c.paused_left if c.paused_left is not None else max(0, int((_end(c) - now).total_seconds() + 0.999))
    return {"phase": c.phase, "paused": c.paused_left is not None and c.phase in ("focus", "short", "long"),
            "left": left, "duration": c.phase_seconds, "cycle": c.cycle_no, "cycles": c.cycles,
            "focus_s": c.focus_s, "short_s": c.short_s, "long_s": c.long_s,
            "key": f"{c.cycle_no}:{c.phase}" + (":p" if c.paused_left is not None else ""),
            "ends_at": (_end(c).isoformat() + "Z") if running(c) else None,
            "now_ms": to_ms(now)}


def to_ms(dt: datetime) -> int:
    # همه‌ی datetimeها naive UTC هستند (core.db.utcnow)
    return int((dt - datetime(1970, 1, 1)).total_seconds() * 1000)


class _Snap:
    FIELDS = ("phase", "phase_started_at", "phase_seconds", "paused_left", "focus_s", "short_s", "long_s", "cycles", "cycle_no")

    def __init__(self, t):
        for f in self.FIELDS:
            setattr(self, f, getattr(t, f))


def apply(t, action: str, now: datetime, params: dict | None = None) -> tuple[list[Completed], float]:
    """اجرای یک کنش کنترلی. اول زمان تا `now` تسویه می‌شود. برمی‌گرداند (بخش‌های تمرکز کامل‌شده, ثانیه‌ی تمرکزِ نیمه‌کاره‌ای که رها شد).
    ValueError برای کنش یا حالت نامعتبر. نیمه‌کاره فقط هنگام skip/reset در تمرکز حساب می‌شود."""
    if action not in ACTIONS:
        raise ValueError("bad action")
    done = settle(t, now)
    partial = 0.0

    def focus_elapsed() -> float:
        if t.phase != "focus":
            return 0.0
        left = t.paused_left if t.paused_left is not None else max(0.0, (_end(t) - now).total_seconds())
        return max(0.0, t.phase_seconds - left)

    if action == "start":
        if running(t) or t.paused_left is not None:
            raise ValueError("already running")
        cfg = normalize(**{k: (params or {}).get(k) if (params or {}).get(k) is not None else getattr(t, k)
                           for k in ("focus_s", "short_s", "long_s", "cycles")})
        for k, v in cfg.items():
            setattr(t, k, v)
        t.cycle_no, t.phase, t.phase_seconds, t.phase_started_at, t.paused_left = 1, "focus", t.focus_s, now, None
    elif action == "pause":
        if not running(t):
            raise ValueError("not running")
        t.paused_left = max(1, int((_end(t) - now).total_seconds() + 0.999))
    elif action == "resume":
        if t.phase not in ("focus", "short", "long") or t.paused_left is None:
            raise ValueError("not paused")
        t.phase_started_at = now - timedelta(seconds=t.phase_seconds - t.paused_left)
        t.paused_left = None
    elif action == "skip":
        if t.phase not in ("focus", "short", "long"):
            raise ValueError("nothing to skip")
        partial = focus_elapsed()
        t.paused_left = None
        t.phase_started_at = now - timedelta(seconds=t.phase_seconds)      # فاز همین لحظه تمام می‌شود
        settle(t, now)      # گذار به فاز بعد؛ خروجی عمداً دور ریخته می‌شود: تمرکزِ رهاشده «کامل» حساب نمی‌شود، فقط partial
    elif action == "reset":
        partial = focus_elapsed()
        t.phase, t.phase_seconds, t.phase_started_at, t.paused_left, t.cycle_no = "idle", 0, None, None, 1
    return done, partial
