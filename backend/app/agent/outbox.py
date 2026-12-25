"""Guarded sending (PRD 7.1). The only path by which anything leaves the application.

A checkpoint and the carrier are saved at different moments, so every send records its intent,
is claimed by one worker, and asks the carrier before ever sending again.
"""

import os
import threading
from datetime import timedelta

from sqlalchemy import Engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent import store
from app.clock import Clock
from app.db import models as db
from app.domain.lifecycle import ESCALATE_AFTER_DAYS, FOLLOW_UP_DAYS, Status
from app.faults import fault_point
from app.sim.carrier import CarrierSimulator, LookupUnavailable

SENT, NEEDS_HUMAN, BUSY, CANCELLED = "sent", "needs_human", "busy", "cancelled"
_active: set[tuple[str, str]] = set()  # claims held by threads of this process
_active_lock = threading.Lock()


class NotApproved(Exception):
    pass


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def approval_for(session: Session, message: db.Message) -> db.Approval | None:
    """The latest decision on this message, and only if it approves the text as it is now."""
    latest = session.scalar(
        select(db.Approval)
        .where(db.Approval.message_id == message.id)
        .order_by(db.Approval.id.desc())
    )
    if latest and latest.decision == "approve":
        if latest.body_sha256 == store.body_hash(message.body):
            return latest
    return None


class Outbox:
    def __init__(self, engine: Engine, carrier: CarrierSimulator, clock: Clock):
        self.engine = engine
        self.carrier = carrier
        self.clock = clock

    def _snapshot(self, session: Session, case: db.Case, message: db.Message) -> dict:
        """What must still be true at the moment of sending."""
        replies = session.scalars(
            select(db.Message.id).where(
                db.Message.case_id == case.id, db.Message.direction == "inbound"
            )
        ).all()
        latest = store.invoice_chain(session, case)[-1]
        return {
            "case_version": case.version,
            "case_status": case.status,
            "invoice_id": latest.id,
            "invoice_status": latest.status,
            "last_reply_id": max(replies, default=None),
            # Replies the carrier has issued, including any not yet read.
            "carrier_replies": sorted(
                {r["reply_id"] for r in self.carrier.replies(case.id, self.clock.now())}
            ),
            "body_sha256": store.body_hash(message.body),
        }

    def send(self, message_id: int) -> str:
        with Session(self.engine) as session:
            message = session.get(db.Message, message_id)
            key, case_id = message.idempotency_key, message.case_id
            row = session.get(db.Outbox, key)
            if row and row.state != "intent":
                return SENT if row.state == "sent" else NEEDS_HUMAN
            case = session.get(db.Case, case_id)
            if row is None and case.status != Status.AWAITING_APPROVAL:
                return CANCELLED
            if approval_for(session, message) is None:
                if row is None:
                    raise NotApproved(f"message {message_id} has no approval for its current text")
                return self._stop(key, case_id, "the approval was withdrawn or the text changed")
            if row is None:
                # 1. Record the intent before acting.
                session.add(
                    db.Outbox(
                        key=key,
                        message_id=message_id,
                        state="intent",
                        snapshot_json=self._snapshot(session, case, message),
                    )
                )
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()  # another worker recorded it first
        fault_point("after_intent")

        holder = (str(self.engine.url), key)
        with _active_lock:
            if holder in _active:
                return BUSY
            _active.add(holder)
        try:
            if not self._claim(key):
                return BUSY
            try:
                return self._deliver(key, case_id, message_id)
            finally:
                self._release(key)
        finally:
            with _active_lock:
                _active.discard(holder)

    def _claim(self, key: str) -> bool:
        """2. One worker per key, decided by a single conditional update."""
        with Session(self.engine) as session, session.begin():
            row = session.get(db.Outbox, key)
            if row.state != "intent":
                return True  # already settled; _deliver reports it
            owner = row.owner_pid
            if owner is not None and owner != os.getpid() and _alive(owner):
                return False
            same = db.Outbox.owner_pid.is_(None) if owner is None else db.Outbox.owner_pid == owner
            claimed = session.execute(
                update(db.Outbox).where(db.Outbox.key == key, same).values(owner_pid=os.getpid())
            )
            return claimed.rowcount == 1

    def _release(self, key: str) -> None:
        with Session(self.engine) as session, session.begin():
            session.execute(
                update(db.Outbox)
                .where(db.Outbox.key == key, db.Outbox.owner_pid == os.getpid())
                .values(owner_pid=None)
            )

    def _deliver(self, key: str, case_id: str, message_id: int) -> str:
        with Session(self.engine) as session:
            row = session.get(db.Outbox, key)
            if row.state != "intent":
                return SENT if row.state == "sent" else NEEDS_HUMAN
        # 3. Ask the source of truth first.
        try:
            found = self.carrier.lookup(key)
        except LookupUnavailable:
            return self._stop(key, case_id, "the carrier could not say whether it has the message")
        if found:
            return self._record_sent(key, case_id, message_id, found)

        # 4. Not there: check that the world has not moved since the intent was recorded.
        with Session(self.engine) as session:
            row = session.get(db.Outbox, key)
            case = session.get(db.Case, case_id)
            message = session.get(db.Message, message_id)
            moved = (
                approval_for(session, message) is None
                or self._snapshot(session, case, message) != row.snapshot_json
            )
            invoice_number = store.invoice_chain(session, case)[-1].number
            body = message.body
        if moved:
            return self._stop(key, case_id, "the case changed after the send was recorded")
        fault_point("before_send")
        result = self.carrier.send(key, case_id, invoice_number, body, self.clock.now())
        fault_point("after_carrier_received")
        return self._record_sent(key, case_id, message_id, result)

    def _record_sent(self, key: str, case_id: str, message_id: int, result: dict) -> str:
        """Outbox row, message, case status and timer change together or not at all."""
        now = self.clock.now()
        with Session(self.engine) as session, session.begin():
            row = session.get(db.Outbox, key)
            row.state, row.result_json = "sent", result
            message = session.get(db.Message, message_id)
            message.sent_at = now
            case = session.get(db.Case, case_id)
            store.log(session, case_id, "sent", now, key=key, message_id=message_id)
            if case.status == Status.AWAITING_APPROVAL:
                store.move(session, case, Status.AWAITING_CARRIER, now)
                session.flush()
                sent = [m for m in store.outbound(session, case_id) if m.sent_at]
                first = sent[0].sent_at
                days = (
                    FOLLOW_UP_DAYS[len(sent) - 1]
                    if len(sent) <= len(FOLLOW_UP_DAYS)
                    else ESCALATE_AFTER_DAYS
                )
                case.next_action_at = max(first + timedelta(days=days), now + timedelta(days=1))
        fault_point("after_outbox_recorded")
        return SENT

    def _stop(self, key: str, case_id: str, why: str) -> str:
        """5. Never guess: hand it to a person."""
        now = self.clock.now()
        with Session(self.engine) as session, session.begin():
            session.get(db.Outbox, key).state = "needs_human"
            case = session.get(db.Case, case_id)
            store.log(session, case_id, "send_stopped", now, key=key, why=why)
            if case.status == Status.AWAITING_APPROVAL:
                store.move(session, case, Status.ESCALATED, now, why=why)
        return NEEDS_HUMAN
