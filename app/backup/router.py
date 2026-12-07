from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.backup import service
from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import require_owner
from app.users.models import User

router = APIRouter(prefix="/api/admin/backup", tags=["backup"])


@router.get("/status")
def status(owner: User = Depends(require_owner)):
    return service.describe(service.load_config(), service.load_state())


@router.post("/run")
def run_now(request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    """بک‌آپ همین حالا (علاوه بر چرخهٔ خودکار)."""
    res = service.run_backup_once("manual")
    audit(db, owner, "backup.run", "telegram", {"ok": bool(res.get("ok")), "error": res.get("error") or res.get("skipped")}, request)
    db.commit()
    if res.get("skipped") == "not_configured":
        raise HTTPException(400, "بک‌آپ تلگرام پیکربندی نشده است")
    if res.get("skipped") == "busy":
        raise HTTPException(409, "یک بک‌آپ در حال اجراست")
    return res


@router.post("/restore")
def merge_from_pinned(request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    """پیام پین‌شدهٔ گروه را با داده‌های فعلی ادغام می‌کند (ردیف‌های موجود بازنویسی نمی‌شوند)."""
    try:
        res = service.restore_from_pin(force=True)
    except Exception as exc:  # noqa: BLE001
        audit(db, owner, "backup.restore", "telegram", {"ok": False, "error": getattr(exc, "code", type(exc).__name__)}, request)
        db.commit()
        raise HTTPException(502, f"ادغام ناموفق بود: {getattr(exc, 'code', type(exc).__name__)}")
    if res.get("status") == "not_configured":
        raise HTTPException(400, "بک‌آپ تلگرام پیکربندی نشده است")
    audit(db, owner, "backup.restore", "telegram", {"status": res.get("status"), "rows_inserted": res.get("rows_inserted", 0)}, request)
    db.commit()
    return {k: v for k, v in res.items() if k != "tables"} | {"tables": res.get("tables", {})}
