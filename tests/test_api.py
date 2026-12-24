from fastapi.testclient import TestClient

from app.core.config import settings
from app.services.products import PRODUCTS_CACHE_KEY


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database": "healthy",
        "redis": "healthy",
        "instance_id": settings.instance_id,
        "component_id": settings.component_id,
        "database_node": "db-test",
    }
    assert response.headers["X-Request-ID"]


def test_products_endpoint(client: TestClient) -> None:
    first_response = client.get("/products")
    second_response = client.get("/products")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()
    assert len(first_response.json()) == 2
    assert first_response.json()[0] == {
        "id": 1,
        "name": "Test Keyboard",
        "description": "A keyboard for tests",
        "price": "19.99",
        "inventory_count": 10,
    }
    assert client.app.state.fake_redis.operations == [
        ("get", PRODUCTS_CACHE_KEY),
        ("setex", PRODUCTS_CACHE_KEY),
        ("get", PRODUCTS_CACHE_KEY),
    ]


def test_metrics_endpoint(client: TestClient) -> None:
    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "http_requests_total" in response.text
    assert "http_request_duration_seconds" in response.text
    assert "db_queries_total" in response.text
    assert "redis_operations_total" in response.text
    assert "redis_cache_hits_total" in response.text
    assert "python_info" in response.text


def test_deployment_endpoint(client: TestClient) -> None:
    response = client.get("/deployment")

    assert response.status_code == 200
    assert response.json() == {
        "app_version": settings.app_version,
        "deployment_id": settings.deployment_id,
        "git_commit": settings.git_commit,
        "environment": settings.environment,
        "instance_id": settings.instance_id,
        "component_id": settings.component_id,
    }


def test_supplied_request_id_is_preserved(client: TestClient) -> None:
    response = client.get("/orders", headers={"X-Request-ID": "portfolio-test-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "portfolio-test-123"


def test_orders_endpoint_starts_empty(client: TestClient) -> None:
    response = client.get("/orders")

    assert response.status_code == 200
    assert response.json() == []


def test_successful_checkout(client: TestClient) -> None:
    # Populate the cache first so the test also covers checkout invalidation.
    assert client.get("/products").status_code == 200

    response = client.post(
        "/checkout",
        json={
            "customer_email": "user@example.com",
            "items": [{"product_id": 1, "quantity": 2}],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["customer_email"] == "user@example.com"
    assert body["total_amount"] == "39.98"
    assert body["status"] == "created"
    assert body["id"] == 1
    assert body["created_at"]

    products = client.get("/products").json()
    assert products[0]["inventory_count"] == 8

    orders = client.get("/orders").json()
    assert len(orders) == 1
    assert orders[0]["id"] == body["id"]


def test_checkout_with_insufficient_inventory(client: TestClient) -> None:
    response = client.post(
        "/checkout",
        json={
            "customer_email": "user@example.com",
            "items": [{"product_id": 2, "quantity": 2}],
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Insufficient inventory for product 2"
    assert client.get("/orders").json() == []


def test_checkout_with_nonexistent_product(client: TestClient) -> None:
    response = client.post(
        "/checkout",
        json={
            "customer_email": "user@example.com",
            "items": [{"product_id": 999, "quantity": 1}],
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Products not found: 999"
    assert client.get("/orders").json() == []


def test_liveness_does_not_probe_dependencies(client) -> None:
    response = client.get("/live")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
