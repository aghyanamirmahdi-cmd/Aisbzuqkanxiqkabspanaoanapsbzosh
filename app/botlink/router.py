from __future__ import annotations

import hashlib
import logging
import mimetypes
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.botlink import protocol, service
from app.botlink.models import TelegramLink, TelegramLinkCode
from app.core.audit import activity
from app.core.config import get_settings
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.files.models import FileRecord
from app.users.models import User

log = logging.getLogger("botlink")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # بدون حروف/ارقام مشابه
CODE_TTL_MINUTES = 10
BOT_API_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # سقف getFile در Telegram Bot API

router = APIRouter(prefix="/api/bot-link", tags=["bot-link"])
admin_router = APIRouter(prefix="/api/admin/bot-link", tags=["bot-link"])


_AUTH_MSG = {
    "no_secret": "BOT_LINK_SECRET روی سرور تنظیم نشده است (حداقل ۲۴ کاراکتر)",
    "missing_headers": "هدرهای امضا (X-Bot-Link-Ts / X-Bot-Link-Sig) ارسال نشده‌اند",
    "clock_skew": "اختلاف ساعت ربات و سایت بیش از ۳ دقیقه است",
    "bad_signature": "امضای ربات نامعتبر است (BOT_LINK_SECRET دو طرف یکی نیست)",
}


def _authenticate(request: Request) -> None:
    """امضای HMAC را می‌سنجد. کد دلیل در هدر X-Bot-Link-Code می‌آید تا ربات بفهمد پاسخ از خود برنامه است
    (و نه از پروکسی/هاست) و دقیقاً چه چیزی اشتباه است؛ تماس ردشده برای پنل مالک ثبت می‌شود."""
    s = get_settings()
    hdrs_for = lambda code: {protocol.HDR_CODE: code, protocol.HDR_TIME: str(int(time.time()))}  # noqa: E731
    if len(s.bot_link_secret) < 24:
        raise HTTPException(503, _AUTH_MSG["no_secret"], headers=hdrs_for("no_secret"))
    ok, why = service.verify_detail(s.bot_link_secret, request.headers.get(service.HDR_TS, ""),
                                    request.headers.get(service.HDR_SIG, ""), request.method, request.url.path)
    if not ok:
        service.record_auth_failure(why)
        raise HTTPException(401, _AUTH_MSG.get(why, _AUTH_MSG["bad_signature"]), headers=hdrs_for(why))


class HeartbeatIn(BaseModel):
    name: str = Field("", max_length=60)
    version: str = Field("", max_length=30)


@router.get("/ping")
def ping(request: Request):
    """ربات با GET امضاشده صدا می‌زند؛ هم سایت را بیدار نگه می‌دارد و هم حضور ربات را ثبت می‌کند."""
    _authenticate(request)
    service.record_bot_seen()
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@router.post("/heartbeat")
def heartbeat(request: Request, body: HeartbeatIn | None = None):
    _authenticate(request)
    b = body or HeartbeatIn()
    service.record_bot_seen(b.name, b.version)
    return {"ok": True, "interval": get_settings().bot_link_interval}


@admin_router.get("/status")
def status(owner: User = Depends(require_owner)):
    s = get_settings()
    st = service.load_state()
    now = datetime.now(timezone.utc)

    def age(key):
        v = st.get(key)
        if not v:
            return None
        try:
            return int((now - datetime.fromisoformat(v)).total_seconds())
        except ValueError:
            return None

    cfg = service.describe_config(s)
    window = s.bot_link_interval * 3
    bot_age, site_age = age("bot_last_seen"), age("site_to_bot_ok_at")
    return {
        "enabled": s.bot_link_enabled, "secret_configured": len(s.bot_link_secret) >= 24,
        "bot_url_configured": bool(s.bot_public_url), "self_url_configured": bool(s.public_base_url),
        "interval_seconds": s.bot_link_interval,
        "bot_to_site": {"alive": bot_age is not None and bot_age <= window, "last_seen_seconds_ago": bot_age,
                        "bot_name": st.get("bot_name", ""), "bot_version": st.get("bot_version", ""),
                        "count": st.get("bot_seen_count", 0)},
        "site_to_bot": {"alive": site_age is not None and site_age <= window, "last_ok_seconds_ago": site_age,
                        "last": st.get("site_to_bot")},
        "self_ping": st.get("self_ping"), "telegram": st.get("telegram"),
        # تشخیص: اثر انگشت کلید (برای مقایسه با لاگ/‌/status ربات)، تماس ردشدهٔ اخیر و پیام‌های «چرا وصل نیست»
        "fingerprint": cfg["fingerprint"], "config_errors": cfg["config_errors"],
        "auth_failure": ({"code": (st.get("last_auth_failure") or {}).get("code"), "seconds_ago": age("last_auth_failure_at")}
                         if st.get("last_auth_failure") else None),
        "hints": protocol.diagnose(cfg, st, time.time()),
    }


@admin_router.post("/test")
def test_now(owner: User = Depends(require_owner)):
    """یک دور کامل را همین حالا اجرا می‌کند (بدون تلاش مجدد، برای پاسخ سریع)."""
    return {"result": service.run_cycle(attempts=1, delay=0)}


# ───────────── اتصال حساب (سمت کاربر سایت؛ با نشست و CSRF) ─────────────
@router.get("/account")
def account_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    link = db.scalar(select(TelegramLink).where(TelegramLink.user_id == user.id))
    bot = (service.load_state().get("telegram") or {}).get("username", "")
    return {"linked": bool(link), "username": link.username if link else "", "bot_username": bot}


@router.post("/account/code")
def create_link_code(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.query(TelegramLinkCode).filter(TelegramLinkCode.user_id == user.id).delete()
    db.query(TelegramLinkCode).filter(TelegramLinkCode.expires_at < utcnow()).delete()
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    db.add(TelegramLinkCode(code_hash=hashlib.sha256(code.encode()).hexdigest(), user_id=user.id,
                            expires_at=utcnow() + timedelta(minutes=CODE_TTL_MINUTES)))
    db.commit()
    bot = (service.load_state().get("telegram") or {}).get("username", "")
    return {"code": code, "expires_minutes": CODE_TTL_MINUTES, "bot_username": bot}


@router.delete("/account", status_code=204)
def unlink_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.query(TelegramLink).filter(TelegramLink.user_id == user.id).delete()
    db.commit()


# ───────────── سمت ربات (امضای HMAC؛ بدون کوکی) ─────────────
def _linked_user(db: Session, telegram_user_id: int) -> User:
    link = db.scalar(select(TelegramLink).where(TelegramLink.telegram_user_id == telegram_user_id))
    user = db.get(User, link.user_id) if link else None
    if not user:
        raise HTTPException(404, "این تلگرام هنوز به حساب سایت وصل نیست")
    if not user.is_active:
        raise HTTPException(403, "حساب سایت غیرفعال است")
    return user


class LinkIn(BaseModel):
    code: str = Field(min_length=4, max_length=32)
    telegram_user_id: int
    username: str = Field("", max_length=64)


@router.post("/link")
def bot_link_account(request: Request, body: LinkIn, db: Session = Depends(get_db)):
    _authenticate(request)
    code = re.sub(r"[\s-]", "", body.code).upper()
    row = db.scalar(select(TelegramLinkCode).where(
        TelegramLinkCode.code_hash == hashlib.sha256(code.encode()).hexdigest()))
    if not row or row.expires_at < utcnow():
        raise HTTPException(400, "کد نامعتبر یا منقضی شده است؛ از سایت کد جدید بگیرید")
    taken = db.scalar(select(TelegramLink).where(TelegramLink.telegram_user_id == body.telegram_user_id))
    if taken and taken.user_id != row.user_id:
        raise HTTPException(409, "این حساب تلگرام قبلاً به کاربر دیگری وصل شده است")
    db.query(TelegramLink).filter(TelegramLink.user_id == row.user_id).delete()
    db.flush()
    db.add(TelegramLink(user_id=row.user_id, telegram_user_id=body.telegram_user_id, username=body.username))
    db.delete(row)
    user = db.get(User, row.user_id)
    if user:
        activity(db, user, "telegram.link", {})
    db.commit()
    return {"ok": True, "name": getattr(user, "name", "") or ""}


class IngestIn(BaseModel):
    telegram_user_id: int
    chat_id: int
    message_id: int
    file_unique_id: str = Field(max_length=256)
    kind: str = Field("document", max_length=20)
    file_name: str = Field("", max_length=255)
    mime_type: str = Field("", max_length=120)
    file_size: int = Field(0, ge=0)


_DEFAULT_MIME = {"photo": "image/jpeg", "voice": "audio/ogg", "video_note": "video/mp4", "animation": "video/mp4"}


def _file_dict(f: FileRecord) -> dict:
    return {"id": f.id, "name": f.name, "size": f.size, "content_type": f.content_type,
            "in_telegram": (f.storage_backend == "telegram" and bool(f.telegram_file_id)),
            "url": f"/api/files/{f.id}/download"}


@router.post("/ingest", status_code=201)
def bot_ingest(request: Request, body: IngestIn, db: Session = Depends(get_db)):
    """فایلی که کاربر برای ربات فرستاده را به «فایل‌های سایت» تبدیل می‌کند و file_id را ذخیره می‌کند."""
    _authenticate(request)
    s = get_settings()
    user = _linked_user(db, body.telegram_user_id)
    limit = min(s.max_upload_mb * 1024 * 1024, BOT_API_DOWNLOAD_LIMIT)
    if body.file_size and body.file_size > limit:
        raise HTTPException(413, f"حداکثر حجم فایل {limit // (1024 * 1024)} مگابایت است")
    used = db.scalar(select(func.coalesce(func.sum(FileRecord.size), 0)).where(FileRecord.user_id == user.id))
    quota = s.user_quota_mb * 1024 * 1024
    if used + body.file_size > quota:
        raise HTTPException(413, "سهمیه فضای شما پر است")
    dup = db.scalar(select(FileRecord).where(FileRecord.user_id == user.id,
                                             FileRecord.telegram_file_unique_id == body.file_unique_id))
    if dup:
        return {**_file_dict(dup), "duplicate": True}
    from app.files.telegram import TelegramStorage, TelegramStorageConfigError, TelegramStorageError
    try:
        storage = TelegramStorage()
    except TelegramStorageConfigError:
        raise HTTPException(409, "ذخیره‌سازی تلگرام در سایت فعال/تنظیم نشده است (پنل مالک ← تنظیمات)") from None
    try:
        meta = storage.forward(body.chat_id, body.message_id)
    except TelegramStorageError:
        raise HTTPException(502, "کپی فایل در گروه ذخیره‌سازی ناموفق بود؛ ربات باید عضو گروه باشد") from None
    try:
        digest, real_size = storage.digest(meta["file_id"])
        if real_size > limit or used + real_size > quota:
            raise HTTPException(413, "حجم فایل بیشتر از حد مجاز است")
    except (TelegramStorageError, HTTPException) as exc:
        try:
            storage.delete(meta.get("message_id"))
        except Exception:
            log.warning("could not remove forwarded copy message_id=%s", meta.get("message_id"))
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "خواندن فایل از تلگرام ناموفق بود") from None
    kind = meta.get("kind") or body.kind
    mime = (meta.get("mime_type") or body.mime_type or _DEFAULT_MIME.get(kind) or "application/octet-stream")[:120]
    raw_name = meta.get("file_name") or body.file_name
    if not raw_name:
        ext = ".jpg" if kind == "photo" else (mimetypes.guess_extension(mime.split(";")[0]) or "")
        raw_name = f"{kind}_{(meta.get('file_unique_id') or uuid.uuid4().hex)[:8]}{ext}"
    name = re.sub(r"[\x00-\x1f/\\]", "_", raw_name)[:255]
    rec = FileRecord(user_id=user.id, name=name, category="telegram", content_type=mime, size=real_size,
                     storage_key=f"u{user.id}/tg-{uuid.uuid4().hex}", storage_backend="telegram", sha256=digest,
                     telegram_file_id=meta["file_id"], telegram_file_unique_id=meta.get("file_unique_id") or body.file_unique_id,
                     telegram_chat_id=meta["chat_id"], telegram_message_id=meta.get("message_id"),
                     telegram_file_size=real_size)
    try:
        db.add(rec)
        activity(db, user, "file.upload", {"name": name, "via": "telegram-bot"})
        db.commit()
    except Exception:
        db.rollback()
        log.error("Orphaned Telegram ingest: message_id=%s chat_id=%s", meta.get("message_id"), meta.get("chat_id"))
        raise
    return {**_file_dict(rec), "duplicate": False}


class WhoIn(BaseModel):
    telegram_user_id: int


@router.post("/files")
def bot_list_files(request: Request, body: WhoIn, db: Session = Depends(get_db)):
    _authenticate(request)
    user = _linked_user(db, body.telegram_user_id)
    rows = db.scalars(select(FileRecord).where(FileRecord.user_id == user.id).order_by(FileRecord.id.desc()).limit(15))
    return {"files": [_file_dict(f) for f in rows]}


class FileRefIn(BaseModel):
    telegram_user_id: int
    id: int


@router.post("/file-ref")
def bot_file_ref(request: Request, body: FileRefIn, db: Session = Depends(get_db)):
    """برای دستور /get: file_id تلگرامی یک فایل کاربر را می‌دهد تا ربات بدون دانلود دوباره بفرستد."""
    _authenticate(request)
    user = _linked_user(db, body.telegram_user_id)
    f = db.scalar(select(FileRecord).where(FileRecord.id == body.id, FileRecord.user_id == user.id))
    if not f:
        raise HTTPException(404, "فایل یافت نشد")
    if f.storage_backend != "telegram" or not f.telegram_file_id:
        raise HTTPException(409, "این فایل در تلگرام ذخیره نشده و فقط از سایت قابل دانلود است")
    return {"file_id": f.telegram_file_id, "name": f.name}
