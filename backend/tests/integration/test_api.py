"""The HTTP surface, on the golden shipment."""

import time

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.config import Settings
from tests.integration.golden import golden_documents


@pytest.fixture
def client(dataset, tmp_path):
    settings = Settings(
        llm_mode="fake",
        database_url=f"sqlite:///{tmp_path}/api.db",
        work_dir=tmp_path / "work",
        demo_dir=golden_documents(dataset, tmp_path / "inbox"),
        carrier_dir=dataset / "carrier",
    )
    with TestClient(create_app(settings)) as client:
        yield client


def load(client) -> str:
    assert client.post("/api/demo/load").status_code == 202
    for _ in range(600):
        queue = client.get("/api/cases").json()
        if not queue["load"]["running"]:
            break
        time.sleep(0.2)
    assert queue["load"]["error"] is None
    [case] = queue["cases"]
    return case["id"]


def test_open_case_approve_advance_resolved(client):
    case_id = load(client)
    case = client.get(f"/api/cases/{case_id}").json()
    assert (case["status"], case["disputed"], case["expected"]) == (
        "AWAITING_APPROVAL",
        "180.00",
        "900.00",
    )
    evidence = case["findings"][0]["evidence"]
    pdf = client.get(f"/api/documents/{evidence[0]['document_id']}/file")
    assert pdf.content.startswith(b"%PDF-")

    draft = case["draft"]
    edited = client.post(
        f"/api/cases/{case_id}/draft",
        json={"message_id": draft["message_id"], "body": draft["body"] + "Thank you.\n"},
    ).json()
    stale = {"message_id": draft["message_id"], "body_sha256": draft["body_sha256"]}
    assert client.post(f"/api/cases/{case_id}/approve", json=stale).status_code == 409
    fresh = stale | {"body_sha256": edited["body_sha256"]}
    assert client.post(f"/api/cases/{case_id}/approve", json=fresh).status_code == 200

    client.post("/api/clock/advance", json={"days": 7})
    case = client.get(f"/api/cases/{case_id}").json()
    assert (case["status"], case["recovered"]) == ("RESOLVED", "180.00")
    assert client.get("/api/metrics").json()["operational"]["recovered"] == "180.00"


def test_refuses_bad_input(client):
    assert client.get("/api/cases/FR-9999").status_code == 404
    bad = client.post("/api/documents", files={"file": ("x.pdf", b"hello")}, data={"type": "pod"})
    assert bad.status_code == 415
    foreign = client.post(
        "/api/clock/advance", json={"days": 1}, headers={"origin": "https://evil.example"}
    )
    assert foreign.status_code == 403
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/clock/advance", json={"days": -1}).status_code == 422
