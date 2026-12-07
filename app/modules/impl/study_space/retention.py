"""StudySpace — سیاست نگهداری (retention). محافظه‌کارانه و بدون حذف داده‌ی واقعی کاربران:

* اتاق فعالی که بیش از `inactive_room_days` روز فعالیت نداشته و هیچ عضو آنلاینی ندارد «بسته» می‌شود (حذف نمی‌شود؛
  مالک/ادمین می‌تواند آن را ببیند و حذف کند). جلسه‌های باز با room_ended بسته و دقیقه‌ها ثبت می‌شود.
* فقط اتاق‌های آزمایشی (is_test) بیش از ۱ روز عمر، به‌صورت سخت حذف می‌شوند.
* رویدادهای زنده (ss_events) قدیمی‌تر از ۱ روز و گزارش‌های رسیدگی‌شده قدیمی‌تر از ۹۰ روز پاک می‌شوند.
* سابقه‌ی مطالعه (ss_study_logs) هرگز پاک نمی‌شود (گزارش‌های مدیریتی).
sweep هر بار از endpoint ادمین یا حداکثر هر ۳۰ دقیقه یک‌بار در هر پردازش (هنگام فهرست اتاق‌ها) اجرا می‌شود."""
import time
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import require_staff
from app.users.models import User

from .common import cfg, online_cutoff, push
from .models import M_ACTIVE, SSEvent, SSMember, SSReport, SSRoom
from .sessions import room_ended

router = APIRouter(tags=["study_space"])
SWEEP_EVERY_S = 1800
_last = {"t": 0.0}


def sweep(db: Session) -> dict:
    now = utcnow()
    days = cfg(db)["inactive_room_days"]
    out = {"closed": 0, "test_rooms_deleted": 0, "events_deleted": 0, "reports_deleted": 0}
    online = (select(SSMember.room_id).where(SSMember.status == M_ACTIVE, SSMember.last_seen > online_cutoff()))
    stale = db.scalars(select(SSRoom).where(
        SSRoom.status == "active", SSRoom.is_test.is_(False),
        SSRoom.last_active_at < now - timedelta(days=days), SSRoom.id.not_in(online)).limit(200)).all()
    for room in stale:
        room.status, room.closed_at = "closed", now
        room_ended(db, room)
        push(db, room, "room.closed", bump=True)
        out["closed"] += 1
    db.flush()
    from .rooms import purge_room       # import محلی: rooms ← retention (چرخه‌ی import)
    for room in db.scalars(select(SSRoom).where(SSRoom.is_test.is_(True), SSRoom.created_at < now - timedelta(days=1)).limit(200)).all():
        purge_room(db, room)
        out["test_rooms_deleted"] += 1
    out["events_deleted"] = db.execute(delete(SSEvent).where(SSEvent.created_at < now - timedelta(days=1))).rowcount or 0
    out["reports_deleted"] = db.execute(delete(SSReport).where(
        SSReport.status == "resolved", SSReport.created_at < now - timedelta(days=90))).rowcount or 0
    return out


def maybe_sweep(db: Session) -> None:
    """فراخوانی فرصت‌طلبانه با session همان درخواست؛ هرگز نباید فهرست اتاق‌ها را خراب کند."""
    t = time.monotonic()
    if _last["t"] and t - _last["t"] < SWEEP_EVERY_S:
        return
    _last["t"] = t
    try:
        sweep(db)
        db.commit()
    except Exception:
        db.rollback()


@router.post("/admin/retention/run")
def run(request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    out = sweep(db)
    audit(db, user, "study_space.retention.run", "module:study_space", out, request)
    db.commit()
    return out
