from sqlalchemy import text

from app.db.base import Base
from app.db.session import database_router, engine
from app.models import Order, Product  # noqa: F401 - registers model metadata
from app.services.seed import seed_products


def initialize_rag_database() -> None:
    if engine.dialect.name != "postgresql":
        return
    from app.rag.repository import RagBase

    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    RagBase.metadata.create_all(bind=engine)


def initialize_database() -> None:
    for node in database_router.all_nodes():
        Base.metadata.create_all(bind=node.engine)
        with node.session_factory() as db:
            seed_products(db)
    initialize_rag_database()
