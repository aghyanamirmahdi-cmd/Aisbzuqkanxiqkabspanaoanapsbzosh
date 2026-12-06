from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.core.deps import current_user
from app.users.models import User
from .models import VendorProfile


def require_vendor(permission: str | None = None):
    def dep(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        p = db.scalar(select(VendorProfile).where(VendorProfile.user_id == user.id))
        if not p or p.status != "active":
            raise HTTPException(403, "دسترسی فروشندگی فعال نیست")
        if permission and not getattr(p, permission, False):
            raise HTTPException(403, "مجوز لازم برای این عملیات را ندارید")
        return user
    return dep


def store_for_vendor(db: Session, store_id: int, user: User):
    from .models import Store
    store = db.get(Store, store_id)
    if not store or store.vendor_id != user.id:
        raise HTTPException(404, "فروشگاه یافت نشد")
    return store
