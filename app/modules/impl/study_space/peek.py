"""StudySpace S4: «نگاه زنده» به تست HTML هم‌اتاقی + ثبت نتیجه‌ی تست (جایگزین bridge.js/peek نمونه).

مدل اعتماد:
- پیش‌فرض خاموش: فقط وقتی عضو خودش share_live را روشن کند و اتاق اجازه‌ی اشتراک دهد.
- فرستنده فقط وقتی عکس می‌فرستد که کسی واقعاً تماشا می‌کند و نام تماشاگران را می‌بیند (اطلاع‌رسانی).
- عکس لحظه‌ای یک «کلون DOM بدون اسکریپت» است؛ سرور دوباره پاک‌سازی می‌کند و فقط با CSP+sandbox مخصوص سرو می‌شود.
- هر خواندن، عضویت، رضایت و ثبت‌نام تماشاگر را دوباره بررسی می‌کند؛ اخراج/خروج/خاموشی = قطع فوری."""
import json
import re
from datetime import timedelta
from html import escape
from html.parser import HTMLParser

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.security import rate_limit
from app.files.storage import get_storage
from app.users.models import User

from .common import cfg, iso, need, push, ss_user
from .live import WATCH_TTL_S, _share_ok
from .models import M_ACTIVE, SSFile, SSMember, SSRoom, SSTestResult
from .sessions import snap_key

router = APIRouter(tags=["study_space"])
SNAP_MAX = 700_000
VIEW_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
            "frame-ancestors 'self'; sandbox")

# ---------- پاک‌سازی عکس لحظه‌ای (دفاع در عمق؛ دفاع اصلی CSP+sandbox هنگام نمایش) ----------
_DROP_WITH_CONTENT = {"script", "iframe", "frame", "frameset", "object", "applet", "noscript", "template", "svg", "math"}
_DROP_TAG = {"embed", "base", "link", "meta", "param", "source", "track"}
_VOID = {"area", "br", "col", "hr", "img", "input", "wbr"}
_DROP_ATTR = {"srcdoc", "action", "formaction", "ping", "background", "dynsrc", "lowsrc", "poster", "manifest"}
_URL_ATTR = {"href", "src", "xlink:href", "data", "cite", "longdesc"}
_BAD_CSS = re.compile(r"@import|expression\s*\(|behavior\s*:|-moz-binding|url\s*\(\s*(?!['\"]?\s*data:image/)", re.I)


class _Clean(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out: list[str] = []
        self.skip = 0

    def _attrs(self, attrs) -> str:
        parts = []
        for k, v in attrs:
            k = (k or "").lower()
            v = v or ""
            if k.startswith("on") or k in _DROP_ATTR:
                continue
            if k in _URL_ATTR:
                vv = re.sub(r"[\x00-\x20]+", "", v).lower()
                if not (vv == "" or vv.startswith("#") or vv.startswith("data:image/")):
                    continue
            if k == "style" and _BAD_CSS.search(v):
                continue
            parts.append(f' {k}="{escape(v, quote=True)}"' if v != "" else f" {k}")
        return "".join(parts)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag in _DROP_TAG:
            return
        self.out.append(f"<{tag}{self._attrs(attrs)}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self.skip or tag in _DROP_WITH_CONTENT or tag in _DROP_TAG:
            return
        self.out.append(f"<{tag}{self._attrs(attrs)}>" if tag in _VOID else f"<{tag}{self._attrs(attrs)}></{tag}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in _DROP_TAG or tag in _VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if self.skip:
            return
        # محتوای <style> خام است؛ همان‌جا CSSِ خطرناک را حذف می‌کنیم
        self.out.append(re.sub(r"@import[^;]*;?", "", data) if self._in_style() else data)

    def _in_style(self) -> bool:
        for s in reversed(self.out):
            if s.startswith("<style"):
                return True
            if s.startswith("</style"):
                return False
        return False

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")

    def handle_decl(self, decl):
        if not self.skip and decl.lower().startswith("doctype"):
            self.out.append("<!DOCTYPE html>")


def sanitize_snapshot(html: str) -> str:
    p = _Clean()
    p.feed(html)
    p.close()
    return "".join(p.out)


# ---------- ثبت‌نام تماشاگر ----------
def _live_ok(db: Session, room: SSRoom) -> None:
    _share_ok(room)
    if not cfg(db)["peek_enabled"]:
        raise HTTPException(403, "نگاه زنده توسط مدیر سایت غیرفعال شده است")


def _target(db: Session, rid: int, uid: int) -> SSMember:
    """هدف باید عضو فعال همین اتاق و رضایت‌دهنده باشد؛ در غیر این صورت ۴۰۴ یکسان."""
    t = db.scalar(select(SSMember).where(SSMember.room_id == rid, SSMember.user_id == uid))
    if not t or t.status != M_ACTIVE or not t.share_live:
        raise HTTPException(404, "یافت نشد")
    return t


class WatchIn(BaseModel):
    user_id: int
    on: bool = True


@router.post("/rooms/{rid}/live/watch")
def watch(rid: int, body: WatchIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    if not body.on:
        me.watch_uid, me.watch_at = None, None
        db.commit()
        return {"ok": True}
    _live_ok(db, room)
    if body.user_id == user.id:
        raise HTTPException(422, "نگاه‌کردن به خودتان معنا ندارد")
    rate_limit(f"ss:watch:{user.id}", 60, 60)
    t = _target(db, rid, body.user_id)
    name = db.scalar(select(User.name).where(User.id == t.user_id)) or ""
    me.watch_uid, me.watch_at = t.user_id, utcnow()
    db.commit()
    return {"ok": True, "target": {"user_id": t.user_id, "name": name, "file_id": t.file_id, "state": t.state}}


def _watching(db: Session, room: SSRoom, me: SSMember, uid: int) -> SSMember:
    """آیا همین لحظه مجاز به تماشای uid هستم؟ (ثبت‌نام تازه + رضایت + اتاق)"""
    _live_ok(db, room)
    t = _target(db, room.id, uid)
    if me.watch_uid != uid or me.watch_at is None or (utcnow() - me.watch_at) > timedelta(seconds=WATCH_TTL_S):
        raise HTTPException(409, "ابتدا نگاه‌کردن را شروع کنید")
    return t


def _load(rid: int, uid: int) -> dict | None:
    try:
        return json.loads(get_storage().get(snap_key(rid, uid)))
    except Exception:
        return None


@router.get("/rooms/{rid}/live/{uid}")
def live_meta(rid: int, uid: int, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    t = _watching(db, room, me, uid)
    me.watch_at = utcnow()                      # هر خواندن، ثبت‌نام تماشا را تمدید می‌کند
    db.commit()
    s = _load(rid, uid)
    if not s or s.get("file_id") != room.book_id:
        return {"snap": None, "state": t.state}
    return {"snap": {k: s[k] for k in ("h", "vw", "vh", "sy", "dh", "at", "file_id")}, "state": t.state}


@router.get("/rooms/{rid}/live/{uid}/view")
def live_view(rid: int, uid: int, h: str = "", user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    _watching(db, room, me, uid)
    s = _load(rid, uid)
    if not s or s.get("file_id") != room.book_id:
        raise HTTPException(404, "یافت نشد")
    return Response(s["html"], media_type="text/html; charset=utf-8", headers={
        "Content-Security-Policy": VIEW_CSP, "X-Frame-Options": "SAMEORIGIN", "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})


# ---------- فرستنده ----------
class SnapIn(BaseModel):
    file_id: int
    h: str = Field(pattern=r"^[0-9a-z]{1,16}$")
    html: str = Field(min_length=1, max_length=SNAP_MAX)
    vw: int = Field(390, ge=1, le=5000)
    vh: int = Field(700, ge=1, le=5000)
    sy: int = Field(0, ge=0, le=10_000_000)
    dh: int = Field(0, ge=0, le=10_000_000)


def _html_book(db: Session, room: SSRoom, file_id: int) -> SSFile:
    f = db.get(SSFile, file_id)
    if not room.book_id or file_id != room.book_id or not f or f.kind != "html" or f.status != "active":
        raise HTTPException(409, "کتاب فعلی اتاق یک فایل HTML تأییدشده نیست")
    return f


@router.put("/rooms/{rid}/live/snap")
def put_snap(rid: int, body: SnapIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    if not me.share_live:
        raise HTTPException(403, "نگاه زنده را خودتان روشن نکرده‌اید")
    _live_ok(db, room)
    _html_book(db, room, body.file_id)
    cut = utcnow() - timedelta(seconds=WATCH_TTL_S)
    watched = db.scalar(select(SSMember.id).where(SSMember.room_id == rid, SSMember.watch_uid == user.id,
                                                  SSMember.status == M_ACTIVE, SSMember.watch_at > cut).limit(1))
    if not watched:                              # کسی تماشا نمی‌کند ⇒ هیچ‌چیز ذخیره نمی‌شود
        return {"ok": True, "stored": False, "watched": False}
    rate_limit(f"ss:snap:{user.id}", 12, 10)
    doc = {"h": body.h, "vw": body.vw, "vh": body.vh, "sy": body.sy, "dh": body.dh, "at": iso(utcnow()),
           "file_id": body.file_id, "html": sanitize_snapshot(body.html)}
    get_storage().put(snap_key(rid, user.id), json.dumps(doc, ensure_ascii=False).encode())
    return {"ok": True, "stored": True, "watched": True}


# ---------- نتیجه‌ی تست ----------
class ResultIn(BaseModel):
    file_id: int
    correct: int = Field(ge=0, le=10000)
    total: int = Field(ge=1, le=10000)
    seconds: int = Field(0, ge=0, le=172800)


@router.post("/rooms/{rid}/live/result", status_code=201)
def post_result(rid: int, body: ResultIn, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    room, me = need(db, user, rid)
    if body.correct > body.total:
        raise HTTPException(422, "نتیجه نامعتبر است")
    f = _html_book(db, room, body.file_id)
    rate_limit(f"ss:result:{user.id}", 6, 60)
    db.add(SSTestResult(user_id=user.id, room_id=rid, file_id=f.id, correct=body.correct, total=body.total,
                        seconds=body.seconds, is_test=room.is_test))
    if me.share_live:
        push(db, room, "test.result", {"uid": user.id})
    db.commit()
    return {"ok": True, "percent": round(100 * body.correct / body.total)}


@router.get("/rooms/{rid}/results")
def results(rid: int, limit: int = 50, user: User = Depends(ss_user), db: Session = Depends(get_db)):
    """نتیجه‌های خودم همیشه؛ نتیجه‌ی دیگران فقط اگر خودشان share_live را روشن کرده باشند."""
    room, me = need(db, user, rid)
    shared = select(SSMember.user_id).where(SSMember.room_id == rid, SSMember.status == M_ACTIVE,
                                            SSMember.share_live.is_(True))
    rows = db.execute(select(SSTestResult, User.name).join(User, User.id == SSTestResult.user_id).where(
        SSTestResult.room_id == rid, (SSTestResult.user_id == user.id) | SSTestResult.user_id.in_(shared))
        .order_by(SSTestResult.id.desc()).limit(max(1, min(limit, 100)))).all()
    return {"results": [{"id": r.id, "user_id": r.user_id, "name": n, "mine": r.user_id == user.id,
                         "file_id": r.file_id, "correct": r.correct, "total": r.total, "seconds": r.seconds,
                         "percent": round(100 * r.correct / r.total), "at": iso(r.created_at)} for r, n in rows]}
