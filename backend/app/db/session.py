from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db.models import Base, Document

settings.uploads.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{settings.db_path}", connect_args={"check_same_thread": False, "timeout": 30})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _pragmas(conn, _):
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")


def init_db() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts "
            "USING fts5(text, document_id UNINDEXED, page_no UNINDEXED, tokenize='porter unicode61')"
        ))
    with session() as s:  # anything mid-flight when the server stopped did not finish
        for d in s.query(Document).filter(Document.status.in_(["queued", "processing"])):
            d.status, d.error = "failed", "Processing was interrupted. Press Retry to run it again."


@contextmanager
def session() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()


def get_db() -> Iterator[Session]:
    with session() as s:
        yield s
