"""Read-only scheduled checks and an explicitly authorised replacement request."""

import argparse
import asyncio
import logging
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv
from sqlalchemy import text

from backend.db import make_engine
from maintenance.controller import Settings, load_json, needs_replacement, run_replacement, utc_date, write_json
from maintenance.provider import RenderClient

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


@contextmanager
def singleton_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another maintenance controller is already running") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def local_check() -> None:
    engine = make_engine(os.getenv("DATABASE_URL", "sqlite:///./inventory.db"))
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        logger.info("Local database responded to the scheduled check")
    finally:
        engine.dispose()


async def scheduled_check(settings: Settings | None, state_dir: Path) -> None:
    if settings is None:
        local_check()
        return
    request_path = state_dir / "request.json"
    request = load_json(request_path)
    state = load_json(state_dir / "run.json")
    completed = state and state.get("stage") == "complete"
    source_id = state["active_instance_id"] if completed else (request["source_id"] if request else os.getenv("RENDER_SOURCE_POSTGRES_ID", ""))
    if not source_id:
        logger.warning("No Postgres instance configured for scheduled status checks")
        return
    async with RenderClient(settings.token) as provider:
        if completed and request and request.get("status") != "complete":
            request["status"] = "complete"
            write_json(request_path, request)
        if state and state.get("stage") not in {"complete", "new"} and request:
            await run_replacement(settings, request["source_id"], request["authorised_delete_id"], provider)
            return
        info = await provider.get_postgres(source_id)
        logger.info("Postgres %s status=%s expiry=%s", source_id, info.get("status"), info.get("expiresAt"))
        if not request or request.get("status") == "complete":
            return
        if (request["owner_id"], request["backend_id"]) != (settings.owner_id, settings.backend_id):
            raise ValueError("Maintenance request names different resources")
        planned = request.get("planned_at")
        planned_due = planned is not None and utc_date(planned) <= datetime.now(timezone.utc)
        expiry_due = needs_replacement(info, int(os.getenv("MAINTENANCE_LEAD_DAYS", "7")))
        if planned_due or expiry_due:
            result = await run_replacement(settings, source_id, request["authorised_delete_id"], provider)
            if result["stage"] == "complete":
                request["status"] = "complete"
                write_json(request_path, request)


async def watch() -> None:
    state_dir = Path(os.getenv("MAINTENANCE_STATE_DIR", "./maintenance_state"))
    try:
        settings = Settings.from_env()
    except ValueError:
        settings = None
        logger.warning("Render settings incomplete; scheduled local database checks only")
    interval = int(os.getenv("MAINTENANCE_INTERVAL_MINUTES", "60"))
    if interval < 1:
        raise ValueError("Check interval must be at least one minute")
    async def tick():
        try:
            await scheduled_check(settings, state_dir)
        except Exception:
            logger.exception("Scheduled maintenance check failed; no replacement was authorised by this error")
    with singleton_lock(state_dir / "controller.lock"):
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(tick, "interval", minutes=interval, max_instances=1, coalesce=True)
        scheduler.start()
        await tick()
        try:
            await asyncio.Event().wait()
        finally:
            scheduler.shutdown(wait=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Inventory database maintenance")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("watch", help="scheduled checks; replacement only after a request")
    request_parser = sub.add_parser("request", help="save an exact-resource authorisation for scheduled replacement")
    request_parser.add_argument("--source-id", required=True)
    request_parser.add_argument("--authorise-delete", required=True)
    request_parser.add_argument("--planned-at", help="ISO timestamp for a planned trial")
    replace_parser = sub.add_parser("replace", help="run or resume an authorised replacement now")
    replace_parser.add_argument("--source-id", required=True)
    replace_parser.add_argument("--authorise-delete", required=True)
    args = parser.parse_args()
    if args.command == "watch":
        asyncio.run(watch())
        return
    settings = Settings.from_env()
    if args.source_id != args.authorise_delete:
        parser.error("--authorise-delete must exactly equal --source-id")
    if args.command == "request":
        planned = utc_date(args.planned_at).isoformat() if args.planned_at else None
        write_json(settings.state_dir / "request.json", {
            "source_id": args.source_id, "authorised_delete_id": args.authorise_delete,
            "owner_id": settings.owner_id, "backend_id": settings.backend_id,
            "planned_at": planned, "status": "pending",
        })
        logger.info("Saved an authorised maintenance request for %s", args.source_id)
        return
    with singleton_lock(settings.state_dir / "controller.lock"):
        result = asyncio.run(run_replacement(settings, args.source_id, args.authorise_delete))
    logger.info("Replacement run ended at stage %s", result["stage"])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.error("Maintenance stopped safely: %s", exc)
        sys.exit(1)
