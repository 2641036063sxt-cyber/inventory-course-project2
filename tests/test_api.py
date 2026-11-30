from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db import Base, get_session
from backend.models import Product


def test_api_request_processing_database_response(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    from backend.main import app

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)

    def isolated_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = isolated_session
    try:
        with TestClient(app) as client:
            response = client.post("/products", json={
                "sku": "PEN-BLUE", "name": "Blue pens", "on_hand": 12,
                "daily_demand": 4, "lead_days": 3, "safety_stock": 5,
            })
            assert response.status_code == 201
            product_id = response.json()["id"]
            advice = client.get("/recommendations?only_needed=true")
            assert advice.status_code == 200
            assert advice.json()[0]["order_quantity"] == 33
            assert advice.json()[0]["product"]["id"] == product_id
            with Session(engine) as session:
                assert session.scalar(select(Product).where(Product.id == product_id)).sku == "PEN-BLUE"
            assert client.post("/products", json={
                "sku": "PEN-BLUE", "name": "Duplicate", "on_hand": 1,
                "daily_demand": 1, "lead_days": 1, "safety_stock": 1,
            }).status_code == 409
            monkeypatch.setenv("MAINTENANCE_MODE", "true")
            assert client.post("/products", json={
                "sku": "BLOCKED", "name": "Blocked", "on_hand": 1,
                "daily_demand": 1, "lead_days": 1, "safety_stock": 1,
            }).status_code == 503
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
