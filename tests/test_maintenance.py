import asyncio
import json

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db import Base
from backend.models import Product
from maintenance.backup import create_backup, read_backup, restore_backup, snapshot
from maintenance.controller import Settings, needs_replacement, resolve_creation, write_json
from maintenance.provider import RenderClient


def test_backup_missing_or_corrupt(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        read_backup(tmp_path / "absent.json")
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"format_version": 1, "source_id": "source", "record_count": 0, "sha256": "incorrect", "records": []}))
    with pytest.raises(ValueError, match="checksum"):
        read_backup(path)


def test_backup_restores_current_records_and_rule(tmp_path):
    source_url = f"sqlite:///{tmp_path / 'source.db'}"
    target_url = f"sqlite:///{tmp_path / 'target.db'}"
    engine = create_engine(source_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        product = Product(sku="PEN", name="Pens", on_hand=12, daily_demand=4, lead_days=3, safety_stock=5)
        session.add(product)
        session.commit()
        product.on_hand = 9  # Change after the original data was loaded.
        session.commit()
    engine.dispose()
    path = create_backup(source_url, "source-id", tmp_path / "backups")
    outcome = restore_backup(path, target_url, "source-id")
    assert outcome["record_count"] == 1
    target = create_engine(target_url)
    with Session(target) as session:
        records = snapshot(session)
        assert records[0]["on_hand"] == 9
        assert records[0]["recommendation"]["order_quantity"] == 36
    target.dispose()


def test_interrupted_creation_reuses_exact_resource():
    state = {"stage": "create_pending", "target_name": "inventory-run-abc", "owner_id": "owner"}
    matches = [{"id": "new-instance", "name": "inventory-run-abc", "owner": {"id": "owner"}}]
    assert resolve_creation(state, matches) == "new-instance"
    assert resolve_creation({**state, "target_id": "recorded-instance"}, []) == "recorded-instance"
    with pytest.raises(ValueError, match="uncertain"):
        resolve_creation(state, [])


def test_temporary_provider_error_is_retried():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"id": "source", "status": "available"})

    async def run():
        async with RenderClient("fake-token", transport=httpx.MockTransport(handler)) as client:
            return await client.get_postgres("source")

    assert asyncio.run(run())["status"] == "available"
    assert calls == 2


def test_create_timeout_does_not_send_second_request():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("outcome uncertain")

    async def run():
        async with RenderClient("fake-token", transport=httpx.MockTransport(handler)) as client:
            await client.create_postgres(name="inventory-test", owner_id="owner", region="frankfurt", version="17", plan="free")

    with pytest.raises(Exception, match="timed out"):
        asyncio.run(run())
    assert calls == 1


def test_failure_or_empty_data_never_triggers_replacement():
    assert not needs_replacement({"status": "unavailable", "expiresAt": "2020-01-01T00:00:00Z"}, 7)
    assert not needs_replacement({"status": "available"}, 7)


def test_scheduled_check_monitors_new_instance_after_completion(tmp_path, monkeypatch):
    from maintenance import cli

    seen = []

    class FakeProvider:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def get_postgres(self, postgres_id):
            seen.append(postgres_id)
            return {"status": "available", "expiresAt": None}

    monkeypatch.setattr(cli, "RenderClient", lambda token: FakeProvider())
    write_json(tmp_path / "run.json", {"stage": "complete", "active_instance_id": "new-instance"})
    settings = Settings("token", "owner", "backend", "https://example.onrender.com", "frankfurt", "17", "free", tmp_path, tmp_path)
    asyncio.run(cli.scheduled_check(settings, tmp_path))
    assert seen == ["new-instance"]
