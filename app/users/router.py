from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.core.deps import current_user
from app.core.models import ActivityLog
from app.modules.models import Module
from app.modules.router import list_for_user
from app.notifications.models import Notification, NotificationRead
from app.subscriptions.router import mine as my_subscriptions
from .models import Note, User

router = APIRouter(prefix="/api/me", tags=["me"])


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.notifications.router import visible
    read = select(NotificationRead.notification_id).where(NotificationRead.user_id == user.id)
    unread = db.scalar(select(func.count(Notification.id)).where(visible(user), Notification.id.not_in(read)))
    return dict(modules=list_for_user(user, db), subscription=my_subscriptions(user, db)["subscriptions"][:3],
                unread=unread, notes=db.scalar(select(func.count(Note.id)).where(Note.user_id == user.id)))


class SettingsIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    theme: str | None = Field(None, pattern=r"^(light|dark)$")
    module_order: list[str] | None = Field(None, max_length=200)


@router.patch("/settings")
def settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    prefs = dict(user.prefs or {})
    if body.name:
        user.name = body.name.strip()
    if body.theme:
        prefs["theme"] = body.theme
    if body.module_order is not None:
        known = set(db.scalars(select(Module.key)))
        prefs["module_order"] = [k for k in body.module_order if k in known]
    user.prefs = prefs
    db.commit()
    return dict(name=user.name, prefs=user.prefs)


@router.get("/activity")
def my_activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ActivityLog).where(ActivityLog.user_id == user.id).order_by(ActivityLog.id.desc()).limit(50))
    return [dict(action=a.action, meta=a.meta, created_at=a.created_at.isoformat()) for a in rows]


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=50_000)


def _n(n: Note):
    return dict(id=n.id, title=n.title, body=n.body, updated_at=n.updated_at.isoformat())


def _own(db, user, nid) -> Note:
    n = db.scalar(select(Note).where(Note.id == nid, Note.user_id == user.id))
    if not n:
        raise HTTPException(404, "یادداشت یافت نشد")
    return n


@router.get("/notes")
def notes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_n(n) for n in db.scalars(select(Note).where(Note.user_id == user.id).order_by(Note.updated_at.desc()).limit(500))]


@router.post("/notes", status_code=201)
def note_create(body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = Note(user_id=user.id, **body.model_dump())
    db.add(n); db.commit()
    return _n(n)


@router.put("/notes/{nid}")
def note_update(nid: int, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = _own(db, user, nid)
    n.title, n.body = body.title, body.body
    db.commit()
    return _n(n)


@router.delete("/notes/{nid}", status_code=204)
def note_delete(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, user, nid)); db.commit()
