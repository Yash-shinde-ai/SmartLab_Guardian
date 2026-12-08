from pathlib import Path

from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATABASE_URL


class Base(DeclarativeBase):
    pass


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
SCHEMA_HEADS = frozenset(ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic")).get_heads())


def get_db():
    """Yield a database session and guarantee rollback on unhandled exceptions."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def commit_with_rollback(db: Session) -> None:
    """Commit the active transaction, rolling back cleanly if SQLAlchemy raises."""
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def require_current_schema(db: Session) -> str:
    current = frozenset(MigrationContext.configure(db.connection()).get_current_heads())
    if current != SCHEMA_HEADS:
        raise RuntimeError("Database schema does not match the application. Run Alembic upgrade head.")
    return ", ".join(sorted(current))
