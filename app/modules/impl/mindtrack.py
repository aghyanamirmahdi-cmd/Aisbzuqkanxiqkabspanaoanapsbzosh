"""ماژول MINDTRACK (همراه هوشمند مطالعه): وضعیت کامل برنامه برای هر کاربر به‌صورت یک سند JSON ذخیره می‌شود.

- هر کاربر فقط سند خودش را می‌بیند (user_id از نشست گرفته می‌شود، نه از ورودی).
- ذخیره با «نسخه» (rev) انجام می‌شود تا نوشتن هم‌زمان از دو دستگاه یا دو تب، بی‌صدا داده را جایگزین نکند (409).
- منطق برنامه‌ریزی/تحلیل سمت کلاینت است؛ سرور فقط ذخیره، اعتبارسنجی ساختار و سقف حجم را انجام می‌دهد.
"""
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, Integer, Text, DateTime, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, get_db, utcnow
from app.modules.access import require_module
from app.users.models import User

MAX_BYTES = 2 * 1024 * 1024  # سقف حجم سند هر کاربر
LIST_KEYS = ("courses", "sessions", "plan")


class MindtrackState(Base):
    __tablename__ = "mindtrack_states"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    data: Mapped[str] = mapped_column(Text, default="{}")
    rev: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StateIn(BaseModel):
    rev: int = Field(ge=0)
    data: dict[str, Any]


router = APIRouter(prefix="/api/m/mindtrack", tags=["mindtrack"])


def _validate(data: dict) -> str:
    if not isinstance(data.get("profile"), dict):
        raise HTTPException(422, "ساختار داده معتبر نیست (profile)")
    for k in LIST_KEYS:
        if k in data and not isinstance(data[k], list):
            raise HTTPException(422, f"ساختار داده معتبر نیست ({k})")
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise HTTPException(413, "حجم داده از حد مجاز بیشتر است")
    return raw


@router.get("/state")
def get_state(user: User = Depends(require_module("mindtrack")), db: Session = Depends(get_db)):
    row = db.scalar(select(MindtrackState).where(MindtrackState.user_id == user.id))
    if not row:
        return {"rev": 0, "data": None}
    return {"rev": row.rev, "data": json.loads(row.data)}


@router.put("/state")
def put_state(body: StateIn, user: User = Depends(require_module("mindtrack")), db: Session = Depends(get_db)):
    raw = _validate(body.data)
    row = db.scalar(select(MindtrackState).where(MindtrackState.user_id == user.id))
    if not row:
        if body.rev != 0:
            raise HTTPException(409, "نسخهٔ داده با سرور هم‌خوان نیست")
        db.add(MindtrackState(user_id=user.id, data=raw, rev=1))
        try:
            db.commit()
        except IntegrityError:  # دو درخواست هم‌زمان برای اولین ذخیره
            db.rollback()
            raise HTTPException(409, "نسخهٔ داده با سرور هم‌خوان نیست")
        return {"rev": 1}
    # compare-and-swap اتمی: فقط اگر نسخه هنوز همان باشد به‌روز می‌شود
    res = db.execute(update(MindtrackState)
                     .where(MindtrackState.user_id == user.id, MindtrackState.rev == body.rev)
                     .values(data=raw, rev=body.rev + 1, updated_at=utcnow()))
    db.commit()
    if res.rowcount != 1:
        raise HTTPException(409, "نسخهٔ داده با سرور هم‌خوان نیست")
    return {"rev": body.rev + 1}
