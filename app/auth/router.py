import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.audit import activity, get_setting, ip_of, security_event
from app.core.db import get_db, utcnow
from app.core.deps import current_user
from app.core.security import check_password_policy, hash_password, rate_limit, verify_password
from app.users.models import USER, User

router = APIRouter(prefix="/api/auth", tags=["auth"])
_DUMMY = hash_password("dummy-password-for-timing")


def _login(request: Request, user: User):
    csrf = secrets.token_urlsafe(32)
    request.session.clear()  # جلوگیری از session fixation
    request.session.update(uid=user.id, sv=user.session_version, csrf=csrf)
    return csrf


def public(u: User):
    return dict(id=u.id, email=u.email, name=u.name, role=u.role, prefs=u.prefs, must_change_password=u.must_change_password)


@router.get("/csrf")
def csrf(request: Request):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return dict(csrf=request.session["csrf"])


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"reg:{ip_of(request)}", 5, 3600)
    if not get_setting(db, "registration_open", True):
        raise HTTPException(403, "ثبت‌نام فعلاً بسته است")
    check_password_policy(body.password)
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "این ایمیل قبلاً ثبت شده است")
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=USER,
             last_login_at=utcnow(), password_changed_at=utcnow())
    db.add(u)
    db.flush()
    activity(db, u, "register")
    db.commit()
    return dict(user=public(u), csrf=_login(request, u))


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    rate_limit(f"login:{ip_of(request)}:{email}", 8, 600)
    u = db.scalar(select(User).where(User.email == email))
    ok = verify_password(body.password, u.password_hash if u else _DUMMY)
    if not u or not ok or not u.is_active:
        security_event(db, "login_failed", email, request)
        db.commit()
        raise HTTPException(401, "ایمیل یا رمز عبور نادرست است")
    u.last_login_at = utcnow()
    activity(db, u, "login")
    db.commit()
    return dict(user=public(u), csrf=_login(request, u))


@router.post("/logout", status_code=204)
def logout(request: Request):
    request.session.clear()


@router.get("/me")
def me(request: Request, user: User = Depends(current_user)):
    return dict(user=public(user), csrf=request.session.get("csrf"))


class PwIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


@router.post("/change-password")
def change_password(body: PwIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate_limit(f"pw:{user.id}", 5, 600)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "رمز فعلی نادرست است")
    check_password_policy(body.new_password)
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = utcnow()
    user.must_change_password = False
    user.session_version += 1  # همه نشست‌های دیگر باطل می‌شوند
    security_event(db, "password_changed", user.email, request)
    db.commit()
    return dict(csrf=_login(request, user))
