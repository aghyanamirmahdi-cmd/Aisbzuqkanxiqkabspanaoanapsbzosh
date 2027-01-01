"""صرفه‌جویی در درخواست AI برای «دیگران»؛ دستورها و پیام‌های خود مالک هرگز اینجا حساب نمی‌شوند."""
import time
from datetime import datetime, timedelta, timezone

DEFAULT = 100  # درخواست در روز: جواب به دیگران + خلاصهٔ لحن
WINDOW, PER_PERSON, SAME = 600, 3, 8  # متن کوتاه («آره») تکراری حساب نمی‌شود
TEHRAN = timezone(timedelta(hours=3, minutes=30))


def _get(conn, key):
    row = conn.execute("SELECT value FROM assistant_meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else ""


def _set(conn, key, value):
    with conn:
        conn.execute("INSERT OR REPLACE INTO assistant_meta VALUES(?,?)", (key, str(value)))


def _today() -> str:
    return datetime.now(TEHRAN).strftime("%Y-%m-%d")


def limit(conn) -> int:
    value = _get(conn, "ai_limit")
    return int(value) if value else DEFAULT


def set_limit(conn, value: int):
    _set(conn, "ai_limit", value)


def used(conn) -> int:
    day, _, count = _get(conn, "ai_used").partition(" ")
    return int(count) if day == _today() else 0


def take(conn, background=False) -> bool:
    """یک درخواست برمی‌دارد. کار پس‌زمینه فقط تا نصف سقف، تا سهم جواب‌ها نخورد."""
    count = used(conn)
    if count >= (limit(conn) // 2 if background else limit(conn)):
        return False
    _set(conn, "ai_used", f"{_today()} {count + 1}")
    return True


def warn_once(conn) -> bool:
    """True فقط بار اولِ هر روز."""
    if _get(conn, "ai_warned") == _today():
        return False
    _set(conn, "ai_warned", _today())
    return True


class Gate:
    """پیام بی‌محتوا، تکراری یا پشت‌سرهم از یک نفر به AI نمی‌رود (فقط در حافظهٔ برنامه)."""

    def __init__(self):
        self.seen = {}  # (chat, user) -> [(زمان، متن)]

    def admit(self, chat_id, user_id, text, per_person=True, now=None) -> bool:
        now = now or time.time()
        plain = " ".join((text or "").split()).casefold()
        if not any(c.isalnum() for c in plain):  # فقط ایموجی یا علامت
            return False
        if len(self.seen) > 2000:
            self.seen.clear()
        recent = [x for x in self.seen.get((chat_id, user_id), []) if now - x[0] < WINDOW]
        self.seen[(chat_id, user_id)] = recent
        if (per_person and len(recent) >= PER_PERSON) or (len(plain) >= SAME and any(t == plain for _, t in recent)):
            return False
        recent.append((now, plain))
        return True
