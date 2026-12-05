from fastapi import Request
from sqlalchemy.orm import Session
from .models import ActivityLog, AuditLog, SecurityEvent, Setting


def ip_of(request: Request | None) -> str:
    if request is None:
        return ""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def audit(db: Session, actor, action: str, target: str = "", meta: dict | None = None, request: Request | None = None):
    db.add(AuditLog(actor_id=getattr(actor, "id", None), action=action, target=target, meta=meta or {}, ip=ip_of(request)))


def activity(db: Session, user, action: str, meta: dict | None = None):
    db.add(ActivityLog(user_id=user.id, action=action, meta=meta or {}))


def security_event(db: Session, kind: str, email: str = "", request: Request | None = None):
    db.add(SecurityEvent(kind=kind, email=email[:255], ip=ip_of(request)))


def get_setting(db: Session, key: str, default):
    row = db.get(Setting, key)
    return row.value.get("v", default) if row else default
