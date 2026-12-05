import logging
import time

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

log = logging.getLogger("api.db")

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=10)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    with SessionLocal() as session:
        yield session


def init_db(timeout_s: float = 60) -> None:
    """Create the schema, retrying while Postgres is still starting."""
    from . import models  # noqa: F401  (registers the tables)

    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with engine.begin() as conn:
                # Serialise create_all across replicas starting at the same time.
                conn.execute(text("SELECT pg_advisory_xact_lock(90000)"))
                Base.metadata.create_all(conn)
            return
        except Exception as exc:  # noqa: BLE001
            if time.monotonic() > deadline:
                raise
            log.warning("database not ready (%s), retrying", exc.__class__.__name__)
            time.sleep(2)
