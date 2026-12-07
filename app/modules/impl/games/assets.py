"""مدیریت تصاویر قابل‌پیکربندی بازی‌ها: اعتبارسنجی فایل، آدرس امضاشدهٔ مخصوص Session و تصاویر پیش‌فرض.

- بایت‌ها در storage مشترک پروژه (get_storage) نگهداری می‌شوند؛ هرگز Base64 داخل HTML/JS نمی‌روند.
- iframe بازی sandboxed و بدون کوکی است؛ پس تصویر با آدرس امضاشدهٔ وابسته به Session تحویل می‌شود.
- این ماژول فقط به stdlib وابسته است (بدون Pillow) تا وابستگی تازه‌ای اضافه نشود.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
from pathlib import Path

MAX_IMAGE_BYTES = 3 * 1024 * 1024
MIN_SIDE, MAX_SIDE = 64, 4096
DEFAULTS_DIR = Path(__file__).parent / "defaults"
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_MIME_BY_EXT = {v: k for k, v in _EXT.items()}


class ImageError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def _png_size(d: bytes):
    if len(d) < 24 or d[12:16] != b"IHDR":
        raise ImageError("فایل PNG معتبر نیست")
    return struct.unpack(">II", d[16:24])


def _jpeg_size(d: bytes):
    i, n = 2, len(d)
    while i + 9 < n:
        if d[i] != 0xFF:
            i += 1
            continue
        marker = d[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xFF:
            i += 1
            continue
        seg = struct.unpack(">H", d[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", d[i + 5:i + 9])
            return w, h
        i += 2 + seg
    raise ImageError("ابعاد تصویر JPEG قابل‌خواندن نیست")


def _webp_size(d: bytes):
    kind = d[12:16]
    if kind == b"VP8X" and len(d) >= 30:
        return 1 + int.from_bytes(d[24:27], "little"), 1 + int.from_bytes(d[27:30], "little")
    if kind == b"VP8 " and len(d) >= 30 and d[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", d[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if kind == b"VP8L" and len(d) >= 25 and d[20] == 0x2F:
        bits = int.from_bytes(d[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise ImageError("ابعاد تصویر WebP قابل‌خواندن نیست")


def inspect_image(data: bytes) -> dict:
    """نوع واقعی (از signature، نه نام/Content-Type کلاینت)، ابعاد و حجم را بررسی می‌کند."""
    if not data:
        raise ImageError("فایل خالی است")
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError(f"حجم تصویر نباید بیش از {MAX_IMAGE_BYTES // (1024 * 1024)} مگابایت باشد", 413)
    if data.startswith(b"\xff\xd8\xff"):
        mime, (w, h) = "image/jpeg", _jpeg_size(data)
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime, (w, h) = "image/png", _png_size(data)
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime, (w, h) = "image/webp", _webp_size(data)
    else:
        raise ImageError("فقط تصویر JPEG، PNG یا WebP پذیرفته می‌شود", 415)
    if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE):
        raise ImageError(f"ابعاد تصویر باید بین {MIN_SIDE} تا {MAX_SIDE} پیکسل باشد")
    return {"content_type": mime, "ext": _EXT[mime], "width": w, "height": h, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


# ---------- تصاویر پیش‌فرض (بدون ردیف دیتابیس) ----------
def default_path(engine_key: str, slot: int) -> Path | None:
    base = DEFAULTS_DIR / engine_key
    for ext in ("webp", "png", "jpg"):
        p = base / f"{slot + 1:02d}.{ext}"
        if p.is_file():
            return p
    return None


def default_bytes(engine_key: str, slot: int) -> tuple[bytes, str] | None:
    p = default_path(engine_key, slot)
    if not p:
        return None
    return p.read_bytes(), _MIME_BY_EXT[p.suffix[1:]]


# ---------- آدرس امضاشده ----------
def _secret() -> bytes:
    from app.core.config import get_settings
    return get_settings().secret_key.encode("utf-8")


def sign(session_id: int, slot: int) -> str:
    msg = f"game-asset:v1:{int(session_id)}:{int(slot)}".encode()
    return hmac.new(_secret(), msg, hashlib.sha256).hexdigest()[:40]


def verify(session_id: int, slot: int, token: str) -> bool:
    return isinstance(token, str) and hmac.compare_digest(sign(session_id, slot), token)


def asset_url(session_id: int, slot: int, version: str = "") -> str:
    v = f"&v={version}" if version else ""
    return f"/api/m/games/runtime-asset/{int(session_id)}/{int(slot)}?t={sign(session_id, slot)}{v}"
