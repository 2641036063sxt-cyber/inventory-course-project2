"""FastAPI routes; all business data passes through the service layer."""

import logging

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import maintenance_mode
from backend.db import Base, engine, get_session
from backend.schemas import ProductInput, ProductOut, RecommendationOut
from backend.service import DuplicateSKUError, InventoryService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
Base.metadata.create_all(bind=engine)
app = FastAPI(title="Inventory Reorder Advisor")


def service(session: Session = Depends(get_session)) -> InventoryService:
    return InventoryService(session)


def require_writable() -> None:
    if maintenance_mode():
        raise HTTPException(status_code=503, detail="Maintenance in progress; writes are temporarily blocked")


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "maintenance_mode": maintenance_mode()}


@app.get("/products", response_model=list[ProductOut])
def list_products(inventory: InventoryService = Depends(service)):
    try:
        return inventory.list_products()
    except SQLAlchemyError:
        logger.exception("Database read failed")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")


@app.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: str, inventory: InventoryService = Depends(service)):
    try:
        product = inventory.get_product(product_id)
    except SQLAlchemyError:
        logger.exception("Database read failed")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@app.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_writable)])
def create_product(data: ProductInput, inventory: InventoryService = Depends(service)):
    try:
        product = inventory.create_product(data)
    except DuplicateSKUError:
        raise HTTPException(status_code=409, detail="SKU already exists")
    except SQLAlchemyError:
        logger.exception("Database write failed")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")
    logger.info("Created product %s", product.id)
    return product


@app.put("/products/{product_id}", response_model=ProductOut, dependencies=[Depends(require_writable)])
def update_product(product_id: str, data: ProductInput, inventory: InventoryService = Depends(service)):
    try:
        product = inventory.get_product(product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return inventory.update_product(product, data)
    except DuplicateSKUError:
        raise HTTPException(status_code=409, detail="SKU already exists")
    except SQLAlchemyError:
        logger.exception("Database write failed")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")


@app.get("/recommendations", response_model=list[RecommendationOut])
def recommendations(only_needed: bool = False, inventory: InventoryService = Depends(service)):
    try:
        return inventory.recommendations(only_needed)
    except SQLAlchemyError:
        logger.exception("Recommendation read failed")
        raise HTTPException(status_code=503, detail="Database temporarily unavailable")
