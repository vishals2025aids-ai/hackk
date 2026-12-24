from sqlalchemy import select
from sqlalchemy.orm import Session

from app.incidents.injectors import inject_slow_database
from app.models.order import Order
from app.schemas.order import OrderResponse


def list_orders(db: Session) -> list[OrderResponse]:
    inject_slow_database(db)
    orders = db.scalars(select(Order).order_by(Order.created_at.desc(), Order.id.desc())).all()
    return [OrderResponse.model_validate(order) for order in orders]
