from datetime import timedelta
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import require_owner, require_staff
from app.core.models import ActivityLog, AuditLog, ErrorLog, SecurityEvent, Setting
from app.files.models import FileRecord
from app.files.storage import get_storage
from app.modules.models import Entitlement, Module
from app.subscriptions import service
from app.subscriptions.models import Coupon, Payment, Plan, PlanModule, Subscription
from app.subscriptions.router import plan_dict
from app.users.models import ADMIN, OWNER, USER, Note, User

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/stats")
def stats(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    c = lambda col: db.scalar(select(func.count(col)))
    now = utcnow()
    return dict(
        users=c(User.id), active_users=db.scalar(select(func.count(User.id)).where(User.is_active.is_(True))),
        new_users_7d=db.scalar(select(func.count(User.id)).where(User.created_at > now - timedelta(days=7))),
        modules=c(Module.id), active_modules=db.scalar(select(func.count(Module.id)).where(Module.is_active.is_(True))),
        files=c(FileRecord.id), storage_bytes=int(db.scalar(select(func.coalesce(func.sum(FileRecord.size), 0)))),
        active_subscriptions=db.scalar(select(func.count(Subscription.id)).where(
            Subscription.status == "active", Subscription.expires_at > now)),
        activity_24h=db.scalar(select(func.count(ActivityLog.id)).where(ActivityLog.created_at > now - timedelta(days=1))),
        errors_24h=db.scalar(select(func.count(ErrorLog.id)).where(ErrorLog.created_at > now - timedelta(days=1))))


def _u(u: User):
    return dict(id=u.id, email=u.email, name=u.name, role=u.role, is_active=u.is_active,
                created_at=u.created_at.isoformat(), last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
                must_change_password=u.must_change_password, module_access_managed=u.module_access_managed)


@router.get("/users")
def users(q: str = "", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
          status: str = Query("all", pattern="^(all|active|blocked)$"),
          role: str = Query("all", pattern="^(all|user|admin)$"),
          has_grants: bool | None = None,
          sort: str = Query("created_at", pattern="^(created_at|last_login_at|name|email)$"),
          direction: str = Query("desc", pattern="^(asc|desc)$"),
          owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    st = select(User).where(User.role != OWNER)
    if q:
        like = f"%{q.strip().lower()}%"
        clauses = [func.lower(User.email).like(like), func.lower(User.name).like(like)]
        if q.strip().isdigit():
            clauses.append(User.id == int(q.strip()))
        st = st.where(or_(*clauses))
    if status == "active": st = st.where(User.is_active.is_(True))
    elif status == "blocked": st = st.where(User.is_active.is_(False))
    if role != "all": st = st.where(User.role == role)
    if has_grants is not None:
        grant_users = select(Entitlement.user_id).where(Entitlement.source == "grant").distinct()
        st = st.where(User.id.in_(grant_users) if has_grants else User.id.not_in(grant_users))
    total = db.scalar(select(func.count()).select_from(st.subquery())) or 0
    sort_col = {"created_at": User.created_at, "last_login_at": User.last_login_at,
                "name": User.name, "email": User.email}[sort]
    st = st.order_by(sort_col.asc().nullslast() if direction == "asc" else sort_col.desc().nullslast())
    rows = db.scalars(st.offset((page - 1) * page_size).limit(page_size)).all()
    ids = [u.id for u in rows]
    grant_rows = db.execute(select(Entitlement.user_id, Entitlement.expires_at).where(
        Entitlement.user_id.in_(ids), Entitlement.source == "grant")).all() if ids else []
    now = utcnow(); counts = {}
    for uid, expires in grant_rows:
        counts.setdefault(uid, [0, 0])
        if expires is None or expires > now: counts[uid][0] += 1
        else: counts[uid][1] += 1
    from app.modules.access import check_access
    from app.modules.registry import IMPLEMENTATIONS
    active_modules = db.scalars(select(Module).where(Module.is_active.is_(True), Module.key.in_(list(IMPLEMENTATIONS)))).all()
    items = []
    for u in rows:
        effective_count = sum(1 for module in active_modules if check_access(db, u, module)[0])
        d = _u(u); d["active_module_count"] = effective_count
        d["expired_grant_count"] = counts.get(u.id, [0, 0])[1]
        items.append(d)
    return dict(items=items, total=total, page=page, page_size=page_size,
                total_pages=(total + page_size - 1) // page_size,
                summary=dict(total=db.scalar(select(func.count(User.id)).where(User.role != OWNER)) or 0,
                             active=db.scalar(select(func.count(User.id)).where(User.role != OWNER, User.is_active.is_(True))) or 0,
                             blocked=db.scalar(select(func.count(User.id)).where(User.role != OWNER, User.is_active.is_(False))) or 0))


class UserPatch(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(None, pattern=r"^(admin|user)$")
    name: str | None = Field(None, min_length=1, max_length=120)
    email: EmailStr | None = None


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserPatch, request: Request, staff: User = Depends(require_staff),
                db: Session = Depends(get_db)):
    t = db.get(User, uid)
    if not t:
        raise HTTPException(404, "کاربر یافت نشد")
    if t.role == OWNER:
        raise HTTPException(403, "حساب مالک قابل ویرایش نیست")
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if staff.role != OWNER and (t.role != USER or set(data) - {"is_active"}):
        raise HTTPException(403, "مدیر فقط می‌تواند کاربران عادی را مسدود/آزاد کند")
    if "email" in data and data["email"] is not None:
        normalized_email = str(data["email"]).strip().lower()
        duplicate = db.scalar(select(User.id).where(User.email == normalized_email, User.id != uid))
        if duplicate:
            raise HTTPException(409, "این ایمیل قبلاً برای حساب دیگری ثبت شده است")
        data["email"] = normalized_email
    for k, v in data.items():
        setattr(t, k, v)
    if set(data) & {"is_active", "role", "email"}:
        t.session_version += 1  # باطل‌سازی نشست‌های فعلی
    audit(db, staff, "user.update", str(uid), data, request)
    db.commit()
    return _u(t)


@router.get("/users/{uid}/overview")
def overview(uid: int, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    """نمای مدیریتی: فقط شمارنده‌ها و وضعیت‌ها، نه محتوای یادداشت‌ها و فایل‌ها."""
    from app.modules.router import module_dict
    t = db.get(User, uid)
    if not t:
        raise HTTPException(404, "کاربر یافت نشد")
    cnt = lambda m: db.scalar(select(func.count(m.id)).where(m.user_id == uid))
    ents = db.execute(select(Entitlement, Module).join(Module, Module.id == Entitlement.module_id)
                      .where(Entitlement.user_id == uid)).all()
    subs = db.execute(select(Subscription, Plan).join(Plan, Plan.id == Subscription.plan_id)
                      .where(Subscription.user_id == uid)).all()
    return dict(user=_u(t), notes_count=cnt(Note), files_count=cnt(FileRecord),
                files_bytes=int(db.scalar(select(func.coalesce(func.sum(FileRecord.size), 0)).where(FileRecord.user_id == uid))),
                entitlements=[dict(id=e.id, module=m.key, source=e.source,
                                   expires_at=e.expires_at.isoformat() if e.expires_at else None) for e, m in ents],
                subscriptions=[dict(plan=p.key, status=s.status, expires_at=s.expires_at.isoformat()) for s, p in subs],
                recent_activity=[dict(action=a.action, created_at=a.created_at.isoformat()) for a in db.scalars(
                    select(ActivityLog).where(ActivityLog.user_id == uid).order_by(ActivityLog.id.desc()).limit(20))])


class GrantIn(BaseModel):
    module_key: str
    days: int | None = Field(None, ge=1, le=3650)


@router.post("/users/{uid}/grants", status_code=201)
def grant(uid: int, body: GrantIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    from app.modules.registry import IMPLEMENTATIONS
    m = db.scalar(select(Module).where(Module.key == body.module_key))
    target = db.get(User, uid)
    if not m or not target or target.role == OWNER:
        raise HTTPException(404, "کاربر یا ماژول یافت نشد")
    if m.key not in IMPLEMENTATIONS or not m.is_active:
        raise HTTPException(400, "ماژول پیاده‌سازی نشده یا غیرفعال است")
    target.module_access_managed = True
    e = db.scalar(select(Entitlement).where(Entitlement.user_id == uid, Entitlement.module_id == m.id,
                                            Entitlement.source == "grant"))
    exp = utcnow() + timedelta(days=body.days) if body.days else None
    if e:
        e.expires_at, e.granted_by = exp, owner.id
    else:
        db.add(Entitlement(user_id=uid, module_id=m.id, source="grant", expires_at=exp, granted_by=owner.id))
    if m.key == "question_bank":
        from app.admin.user_management import _sync_question_bank_access
        _sync_question_bank_access(db, uid, m.id, True, owner.id)
    audit(db, owner, "grant.create", f"{uid}:{m.key}", {"days": body.days}, request)
    db.commit()
    return dict(ok=True)


@router.delete("/users/{uid}/grants/{eid}", status_code=204)
def revoke(uid: int, eid: int, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    e = db.scalar(select(Entitlement).where(Entitlement.id == eid, Entitlement.user_id == uid, Entitlement.source == "grant"))
    if not e:
        raise HTTPException(404, "مجوز اختصاصی یافت نشد")
    module_id = e.module_id
    module = db.get(Module, module_id)
    db.delete(e)
    db.flush()
    if module and module.key == "question_bank":
        from app.admin.user_management import _sync_question_bank_access
        _sync_question_bank_access(db, uid, module.id, False, owner.id)
    audit(db, owner, "grant.revoke", f"{uid}:{eid}", request=request)
    db.commit()


class SubGrantIn(BaseModel):
    plan_key: str
    days: int | None = Field(None, ge=1, le=3650)


@router.post("/users/{uid}/subscription", status_code=201)
def give_subscription(uid: int, body: SubGrantIn, request: Request, owner: User = Depends(require_owner),
                      db: Session = Depends(get_db)):
    p = db.scalar(select(Plan).where(Plan.key == body.plan_key))
    if not p or not db.get(User, uid):
        raise HTTPException(404, "کاربر یا پلن یافت نشد")
    s = service.grant_subscription(db, uid, p, body.days)
    audit(db, owner, "subscription.grant", f"{uid}:{p.key}", {"days": body.days}, request)
    db.commit()
    return dict(expires_at=s.expires_at.isoformat())


class PlanIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,40}$")
    name: str = Field(min_length=1, max_length=120)
    interval: str = Field(pattern=r"^(month|year)$")
    price: int = Field(ge=0)
    currency: str = Field("IRR", max_length=8)
    is_active: bool = True
    module_keys: list[str] = []


@router.get("/plans")
def plans(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [plan_dict(db, p) for p in db.scalars(select(Plan).order_by(Plan.id))]


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    if db.scalar(select(Plan.id).where(Plan.key == body.key)):
        raise HTTPException(409, "این کلید قبلاً ثبت شده است")
    mods = db.scalars(select(Module).where(Module.key.in_(body.module_keys))).all()
    if len(mods) != len(set(body.module_keys)):
        raise HTTPException(400, "ماژول نامعتبر در لیست پلن")
    p = Plan(**body.model_dump(exclude={"module_keys"}))
    db.add(p); db.flush()
    db.add_all(PlanModule(plan_id=p.id, module_id=m.id) for m in mods)
    audit(db, owner, "plan.create", p.key, request=request)
    db.commit()
    return plan_dict(db, p)


class PlanPatch(BaseModel):
    name: str | None = Field(None, max_length=120)
    price: int | None = Field(None, ge=0)
    is_active: bool | None = None


@router.patch("/plans/{pid}")
def patch_plan(pid: int, body: PlanPatch, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    p = db.get(Plan, pid)
    if not p:
        raise HTTPException(404, "پلن یافت نشد")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    audit(db, owner, "plan.update", p.key, request=request)
    db.commit()
    return plan_dict(db, p)


class CouponIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{3,40}$")
    percent: int = Field(ge=1, le=100)
    max_uses: int | None = Field(None, ge=1)
    days_valid: int | None = Field(None, ge=1, le=3650)


@router.post("/coupons", status_code=201)
def create_coupon(body: CouponIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    code = body.code.upper()
    if db.scalar(select(Coupon.id).where(Coupon.code == code)):
        raise HTTPException(409, "کد تکراری است")
    db.add(Coupon(code=code, percent=body.percent, max_uses=body.max_uses,
                  expires_at=utcnow() + timedelta(days=body.days_valid) if body.days_valid else None))
    audit(db, owner, "coupon.create", code, request=request)
    db.commit()
    return dict(code=code)


@router.get("/coupons")
def coupons(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(code=c.code, percent=c.percent, used=c.used, max_uses=c.max_uses, is_active=c.is_active)
            for c in db.scalars(select(Coupon).order_by(Coupon.id.desc()))]


@router.get("/payments")
def payments(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(id=p.id, user_id=p.user_id, kind=p.kind, amount=p.amount, status=p.status,
                 provider=p.provider, created_at=p.created_at.isoformat())
            for p in db.scalars(select(Payment).order_by(Payment.id.desc()).limit(200))]


@router.get("/files")
def all_files(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    """فقط فراداده؛ محتوای فایل‌های خصوصی از طریق پنل در دسترس نیست."""
    return [dict(id=f.id, user_id=f.user_id, name=f.name, size=f.size, category=f.category,
                 created_at=f.created_at.isoformat()) for f in db.scalars(select(FileRecord).order_by(FileRecord.id.desc()).limit(200))]


@router.delete("/files/{fid}", status_code=204)
def remove_file(fid: int, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    f = db.get(FileRecord, fid)
    if not f:
        raise HTTPException(404, "فایل یافت نشد")
    backend = f.storage_backend
    if backend == "telegram":
        from app.files.telegram import TelegramStorage
        try: TelegramStorage().delete(f.telegram_message_id)
        except Exception: pass
    else:
        get_storage(backend).delete(f.storage_key)
    audit(db, owner, "file.admin_delete", f"{f.user_id}:{f.id}", request=request)
    db.delete(f); db.commit()


def _logs(db, model, n=200):
    return db.scalars(select(model).order_by(model.id.desc()).limit(n)).all()


@router.get("/logs/audit")
def audit_logs(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(actor_id=a.actor_id, action=a.action, target=a.target, meta=a.meta, ip=a.ip,
                 created_at=a.created_at.isoformat()) for a in _logs(db, AuditLog)]


@router.get("/logs/activity")
def activity_logs(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(user_id=a.user_id, action=a.action, created_at=a.created_at.isoformat()) for a in _logs(db, ActivityLog)]


@router.get("/logs/errors")
def error_logs(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(path=e.path, message=e.message, created_at=e.created_at.isoformat()) for e in _logs(db, ErrorLog)]


@router.get("/logs/security")
def security_logs(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return [dict(kind=e.kind, email=e.email, ip=e.ip, created_at=e.created_at.isoformat()) for e in _logs(db, SecurityEvent)]


ALLOWED_SETTINGS = {"registration_open": bool, "platform_name": str, "trial_days": int}


@router.get("/settings")
def get_settings_(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    return {r.key: r.value.get("v") for r in db.scalars(select(Setting))}


class SettingIn(BaseModel):
    value: Any


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, request: Request, owner: User = Depends(require_owner),
                db: Session = Depends(get_db)):
    t = ALLOWED_SETTINGS.get(key)
    if not t or not isinstance(body.value, t):
        raise HTTPException(400, "کلید یا نوع مقدار نامعتبر است")
    row = db.get(Setting, key) or Setting(key=key)
    row.value = {"v": body.value}
    db.add(row)
    audit(db, owner, "setting.update", key, {"value": body.value}, request)
    db.commit()
    return {key: body.value}


@router.get("/storage/telegram/status")
def telegram_storage_status(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    from app.core.config import get_settings as settings_loader
    s = settings_loader()
    runtime = db.get(Setting, "telegram_storage_enabled")
    runtime_enabled = bool(runtime.value.get("v", True)) if runtime else True
    return {"enabled": bool(s.telegram_storage_enabled and runtime_enabled),
            "environment_enabled": bool(s.telegram_storage_enabled), "backend_selected": bool(s.telegram_storage_enabled and runtime_enabled),
            "token_configured": bool(s.telegram_bot_token), "chat_configured": bool(s.telegram_storage_chat_id),
            "api_base_url": s.telegram_api_base_url}


class TelegramEnabledIn(BaseModel):
    enabled: bool


@router.put("/storage/telegram/enabled")
def set_telegram_storage_enabled(body: TelegramEnabledIn, request: Request,
                                owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    from app.core.config import get_settings as settings_loader
    if body.enabled and not settings_loader().telegram_storage_enabled:
        raise HTTPException(400, "برای فعال‌سازی، ابتدا TELEGRAM_STORAGE_ENABLED=true را در محیط سرور تنظیم کنید")
    row = db.get(Setting, "telegram_storage_enabled") or Setting(key="telegram_storage_enabled")
    row.value = {"v": body.enabled}
    db.add(row)
    audit(db, owner, "setting.update", "telegram_storage_enabled", {"enabled": body.enabled}, request)
    db.commit()
    return {"enabled": body.enabled}


@router.post("/storage/telegram/test")
def telegram_storage_test(owner: User = Depends(require_owner)):
    from app.files.telegram import TelegramStorage, TelegramStorageError
    try:
        service = TelegramStorage()
        me = service.get_me()
        chat = service.test_chat()
        return {"ok": True, "bot": me.get("username") or me.get("first_name"),
                "chat_title": chat.get("title") or chat.get("username") or str(chat.get("id"))}
    except TelegramStorageError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/storage/telegram/test-upload")
def telegram_storage_test_upload(owner: User = Depends(require_owner)):
    from app.files.telegram import TelegramStorage, TelegramStorageError
    try:
        return {"ok": TelegramStorage().test_upload()}
    except TelegramStorageError as exc:
        raise HTTPException(502, str(exc)) from exc
