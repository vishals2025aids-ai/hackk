import json
import logging

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product
from app.observability.logging import log_event
from app.observability.redis import (
    observe_redis_operation,
    record_cache_hit,
    record_cache_miss,
)
from app.schemas.product import ProductResponse

PRODUCTS_CACHE_KEY = "products:all"
PRODUCTS_CACHE_NAME = "products"


def _query_products(db: Session) -> list[ProductResponse]:
    products = db.scalars(select(Product).order_by(Product.id)).all()
    return [ProductResponse.model_validate(product) for product in products]


def get_products(
    db: Session,
    redis_client: Redis,
    cache_ttl_seconds: int,
) -> list[ProductResponse]:
    try:
        cached_products = observe_redis_operation(
            "get",
            redis_client.get,
            PRODUCTS_CACHE_KEY,
        )
    except RedisError:
        log_event(
            logging.WARNING,
            "redis_fallback_to_database",
            cache=PRODUCTS_CACHE_NAME,
        )
        return _query_products(db)

    if cached_products is not None:
        record_cache_hit(PRODUCTS_CACHE_NAME)
        return [ProductResponse.model_validate(product) for product in json.loads(cached_products)]

    record_cache_miss(PRODUCTS_CACHE_NAME)
    response = _query_products(db)
    try:
        observe_redis_operation(
            "setex",
            redis_client.setex,
            PRODUCTS_CACHE_KEY,
            cache_ttl_seconds,
            json.dumps([product.model_dump(mode="json") for product in response]),
        )
    except RedisError:
        log_event(
            logging.WARNING,
            "redis_cache_write_skipped",
            cache=PRODUCTS_CACHE_NAME,
        )
    return response
