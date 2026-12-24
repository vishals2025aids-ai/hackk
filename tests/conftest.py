from collections.abc import Generator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.redis import get_redis_client
from app.db.session import get_db, get_read_db, get_write_db
from app.incidents.manager import incident_manager
from app.main import create_app
from app.models.product import Product
from app.observability.logging import recent_log_store


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.operations: list[tuple[str, str | None]] = []

    def ping(self) -> bool:
        self.operations.append(("ping", None))
        return True

    def get(self, key: str) -> str | None:
        self.operations.append(("get", key))
        return self.values.get(key)

    def setex(self, key: str, _: int, value: str) -> bool:
        self.operations.append(("setex", key))
        self.values[key] = value
        return True

    def delete(self, key: str) -> int:
        self.operations.append(("delete", key))
        return int(self.values.pop(key, None) is not None)


@pytest.fixture(autouse=True)
def reset_incident_state() -> Generator[None, None, None]:
    incident_manager.reset()
    recent_log_store.clear()
    yield
    incident_manager.reset()
    recent_log_store.clear()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    with testing_session() as db:
        db.add_all(
            [
                Product(
                    id=1,
                    name="Test Keyboard",
                    description="A keyboard for tests",
                    price=Decimal("19.99"),
                    inventory_count=10,
                ),
                Product(
                    id=2,
                    name="Test Mouse",
                    description="A mouse for tests",
                    price=Decimal("9.50"),
                    inventory_count=1,
                ),
            ]
        )
        db.commit()

    fake_redis = FakeRedis()
    application = create_app(run_startup=False)
    application.state.fake_redis = fake_redis

    def override_get_db() -> Generator[Session, None, None]:
        db = testing_session()
        db.info["database_node"] = "db-test"
        try:
            yield db
        finally:
            db.close()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_read_db] = override_get_db
    application.dependency_overrides[get_write_db] = override_get_db
    application.dependency_overrides[get_redis_client] = lambda: fake_redis

    with TestClient(application) as test_client:
        yield test_client

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
