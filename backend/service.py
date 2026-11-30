"""Domain service with meaningful object-oriented behaviour."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import Product, utc_now
from backend.rules import recommend_reorder
from backend.schemas import ProductInput, RecommendationOut


class DuplicateSKUError(Exception):
    pass


class InventoryService:
    def __init__(self, session: Session):
        self.session = session

    def list_products(self) -> list[Product]:
        return list(self.session.scalars(select(Product).order_by(Product.sku)))

    def get_product(self, product_id: str) -> Product | None:
        return self.session.get(Product, product_id)

    def create_product(self, data: ProductInput) -> Product:
        product = Product(**data.model_dump())
        self.session.add(product)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise DuplicateSKUError from exc
        self.session.refresh(product)
        return product

    def update_product(self, product: Product, data: ProductInput) -> Product:
        for key, value in data.model_dump().items():
            setattr(product, key, value)
        product.updated_at = utc_now()
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise DuplicateSKUError from exc
        self.session.refresh(product)
        return product

    def recommendations(self, only_needed: bool = False) -> list[RecommendationOut]:
        result = []
        for product in self.list_products():
            rule = recommend_reorder(product.on_hand, product.daily_demand, product.lead_days, product.safety_stock)
            if not only_needed or rule.needs_reorder:
                result.append(RecommendationOut(product=product, **rule.__dict__))
        return result
