import hashlib
import logging
import re
import uuid
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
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
log = logging.getLogger(__name__)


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
    # Telegram is deliberately scoped to FileRecord, not the shared storage adapter:
    # StudySpace uses the same adapter but has its own SSFile metadata contract.
    from .telegram import telegram_runtime_enabled
    use_telegram = bool(s.telegram_storage_enabled and telegram_runtime_enabled())
    backend = "telegram" if use_telegram else (s.storage_backend if s.storage_backend in {"local", "db", "s3"} else "local")
    digest = hashlib.sha256(data).hexdigest()
    telegram_meta = None
    if backend == "telegram":
        try:
            from .telegram import TelegramStorage, TelegramStorageError, TelegramStorageConfigError
            telegram_meta = TelegramStorage().upload(data, name, (file.content_type or "application/octet-stream")[:120])
        except TelegramStorageConfigError:
            # Keep the existing file service usable if Telegram was enabled but misconfigured.
            log.warning("Telegram storage configuration is invalid; using configured legacy backend for this upload")
            backend = s.storage_backend if s.storage_backend in {"local", "db", "s3"} else "local"
            get_storage(backend).put(key, data)
        except TelegramStorageError as exc:
            raise HTTPException(502, "ذخیره فایل در تلگرام ناموفق بود") from exc
    else:
        get_storage(backend).put(key, data)
    rec = FileRecord(user_id=user.id, name=name, category=category, size=len(data), storage_key=key,
                     content_type=(file.content_type or "application/octet-stream")[:120],
                     storage_backend=backend, sha256=(telegram_meta or {}).get("sha256", digest),
                     telegram_file_id=(telegram_meta or {}).get("file_id"),
                     telegram_file_unique_id=(telegram_meta or {}).get("file_unique_id"),
                     telegram_chat_id=(telegram_meta or {}).get("chat_id"),
                     telegram_message_id=(telegram_meta or {}).get("message_id"),
                     telegram_file_size=(telegram_meta or {}).get("file_size"))
    try:
        db.add(rec)
        activity(db, user, "file.upload", {"name": name})
        db.commit()
    except Exception:
        db.rollback()
        if telegram_meta:
            log.error("Orphaned Telegram upload: message_id=%s chat_id=%s", telegram_meta.get("message_id"), telegram_meta.get("chat_id"))
        else:
            try: get_storage(backend).delete(key)
            except Exception: log.exception("Failed to clean up storage after database failure")
        raise
    return _d(rec)


@router.get("/{fid}/download")
def download(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own(db, user, fid)
    backend = f.storage_backend or get_settings().storage_backend
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}",
               "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if backend == "telegram":
        if not f.telegram_file_id:
            raise HTTPException(410, "فراداده فایل تلگرام موجود نیست")
        try:
            from .telegram import TelegramStorage, TelegramStorageError
            cm = TelegramStorage().retrieve_spooled(f.telegram_file_id, f.sha256)
            spool = cm.__enter__()
        except TelegramStorageError as exc:
            raise HTTPException(502, "دریافت فایل از تلگرام ناموفق بود") from exc
        def stream():
            try:
                while True:
                    chunk = spool.read(64 * 1024)
                    if not chunk: break
                    yield chunk
            finally:
                cm.__exit__(None, None, None)
        headers["Content-Length"] = str(f.size)
        return StreamingResponse(stream(), media_type=f.content_type or "application/octet-stream", headers=headers)
    try:
        content = get_storage(backend).get(f.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(404, "محتوای فایل یافت نشد") from exc
    if f.sha256 and hashlib.sha256(content).hexdigest() != f.sha256:
        raise HTTPException(500, "صحت فایل ذخیره‌شده تأیید نشد")
    return Response(content, media_type=f.content_type or "application/octet-stream", headers=headers)


@router.delete("/{fid}", status_code=204)
def delete(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own(db, user, fid)
    backend = f.storage_backend or get_settings().storage_backend
    if backend == "telegram":
        try:
            from .telegram import TelegramStorage
            TelegramStorage().delete(f.telegram_message_id)
        except Exception:
            log.exception("Telegram message cleanup failed for file record %s", f.id)
    else:
        get_storage(backend).delete(f.storage_key)
    db.delete(f)
    activity(db, user, "file.delete", {"name": f.name})
    db.commit()
