from pydantic import BaseModel, EmailStr, Field


class CheckoutItem(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0)


class CheckoutRequest(BaseModel):
    customer_email: EmailStr
    items: list[CheckoutItem] = Field(min_length=1)
