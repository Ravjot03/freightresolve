import pytest
from alembic import command
from alembic.config import Config

from app.config import ROOT
from app.db.base import make_engine


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Tests never call a real model, whatever .env says."""
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # overrides a real key in .env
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


@pytest.fixture(scope="session")
def dataset(tmp_path_factory):
    from data.generator.build import build

    out = tmp_path_factory.mktemp("dataset")
    build(out, seed=42, count=60)
    return out


@pytest.fixture
def runtime(db_url, dataset, tmp_path):
    from app.agent.runtime import Runtime
    from app.sim.carrier import CarrierSimulator

    carrier = CarrierSimulator(tmp_path / "carrier", dataset / "carrier" / "books.json")
    runtime = Runtime(db_url, tmp_path / "work", carrier)
    yield runtime
    runtime.close()
