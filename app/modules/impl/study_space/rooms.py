"""StudySpace S2: اتاق، عضویت، دعوت. همه‌ی مجوزها از perms.can() و فقط سمت سرور."""
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.audit import audit, ip_of
from app.core.db import get_db, utcnow
from app.files.storage import get_storage
from app.core.security import hash_password, rate_limit, verify_password
from app.users.models import User

from . import tokens as T
from .common import cfg, clean, get_member, iso, member_count, need, online_cutoff, push, ss_user
from .models import (M_ACTIVE, M_BANNED, M_KICKED, M_LEFT, M_PENDING, R_ADMIN, R_MEMBER, R_MOD, R_OWNER,
                     SSEvent, SSInvite, SSMember, SSMessage, SSReport, SSRoom, SSRoomFile, SSSavedRoom,
                     SSStudyLog, SSTimer, SSUserLimit)
from .perms import ADMIN_GRANTABLE, ROLE_RANK, can, can_join_directly, clamp_role_from_invite
from .retention import maybe_sweep
from .sessions import member_gone, room_ended

router = APIRouter(tags=["study_space"])
Vis = Literal["public", "private", "unlisted"]


class RoomIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=1000)
    category: str = Field("general", max_length=60)
    visibility: Vis = "private"
    join_policy: Literal["open", "request"] = "open"
    max_members: Optional[int] = Field(None, ge=2, le=500)
    password: Optional[str] = Field(None, min_length=4, max_length=64)
    allow_chat: bool = True
    allow_upload: bool = False
    allow_invite: bool = False
    allow_share_page: bool = True
    timer_enabled: bool = True


class RoomPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=1000)
    category: Optional[str] = Field(None, max_length=60)
    visibility: Optional[Vis] = None
    join_policy: Optional[Literal["open", "request"]] = None
    max_members: Optional[int] = Field(None, ge=2, le=500)
    password: Optional[str] = Field(None, min_length=4, max_length=64)
    clear_password: bool = False
    allow_chat: Optional[bool] = None
    allow_upload: Optional[bool] = None
    allow_invite: Optional[bool] = None
    allow_share_page: Optional[bool] = None
    timer_enabled: Optional[bool] = None


def cover_url(r: SSRoom) -> str | None:
    return f"/api/m/study-space/rooms/{r.id}/cover?v={r.cover_v}" if r.cover_v else None


def _card(r: SSRoom, owner_name: str, n: int, on: int, my_role: str | None) -> dict:
    return {"id": r.id, "title": r.title, "description": r.description[:200], "category": r.category,
            "visibility": r.visibility, "join_policy": r.join_policy, "members": n, "online": on,
            "max_members": r.max_members, "has_password": bool(r.password_hash), "owner": owner_name,
            "my_role": my_role, "created_at": iso(r.created_at), "cover": cover_url(r)}


def _detail(db: Session, r: SSRoom, mem: SSMember) -> dict:
    owner = db.get(User, r.owner_id)
    d = _card(r, owner.name if owner else "", member_count(db, r.id), 0, mem.role)
    d.update({"description": r.description, "allow_chat": r.allow_chat, "allow_upload": r.allow_upload,
              "allow_invite": r.allow_invite, "allow_share_page": r.allow_share_page,
              "timer_enabled": r.timer_enabled, "book_id": r.book_id, "host_page": r.host_page,
              "group_on": r.group_on, "v": r.v,
              "me": {"share_page": mem.share_page, "following": mem.following, "timer_joined": mem.timer_joined,
                     "share_live": mem.share_live},
              "my_perms": mem.perms if mem.role == R_ADMIN else {},
              "can": {a: can(action=a, room=r, member=mem) for a in (
                  "room.edit", "invite.manage", "members.kick", "members.approve", "members.ban",
                  "members.set_role", "room.close", "room.delete", "room.transfer", "chat.delete_any")}})
    return d


# ---------- فهرست و جست‌وجو ----------
@router.get("/rooms")
def list_rooms(q: str = "", category: str = "", visibility: str = "", mine: bool = False, saved: bool = False,
               has_space: bool = False, live: bool = False, min_members: int = 0, max_members: int = 0,
               limit: int = 30, offset: int = 0, sort: str = "recent", user: User = Depends(ss_user),
               db: Session = Depends(get_db)):
    c = cfg(db)
    maybe_sweep(db)
    cnt = (select(SSMember.room_id.label("rid"), func.count().label("n"),
                  func.sum(case((SSMember.last_seen > online_cutoff(), 1), else_=0)).label("on"))
           .where(SSMember.status == M_ACTIVE).group_by(SSMember.room_id).subquery())
    mine_ids = select(SSMember.room_id).where(SSMember.user_id == user.id, SSMember.status == M_ACTIVE)
    n, on = func.coalesce(cnt.c.n, 0), func.coalesce(cnt.c.on, 0)
    st = (select(SSRoom, User.name, n, on).join(User, User.id == SSRoom.owner_id)
          .outerjoin(cnt, cnt.c.rid == SSRoom.id).where(SSRoom.status == "active"))
    # قاعده‌ی دیده‌شدن: فقط اتاق‌های خودم + اتاق‌های عمومی (اگر فعال باشند). خصوصی/فهرست‌نشده هرگز برای غیرعضو
    vis = SSRoom.id.in_(mine_ids)
    if c["public_rooms_enabled"]:
        vis = or_(vis, SSRoom.visibility == "public")
    st = st.where(vis)
    if mine:
        st = st.where(SSRoom.id.in_(mine_ids))
    if saved:
        st = st.where(SSRoom.id.in_(select(SSSavedRoom.room_id).where(SSSavedRoom.user_id == user.id)))
    q = clean(q, 80)
    if q:
        st = st.where(or_(SSRoom.title.contains(q, autoescape=True), User.name.contains(q, autoescape=True)))
    if category:
        st = st.where(SSRoom.category == clean(category, 60))
    if visibility in ("public", "private", "unlisted"):
        st = st.where(SSRoom.visibility == visibility)
    if has_space:
        st = st.where(n < SSRoom.max_members)
    if live:
        st = st.where(on > 0)
    if min_members > 0:
        st = st.where(n >= min_members)
    if max_members > 0:
        st = st.where(n <= max_members)
    total = db.scalar(st.with_only_columns(func.count(SSRoom.id)).order_by(None)) or 0
    order = {"members": (n.desc(), SSRoom.last_active_at.desc()), "new": (SSRoom.id.desc(),)}.get(
        sort, (SSRoom.last_active_at.desc(),))
    rows = db.execute(st.order_by(*order).limit(max(1, min(limit, 50))).offset(max(0, offset))).all()
    roles = {m.room_id: m.role for m in db.scalars(select(SSMember).where(
        SSMember.user_id == user.id, SSMember.status == M_ACTIVE,
        SSMember.room_id.in_([r[0].id for r in rows] or [0])))}
    return {"rooms": [_card(r, name, int(cn), int(co), roles.get(r.id)) for r, name, cn, co in rows], "total": int(total)}


# ---------- ساخت ----------
@router.post("/rooms", status_code=201)
def create_room(body: RoomIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    c = cfg(db)
    lim = db.get(SSUserLimit, user.id)
    if not c["user_can_create_rooms"] or (lim and not lim.can_create):
        raise HTTPException(403, "ساخت اتاق برای شما مجاز نیست")
    if body.visibility == "public" and not c["public_rooms_enabled"]:
        raise HTTPException(403, "اتاق عمومی در حال حاضر غیرفعال است")
    rate_limit(f"ss:create:{user.id}", 10, 3600)
    owned = db.scalar(select(func.count()).select_from(SSRoom).where(
        SSRoom.owner_id == user.id, SSRoom.status == "active")) or 0
    if owned >= c["max_rooms_per_user"]:
        raise HTTPException(409, "به سقف تعداد اتاق‌های فعال رسیده‌اید")
    title = clean(body.title, 120)
    if not title:
        raise HTTPException(422, "نام اتاق معتبر نیست")
    mx = min(body.max_members or c["default_max_members"], c["max_members_cap"])
    r = SSRoom(owner_id=user.id, title=title, description=clean(body.description, 1000, True),
               category=clean(body.category, 60) or "general", visibility=body.visibility,
               join_policy=body.join_policy, max_members=mx,
               password_hash=hash_password(body.password) if body.password else None,
               allow_chat=body.allow_chat, allow_upload=body.allow_upload, allow_invite=body.allow_invite,
               allow_share_page=body.allow_share_page, timer_enabled=body.timer_enabled)
    db.add(r); db.flush()
    db.add(SSMember(room_id=r.id, user_id=user.id, role=R_OWNER, status=M_ACTIVE))
    db.add(SSTimer(room_id=r.id))
    push(db, r, "room.created")
    audit(db, user, "study_space.room.create", f"room:{r.id}", {"visibility": r.visibility}, request)
    db.commit()
    return {"id": r.id}


# ---------- جزئیات / ویرایش ----------
@router.get("/rooms/{rid}")
def room_detail(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room = db.get(SSRoom, rid)
    mem = get_member(db, rid, user.id) if room else None
    if room and mem and mem.status == M_ACTIVE and room.status == "active":
        return {"member": True, "room": _detail(db, room, mem)}
    # غیرعضو: فقط معرفی عمومی اتاق عمومی؛ در غیر این صورت ۴۰۴ یکسان
    if room and room.status == "active" and room.visibility == "public" and cfg(db)["public_rooms_enabled"]:
        owner = db.get(User, room.owner_id)
        return {"member": False, "room": {
            "id": room.id, "title": room.title, "description": room.description, "category": room.category,
            "members": member_count(db, rid), "max_members": room.max_members,
            "has_password": bool(room.password_hash), "join_policy": room.join_policy,
            "owner": owner.name if owner else "", "my_status": mem.status if mem else None,
            "cover": cover_url(room)}}
    raise HTTPException(404, "یافت نشد")


@router.patch("/rooms/{rid}")
def edit_room(rid: int, body: RoomPatch, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "room.edit")
    c = cfg(db)
    data = body.model_dump(exclude_unset=True)
    if "visibility" in data and data["visibility"] == "public" and not c["public_rooms_enabled"]:
        raise HTTPException(403, "اتاق عمومی در حال حاضر غیرفعال است")
    if "max_members" in data and data["max_members"] is not None:
        mx = min(data["max_members"], c["max_members_cap"])
        if mx < member_count(db, rid):
            raise HTTPException(409, "ظرفیت از تعداد اعضای فعلی کمتر است")
        room.max_members = mx
    for k in ("visibility", "join_policy", "allow_chat", "allow_upload", "allow_invite", "allow_share_page", "timer_enabled"):
        if data.get(k) is not None:
            setattr(room, k, data[k])
    if data.get("title") is not None:
        room.title = clean(data["title"], 120) or room.title
    if data.get("description") is not None:
        room.description = clean(data["description"], 1000, True)
    if data.get("category") is not None:
        room.category = clean(data["category"], 60) or "general"
    if data.get("clear_password"):
        room.password_hash = None
    elif data.get("password"):
        room.password_hash = hash_password(data["password"])
    push(db, room, "room.updated", bump=True)
    audit(db, user, "study_space.room.edit", f"room:{rid}", {k: v for k, v in data.items() if k not in ("password",)}, request)
    db.commit()
    return _detail(db, room, mem)


# ---------- ورود ----------
class JoinIn(BaseModel):
    password: Optional[str] = Field(None, max_length=64)


def _check_password(room: SSRoom, user: User, pw: str | None) -> None:
    if room.password_hash:
        rate_limit(f"ss:pw:{room.id}:{user.id}", 8, 600)
        if not pw or not verify_password(pw, room.password_hash):
            raise HTTPException(403, "رمز اتاق نادرست است")


def _activate(db: Session, room: SSRoom, user: User, role: str, status: str, existing: SSMember | None) -> SSMember:
    if existing:
        existing.status, existing.role = status, role if existing.status != M_ACTIVE else existing.role
        existing.last_seen = utcnow()
        m = existing
    else:
        m = SSMember(room_id=room.id, user_id=user.id, role=role, status=status)
        db.add(m)
    push(db, room, "member.joined" if status == M_ACTIVE else "member.request", {"uid": user.id}, bump=True)
    return m


@router.post("/rooms/{rid}/join")
def join_public(rid: int, body: JoinIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room = db.get(SSRoom, rid)
    mem = get_member(db, rid, user.id) if room else None
    if room is None:
        raise HTTPException(404, "یافت نشد")
    if mem and mem.status == M_ACTIVE:
        return {"status": "active"}
    decision = can_join_directly(room, mem.status if mem else None, public_enabled=cfg(db)["public_rooms_enabled"])
    if decision == "deny":
        raise HTTPException(404 if not mem else 403, "یافت نشد" if not mem else "ورود شما به این اتاق مجاز نیست")
    _check_password(room, user, body.password)
    if decision == "join":
        if member_count(db, rid) >= room.max_members:
            raise HTTPException(409, "ظرفیت اتاق تکمیل است")
        _activate(db, room, user, R_MEMBER, M_ACTIVE, mem)
        db.commit()
        return {"status": "active"}
    if mem and mem.status == M_PENDING:
        return {"status": "pending"}
    _activate(db, room, user, R_MEMBER, M_PENDING, mem)
    db.commit()
    return {"status": "pending"}


class TokenIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    password: Optional[str] = Field(None, max_length=64)


def _invite_lookup(db: Session, user: User, request: Request, raw: str):
    rate_limit(f"ss:inv:{user.id}", 30, 600)
    rate_limit(f"ss:invip:{ip_of(request)}", 60, 600)
    inv = db.scalar(select(SSInvite).where(SSInvite.token_hash == T.hash_token(raw)))
    ok = bool(inv) and T.invite_usable(inv, utcnow())[0]
    room = db.get(SSRoom, inv.room_id) if ok else None
    if not room or room.status != "active":
        raise HTTPException(404, "لینک دعوت نامعتبر یا منقضی است")  # پیام یکسان برای همه‌ی حالت‌ها
    return inv, room


@router.post("/invites/peek")
def invite_peek(body: TokenIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    inv, room = _invite_lookup(db, user, request, body.token)
    return {"room_id": room.id, "title": room.title, "description": room.description[:300],
            "members": member_count(db, room.id), "max_members": room.max_members,
            "has_password": bool(room.password_hash)}


@router.post("/invites/join")
def invite_join(body: TokenIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    inv, room = _invite_lookup(db, user, request, body.token)
    mem = get_member(db, room.id, user.id)
    if mem and mem.status == M_ACTIVE:
        return {"room_id": room.id, "status": "active"}
    if mem and mem.status in (M_BANNED, M_KICKED):
        raise HTTPException(404, "لینک دعوت نامعتبر یا منقضی است")
    _check_password(room, user, body.password)
    if member_count(db, room.id) >= room.max_members:
        raise HTTPException(409, "ظرفیت اتاق تکمیل است")
    # مصرف اتمیک یک بار استفاده (جلوگیری از عبور هم‌زمان از سقف max_uses)
    res = db.execute(update(SSInvite).where(
        SSInvite.id == inv.id, SSInvite.revoked.is_(False),
        or_(SSInvite.max_uses.is_(None), SSInvite.uses < SSInvite.max_uses)).values(uses=SSInvite.uses + 1))
    if res.rowcount != 1:
        raise HTTPException(404, "لینک دعوت نامعتبر یا منقضی است")
    _activate(db, room, user, clamp_role_from_invite(inv.role), M_ACTIVE, mem)
    audit(db, user, "study_space.invite.use", f"room:{room.id}", {"invite": inv.id}, request)
    db.commit()
    return {"room_id": room.id, "status": "active"}


@router.post("/rooms/{rid}/leave")
def leave(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    if mem.role == R_OWNER:
        raise HTTPException(409, "ابتدا مالکیت را منتقل کنید یا اتاق را ببندید")
    mem.status = M_LEFT
    member_gone(db, room, mem)
    push(db, room, "member.left", {"uid": user.id}, bump=True)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/save")
def save_room(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room = db.get(SSRoom, rid)
    mem = get_member(db, rid, user.id) if room else None
    visible = room and room.status == "active" and ((mem and mem.status == M_ACTIVE) or (
        room.visibility == "public" and cfg(db)["public_rooms_enabled"]))
    if not visible:
        raise HTTPException(404, "یافت نشد")
    if not db.scalar(select(SSSavedRoom.id).where(SSSavedRoom.user_id == user.id, SSSavedRoom.room_id == rid)):
        db.add(SSSavedRoom(user_id=user.id, room_id=rid)); db.commit()
    return {"ok": True}


@router.delete("/rooms/{rid}/save")
def unsave_room(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    db.execute(delete(SSSavedRoom).where(SSSavedRoom.user_id == user.id, SSSavedRoom.room_id == rid))
    db.commit()
    return {"ok": True}


# ---------- اعضا ----------
@router.get("/rooms/{rid}/members")
def members(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.view")
    show_pending = can(action="members.approve", room=room, member=me)
    sts = (M_ACTIVE, M_PENDING) if show_pending else (M_ACTIVE,)
    cut = online_cutoff()
    rows = db.execute(select(SSMember, User.name).join(User, User.id == SSMember.user_id).where(
        SSMember.room_id == rid, SSMember.status.in_(sts)).order_by(SSMember.joined_at)).all()
    out = []
    for m, name in rows:
        # صفحه‌ی مطالعه فقط با رضایت خود عضو و اگر اتاق اجازه دهد؛ و خود شخص همیشه خودش را می‌بیند
        see_page = m.user_id == user.id or (room.allow_share_page and m.share_page)
        out.append({"user_id": m.user_id, "name": name, "role": m.role, "status": m.status,
                    "online": m.last_seen > cut, "state": m.state if m.last_seen > cut else "away",
                    "page": m.page if see_page else None})
    return {"members": out}


def _target(db: Session, rid: int, uid: int) -> SSMember:
    t = get_member(db, rid, uid)
    if not t:
        raise HTTPException(404, "عضو یافت نشد")
    return t


def _outranks(actor: SSMember, target: SSMember) -> None:
    if target.role == R_OWNER or ROLE_RANK[actor.role] <= ROLE_RANK[target.role]:
        raise HTTPException(403, "دسترسی غیرمجاز")


@router.post("/rooms/{rid}/members/{uid}/approve")
def approve(rid: int, uid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.approve")
    t = _target(db, rid, uid)
    if t.status != M_PENDING:
        raise HTTPException(409, "درخواست عضویتی وجود ندارد")
    if member_count(db, rid) >= room.max_members:
        raise HTTPException(409, "ظرفیت اتاق تکمیل است")
    t.status, t.role = M_ACTIVE, R_MEMBER
    push(db, room, "member.joined", {"uid": uid}, bump=True)
    audit(db, user, "study_space.member.approve", f"room:{rid}", {"uid": uid}, request)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/members/{uid}/reject")
def reject(rid: int, uid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.approve")
    t = _target(db, rid, uid)
    if t.status != M_PENDING:
        raise HTTPException(409, "درخواست عضویتی وجود ندارد")
    t.status = M_LEFT
    push(db, room, "member.request", {"uid": uid}, bump=True)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/members/{uid}/kick")
def kick(rid: int, uid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.kick")
    t = _target(db, rid, uid)
    _outranks(me, t)
    t.status = M_KICKED
    member_gone(db, room, t)
    push(db, room, "member.kicked", {"uid": uid}, bump=True)
    audit(db, user, "study_space.member.kick", f"room:{rid}", {"uid": uid}, request)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/members/{uid}/ban")
def ban(rid: int, uid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.ban")
    t = _target(db, rid, uid)
    _outranks(me, t)
    t.status = M_BANNED
    member_gone(db, room, t)
    push(db, room, "member.kicked", {"uid": uid}, bump=True)
    audit(db, user, "study_space.member.ban", f"room:{rid}", {"uid": uid}, request)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/members/{uid}/unban")
def unban(rid: int, uid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.ban")
    t = _target(db, rid, uid)
    if t.status not in (M_BANNED, M_KICKED):
        raise HTTPException(409, "این کاربر مسدود نیست")
    t.status = M_LEFT
    audit(db, user, "study_space.member.unban", f"room:{rid}", {"uid": uid}, request)
    db.commit()
    return {"ok": True}


class RoleIn(BaseModel):
    role: Literal["admin", "moderator", "member"]
    perms: dict[str, bool] = {}


@router.post("/rooms/{rid}/members/{uid}/role")
def set_role(rid: int, uid: int, body: RoleIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "members.set_role")
    t = _target(db, rid, uid)
    if t.role == R_OWNER or t.status != M_ACTIVE:
        raise HTTPException(403, "دسترسی غیرمجاز")
    bad = set(body.perms) - ADMIN_GRANTABLE
    if bad:
        raise HTTPException(422, "مجوز نامعتبر")
    t.role = body.role
    t.perms = {k: bool(v) for k, v in body.perms.items()} if body.role == R_ADMIN else {}
    push(db, room, "member.role", {"uid": uid}, bump=True)
    audit(db, user, "study_space.member.role", f"room:{rid}", {"uid": uid, "role": body.role, "perms": t.perms}, request)
    db.commit()
    return {"ok": True}


class TransferIn(BaseModel):
    user_id: int


@router.post("/rooms/{rid}/transfer")
def transfer(rid: int, body: TransferIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "room.transfer")
    t = _target(db, rid, body.user_id)
    if t.status != M_ACTIVE or t.user_id == user.id:
        raise HTTPException(409, "انتقال به این عضو ممکن نیست")
    t.role, t.perms = R_OWNER, {}
    me.role, me.perms = R_ADMIN, {k: True for k in ADMIN_GRANTABLE}
    room.owner_id = t.user_id
    push(db, room, "member.role", {"uid": t.user_id}, bump=True)
    audit(db, user, "study_space.room.transfer", f"room:{rid}", {"to": t.user_id}, request)
    db.commit()
    return {"ok": True}


# ---------- دعوت ----------
class InviteIn(BaseModel):
    max_uses: Optional[int] = Field(None, ge=1, le=1000)
    expires_hours: Optional[int] = Field(None, ge=1, le=8760)
    role: Literal["member", "moderator"] = "member"


def _new_invite(db: Session, room: SSRoom, user: User, body: InviteIn) -> dict:
    raw = T.new_token()
    inv = SSInvite(room_id=room.id, token_hash=T.hash_token(raw), role=body.role, max_uses=body.max_uses,
                   expires_at=(utcnow() + timedelta(hours=body.expires_hours)) if body.expires_hours else None,
                   created_by=user.id)
    db.add(inv); db.flush()
    # توکن خام فقط همین یک بار برگردانده می‌شود؛ در URL به‌صورت fragment تا در لاگ/Referer نرود
    return {"id": inv.id, "token": raw, "link": f"#m:study_space/join/{raw}"}


@router.post("/rooms/{rid}/invites", status_code=201)
def create_invite(rid: int, body: InviteIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    if not can(action="invite.manage", room=room, member=me):
        # اعضای عادی فقط وقتی میزبان اجازه داده و فقط لینک با نقش «عضو»
        if not (room.allow_invite and body.role == "member"):
            raise HTTPException(403, "دسترسی غیرمجاز")
    rate_limit(f"ss:invnew:{user.id}", 20, 3600)
    out = _new_invite(db, room, user, body)
    audit(db, user, "study_space.invite.create", f"room:{rid}", {"invite": out["id"]}, request)
    db.commit()
    return out


@router.get("/rooms/{rid}/invites")
def list_invites(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "invite.manage")
    rows = db.scalars(select(SSInvite).where(SSInvite.room_id == rid).order_by(SSInvite.id.desc()).limit(50))
    return {"invites": [{"id": i.id, "role": i.role, "uses": i.uses, "max_uses": i.max_uses,
                         "expires_at": iso(i.expires_at), "revoked": i.revoked,
                         "usable": T.invite_usable(i, utcnow())[0], "created_at": iso(i.created_at)} for i in rows]}


@router.delete("/rooms/{rid}/invites/{iid}")
def revoke_invite(rid: int, iid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "invite.manage")
    inv = db.get(SSInvite, iid)
    if not inv or inv.room_id != rid:   # IDOR: لینک متعلق به اتاق دیگر
        raise HTTPException(404, "یافت نشد")
    inv.revoked = True
    audit(db, user, "study_space.invite.revoke", f"room:{rid}", {"invite": iid}, request)
    db.commit()
    return {"ok": True}


@router.post("/rooms/{rid}/invites/regenerate", status_code=201)
def regenerate_invites(rid: int, body: InviteIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "invite.manage")
    db.execute(update(SSInvite).where(SSInvite.room_id == rid, SSInvite.revoked.is_(False)).values(revoked=True))
    out = _new_invite(db, room, user, body)
    audit(db, user, "study_space.invite.regenerate", f"room:{rid}", {"invite": out["id"]}, request)
    db.commit()
    return out


# ---------- پایان / حذف ----------
@router.post("/rooms/{rid}/close")
def close_room(rid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "room.close")
    room.status, room.closed_at = "closed", utcnow()
    room_ended(db, room)
    push(db, room, "room.closed", bump=True)
    audit(db, user, "study_space.room.close", f"room:{rid}", {}, request)
    db.commit()
    return {"ok": True}


class DeleteIn(BaseModel):
    confirm_title: str


def purge_room(db: Session, room: SSRoom) -> None:
    """حذف کامل اتاق (مشترک بین حذف توسط مالک و ادمین): بستن جلسه‌ها، پاک‌کردن عکس‌های لحظه‌ای و کاور،
    نگه‌داشتن سابقه‌ی مطالعه با room_id تهی؛ commit با فراخواننده است."""
    rid = room.id
    room_ended(db, room)       # بستن جلسه‌ها (ثبت دقیقه‌ها) و پاک‌کردن عکس‌های لحظه‌ای پیش از حذف
    # سابقه‌ی مطالعه برای گزارش‌ها نگه داشته می‌شود (room_id تهی)؛ بقیه‌ی داده‌ی اتاق حذف می‌شود
    db.execute(update(SSStudyLog).where(SSStudyLog.room_id == rid).values(room_id=None))
    for M in (SSEvent, SSMessage, SSReport, SSRoomFile, SSTimer, SSInvite, SSSavedRoom, SSMember):
        db.execute(delete(M).where(M.room_id == rid))
    if room.cover_v:
        try:
            get_storage().delete(f"ss/cover/{rid}")
        except Exception:
            pass
    db.delete(room)


@router.post("/rooms/{rid}/delete")
def delete_room(rid: int, body: DeleteIn, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid, "room.delete", allow_closed=True)
    if body.confirm_title.strip() != room.title:
        raise HTTPException(422, "تأییدیه حذف مطابقت ندارد")
    purge_room(db, room)
    audit(db, user, "study_space.room.delete", f"room:{rid}", {"title": room.title}, request)
    db.commit()
    return {"ok": True}
