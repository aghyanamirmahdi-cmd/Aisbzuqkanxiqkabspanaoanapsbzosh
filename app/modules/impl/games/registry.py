"""رجیستری موتورهای بازی داخلی.

تنها مرجع کد قابل‌اجرای بازی‌ها همین رجیستری است. هر موتور در کد برنامه نوشته و
بازبینی می‌شود؛ هیچ import پویا، eval یا فایل آپلودی در کار نیست.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable


class EngineError(Exception):
    """خطای قابل‌نمایش به کاربر هنگام ارزیابی نتیجهٔ بازی."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Evaluation:
    result: str                 # حداکثر ۴۰ نویسه؛ در game_sessions.result ذخیره می‌شود
    score: int | None
    title: str
    message: str


@dataclass(frozen=True)
class GameEngine:
    key: str
    title: str
    score_direction: str        # "higher" | "lower"
    score_unit: str             # نمایش در UI، مثل «ms» یا «امتیاز»
    seed: dict[str, Any]
    runtime_css: str
    runtime_body: str
    runtime_script: str
    # (session, now) -> None ؛ مقداردهی اولیهٔ Session هنگام شروع
    on_start: Callable[[Any, datetime], None] = lambda session, now: None
    # (session, now) -> dict ؛ پیکربندی JSON که به runtime داده می‌شود
    runtime_config: Callable[[Any, datetime], dict] = lambda session, now: {}
    # (session, report, now, active_ms) -> Evaluation ؛ ارزیابی سمت سرور
    evaluate: Callable[[Any, dict | None, datetime, int], Evaluation] = field(default=None)  # type: ignore[assignment]
    # حداقل زمان فعال (میلی‌ثانیه) برای هر حرکت/واحد گزارش‌شده؛ ۰ یعنی بدون بررسی
    min_ms_per_move: int = 0
    # تعداد جایگاه‌های تصویر قابل‌پیکربندی توسط مالک؛ ۰ یعنی بازی تصویر سفارشی ندارد (و CSP تصویر باز نمی‌شود)
    asset_slots: int = 0
    # (raw|None) -> dict ؛ اعتبارسنجی/نرمال‌سازی پیکربندی قابل‌ویرایش توسط مالک (مثل امتیاز هر هدف)؛ None یعنی بازی پیکربندی ندارد.
    # در صورت نامعتبر بودن EngineError می‌دهد. مقدار None به معنی «پیکربندی پیش‌فرض» است.
    normalize_config: Callable[[Any], dict] | None = None
    # (db, game_id, config) -> None ؛ بررسی‌های وابسته به دیتابیس هنگام ذخیرهٔ پیکربندی (مثلاً وجود تصویر)؛ EngineError می‌دهد.
    check_config: Callable[[Any, int, dict], None] | None = None


_REGISTRY: dict[str, GameEngine] = {}


def register(engine: GameEngine) -> GameEngine:
    if engine.key in _REGISTRY:
        raise RuntimeError(f"موتور تکراری: {engine.key}")
    if engine.score_direction not in ("higher", "lower"):
        raise RuntimeError("score_direction نامعتبر است")
    if engine.evaluate is None:
        raise RuntimeError("هر موتور باید evaluate داشته باشد")
    _REGISTRY[engine.key] = engine
    return engine


def get_engine(key: str) -> GameEngine | None:
    return _REGISTRY.get(key)


def engine_keys() -> set[str]:
    return set(_REGISTRY)


def all_engines() -> list[GameEngine]:
    return list(_REGISTRY.values())
