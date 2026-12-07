"""StudySpace S5: API مدیریت کل سامانه (فقط staff). هر تغییر audit می‌شود؛ محتوای پیام‌ها و فایل‌های خصوصی
(بجز پیام گزارش‌شده برای رسیدگی) از این API بیرون نمی‌آید. آمار/بازبینی فایل‌ها و تنظیمات در router.py/library.py هستند."""
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import require_staff
from app.core.models import AuditLog
from app.users.models import ADMIN, OWNER, ROLE_RANK, User

from . import timer as TM
from .common import cfg, iso, online_cutoff, push
from .health import test_counts
from .models import (M_ACTIVE, M_LEFT, M_PENDING, SSFile, SSMember, SSMessage, SSReport, SSRoom, SSStudyLog,
                     SSTimer, SSUserLimit)
from .rooms import purge_room
from .sessions import member_gone, room_ended

router = APIRouter(prefix="/admin", tags=["study_space"])


def _room_or_404(db: Session, rid: int) -> SSRoom:
    r = db.get(SSRoom, rid)
    if not r:
        raise HTTPException(404, "اتاق یافت نشد")
    return r


def _limits(l: SSUserLimit | None) -> dict:
    return {"can_create": l.can_create if l else True, "can_upload": l.can_upload if l else True,
            "banned": l.banned if l else False, "upload_quota_mb": l.upload_quota_mb if l else None,
            "reason": l.reason if l else ""}


# ---------- نمای کلی ----------
@router.get("/overview")
def overview(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    now = utcnow()
    cnt = lambda *w: int(db.scalar(select(func.count()).select_from(SSRoom).where(*w)) or 0)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    mins = lambda since: int(db.scalar(select(func.coalesce(func.sum(SSStudyLog.minutes), 0)).where(
        SSStudyLog.ended_at >= since, SSStudyLog.is_test.is_(False))) or 0)
    live_rooms = select(SSRoom.id).where(SSRoom.status == "active")
    files = lambda st: db.execute(select(func.count(), func.coalesce(func.sum(SSFile.size), 0)).where(
        SSFile.status == st)).one()
    fa, fp = files("active"), files("pending")
    return {
        "rooms": {"active": cnt(SSRoom.status == "active"), "closed": cnt(SSRoom.status == "closed"),
                  "disabled": cnt(SSRoom.status == "disabled"),
                  "public": cnt(SSRoom.status == "active", SSRoom.visibility == "public"),
                  "private": cnt(SSRoom.status == "active", SSRoom.visibility == "private"),
                  "unlisted": cnt(SSRoom.status == "active", SSRoom.visibility == "unlisted")},
        "members_active": int(db.scalar(select(func.count()).select_from(SSMember).where(
            SSMember.status == M_ACTIVE, SSMember.room_id.in_(live_rooms))) or 0),
        "online_now": int(db.scalar(select(func.count()).select_from(SSMember).where(
            SSMember.status == M_ACTIVE, SSMember.last_seen > online_cutoff(), SSMember.room_id.in_(live_rooms))) or 0),
        "files": {"active": int(fa[0]), "pending": int(fp[0]), "total_bytes": int(fa[1]) + int(fp[1])},
        "reports_open": int(db.scalar(select(func.count()).select_from(SSReport).where(SSReport.status == "open")) or 0),
        "minutes_today": mins(day0), "minutes_7d": mins(now - timedelta(days=7)),
        "test_data": test_counts(db),
    }


# ---------- اتاق‌ها ----------
@router.get("/rooms")
def list_rooms(q: str = "", status: str = "", visibility: str = "", limit: int = 30, offset: int = 0,
               user: User = Depends(require_staff), db: Session = Depends(get_db)):
    cut = online_cutoff()
    cnt = (select(SSMember.room_id.label("rid"), func.count().label("n"),
                  func.sum(case((SSMember.last_seen > cut, 1), else_=0)).label("on"))
           .where(SSMember.status == M_ACTIVE).group_by(SSMember.room_id).subquery())
    rep = (select(SSReport.room_id.label("rid"), func.count().label("c")).where(SSReport.status == "open")
           .group_by(SSReport.room_id).subquery())
    st = (select(SSRoom, User.id, User.name, func.coalesce(cnt.c.n, 0), func.coalesce(cnt.c.on, 0),
                 func.coalesce(rep.c.c, 0))
          .join(User, User.id == SSRoom.owner_id).outerjoin(cnt, cnt.c.rid == SSRoom.id)
          .outerjoin(rep, rep.c.rid == SSRoom.id))
    q = q.strip()[:80]
    if q:
        st = st.where(or_(SSRoom.title.contains(q, autoescape=True), User.name.contains(q, autoescape=True)))
    if status in ("active", "closed", "disabled"):
        st = st.where(SSRoom.status == status)
    if visibility in ("public", "private", "unlisted"):
        st = st.where(SSRoom.visibility == visibility)
    total = int(db.scalar(st.with_only_columns(func.count(SSRoom.id)).order_by(None)) or 0)
    rows = db.execute(st.order_by(SSRoom.last_active_at.desc()).limit(max(1, min(limit, 100)))
                      .offset(max(0, offset))).all()
    timers = {t.room_id: t for t in db.scalars(select(SSTimer).where(SSTimer.room_id.in_([r[0].id for r in rows] or [0])))}
    out = []
    for r, oid, oname, n, on, rc in rows:
        t = timers.get(r.id)
        out.append({"id": r.id, "title": r.title, "owner": {"id": oid, "name": oname}, "visibility": r.visibility,
                    "status": r.status, "members": int(n), "online": int(on),
                    "live": bool(int(on) > 0 or (t is not None and TM.running(t))), "reports_open": int(rc),
                    "is_test": r.is_test, "created_at": iso(r.created_at), "last_active_at": iso(r.last_active_at)})
    return {"rooms": out, "total": total}


@router.get("/rooms/{rid}")
def room_detail(rid: int, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    r = _room_or_404(db, rid)
    owner = db.get(User, r.owner_id)
    cut = online_cutoff()
    mem = db.execute(select(SSMember, User.name).join(User, User.id == SSMember.user_id).where(
        SSMember.room_id == rid, SSMember.status.in_((M_ACTIVE, M_PENDING, "kicked", "banned"))).order_by(SSMember.joined_at).limit(500)).all()
    ev = db.execute(select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.actor_id).where(
        AuditLog.target == f"room:{rid}").order_by(AuditLog.id.desc()).limit(30)).all()
    return {"id": r.id, "title": r.title, "description": r.description, "category": r.category,
            "visibility": r.visibility, "status": r.status, "join_policy": r.join_policy, "max_members": r.max_members,
            "has_password": bool(r.password_hash), "allow_chat": r.allow_chat, "allow_upload": r.allow_upload,
            "allow_invite": r.allow_invite, "allow_share_page": r.allow_share_page, "timer_enabled": r.timer_enabled,
            "has_book": bool(r.book_id), "group_on": r.group_on, "is_test": r.is_test,
            "owner": {"id": r.owner_id, "name": owner.name if owner else ""},
            "created_at": iso(r.created_at), "last_active_at": iso(r.last_active_at), "closed_at": iso(r.closed_at),
            "members": [{"user_id": m.user_id, "name": n, "role": m.role, "status": m.status,
                         "online": m.status == M_ACTIVE and m.last_seen > cut} for m, n in mem],
            "audit": [{"action": a.action, "created_at": iso(a.created_at), "actor": n or ""} for a, n in ev]}


class RoomAdminPatch(BaseModel):
    visibility: Optional[Literal["public", "private", "unlisted"]] = None
    status: Optional[Literal["active", "disabled"]] = None


@router.patch("/rooms/{rid}")
def patch_room(rid: int, body: RoomAdminPatch, request: Request, user: User = Depends(require_staff),
               db: Session = Depends(get_db)):
    r = _room_or_404(db, rid)
    d = body.model_dump(exclude_unset=True)
    if d.get("visibility") == "public" and not cfg(db)["public_rooms_enabled"]:
        raise HTTPException(403, "اتاق عمومی در حال حاضر غیرفعال است")
    if d.get("visibility") is not None:
        r.visibility = d["visibility"]
    st = d.get("status")
    if st == "disabled" and r.status != "disabled":
        r.status = "disabled"
        room_ended(db, r)
        push(db, r, "room.disabled", bump=True)
    elif st == "active" and r.status != "active":
        r.status, r.closed_at, r.last_active_at = "active", None, utcnow()
        push(db, r, "room.updated", bump=True)
    elif d.get("visibility") is not None:
        push(db, r, "room.updated", bump=True)
    audit(db, user, "study_space.admin.room.patch", f"room:{rid}", d, request)
    db.commit()
    return {"id": r.id, "visibility": r.visibility, "status": r.status}


@router.post("/rooms/{rid}/end-session")
def end_session(rid: int, request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    r = _room_or_404(db, rid)
    n = 0
    for m in db.scalars(select(SSMember).where(SSMember.room_id == rid, SSMember.status == M_ACTIVE)):
        if m.session_started_at is not None or m.timer_joined or m.share_live:
            n += 1
        member_gone(db, r, m)            # جلسه‌ی مطالعه بسته و ثبت می‌شود؛ عضویت حفظ می‌شود
    t = db.get(SSTimer, rid)
    if t is not None:
        TM.apply(t, "reset", utcnow())
    r.group_on = False
    push(db, r, "timer", {"action": "reset"}, bump=True)
    audit(db, user, "study_space.admin.room.end_session", f"room:{rid}", {"members": n}, request)
    db.commit()
    return {"ok": True, "closed_members": n}


class ConfirmDelete(BaseModel):
    confirm_title: str


@router.post("/rooms/{rid}/delete")
def delete_room(rid: int, body: ConfirmDelete, request: Request, user: User = Depends(require_staff),
                db: Session = Depends(get_db)):
    r = _room_or_404(db, rid)
    if body.confirm_title.strip() != r.title:
        raise HTTPException(422, "تأییدیه حذف مطابقت ندارد")
    title = r.title
    purge_room(db, r)
    audit(db, user, "study_space.admin.room.delete", f"room:{rid}", {"title": title}, request)
    db.commit()
    return {"ok": True}


# ---------- گزارش تخلفات ----------
@router.get("/reports")
def reports(status: str = "open", limit: int = 50, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    author, reporter = aliased(User), aliased(User)
    st = (select(SSReport, SSRoom.title, SSMessage, author.name, reporter.name)
          .join(SSRoom, SSRoom.id == SSReport.room_id)
          .outerjoin(SSMessage, SSMessage.id == SSReport.message_id)
          .outerjoin(author, author.id == SSMessage.user_id)
          .outerjoin(reporter, reporter.id == SSReport.reporter_id))
    if status in ("open", "resolved"):
        st = st.where(SSReport.status == status)
    rows = db.execute(st.order_by(SSReport.id.desc()).limit(max(1, min(limit, 200)))).all()
    return {"reports": [{"id": p.id, "room_id": p.room_id, "room_title": title, "message_id": p.message_id,
                         "message_body": "" if (m is None or m.deleted) else m.body[:1000],
                         "message_author": an or "", "reason": p.reason, "reporter": rn or "", "status": p.status,
                         "created_at": iso(p.created_at)} for p, title, m, an, rn in rows]}


class ResolveIn(BaseModel):
    action: Literal["dismiss", "delete_message", "disable_room"]


@router.post("/reports/{pid}/resolve")
def resolve(pid: int, body: ResolveIn, request: Request, user: User = Depends(require_staff),
            db: Session = Depends(get_db)):
    p = db.get(SSReport, pid)
    if not p:
        raise HTTPException(404, "گزارش یافت نشد")
    if body.action == "delete_message" and p.message_id:
        m = db.get(SSMessage, p.message_id)
        if m and m.room_id == p.room_id:
            m.deleted = True
    elif body.action == "disable_room":
        room = db.get(SSRoom, p.room_id)
        if room and room.status != "disabled":
            room.status = "disabled"
            room_ended(db, room)
            push(db, room, "room.disabled", bump=True)
    p.status = "resolved"
    audit(db, user, "study_space.admin.report.resolve", f"room:{p.room_id}", {"report": pid, "action": body.action}, request)
    db.commit()
    return {"ok": True}


# ---------- کاربران ----------
def _user_row(db: Session, u: User) -> dict:
    sc = lambda *w: int(db.scalar(select(func.count()).select_from(SSRoom).where(*w)) or 0)
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "is_active": u.is_active,
            "rooms_owned": sc(SSRoom.owner_id == u.id),
            "rooms_joined": int(db.scalar(select(func.count()).select_from(SSMember).where(
                SSMember.user_id == u.id, SSMember.status == M_ACTIVE)) or 0),
            "files": int(db.scalar(select(func.count()).select_from(SSFile).where(
                SSFile.owner_id == u.id, SSFile.status.in_(("active", "pending")))) or 0),
            "minutes": int(db.scalar(select(func.coalesce(func.sum(SSStudyLog.minutes), 0)).where(
                SSStudyLog.user_id == u.id)) or 0),
            "limits": _limits(db.get(SSUserLimit, u.id))}


@router.get("/users")
def users(q: str = "", limit: int = 30, offset: int = 0, user: User = Depends(require_staff),
          db: Session = Depends(get_db)):
    st = select(User)
    q = q.strip()[:80]
    if q:
        st = st.where(or_(User.name.contains(q, autoescape=True), User.email.contains(q, autoescape=True)))
    total = int(db.scalar(st.with_only_columns(func.count(User.id))) or 0)
    rows = db.scalars(st.order_by(User.id.desc()).limit(max(1, min(limit, 100))).offset(max(0, offset))).all()
    return {"users": [_user_row(db, u) for u in rows], "total": total}


@router.get("/users/{uid}")
def user_detail(uid: int, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "کاربر یافت نشد")
    owned = db.scalars(select(SSRoom).where(SSRoom.owner_id == uid).order_by(SSRoom.id.desc()).limit(100)).all()
    joined = db.execute(select(SSRoom, SSMember.role).join(SSMember, SSMember.room_id == SSRoom.id).where(
        SSMember.user_id == uid, SSMember.status == M_ACTIVE, SSRoom.owner_id != uid).limit(100)).all()
    logs = db.scalars(select(AuditLog).where(AuditLog.actor_id == uid, AuditLog.action.startswith("study_space.")
                                              ).order_by(AuditLog.id.desc()).limit(30)).all()
    d = _user_row(db, u)
    d.update({"owned_rooms": [{"id": r.id, "title": r.title, "status": r.status, "visibility": r.visibility} for r in owned],
              "member_rooms": [{"id": r.id, "title": r.title, "status": r.status, "visibility": r.visibility, "role": role}
                               for r, role in joined],
              "audit": [{"action": a.action, "target": a.target, "created_at": iso(a.created_at)} for a in logs]})
    return d


class LimitsIn(BaseModel):
    can_create: Optional[bool] = None
    can_upload: Optional[bool] = None
    banned: Optional[bool] = None
    upload_quota_mb: Optional[int] = Field(None, ge=0, le=10240)
    reason: Optional[str] = Field(None, max_length=300)


def _target(db: Session, actor: User, uid: int) -> User:
    t = db.get(User, uid)
    if not t:
        raise HTTPException(404, "کاربر یافت نشد")
    if t.role == OWNER or (ROLE_RANK[t.role] >= ROLE_RANK[ADMIN] and actor.role != OWNER):
        raise HTTPException(403, "این کاربر قابل محدودسازی نیست")
    if t.id == actor.id:
        raise HTTPException(409, "نمی‌توانید خودتان را محدود کنید")
    return t


def _cut_off(db: Session, uid: int, leave: bool) -> list[int]:
    """جلسه‌ها و نگاه زنده‌ی کاربر قطع می‌شود. leave=True: از اتاق‌های غیرمالک خارج هم می‌شود.
    برمی‌گرداند شناسه‌ی اتاق‌هایی که کاربر مالک آن‌هاست (دست‌نخورده می‌مانند تا ادمین تصمیم بگیرد)."""
    owned: list[int] = []
    for m in db.scalars(select(SSMember).where(SSMember.user_id == uid, SSMember.status.in_((M_ACTIVE, M_PENDING)))):
        room = db.get(SSRoom, m.room_id)
        if not room:
            continue
        if m.status == M_ACTIVE:
            member_gone(db, room, m)
        if leave and m.role != "owner":
            m.status = M_LEFT
            push(db, room, "member.kicked", {"uid": uid}, bump=True)
        elif m.role == "owner":
            owned.append(room.id)
    db.execute(update(SSMember).where(SSMember.watch_uid == uid).values(watch_uid=None, watch_at=None))
    return owned


@router.put("/users/{uid}/limits")
def set_limits(uid: int, body: LimitsIn, request: Request, user: User = Depends(require_staff),
               db: Session = Depends(get_db)):
    t = _target(db, user, uid)
    d = body.model_dump(exclude_unset=True)
    l = db.get(SSUserLimit, uid)
    if l is None:
        l = SSUserLimit(user_id=uid, can_create=True, can_upload=True, banned=False, reason="")
        db.add(l)
    was = l.banned
    for k, v in d.items():
        if k in ("can_create", "can_upload", "banned") and v is None:
            continue
        if k == "reason" and v is None:
            v = ""
        setattr(l, k, v)
    if l.banned and not was:
        _cut_off(db, uid, leave=False)
    audit(db, user, "study_space.admin.user.limits", f"user:{uid}", d, request)
    db.commit()
    return {"user_id": t.id, "limits": _limits(l)}


@router.post("/users/{uid}/revoke")
def revoke(uid: int, request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    """لغو دسترسی: مسدودسازی از ماژول + خروج از همه‌ی اتاق‌های غیرمالک. اتاق‌های خودِ کاربر دست‌نخورده می‌مانند."""
    _target(db, user, uid)
    l = db.get(SSUserLimit, uid)
    if l is None:
        l = SSUserLimit(user_id=uid, can_create=True, can_upload=True, banned=False, reason="")
        db.add(l)
    l.banned, l.can_create, l.can_upload = True, False, False
    l.reason = l.reason or "لغو دسترسی توسط مدیر"
    owned = _cut_off(db, uid, leave=True)
    audit(db, user, "study_space.admin.user.revoke", f"user:{uid}", {"owned_rooms": owned}, request)
    db.commit()
    return {"ok": True, "owned_rooms": owned}


# ---------- گزارش فعالیت ----------
@router.get("/activity")
def activity(limit: int = 100, action: str = "", user: User = Depends(require_staff), db: Session = Depends(get_db)):
    st = select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.actor_id).where(
        AuditLog.action.startswith("study_space."))
    action = action.strip()[:80]
    if action:
        st = st.where(AuditLog.action.startswith(action, autoescape=True))
    rows = db.execute(st.order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500)))).all()
    return {"activity": [{"id": a.id, "action": a.action, "target": a.target, "actor": n or "", "data": a.meta or {},
                          "created_at": iso(a.created_at)} for a, n in rows]}
