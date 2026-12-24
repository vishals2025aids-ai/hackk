from collections import defaultdict
from decimal import Decimal

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.product import Product
from app.observability.redis import observe_redis_operation
from app.schemas.checkout import CheckoutRequest
from app.schemas.order import OrderResponse
from app.services.products import PRODUCTS_CACHE_KEY


class ProductNotFoundError(Exception):
    pass


class InsufficientInventoryError(Exception):
    pass


def checkout(
    db: Session,
    redis_client: Redis,
    request: CheckoutRequest,
) -> OrderResponse:
    quantities: dict[int, int] = defaultdict(int)
    for item in request.items:
        quantities[item.product_id] += item.quantity

    try:
        products = db.scalars(
            select(Product).where(Product.id.in_(quantities)).order_by(Product.id).with_for_update()
        ).all()
        products_by_id = {product.id: product for product in products}

        missing_ids = sorted(set(quantities) - set(products_by_id))
        if missing_ids:
            raise ProductNotFoundError(f"Products not found: {', '.join(map(str, missing_ids))}")

        for product_id, quantity in quantities.items():
            product = products_by_id[product_id]
            if product.inventory_count < quantity:
                raise InsufficientInventoryError(f"Insufficient inventory for product {product_id}")

        total = sum(
            (
                products_by_id[product_id].price * quantity
                for product_id, quantity in quantities.items()
            ),
            start=Decimal("0.00"),
        )

        for product_id, quantity in quantities.items():
            products_by_id[product_id].inventory_count -= quantity

        order = Order(
            customer_email=str(request.customer_email),
            total_amount=total,
            status="created",
        )
        db.add(order)
        db.flush()

        # Invalidate before commit so a Redis failure can still roll back the checkout.
        observe_redis_operation("delete", redis_client.delete, PRODUCTS_CACHE_KEY)
        db.commit()
        db.refresh(order)
        return OrderResponse.model_validate(order)
    except Exception:
        db.rollback()
        raise
