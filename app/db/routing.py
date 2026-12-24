from collections.abc import Generator, Sequence
from dataclasses import dataclass
from threading import Lock

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.observability.database import instrument_database


@dataclass(frozen=True)
class DatabaseNode:
    node_id: str
    engine: Engine
    session_factory: sessionmaker[Session]


class DatabaseRouter:
    """Routes writes to one node and reads across a fixed round-robin node list."""

    def __init__(self, write_node: DatabaseNode, read_nodes: Sequence[DatabaseNode]) -> None:
        if not read_nodes:
            raise ValueError("At least one read database node is required")
        self.write_node = write_node
        self.read_nodes = tuple(read_nodes)
        self._read_index = 0
        self._lock = Lock()

    def get_write_database(self) -> DatabaseNode:
        return self.write_node

    def get_read_database(self) -> DatabaseNode:
        with self._lock:
            node = self.read_nodes[self._read_index % len(self.read_nodes)]
            self._read_index += 1
        return node

    def all_nodes(self) -> tuple[DatabaseNode, ...]:
        unique_nodes: dict[str, DatabaseNode] = {self.write_node.node_id: self.write_node}
        unique_nodes.update({node.node_id: node for node in self.read_nodes})
        return tuple(unique_nodes.values())


def _create_node(node_id: str, database_url: str) -> DatabaseNode:
    engine = create_engine(database_url, pool_pre_ping=True)
    instrument_database(engine, database_node=node_id)
    return DatabaseNode(
        node_id=node_id,
        engine=engine,
        session_factory=sessionmaker(bind=engine, expire_on_commit=False),
    )


write_database_node = _create_node(settings.write_database_node_id, settings.database_url)

if settings.read_database_url_1 and settings.read_database_url_2:
    read_database_nodes = (
        _create_node(settings.read_database_node_1_id, settings.read_database_url_1),
        _create_node(settings.read_database_node_2_id, settings.read_database_url_2),
    )
else:
    # Single-node fallback keeps local unit tests and non-Compose development simple.
    read_database_nodes = (write_database_node,)

database_router = DatabaseRouter(write_database_node, read_database_nodes)


def get_write_database() -> DatabaseNode:
    return database_router.get_write_database()


def get_read_database() -> DatabaseNode:
    return database_router.get_read_database()


def _session_for(node: DatabaseNode) -> Generator[Session, None, None]:
    session = node.session_factory()
    session.info["database_node"] = node.node_id
    try:
        yield session
    finally:
        session.close()


def get_write_db() -> Generator[Session, None, None]:
    yield from _session_for(get_write_database())


def get_read_db() -> Generator[Session, None, None]:
    yield from _session_for(get_read_database())
