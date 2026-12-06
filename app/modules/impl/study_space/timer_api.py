"""StudySpace S4: تایمر پومودورو گروهی (میزبان کنترل می‌کند، اعضا می‌پیوندند) و تایمر شخصی. همه‌ی زمان‌ها ساعت سرور."""
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.security import rate_limit
from app.users.models import User

from . import timer as TM
from .common import need, push, ss_user
from .models import M_ACTIVE, SSMember, SSPersonalTimer, SSStudyLog, SSTimer

router = APIRouter(tags=["study_space"])


class TimerIn(BaseModel):
    action: Literal["start", "pause", "resume", "skip", "reset"]
    focus_s: Optional[int] = None
    short_s: Optional[int] = None
    long_s: Optional[int] = None
    cycles: Optional[int] = None


def _params(b: TimerIn) -> dict:
    return {k: getattr(b, k) for k in ("focus_s", "short_s", "long_s", "cycles")}


def _view(t, now) -> dict:
    return TM.view(t, now)


# ---------- تایمر گروهی ----------
@router.get("/rooms/{rid}/timer")
def group_timer(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "timer.join")
    t = db.get(SSTimer, rid)
    joined = db.scalar(select(func.count()).select_from(SSMember).where(
        SSMember.room_id == rid, SSMember.status == M_ACTIVE, SSMember.timer_joined.is_(True))) or 0
    return {"enabled": room.timer_enabled, "timer": _view(t, utcnow()) if t else None,
            "joined": joined, "me_joined": mem.timer_joined}


@router.post("/rooms/{rid}/timer")
def group_timer_control(rid: int, body: TimerIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "timer.control")
    if not room.timer_enabled:
        raise HTTPException(403, "تایمر گروهی در این اتاق غیرفعال است")
    rate_limit(f"ss:timerctl:{user.id}", 30, 60)
    now = utcnow()
    t = db.scalar(select(SSTimer).where(SSTimer.room_id == rid).with_for_update())
    if t is None:
        t = SSTimer(room_id=rid); db.add(t); db.flush()
    try:
        TM.apply(t, body.action, now, _params(body))
    except ValueError:
        raise HTTPException(409, "این کنش در وضعیت فعلی تایمر ممکن نیست")
    if body.action == "start":
        mem.timer_joined = True               # میزبان خودش در جلسه است
    elif body.action == "reset":              # پایان جلسه‌ی گروهی: همه از جلسه خارج می‌شوند
        db.execute(update(SSMember).where(SSMember.room_id == rid).values(timer_joined=False))
    push(db, room, "timer", {"action": body.action})
    db.commit()
    return {"timer": _view(t, now)}


# ---------- تایمر شخصی ----------
def _log_focus(db: Session, user: User, now, seconds: float, end=None) -> None:
    minutes = int(seconds // 60)
    if minutes < 1:
        return
    end = end or now
    db.add(SSStudyLog(user_id=user.id, room_id=None, started_at=end - timedelta(minutes=minutes), ended_at=end,
                      minutes=min(minutes, 720), source="personal"))


def _personal(db: Session, user: User, now) -> SSPersonalTimer:
    """ردیف تایمر کاربر با قفل؛ بخش‌های تمرکز کاملاً تمام‌شده همین‌جا یک‌بار و اتمی در آمار ثبت می‌شوند."""
    t = db.scalar(select(SSPersonalTimer).where(SSPersonalTimer.user_id == user.id).with_for_update())
    if t is None:
        t = SSPersonalTimer(user_id=user.id); db.add(t); db.flush()
    for d in TM.settle(t, now):
        _log_focus(db, user, now, d.seconds, end=d.end)
    return t


@router.get("/study/timer")
def personal_get(user: User = Depends(ss_user), db: Session = Depends(get_db)):
    now = utcnow()
    t = _personal(db, user, now)
    db.commit()
    return {"timer": _view(t, now)}


@router.post("/study/timer")
def personal_control(body: TimerIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    rate_limit(f"ss:ptimer:{user.id}", 40, 60)
    now = utcnow()
    t = _personal(db, user, now)
    try:
        done, partial = TM.apply(t, body.action, now, _params(body))
    except ValueError:
        raise HTTPException(409, "این کنش در وضعیت فعلی تایمر ممکن نیست")
    for d in done:
        _log_focus(db, user, now, d.seconds, end=d.end)
    _log_focus(db, user, now, partial)        # تمرکز نیمه‌کاره‌ای که با skip/reset رها شد
    db.commit()
    return {"timer": _view(t, now)}
