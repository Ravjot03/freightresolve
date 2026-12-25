"""A deliberately unguarded sender, the baseline for the crash matrix. Never used by the app."""

from sqlalchemy.orm import Session

from app.agent import store
from app.agent.outbox import SENT, NotApproved, Outbox, approval_for
from app.db import models as db
from app.domain.lifecycle import Status
from app.faults import fault_point


class UnguardedOutbox(Outbox):
    """Keeps the approval check, but just calls the carrier and then writes it down."""

    def send(self, message_id: int) -> str:
        with Session(self.engine) as session:
            message = session.get(db.Message, message_id)
            if message.sent_at:
                return SENT
            if approval_for(session, message) is None:
                raise NotApproved(str(message_id))
            case = session.get(db.Case, message.case_id)
            number = store.invoice_chain(session, case)[-1].number
            key, case_id, body = message.idempotency_key, case.id, message.body
        fault_point("before_send")
        self.carrier.send(key, case_id, number, body, self.clock.now())
        fault_point("after_carrier_received")
        now = self.clock.now()
        with Session(self.engine) as session, session.begin():
            session.get(db.Message, message_id).sent_at = now
            case = session.get(db.Case, case_id)
            if case.status == Status.AWAITING_APPROVAL:
                store.move(session, case, Status.AWAITING_CARRIER, now)
        fault_point("after_outbox_recorded")
        return SENT
