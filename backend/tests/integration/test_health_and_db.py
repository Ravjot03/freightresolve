from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.api.main import create_app
from app.config import Settings
from app.db import models


def test_health(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/h.db", work_dir=tmp_path / "work")
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_migration_matches_models(engine):
    inspector = inspect(engine)
    for table in models.Base.metadata.sorted_tables:
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        assert columns == {c.name for c in table.columns}, table.name


def test_wal_mode(engine):
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_money_round_trip_and_refuses_floats(engine):
    fee = {"code": "liftgate", "agreement_id": 1}
    with Session(engine) as session:
        session.add(models.Carrier(id=1, name="Test", scac="TEST"))
        session.add(
            models.RateAgreement(
                id=1,
                carrier_id=1,
                version=1,
                effective_from=datetime(2026, 1, 1).date(),
                discount=Decimal("0.65"),
                minimum=Decimal("150.00"),
                fuel_percent=Decimal("0.20"),
            )
        )
        session.flush()
        session.add(models.AccessorialFee(**fee, amount=Decimal("180.10")))
        session.commit()
        stored = session.get(models.AccessorialFee, (1, "liftgate"))
        assert stored.amount == Decimal("180.10")
        for bad in (180.1, Decimal("1.005")):
            stored.amount = bad
            with pytest.raises(StatementError):
                session.commit()
            session.rollback()


@pytest.mark.parametrize(
    "statement", ["UPDATE model_calls SET node='x'", "DELETE FROM model_calls"]
)
def test_history_is_append_only(engine, statement):
    with Session(engine) as session:
        session.add(
            models.ModelCall(
                node="extract",
                model="fake",
                input_tokens=1,
                output_tokens=1,
                cost_usd=Decimal("0"),
                latency_ms=1,
                at=datetime(2026, 1, 1),
            )
        )
        session.commit()
    with pytest.raises(IntegrityError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text(statement))
