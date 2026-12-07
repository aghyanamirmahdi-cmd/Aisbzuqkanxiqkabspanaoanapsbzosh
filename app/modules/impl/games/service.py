import re
from datetime import datetime, timedelta
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.core.db import utcnow
from app.modules.access import check_access
from app.modules.models import Module
from app.users.models import OWNER, User
from . import engines  # noqa: F401  (ثبت موتورها در رجیستری)
from .models import Game, GameAccessGrant, GameCategory, GameSession
from .registry import all_engines, engine_keys, get_engine

# تنها مرجع اجرای کد بازی، رجیستری موتورهاست. هیچ import پویا یا فایل آپلودی اجرا نمی‌شود.
BUILTIN_GAME_ENTRYPOINTS = frozenset(engine_keys())
STALE_SESSION_HOURS = 6
SUPPORTED_DEVICES = {"android", "ios", "desktop", "tablet"}


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:90]


def get_games_module(db: Session) -> Module | None:
    return db.scalar(select(Module).where(Module.key == "games"))


def check_module_access(db: Session, user: User) -> tuple[bool, str]:
    module = get_games_module(db)
    if not module:
        return False, "missing"
    return check_access(db, user, module)


def ensure_module_access(db: Session, user: User) -> None:
    ok, reason = check_module_access(db, user)
    if not ok:
        status = 404 if reason == "missing" else 403
        raise HTTPException(status, "دسترسی به مرکز بازی‌ها فعال نیست")


def get_game_category(db: Session, name: str) -> GameCategory | None:
    name = (name or "").strip()
    if not name:
        return None
    slug = slugify(name)
    if not slug:
        import hashlib
        slug = "category-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
    row = db.scalar(select(GameCategory).where(GameCategory.slug == slug))
    if row:
        if row.name != name:
            row.name = name
        return row
    row = GameCategory(slug=slug, name=name)
    db.add(row)
    db.flush()
    return row


def grant_for(db: Session, user_id: int, game_id: int) -> GameAccessGrant | None:
    return db.scalar(select(GameAccessGrant).where(
        GameAccessGrant.user_id == user_id,
        GameAccessGrant.game_id == game_id,
        GameAccessGrant.is_active.is_(True),
        or_(GameAccessGrant.expires_at.is_(None), GameAccessGrant.expires_at > utcnow()),
    ))


def game_accessible(db: Session, user: User, game: Game) -> bool:
    # وضعیت انتشار و فعال‌سازی مستقل‌اند؛ هر دو باید برقرار باشند.
    if game.publication_status != "published" or not game.is_active:
        return False
    if user.role == OWNER:
        return True
    if game.availability_mode == "all":
        return True
    return grant_for(db, user.id, game.id) is not None


def require_game_access(db: Session, user: User, game: Game) -> None:
    ensure_module_access(db, user)
    if not game_accessible(db, user, game):
        # 404 برای عدم افشای وجود بازی‌های محدود/پیش‌نویس.
        raise HTTPException(404, "این بازی در دسترس شما نیست یا غیرفعال شده است")
    if game.package_type != "builtin" or get_engine(game.entry_point) is None:
        raise HTTPException(503, "نسخهٔ اجرایی این بازی در دسترس نیست")


def category_name(db: Session, game: Game) -> str:
    category = db.get(GameCategory, game.category_id) if game.category_id else None
    return category.name if category else "عمومی"


def engine_meta(game: Game) -> dict:
    engine = get_engine(game.entry_point)
    return {"score_unit": engine.score_unit if engine else "",
            "score_direction": engine.score_direction if engine else game.score_direction}


def public_game(db: Session, game: Game, stats=None, favorite=False) -> dict:
    return {**engine_meta(game),
        "id": game.id, "slug": game.slug, "name": game.name,
        "description": game.description, "instructions": game.instructions,
        "category": category_name(db, game), "thumbnail_url": game.thumbnail_url,
        "version": game.version, "entry_point": game.entry_point,
        "supported_devices": game.supported_devices,
        "display_order": game.display_order, "is_favorite": bool(favorite),
        "statistics": stats or {"total_sessions": 0, "total_duration_seconds": 0, "best_score": None},
    }


def admin_game(db: Session, game: Game) -> dict:
    engine = get_engine(game.entry_point)
    return {"asset_slots": engine.asset_slots if engine else 0,
        "config_kind": engine.key if engine and engine.normalize_config else "",
        "id": game.id, "slug": game.slug, "name": game.name,
        "description": game.description, "instructions": game.instructions,
        "category": category_name(db, game), "thumbnail_url": game.thumbnail_url,
        "version": game.version, "entry_point": game.entry_point,
        "supported_devices": game.supported_devices,
        "publication_status": game.publication_status, "is_active": game.is_active,
        "availability_mode": game.availability_mode, "package_type": game.package_type,
        "display_order": game.display_order, "score_direction": game.score_direction,
        "created_at": game.created_at.isoformat(), "updated_at": game.updated_at.isoformat(),
    }


def seed_game_catalog(db: Session) -> None:
    """بازی‌های داخلی را در حالت پیش‌نویس ثبت می‌کند؛ هرگز خودکار منتشر یا فعال نمی‌شوند."""
    for engine in all_engines():
        spec = engine.seed
        if db.scalar(select(Game.id).where(Game.slug == spec["slug"])):
            continue
        category = get_game_category(db, spec["category"])
        db.add(Game(
            slug=spec["slug"], name=spec["name"], description=spec["description"],
            instructions=spec["instructions"], category_id=category.id if category else None,
            thumbnail_url="", version="1.0.0", entry_point=engine.key,
            supported_devices=["android", "ios", "desktop", "tablet"],
            publication_status="draft", is_active=False, availability_mode="selected",
            package_type="builtin", package_key="", display_order=spec["display_order"],
            score_direction=engine.score_direction,
        ))
    db.commit()


def expire_stale_sessions(db: Session, user_id: int | None = None) -> int:
    """Sessionهای رهاشده (started/paused قدیمی‌تر از STALE_SESSION_HOURS) را می‌بندد."""
    now = utcnow()
    cutoff = now - timedelta(hours=STALE_SESSION_HOURS)
    stmt = update(GameSession).where(GameSession.status.in_(("started", "paused")),
                                     GameSession.started_at < cutoff)
    if user_id is not None:
        stmt = stmt.where(GameSession.user_id == user_id)
    res = db.execute(stmt.values(status="abandoned", result="expired", finished_at=now, paused_at=None))
    return res.rowcount or 0


def abandon_active_sessions(db: Session, user_id: int, game_id: int) -> int:
    """با شروع Session جدید، Sessionهای فعال قبلی همان کاربر/بازی بسته می‌شوند."""
    rows = db.scalars(select(GameSession).where(
        GameSession.user_id == user_id, GameSession.game_id == game_id,
        GameSession.status.in_(("started", "paused")))).all()
    now = utcnow()
    for row in rows:
        paused_ms = row.paused_total_ms
        if row.status == "paused" and row.paused_at:
            paused_ms += max(0, int((now - row.paused_at).total_seconds() * 1000))
        row.status = "abandoned"; row.result = "abandoned"; row.finished_at = now; row.paused_at = None
        row.duration_seconds = max(0, int((now - row.started_at).total_seconds()) - paused_ms // 1000)
    return len(rows)


def sweep_stale_sessions() -> int:
    """پاک‌سازی دوره‌ای (همهٔ کاربران) با Session دیتابیس مستقل؛ خطا هرگز برنامه را متوقف نمی‌کند."""
    import logging
    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        count = expire_stale_sessions(db)
        db.commit()
        return count
    except Exception:  # noqa: BLE001
        db.rollback()
        logging.getLogger("platform").exception("games: stale session sweep failed")
        return 0
    finally:
        db.close()
