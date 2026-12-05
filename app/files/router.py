import re
import uuid
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.audit import activity
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import current_user
from app.users.models import User
from .models import FileRecord
from .storage import get_storage

router = APIRouter(prefix="/api/files", tags=["files"])


def _d(f: FileRecord):
    return dict(id=f.id, name=f.name, category=f.category, size=f.size, content_type=f.content_type,
                created_at=f.created_at.isoformat())


def _own(db, user, fid) -> FileRecord:
    f = db.scalar(select(FileRecord).where(FileRecord.id == fid, FileRecord.user_id == user.id))
    if not f:
        raise HTTPException(404, "فایل یافت نشد")  # مالکیت: فایل دیگران هم 404 می‌دهد
    return f


@router.get("")
def list_files(category: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(FileRecord).where(FileRecord.user_id == user.id)
    if category:
        q = q.where(FileRecord.category == category)
    used = db.scalar(select(func.coalesce(func.sum(FileRecord.size), 0)).where(FileRecord.user_id == user.id))
    s = get_settings()
    return dict(files=[_d(f) for f in db.scalars(q.order_by(FileRecord.id.desc()).limit(500))],
                used=int(used), quota=s.user_quota_mb * 1024 * 1024)


@router.post("", status_code=201)
async def upload(file: UploadFile = File(...), category: str = Form("general"),
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    if not re.match(r"^[\w\- ]{1,60}$", category, flags=re.UNICODE):
        raise HTTPException(422, "دسته‌بندی نامعتبر")
    limit = s.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"حداکثر حجم فایل {s.max_upload_mb} مگابایت است")
    used = db.scalar(select(func.coalesce(func.sum(FileRecord.size), 0)).where(FileRecord.user_id == user.id))
    if used + len(data) > s.user_quota_mb * 1024 * 1024:
        raise HTTPException(413, "سهمیه فضای شما پر است")
    name = re.sub(r"[\x00-\x1f/\\]", "_", (file.filename or "file"))[:255]
    key = f"u{user.id}/{uuid.uuid4().hex}"
    get_storage().put(key, data)
    rec = FileRecord(user_id=user.id, name=name, category=category, size=len(data), storage_key=key,
                     content_type=(file.content_type or "application/octet-stream")[:120])
    db.add(rec)
    activity(db, user, "file.upload", {"name": name})
    db.commit()
    return _d(rec)


@router.get("/{fid}/download")
def download(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own(db, user, fid)
    return Response(get_storage().get(f.storage_key), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/{fid}", status_code=204)
def delete(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own(db, user, fid)
    get_storage().delete(f.storage_key)
    db.delete(f)
    activity(db, user, "file.delete", {"name": f.name})
    db.commit()
