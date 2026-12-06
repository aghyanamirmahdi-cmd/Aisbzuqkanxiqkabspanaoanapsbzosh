"""Owner-only account provisioning and per-user module access management."""
from datetime import timedelta
import secrets
import string

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db, utcnow
from app.core.deps import require_owner
from app.core.models import ActivityLog, AuditLog
from app.core.security import check_password_policy, hash_password
from app.modules.models import Entitlement, Module
from app.modules.registry import IMPLEMENTATIONS
from app.modules.access import check_access
from app.subscriptions.models import PlanModule, Subscription
from app.users.models import OWNER, USER, ModuleAccessTemplate, User

router = APIRouter(prefix="/api/admin", tags=["admin-user-management"], dependencies=[Depends(require_owner)])


def _user_or_404(db: Session, uid: int) -> User:
    target = db.get(User, uid)
    if not target:
        raise HTTPException(404, "کاربر یافت نشد")
    if target.role == OWNER:
        raise HTTPException(403, "مدیریت حساب مالک از این بخش مجاز نیست")
    return target


def _module_or_400(db: Session, key: str) -> Module:
    if key not in IMPLEMENTATIONS:
        raise HTTPException(400, "این ماژول پیاده‌سازی اجرایی ندارد و قابل تخصیص نیست")
    module = db.scalar(select(Module).where(Module.key == key))
    if not module:
        raise HTTPException(404, "ماژول در پایگاه داده ثبت نشده است")
    if not module.is_active:
        raise HTTPException(409, "ماژول غیرفعال است و امکان تخصیص ندارد")
    return module


def _generate_password(length: int = 20) -> str:
    # تضمین وجود حروف کوچک، بزرگ و عدد؛ سپس shuffle امن.
    chars = [secrets.choice(string.ascii_lowercase), secrets.choice(string.ascii_uppercase), secrets.choice(string.digits)]
    alphabet = string.ascii_letters + string.digits + "!@#$%_-"
    chars.extend(secrets.choice(alphabet) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _normalize_items(items: list["ModuleGrantSpec"]) -> list[dict]:
    keys = [x.module_key for x in items]
    if len(keys) != len(set(keys)):
        raise HTTPException(422, "یک ماژول بیش از یک بار انتخاب شده است")
    return [dict(module_key=x.module_key, days=x.days) for x in items]


def _qb_row(db: Session, uid: int):
    from app.modules.impl.question_bank.models import QBUserAccess
    return db.scalar(select(QBUserAccess).where(QBUserAccess.user_id == uid))


def _has_alternate_qb_access(db: Session, uid: int, module_id: int) -> bool:
    now = utcnow()
    other = db.scalar(select(Entitlement.id).where(
        Entitlement.user_id == uid, Entitlement.module_id == module_id,
        Entitlement.source.in_(["trial", "purchase"]),
        or_(Entitlement.expires_at.is_(None), Entitlement.expires_at > now)).limit(1))
    sub = db.scalar(select(Subscription.id).join(PlanModule, PlanModule.plan_id == Subscription.plan_id).where(
        Subscription.user_id == uid, Subscription.status == "active", Subscription.expires_at > now,
        PlanModule.module_id == module_id).limit(1))
    return bool(other or sub)


def _sync_question_bank_access(db: Session, uid: int, module_id: int, granted: bool, actor_id: int | None):
    from app.modules.impl.question_bank.models import QBUserAccess
    from app.modules.impl.question_bank.service import ROLE_CAPS

    row = _qb_row(db, uid)
    if granted:
        if row is None:
            row = QBUserAccess(user_id=uid, enabled=True, role="participant",
                               capabilities=sorted(ROLE_CAPS["participant"]), updated_by=actor_id)
            db.add(row)
        else:
            row.enabled = True
            row.updated_by = actor_id
    elif row is not None and not _has_alternate_qb_access(db, uid, module_id):
        # نقش، scope و capabilities را نگه می‌داریم؛ فقط gate اصلی ماژول بسته می‌شود.
        row.enabled = False
        row.updated_by = actor_id


def _apply_module_items(db: Session, target: User, items: list["ModuleGrantSpec"], actor: User,
                        request: Request | None = None, action: str = "user.modules.update") -> dict:
    normalized = _normalize_items(items)
    module_map = {x["module_key"]: _module_or_400(db, x["module_key"]) for x in normalized}
    now = utcnow()
    existing = db.scalars(select(Entitlement).where(
        Entitlement.user_id == target.id, Entitlement.source == "grant")).all()
    by_module = {x.module_id: x for x in existing}
    # مجوز ماژولی که بعداً globally غیرفعال یا از Registry خارج شده، در ویرایش
    # سایر ماژول‌ها ناخواسته حذف نمی‌شود؛ ولی grant جدید برای آن پذیرفته نیست.
    preserved_inactive_ids = set()
    for ent in existing:
        module = db.get(Module, ent.module_id)
        if not module or not module.is_active or module.key not in IMPLEMENTATIONS:
            preserved_inactive_ids.add(ent.module_id)
    wanted_ids = {m.id for m in module_map.values()} | preserved_inactive_ids
    removed = []

    target.module_access_managed = True
    for ent in existing:
        if ent.module_id not in wanted_ids:
            module = db.get(Module, ent.module_id)
            removed.append(module.key if module else str(ent.module_id))
            db.delete(ent)

    for spec in normalized:
        module = module_map[spec["module_key"]]
        expires = now + timedelta(days=spec["days"]) if spec["days"] is not None else None
        ent = by_module.get(module.id)
        if ent is None:
            db.add(Entitlement(user_id=target.id, module_id=module.id, source="grant",
                               expires_at=expires, granted_by=actor.id))
        else:
            ent.expires_at = expires
            ent.granted_by = actor.id

    db.flush()
    qb = db.scalar(select(Module).where(Module.key == "question_bank"))
    if qb:
        _sync_question_bank_access(db, target.id, qb.id, qb.id in wanted_ids, actor.id)

    audit(db, actor, action, f"user:{target.id}",
          {"modules": [{"key": x["module_key"], "days": x["days"]} for x in normalized],
           "removed": removed, "managed": True}, request)
    return {"granted": sorted(module_map), "removed": sorted(removed), "managed": True}


class ModuleGrantSpec(BaseModel):
    module_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,40}$")
    days: int | None = Field(None, ge=1, le=3650)


class CreateUserIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str | None = Field(None, min_length=10, max_length=200)
    password_confirm: str | None = Field(None, max_length=200)
    generate_password: bool = True
    require_password_change: bool = False
    is_active: bool = True
    modules: list[ModuleGrantSpec] = Field(default_factory=list, max_length=100)


class ModulesPutIn(BaseModel):
    items: list[ModuleGrantSpec] = Field(default_factory=list, max_length=100)


class CopyModulesIn(BaseModel):
    source_user_id: int = Field(gt=0)


class BulkRenewIn(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=500)
    module_keys: list[str] = Field(min_length=1, max_length=100)
    days: int = Field(ge=1, le=3650)
    extend_existing: bool = True


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    items: list[ModuleGrantSpec] = Field(default_factory=list, max_length=100)


@router.post("/users", status_code=201)
def create_user(body: CreateUserIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    email = str(body.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "این ایمیل قبلاً ثبت شده است")

    generated = None
    if body.password:
        if body.password != body.password_confirm:
            raise HTTPException(422, "تکرار رمز عبور با رمز اصلی یکسان نیست")
        password = body.password
        require_change = body.require_password_change
    else:
        if not body.generate_password:
            raise HTTPException(422, "رمز عبور وارد نشده است")
        password = generated = _generate_password()
        require_change = True
    check_password_policy(password)

    # اعتبارسنجی ماژول‌ها پیش از ایجاد رکورد؛ عملیات اصلی در یک تراکنش انجام می‌شود.
    _normalize_items(body.modules)
    for spec in body.modules:
        _module_or_400(db, spec.module_key)

    target = User(email=email, name=body.name.strip(), password_hash=hash_password(password), role=USER,
                  is_active=body.is_active, must_change_password=require_change,
                  password_changed_at=utcnow(), module_access_managed=True)
    try:
        db.add(target)
        db.flush()
        _apply_module_items(db, target, body.modules, owner, request, "user.modules.initial")
        audit(db, owner, "user.create", f"user:{target.id}",
              {"email": target.email, "role": USER, "is_active": target.is_active,
               "module_keys": [x.module_key for x in body.modules], "generated_password": bool(generated)}, request)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "این ایمیل قبلاً ثبت شده است")
    except Exception:
        db.rollback()
        raise

    result = dict(id=target.id, email=target.email, name=target.name, role=target.role,
                  is_active=target.is_active, must_change_password=target.must_change_password)
    if generated:
        result["temporary_password"] = generated  # فقط همین پاسخ؛ هیچ‌جا ذخیره/لاگ نمی‌شود.
    return result


@router.get("/available-modules")
def available_modules(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.scalars(select(Module).where(Module.key.in_(list(IMPLEMENTATIONS))).order_by(Module.category, Module.name)).all()
    return [dict(key=m.key, name=m.name, description=m.description, icon=m.icon, category=m.category,
                 is_active=m.is_active, is_paid=m.is_paid, implemented=True, route=m.route)
            for m in rows if m.is_active]


@router.get("/users/{uid}")
def user_detail(uid: int, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    return dict(id=target.id, email=target.email, name=target.name, role=target.role,
                is_active=target.is_active, created_at=target.created_at.isoformat(),
                last_login_at=target.last_login_at.isoformat() if target.last_login_at else None,
                last_password_change_at=target.password_changed_at.isoformat() if target.password_changed_at else None,
                must_change_password=target.must_change_password,
                module_access_managed=target.module_access_managed, session_version=target.session_version)


@router.get("/users/{uid}/modules")
def user_modules(uid: int, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    modules = db.scalars(select(Module).where(Module.key.in_(list(IMPLEMENTATIONS))).order_by(Module.category, Module.name)).all()
    grants = db.scalars(select(Entitlement).where(Entitlement.user_id == uid, Entitlement.source == "grant")).all()
    grants_by_id = {x.module_id: x for x in grants}
    out = []
    for module in modules:
        grant = grants_by_id.get(module.id)
        ok, reason = check_access(db, target, module)
        out.append(dict(module_key=module.key, name=module.name, icon=module.icon, category=module.category,
                        is_active=module.is_active, implemented=module.key in IMPLEMENTATIONS,
                        assigned=bool(grant and (grant.expires_at is None or grant.expires_at > utcnow())),
                        grant_exists=bool(grant), grant_id=grant.id if grant else None,
                        grant_created_at=grant.created_at.isoformat() if grant else None,
                        granted_by=grant.granted_by if grant else None,
                        expires_at=grant.expires_at.isoformat() if grant and grant.expires_at else None,
                        expired=bool(grant and grant.expires_at and grant.expires_at <= utcnow()),
                        access=ok, access_reason=reason))
    return dict(user_id=uid, module_access_managed=target.module_access_managed, modules=out)


@router.put("/users/{uid}/modules")
def put_user_modules(uid: int, body: ModulesPutIn, request: Request,
                     owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    result = _apply_module_items(db, target, body.items, owner, request)
    db.commit()
    return result


@router.post("/users/{uid}/modules/{module_key}/renew")
def renew_user_module(uid: int, module_key: str, request: Request, days: int = Query(..., ge=1, le=3650),
                      owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    module = _module_or_400(db, module_key)
    now = utcnow()
    entitlement = db.scalar(select(Entitlement).where(
        Entitlement.user_id == uid, Entitlement.module_id == module.id, Entitlement.source == "grant"))
    if entitlement and entitlement.expires_at is None:
        return dict(ok=True, permanent=True, expires_at=None, extended_days=0)
    previous_expires_at = entitlement.expires_at if entitlement else None
    start = max(now, entitlement.expires_at) if entitlement and entitlement.expires_at else now
    expires = start + timedelta(days=days)
    if entitlement:
        entitlement.expires_at = expires
        entitlement.granted_by = owner.id
    else:
        entitlement = Entitlement(user_id=uid, module_id=module.id, source="grant",
                                  expires_at=expires, granted_by=owner.id)
        db.add(entitlement)
    target.module_access_managed = True
    db.flush()
    if module.key == "question_bank":
        _sync_question_bank_access(db, uid, module.id, True, owner.id)
    audit(db, owner, "user.module.renew", f"user:{uid}:{module_key}",
          {"days": days, "previous_expires_at": previous_expires_at.isoformat() if previous_expires_at else None,
           "new_expires_at": expires.isoformat()}, request)
    db.commit()
    return dict(ok=True, permanent=False, expires_at=expires.isoformat(), extended_days=days)


@router.post("/users/{uid}/reset-password")
def reset_password(uid: int, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    temporary = _generate_password()
    check_password_policy(temporary)
    target.password_hash = hash_password(temporary)
    target.password_changed_at = utcnow()
    target.must_change_password = True
    target.session_version += 1
    audit(db, owner, "user.password.reset", f"user:{uid}", {"must_change_password": True}, request)
    db.commit()
    return dict(ok=True, temporary_password=temporary, must_change_password=True)


@router.post("/users/{uid}/force-logout")
def force_logout(uid: int, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    target.session_version += 1
    audit(db, owner, "user.force_logout", f"user:{uid}", {"session_version": target.session_version}, request)
    db.commit()
    return dict(ok=True, session_version=target.session_version)


@router.post("/users/{uid}/copy-modules")
def copy_modules(uid: int, body: CopyModulesIn, request: Request,
                 owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    source = _user_or_404(db, body.source_user_id)
    if source.id == target.id:
        raise HTTPException(400, "کاربر مبدأ و مقصد نمی‌توانند یکسان باشند")
    now = utcnow()
    grants = db.scalars(select(Entitlement).where(Entitlement.user_id == source.id, Entitlement.source == "grant")).all()
    specs = []
    for ent in grants:
        if ent.expires_at and ent.expires_at <= now:
            continue
        module = db.get(Module, ent.module_id)
        if module and module.key in IMPLEMENTATIONS and module.is_active:
            remaining = None if ent.expires_at is None else max(1, (ent.expires_at - now).days + 1)
            specs.append(ModuleGrantSpec(module_key=module.key, days=remaining))
    result = _apply_module_items(db, target, specs, owner, request, "user.modules.copy")
    audit(db, owner, "user.modules.copy.source", f"user:{target.id}", {"source_user_id": source.id}, request)
    db.commit()
    return dict(**result, source_user_id=source.id)


@router.post("/users/bulk-renew")
def bulk_renew(body: BulkRenewIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    if len(set(body.user_ids)) != len(body.user_ids) or len(set(body.module_keys)) != len(body.module_keys):
        raise HTTPException(422, "شناسه یا ماژول تکراری است")
    targets = db.scalars(select(User).where(User.id.in_(body.user_ids))).all()
    if len(targets) != len(body.user_ids) or any(t.role == OWNER for t in targets):
        raise HTTPException(404, "یک یا چند کاربر معتبر نیستند")
    modules = {key: _module_or_400(db, key) for key in body.module_keys}
    now = utcnow()
    changed = 0
    for target in targets:
        target.module_access_managed = True
        for key, module in modules.items():
            ent = db.scalar(select(Entitlement).where(Entitlement.user_id == target.id,
                                                      Entitlement.module_id == module.id,
                                                      Entitlement.source == "grant"))
            if ent and ent.expires_at is None:
                continue  # دسترسی دائمی کاهش پیدا نمی‌کند.
            start = max(now, ent.expires_at) if ent and body.extend_existing and ent.expires_at else now
            expires = start + timedelta(days=body.days)
            if ent:
                ent.expires_at = expires
                ent.granted_by = owner.id
            else:
                db.add(Entitlement(user_id=target.id, module_id=module.id, source="grant",
                                   expires_at=expires, granted_by=owner.id))
            changed += 1
            if key == "question_bank":
                _sync_question_bank_access(db, target.id, module.id, True, owner.id)
    audit(db, owner, "user.modules.bulk_renew", "users:" + ",".join(map(str, body.user_ids)),
          {"module_keys": body.module_keys, "days": body.days, "extend_existing": body.extend_existing,
           "changed": changed}, request)
    db.commit()
    return dict(ok=True, users=len(targets), grants_updated=changed)


@router.get("/module-access-templates")
def templates(owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.scalars(select(ModuleAccessTemplate).order_by(ModuleAccessTemplate.name)).all()
    return [dict(id=x.id, name=x.name, items=x.items or [], created_at=x.created_at.isoformat()) for x in rows]


@router.post("/module-access-templates", status_code=201)
def create_template(body: TemplateIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    if db.scalar(select(ModuleAccessTemplate.id).where(ModuleAccessTemplate.name == body.name.strip())):
        raise HTTPException(409, "قالبی با این نام وجود دارد")
    normalized = _normalize_items(body.items)
    for item in normalized:
        _module_or_400(db, item["module_key"])
    row = ModuleAccessTemplate(name=body.name.strip(), items=normalized, created_by=owner.id)
    db.add(row)
    audit(db, owner, "module_template.create", body.name.strip(), {"module_keys": [x["module_key"] for x in normalized]}, request)
    db.commit()
    return dict(id=row.id, name=row.name, items=row.items)


@router.post("/users/{uid}/apply-template/{template_id}")
def apply_template(uid: int, template_id: int, request: Request,
                   owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = _user_or_404(db, uid)
    template = db.get(ModuleAccessTemplate, template_id)
    if not template:
        raise HTTPException(404, "قالب پیدا نشد")
    specs = [ModuleGrantSpec(**item) for item in (template.items or [])]
    result = _apply_module_items(db, target, specs, owner, request, "user.modules.apply_template")
    audit(db, owner, "module_template.apply", f"user:{uid}", {"template_id": template.id, "name": template.name}, request)
    db.commit()
    return result


@router.delete("/module-access-templates/{template_id}", status_code=204)
def delete_template(template_id: int, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    template = db.get(ModuleAccessTemplate, template_id)
    if not template:
        raise HTTPException(404, "قالب پیدا نشد")
    audit(db, owner, "module_template.delete", template.name, request=request)
    db.delete(template)
    db.commit()


@router.get("/users/{uid}/history")
def user_history(uid: int, limit: int = Query(100, ge=1, le=300),
                 owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    _user_or_404(db, uid)
    targets = or_(AuditLog.target == str(uid), AuditLog.target == f"user:{uid}",
                  AuditLog.target.like(f"{uid}:%"), AuditLog.target.like(f"user:{uid}:%"))
    logs = db.scalars(select(AuditLog).where(targets).order_by(AuditLog.id.desc()).limit(limit)).all()
    activity = db.scalars(select(ActivityLog).where(ActivityLog.user_id == uid).order_by(ActivityLog.id.desc()).limit(limit)).all()
    out = [dict(kind="admin", action=x.action, target=x.target, meta=x.meta or {}, actor_id=x.actor_id,
                created_at=x.created_at.isoformat(), ip=x.ip) for x in logs]
    out.extend(dict(kind="activity", action=x.action, target=f"user:{uid}", meta=x.meta or {}, actor_id=uid,
                    created_at=x.created_at.isoformat(), ip="") for x in activity)
    out.sort(key=lambda x: x["created_at"], reverse=True)
    return out[:limit]
