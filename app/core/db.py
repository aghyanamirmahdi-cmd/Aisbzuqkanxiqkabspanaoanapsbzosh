import os
from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


def utcnow() -> datetime:
    """زمان UTC بدون tzinfo (همه ستون‌ها naive-UTC هستند)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_url(u: str) -> str:
    if u.startswith("postgres://"):
        return "postgresql+psycopg://" + u[len("postgres://"):]
    if u.startswith("postgresql://"):
        return "postgresql+psycopg://" + u[len("postgresql://"):]
    return u


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    url = normalize_url(url)
    if url.startswith("sqlite"):
        if ":memory:" in url or url.endswith("://"):
            return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
        return create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


_engine = None
_Session = None


def init_engine(url: str | None = None):
    global _engine, _Session
    _engine = make_engine(url or os.environ["DATABASE_URL"])
    _Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine():
    return _engine


def SessionLocal():
    return _Session()


def get_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()
