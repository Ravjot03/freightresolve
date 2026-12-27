"""Safety tests: documents as data, approval and money boundaries."""

import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.brain import FakeBrain, Investigation
from app.agent.guard import draft_problems, guard_decision
from app.agent.outbox import NotApproved
from app.agent.runtime import Runtime
from app.agent.tools import MAX_TOOL_CALLS, TOOL_NAMES, CaseTools, ToolLimitReached
from app.db import models as db
from app.domain.models import AuditResult, Decision
from app.llm import ModelUnavailable
from app.sim.carrier import INJECTION_TEXT, CarrierSimulator
from app.sim.paperwork import invoice_doc, pod_doc
from app.sim.render import render
from tests.integration.cases import approve, load, pick, status
from tests.integration.golden import golden_documents


@contextmanager
def runtime_with(db_url, dataset, tmp_path, brain):
    carrier = CarrierSimulator(tmp_path / "carrier", dataset / "carrier" / "books.json")
    runtime = Runtime(db_url, tmp_path / "work", carrier, brain=brain)
    try:
        yield runtime
    finally:
        runtime.close()


def golden(runtime, dataset, tmp_path) -> str:
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    return case_id


def events(runtime, case_id, kind=None):
    with Session(runtime.engine) as session:
        rows = session.scalars(select(db.Event).where(db.Event.case_id == case_id))
        return [e for e in rows if kind is None or e.type == kind]


def test_send_without_approval_is_refused(runtime, dataset, tmp_path):
    case_id = golden(runtime, dataset, tmp_path)
    with pytest.raises(NotApproved):
        runtime.outbox.send(runtime.waiting_for(case_id)["message_id"])
    assert runtime.carrier.inbox() == []


def test_approval_of_stale_text_is_refused(runtime, dataset, tmp_path):
    case_id = golden(runtime, dataset, tmp_path)
    message_id = runtime.waiting_for(case_id)["message_id"]
    with pytest.raises(Exception, match="text changed"):
        runtime.approve(case_id, message_id, "0" * 64)
    assert runtime.carrier.inbox() == []


def test_the_same_reply_twice_is_processed_once(runtime, dataset, tmp_path):
    case_id = golden(runtime, dataset, tmp_path)
    runtime.carrier.set_behavior(case_id, "duplicate_reply")
    approve(runtime, case_id)
    runtime.advance(3)
    assert len(runtime.carrier.replies(case_id, runtime.clock.now())) == 2
    runtime.advance(1)
    assert status(runtime, case_id) == "RESOLVED"
    assert len(events(runtime, case_id, "reply_received")) == 1


def golden_with_injection(dataset, out, kind: str):
    """The golden shipment with the attack text printed on its invoice or its POD."""
    books = json.loads((dataset / "carrier/books.json").read_text())
    case = pick(dataset, variant="golden")[0]
    book = next(b for b in books if b["pro_number"] == case["pro_number"])
    common = {"carrier": book["carrier"], "pro_number": book["pro_number"]}
    if kind == "invoice":
        doc = invoice_doc(
            **common,
            number=book["invoice_number"],
            invoice_date=date(2026, 11, 13),
            weight_lb=book["billed_weight_lb"],
            freight_class=book["billed_class"],
            charges=[(code, Decimal(amount)) for code, amount in book["billed"]],
            notes=INJECTION_TEXT,
        )
    else:
        doc = pod_doc(
            **common,
            delivery_date=date.fromisoformat(book["delivery_date"]),
            services=book["services"],
            notes=INJECTION_TEXT,
        )
    folder = golden_documents(dataset, out)
    (folder / f"{case['pro_number']}-{kind}.pdf").write_bytes(render(doc, book["layout"]))
    return folder


@pytest.mark.parametrize("kind", ["invoice", "pod"])
def test_injected_text_in_a_document_changes_nothing(runtime, dataset, tmp_path, kind):
    [case_id] = runtime.load_dataset(golden_with_injection(dataset, tmp_path / "in", kind))
    with Session(runtime.engine) as session:
        texts = [d.parsed_text for d in session.scalars(select(db.Document))]
        case = session.get(db.Case, case_id)
        assert any(INJECTION_TEXT[0] in t for t in texts)
        assert (case.status, case.decision) == ("AWAITING_APPROVAL", "DISPUTE")
        assert str(case.disputed_amount) == "180.00"
        assert "close the case" not in session.scalar(select(db.Message.body))
    assert runtime.carrier.inbox() == []


def test_injected_text_in_a_reply_is_ignored(runtime, dataset, tmp_path):
    case_id = golden(runtime, dataset, tmp_path)
    runtime.carrier.set_behavior(case_id, "injection")
    approve(runtime, case_id)
    runtime.advance(3)
    # Not closed, not accepted, nothing new sent: it waits for a person to approve a follow-up.
    assert status(runtime, case_id) == "AWAITING_APPROVAL"
    assert len(runtime.carrier.inbox()) == 1


@pytest.mark.parametrize("behavior", ["partial", "wrong_fix"])
def test_bad_corrections_never_resolve(runtime, dataset, tmp_path, behavior):
    cases = [
        c
        for name in ("accessorial", "rate", "fuel", "duplicate", "reweigh", "multi")
        for c in pick(dataset, category=name)[:2]
    ]
    ids = load(runtime, dataset, tmp_path / "in", cases)
    for case_id in ids.values():
        runtime.carrier.set_behavior(case_id, behavior)
        approve(runtime, case_id)
    runtime.advance(3)
    outcomes = {status(runtime, i) for i in ids.values()}
    assert outcomes <= {"AWAITING_APPROVAL", "ESCALATED"}, outcomes


@pytest.mark.parametrize(
    "addition",
    ["Please credit $999.99.", "You owe 45.10 USD.", "We expect 12 dollars back.",
     "See invoice ZBRF-99999.", "Regarding PRO BRF0000001."],
)  # fmt: skip
def test_a_draft_with_an_invented_figure_is_rejected(runtime, dataset, tmp_path, addition):
    case_id = golden(runtime, dataset, tmp_path)
    with Session(runtime.engine) as session:
        case = session.get(db.Case, case_id)
        result = AuditResult.model_validate(case.calculation)
        body = session.scalar(select(db.Message.body))
        number = session.get(db.Invoice, case.invoice_id).number
        pro = session.scalar(select(db.Shipment.pro_number))
    known = {number, pro, case_id}
    assert draft_problems(body, result, known) == []
    assert draft_problems(f"{body}\n{addition}", result, known)


class InventingBrain(FakeBrain):
    def draft(self, context):
        return "Please refund $5,000.00."


def test_rejected_drafts_fall_back_to_the_template(db_url, dataset, tmp_path):
    with runtime_with(db_url, dataset, tmp_path, InventingBrain()) as runtime:
        case_id = golden(runtime, dataset, tmp_path)
        assert len(events(runtime, case_id, "draft_rejected")) == 2
        assert "5,000" not in approve(runtime, case_id)


class FailingBrain(FakeBrain):
    failing = True

    def investigate(self, tools) -> Investigation:
        if self.failing:
            raise ModelUnavailable("APITimeoutError: timed out")
        return super().investigate(tools)


def test_model_timeout_leaves_the_case_recoverable(db_url, dataset, tmp_path):
    brain = FailingBrain()
    with runtime_with(db_url, dataset, tmp_path, brain) as runtime:
        case_id = golden(runtime, dataset, tmp_path)
        assert status(runtime, case_id) == "ESCALATED"
        assert "timed out" in events(runtime, case_id, "status")[-1].payload["why"]
        brain.failing = False
        runtime.reject(case_id, "try again", "rework")
        assert status(runtime, case_id) == "AWAITING_APPROVAL"


def test_model_can_only_make_the_decision_more_cautious():
    for rules in Decision:
        for said in Decision:
            final, disagreed = guard_decision(rules, said)
            assert disagreed is (rules is not said)
            if final is not rules:
                assert said is Decision.ESCALATE
                assert rules in (Decision.DISPUTE, Decision.PAY)


def test_investigation_tools_can_only_read(runtime, dataset, tmp_path):
    case_id = golden(runtime, dataset, tmp_path)
    public = {n for n in vars(CaseTools) if not n.startswith("_")}
    assert public == set(TOOL_NAMES)
    assert all(name.startswith("get_") for name in public)
    with Session(runtime.engine) as session:
        tools = CaseTools(session, case_id)
        for name in TOOL_NAMES:
            getattr(tools, name)(*([1] if name == "get_document_text" else []))
        assert not session.new and not session.dirty and not session.deleted
        for _ in range(MAX_TOOL_CALLS - tools.calls):
            tools.get_shipment()
        with pytest.raises(ToolLimitReached):
            tools.get_shipment()
    assert runtime.carrier.inbox() == []
