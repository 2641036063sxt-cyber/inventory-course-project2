"""Load synthetic demonstration data once; never overwrite existing records."""

from sqlalchemy import select

from backend.db import Base, SessionLocal, engine
from backend.models import Product

SEED = [
    ("PEN-BLUE", "Blue pens", 12, 4.0, 3, 5),
    ("NOTE-A5", "A5 notebooks", 40, 2.0, 5, 6),
    ("TAPE-CLR", "Clear tape", 4, 1.5, 4, 2),
]


def main() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        for sku, name, on_hand, demand, lead, safety in SEED:
            if session.scalar(select(Product).where(Product.sku == sku)) is None:
                session.add(Product(sku=sku, name=name, on_hand=on_hand, daily_demand=demand, lead_days=lead, safety_stock=safety))


if __name__ == "__main__":
    main()
