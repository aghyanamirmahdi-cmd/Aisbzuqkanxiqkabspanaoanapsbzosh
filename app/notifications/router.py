from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import current_user, require_staff
from app.users.models import User
from .models import Notification, NotificationRead

router = APIRouter(tags=["notifications"])


def visible(user):
    return or_(Notification.user_id.is_(None), Notification.user_id == user.id)


@router.get("/api/notifications")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    read = set(db.scalars(select(NotificationRead.notification_id).where(NotificationRead.user_id == user.id)))
    rows = db.scalars(select(Notification).where(visible(user)).order_by(Notification.id.desc()).limit(50))
    return [dict(id=n.id, title=n.title, body=n.body, created_at=n.created_at.isoformat(), read=n.id in read) for n in rows]


@router.post("/api/notifications/{nid}/read", status_code=204)
def mark_read(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.scalar(select(Notification).where(Notification.id == nid, visible(user)))
    if not n:
        raise HTTPException(404, "اعلان یافت نشد")
    if not db.scalar(select(NotificationRead.id).where(NotificationRead.user_id == user.id,
                                                       NotificationRead.notification_id == nid)):
        db.add(NotificationRead(user_id=user.id, notification_id=nid))
        db.commit()


class NotifyIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=4000)
    user_id: int | None = None


@router.post("/api/admin/notifications", status_code=201)
def create(body: NotifyIn, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    if body.user_id and not db.get(User, body.user_id):
        raise HTTPException(404, "کاربر یافت نشد")
    n = Notification(**body.model_dump())
    db.add(n)
    audit(db, staff, "notification.create", str(body.user_id or "all"), request=request)
    db.commit()
    return dict(id=n.id)
