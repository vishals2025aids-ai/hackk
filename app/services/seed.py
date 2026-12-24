from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product

SAMPLE_PRODUCTS = [
    ("Mechanical Keyboard", "Compact mechanical keyboard with tactile switches", "89.99", 40),
    ("Wireless Mouse", "Ergonomic wireless mouse", "39.50", 65),
    ("USB-C Hub", "Seven-port USB-C connectivity hub", "54.00", 35),
    ("Laptop Stand", "Adjustable aluminum laptop stand", "42.75", 30),
    ("Webcam", "1080p USB webcam with privacy cover", "69.99", 25),
    ("Desk Lamp", "Dimmable LED desk lamp", "34.95", 45),
    ("Noise-Canceling Headphones", "Over-ear Bluetooth headphones", "149.00", 20),
    ("Microphone", "USB condenser microphone", "79.99", 18),
    ("Monitor Arm", "Single-monitor gas spring arm", "64.50", 22),
    ("Desk Mat", "Large water-resistant desk mat", "24.99", 80),
    ("Portable SSD", "One-terabyte USB-C solid-state drive", "109.00", 28),
    ("Charging Cable", "Two-meter braided USB-C cable", "14.99", 120),
    ("GaN Charger", "Sixty-five-watt compact wall charger", "49.99", 55),
    ("Bluetooth Speaker", "Portable water-resistant speaker", "59.00", 32),
    ("Smart Plug", "Wi-Fi enabled smart outlet", "19.50", 75),
    ("Cable Organizer", "Silicone desktop cable organizer", "11.99", 100),
    ("Screen Cleaning Kit", "Alcohol-free screen cleaning set", "16.25", 90),
    ("Notebook", "Hardcover dotted notebook", "18.00", 70),
    ("Insulated Bottle", "Stainless steel insulated bottle", "29.95", 50),
    ("Backpack", "Water-resistant commuter laptop backpack", "74.99", 26),
]


def seed_products(db: Session) -> None:
    existing_names = set(db.scalars(select(Product.name)).all())
    new_products = [
        Product(
            name=name,
            description=description,
            price=Decimal(price),
            inventory_count=inventory_count,
        )
        for name, description, price, inventory_count in SAMPLE_PRODUCTS
        if name not in existing_names
    ]
    if new_products:
        db.add_all(new_products)
        db.commit()
