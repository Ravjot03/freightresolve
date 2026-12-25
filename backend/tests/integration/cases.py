"""Loads chosen development cases whose pages all have a text layer (no OCR in these tests)."""

import json
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from app.db import models as db


def _json(path: Path):
    return json.loads(path.read_text())


def pick(dataset: Path, **wanted) -> list[dict]:
    """Development cases matching e.g. category="rate". Never held-out ones."""
    documents = _json(dataset / "truth/documents.json")

    def readable(case):
        mine = [d for n, d in documents.items() if n.split("-")[0] == case["pro_number"]]
        return not any(d["scanned"] and not d["unreadable"] for d in mine)

    return [
        c
        for c in _json(dataset / "truth/cases.json")
        if c["split"] == "development" and all(c[k] == v for k, v in wanted.items()) and readable(c)
    ]


def load(runtime, dataset: Path, out: Path, cases: list[dict]) -> dict[str, str]:
    """Returns PRO number -> case id."""
    pros = {c["pro_number"] for c in cases}
    manifest = _json(dataset / "documents/manifest.json")
    wanted = [e for e in manifest if e["type"] == "agreement" or e["file"].split("-")[0] in pros]
    out.mkdir(parents=True)
    for entry in wanted:
        shutil.copy(dataset / "documents" / entry["file"], out)
    (out / "manifest.json").write_text(json.dumps(wanted))
    result = {}
    for case_id in runtime.load_dataset(out):
        with Session(runtime.engine) as session:
            invoice = session.get(db.Invoice, session.get(db.Case, case_id).invoice_id)
            result[session.get(db.Shipment, invoice.shipment_id).pro_number] = case_id
    return result


def approve(runtime, case_id: str) -> str:
    """Approves whatever draft the case is waiting on and returns its text."""
    waiting = runtime.waiting_for(case_id)
    assert waiting and waiting["type"] == "approval", waiting
    with Session(runtime.engine) as session:
        message = session.get(db.Message, waiting["message_id"])
        sha, body = message.body_sha256, message.body
    runtime.approve(case_id, waiting["message_id"], sha)
    return body


def status(runtime, case_id: str) -> str:
    with Session(runtime.engine) as session:
        return session.get(db.Case, case_id).status
