"""ذخیرهٔ پیکربندی قابل‌ویرایش بازی‌ها (مثل امتیاز و وزن هر هدف) در جدول مشترک settings.

هیچ جدول یا migration تازه‌ای لازم نیست؛ کلید به‌ازای هر بازی است (`games.config.<game_id>`) و مقدار پیش از
ذخیره و پیش از هر استفاده توسط `engine.normalize_config` اعتبارسنجی می‌شود (داده‌ٔ خراب هرگز به بازی نمی‌رسد).
"""
from __future__ import annotations

from sqlalchemy.orm import Session
from app.core.models import Setting
from .registry import get_engine


def _key(game_id: int) -> str:
    return f"games.config.{int(game_id)}"


def load_raw(db: Session, game_id: int):
    row = db.get(Setting, _key(game_id))
    return row.value.get("v") if row and isinstance(row.value, dict) else None


def load(db: Session, game_id: int, engine_key: str) -> dict:
    engine = get_engine(engine_key)
    if engine is None or engine.normalize_config is None:
        return {}
    try:
        return engine.normalize_config(load_raw(db, game_id))
    except Exception:  # noqa: BLE001  (پیکربندی خراب ← بازگشت به پیش‌فرض امن)
        return engine.normalize_config(None)


def save(db: Session, game_id: int, value: dict) -> None:
    row = db.get(Setting, _key(game_id))
    if row is None:
        db.add(Setting(key=_key(game_id), value={"v": value}))
    else:
        row.value = {"v": value}


def delete(db: Session, game_id: int) -> None:
    row = db.get(Setting, _key(game_id))
    if row is not None:
        db.delete(row)
