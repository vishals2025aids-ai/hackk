from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.routing import DatabaseNode, DatabaseRouter
from app.observability.database import instrument_database
from app.observability.logging import recent_log_store


def _node(node_id: str) -> DatabaseNode:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    return DatabaseNode(
        node_id=node_id,
        engine=engine,
        session_factory=sessionmaker(bind=engine, expire_on_commit=False),
    )


def test_database_router_keeps_writes_primary_and_round_robins_reads() -> None:
    write_node = _node("db-1")
    read_node_1 = _node("db-2")
    read_node_2 = _node("db-3")
    router = DatabaseRouter(write_node, [read_node_1, read_node_2])

    assert router.get_write_database().node_id == "db-1"
    assert [router.get_read_database().node_id for _ in range(4)] == [
        "db-2",
        "db-3",
        "db-2",
        "db-3",
    ]
    assert [node.node_id for node in router.all_nodes()] == ["db-1", "db-2", "db-3"]

    for node in router.all_nodes():
        node.engine.dispose()


def test_database_node_identity_appears_in_logs_and_metrics() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    instrument_database(engine, database_node="db-telemetry-test")

    with Session(engine) as db:
        db.execute(text("SELECT 1"))

    completed = [
        event
        for event in recent_log_store.snapshot()
        if event.get("message") == "db_query_completed"
        and event.get("database_node") == "db-telemetry-test"
    ]
    assert completed
    assert completed[-1]["component_id"] == settings.component_id

    from prometheus_client import generate_latest

    metrics = generate_latest().decode()
    assert 'database_node="db-telemetry-test"' in metrics
    assert f'component_id="{settings.component_id}"' in metrics
    engine.dispose()


def test_instance_identity_is_exposed_in_response_headers(client) -> None:
    response = client.get("/products")

    assert response.headers["X-Instance-ID"] == settings.instance_id
    assert response.headers["X-Component-ID"] == settings.component_id
