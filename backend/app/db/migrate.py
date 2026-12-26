"""Brings a database up to the current schema."""

from alembic import command
from alembic.config import Config

from app.config import ROOT


def upgrade(url: str) -> None:
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    command.upgrade(config, "head")
