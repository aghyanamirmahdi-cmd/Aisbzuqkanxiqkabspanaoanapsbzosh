import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, select, text
from starlette.middleware.sessions import SessionMiddleware

from app import models_registry  # noqa: F401
from app.admin.router import router as admin_router
from app.admin.user_management import router as user_management_router
from app.auth.router import router as auth_router
from app.backup import service as backup_service
from app.backup.router import router as backup_router
from app.botlink import service as botlink_service
from app.botlink.router import admin_router as botlink_admin_router, router as botlink_router
from app.core import db as dbm
from app.core.config import get_settings
from app.core.deps import csrf_protect
from app.core.models import ErrorLog
from app.core.security import hash_password
from app.files.router import router as files_router
from app.modules.impl import anki, mindtrack
from app.modules.impl.smart_screen.router import router as smart_screen_router
from app.modules.impl.study_space.router import router as study_space_router
from app.modules.impl.question_bank.router import router as question_bank_router
from app.modules.impl.marketplace.router import router as marketplace_router
from app.modules.impl.games.router import router as games_router
from app.modules.impl.games.service import seed_game_catalog
from app.modules.registry import seed_builtin
from app.modules.router import admin_router as modules_admin_router, router as modules_router
from app.notifications.router import router as notif_router
from app.subscriptions.router import router as subs_router
from app.users.models import OWNER, User
from app.users.router import router as users_router

log = logging.getLogger("platform")
STATIC = Path(__file__).parent / "static"


def run_migrations(url: str) -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(Path(__file__).parent.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).parent.parent / "migrations"))
    command.upgrade(cfg, "head")


def bootstrap(s) -> None:
    db = dbm.SessionLocal()
    try:
        seed_builtin(db)
        seed_game_catalog(db)
        if s.owner_email and s.owner_password and not db.scalar(select(User.id).where(User.role == OWNER)):
            if len(s.owner_password) < 12:
                raise RuntimeError("OWNER_PASSWORD must be >= 12 chars")
            db.add(User(email=s.owner_email, name="مالک پلتفرم", role=OWNER,
                        password_hash=hash_password(s.owner_password)))
            db.commit()
            log.warning("Owner account created for %s", s.owner_email)
        elif not db.scalar(select(User.id).where(User.role == OWNER)):
            log.warning("No owner exists. Set OWNER_EMAIL and OWNER_PASSWORD once.")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if dbm.get_engine() is None:
        dbm.init_engine(s.database_url)
    if s.database_url.startswith("sqlite"):
        dbm.Base.metadata.create_all(dbm.get_engine())
        # create_all جدول‌های جدید را می‌سازد اما ستون‌های جدول users موجود را ارتقا نمی‌دهد.
        # این سه ستون را برای نصب‌های SQLite قبلی به‌شکل افزایشی اضافه می‌کنیم.
        with dbm.get_engine().begin() as conn:
            columns = {c["name"] for c in inspect(conn).get_columns("users")}
            additions = {
                "must_change_password": "BOOLEAN NOT NULL DEFAULT 0",
                "password_changed_at": "DATETIME NULL",
                "module_access_managed": "BOOLEAN NOT NULL DEFAULT 0",
            }
            for name, ddl in additions.items():
                if name not in columns:
                    conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
            file_columns = {c["name"] for c in inspect(conn).get_columns("files")}
            file_additions = {
                "storage_backend": "VARCHAR(20)",
                "telegram_file_id": "VARCHAR(512)",
                "telegram_file_unique_id": "VARCHAR(256)",
                "telegram_chat_id": "VARCHAR(128)",
                "telegram_message_id": "BIGINT",
                "telegram_file_size": "BIGINT",
                "sha256": "VARCHAR(64)",
            }
            for name, ddl in file_additions.items():
                if name not in file_columns:
                    conn.exec_driver_sql(f"ALTER TABLE files ADD COLUMN {name} {ddl}")
            legacy_backend = os.environ.get("LEGACY_STORAGE_BACKEND", s.storage_backend).strip().lower()
            pending_files = conn.exec_driver_sql("SELECT COUNT(*) FROM files WHERE storage_backend IS NULL").scalar() or 0
            if s.storage_backend == "telegram" and pending_files and "LEGACY_STORAGE_BACKEND" not in os.environ:
                raise RuntimeError("Set LEGACY_STORAGE_BACKEND to the previous backend before switching STORAGE_BACKEND to telegram")
            if legacy_backend not in ("local", "db", "s3"):
                raise RuntimeError("LEGACY_STORAGE_BACKEND must be local, db, or s3")
            conn.exec_driver_sql("UPDATE files SET storage_backend = ? WHERE storage_backend IS NULL", (legacy_backend,))
            # ستون‌های جدید فروشگاه برای نصب‌های SQLite قبلی (create_all ستون جدید به جدول موجود اضافه نمی‌کند).
            mp_additions = {
                "mp_vendor_profiles": {"auto_publish": "BOOLEAN NOT NULL DEFAULT 0"},
                "mp_products": {"delivery_info": "TEXT NOT NULL DEFAULT ''"},
                "mp_checkouts": {"expires_at": "DATETIME NULL", "paid_at": "DATETIME NULL"},
                "mp_vendor_orders": {"customer_note": "VARCHAR(500) NOT NULL DEFAULT ''", "paid_at": "DATETIME NULL"},
                "mp_order_items": {"store_id": "INTEGER NULL", "store_name": "VARCHAR(160) NOT NULL DEFAULT ''",
                                   "product_type": "VARCHAR(16) NOT NULL DEFAULT 'physical'",
                                   "delivery_info": "TEXT NOT NULL DEFAULT ''"},
                "mp_payments": {"provider_txn_ref": "VARCHAR(160) NOT NULL DEFAULT ''"},
            }
            for table, cols in mp_additions.items():
                existing_cols = {c["name"] for c in inspect(conn).get_columns(table)}
                for name, ddl in cols.items():
                    if name not in existing_cols:
                        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    elif s.run_migrations:
        run_migrations(s.database_url)
    # بک‌آپ تلگرام: اگر این دیتابیس تازه/بدون سابقهٔ بک‌آپ است، پیام پین‌شدهٔ گروه پیش از seed و ساخت مالک ادغام می‌شود
    backup_service.startup_restore()
    bootstrap(s)
    # worker سبک جاسازی‌شده (اختیاری، پیش‌فرض خاموش): فقط import و lexical_only؛ هرگز مدل بارگذاری نمی‌کند
    from app.modules.impl.smart_screen.config import load_config as ss_cfg
    emb = None
    if ss_cfg().worker_enabled:
        from app.modules.impl.smart_screen.worker import start_embedded
        emb = start_embedded()
    link = botlink_service.start_background()
    backup = backup_service.start_background()  # هر BACKUP_INTERVAL_SECONDS (پیش‌فرض ۶۰) یک زیپ کامل → گروه تلگرام + پین

    async def games_sweeper():
        # هر ۳۰ دقیقه Sessionهای رهاشدهٔ بازی‌ها بسته می‌شوند (علاوه بر پاک‌سازی هنگام شروع Session)
        from app.modules.impl.games.service import sweep_stale_sessions
        await asyncio.sleep(60)
        while True:
            try:
                n = await asyncio.to_thread(sweep_stale_sessions)
                if n:
                    log.info("games: %s stale sessions expired", n)
            except Exception:  # noqa: BLE001
                log.exception("games sweeper error")
            await asyncio.sleep(1800)

    sweeper = asyncio.create_task(games_sweeper())
    yield
    sweeper.cancel()
    if emb:
        emb[1].set()
    if link:
        link[1].set()
    if backup:
        backup[1].set()
        backup_service.final_backup(timeout=20)  # آخرین بک‌آپ هنگام Deploy/Restart (بیشینه‌تلاش)


def create_app() -> FastAPI:
    s = get_settings()
    s.validate()
    app = FastAPI(title="Platform", lifespan=lifespan, dependencies=[Depends(csrf_protect)],
                  docs_url=None if s.is_prod else "/docs", redoc_url=None, openapi_url=None if s.is_prod else "/openapi.json")
    app.add_middleware(SessionMiddleware, secret_key=s.secret_key, https_only=s.is_prod, same_site="lax",
                       max_age=14 * 24 * 3600, session_cookie="sid")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        r = await call_next(request)
        # setdefault: endpointهایی مثل بارگذاری HTML ایزوله‌ی StudySpace CSP/X-Frame-Options مخصوص خود را دارند
        for k, v in {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                     "Referrer-Policy": "same-origin"}.items():
            r.headers.setdefault(k, v)
        if not request.url.path.startswith("/docs"):
            r.headers.setdefault("Content-Security-Policy",
                                 "default-src 'self'; img-src 'self' https: data:; frame-ancestors 'none'")
        return r

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled")
        try:
            db = dbm.SessionLocal()
            db.add(ErrorLog(path=request.url.path[:255], message=f"{type(exc).__name__}: {exc}"[:2000]))
            db.commit(); db.close()
        except Exception:
            pass
        return JSONResponse({"detail": "خطای داخلی سرور"}, status_code=500)

    @app.get("/health", include_in_schema=False)
    def health():
        with dbm.get_engine().connect() as c:
            c.execute(text("select 1"))
        return {"status": "ok"}

    for r in (auth_router, users_router, modules_router, modules_admin_router, subs_router, files_router,
              notif_router, admin_router, user_management_router, mindtrack.router, anki.router, smart_screen_router, study_space_router, question_bank_router,
              botlink_router, botlink_admin_router, marketplace_router, games_router, backup_router):
        app.include_router(r)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return JSONResponse({
            "name": "پلتفرم من", "short_name": "پلتفرم", "lang": "fa", "dir": "rtl", "id": "/", "start_url": "/",
            "scope": "/", "display": "standalone", "orientation": "portrait-primary",
            "background_color": "#f3f5f4", "theme_color": "#0b6e6a",
            "icons": [
                {"src": "/static/pwa/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/static/pwa/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/static/pwa/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
            "shortcuts": [{"name": "فایل‌ها", "url": "/#files", "icons": [{"src": "/static/pwa/icon-192.png", "sizes": "192x192"}]}],
        }, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        # باید از ریشه سرو شود تا scope کل سایت باشد؛ no-cache تا به‌روزرسانی فوری دیده شود
        return FileResponse(STATIC / "pwa" / "sw.js", media_type="application/javascript",
                            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/m/marketplace", include_in_schema=False)
    def marketplace_page():
        return RedirectResponse(url="/#m:marketplace", status_code=307)

    @app.get("/m/games", include_in_schema=False)
    def games_page():
        return RedirectResponse(url="/#m:games", status_code=307)

    @app.get("/study-space", include_in_schema=False)
    @app.get("/study-space/{path:path}", include_in_schema=False)
    def study_space_page(path: str = ""):
        # آدرس‌های رسمی ماژول؛ همان اپ تک‌صفحه‌ای را سرو می‌کنند و app.js مسیر را به روتر داخلی نگاشت می‌کند.
        # احراز هویت و مجوز واقعی فقط در API ها (require_module) اعمال می‌شود.
        return FileResponse(STATIC / "index.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page(request: Request):
        # صفحه فقط برای مالک سرو می‌شود؛ امنیت واقعی در API است
        db = dbm.SessionLocal()
        try:
            u = db.get(User, request.session.get("uid") or 0)
            if not u or u.role != OWNER or not u.is_active:
                return JSONResponse({"detail": "یافت نشد"}, status_code=404)
        finally:
            db.close()
        return FileResponse(STATIC / "admin.html")

    return app


_app = None


def __getattr__(name):  # uvicorn app.main:app → ساخت lazy تا import در تست‌ها بدون env هم ممکن باشد
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
