"""ماژول «کارت‌های حافظه» (شبیه Anki): دسته‌ها، کارت‌ها، ورود فایل (apkg/txt/csv/json)، مرور با زمان‌بندی SM-2، آمار و خروجی.
همهٔ دادهٔ هر کاربر فقط با user_id نشست خوانده/نوشته می‌شود (هرگز از ورودی)."""
import csv
import io
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, get_db, utcnow
from app.modules.access import require_module
from app.users.models import User
from . import anki_logic as L

MAX_UPLOAD = 40 * 1024 * 1024
MAX_CARDS_PER_USER = 100_000
MAX_DECKS = 200
LEARN_AHEAD = timedelta(minutes=20)


class AnkiDeck(Base):
    __tablename__ = "anki_decks"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    new_per_day: Mapped[int] = mapped_column(Integer, default=20)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AnkiCard(Base):
    __tablename__ = "anki_cards"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("anki_decks.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="basic")       # basic | cloze
    cloze_idx: Mapped[int] = mapped_column(Integer, default=0)
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(200), default="")
    state: Mapped[int] = mapped_column(Integer, default=L.NEW, index=True)
    step: Mapped[int] = mapped_column(Integer, default=0)
    ivl: Mapped[int] = mapped_column(Integer, default=0)
    ease: Mapped[int] = mapped_column(Integer, default=L.START_EASE)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    introduced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AnkiReview(Base):
    __tablename__ = "anki_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("anki_cards.id", ondelete="CASCADE"), index=True)
    rating: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


router = APIRouter(prefix="/api/m/anki", tags=["anki"])
dep = require_module("anki")


def _card(c: AnkiCard, now: datetime | None = None):
    d = dict(id=c.id, deck_id=c.deck_id, kind=c.kind, cloze_idx=c.cloze_idx, front=c.front, back=c.back, tags=c.tags,
             state=c.state, ivl=c.ivl, reps=c.reps, lapses=c.lapses, due_at=c.due_at.isoformat() + "Z")
    if now:
        d["next"] = L.preview(_sched(c), now)
    return d


def _sched(c: AnkiCard) -> dict:
    return dict(state=c.state, step=c.step, ivl=c.ivl, ease=c.ease, reps=c.reps, lapses=c.lapses)


def _deck(db, user, did) -> AnkiDeck:
    d = db.scalar(select(AnkiDeck).where(AnkiDeck.id == did, AnkiDeck.user_id == user.id))
    if not d:
        raise HTTPException(404, "دسته یافت نشد")
    return d


def _own_card(db, user, cid) -> AnkiCard:
    c = db.scalar(select(AnkiCard).where(AnkiCard.id == cid, AnkiCard.user_id == user.id))
    if not c:
        raise HTTPException(404, "کارت یافت نشد")
    return c


def _get_or_create_deck(db, user, name: str, cache: dict) -> AnkiDeck:
    name = (name or "عمومی").strip()[:80] or "عمومی"
    if name in cache:
        return cache[name]
    d = db.scalar(select(AnkiDeck).where(AnkiDeck.user_id == user.id, AnkiDeck.name == name))
    if not d:
        if db.scalar(select(func.count(AnkiDeck.id)).where(AnkiDeck.user_id == user.id)) >= MAX_DECKS:
            raise HTTPException(422, f"حداکثر {MAX_DECKS} دسته مجاز است")
        d = AnkiDeck(user_id=user.id, name=name)
        db.add(d); db.flush()
    cache[name] = d
    return d


def _limits(db, user, deck_ids, tz, now):
    """تعداد کارت‌های جدیدی که امروز معرفی شده، به‌تفکیک دسته."""
    start = L.day_start_utc(now, tz)
    rows = db.execute(select(AnkiCard.deck_id, func.count(AnkiCard.id)).where(
        AnkiCard.user_id == user.id, AnkiCard.introduced_at >= start).group_by(AnkiCard.deck_id)).all()
    return {r[0]: r[1] for r in rows}


# ───────── دسته‌ها ─────────
class DeckIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    new_per_day: int = Field(20, ge=0, le=1000)


class DeckPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    new_per_day: int | None = Field(None, ge=0, le=1000)


@router.get("/decks")
def decks(tz: int = Query(0, ge=-840, le=840), user: User = Depends(dep), db: Session = Depends(get_db)):
    now = utcnow()
    end = L.day_start_utc(now, tz) + timedelta(days=1)
    decks_ = db.scalars(select(AnkiDeck).where(AnkiDeck.user_id == user.id).order_by(AnkiDeck.name)).all()
    stat = {d.id: dict(total=0, new=0, learn=0, due=0) for d in decks_}
    for did, st, due in db.execute(select(AnkiCard.deck_id, AnkiCard.state, AnkiCard.due_at).where(AnkiCard.user_id == user.id)):
        s = stat.get(did)
        if s is None:
            continue
        s["total"] += 1
        if st == L.NEW:
            s["new"] += 1
        elif st in (L.LEARN, L.RELEARN):
            if due <= now + LEARN_AHEAD:
                s["learn"] += 1
        elif due < end:
            s["due"] += 1
    intro = _limits(db, user, None, tz, now)
    out = []
    for d in decks_:
        s = stat[d.id]
        s["new_today"] = min(s["new"], max(0, d.new_per_day - intro.get(d.id, 0)))
        out.append(dict(id=d.id, name=d.name, new_per_day=d.new_per_day, **s))
    return out


@router.post("/decks", status_code=201)
def deck_create(body: DeckIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "نام دسته را وارد کنید")
    if db.scalar(select(AnkiDeck.id).where(AnkiDeck.user_id == user.id, AnkiDeck.name == name)):
        raise HTTPException(409, "دسته‌ای با این نام دارید")
    if db.scalar(select(func.count(AnkiDeck.id)).where(AnkiDeck.user_id == user.id)) >= MAX_DECKS:
        raise HTTPException(422, f"حداکثر {MAX_DECKS} دسته مجاز است")
    d = AnkiDeck(user_id=user.id, name=name, new_per_day=body.new_per_day)
    db.add(d); db.commit()
    return dict(id=d.id, name=d.name, new_per_day=d.new_per_day)


@router.patch("/decks/{did}")
def deck_update(did: int, body: DeckPatch, user: User = Depends(dep), db: Session = Depends(get_db)):
    d = _deck(db, user, did)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "نام دسته را وارد کنید")
        if db.scalar(select(AnkiDeck.id).where(AnkiDeck.user_id == user.id, AnkiDeck.name == name, AnkiDeck.id != d.id)):
            raise HTTPException(409, "دسته‌ای با این نام دارید")
        d.name = name
    if body.new_per_day is not None:
        d.new_per_day = body.new_per_day
    db.commit()
    return dict(id=d.id, name=d.name, new_per_day=d.new_per_day)


@router.delete("/decks/{did}", status_code=204)
def deck_delete(did: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    d = _deck(db, user, did)
    ids = select(AnkiCard.id).where(AnkiCard.deck_id == d.id)
    db.execute(delete(AnkiReview).where(AnkiReview.card_id.in_(ids)))   # بدون وابستگی به FK-cascade در SQLite
    db.execute(delete(AnkiCard).where(AnkiCard.deck_id == d.id))
    db.delete(d); db.commit()


# ───────── مرور ─────────
@router.get("/decks/{did}/queue")
def queue(did: int, tz: int = Query(0, ge=-840, le=840), user: User = Depends(dep), db: Session = Depends(get_db)):
    d = _deck(db, user, did)
    now = utcnow()
    end = L.day_start_utc(now, tz) + timedelta(days=1)
    base = select(AnkiCard).where(AnkiCard.user_id == user.id, AnkiCard.deck_id == d.id)
    learn = db.scalars(base.where(AnkiCard.state.in_((L.LEARN, L.RELEARN)), AnkiCard.due_at <= now + LEARN_AHEAD)
                       .order_by(AnkiCard.due_at).limit(100)).all()
    rev = db.scalars(base.where(AnkiCard.state == L.REVIEW, AnkiCard.due_at < end).order_by(AnkiCard.due_at).limit(200)).all()
    left = max(0, d.new_per_day - _limits(db, user, None, tz, now).get(d.id, 0))
    new = db.scalars(base.where(AnkiCard.state == L.NEW).order_by(AnkiCard.id).limit(left)).all() if left else []
    return dict(deck=dict(id=d.id, name=d.name), learn=[_card(c, now) for c in learn], review=[_card(c, now) for c in rev],
                new=[_card(c, now) for c in new])


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=4)


@router.post("/cards/{cid}/review")
def review(cid: int, body: ReviewIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _own_card(db, user, cid)
    now = utcnow()
    n = L.schedule(_sched(c), body.rating, now)
    if c.state == L.NEW and c.introduced_at is None:
        c.introduced_at = now
    for k in ("state", "step", "ivl", "ease", "reps", "lapses", "due_at"):
        setattr(c, k, n[k])
    db.add(AnkiReview(user_id=user.id, card_id=c.id, rating=body.rating, at=now))
    db.commit()
    return _card(c, now)


# ───────── کارت‌ها ─────────
class CardIn(BaseModel):
    deck_id: int
    front: str = Field(min_length=1, max_length=L.MAX_FIELD)
    back: str = Field("", max_length=L.MAX_FIELD)
    tags: str = Field("", max_length=200)


class CardPatch(BaseModel):
    front: str | None = Field(None, min_length=1, max_length=L.MAX_FIELD)
    back: str | None = Field(None, max_length=L.MAX_FIELD)
    tags: str | None = Field(None, max_length=200)
    deck_id: int | None = None


def _count(db, user):
    return db.scalar(select(func.count(AnkiCard.id)).where(AnkiCard.user_id == user.id))


@router.post("/cards", status_code=201)
def card_create(body: CardIn, user: User = Depends(dep), db: Session = Depends(get_db)):
    d = _deck(db, user, body.deck_id)
    front, back = body.front.strip(), body.back.strip()
    nums = L.cloze_numbers(front)
    if not front or (not back and not nums):
        raise HTTPException(422, "روی و پشت کارت لازم است (یا متن cloze مثل {{c1::پاسخ}})")
    if _count(db, user) + max(1, len(nums)) > MAX_CARDS_PER_USER:
        raise HTTPException(413, "سقف تعداد کارت‌ها پر شده است")
    made = []
    for n in (nums or [0]):
        c = AnkiCard(user_id=user.id, deck_id=d.id, kind="cloze" if nums else "basic", cloze_idx=n, front=front, back=back, tags=body.tags.strip())
        db.add(c); made.append(c)
    db.commit()
    return dict(created=len(made), cards=[_card(c) for c in made])


@router.get("/cards")
def cards(deck_id: int | None = None, q: str = Query("", max_length=100), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
          user: User = Depends(dep), db: Session = Depends(get_db)):
    cond = [AnkiCard.user_id == user.id]
    if deck_id:
        cond.append(AnkiCard.deck_id == deck_id)
    q = q.strip()
    if q:
        like = f"%{q.replace('%', '').replace('_', '')}%"
        cond.append(AnkiCard.front.like(like) | AnkiCard.back.like(like) | AnkiCard.tags.like(like))
    total = db.scalar(select(func.count(AnkiCard.id)).where(*cond))
    rows = db.scalars(select(AnkiCard).where(*cond).order_by(AnkiCard.id.desc()).limit(limit).offset(offset)).all()
    return dict(total=total, items=[_card(c) for c in rows])


@router.patch("/cards/{cid}")
def card_update(cid: int, body: CardPatch, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _own_card(db, user, cid)
    if body.deck_id is not None:
        c.deck_id = _deck(db, user, body.deck_id).id
    if body.front is not None:
        c.front = body.front.strip()
    if body.back is not None:
        c.back = body.back.strip()
    if body.tags is not None:
        c.tags = body.tags.strip()
    if not c.front:
        raise HTTPException(422, "روی کارت خالی است")
    db.commit()
    return _card(c)


@router.delete("/cards/{cid}", status_code=204)
def card_delete(cid: int, user: User = Depends(dep), db: Session = Depends(get_db)):
    c = _own_card(db, user, cid)
    db.execute(delete(AnkiReview).where(AnkiReview.card_id == c.id))
    db.delete(c); db.commit()


# ───────── ورود / خروج ─────────
@router.post("/import")
async def import_file(file: UploadFile = File(...), deck: str = Form("عمومی"),
                      user: User = Depends(dep), db: Session = Depends(get_db)):
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "حداکثر حجم فایل ۴۰ مگابایت است")
    deck = (deck or "عمومی").strip()[:80] or "عمومی"
    try:
        parsed, media = L.parse_upload(file.filename or "", raw, deck)
    except L.ImportError_ as e:
        raise HTTPException(422, str(e))
    if _count(db, user) + len(parsed) > MAX_CARDS_PER_USER:
        raise HTTPException(413, "سقف تعداد کارت‌ها پر شده است")
    cache, per = {}, {}
    now = utcnow()
    for p in parsed:
        d = _get_or_create_deck(db, user, p["deck"], cache)
        db.add(AnkiCard(user_id=user.id, deck_id=d.id, kind=p["kind"], cloze_idx=p["cloze_idx"], front=p["front"], back=p["back"],
                        tags=p["tags"], due_at=now))
        per[d.name] = per.get(d.name, 0) + 1
    db.commit()
    return dict(total=len(parsed), media_skipped=media, decks=[dict(name=k, count=v) for k, v in per.items()])


@router.get("/decks/{did}/export")
def export(did: int, fmt: str = Query("tsv", pattern="^(tsv|json)$"), user: User = Depends(dep), db: Session = Depends(get_db)):
    d = _deck(db, user, did)
    rows = db.scalars(select(AnkiCard).where(AnkiCard.user_id == user.id, AnkiCard.deck_id == d.id).order_by(AnkiCard.id)).all()
    seen, items = set(), []
    for c in rows:   # کارت‌های cloze از یک متن فقط یک‌بار صادر می‌شوند
        key = (c.front, c.back) if c.kind == "cloze" else None
        if key and key in seen:
            continue
        seen.add(key)
        items.append(dict(front=c.front, back=c.back, tags=c.tags))
    if fmt == "json":
        body, mt = json.dumps(dict(deck=d.name, cards=items), ensure_ascii=False, indent=1), "application/json"
    else:
        buf = io.StringIO()
        buf.write("#separator:tab\n#html:false\n")
        w = csv.writer(buf, delimiter="\t", lineterminator="\n")
        for i in items:
            w.writerow([i["front"], i["back"], i["tags"]])
        body, mt = buf.getvalue(), "text/tab-separated-values"
    return Response(body.encode("utf-8-sig" if fmt == "tsv" else "utf-8"), media_type=mt + "; charset=utf-8")


# ───────── آمار ─────────
@router.get("/stats")
def stats(tz: int = Query(0, ge=-840, le=840), user: User = Depends(dep), db: Session = Depends(get_db)):
    now = utcnow()
    start = L.day_start_utc(now, tz)
    by = dict(db.execute(select(AnkiCard.state, func.count(AnkiCard.id)).where(AnkiCard.user_id == user.id).group_by(AnkiCard.state)).all())
    mature = db.scalar(select(func.count(AnkiCard.id)).where(AnkiCard.user_id == user.id, AnkiCard.state == L.REVIEW, AnkiCard.ivl >= 21))
    days = []
    for i in range(6, -1, -1):
        a, b = start - timedelta(days=i), start - timedelta(days=i - 1)
        n = db.scalar(select(func.count(AnkiReview.id)).where(AnkiReview.user_id == user.id, AnkiReview.at >= a, AnkiReview.at < b))
        days.append(dict(date=(a - timedelta(minutes=tz)).strftime("%Y-%m-%d"), count=n))
    since = now - timedelta(days=30)
    tot = db.scalar(select(func.count(AnkiReview.id)).where(AnkiReview.user_id == user.id, AnkiReview.at >= since))
    ok = db.scalar(select(func.count(AnkiReview.id)).where(AnkiReview.user_id == user.id, AnkiReview.at >= since, AnkiReview.rating >= 2))
    return dict(total=sum(by.values()), new=by.get(L.NEW, 0), learning=by.get(L.LEARN, 0) + by.get(L.RELEARN, 0),
                young=by.get(L.REVIEW, 0) - mature, mature=mature, today=days[-1]["count"], days=days,
                retention=round(100 * ok / tot) if tot else None, reviews_30d=tot)
