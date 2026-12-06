"""جلسه‌ی مطالعه (حضور فعال) و پاک‌سازی وقتی عضو می‌رود/اخراج می‌شود.

جلسه از اولین heartbeat با وضعیت «reading» شروع می‌شود و با این‌ها بسته می‌شود: وضعیت break/away، تغییر کتاب،
قطع ارتباط (فاصله‌ی بیش از GAP_S بین دو heartbeat؛ پایان = آخرین دیده‌شدن، نه زمان بازگشت)، خروج/اخراج/پایان اتاق.
فقط سرور زمان را حساب می‌کند؛ مرورگر نمی‌تواند دقیقه‌ی مطالعه را ادعا کند."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.files.storage import get_storage

from .models import M_ACTIVE, SSMember, SSRoom, SSStudyLog

GAP_S = 90
MAX_SESSION_MIN = 720


def snap_key(rid: int, uid: int) -> str:
    return f"ss/snap/{rid}/{uid}"


def drop_snapshot(rid: int, uid: int) -> None:
    try:
        get_storage().delete(snap_key(rid, uid))
    except Exception:
        pass


def close_session(db: Session, room: SSRoom, mem: SSMember, end: datetime | None = None) -> int:
    """جلسه‌ی باز را می‌بندد؛ دقیقه‌های کامل (≥۱) ثبت می‌شود. برمی‌گرداند دقیقه‌ی ثبت‌شده (۰ اگر چیزی ثبت نشد)."""
    start = mem.session_started_at
    if start is None:
        return 0
    now = utcnow()
    end = min(end or now, now)
    mem.session_started_at = None
    minutes = int((end - start).total_seconds() // 60)
    if minutes < 1:
        return 0
    minutes = min(minutes, MAX_SESSION_MIN)
    db.add(SSStudyLog(user_id=mem.user_id, room_id=room.id, file_id=mem.file_id, started_at=start, ended_at=end,
                      minutes=minutes, source="room", page_from=mem.session_from_page, page_to=mem.page,
                      is_test=room.is_test))
    return minutes


def close_stale(db: Session, user_id: int) -> int:
    """جلسه‌های بازِ این کاربر که heartbeat‌شان قطع شده را در آخرین زمان دیده‌شدن می‌بندد (هنگام خواندن آمار)."""
    cut = utcnow() - timedelta(seconds=GAP_S)
    n = 0
    for mem in db.scalars(select(SSMember).where(
            SSMember.user_id == user_id, SSMember.session_started_at.is_not(None), SSMember.last_seen < cut)):
        room = db.get(SSRoom, mem.room_id)
        if room:
            n += close_session(db, room, mem, end=mem.last_seen)
            mem.state = "away"
    return n


def member_gone(db: Session, room: SSRoom, mem: SSMember) -> None:
    """خروج/اخراج/مسدودسازی: جلسه بسته، حضور و نگاه زنده و عکس لحظه‌ای پاک می‌شود."""
    close_session(db, room, mem, end=mem.last_seen if mem.last_seen and mem.last_seen < utcnow() - timedelta(seconds=GAP_S) else None)
    mem.state, mem.timer_joined, mem.share_live, mem.watch_uid, mem.watch_at = "away", False, False, None, None
    drop_snapshot(room.id, mem.user_id)


def room_ended(db: Session, room: SSRoom) -> None:
    """پایان یا حذف اتاق: جلسه‌ی همه‌ی اعضای فعال بسته و عکس‌های لحظه‌ای پاک می‌شود."""
    for mem in db.scalars(select(SSMember).where(SSMember.room_id == room.id)):
        if mem.status == M_ACTIVE or mem.session_started_at is not None:
            member_gone(db, room, mem)
    db.flush()      # autoflush خاموش است؛ لاگ‌های تازه باید پیش از حذف/به‌روزرسانی‌های دسته‌ای بعدی نوشته شوند
