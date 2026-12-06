import re
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import current_user, require_owner
from app.users.models import User
from .access import check_access
from .models import Module
from .registry import IMPLEMENTATIONS

router = APIRouter(prefix="/api/modules", tags=["modules"])
admin_router = APIRouter(prefix="/api/admin/modules", tags=["admin-modules"], dependencies=[Depends(require_owner)])


def module_dict(m: Module, **extra):
    return dict(id=m.id, key=m.key, name=m.name, description=m.description, icon=m.icon, image_url=m.image_url,
                category=m.category, is_active=m.is_active, is_paid=m.is_paid, version=m.version, route=m.route,
                min_role=m.min_role, **extra)


@router.get("")
def list_for_user(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = []
    for m in db.scalars(select(Module).where(Module.is_active.is_(True)).order_by(Module.id)):
        ok, reason = check_access(db, user, m)
        if ok or (not user.module_access_managed and reason in ("payment_required", "role")):
            out.append(module_dict(m, access=ok, reason=reason))
    order = user.prefs.get("module_order", [])
    out.sort(key=lambda x: order.index(x["key"]) if x["key"] in order else 999)
    return out


class ModuleIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,40}$")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=2000)
    icon: str = Field("🧩", max_length=16)
    image_url: str = Field("", max_length=500)
    category: str = Field("general", max_length=60)
    is_active: bool = False
    is_paid: bool = False
    version: str = Field("1.0.0", max_length=20)
    route: str = Field("", max_length=120)
    settings: dict[str, Any] = {}
    min_role: str = Field("user", pattern=r"^(user|admin)$")

    @field_validator("image_url")
    @classmethod
    def _img(cls, v):
        if v and not re.match(r"^(https://|/)", v):
            raise ValueError("image_url must be https or relative")
        return v


class ModulePatch(BaseModel):
    name: str | None = Field(None, max_length=120)
    description: str | None = Field(None, max_length=2000)
    icon: str | None = Field(None, max_length=16)
    image_url: str | None = Field(None, max_length=500)
    category: str | None = Field(None, max_length=60)
    is_active: bool | None = None
    is_paid: bool | None = None
    version: str | None = Field(None, max_length=20)
    route: str | None = Field(None, max_length=120)
    settings: dict[str, Any] | None = None
    min_role: str | None = Field(None, pattern=r"^(user|admin)$")


def _check_activation(key: str, active: bool):
    if active and key not in IMPLEMENTATIONS:
        raise HTTPException(400, "برای این ماژول هنوز پیاده‌سازی اجرایی در کد وجود ندارد؛ فعال‌سازی ممکن نیست")


@admin_router.get("")
def admin_list(db: Session = Depends(get_db)):
    return [module_dict(m, settings=m.settings, implemented=m.key in IMPLEMENTATIONS)
            for m in db.scalars(select(Module).order_by(Module.id))]


@admin_router.post("", status_code=201)
def admin_create(body: ModuleIn, request: Request, owner: User = Depends(require_owner), db: Session = Depends(get_db)):
    if db.scalar(select(Module.id).where(Module.key == body.key)):
        raise HTTPException(409, "این شناسه قبلاً ثبت شده است")
    _check_activation(body.key, body.is_active)
    m = Module(**body.model_dump())
    db.add(m)
    audit(db, owner, "module.create", body.key, request=request)
    db.commit()
    return module_dict(m, settings=m.settings, implemented=m.key in IMPLEMENTATIONS)


@admin_router.patch("/{mid}")
def admin_update(mid: int, body: ModulePatch, request: Request, owner: User = Depends(require_owner),
                 db: Session = Depends(get_db)):
    m = db.get(Module, mid)
    if not m:
        raise HTTPException(404, "ماژول یافت نشد")
    data = body.model_dump(exclude_unset=True)
    if data.get("image_url") and not re.match(r"^(https://|/)", data["image_url"]):
        raise HTTPException(422, "image_url نامعتبر")
    _check_activation(m.key, data.get("is_active", False))
    for k, v in data.items():
        setattr(m, k, v)
    audit(db, owner, "module.update", m.key, data, request)
    db.commit()
    return module_dict(m, settings=m.settings, implemented=m.key in IMPLEMENTATIONS)
