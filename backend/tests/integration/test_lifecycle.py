"""Carrier behaviors and timers, offline, on development cases."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db
from app.llm import ModelUnavailable
from tests.integration.cases import approve, load, pick, status

DISPUTED = ("accessorial", "rate", "fuel", "duplicate", "reweigh", "multi")


def disputes(dataset, per_category=2):
    return [c for name in DISPUTED for c in pick(dataset, category=name)[:per_category]]


def outbound(runtime, case_id):
    with Session(runtime.engine) as session:
        return [
            (m.kind, m.idempotency_key)
            for m in session.scalars(
                select(db.Message)
                .where(db.Message.case_id == case_id, db.Message.direction == "outbound")
                .order_by(db.Message.id)
            )
        ]


def test_correct_replies_resolve_every_kind_of_dispute(runtime, dataset, tmp_path):
    cases = disputes(dataset) + pick(dataset, variant="pod_missing")
    cases += pick(dataset, variant="bol_missing")
    ids = load(runtime, dataset, tmp_path / "in", cases)
    for case_id in ids.values():
        approve(runtime, case_id)
    runtime.advance(3)
    assert {pro: status(runtime, i) for pro, i in ids.items()} == dict.fromkeys(ids, "RESOLVED")


def test_clean_and_legitimate_invoices_are_ready_to_pay(runtime, dataset, tmp_path):
    cases = pick(dataset, category="clean")[:4] + pick(dataset, category="legitimate")
    ids = load(runtime, dataset, tmp_path / "in", cases)
    assert {status(runtime, i) for i in ids.values()} == {"CLEAN"}
    assert runtime.carrier.inbox() == []


def test_follow_ups_at_7_21_45_days_then_escalation_at_60(runtime, dataset, tmp_path):
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    runtime.carrier.set_behavior(case_id, "silent")
    approve(runtime, case_id)
    elapsed = 0
    for day in (7, 21, 45):
        runtime.advance(day - elapsed - 1)
        assert status(runtime, case_id) == "AWAITING_CARRIER", f"early follow-up before day {day}"
        runtime.advance(1)
        assert status(runtime, case_id) == "AWAITING_APPROVAL", f"no follow-up on day {day}"
        approve(runtime, case_id)
        elapsed = day
    runtime.advance(60 - elapsed - 1)
    assert status(runtime, case_id) == "AWAITING_CARRIER"
    runtime.advance(1)
    assert status(runtime, case_id) == "ESCALATED"
    assert [k for k, _ in outbound(runtime, case_id)] == ["dispute", *["follow_up"] * 3]
    assert len({key for _, key in outbound(runtime, case_id)}) == 4
    assert len(runtime.carrier.inbox()) == 4
    runtime.reject(case_id, "not worth pursuing", "accept")
    assert status(runtime, case_id) == "ACCEPTED"


def test_refusal_without_proof_is_followed_up_not_closed(runtime, dataset, tmp_path):
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    runtime.carrier.set_behavior(case_id, "refuses_no_proof")
    approve(runtime, case_id)
    runtime.advance(3)
    assert status(runtime, case_id) == "AWAITING_APPROVAL"
    assert [k for k, _ in outbound(runtime, case_id)] == ["dispute", "follow_up"]


def _approve_until_settled(runtime, case_id):
    for _ in range(12):
        if status(runtime, case_id) != "AWAITING_APPROVAL":
            break
        approve(runtime, case_id)
        runtime.advance(3)


@pytest.mark.parametrize("behavior", ["refuses_no_proof", "partial"])
def test_replies_cannot_cause_endless_follow_ups(runtime, dataset, tmp_path, behavior):
    """PRD 9: three follow-ups, then a person."""
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    runtime.carrier.set_behavior(case_id, behavior)
    _approve_until_settled(runtime, case_id)
    assert status(runtime, case_id) == "ESCALATED"
    assert [k for k, _ in outbound(runtime, case_id)] == ["dispute", *["follow_up"] * 3]
    assert len(runtime.carrier.inbox()) == 4


def test_an_unsatisfactory_reply_after_60_days_escalates(runtime, dataset, tmp_path):
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    runtime.carrier.set_behavior(case_id, "refuses_no_proof")
    approve(runtime, case_id)
    runtime.advance(61)  # the reply and the deadline are both waiting
    assert status(runtime, case_id) == "ESCALATED"
    assert len(runtime.carrier.inbox()) == 1


def test_refusal_with_conflicting_proof_escalates(runtime, dataset, tmp_path):
    cases = pick(dataset, variant="golden") + pick(dataset, category="rate")[:1]
    ids = load(runtime, dataset, tmp_path / "in", cases)
    for case_id in ids.values():
        runtime.carrier.set_behavior(case_id, "refuses_with_proof")
        approve(runtime, case_id)
    runtime.advance(3)
    assert {status(runtime, i) for i in ids.values()} == {"ESCALATED"}


def test_analyst_can_reject_or_ask_for_rework(runtime, dataset, tmp_path):
    ids = load(runtime, dataset, tmp_path / "in", pick(dataset, category="accessorial")[:2])
    first, second = ids.values()
    runtime.reject(first, "agreed by phone", "accept")
    runtime.reject(second, "reword it", "rework")
    assert status(runtime, first) == "ACCEPTED"
    assert status(runtime, second) == "AWAITING_APPROVAL"
    assert runtime.carrier.inbox() == []
    approve(runtime, second)
    assert len(runtime.carrier.inbox()) == 1


def test_a_model_failure_on_a_reply_goes_to_a_person(runtime, dataset, tmp_path):
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    approve(runtime, case_id)

    def down(path, doc_type):
        raise ModelUnavailable("API is down")

    runtime.ingestor.extractor = down
    runtime.advance(3)
    assert status(runtime, case_id) == "ESCALATED"
