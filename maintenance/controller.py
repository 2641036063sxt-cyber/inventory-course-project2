"""Resumable, authorised Render free-tier database replacement."""

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.db import make_engine
from backend.models import Product
from maintenance.backup import create_backup, read_backup, restore_backup, verify_restored_backup
from maintenance.provider import ProviderError, RenderClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    token: str
    owner_id: str
    backend_id: str
    backend_url: str
    region: str
    version: str
    plan: str
    state_dir: Path
    backup_dir: Path

    @classmethod
    def from_env(cls):
        needed = ("RENDER_API_KEY", "RENDER_OWNER_ID", "RENDER_BACKEND_SERVICE_ID", "RENDER_SOURCE_POSTGRES_ID", "RENDER_BACKEND_URL")
        missing = [key for key in needed if not os.getenv(key) or os.getenv(key) == "replace-locally"]
        if missing:
            raise ValueError(f"Set these environment variables first: {', '.join(missing)}")
        return cls(
            token=os.environ["RENDER_API_KEY"], owner_id=os.environ["RENDER_OWNER_ID"],
            backend_id=os.environ["RENDER_BACKEND_SERVICE_ID"], backend_url=os.environ["RENDER_BACKEND_URL"].rstrip("/"),
            region=os.getenv("RENDER_REGION", "frankfurt"), version=os.getenv("RENDER_POSTGRES_VERSION", "17"),
            plan=os.getenv("RENDER_POSTGRES_PLAN", "free"),
            state_dir=Path(os.getenv("MAINTENANCE_STATE_DIR", "./maintenance_state")),
            backup_dir=Path(os.getenv("BACKUP_DIR", "./backups")),
        )


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def load_json(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def utc_date(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def needs_replacement(info: dict, lead_days: int, now: datetime | None = None) -> bool:
    """An unavailable database never triggers destructive replacement by itself."""
    if info.get("status") != "available" or not info.get("expiresAt"):
        return False
    now = now or datetime.now(timezone.utc)
    return (utc_date(info["expiresAt"]) - now).total_seconds() <= lead_days * 86400


def resolve_creation(state: dict, matches: list[dict]) -> str:
    """Resolve an interrupted create attempt without guessing or creating again."""
    if state.get("target_id"):
        return state["target_id"]
    if state.get("stage") != "create_pending":
        raise ValueError("No resource creation is pending")
    exact = [item for item in matches if item.get("name") == state["target_name"] and item.get("owner", {}).get("id") == state["owner_id"]]
    if len(exact) != 1:
        raise ValueError("Creation outcome uncertain; inspect provider state before continuing")
    return exact[0]["id"]


def ensure_ssl(url: str) -> str:
    if "sslmode=" in url:
        return url
    return url + ("&" if "?" in url else "?") + "sslmode=require"


async def wait_postgres(provider: RenderClient, postgres_id: str, expected: str, timeout: int = 900) -> dict | None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        try:
            info = await provider.get_postgres(postgres_id)
        except ProviderError as exc:
            if expected == "deleted" and "HTTP 404" in str(exc):
                return None
            raise
        if expected == "deleted":
            await asyncio.sleep(10)
            continue
        if info.get("status") == expected:
            return info
        if info.get("status") in {"recovery_failed", "suspended", "unavailable"}:
            raise ValueError(f"Target database entered {info['status']} state")
        await asyncio.sleep(10)
    raise TimeoutError(f"Timed out waiting for database to become {expected}")


async def wait_deploy(provider: RenderClient, service_id: str, deploy_id: str, timeout: int = 900) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        deploy = await provider.get_deploy(service_id, deploy_id)
        status = deploy.get("status")
        if status == "live":
            return
        if status in {"build_failed", "update_failed", "pre_deploy_failed", "canceled"}:
            raise ValueError(f"Backend deployment failed: {status}")
        await asyncio.sleep(10)
    raise TimeoutError("Backend deployment did not become live")


async def check_backend(settings: Settings, expected_maintenance: bool) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(f"{settings.backend_url}/health")
        response.raise_for_status()
        if response.json().get("maintenance_mode") is not expected_maintenance:
            raise ValueError("Backend maintenance mode does not match expected value")


async def verify_backend_data(settings: Settings, manifest: dict, target_url: str) -> None:
    expected = {row["id"]: row for row in manifest["records"]}

    async def api_rows(client: httpx.AsyncClient) -> dict:
        response = await client.get(f"{settings.backend_url}/products")
        response.raise_for_status()
        return {row["id"]: row for row in response.json()}

    def check_rows(actual: dict) -> None:
        if set(actual) != set(expected):
            raise ValueError("Backend returned a different set of products")
        for product_id, row in expected.items():
            for key in ("sku", "name", "on_hand", "daily_demand", "lead_days", "safety_stock"):
                if actual[product_id][key] != row[key]:
                    raise ValueError(f"Backend product content differs for {product_id}")

    engine = make_engine(target_url)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            check_rows(await api_rows(client))
            probe = Product(sku=f"PROBE-{uuid4().hex[:12]}", name="Switch probe", on_hand=0, daily_demand=0, lead_days=0, safety_stock=0)
            probe_sku = probe.sku
            with Session(engine) as session:
                session.add(probe)
                session.commit()
                probe_id = probe.id
            try:
                rows = await api_rows(client)
                if probe_id not in rows or rows[probe_id]["sku"] != probe_sku:
                    raise ValueError("Backend did not read the controlled write from the target database")
            finally:
                with Session(engine) as session:
                    row = session.get(Product, probe_id)
                    if row:
                        session.delete(row)
                        session.commit()
            check_rows(await api_rows(client))
    finally:
        engine.dispose()


async def preflight(provider: RenderClient, settings: Settings, source_id: str) -> dict:
    source = await provider.get_postgres(source_id)
    backend = await provider.get_service(settings.backend_id)
    instances = await provider.list_postgres(settings.owner_id)
    if source.get("owner", {}).get("id") != settings.owner_id or backend.get("ownerId") != settings.owner_id:
        raise ValueError("Source and backend must belong to the configured workspace")
    if source.get("status") != "available" or source.get("plan") != "free":
        raise ValueError("The source must be an available free Render Postgres instance")
    if source.get("region") != settings.region or source.get("version") != settings.version:
        raise ValueError("Source region/version differ from the planned target")
    if backend.get("type") != "web_service":
        raise ValueError("The backend identifier does not refer to a web service")
    service_url = backend.get("serviceDetails", {}).get("url")
    if service_url and service_url.rstrip("/") != settings.backend_url:
        raise ValueError("Configured backend URL does not match the designated Render service")
    if settings.plan != "free":
        raise ValueError("This controller implements only the free, one-active-instance path")
    active_free = [item for item in instances if item.get("plan") == "free" and item.get("status") != "suspended"]
    if len(active_free) != 1 or active_free[0].get("id") != source_id:
        raise ValueError("Expected exactly the designated free Postgres instance in this workspace")
    if backend.get("serviceDetails", {}).get("region") not in (None, settings.region):
        raise ValueError("Backend and target database must share a region for internal connection")
    current_url = await provider.get_env(settings.backend_id, "DATABASE_URL")
    source_url = (await provider.connection_info(source_id))["internalConnectionString"]
    if urlparse(current_url).hostname != urlparse(source_url).hostname:
        raise ValueError("Backend DATABASE_URL does not point to the designated source instance")
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    return source


async def run_replacement(settings: Settings, source_id: str, authorised_delete_id: str, provider: RenderClient | None = None) -> dict:
    if not source_id or source_id != authorised_delete_id:
        raise ValueError("Explicit deletion authorisation must name the source instance exactly")
    if os.getenv("RENDER_SOURCE_POSTGRES_ID") != source_id:
        raise ValueError("Source does not match RENDER_SOURCE_POSTGRES_ID")
    state_path = settings.state_dir / "run.json"
    state = load_json(state_path)
    if state and state.get("stage") == "complete":
        if state.get("source_id") == source_id:
            return state
        raise ValueError("Completed run exists; archive it before a new replacement")
    if state and (state.get("source_id"), state.get("owner_id"), state.get("backend_id")) != (source_id, settings.owner_id, settings.backend_id):
        raise ValueError("Existing unfinished run belongs to other resources")
    if state is None:
        run_id = uuid4().hex[:12]
        state = {"run_id": run_id, "source_id": source_id, "owner_id": settings.owner_id,
                 "backend_id": settings.backend_id, "target_name": f"inventory-{run_id}", "stage": "new"}
        write_json(state_path, state)

    async def execute(api: RenderClient) -> dict:
        nonlocal state

        def advance(stage: str, **fields):
            state.update(fields)
            state["stage"] = stage
            write_json(state_path, state)
            logger.info("Replacement run %s reached %s", state["run_id"], stage)

        if state["stage"] == "new":
            await preflight(api, settings, source_id)
            advance("preflight")
        if state["stage"] == "preflight":
            await api.set_env(settings.backend_id, "MAINTENANCE_MODE", "true")
            deploy_id = await api.deploy(settings.backend_id)
            await wait_deploy(api, settings.backend_id, deploy_id)
            await check_backend(settings, True)
            advance("maintenance_on")
        if state["stage"] == "maintenance_on":
            source_url = ensure_ssl((await api.connection_info(source_id))["externalConnectionString"])
            backup_path = create_backup(source_url, source_id, settings.backup_dir)
            manifest = read_backup(backup_path, source_id)
            advance("backup_done", backup_path=str(backup_path), backup_sha256=manifest["sha256"], backup_created_at=manifest["created_at"])
        if state["stage"] == "backup_done":
            backup_path = Path(state["backup_path"])
            read_backup(backup_path, source_id)
            trial_url = "sqlite:///" + str((settings.state_dir / f"trial-{state['run_id']}.db").resolve()).replace("\\", "/")
            if (settings.state_dir / f"trial-{state['run_id']}.db").exists():
                verify_restored_backup(backup_path, trial_url, source_id)
            else:
                restore_backup(backup_path, trial_url, source_id)
            advance("local_verified")
        if state["stage"] == "local_verified":
            advance("delete_pending")
        if state["stage"] == "delete_pending":
            try:
                source = await api.get_postgres(source_id)
                if source.get("owner", {}).get("id") != settings.owner_id:
                    raise ValueError("Source ownership changed")
                await api.delete_postgres(source_id)
            except ProviderError as exc:
                if "HTTP 404" not in str(exc):
                    raise
            await wait_postgres(api, source_id, "deleted")
            advance("source_deleted")
        if state["stage"] == "source_deleted":
            advance("create_pending")
            try:
                created = await api.create_postgres(name=state["target_name"], owner_id=settings.owner_id,
                    region=settings.region, version=settings.version, plan=settings.plan)
                target_id = created.get("id") or created.get("postgres", {}).get("id")
                if not target_id:
                    raise KeyError("Created resource ID missing")
            except (ProviderError, KeyError):
                matches = await api.list_postgres(settings.owner_id, state["target_name"])
                target_id = resolve_creation(state, matches)
            advance("target_created", target_id=target_id)
        if state["stage"] == "create_pending":
            matches = await api.list_postgres(settings.owner_id, state["target_name"])
            advance("target_created", target_id=resolve_creation(state, matches))
        if state["stage"] == "target_created":
            target = await wait_postgres(api, state["target_id"], "available")
            if target.get("owner", {}).get("id") != settings.owner_id or target.get("plan") != settings.plan:
                raise ValueError("Created target does not match authorised workspace and plan")
            target_url = ensure_ssl((await api.connection_info(state["target_id"]))["externalConnectionString"])
            engine = make_engine(target_url)
            try:
                has_table = inspect(engine).has_table("products")
                with Session(engine) as session:
                    has_data = has_table and session.scalar(select(Product.id).limit(1)) is not None
            finally:
                engine.dispose()
            if has_data:
                verify_restored_backup(Path(state["backup_path"]), target_url, source_id)
            else:
                restore_backup(Path(state["backup_path"]), target_url, source_id)
            advance("target_restored")
        if state["stage"] == "target_restored":
            connection = await api.connection_info(state["target_id"])
            await api.set_env(settings.backend_id, "DATABASE_URL", ensure_ssl(connection["internalConnectionString"]))
            deploy_id = await api.deploy(settings.backend_id)
            await wait_deploy(api, settings.backend_id, deploy_id)
            await check_backend(settings, True)
            advance("backend_switched", deploy_id=deploy_id)
        if state["stage"] == "backend_switched":
            target_url = ensure_ssl((await api.connection_info(state["target_id"]))["externalConnectionString"])
            manifest = read_backup(Path(state["backup_path"]), source_id)
            await verify_backend_data(settings, manifest, target_url)
            advance("verified", active_instance_id=state["target_id"])
        if state["stage"] == "verified":
            await api.set_env(settings.backend_id, "MAINTENANCE_MODE", "false")
            deploy_id = await api.deploy(settings.backend_id)
            await wait_deploy(api, settings.backend_id, deploy_id)
            await check_backend(settings, False)
            advance("complete", completed_at=datetime.now(timezone.utc).isoformat())
        return state

    if provider is not None:
        return await execute(provider)
    async with RenderClient(settings.token) as api:
        return await execute(api)
