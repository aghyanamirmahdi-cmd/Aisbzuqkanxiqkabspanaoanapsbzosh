"""StudySpace S4: آمار مطالعه‌ی من و آمار گروهی اتاق برای میزبان. فقط از SSStudyLog (دقیقه‌ها را فقط سرور ثبت می‌کند)."""
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.users.models import User

from .common import iso, need, ss_user
from .models import M_ACTIVE, SSMember, SSRoom, SSStudyLog, SSTestResult
from .sessions import close_stale

router = APIRouter(tags=["study_space"])


@router.get("/study/stats")
def my_stats(days: int = 30, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    days = max(1, min(days, 365))
    close_stale(db, user.id)            # جلسه‌ی رهاشده در آخرین زمان دیده‌شدن بسته و ثبت شود
    db.commit()
    since = utcnow() - timedelta(days=days)
    rows = list(db.scalars(select(SSStudyLog).where(SSStudyLog.user_id == user.id, SSStudyLog.ended_at >= since)
                           .order_by(SSStudyLog.id.desc()).limit(5000)))
    total = sum(r.minutes for r in rows)
    daily: dict[str, int] = {}
    for r in rows:
        k = r.ended_at.date().isoformat()
        daily[k] = daily.get(k, 0) + r.minutes
    all_time = db.execute(select(func.coalesce(func.sum(SSStudyLog.minutes), 0), func.count()).where(
        SSStudyLog.user_id == user.id)).one()
    created = db.scalar(select(func.count()).select_from(SSRoom).where(SSRoom.owner_id == user.id)) or 0
    joined = db.scalar(select(func.count()).select_from(SSMember).where(
        SSMember.user_id == user.id, SSMember.status == M_ACTIVE)) or 0
    books = len({r.file_id for r in rows if r.file_id})
    tests = db.execute(select(func.count(), func.coalesce(func.avg(100.0 * SSTestResult.correct / SSTestResult.total), 0))
                       .where(SSTestResult.user_id == user.id)).one()
    return {"days": days, "minutes": total, "sessions": len(rows),
            "avg_minutes": round(total / len(rows), 1) if rows else 0, "active_days": len(daily),
            "books": books, "rooms_created": created, "rooms_joined": joined,
            "all_time": {"minutes": int(all_time[0]), "sessions": int(all_time[1])},
            "tests": {"count": int(tests[0]), "avg_percent": round(float(tests[1]))},
            "daily": [{"date": k, "minutes": v} for k, v in sorted(daily.items())],
            "history": [{"id": r.id, "room_id": r.room_id, "source": r.source, "minutes": r.minutes,
                         "started_at": iso(r.started_at), "ended_at": iso(r.ended_at),
                         "page_from": r.page_from, "page_to": r.page_to} for r in rows[:50]]}


@router.get("/rooms/{rid}/stats")
def room_stats(rid: int, days: int = 30, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    """آمار گروهی برای میزبان: فقط مطالعه‌ی انجام‌شده «داخل همین اتاق»؛ مطالعه‌ی خصوصی افراد در جای دیگر دیده نمی‌شود."""
    room, mem = need(db, user, rid, "room.edit")
    days = max(1, min(days, 365))
    since = utcnow() - timedelta(days=days)
    rows = db.execute(select(SSStudyLog.user_id, User.name, func.sum(SSStudyLog.minutes), func.count())
                      .join(User, User.id == SSStudyLog.user_id)
                      .where(SSStudyLog.room_id == rid, SSStudyLog.ended_at >= since)
                      .group_by(SSStudyLog.user_id, User.name).order_by(func.sum(SSStudyLog.minutes).desc())).all()
    members = [{"user_id": u, "name": n, "minutes": int(m), "sessions": int(c)} for u, n, m, c in rows]
    return {"days": days, "total_minutes": sum(m["minutes"] for m in members), "members": members}
