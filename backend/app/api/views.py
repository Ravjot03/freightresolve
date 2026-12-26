"""Read models for the web app."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import facts, store
from app.db import models as db
from app.domain.lifecycle import Status, contest_warning

OPEN_DISPUTE = (
    Status.INVESTIGATING,
    Status.AWAITING_APPROVAL,
    Status.AWAITING_CARRIER,
    Status.VERIFYING,
    Status.ESCALATED,
)


def _money(value):
    return None if value is None else str(value)


def next_action(case: db.Case) -> str:
    return {
        Status.AWAITING_APPROVAL: "Review the draft",
        Status.AWAITING_CARRIER: "Waiting for the carrier",
        Status.ESCALATED: "Decide: accept or rework",
        Status.CLEAN: "Ready to pay",
        Status.RESOLVED: "Closed: verified",
        Status.ACCEPTED: "Closed: bill accepted",
    }.get(case.status, "Processing")


def row(session: Session, case: db.Case, today: date) -> dict:
    invoice = session.get(db.Invoice, case.invoice_id)
    shipment = session.get(db.Shipment, invoice.shipment_id)
    closed = case.status in (Status.CLEAN, Status.RESOLVED, Status.ACCEPTED)
    days_left = (case.contest_by - today).days
    return {
        "id": case.id,
        "carrier": session.get(db.Carrier, invoice.carrier_id).name,
        "invoice_number": invoice.number,
        "pro_number": shipment.pro_number,
        "status": case.status,
        "decision": case.decision,
        "billed": str(invoice.total),
        "expected": _money(case.expected_total),
        "disputed": _money(case.disputed_amount),
        "recovered": _money(case.recovered_amount),
        "next_action": next_action(case),
        "next_action_at": case.next_action_at,
        "contest_by": case.contest_by,
        "days_left": None if closed else days_left,
        "contest_warning": not closed and contest_warning(case.contest_by, today),
    }


SORTS = {
    "id": lambda r: r["id"],
    "days_left": lambda r: (r["days_left"] is None, r["days_left"] or 0, r["id"]),
    "disputed": lambda r: (-float(r["disputed"] or 0), r["id"]),  # ordering only, not money math
}


def queue(session: Session, today: date, status: str | None, sort: str) -> dict:
    cases = session.scalars(select(db.Case)).all()
    rows = [row(session, c, today) for c in cases]
    in_dispute = sum(
        (c.disputed_amount for c in cases if c.status in OPEN_DISPUTE and c.disputed_amount), 0
    )
    recovered = sum((c.recovered_amount for c in cases if c.recovered_amount), 0)
    counts: dict[str, int] = {}
    for c in cases:
        counts[c.status] = counts.get(c.status, 0) + 1
    shown = [r for r in rows if not status or r["status"] == status]
    return {
        "cases": sorted(shown, key=SORTS.get(sort, SORTS["id"])),
        "totals": {"in_dispute": f"{in_dispute:.2f}", "recovered": f"{recovered:.2f}"},
        "counts": counts,
        "needs_review": needs_review(session),
    }


def needs_review(session: Session) -> list[dict]:
    """Documents the extractor could not read with confidence (F2)."""
    rows = session.scalars(select(db.Document).where(db.Document.type != "letter"))
    return [
        {"id": d.id, "type": d.type, "confidence": d.confidence}
        for d in rows
        if not d.extracted_json or d.extracted_json["confidence"] < 0.9
    ]


def _documents(session: Session, case: db.Case, invoice: db.Invoice) -> list[dict]:
    mine = session.scalars(
        select(db.Document)
        .where(db.Document.shipment_id == invoice.shipment_id)
        .order_by(db.Document.id)
    ).all()
    cited = {
        e["document_id"]
        for f in session.scalars(select(db.Finding).where(db.Finding.case_id == case.id))
        for e in f.evidence_json
    }
    agreements = [a.source.document_id for a in facts.agreements(session, invoice.carrier_id)]
    extra = [session.get(db.Document, i) for i in sorted(cited & set(agreements))]
    return [{"id": d.id, "type": d.type, "confidence": d.confidence} for d in [*mine, *extra]]


def detail(session: Session, case: db.Case, today: date) -> dict:
    invoice = store.invoice_chain(session, case)[-1]
    messages = session.scalars(
        select(db.Message).where(db.Message.case_id == case.id).order_by(db.Message.id)
    ).all()
    draft = None
    if case.status == Status.AWAITING_APPROVAL:
        unsent = [m for m in messages if m.direction == "outbound" and not m.sent_at]
        if unsent:
            last = unsent[-1]
            draft = {"message_id": last.id, "kind": last.kind, "body": last.body,
                     "body_sha256": store.body_hash(last.body)}  # fmt: skip
    documents = _documents(session, case, invoice)
    types = {d["id"]: d["type"] for d in documents}
    findings = [
        {
            "type": f.type,
            "reason": f.reason,
            "action": f.action,
            "expected": _money(f.expected),
            "billed": _money(f.billed),
            "delta": _money(f.delta),
            "evidence": [
                {**e, "document_type": types.get(e["document_id"], "document")}
                for e in f.evidence_json
            ],
        }
        for f in session.scalars(
            select(db.Finding).where(db.Finding.case_id == case.id).order_by(db.Finding.id)
        )
    ]
    events = session.scalars(
        select(db.Event).where(db.Event.case_id == case.id).order_by(db.Event.id)
    )
    cost = session.scalar(
        select(func.count()).select_from(db.ModelCall).where(db.ModelCall.case_id == case.id)
    )
    calculation = case.calculation or {}
    return {
        **row(session, case, today),
        "current_invoice": invoice.number,
        "lines": calculation.get("lines", []),
        "billed_total": calculation.get("billed_total"),
        "freight_class": calculation.get("freight_class"),
        "agreement_version": calculation.get("agreement_version"),
        "flags": case.flags or [],
        "findings": findings,
        "investigation": case.investigation,
        "draft": draft,
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "kind": m.kind,
                "body": m.body,
                "sent_at": m.sent_at,
            }
            for m in messages
        ],  # fmt: skip
        "documents": documents,
        "timeline": [{"type": e.type, "at": e.at, "payload": e.payload} for e in events],
        "model_calls": cost,
    }
