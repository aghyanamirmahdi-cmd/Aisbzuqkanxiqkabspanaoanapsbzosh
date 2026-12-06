"""Telegram Bot API storage adapter. No Telegram credentials are exposed to callers."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
from contextlib import contextmanager
from urllib.parse import quote

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)


MEDIA_KINDS = ("document", "video", "audio", "voice", "animation", "video_note", "photo")


def extract_media(message):
    """(kind, media_dict) اولین فایل داخل پیام تلگرام؛ برای عکس بزرگ‌ترین اندازه."""
    if not isinstance(message, dict):
        return None, None
    for kind in MEDIA_KINDS:
        v = message.get(kind)
        if kind == "photo" and isinstance(v, list) and v:
            v = max((p for p in v if isinstance(p, dict)), key=lambda p: p.get("file_size") or 0, default=None)
        if isinstance(v, dict) and v.get("file_id"):
            return kind, v
    return None, None


class TelegramStorageError(RuntimeError):
    pass


class TelegramStorageConfigError(TelegramStorageError):
    pass


def telegram_runtime_enabled() -> bool:
    s = get_settings()
    if not s.telegram_storage_enabled:
        return False
    # Environment configuration is the master safety switch; the owner may disable
    # the feature at runtime without exposing or changing deployment secrets.
    try:
        from app.core.db import get_engine, SessionLocal
        if get_engine() is not None:
            from app.core.models import Setting
            db = SessionLocal()
            try:
                row = db.get(Setting, "telegram_storage_enabled")
                if row is not None:
                    return bool(row.value.get("v", True))
            finally:
                db.close()
    except Exception:
        log.warning("Could not read Telegram runtime setting; failing closed")
        return False
    return True


def telegram_config():
    s = get_settings()
    enabled = telegram_runtime_enabled()
    token = (s.telegram_bot_token or "").strip()
    chat_id = (s.telegram_storage_chat_id or "").strip()
    base = (s.telegram_api_base_url or "https://api.telegram.org").rstrip("/")
    if not enabled:
        raise TelegramStorageConfigError("Telegram storage is disabled")
    if not token or not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise TelegramStorageConfigError("Telegram bot token is missing or invalid")
    if not chat_id or len(chat_id) > 128:
        raise TelegramStorageConfigError("Telegram storage chat ID is missing or invalid")
    if not base.startswith("https://") and not (s.env == "test" and base.startswith("http://")):
        raise TelegramStorageConfigError("Telegram API base URL must use HTTPS")
    return token, chat_id, base


class TelegramStorage:
    def __init__(self, timeout: float = 30.0):
        self.token, self.chat_id, self.base = telegram_config()
        self.timeout = timeout
        self.api = f"{self.base}/bot{self.token}"

    def _request(self, method: str, *, data=None, files=None):
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=10.0)) as client:
                response = client.post(f"{self.api}/{method}", data=data, files=files)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            # Suppress the underlying HTTP exception: its URL can contain the bot token.
            raise TelegramStorageError(f"Telegram {method} request failed") from None
        if not isinstance(payload, dict) or not payload.get("ok"):
            description = payload.get("description", "invalid Telegram response") if isinstance(payload, dict) else "invalid Telegram response"
            description = str(description).replace(self.token, "[redacted]")
            raise TelegramStorageError(f"Telegram {method} failed: {description[:300]}")
        return payload.get("result")

    def get_me(self):
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=10.0)) as client:
                response = client.get(f"{self.api}/getMe")
            response.raise_for_status(); payload = response.json()
        except (httpx.HTTPError, ValueError):
            raise TelegramStorageError("Telegram bot connection failed") from None
        if not isinstance(payload, dict) or not payload.get("ok") or not isinstance(payload.get("result"), dict):
            raise TelegramStorageError("Telegram rejected the bot token")
        return payload["result"]

    def test_chat(self):
        result = self._request("getChat", data={"chat_id": self.chat_id})
        if not isinstance(result, dict) or str(result.get("id")) != self.chat_id:
            raise TelegramStorageError("Telegram returned an unexpected storage chat")
        if result.get("type") not in ("group", "supergroup"):
            raise TelegramStorageError("Configured Telegram destination is not a group or supergroup")
        return result

    def upload(self, data: bytes, filename: str, mime_type: str):
        safe_name = os.path.basename((filename or "file").replace("\\", "/"))[:255] or "file"
        digest = hashlib.sha256(data).hexdigest()
        result = self._request("sendDocument", data={"chat_id": self.chat_id},
                               files={"document": (safe_name, data, mime_type or "application/octet-stream")})
        doc = result.get("document") if isinstance(result, dict) else None
        if not isinstance(doc, dict) or not doc.get("file_id"):
            raise TelegramStorageError("Telegram upload response did not contain a document file_id")
        return {
            "file_id": str(doc["file_id"]), "file_unique_id": doc.get("file_unique_id"),
            "message_id": result.get("message_id"), "chat_id": str((result.get("chat") or {}).get("id", self.chat_id)),
            "file_size": int(doc.get("file_size", len(data))), "sha256": digest,
        }

    def forward(self, from_chat_id, message_id):
        """پیام کاربر را به گروه ذخیره‌سازی فوروارد می‌کند و file_id نسخهٔ پایدار را برمی‌گرداند."""
        result = self._request("forwardMessage", data={"chat_id": self.chat_id, "from_chat_id": from_chat_id,
                                                       "message_id": message_id})
        kind, media = extract_media(result)
        if not media:
            raise TelegramStorageError("Forwarded Telegram message did not contain a file")
        return {"kind": kind, "file_id": str(media["file_id"]), "file_unique_id": media.get("file_unique_id"),
                "message_id": result.get("message_id"), "chat_id": str((result.get("chat") or {}).get("id", self.chat_id)),
                "file_size": int(media.get("file_size") or 0), "file_name": media.get("file_name"),
                "mime_type": media.get("mime_type")}

    def digest(self, file_id: str):
        """فایل را یک‌بار دانلود می‌کند و (sha256, اندازهٔ واقعی) را برمی‌گرداند؛ چیزی نگه نمی‌دارد."""
        h, size = hashlib.sha256(), 0
        with self.retrieve_spooled(file_id) as spool:
            while True:
                chunk = spool.read(64 * 1024)
                if not chunk:
                    break
                h.update(chunk); size += len(chunk)
        return h.hexdigest(), size

    def _file_path(self, file_id: str):
        result = self._request("getFile", data={"file_id": file_id})
        path = result.get("file_path") if isinstance(result, dict) else None
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise TelegramStorageError("Telegram returned an invalid file path")
        return path

    @contextmanager
    def retrieve_spooled(self, file_id: str, expected_sha256: str | None = None):
        """Download into a bounded-memory temporary spool, verify, then yield it."""
        path = self._file_path(file_id)
        spool = tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024, mode="w+b")
        digest = hashlib.sha256()
        try:
            try:
                with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=10.0), follow_redirects=False) as client:
                    with client.stream("GET", f"{self.base}/file/bot{self.token}/{quote(path, safe='/')}") as response:
                        response.raise_for_status()
                        for chunk in response.iter_bytes(64 * 1024):
                            spool.write(chunk); digest.update(chunk)
            except httpx.HTTPError:
                raise TelegramStorageError("Telegram file download failed") from None
            if expected_sha256 and digest.hexdigest() != expected_sha256:
                raise TelegramStorageError("Retrieved file failed SHA-256 integrity verification")
            spool.seek(0)
            yield spool
        finally:
            spool.close()

    def get(self, file_id: str, expected_sha256: str | None = None) -> bytes:
        with self.retrieve_spooled(file_id, expected_sha256) as spool:
            return spool.read()

    def delete(self, message_id: int | None):
        if not message_id:
            return
        self._request("deleteMessage", data={"chat_id": self.chat_id, "message_id": message_id})

    def test_upload(self):
        result = self._request("sendDocument", data={"chat_id": self.chat_id},
                               files={"document": ("telegram-storage-test.txt", b"telegram storage connection test", "text/plain")})
        msg_id = result.get("message_id") if isinstance(result, dict) else None
        if msg_id:
            try: self.delete(msg_id)
            except TelegramStorageError: log.warning("Telegram test message %s could not be deleted", msg_id)
        return bool(msg_id)
