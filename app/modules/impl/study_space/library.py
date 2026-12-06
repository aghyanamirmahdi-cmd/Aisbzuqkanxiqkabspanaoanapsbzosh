"""StudySpace S3: کتابخانه (آپلود PDF/HTML، ACL، لینک امضاشده‌ی زمان‌دار، HTML ایزوله، کتاب اتاق).

اصول: فایل هرگز از مسیر عمومی سرو نمی‌شود؛ هر بار خواندن، نشست + امضا + ACL را دوباره بررسی می‌کند
(تغییر دسترسی/حذف = قطع فوری). مدیر سایت محتوای فایل خصوصی دیگران را نمی‌خواند (فقط فراداده/حذف/تأیید)."""
import hashlib
import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import require_staff
from app.core.security import rate_limit
from app.files.storage import get_storage
from app.users.models import ADMIN, ROLE_RANK, User

from .common import cfg, clean, iso, need, push, ss_user
from .models import M_ACTIVE, SSFile, SSMember, SSRoom, SSRoomFile, SSUserLimit
from .perms import can, file_visible

router = APIRouter(tags=["study_space"])
BLOB_MAX_AGE = 600
HTML_MAX_MB = 10
Access = Literal["private", "room", "public"]
HTML_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "font-src data:; media-src data: blob:; frame-ancestors 'self'; sandbox allow-scripts allow-forms allow-modals")


_BRIDGE = Path(__file__).resolve().parents[3] / "static" / "study-space" / "bridge.js"


@lru_cache(maxsize=1)
def _bridge_js() -> str:
    return _BRIDGE.read_text(encoding="utf-8").replace("</script", "<\\/script")


def inject_bridge(html: str) -> str:
    """پل «نگاه زنده» را inline تزریق می‌کند (بعد از <head>/<html>/doctype تا حالت quirks نشود)."""
    tag = f"<script>{_bridge_js()}</script>"
    for pat in (r"<head[^>]*>", r"<html[^>]*>", r"<!doctype[^>]*>"):
        m = re.search(pat, html[:4096], re.I)
        if m:
            return html[:m.end()] + tag + html[m.end():]
    return tag + html


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="study-space-blob")


def _is_staff(u: User) -> bool:
    return ROLE_RANK[u.role] >= ROLE_RANK[ADMIN]


def _my_room_ids(db: Session, uid: int) -> set[int]:
    return set(db.scalars(select(SSMember.room_id).join(SSRoom, SSRoom.id == SSMember.room_id).where(
        SSMember.user_id == uid, SSMember.status == M_ACTIVE, SSRoom.status == "active")))


def _file_rooms(db: Session, fid: int) -> set[int]:
    return set(db.scalars(select(SSRoomFile.room_id).where(SSRoomFile.file_id == fid)))


def _visible(db: Session, user: User, f: SSFile | None, as_staff: bool = False) -> bool:
    if f is None or f.status == "deleted":
        return False
    return file_visible(f, viewer_id=user.id, is_staff=as_staff and _is_staff(user),
                        viewer_room_ids=_my_room_ids(db, user.id), file_room_ids=_file_rooms(db, f.id))


def _get_visible(db: Session, user: User, fid: int, as_staff: bool = False) -> SSFile:
    f = db.get(SSFile, fid)
    if not _visible(db, user, f, as_staff):
        raise HTTPException(404, "فایل یافت نشد")
    return f


def _d(f: SSFile, owner_name: str, uid: int) -> dict:
    return {"id": f.id, "name": f.name, "kind": f.kind, "category": f.category, "size": f.size,
            "access": f.access, "status": f.status, "owner": owner_name, "mine": f.owner_id == uid,
            "allow_download": f.allow_download, "created_at": iso(f.created_at)}


def _quota_bytes(db: Session, user: User) -> int:
    lim = db.get(SSUserLimit, user.id)
    mb = lim.upload_quota_mb if lim and lim.upload_quota_mb is not None else cfg(db)["upload_quota_mb"]
    return mb * 1024 * 1024


def _used(db: Session, uid: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(SSFile.size), 0)).where(
        SSFile.owner_id == uid, SSFile.status.in_(("active", "pending")))) or 0)


def _detach(db: Session, fid: int, only_room: int | None = None) -> None:
    """حذف پیوند فایل از اتاق‌ها و پاک‌کردن کتاب اتاقی که همین فایل را دارد."""
    q = delete(SSRoomFile).where(SSRoomFile.file_id == fid)
    if only_room:
        q = q.where(SSRoomFile.room_id == only_room)
    db.execute(q)
    for room in db.scalars(select(SSRoom).where(SSRoom.book_id == fid)):
        if only_room is None or room.id == only_room:
            room.book_id, room.host_page, room.group_on = None, 1, False
            push(db, room, "room.book", bump=True)


# ---------- آپلود ----------
@router.post("/library/files", status_code=201)
async def upload(request: Request, file: UploadFile = File(...), category: str = Form("general"),
                 access: Access = Form("private"), user: User = Depends(ss_user), db: Session = Depends(get_db)):
    c = cfg(db)
    lim = db.get(SSUserLimit, user.id)
    if lim and not lim.can_upload:
        raise HTTPException(403, "آپلود برای شما محدود شده است")
    rate_limit(f"ss:upload:{user.id}", 20, 3600)
    name = clean((file.filename or "file").replace("/", "_").replace("\\", "_"), 255) or "file"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ("pdf", "html", "htm"):
        raise HTTPException(415, "فقط PDF و HTML مجاز است")
    kind = "pdf" if ext == "pdf" else "html"
    if kind == "html" and not (c["allow_html_upload"] or _is_staff(user)):
        raise HTTPException(403, "بارگذاری HTML غیرفعال است")
    limit = (min(c["max_file_mb"], HTML_MAX_MB) if kind == "html" else c["max_file_mb"]) * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "حجم فایل از حد مجاز بیشتر است")
    if not data:
        raise HTTPException(422, "فایل خالی است")
    # بررسی محتوا (نه فقط پسوند): فایل اجرایی/اسکریپت با پسوند جعلی رد می‌شود
    if kind == "pdf" and data[:1024].find(b"%PDF-") < 0:
        raise HTTPException(415, "محتوای فایل PDF معتبر نیست")
    if kind == "html":
        head = data[:512].lstrip()
        if data[:2] == b"MZ" or data[:4] == b"\x7fELF" or data[:2] == b"#!" or b"\x00" in data[:4096]:
            raise HTTPException(415, "محتوای فایل HTML معتبر نیست")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(415, "HTML باید با کدگذاری UTF-8 باشد")
        if b"<" not in head[:200]:
            raise HTTPException(415, "محتوای فایل HTML معتبر نیست")
    if _used(db, user.id) + len(data) > _quota_bytes(db, user):
        raise HTTPException(413, "سهمیه‌ی فضای شما پر است")
    key = f"ss/u{user.id}/{uuid.uuid4().hex}"
    get_storage().put(key, data)
    f = SSFile(owner_id=user.id, name=name, kind=kind, category=clean(category, 60) or "general", size=len(data),
               sha256=hashlib.sha256(data).hexdigest(), storage_key=key, access=access,
               status="pending" if kind == "html" and not _is_staff(user) else "active")
    db.add(f); db.flush()
    audit(db, user, "study_space.file.upload", f"file:{f.id}", {"name": name, "kind": kind, "size": f.size}, request)
    db.commit()
    return _d(f, user.name, user.id)


# ---------- فهرست / فراداده ----------
@router.get("/library/files")
def list_files(q: str = "", category: str = "", scope: str = "all", limit: int = 50, offset: int = 0,
               user: User = Depends(ss_user), db: Session = Depends(get_db)):
    mine = SSFile.owner_id == user.id
    pub = (SSFile.access == "public") & (SSFile.status == "active")
    shared = (SSFile.status == "active") & SSFile.access.in_(("room", "public")) & SSFile.id.in_(
        select(SSRoomFile.file_id).where(SSRoomFile.room_id.in_(list(_my_room_ids(db, user.id)) or [0])))
    cond = {"mine": mine, "public": pub, "rooms": shared}.get(scope) or or_(mine, pub, shared)
    st = select(SSFile, User.name).join(User, User.id == SSFile.owner_id).where(cond, SSFile.status != "deleted")
    q = clean(q, 80)
    if q:
        st = st.where(SSFile.name.contains(q, autoescape=True))
    if category:
        st = st.where(SSFile.category == clean(category, 60))
    rows = db.execute(st.order_by(SSFile.id.desc()).limit(max(1, min(limit, 100))).offset(max(0, offset))).all()
    return {"files": [_d(f, n, user.id) for f, n in rows], "used": _used(db, user.id), "quota": _quota_bytes(db, user)}


@router.get("/library/files/{fid}")
def file_meta(fid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    f = _get_visible(db, user, fid, as_staff=True)
    o = db.get(User, f.owner_id)
    return _d(f, o.name if o else "", user.id)


class FilePatch(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    access: Optional[Access] = None
    allow_download: Optional[bool] = None


@router.patch("/library/files/{fid}")
def patch_file(fid: int, body: FilePatch, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    f = db.get(SSFile, fid)
    if not f or f.owner_id != user.id or f.status == "deleted":
        raise HTTPException(404, "فایل یافت نشد")
    if body.name is not None:
        f.name = clean(body.name, 255) or f.name
    if body.category is not None:
        f.category = clean(body.category, 60) or "general"
    if body.allow_download is not None:
        f.allow_download = body.allow_download
    if body.access is not None and body.access != f.access:
        if body.access == "private":
            _detach(db, f.id)               # خصوصی‌شدن: قطع فوری دسترسی اتاق‌ها
        f.access = body.access
        audit(db, user, "study_space.file.access", f"file:{fid}", {"access": body.access}, request)
    db.commit()
    return _d(f, user.name, user.id)


@router.delete("/library/files/{fid}")
def delete_file(fid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    f = db.get(SSFile, fid)
    if not f or f.status == "deleted" or not (f.owner_id == user.id or _is_staff(user)):
        raise HTTPException(404, "فایل یافت نشد")
    _detach(db, fid)
    try:
        get_storage().delete(f.storage_key)
    except Exception:
        pass
    f.status = "deleted"        # ردیف برای سابقه‌ی بارگذاری/حذف می‌ماند؛ محتوا پاک شد
    audit(db, user, "study_space.file.delete", f"file:{fid}", {"name": f.name, "by_staff": f.owner_id != user.id}, request)
    db.commit()
    return {"ok": True}


# ---------- لینک امضاشده و سرو امن ----------
@router.post("/library/files/{fid}/url")
def signed_url(fid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    f = db.get(SSFile, fid)
    if not _can_read(db, user, f):
        raise HTTPException(404, "فایل یافت نشد")
    rate_limit(f"ss:url:{user.id}", 120, 60)
    tok = _signer().dumps({"f": fid, "u": user.id})
    return {"url": f"/api/m/study-space/library/blob/{tok}", "expires_in": BLOB_MAX_AGE, "kind": f.kind}


def _can_read(db: Session, user: User, f: SSFile | None) -> bool:
    """خواندن محتوا: مدیر سایت فقط فایل در انتظار تأیید را برای بررسی می‌بیند، نه فایل خصوصی دیگران."""
    if f is None:
        return False
    if f.status == "pending":
        return f.owner_id == user.id or _is_staff(user)
    return f.status == "active" and _visible(db, user, f, as_staff=False)


@router.get("/library/blob/{token}")
def blob(token: str, dl: bool = False, bridge: bool = False, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    try:
        p = _signer().loads(token, max_age=BLOB_MAX_AGE)
    except BadSignature:
        raise HTTPException(404, "یافت نشد")
    if p.get("u") != user.id:           # لینک به همان کاربر و همان نشست‌های او گره خورده است
        raise HTTPException(404, "یافت نشد")
    f = db.get(SSFile, int(p.get("f", 0)))
    if not _can_read(db, user, f):      # ACL هنگام هر درخواست دوباره بررسی می‌شود
        raise HTTPException(404, "یافت نشد")
    try:
        data = get_storage().get(f.storage_key)
    except Exception:
        raise HTTPException(404, "یافت نشد")
    h = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
    if dl:
        if not (f.owner_id == user.id or f.allow_download):
            raise HTTPException(403, "دانلود این فایل مجاز نیست")
        h["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(f.name)}"
        return Response(data, media_type="application/octet-stream", headers=h)
    if f.kind == "html":
        h.update({"Content-Security-Policy": HTML_CSP, "X-Frame-Options": "SAMEORIGIN"})
        if bridge:
            data = inject_bridge(data.decode("utf-8", errors="replace")).encode("utf-8")
        return Response(data, media_type="text/html; charset=utf-8", headers=h)
    h["Content-Disposition"] = "inline"
    return Response(data, media_type="application/pdf", headers=h)


# ---------- فایل‌ها و کتاب اتاق ----------
class FileRef(BaseModel):
    file_id: int


@router.get("/rooms/{rid}/files")
def room_files(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    rows = db.execute(select(SSFile, User.name).join(User, User.id == SSFile.owner_id).join(
        SSRoomFile, SSRoomFile.file_id == SSFile.id).where(SSRoomFile.room_id == rid, SSFile.status == "active")
        .order_by(SSRoomFile.id.desc())).all()
    return {"files": [_d(f, n, user.id) for f, n in rows], "book_id": room.book_id}


@router.post("/rooms/{rid}/files", status_code=201)
def share_to_room(rid: int, body: FileRef, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    f = db.get(SSFile, body.file_id)
    if not f or f.owner_id != user.id or f.status != "active":   # فقط مالک و فقط فایل تأییدشده
        raise HTTPException(404, "فایل یافت نشد")
    if not (room.allow_upload or can(action="book.set", room=room, member=mem)):
        raise HTTPException(403, "اشتراک‌گذاری فایل در این اتاق مجاز نیست")
    _link(db, room, f, user)
    audit(db, user, "study_space.file.share", f"room:{rid}", {"file": f.id}, request)
    db.commit()
    return {"ok": True}


def _link(db: Session, room: SSRoom, f: SSFile, user: User) -> None:
    if not db.scalar(select(SSRoomFile.id).where(SSRoomFile.room_id == room.id, SSRoomFile.file_id == f.id)):
        db.add(SSRoomFile(room_id=room.id, file_id=f.id, added_by=user.id))
    if f.access == "private" and f.owner_id == user.id:
        f.access = "room"           # اشتراک با اتاق یعنی دسترسی «اعضای اتاق»
    push(db, room, "room.files", {"file": f.id})


@router.delete("/rooms/{rid}/files/{fid}")
def unshare(rid: int, fid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid)
    f = db.get(SSFile, fid)
    link = db.scalar(select(SSRoomFile).where(SSRoomFile.room_id == rid, SSRoomFile.file_id == fid))
    if not f or not link or not (f.owner_id == user.id or can(action="book.set", room=room, member=mem)):
        raise HTTPException(404, "فایل یافت نشد")
    _detach(db, fid, only_room=rid)
    db.commit()
    return {"ok": True}


@router.put("/rooms/{rid}/book")
def set_book(rid: int, body: FileRef, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "book.set")
    f = db.get(SSFile, body.file_id)
    # فایل باید برای تنظیم‌کننده قابل‌مشاهده و (متعلق به خودش یا عمومی) باشد؛ فایل اتاق دیگر دوباره‌اشتراک‌پذیر نیست
    if not f or f.status != "active" or not _visible(db, user, f) or not (f.owner_id == user.id or f.access == "public"):
        raise HTTPException(404, "فایل یافت نشد")
    _link(db, room, f, user)
    room.book_id, room.host_page, room.group_on = f.id, 1, False
    push(db, room, "room.book", {"file": f.id}, bump=True)
    audit(db, user, "study_space.room.book", f"room:{rid}", {"file": f.id}, request)
    db.commit()
    return {"ok": True, "book_id": f.id}


@router.delete("/rooms/{rid}/book")
def clear_book(rid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "book.set")
    room.book_id, room.host_page, room.group_on = None, 1, False
    push(db, room, "room.book", bump=True)
    db.commit()
    return {"ok": True}


# ---------- بررسی HTML توسط ادمین ----------
@router.get("/admin/library/pending")
def pending(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    rows = db.execute(select(SSFile, User.name).join(User, User.id == SSFile.owner_id).where(
        SSFile.status == "pending").order_by(SSFile.id)).all()
    return {"files": [_d(f, n, user.id) for f, n in rows]}


def _decide(fid: int, status: str, request: Request, user: User, db: Session):
    f = db.get(SSFile, fid)
    if not f or f.status != "pending":
        raise HTTPException(404, "فایل در انتظار تأیید نیست")
    f.status = status
    if status == "rejected":
        try:
            get_storage().delete(f.storage_key)
        except Exception:
            pass
    audit(db, user, f"study_space.file.{status}", f"file:{fid}", {}, request)
    db.commit()
    return {"ok": True}


@router.post("/admin/library/{fid}/approve")
def approve(fid: int, request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return _decide(fid, "active", request, user, db)


@router.post("/admin/library/{fid}/reject")
def reject(fid: int, request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return _decide(fid, "rejected", request, user, db)
