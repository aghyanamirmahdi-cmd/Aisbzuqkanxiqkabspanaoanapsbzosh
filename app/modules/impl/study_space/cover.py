"""StudySpace — تصویر کاور اتاق. فقط PNG/JPEG/WebP با بررسی magic-bytes، حداکثر ۱ مگابایت؛ نوع پاسخ از محتوا
تشخیص داده می‌شود (نه از کلاینت) و فقط برای اعضا یا (اتاق عمومی فعال) کاربران واردشده سرو می‌شود."""
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.security import rate_limit
from app.files.storage import get_storage
from app.users.models import User

from .common import cfg, get_member, need, push, ss_user
from .models import M_ACTIVE, SSRoom

router = APIRouter(tags=["study_space"])
COVER_MAX = 1024 * 1024


def sniff(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def key(rid: int) -> str:
    return f"ss/cover/{rid}"


@router.put("/rooms/{rid}/cover")
async def put_cover(rid: int, request: Request, file: UploadFile = File(...), user: User = Depends(ss_user),
                    db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "room.edit")
    rate_limit(f"ss:cover:{user.id}", 20, 3600)
    data = await file.read(COVER_MAX + 1)
    if len(data) > COVER_MAX:
        raise HTTPException(413, "حجم تصویر کاور حداکثر ۱ مگابایت است")
    if not data or sniff(data) is None:
        raise HTTPException(415, "فقط تصویر PNG، JPEG یا WebP مجاز است")
    get_storage().put(key(rid), data)
    room.cover_v = (room.cover_v or 0) + 1
    push(db, room, "room.updated", bump=True)
    audit(db, user, "study_space.room.cover", f"room:{rid}", {"size": len(data)}, request)
    db.commit()
    return {"cover": f"/api/m/study-space/rooms/{rid}/cover?v={room.cover_v}"}


@router.delete("/rooms/{rid}/cover")
def delete_cover(rid: int, request: Request, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, mem = need(db, user, rid, "room.edit")
    if room.cover_v:
        try:
            get_storage().delete(key(rid))
        except Exception:
            pass
        room.cover_v = None
        push(db, room, "room.updated", bump=True)
        audit(db, user, "study_space.room.cover_delete", f"room:{rid}", {}, request)
        db.commit()
    return {"cover": None}


@router.get("/rooms/{rid}/cover")
def get_cover(rid: int, v: int = 0, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room = db.get(SSRoom, rid)
    mem = get_member(db, rid, user.id) if room else None
    ok = bool(room and room.cover_v and room.status == "active" and (
        (mem and mem.status == M_ACTIVE) or (room.visibility == "public" and cfg(db)["public_rooms_enabled"])))
    if not ok:
        raise HTTPException(404, "یافت نشد")
    try:
        data = get_storage().get(key(rid))
    except Exception:
        raise HTTPException(404, "یافت نشد")
    ctype = sniff(data)
    if ctype is None:
        raise HTTPException(404, "یافت نشد")
    return Response(data, media_type=ctype, headers={
        "Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Cross-Origin-Resource-Policy": "same-origin"})
