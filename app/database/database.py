"""SQLAlchemy database engine and session configuration (SQLite & Supabase PostgreSQL)."""

from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base, Session
from app.config import get_settings

settings = get_settings()


def normalize_database_url(url: str) -> str:
    """Normalizes postgres:// scheme to postgresql:// for SQLAlchemy 2.x compatibility."""
    clean = (url or "").strip()
    if clean.startswith("postgres://"):
        return "postgresql://" + clean[len("postgres://"):]
    return clean


DATABASE_URL = normalize_database_url(settings.DATABASE_URL)
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine_kwargs = {
    "echo": settings.DEBUG,
    "pool_pre_ping": True,
}
if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs["pool_recycle"] = 300
    engine_kwargs["pool_size"] = 5
    engine_kwargs["max_overflow"] = 10

engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency to provide a transactional database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Initialize all registered database tables."""
    # Ensure all ORM models are imported before create_all
    import app.database.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
