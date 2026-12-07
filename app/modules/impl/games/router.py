from datetime import datetime, timedelta
from typing import Literal
import hashlib
import secrets
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.core.audit import activity, audit
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.core.security import rate_limit
from app.modules.access import require_module
from app.modules.models import Module
from app.users.models import User
from . import assets as game_assets
from . import game_config
from .models import Game, GameAccessGrant, GameAsset, GameFavorite, GameSession, GameStatistics
from .registry import EngineError, all_engines, get_engine
from .runtime import render_runtime
from .service import (abandon_active_sessions, admin_game, category_name,
                      check_module_access, ensure_module_access, expire_stale_sessions,
                      game_accessible, get_game_category, public_game,
                      require_game_access)

router = APIRouter(prefix="/api/m/games", tags=["games"])
module_access = Depends(require_module("games"))


class GameCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=140)
    description: str = Field("", max_length=1200)
    instructions: str = Field("", max_length=10000)
    category: str = Field("عمومی", max_length=120)
    thumbnail_url: str = Field("", max_length=500)
    version: str = Field("1.0.0", min_length=1, max_length=40)
    entry_point: str = Field("reaction", min_length=2, max_length=80, pattern=r"^[a-z0-9_]+$")
    supported_devices: list[Literal["android", "ios", "desktop", "tablet"]] = Field(
        default_factory=lambda: ["android", "ios", "desktop", "tablet"], max_length=4)
    display_order: int = Field(100, ge=0, le=100000)
    score_direction: Literal["higher", "lower"] = "lower"

    @field_validator("thumbnail_url")
    @classmethod
    def safe_thumbnail(cls, value):
        if value and not (value.startswith("https://") or value.startswith("/static/")):
            raise ValueError("تصویر باید HTTPS یا مسیر داخلی /static باشد")
        return value

    @field_validator("supported_devices")
    @classmethod
    def unique_devices(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("دستگاه تکراری مجاز نیست")
        return value


class GamePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: str | None = Field(None, min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str | None = Field(None, min_length=2, max_length=140)
    description: str | None = Field(None, max_length=1200)
    instructions: str | None = Field(None, max_length=10000)
    category: str | None = Field(None, max_length=120)
    thumbnail_url: str | None = Field(None, max_length=500)
    version: str | None = Field(None, min_length=1, max_length=40)
    entry_point: str | None = Field(None, min_length=2, max_length=80, pattern=r"^[a-z0-9_]+$")
    supported_devices: list[Literal["android", "ios", "desktop", "tablet"]] | None = Field(None, max_length=4)
    display_order: int | None = Field(None, ge=0, le=100000)
    score_direction: Literal["higher", "lower"] | None = None
    availability_mode: Literal["all", "selected"] | None = None
    is_active: bool | None = None

    @field_validator("thumbnail_url")
    @classmethod
    def safe_thumbnail(cls, value):
        if value and not (value.startswith("https://") or value.startswith("/static/")):
            raise ValueError("تصویر باید HTTPS یا مسیر داخلی /static باشد")
        return value


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: list[int] = Field(min_length=1, max_length=200)
    expires_at: datetime | None = None

    @field_validator("user_ids")
    @classmethod
    def unique_ids(cls, value):
        if any(x <= 0 for x in value) or len(set(value)) != len(value):
            raise ValueError("شناسه‌های کاربر باید مثبت و بدون تکرار باشند")
        return value

    @field_validator("expires_at")
    @classmethod
    def future_expiry(cls, value):
        if value is not None:
            if value.tzinfo is not None:
                from datetime import timezone
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
            if value <= utcnow():
                raise ValueError("تاریخ انقضا باید در آینده باشد")
        return value


# گزارش بازی‌های کم‌حجم زیر ۲۰۰۰ نویسه است؛ گزارش فشردهٔ ضربه‌های «مول‌زنی» (حتی با سخت‌ترین تنظیمات) زیر ۶۰۰۰ نویسه می‌ماند؛ سقف ۱۲۰۰۰ حاشیهٔ ایمن است.
MAX_REPORT_CHARS = 12000


class FinishIn(BaseModel):
    # فیلدهای اضافه (مثل score جعلی) عمداً نادیده گرفته می‌شوند؛ ارزیابی فقط در موتور سمت سرور است.
    model_config = ConfigDict(extra="ignore")
    report: dict | None = None

    @field_validator("report")
    @classmethod
    def small_report(cls, value):
        if value is not None and len(str(value)) > MAX_REPORT_CHARS:
            raise ValueError("گزارش بازی بیش‌ازحد بزرگ است")
        return value


class SessionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "abandon"]


def _limit(user: User, action: str, maximum: int, window: int = 60):
    rate_limit(f"games:{action}:user:{user.id}", maximum, window)


def _get_accessible_game(db: Session, user: User, game_id: int) -> Game:
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    require_game_access(db, user, game)
    return game


def _get_owned_session(db: Session, user: User, session_id: int) -> GameSession:
    session = db.get(GameSession, session_id)
    if not session or session.user_id != user.id:
        raise HTTPException(404, "جلسهٔ بازی یافت نشد")
    game = db.get(Game, session.game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    require_game_access(db, user, game)
    return session


def _stats_dict(db: Session, user_id: int, game_id: int) -> dict:
    row = db.scalar(select(GameStatistics).where(
        GameStatistics.user_id == user_id, GameStatistics.game_id == game_id))
    if not row:
        return {"total_sessions": 0, "total_duration_seconds": 0, "best_score": None}
    return {"total_sessions": row.total_sessions, "total_duration_seconds": row.total_duration_seconds,
            "best_score": row.best_score, "last_played_at": row.last_played_at.isoformat() if row.last_played_at else None}


def _favorite_ids(db: Session, user_id: int) -> set[int]:
    return set(db.scalars(select(GameFavorite.game_id).where(GameFavorite.user_id == user_id)).all())


@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ok, reason = check_module_access(db, user)
    module = db.scalar(select(Module).where(Module.key == "games"))
    return {"module_access": ok, "module_active": bool(module and module.is_active), "reason": reason,
            "title": "مرکز بازی‌ها"}


@router.get("/library")
def library(user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    games = db.scalars(select(Game).where(
        Game.publication_status == "published", Game.is_active.is_(True)
    ).order_by(Game.display_order, Game.id)).all()
    visible = [g for g in games if game_accessible(db, user, g)]
    favorites = _favorite_ids(db, user.id)
    recent_rows = db.scalars(select(GameSession).where(
        GameSession.user_id == user.id, GameSession.status == "finished"
    ).order_by(GameSession.finished_at.desc()).limit(12)).all()
    recent = []
    seen = set()
    visible_by_id = {g.id: g for g in visible}
    for session in recent_rows:
        g = visible_by_id.get(session.game_id)
        if g and g.id not in seen:
            recent.append(public_game(db, g, _stats_dict(db, user.id, g.id), g.id in favorites))
            seen.add(g.id)
    categories = sorted({category_name(db, g) for g in visible})
    stat_rows = db.scalars(select(GameStatistics).where(GameStatistics.user_id == user.id)).all()
    return {"games": [public_game(db, g, _stats_dict(db, user.id, g.id), g.id in favorites) for g in visible],
            "categories": categories, "recently_played": recent,
            "favorites": [public_game(db, g, _stats_dict(db, user.id, g.id), True) for g in visible if g.id in favorites],
            "summary": {"total_games_played": sum(s.total_sessions for s in stat_rows),
                        "total_gaming_time_seconds": sum(s.total_duration_seconds for s in stat_rows)}}


@router.get("/games")
def list_games(q: str = Query("", max_length=100), category: str = Query("", max_length=120),
               user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    rows = db.scalars(select(Game).where(
        Game.publication_status == "published", Game.is_active.is_(True)
    ).order_by(Game.display_order, Game.id)).all()
    favorites = _favorite_ids(db, user.id)
    q = q.casefold().strip()
    out = []
    for game in rows:
        if not game_accessible(db, user, game):
            continue
        cat = category_name(db, game)
        if category and cat != category:
            continue
        if q and q not in (game.name + " " + game.description + " " + cat).casefold():
            continue
        out.append(public_game(db, game, _stats_dict(db, user.id, game.id), game.id in favorites))
    return out


@router.get("/games/{slug}")
def game_detail(slug: str, user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    game = db.scalar(select(Game).where(Game.slug == slug))
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    require_game_access(db, user, game)
    return public_game(db, game, _stats_dict(db, user.id, game.id),
                       bool(db.scalar(select(GameFavorite.id).where(GameFavorite.user_id == user.id,
                                                                     GameFavorite.game_id == game.id))))


@router.post("/games/{game_id}/sessions", status_code=201)
def start_session(game_id: int, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_db), _=module_access):
    _limit(user, "session-start", 12)
    game = _get_accessible_game(db, user, game_id)
    engine = get_engine(game.entry_point)
    now = utcnow()
    expire_stale_sessions(db, user.id)
    abandon_active_sessions(db, user.id, game.id)
    session = GameSession(user_id=user.id, game_id=game.id, game_version=game.version,
                          status="started", started_at=now)
    engine.on_start(session, now)
    db.add(session)
    activity(db, user, "games.session.start", {"game_id": game.id, "slug": game.slug})
    db.commit()
    db.refresh(session)
    return {"id": session.id, "game_slug": game.slug, "game_version": session.game_version,
            "started_at": session.started_at.isoformat(),
            "runtime_url": f"/api/m/games/runtime/{game.slug}?session_id={session.id}"}


@router.patch("/sessions/{session_id}")
def update_session(session_id: int, body: SessionAction, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    _limit(user, "session-update", 30)
    session = db.get(GameSession, session_id)
    if not session or session.user_id != user.id:
        raise HTTPException(404, "جلسهٔ بازی یافت نشد")
    # ترک‌کردن فقط عملیات پاک‌سازی Session خود کاربر است؛ حتی پس از قطع
    # دسترسی/خاموش‌شدن ماژول باید ممکن باشد تا Session رهاشده باقی نماند.
    # مکث و ادامه همچنان به مجوز جاری ماژول و بازی نیاز دارند.
    if body.action != "abandon":
        game = db.get(Game, session.game_id)
        if not game:
            raise HTTPException(404, "بازی یافت نشد")
        require_game_access(db, user, game)
    now = utcnow()
    if body.action == "pause":
        if session.status != "started":
            raise HTTPException(409, "فقط جلسهٔ در حال اجرا قابل توقف موقت است")
        session.status = "paused"
        session.paused_at = now
    elif body.action == "resume":
        if session.status != "paused" or not session.paused_at:
            raise HTTPException(409, "جلسه در وضعیت توقف موقت نیست")
        paused_ms = max(0, int((now - session.paused_at).total_seconds() * 1000))
        session.paused_total_ms += paused_ms
        if session.challenge_ready_at:
            session.challenge_ready_at += timedelta(milliseconds=paused_ms)
        session.paused_at = None
        session.status = "started"
    else:
        if session.status not in ("started", "paused"):
            raise HTTPException(409, "جلسه قبلاً پایان یافته است")
        session.status = "abandoned"
        session.finished_at = now
        elapsed = max(0, int((now - session.started_at).total_seconds()) - session.paused_total_ms // 1000)
        session.duration_seconds = elapsed
        session.result = "abandoned"
    db.commit()
    return {"id": session.id, "status": session.status}


@router.post("/sessions/{session_id}/finish")
def finish_session(session_id: int, body: FinishIn | None = None, user: User = Depends(current_user),
                   db: Session = Depends(get_db), _=module_access):
    _limit(user, "session-finish", 30)
    session = _get_owned_session(db, user, session_id)
    if session.status != "started":
        raise HTTPException(409, "این جلسه در وضعیت قابل پایان‌دادن نیست")
    game = db.get(Game, session.game_id)
    engine = get_engine(game.entry_point)
    now = utcnow()
    active_ms = max(0, int((now - session.started_at).total_seconds() * 1000) - session.paused_total_ms)
    try:
        # ارزیابی پیش از هر تغییر در Session انجام می‌شود تا گزارش نامعتبر وضعیت را خراب نکند.
        outcome = engine.evaluate(session, body.report if body else None, now, active_ms)
    except EngineError as exc:
        raise HTTPException(exc.status, exc.message)
    session.status = "finished"
    session.finished_at = now
    session.duration_seconds = active_ms // 1000
    session.score = outcome.score
    session.result = outcome.result
    score = outcome.score

    # قفل ردیف کاربر برای سریال‌سازی به‌روزرسانی aggregate در PostgreSQL.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    stats = db.scalar(select(GameStatistics).where(
        GameStatistics.user_id == user.id, GameStatistics.game_id == session.game_id).with_for_update())
    if not stats:
        stats = GameStatistics(user_id=user.id, game_id=session.game_id,
                               total_sessions=0, total_duration_seconds=0)
        db.add(stats)
    stats.total_sessions = (stats.total_sessions or 0) + 1
    stats.total_duration_seconds = (stats.total_duration_seconds or 0) + session.duration_seconds
    stats.last_played_at = now
    if score is not None:
        if stats.best_score is None:
            stats.best_score = score
        elif engine.score_direction == "lower":
            stats.best_score = min(stats.best_score, score)
        else:
            stats.best_score = max(stats.best_score, score)
    activity(db, user, "games.session.finish", {"game_id": game.id, "session_id": session.id,
                                                  "result": session.result, "score": score})
    db.commit()
    return {"id": session.id, "status": session.status, "result": session.result,
            "score": session.score, "duration_seconds": session.duration_seconds,
            "outcome": {"title": outcome.title, "message": outcome.message},
            "score_unit": engine.score_unit, "score_direction": engine.score_direction,
            "statistics": _stats_dict(db, user.id, session.game_id)}


@router.get("/history")
def history(limit: int = Query(30, ge=1, le=100), user: User = Depends(current_user),
            db: Session = Depends(get_db), _=module_access):
    rows = db.execute(select(GameSession, Game).join(Game, Game.id == GameSession.game_id)
                      .where(GameSession.user_id == user.id)
                      .order_by(GameSession.started_at.desc()).limit(limit)).all()
    return [{"id": s.id, "game_id": g.id, "game_name": g.name, "game_slug": g.slug,
             "status": s.status, "started_at": s.started_at.isoformat(),
             "finished_at": s.finished_at.isoformat() if s.finished_at else None,
             "duration_seconds": s.duration_seconds, "score": s.score, "result": s.result}
            for s, g in rows]


@router.get("/statistics")
def statistics(user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    rows = db.scalars(select(GameStatistics).where(GameStatistics.user_id == user.id)).all()
    played = sum(row.total_sessions for row in rows)
    seconds = sum(row.total_duration_seconds for row in rows)
    per_game = []
    for row in rows:
        game = db.get(Game, row.game_id)
        if game:
            per_game.append({"game_id": game.id, "game_name": game.name, "total_sessions": row.total_sessions,
                             "total_duration_seconds": row.total_duration_seconds, "best_score": row.best_score,
                             "last_played_at": row.last_played_at.isoformat() if row.last_played_at else None})
    return {"total_games_played": played, "total_gaming_time_seconds": seconds,
            "highest_score": max((x["best_score"] for x in per_game if x["best_score"] is not None), default=None),
            "per_game": per_game}


@router.get("/favorites")
def favorites(user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    ids = _favorite_ids(db, user.id)
    if not ids:
        return []
    games = db.scalars(select(Game).where(Game.id.in_(ids)).order_by(Game.display_order, Game.id)).all()
    return [public_game(db, game, _stats_dict(db, user.id, game.id), True)
            for game in games if game_accessible(db, user, game)]


@router.post("/favorites/{game_id}", status_code=201)
def add_favorite(game_id: int, user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    game = _get_accessible_game(db, user, game_id)
    _limit(user, "favorite", 60)
    row = db.scalar(select(GameFavorite).where(GameFavorite.user_id == user.id, GameFavorite.game_id == game.id))
    if not row:
        db.add(GameFavorite(user_id=user.id, game_id=game.id))
    db.commit()
    return {"game_id": game.id, "is_favorite": True}


@router.delete("/favorites/{game_id}")
def remove_favorite(game_id: int, user: User = Depends(current_user), db: Session = Depends(get_db), _=module_access):
    _limit(user, "favorite", 60)
    row = db.scalar(select(GameFavorite).where(GameFavorite.user_id == user.id, GameFavorite.game_id == game_id))
    if row:
        db.delete(row)
        db.commit()
    return {"game_id": game_id, "is_favorite": False}


# صفحهٔ بازی از API مستقل و در iframe sandboxed تحویل می‌شود؛ سند هیچ API یا کوکی‌ای در اختیار بازی نمی‌گذارد.
@router.get("/runtime/{slug}", response_class=HTMLResponse)
def game_runtime(slug: str, session_id: int = Query(gt=0), user: User = Depends(current_user),
                 db: Session = Depends(get_db), _=module_access):
    game = db.scalar(select(Game).where(Game.slug == slug))
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    require_game_access(db, user, game)
    session = db.get(GameSession, session_id)
    if not session or session.user_id != user.id or session.game_id != game.id or session.status != "started":
        raise HTTPException(404, "جلسهٔ فعال بازی یافت نشد")
    engine = get_engine(game.entry_point)
    if engine is None:
        raise HTTPException(404, "نسخهٔ اجرایی بازی یافت نشد")
    try:
        config = engine.runtime_config(session, utcnow())
    except EngineError as exc:
        raise HTTPException(exc.status, exc.message)
    return render_runtime(engine, config)


# Owner API: مستقل از فعال بودن ماژول، برای مدیریت و آماده‌سازی آن در دسترس مالک است.
@router.get("/admin/games")
def admin_list_games(db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    return [admin_game(db, game) for game in db.scalars(select(Game).order_by(Game.display_order, Game.id)).all()]


@router.post("/admin/games", status_code=201)
def admin_create_game(body: GameCreate, request: Request, db: Session = Depends(get_db),
                      owner: User = Depends(require_owner)):
    if db.scalar(select(Game.id).where(Game.slug == body.slug)):
        raise HTTPException(409, "شناسهٔ بازی تکراری است")
    engine = get_engine(body.entry_point)
    if engine is None:
        raise HTTPException(422, "این نقطهٔ ورود در فهرست بازی‌های داخلی تأیید نشده است")
    data = body.model_dump()
    data["score_direction"] = engine.score_direction  # جهت امتیاز ویژگی کد موتور است، نه ورودی کلاینت
    category = get_game_category(db, data.pop("category"))
    game = Game(**data, category_id=category.id if category else None,
                package_type="builtin", publication_status="draft", is_active=False,
                availability_mode="selected", package_key="")
    db.add(game)
    audit(db, owner, "games.create", game.slug, request=request)
    db.commit(); db.refresh(game)
    return admin_game(db, game)


@router.patch("/admin/games/{game_id}")
def admin_update_game(game_id: int, body: GamePatch, request: Request,
                      db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    data = body.model_dump(exclude_unset=True)
    if "slug" in data and data["slug"] != game.slug and db.scalar(select(Game.id).where(Game.slug == data["slug"])):
        raise HTTPException(409, "شناسهٔ بازی تکراری است")
    new_engine = get_engine(data.get("entry_point", game.entry_point))
    if new_engine is None:
        raise HTTPException(422, "نقطهٔ ورود تأیید نشده است")
    if "entry_point" in data and data["entry_point"] != game.entry_point:
        if db.scalar(select(GameSession.id).where(GameSession.game_id == game.id).limit(1)) or \
                db.scalar(select(GameStatistics.id).where(GameStatistics.game_id == game.id).limit(1)):
            raise HTTPException(409, "برای بازی دارای سابقه یا آمار، نقطهٔ ورود قابل تغییر نیست")
    data["score_direction"] = new_engine.score_direction
    if "thumbnail_url" in data and data["thumbnail_url"] and not (
            data["thumbnail_url"].startswith("https://") or data["thumbnail_url"].startswith("/static/")):
        raise HTTPException(422, "آدرس تصویر نامعتبر است")
    if "category" in data:
        category = get_game_category(db, data.pop("category"))
        game.category_id = category.id if category else None
    if "supported_devices" in data and len(set(data["supported_devices"] or [])) != len(data["supported_devices"] or []):
        raise HTTPException(422, "دستگاه تکراری مجاز نیست")
    for key, value in data.items():
        if value is None and key != "category":
            continue
        setattr(game, key, value)
    game.updated_at = utcnow()
    audit(db, owner, "games.update", game.slug, {k: str(v)[:200] for k, v in data.items()}, request)
    db.commit(); db.refresh(game)
    return admin_game(db, game)


@router.post("/admin/games/{game_id}/publish")
def admin_publish_game(game_id: int, request: Request, db: Session = Depends(get_db),
                       owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    if game.package_type != "builtin" or get_engine(game.entry_point) is None:
        raise HTTPException(409, "نسخهٔ اجرایی بازی از فهرست مورداعتماد نیست")
    game.publication_status = "published"; game.updated_at = utcnow()
    audit(db, owner, "games.publish", game.slug, request=request)
    db.commit()
    return admin_game(db, game)


@router.post("/admin/games/{game_id}/unpublish")
def admin_unpublish_game(game_id: int, request: Request, db: Session = Depends(get_db),
                         owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    game.publication_status = "draft"; game.updated_at = utcnow()
    audit(db, owner, "games.unpublish", game.slug, request=request)
    db.commit()
    return admin_game(db, game)


@router.post("/admin/games/{game_id}/activate")
def admin_activate_game(game_id: int, request: Request, db: Session = Depends(get_db),
                        owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    if game.publication_status != "published":
        raise HTTPException(409, "ابتدا بازی را منتشر کنید")
    game.is_active = True; game.updated_at = utcnow()
    audit(db, owner, "games.activate", game.slug, request=request)
    db.commit()
    return admin_game(db, game)


@router.post("/admin/games/{game_id}/disable")
def admin_disable_game(game_id: int, request: Request, db: Session = Depends(get_db),
                       owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    game.is_active = False; game.updated_at = utcnow()
    audit(db, owner, "games.disable", game.slug, request=request)
    db.commit()
    return admin_game(db, game)


@router.post("/admin/games/{game_id}/archive")
def admin_archive_game(game_id: int, request: Request, db: Session = Depends(get_db),
                       owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    game.is_active = False; game.publication_status = "archived"; game.updated_at = utcnow()
    audit(db, owner, "games.archive", game.slug, request=request)
    db.commit()
    return admin_game(db, game)


@router.delete("/admin/games/{game_id}")
def admin_delete_game(game_id: int, request: Request, db: Session = Depends(get_db),
                      owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    has_history = db.scalar(select(GameSession.id).where(GameSession.game_id == game_id).limit(1))
    has_stats = db.scalar(select(GameStatistics.id).where(GameStatistics.game_id == game_id).limit(1))
    if has_history or has_stats:
        raise HTTPException(409, "برای این بازی سابقه یا آمار وجود دارد؛ حذف امن نیست. بازی را غیرفعال یا بایگانی کنید")
    audit(db, owner, "games.delete", game.slug, request=request)
    game_config.delete(db, game.id)
    db.delete(game); db.commit()
    return {"deleted": True, "id": game_id}


@router.post("/admin/games/{game_id}/access")
def admin_grant_access(game_id: int, body: GrantIn, request: Request,
                       db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    users = db.scalars(select(User).where(User.id.in_(body.user_ids), User.is_active.is_(True))).all()
    if len(users) != len(body.user_ids):
        raise HTTPException(422, "یک یا چند کاربر وجود ندارند یا غیرفعال هستند")
    now = utcnow()
    for target in users:
        row = db.scalar(select(GameAccessGrant).where(
            GameAccessGrant.game_id == game_id, GameAccessGrant.user_id == target.id))
        if row:
            row.is_active = True; row.granted_by = owner.id; row.granted_at = now; row.expires_at = body.expires_at
        else:
            db.add(GameAccessGrant(user_id=target.id, game_id=game_id, granted_by=owner.id,
                                   granted_at=now, expires_at=body.expires_at, is_active=True))
    audit(db, owner, "games.access.grant", game.slug, {"user_ids": body.user_ids,
                                                        "expires_at": body.expires_at.isoformat() if body.expires_at else None}, request)
    db.commit()
    return {"granted": len(users), "user_ids": body.user_ids,
            "expires_at": body.expires_at.isoformat() if body.expires_at else None}


@router.get("/admin/games/{game_id}/access")
def admin_list_access(game_id: int, db: Session = Depends(get_db),
                      owner: User = Depends(require_owner)):
    if not db.get(Game, game_id):
        raise HTTPException(404, "بازی یافت نشد")
    rows = db.execute(
        select(GameAccessGrant, User)
        .join(User, User.id == GameAccessGrant.user_id)
        .where(GameAccessGrant.game_id == game_id)
        .order_by(User.name, User.id)
        .limit(500)
    ).all()
    now = utcnow()
    return [{
        "user_id": grant.user_id,
        "name": target.name,
        "email": target.email,
        "granted_by": grant.granted_by,
        "is_active": grant.is_active,
        "is_expired": bool(grant.expires_at and grant.expires_at <= now),
        "granted_at": grant.granted_at.isoformat(),
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
    } for grant, target in rows]


@router.delete("/admin/games/{game_id}/access/{user_id}")
def admin_revoke_access(game_id: int, user_id: int, request: Request,
                        db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    row = db.scalar(select(GameAccessGrant).where(GameAccessGrant.game_id == game_id,
                                                  GameAccessGrant.user_id == user_id))
    if not row:
        raise HTTPException(404, "مجوز بازی یافت نشد")
    row.is_active = False
    audit(db, owner, "games.access.revoke", str(game_id), {"user_id": user_id}, request)
    db.commit()
    return {"revoked": True, "user_id": user_id, "game_id": game_id}


@router.get("/admin/entrypoints")
def admin_entrypoints(owner: User = Depends(require_owner)):
    return [{"key": e.key, "title": e.title, "score_direction": e.score_direction,
             "score_unit": e.score_unit} for e in all_engines()]


@router.post("/admin/sessions/cleanup")
def admin_cleanup_sessions(request: Request, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    count = expire_stale_sessions(db)
    audit(db, owner, "games.sessions.cleanup", "games", {"expired": count}, request)
    db.commit()
    return {"expired": count}


@router.get("/admin/statistics")
def admin_statistics(db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    games_count = db.scalar(select(func.count(Game.id))) or 0
    sessions_count = db.scalar(select(func.count(GameSession.id))) or 0
    total_seconds = db.scalar(select(func.coalesce(func.sum(GameSession.duration_seconds), 0))) or 0
    per_game = db.execute(
        select(Game.id, Game.name,
               func.count(GameSession.id),
               func.coalesce(func.sum(GameSession.duration_seconds), 0))
        .outerjoin(GameSession, GameSession.game_id == Game.id)
        .group_by(Game.id, Game.name)
        .order_by(Game.display_order, Game.id)
    ).all()
    return {"games": games_count, "sessions": sessions_count, "total_duration_seconds": total_seconds,
            "published": db.scalar(select(func.count(Game.id)).where(Game.publication_status == "published")) or 0,
            "active": db.scalar(select(func.count(Game.id)).where(Game.is_active.is_(True))) or 0,
            "per_game": [{"game_id": gid, "game_name": name, "sessions": count,
                          "duration_seconds": duration} for gid, name, count, duration in per_game]}


@router.get("/admin/users/{user_id}/activity")
def admin_user_activity(user_id: int, limit: int = Query(100, ge=1, le=500),
                        db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "کاربر یافت نشد")
    rows = db.execute(select(GameSession, Game).join(Game, Game.id == GameSession.game_id)
                      .where(GameSession.user_id == user_id)
                      .order_by(GameSession.started_at.desc()).limit(limit)).all()
    return [{"session_id": s.id, "game_id": g.id, "game_name": g.name, "status": s.status,
             "started_at": s.started_at.isoformat(), "finished_at": s.finished_at.isoformat() if s.finished_at else None,
             "duration_seconds": s.duration_seconds, "score": s.score, "result": s.result}
            for s, g in rows]


# ---------------------------------------------------------------------------
# تصاویر قابل‌پیکربندی بازی‌ها (مثل ۸ تصویر «حافظهٔ تصویری»)
# ---------------------------------------------------------------------------
def _asset_game(db: Session, game_id: int) -> tuple[Game, int]:
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    engine = get_engine(game.entry_point)
    if engine is None or not engine.asset_slots:
        raise HTTPException(409, "این بازی تصویر قابل‌پیکربندی ندارد")
    return game, engine.asset_slots


def _check_slot(slot: int, slots: int) -> None:
    if not 0 <= slot < slots:
        raise HTTPException(404, "جایگاه تصویر نامعتبر است")


def _asset_bytes(game: Game, slot: int, row: GameAsset | None) -> tuple[bytes, str] | None:
    from app.files.storage import get_storage
    if row is not None:
        try:
            data = get_storage().get(row.file_key)
        except FileNotFoundError:
            data = None
        if data is not None:
            if row.sha256 and hashlib.sha256(data).hexdigest() != row.sha256:
                raise HTTPException(500, "صحت تصویر ذخیره‌شده تأیید نشد")
            return data, row.content_type
    return game_assets.default_bytes(game.entry_point, slot)


def _asset_row(db: Session, game_id: int, slot: int) -> GameAsset | None:
    return db.scalar(select(GameAsset).where(GameAsset.game_id == game_id, GameAsset.slot == slot))


def _asset_info(game: Game, slot: int, row: GameAsset | None) -> dict:
    default = game_assets.default_path(game.entry_point, slot)
    version = int(row.updated_at.timestamp()) if row else 0
    return {"slot": slot, "source": "custom" if row else ("default" if default else "missing"),
            "label": row.label if row else "", "content_type": row.content_type if row else None,
            "size": row.size if row else (default.stat().st_size if default else 0),
            "width": row.width if row else None, "height": row.height if row else None,
            "preview_url": f"{API_PREFIX}/admin/games/{game.id}/assets/{slot}/preview?v={version}"}


API_PREFIX = "/api/m/games"


@router.get("/admin/games/{game_id}/assets")
def admin_list_assets(game_id: int, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    game, slots = _asset_game(db, game_id)
    rows = {r.slot: r for r in db.scalars(select(GameAsset).where(GameAsset.game_id == game.id)).all()}
    return {"slots": slots, "max_bytes": game_assets.MAX_IMAGE_BYTES,
            "assets": [_asset_info(game, i, rows.get(i)) for i in range(slots)]}


@router.get("/admin/games/{game_id}/assets/{slot}/preview")
def admin_asset_preview(game_id: int, slot: int, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    game, slots = _asset_game(db, game_id)
    _check_slot(slot, slots)
    found = _asset_bytes(game, slot, _asset_row(db, game.id, slot))
    if not found:
        raise HTTPException(404, "تصویری برای این جایگاه ثبت نشده است")
    return Response(found[0], media_type=found[1], headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.put("/admin/games/{game_id}/assets/{slot}")
async def admin_put_asset(game_id: int, slot: int, request: Request, file: UploadFile = File(...),
                          label: str = Form("", max_length=120), db: Session = Depends(get_db),
                          owner: User = Depends(require_owner)):
    from app.files.storage import get_storage
    _limit(owner, "asset-upload", 40)
    game, slots = _asset_game(db, game_id)
    _check_slot(slot, slots)
    data = await file.read(game_assets.MAX_IMAGE_BYTES + 1)
    try:
        info = game_assets.inspect_image(data)
    except game_assets.ImageError as exc:
        raise HTTPException(exc.status, exc.message)
    key = f"games/{game.id}/{slot}-{secrets.token_urlsafe(18)}.{info['ext']}"
    storage = get_storage()
    storage.put(key, data)
    row = _asset_row(db, game.id, slot)
    old_key = row.file_key if row else None
    try:
        if row is None:
            row = GameAsset(game_id=game.id, slot=slot, file_key=key, content_type=info["content_type"],
                            size=info["size"], width=info["width"], height=info["height"], sha256=info["sha256"])
            db.add(row)
        else:
            row.file_key = key; row.content_type = info["content_type"]; row.size = info["size"]
            row.width = info["width"]; row.height = info["height"]; row.sha256 = info["sha256"]
        row.label = label.strip()
        row.updated_at = utcnow()
        audit(db, owner, "games.asset.put", game.slug, {"slot": slot, "size": info["size"], "type": info["content_type"]}, request)
        db.commit()
    except Exception:
        db.rollback()
        try: storage.delete(key)
        except Exception: pass
        raise
    if old_key and old_key != key:
        try: storage.delete(old_key)
        except Exception: pass  # فایل یتیم بی‌خطر است؛ ردیف دیتابیس مرجع واحد است
    db.refresh(row)
    return _asset_info(game, slot, row)


@router.delete("/admin/games/{game_id}/assets/{slot}")
def admin_delete_asset(game_id: int, slot: int, request: Request, db: Session = Depends(get_db),
                       owner: User = Depends(require_owner)):
    from app.files.storage import get_storage
    game, slots = _asset_game(db, game_id)
    _check_slot(slot, slots)
    row = _asset_row(db, game.id, slot)
    if not row:
        raise HTTPException(404, "برای این جایگاه تصویر سفارشی ثبت نشده است")
    key = row.file_key
    db.delete(row)
    audit(db, owner, "games.asset.delete", game.slug, {"slot": slot}, request)
    db.commit()
    try: get_storage().delete(key)
    except Exception: pass
    return _asset_info(game, slot, None)


# iframe بازی sandboxed و بدون کوکی است؛ مجوز دسترسی = توکن HMAC وابسته به Session فعال همان کاربر.
@router.get("/runtime-asset/{session_id}/{slot}")
def runtime_asset(session_id: int, slot: int, t: str = Query("", max_length=64), db: Session = Depends(get_db)):
    if not game_assets.verify(session_id, slot, t):
        raise HTTPException(404, "تصویر یافت نشد")
    session = db.get(GameSession, session_id)
    if not session or session.status not in ("started", "paused"):
        raise HTTPException(404, "تصویر یافت نشد")
    game = db.get(Game, session.game_id)
    engine = get_engine(game.entry_point) if game else None
    if engine is None or not 0 <= slot < engine.asset_slots:
        raise HTTPException(404, "تصویر یافت نشد")
    found = _asset_bytes(game, slot, _asset_row(db, game.id, slot))
    if not found:
        raise HTTPException(404, "تصویر یافت نشد")
    return Response(found[0], media_type=found[1], headers={
        "Cache-Control": "private, max-age=600", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer"})


# ---------------------------------------------------------------------------
# پیکربندی قابل‌ویرایش بازی‌ها (مثل امتیاز/وزن هر هدف و پارامترهای سختی «مول‌زنی»)
# ---------------------------------------------------------------------------
def _config_game(db: Session, game_id: int):
    game = db.get(Game, game_id)
    if not game:
        raise HTTPException(404, "بازی یافت نشد")
    engine = get_engine(game.entry_point)
    if engine is None or engine.normalize_config is None:
        raise HTTPException(409, "این بازی پیکربندی قابل‌ویرایش ندارد")
    return game, engine


@router.get("/admin/games/{game_id}/config")
def admin_get_config(game_id: int, db: Session = Depends(get_db), owner: User = Depends(require_owner)):
    game, engine = _config_game(db, game_id)
    from .engines import whack_a_mole as wam
    return {"kind": engine.key, "config": game_config.load(db, game.id, engine.key),
            "limits": {k: list(v) if isinstance(v, tuple) else v for k, v in wam.LIMITS.items()},
            "duration_ms": wam.DURATION_MS, "slots": engine.asset_slots}


@router.put("/admin/games/{game_id}/config")
def admin_put_config(game_id: int, body: dict, request: Request, db: Session = Depends(get_db),
                     owner: User = Depends(require_owner)):
    _limit(owner, "config-put", 40)
    game, engine = _config_game(db, game_id)
    if len(str(body)) > 20000:
        raise HTTPException(413, "پیکربندی بیش‌ازحد بزرگ است")
    try:
        cfg = engine.normalize_config(body.get("config"))
        if engine.check_config:
            engine.check_config(db, game.id, cfg)
    except EngineError as exc:
        raise HTTPException(exc.status, exc.message)
    game_config.save(db, game.id, cfg)
    audit(db, owner, "games.config.put", game.slug,
          {"active": [t["slot"] for t in cfg["targets"] if t["active"]], "difficulty": cfg["difficulty"]}, request)
    db.commit()
    return {"kind": engine.key, "config": cfg}
