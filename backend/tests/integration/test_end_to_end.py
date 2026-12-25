"""Milestone 3: the golden case from PDF to resolved, offline."""

import sys
from decimal import Decimal as D

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db
from tests.integration.golden import golden_case, golden_documents

_opened: list[str] = []
_recording = False


def _watch_files(event, args):
    if _recording and event == "open" and isinstance(args[0], str):
        _opened.append(args[0])


sys.addaudithook(_watch_files)  # hooks cannot be removed, so it only records when asked


def test_golden_case_from_pdf_to_resolved(runtime, dataset, tmp_path):
    global _recording
    documents = golden_documents(dataset, tmp_path / "inbox")
    _recording = True
    try:
        [case_id] = runtime.load_dataset(documents)

        with Session(runtime.engine) as session:
            case = session.get(db.Case, case_id)
            assert case.status == "AWAITING_APPROVAL"
            assert case.decision == "DISPUTE"
            assert case.expected_total == D("900.00")
            assert case.disputed_amount == D("180.00")
            [finding] = session.scalars(select(db.Finding)).all()
            assert finding.type == "UNSUPPORTED_ACCESSORIAL"
            # Every citation names a page and a field that exist in that document.
            for evidence in finding.evidence_json:
                cited = session.get(db.Document, evidence["document_id"])
                assert evidence["field"] in cited.extracted_json["pages"], evidence
            message = session.scalar(select(db.Message))
            assert "$180.00" in message.body
            message_id, sha = message.id, message.body_sha256

        assert runtime.carrier.inbox() == []  # nothing leaves before approval
        runtime.approve(case_id, message_id, sha)
        [received] = runtime.carrier.inbox()
        assert received["key"] == f"{case_id}:dispute:1"

        runtime.advance(1)  # no reply yet
        with Session(runtime.engine) as session:
            assert session.get(db.Case, case_id).status == "AWAITING_CARRIER"
        runtime.advance(3)
    finally:
        _recording = False

    with Session(runtime.engine) as session:
        case = session.get(db.Case, case_id)
        assert case.status == "RESOLVED"
        assert case.recovered_amount == D("180.00")
        assert case.expected_total == D("900.00")
        history = [
            e.payload["to"]
            for e in session.scalars(select(db.Event).order_by(db.Event.id))
            if e.type == "status"
        ]
    assert history == [
        "INVESTIGATING",
        "AWAITING_APPROVAL",
        "AWAITING_CARRIER",
        "VERIFYING",
        "RESOLVED",
    ]
    assert len(runtime.carrier.inbox()) == 1
    assert golden_case(dataset)["disputed_amount"] == "180.00"
    assert _opened and not [p for p in _opened if "/truth/" in p]
