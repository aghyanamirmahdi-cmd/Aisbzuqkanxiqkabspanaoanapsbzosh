from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, Integer, String, Text, DateTime, select
from sqlalchemy.orm import Mapped, Session, mapped_column
from app.core.db import Base, get_db, utcnow
from app.modules.access import require_module
from app.users.models import User

INTERVALS = [0, 1, 2, 4, 8, 16]  # روز، برای جعبه ۰..۵ لایتنر


class Flashcard(Base):
    __tablename__ = "flashcards"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    deck: Mapped[str] = mapped_column(String(80), default="عمومی")
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    box: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class CardIn(BaseModel):
    deck: str = Field("عمومی", max_length=80)
    front: str = Field(min_length=1, max_length=2000)
    back: str = Field(min_length=1, max_length=2000)


class ReviewIn(BaseModel):
    correct: bool


router = APIRouter(prefix="/api/m/study", tags=["study"])


def _d(c: Flashcard):
    return dict(id=c.id, deck=c.deck, front=c.front, back=c.back, box=c.box, due_at=c.due_at.isoformat())


def _own(db, user, cid) -> Flashcard:
    c = db.scalar(select(Flashcard).where(Flashcard.id == cid, Flashcard.user_id == user.id))
    if not c:
        raise HTTPException(404, "کارت یافت نشد")
    return c


@router.get("/cards")
def cards(user: User = Depends(require_module("study")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Flashcard).where(Flashcard.user_id == user.id).order_by(Flashcard.id.desc()).limit(500)).all()
    return [_d(c) for c in rows]


@router.get("/due")
def due(user: User = Depends(require_module("study")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Flashcard).where(Flashcard.user_id == user.id, Flashcard.due_at <= utcnow())
                      .order_by(Flashcard.due_at).limit(50)).all()
    return [_d(c) for c in rows]


@router.post("/cards", status_code=201)
def create(body: CardIn, user: User = Depends(require_module("study")), db: Session = Depends(get_db)):
    c = Flashcard(user_id=user.id, **body.model_dump())
    db.add(c); db.commit()
    return _d(c)


@router.post("/cards/{cid}/review")
def review(cid: int, body: ReviewIn, user: User = Depends(require_module("study")), db: Session = Depends(get_db)):
    c = _own(db, user, cid)
    c.box = min(c.box + 1, 5) if body.correct else 0
    c.due_at = utcnow() + timedelta(days=INTERVALS[c.box])
    db.commit()
    return _d(c)


@router.delete("/cards/{cid}", status_code=204)
def delete(cid: int, user: User = Depends(require_module("study")), db: Session = Depends(get_db)):
    db.delete(_own(db, user, cid)); db.commit()
