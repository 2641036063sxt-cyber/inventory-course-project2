"""Application settings read from the environment."""

import os

from dotenv import load_dotenv

load_dotenv()


def database_url() -> str:
    return os.getenv("DATABASE_URL", "sqlite:///./inventory.db")


def maintenance_mode() -> bool:
    return os.getenv("MAINTENANCE_MODE", "false").lower() == "true"
