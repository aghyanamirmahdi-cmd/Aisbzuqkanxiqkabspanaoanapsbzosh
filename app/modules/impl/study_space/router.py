"""StudySpace API. S1: تنظیمات عمومی + وضعیت کاربر. (اتاق/دعوت/چت/کتابخانه در گام‌های بعد)
همه‌ی endpointها پشت require_module("study_space") هستند؛ نقش‌ها و مالکیت فقط از نشست/DB خوانده می‌شود."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import require_staff
from app.modules.access import require_module
from app.modules.models import Module
from app.users.models import User

from . import settings as S
from .models import SSUserLimit
from .admin import router as admin_router
from .cover import router as cover_router
from .health import router as health_router
from .retention import router as retention_router
from .rooms import router as rooms_router
from .chat import router as chat_router
from .library import router as library_router
from .live import router as live_router
from .peek import router as peek_router
from .stats import router as stats_router
from .timer_api import router as timer_router

router = APIRouter(prefix="/api/m/study-space", tags=["study_space"])
router.include_router(rooms_router)
router.include_router(cover_router)
router.include_router(admin_router)
router.include_router(health_router)
router.include_router(retention_router)
router.include_router(chat_router)
router.include_router(library_router)
router.include_router(live_router)
router.include_router(timer_router)
router.include_router(peek_router)
router.include_router(stats_router)


def _module(db: Session) -> Module:
    m = db.scalar(select(Module).where(Module.key == "study_space"))
    if not m:
        raise HTTPException(404, "ماژول یافت نشد")
    return m


@router.get("/me")
def me(user: User = Depends(require_module("study_space")), db: Session = Depends(get_db)):
    cfg = S.effective(_module(db).settings)
    lim = db.get(SSUserLimit, user.id)
    banned = bool(lim and lim.banned)
    return {
        "settings": {k: cfg[k] for k in ("public_rooms_enabled", "max_file_mb", "chat_enabled", "chat_max_len",
                                         "allow_html_upload", "default_max_members", "max_members_cap", "peek_enabled")},
        "can_create": bool(cfg["user_can_create_rooms"] and not banned and (lim is None or lim.can_create)),
        "can_upload": bool(not banned and (lim is None or lim.can_upload)),
        "banned": banned,
    }


@router.get("/admin/settings")
def admin_get(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return S.effective(_module(db).settings)


@router.patch("/admin/settings")
def admin_patch(body: dict, request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    try:
        patch = S.validate_patch(body)
    except ValueError as e:
        raise HTTPException(422, str(e))
    m = _module(db)
    cur = dict(m.settings or {})
    cur["study_space"] = {**cur.get("study_space", {}), **patch}
    m.settings = cur
    flag_modified(m, "settings")
    audit(db, user, "study_space.settings", "module:study_space", patch, request)
    db.commit()
    return S.effective(m.settings)
