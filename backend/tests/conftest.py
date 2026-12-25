import pytest
from alembic import command
from alembic.config import Config

from app.config import ROOT
from app.db.base import make_engine


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Tests never call a real model, whatever .env says."""
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)


@pytest.fixture
def db_url(tmp_path):
    url = f"sqlite:///{tmp_path}/test.db"
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    command.upgrade(config, "head")
    return url


@pytest.fixture
def engine(db_url):
    engine = make_engine(db_url)
    yield engine
    engine.dispose()
