import os
from uuid import uuid4

import httpx
import pytest
from prometheus_client.parser import text_string_to_metric_families
from redis import Redis
from sqlalchemy import select

from app.core.config import settings
from app.db.routing import database_router
from app.models.order import Order
from app.services.products import PRODUCTS_CACHE_KEY

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_DISTRIBUTED_INTEGRATION_TESTS", "").lower() != "true",
        reason="requires the running distributed Docker Compose stack",
    ),
]

NGINX_URL = "http://nginx:8080"
API_URLS = {
    "api-1": "http://api-1:8000",
    "api-2": "http://api-2:8000",
}


def _sample_value(api_url: str, metric_name: str, labels: dict[str, str]) -> float:
    metrics = httpx.get(f"{api_url}/metrics", timeout=10).text
    for family in text_string_to_metric_families(metrics):
        for sample in family.samples:
            if sample.name == metric_name and all(
                sample.labels.get(key) == value for key, value in labels.items()
            ):
                return float(sample.value)
    return 0.0


def test_all_components_are_healthy_and_nginx_reaches_both_apis() -> None:
    response = httpx.get(f"{NGINX_URL}/components/health", timeout=10)

    assert response.status_code == 200
    assert response.json()["components"] == {
        "api-1": "healthy",
        "api-2": "healthy",
        "db-1": "healthy",
        "db-2": "healthy",
        "db-3": "healthy",
        "redis-1": "healthy",
    }

    reached = {
        httpx.get(f"{NGINX_URL}/products", timeout=10).headers["X-Instance-ID"] for _ in range(8)
    }
    assert reached == {"api-1", "api-2"}


def test_redis_cache_is_shared_by_both_api_instances() -> None:
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    redis_client.delete(PRODUCTS_CACHE_KEY)
    before = _sample_value(
        API_URLS["api-2"],
        "redis_cache_hits_total",
        {"component_id": "api-2", "redis_node": "redis-1", "cache": "products"},
    )

    assert httpx.get(f"{API_URLS['api-1']}/products", timeout=10).status_code == 200
    assert redis_client.get(PRODUCTS_CACHE_KEY) is not None
    assert httpx.get(f"{API_URLS['api-2']}/products", timeout=10).status_code == 200

    after = _sample_value(
        API_URLS["api-2"],
        "redis_cache_hits_total",
        {"component_id": "api-2", "redis_node": "redis-1", "cache": "products"},
    )
    assert after == before + 1


def test_reads_round_robin_and_writes_stay_on_db_1() -> None:
    def labels(node: str) -> dict[str, str]:
        return {
            "component_id": "api-1",
            "database_node": node,
            "operation": "SELECT",
        }

    before = {
        node: _sample_value(API_URLS["api-1"], "db_queries_total", labels(node))
        for node in ("db-2", "db-3")
    }

    assert httpx.get(f"{API_URLS['api-1']}/orders", timeout=10).status_code == 200
    assert httpx.get(f"{API_URLS['api-1']}/orders", timeout=10).status_code == 200

    after = {
        node: _sample_value(API_URLS["api-1"], "db_queries_total", labels(node))
        for node in ("db-2", "db-3")
    }
    assert {node: after[node] - before[node] for node in after} == {"db-2": 1, "db-3": 1}

    email = f"distributed-{uuid4()}@example.com"
    checkout = httpx.post(
        f"{API_URLS['api-1']}/checkout",
        json={"customer_email": email, "items": [{"product_id": 1, "quantity": 1}]},
        timeout=10,
    )
    assert checkout.status_code == 201

    presence = {}
    for node in database_router.all_nodes():
        with node.session_factory() as db:
            presence[node.node_id] = (
                db.scalar(select(Order.id).where(Order.customer_email == email)) is not None
            )
    assert presence == {"db-1": True, "db-2": False, "db-3": False}
