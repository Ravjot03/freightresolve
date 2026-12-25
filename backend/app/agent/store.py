"""Case operations shared by the graph nodes. Statuses change only through `move`."""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db
from app.domain.lifecycle import Status, contest_by, transition


def body_hash(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


def log(session: Session, case_id: str, event: str, at, **payload) -> None:
    session.add(db.Event(case_id=case_id, type=event, payload=payload, at=at))


def move(session: Session, case: db.Case, new: Status, at, **payload) -> None:
    """Moving to the current status is a no-op, so a re-run graph node is harmless."""
    if case.status == new:
        return
    old = Status(case.status)
    case.status = transition(old, new)
    log(session, case.id, "status", at, from_=old.value, to=new.value, **payload)


def open_case(session: Session, invoice: db.Invoice, at) -> db.Case:
    existing = session.scalar(select(db.Case).where(db.Case.invoice_id == invoice.id))
    if existing:
        return existing
    count = len(session.scalars(select(db.Case.id)).all())
    case = db.Case(
        id=f"FR-{1001 + count}",
        invoice_id=invoice.id,
        status=Status.NEW,
        contest_by=contest_by(invoice.received_date),
    )
    session.add(case)
    session.flush()
    log(session, case.id, "opened", at, invoice_number=invoice.number)
    return case


def invoice_chain(session: Session, case: db.Case) -> list[db.Invoice]:
    """The case's invoice followed by its corrections, oldest first."""
    chain = [session.get(db.Invoice, case.invoice_id)]
    while True:
        newer = session.scalar(
            select(db.Invoice)
            .where(db.Invoice.corrects_invoice_id == chain[-1].id)
            .order_by(db.Invoice.id.desc())
        )
        if newer is None:
            return chain
        chain.append(newer)


def outbound(session: Session, case_id: str) -> list[db.Message]:
    return list(
        session.scalars(
            select(db.Message)
            .where(db.Message.case_id == case_id, db.Message.direction == "outbound")
            .order_by(db.Message.id)
        )
    )
