"""StudySpace S4: حضور (heartbeat)، ترجیحات عضو، مطالعه‌ی گروهی (دنبال‌کردن میزبان) و polling با cursor.

اصول:
- همه‌چیز عضو‌محور و از need()/can()؛ اخراج/مسدودسازی = ۴۰۴ فوری روی همین endpointها.
- هیچ‌کس مجبور به اشتراک صفحه نمی‌شود: `page` دیگران فقط با رضایت خودشان (share_page) و اگر اتاق اجازه دهد دیده می‌شود،
  و سرور هیچ‌وقت صفحه‌ی کسی را عوض نمی‌کند؛ «دنبال‌کردن» فقط ترجیح خود عضو است و کلاینت اجرا می‌کند.
- polling: رویدادها فقط {نوع، شناسه}‌اند (بدون داده‌ی حساس)؛ جزئیات با GET جدا گرفته می‌شود."""
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.security import rate_limit
from app.users.models import User

from . import timer as TM
from .common import cfg, iso, need, online_cutoff, push, ss_user
from .models import M_ACTIVE, SSEvent, SSMember, SSRoom, SSTimer
from .perms import can
from .sessions import GAP_S, close_session, drop_snapshot

router = APIRouter(tags=["study_space"])
WATCH_TTL_S = 15
EVENT_KEEP = timedelta(days=1)
MAX_PAGE = 100000


def _share_ok(room: SSRoom) -> None:
    if not room.allow_share_page:
        raise HTTPException(403, "اشتراک‌گذاری صفحه در این اتاق غیرفعال است")


def _timer_row(db: Session, rid: int) -> SSTimer | None:
    return db.get(SSTimer, rid)


def timer_status(tv: dict | None, joined: bool, online: bool) -> str | None:
    """وضعیت عضو در جلسه‌ی تمرکز گروهی: reading | break | away (موقتاً خارج) | done؛ None اگر عضو نیست."""
    if not joined or not tv or tv["phase"] == "idle":
        return None
    if tv["phase"] == "done":
        return "done"
    if not online:
        return "away"
    return "break" if tv["phase"] in ("short", "long") else "reading"


def presence_list(db: Session, room: SSRoom, viewer_id: int, tv: dict | None) -> list[dict]:
    cut = online_cutoff()
    live_ok = room.allow_share_page and cfg(db)["peek_enabled"]
    rows = db.execute(select(SSMember, User.name).join(User, User.id == SSMember.user_id).where(
        SSMember.room_id == room.id, SSMember.status == M_ACTIVE).order_by(SSMember.joined_at).limit(200)).all()
    out = []
    for m, name in rows:
        online = m.last_seen > cut
        see_page = m.user_id == viewer_id or (room.allow_share_page and m.share_page)
        out.append({"user_id": m.user_id, "name": name, "role": m.role, "online": online,
                    "state": m.state if online else "away", "page": m.page if see_page else None,
                    "timer": timer_status(tv, m.timer_joined, online), "sharing_live": bool(live_ok and m.share_live),
                    "last_seen": iso(m.last_seen)})
    return out


def _state(room: SSRoom) -> dict:
    return {"v": room.v, "book_id": room.book_id, "host_page": room.host_page, "group_on": room.group_on,
            "allow_chat": room.allow_chat, "allow_share_page": room.allow_share_page, "timer_enabled": room.timer_enabled}


# ---------- ساعت سرور ----------
@router.get("/time")
def server_time(user: User = Depends(ss_user)):
    """برای هم‌ساز کردن ساعت مرورگر با سرور (کمترین RTT)؛ تایمر هیچ‌وقت به ساعت مرورگر تکیه نمی‌کند."""
    return {"now_ms": TM.to_ms(utcnow())}


# ---------- heartbeat / حضور ----------
class PresenceIn(BaseModel):
    state: Literal["reading", "break", "away"] = "reading"
    page: Optional[int] = Field(None, ge=1, le=MAX_PAGE)
    file_id: Optional[int] = None


@router.post("/rooms/{rid}/presence")
def presence(rid: int, body: PresenceIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    rate_limit(f"ss:hb:{user.id}:{rid}", 40, 60)
    now = utcnow()
    # قطع طولانی: جلسه‌ی قبلی در آخرین زمان دیده‌شدن بسته می‌شود، نه در لحظه‌ی بازگشت
    if mem.session_started_at is not None and (now - mem.last_seen).total_seconds() > GAP_S:
        close_session(db, room, mem, end=mem.last_seen)
    # کتاب: فقط کتاب فعلی اتاق پذیرفته می‌شود (ادعای کتاب دلخواه = نادیده)
    new_file = room.book_id if (room.book_id and body.file_id == room.book_id) else None
    if mem.session_started_at is not None and new_file != mem.file_id:
        close_session(db, room, mem, end=now)
    mem.file_id = new_file
    if body.page is not None:
        mem.page = body.page
    changed = mem.state != body.state
    if body.state == "reading":
        if mem.session_started_at is None:
            mem.session_started_at, mem.session_from_page = now, mem.page
    else:
        close_session(db, room, mem, end=now)
    mem.state, mem.last_seen = body.state, now
    if changed:
        push(db, room, "presence", {"uid": user.id})
    watchers: list[str] = []
    if mem.share_live:
        cut = now - timedelta(seconds=WATCH_TTL_S)
        watchers = list(db.scalars(select(User.name).join(SSMember, SSMember.user_id == User.id).where(
            SSMember.room_id == rid, SSMember.status == M_ACTIVE, SSMember.watch_uid == user.id,
            SSMember.watch_at > cut).limit(8)))
    db.commit()
    return {"ok": True, "now_ms": TM.to_ms(now), "watched": bool(watchers), "watchers": watchers,
            "session_open": mem.session_started_at is not None}


# ---------- ترجیحات عضو ----------
class PrefsIn(BaseModel):
    share_page: Optional[bool] = None      # رضایت به نمایش شماره‌ی صفحه‌ی من
    following: Optional[bool] = None       # دنبال‌کردن صفحه‌ی میزبان (اجرای آن با کلاینت من)
    timer_joined: Optional[bool] = None    # پیوستن به جلسه‌ی تمرکز گروهی
    share_live: Optional[bool] = None      # رضایت به «نگاه زنده» به تست HTML من (پیش‌فرض خاموش)


@router.patch("/rooms/{rid}/me")
def set_prefs(rid: int, body: PrefsIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    d = body.model_dump(exclude_unset=True)
    if any(d.get(k) for k in ("share_page", "following", "share_live")):
        _share_ok(room)
    if d.get("share_live") and not cfg(db)["peek_enabled"]:
        raise HTTPException(403, "نگاه زنده توسط مدیر سایت غیرفعال شده است")
    if d.get("timer_joined"):
        if not room.timer_enabled or not can(action="timer.join", room=room, member=mem):
            raise HTTPException(403, "تایمر گروهی در این اتاق فعال نیست")
    for k in ("share_page", "following", "timer_joined", "share_live"):
        if d.get(k) is not None:
            setattr(mem, k, bool(d[k]))
    if d.get("share_live") is False:        # پس‌گرفتن رضایت: عکس لحظه‌ای پاک و تماشاگران قطع می‌شوند
        drop_snapshot(rid, user.id)
        db.execute(update(SSMember).where(SSMember.room_id == rid, SSMember.watch_uid == user.id).values(
            watch_uid=None, watch_at=None))
    if "timer_joined" in d or "share_live" in d:
        push(db, room, "presence", {"uid": user.id})
    db.commit()
    return {"share_page": mem.share_page, "following": mem.following, "timer_joined": mem.timer_joined,
            "share_live": mem.share_live}


# ---------- مطالعه‌ی گروهی ----------
class HostPageIn(BaseModel):
    page: int = Field(ge=1, le=MAX_PAGE)


@router.put("/rooms/{rid}/host-page")
def set_host_page(rid: int, body: HostPageIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    """میزبان صفحه‌ای را برای اعضا نشان می‌دهد؛ فقط مرجع مشترک است و صفحه‌ی هیچ عضوی را تغییر نمی‌دهد."""
    room, mem = need(db, user, rid, "group.offer")
    _share_ok(room)
    if not room.book_id:
        raise HTTPException(409, "ابتدا یک کتاب برای اتاق تنظیم کنید")
    room.host_page = body.page
    push(db, room, "host.page", {"page": body.page}, bump=True)
    db.commit()
    return {"ok": True, "host_page": room.host_page}


class GroupIn(BaseModel):
    on: bool


@router.post("/rooms/{rid}/group")
def set_group(rid: int, body: GroupIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    """پیشنهاد «مطالعه‌ی گروهی هماهنگ». فقط اعلان است؛ پیوستن را هر عضو خودش با following انتخاب می‌کند."""
    room, mem = need(db, user, rid, "group.offer")
    _share_ok(room)
    if body.on and not room.book_id:
        raise HTTPException(409, "ابتدا یک کتاب برای اتاق تنظیم کنید")
    room.group_on = body.on
    push(db, room, "group", {"on": body.on}, bump=True)
    db.commit()
    return {"ok": True, "group_on": room.group_on}


# ---------- polling با cursor ----------
@router.get("/rooms/{rid}/poll")
def poll(rid: int, cursor: Optional[int] = None, v: int = 0, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    """cursor خالی = شروع (فقط cursor فعلی + وضعیت کامل، بدون بازپخش تاریخچه). resync=true یعنی رویدادها از دست رفته‌اند؛
    کلاینت وضعیت کامل را از همین پاسخ می‌گیرد. اخراج/مسدودی/پایان اتاق = ۴۰۴/۴۰۹ از need()."""
    room, me = need(db, user, rid)
    rate_limit(f"ss:poll:{user.id}", 120, 60)
    now = utcnow()
    head = db.scalar(select(func.max(SSEvent.id)).where(SSEvent.room_id == rid)) or 0
    resync = False
    events: list[SSEvent] = []
    more = False
    if cursor is None:
        db.execute(delete(SSEvent).where(SSEvent.room_id == rid, SSEvent.created_at < now - EVENT_KEEP))
        out_cursor = head
    elif cursor < 0 or cursor > head:
        resync, out_cursor = True, head
    else:
        oldest = db.scalar(select(func.min(SSEvent.id)).where(SSEvent.room_id == rid))
        if oldest is not None and cursor < oldest - 1:
            resync, out_cursor = True, head
        else:
            rows = list(db.scalars(select(SSEvent).where(SSEvent.room_id == rid, SSEvent.id > cursor)
                                   .order_by(SSEvent.id).limit(101)))
            more, events = len(rows) > 100, rows[:100]
            out_cursor = events[-1].id if events else cursor
    can_approve = can(action="members.approve", room=room, member=me)
    ev = [{"id": e.id, "kind": e.kind, "payload": e.payload or {}, "at": iso(e.created_at)}
          for e in events if e.kind != "member.request" or can_approve]
    tmr = _timer_row(db, rid)
    tv = TM.view(tmr, now) if tmr else None
    out = {"cursor": out_cursor, "events": ev, "more": more, "resync": resync, "now_ms": TM.to_ms(now),
           "presence": presence_list(db, room, user.id, tv), "timer": tv,
           "next_in": 1 if more else (3 if ev else 6)}
    if cursor is None or resync or v != room.v:
        out["state"] = _state(room)
    db.commit()    # prune
    return out
