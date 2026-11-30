"""Portable, typed, single-table backup and verified restore."""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import Base, make_engine
from backend.models import Product
from backend.rules import recommend_reorder


def snapshot(session: Session) -> list[dict]:
    records = []
    for product in session.scalars(select(Product).order_by(Product.id)):
        moment = product.updated_at
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        decision = recommend_reorder(product.on_hand, product.daily_demand, product.lead_days, product.safety_stock)
        records.append({
            "id": product.id, "sku": product.sku, "name": product.name,
            "on_hand": product.on_hand, "daily_demand": product.daily_demand,
            "lead_days": product.lead_days, "safety_stock": product.safety_stock,
            "updated_at": moment.astimezone(timezone.utc).isoformat(),
            "recommendation": decision.__dict__,
        })
    return records


def digest(records: list[dict]) -> str:
    payload = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_backup(source_url: str, source_id: str, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(source_url)
    try:
        with Session(engine) as session:
            records = snapshot(session)
    finally:
        engine.dispose()
    manifest = {
        "format_version": 1, "source_id": source_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "record_count": len(records), "sha256": digest(records), "records": records,
    }
    path = backup_dir / f"inventory-{source_id}-{uuid4().hex}.json"
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    return path


def read_backup(path: Path, expected_source: str | None = None) -> dict:
    if not path.is_file():
        raise ValueError("Backup file is missing")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        records = manifest["records"]
        if manifest["format_version"] != 1 or manifest["record_count"] != len(records):
            raise ValueError("Invalid backup format or count")
        if manifest["sha256"] != digest(records):
            raise ValueError("Backup checksum does not match")
        if expected_source and manifest["source_id"] != expected_source:
            raise ValueError("Backup belongs to a different source")
        for record in records:
            expected = recommend_reorder(record["on_hand"], record["daily_demand"], record["lead_days"], record["safety_stock"])
            if expected.__dict__ != record["recommendation"]:
                raise ValueError("Backup decision results are inconsistent")
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Backup file is invalid") from exc
    return manifest


def restore_backup(path: Path, target_url: str, expected_source: str | None = None) -> dict:
    manifest = read_backup(path, expected_source)
    engine = make_engine(target_url)
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            if session.scalar(select(Product.id).limit(1)) is not None:
                raise ValueError("Target database already contains application data")
            for record in manifest["records"]:
                session.add(Product(**{
                    key: (datetime.fromisoformat(value) if key == "updated_at" else value)
                    for key, value in record.items() if key != "recommendation"
                }))
            session.commit()
            restored = snapshot(session)
            if restored != manifest["records"]:
                raise ValueError("Restored content or rule results differ from backup")
            probe = Product(sku=f"PROBE-{uuid4().hex[:12]}", name="Write probe", on_hand=0, daily_demand=0, lead_days=0, safety_stock=0)
            session.add(probe)
            session.commit()
            if probe.id in {row["id"] for row in restored}:
                raise ValueError("New identifier collided with restored data")
            session.delete(probe)
            session.commit()
            if snapshot(session) != manifest["records"]:
                raise ValueError("Write probe changed restored application data")
        return {"record_count": len(restored), "sha256": manifest["sha256"]}
    finally:
        engine.dispose()


def verify_restored_backup(path: Path, target_url: str, expected_source: str | None = None) -> dict:
    """Check a completed trial restore after interruption without writing twice."""
    manifest = read_backup(path, expected_source)
    engine = make_engine(target_url)
    try:
        with Session(engine) as session:
            if snapshot(session) != manifest["records"]:
                raise ValueError("Existing trial target differs from the verified backup")
        return {"record_count": manifest["record_count"], "sha256": manifest["sha256"]}
    finally:
        engine.dispose()
