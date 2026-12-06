"""StudySpace S2: گفت‌وگوی اتاق (متن، پاسخ، حذف، گزارش، محدودیت نرخ)."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.security import rate_limit
from app.users.models import User

from .common import cfg, clean, iso, need, push, ss_user
from .models import SSMessage, SSReport, SSUserLimit
from .perms import can, can_chat_send

router = APIRouter(tags=["study_space"])


class MsgIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    reply_to: Optional[int] = None


def _msg_dict(m: SSMessage, name: str, uid: int) -> dict:
    return {"id": m.id, "user_id": m.user_id, "name": name or "", "body": "" if m.deleted else m.body,
            "deleted": m.deleted, "reply_to": m.reply_to, "system": m.system, "mine": m.user_id == uid,
            "created_at": iso(m.created_at)}


@router.get("/rooms/{rid}/messages")
def get_messages(rid: int, after: int = 0, limit: int = 50, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "chat.read")
    limit = max(1, min(limit, 100))
    st = select(SSMessage, User.name).outerjoin(User, User.id == SSMessage.user_id).where(SSMessage.room_id == rid)
    if after > 0:
        rows = db.execute(st.where(SSMessage.id > after).order_by(SSMessage.id).limit(limit)).all()
    else:
        rows = list(reversed(db.execute(st.order_by(SSMessage.id.desc()).limit(limit)).all()))
    return {"messages": [_msg_dict(m, n, user.id) for m, n in rows], "chat_enabled": room.allow_chat and cfg(db)["chat_enabled"]}


@router.post("/rooms/{rid}/messages", status_code=201)
def send_message(rid: int, body: MsgIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    c = cfg(db)
    lim = db.get(SSUserLimit, user.id)
    if not can_chat_send(room, mem, bool(lim and lim.banned), c["chat_enabled"]):
        raise HTTPException(403, "گفت‌وگو در این اتاق غیرفعال است")
    text = clean(body.body, c["chat_max_len"], True)
    if not text:
        raise HTTPException(422, "پیام خالی است")
    recent = db.scalar(select(func.count()).select_from(SSMessage).where(
        SSMessage.room_id == rid, SSMessage.user_id == user.id,
        SSMessage.created_at > utcnow() - timedelta(seconds=60))) or 0
    if recent >= c["chat_rate_per_min"]:
        raise HTTPException(429, "ارسال پیام بیش از حد؛ کمی صبر کنید")
    rate_limit(f"ss:chat:{user.id}", 120, 60)
    if body.reply_to is not None:
        parent = db.get(SSMessage, body.reply_to)
        if not parent or parent.room_id != rid:   # IDOR: پاسخ به پیام اتاق دیگر
            raise HTTPException(422, "پیام مرجع نامعتبر است")
    m = SSMessage(room_id=rid, user_id=user.id, body=text, reply_to=body.reply_to)
    db.add(m); db.flush()
    push(db, room, "chat", {"id": m.id})
    db.commit()
    return _msg_dict(m, user.name, user.id)


@router.delete("/rooms/{rid}/messages/{mid}")
def delete_message(rid: int, mid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "chat.read")
    m = db.get(SSMessage, mid)
    if not m or m.room_id != rid:
        raise HTTPException(404, "یافت نشد")
    if m.user_id != user.id and not can(action="chat.delete_any", room=room, member=mem):
        raise HTTPException(403, "دسترسی غیرمجاز")
    m.deleted = True
    push(db, room, "chat.deleted", {"id": mid})
    if m.user_id != user.id:
        audit(db, user, "study_space.chat.delete", f"room:{rid}", {"message": mid}, request)
    db.commit()
    return {"ok": True}


class ReportIn(BaseModel):
    reason: str = Field("", max_length=500)


@router.post("/rooms/{rid}/messages/{mid}/report", status_code=201)
def report_message(rid: int, mid: int, body: ReportIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "chat.read")
    m = db.get(SSMessage, mid)
    if not m or m.room_id != rid:
        raise HTTPException(404, "یافت نشد")
    rate_limit(f"ss:report:{user.id}", 10, 3600)
    db.add(SSReport(room_id=rid, message_id=mid, reporter_id=user.id, reason=clean(body.reason, 500)))
    if cfg(db)["report_policy"] == "auto_hide":
        m.deleted = True
    audit(db, user, "study_space.chat.report", f"room:{rid}", {"message": mid}, request)
    db.commit()
    return {"ok": True}


@router.get("/rooms/{rid}/reports")
def list_reports(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    need(db, user, rid, "chat.delete_any")
    rows = db.scalars(select(SSReport).where(SSReport.room_id == rid, SSReport.status == "open").order_by(SSReport.id.desc()).limit(100))
    return {"reports": [{"id": r.id, "message_id": r.message_id, "reason": r.reason, "created_at": iso(r.created_at)} for r in rows]}


@router.post("/rooms/{rid}/reports/{pid}/resolve")
def resolve_report(rid: int, pid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    need(db, user, rid, "chat.delete_any")
    r = db.get(SSReport, pid)
    if not r or r.room_id != rid:
        raise HTTPException(404, "یافت نشد")
    r.status = "resolved"
    db.commit()
    return {"ok": True}
