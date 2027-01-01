"""پس از هر آپدیت، کاربر پیش از ادامه باید /start بزند.

نسخه خودکار از محتوای کد ساخته می‌شود؛ راه‌اندازی دوباره بدون تغییر کد کسی را متوقف نمی‌کند.
مدیر با /forceupdate هم می‌تواند از همه بخواهد دوباره /start بزنند.
"""
import functools
import hashlib
from pathlib import Path

NOTICE = "🔄 ربات به‌روزرسانی شد.\nبرای ادامه /start را بزنید 👇"


@functools.lru_cache(maxsize=None)
def _code() -> str:
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).parent.rglob("*.py")):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _get(conn, key) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else ""


def refresh(conn):
    """نسخهٔ جاری را ثبت می‌کند."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('release',?)",
                     (f"{_code()}.{_get(conn, 'release_bump') or 0}",))


def force(conn):
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES('release_bump',?)",
                     (str(int(_get(conn, "release_bump") or 0) + 1),))
    refresh(conn)


def stale(conn, user_id) -> bool:
    """کاربر قدیمی که از آخرین آپدیت /start نزده است."""
    row = conn.execute("SELECT release FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row is not None and row[0] != _get(conn, "release")


def seen(conn, user_id):
    with conn:
        conn.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (user_id,))
        conn.execute("UPDATE users SET release=? WHERE user_id=?", (_get(conn, "release"), user_id))
