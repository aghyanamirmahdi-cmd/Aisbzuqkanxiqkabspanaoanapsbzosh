"""ابزارهای مشترک StudySpace: وابستگی‌ها، بارگذاری امن اتاق/عضو، رویداد، پاک‌سازی متن."""
import re
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.modules.access import require_module
from app.modules.models import Module
from app.users.models import User

from . import settings as S
from .models import M_ACTIVE, SSEvent, SSMember, SSRoom, SSUserLimit
from .perms import can

ONLINE_SECONDS = 45
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]")


def clean(s: str | None, maxlen: int, multiline: bool = False) -> str:
    """حذف کاراکترهای کنترلی/بازنویسی جهت؛ متن به‌صورت خام ذخیره می‌شود و UI فقط با textContent نمایش می‌دهد."""
    s = _CTRL.sub("", s or "")
    if not multiline:
        s = re.sub(r"\s+", " ", s)
    return s.strip()[:maxlen]


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def cfg(db: Session) -> dict:
    m = db.scalar(select(Module).where(Module.key == "study_space"))
    return S.effective(m.settings if m else None)


def ss_user(user: User = Depends(require_module("study_space")), db: Session = Depends(get_db)) -> User:
    """کاربر واردشده‌ای که به ماژول دسترسی دارد و در StudySpace مسدود نیست."""
    lim = db.get(SSUserLimit, user.id)
    if lim and lim.banned:
        raise HTTPException(403, "دسترسی شما به فضای مطالعه محدود شده است")
    return user


def get_member(db: Session, room_id: int, user_id: int) -> SSMember | None:
    return db.scalar(select(SSMember).where(SSMember.room_id == room_id, SSMember.user_id == user_id))


def member_count(db: Session, room_id: int) -> int:
    return db.scalar(select(func.count()).select_from(SSMember).where(
        SSMember.room_id == room_id, SSMember.status == M_ACTIVE)) or 0


def need(db: Session, user: User, room_id: int, action: str = "read", allow_closed: bool = False) -> tuple[SSRoom, SSMember]:
    """تنها مسیر دسترسی به اتاق برای endpointهای عضو‌محور.
    غیرعضو/اتاق ناموجود → ۴۰۴ یکسان (وجود اتاق خصوصی لو نمی‌رود)."""
    room = db.get(SSRoom, room_id)
    mem = get_member(db, room_id, user.id) if room else None
    if room is None or mem is None or mem.status != M_ACTIVE:
        raise HTTPException(404, "یافت نشد")
    if room.status != "active":
        # اتاق بسته: فقط مالک و فقط برای حذف نهایی (با allow_closed)
        if allow_closed and action == "room.delete" and mem.role == "owner":
            return room, mem
        raise HTTPException(409, "این اتاق پایان یافته یا غیرفعال است")
    if not can(action=action, room=room, member=mem):
        raise HTTPException(403, "دسترسی غیرمجاز")
    return room, mem


def push(db: Session, room: SSRoom, kind: str, payload: dict | None = None, bump: bool = False) -> None:
    """رویداد زنده (فقط شناسه/نوع؛ بدون داده‌ی حساس). bump=True نسخه‌ی وضعیت مشترک را بالا می‌برد."""
    db.add(SSEvent(room_id=room.id, kind=kind, payload=payload or {}))
    room.last_active_at = utcnow()
    if bump:
        room.v = (room.v or 1) + 1


def online_cutoff() -> datetime:
    return utcnow() - timedelta(seconds=ONLINE_SECONDS)
