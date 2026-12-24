from collections.abc import Generator

from sqlalchemy.orm import Session

from app.db.routing import (
    database_router,
    get_read_db,
    get_write_db,
    write_database_node,
)

# Compatibility exports used by the RAG repository and existing tests.
engine = write_database_node.engine
SessionLocal = write_database_node.session_factory


def get_db() -> Generator[Session, None, None]:
    yield from get_write_db()


__all__ = [
    "SessionLocal",
    "database_router",
    "engine",
    "get_db",
    "get_read_db",
    "get_write_db",
]
