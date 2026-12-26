"""Wires the application together and holds the operations the API and tests call."""

import json
import sqlite3
import threading
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import store
from app.agent.brain import Brain, FakeBrain
from app.agent.graph import Deps, SendBusy, build_graph
from app.agent.outbox import Outbox, approval_for
from app.clock import Clock
from app.db import models as db
from app.db.base import make_engine
from app.domain.lifecycle import ESCALATE_AFTER_DAYS, Status
from app.extraction.ingest import Extractor, Ingestor, pattern_extractor
from app.faults import fault_point
from app.sim.carrier import CarrierSimulator


class ApprovalError(Exception):
    pass


class Runtime:
    def __init__(
        self,
        database_url: str,
        work_dir: Path,
        carrier: CarrierSimulator,
        *,
        brain: Brain | None = None,
        extractor: Extractor = pattern_extractor,
        outbox_class: type[Outbox] = Outbox,
        calls: list | None = None,
    ):
        work_dir.mkdir(parents=True, exist_ok=True)
        # Model calls wait here until no case transaction is open (SQLite has one writer).
        self.calls = calls if calls is not None else []
        self.engine = make_engine(database_url)
        self.clock = Clock(self.engine)
        self.carrier = carrier
        self.ingestor = Ingestor(work_dir / "uploads", extractor)
        self.outbox = outbox_class(self.engine, carrier, self.clock)
        self._checkpoints = sqlite3.connect(work_dir / "checkpoints.db", check_same_thread=False)
        self.graph = build_graph(
            Deps(self.engine, self.clock, brain or FakeBrain(), self.ingestor, self.outbox),
            SqliteSaver(self._checkpoints),
        )
        self._locks: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)

    def flush_calls(self) -> None:
        if not self.calls:
            return
        with Session(self.engine) as session, session.begin():
            while self.calls:
                call = self.calls.pop(0)
                session.add(db.ModelCall(**call.__dict__, at=self.clock.now()))

    def close(self) -> None:
        self._checkpoints.close()
        self.engine.dispose()

    # -- graph driving ------------------------------------------------------------------

    def _config(self, case_id: str) -> dict:
        return {"configurable": {"thread_id": case_id}, "recursion_limit": 50}

    def waiting_for(self, case_id: str) -> dict | None:
        snapshot = self.graph.get_state(self._config(case_id))
        for task in snapshot.tasks:
            if task.interrupts:
                return task.interrupts[0].value
        return None

    def run(self, case_id: str) -> None:
        """Starts a case, or finishes a step that a crash or error interrupted."""
        with self._locks[case_id]:
            config = self._config(case_id)
            snapshot = self.graph.get_state(config)
            try:
                if not snapshot.values:
                    self.graph.invoke({"case_id": case_id}, config, durability="sync")
                    return
                waiting = self.waiting_for(case_id)
                if waiting is None and snapshot.next:
                    self.graph.invoke(None, config, durability="sync")
                elif waiting and waiting["type"] == "approval":
                    # Approved, but the process died before the graph was told.
                    if self._approved(waiting["message_id"]):
                        self._resume(case_id, "approval", {"action": "approve"})
            except SendBusy:
                pass  # another worker is finishing this send
            finally:
                self.flush_calls()

    def recover(self) -> None:
        """Picks up every unfinished case, for example after a restart."""
        with Session(self.engine) as session:
            finished = (Status.CLEAN, Status.RESOLVED, Status.ACCEPTED)
            open_ids = session.scalars(
                select(db.Case.id).where(db.Case.status.not_in(finished)).order_by(db.Case.id)
            ).all()
        for case_id in open_ids:
            self.run(case_id)

    def _approved(self, message_id: int) -> bool:
        with Session(self.engine) as session:
            message = session.get(db.Message, message_id)
            return not message.sent_at and approval_for(session, message) is not None

    def _resume(self, case_id: str, expected: str, value: dict) -> bool:
        with self._locks[case_id]:
            waiting = self.waiting_for(case_id)
            if waiting is None or waiting["type"] != expected:
                return False
            try:
                config = self._config(case_id)
                self.graph.invoke(Command(resume=value), config, durability="sync")
            finally:
                self.flush_calls()
            return True

    # -- loading ------------------------------------------------------------------------

    def load_dataset(self, documents: Path, progress=lambda done, total: None) -> list[str]:
        manifest = json.loads((documents / "manifest.json").read_text())
        order = {"agreement": 0, "invoice": 2}
        manifest.sort(key=lambda e: (order.get(e["type"], 1), e.get("received_date", "")))
        invoices: list[int] = []
        for done, entry in enumerate(manifest):
            progress(done, len(manifest))
            with Session(self.engine) as session, session.begin():
                received = entry.get("received_date")
                loaded = self.ingestor.ingest(
                    session,
                    documents / entry["file"],
                    entry["type"],
                    received_date=date.fromisoformat(received) if received else None,
                    history=entry.get("history", False),
                )
            if loaded.invoice_id and not entry.get("history"):
                invoices.append(loaded.invoice_id)
        self.flush_calls()
        return [self.open_case(invoice_id) for invoice_id in invoices]

    def open_case(self, invoice_id: int) -> str:
        with Session(self.engine) as session, session.begin():
            case = store.open_case(session, session.get(db.Invoice, invoice_id), self.clock.now())
            case_id = case.id
        self.run(case_id)
        return case_id

    # -- analyst actions ----------------------------------------------------------------

    def approve(self, case_id: str, message_id: int, body_sha256: str, actor="analyst") -> None:
        with self._locks[case_id]:
            with Session(self.engine) as session, session.begin():
                message = session.get(db.Message, message_id)
                if message is None or message.case_id != case_id:
                    raise ApprovalError("that message does not belong to this case")
                if body_sha256 != store.body_hash(message.body):
                    raise ApprovalError("the text changed since it was shown: review it again")
                if message.sent_at:
                    return  # a second click
                status = session.get(db.Case, case_id).status
                if status != Status.AWAITING_APPROVAL:
                    raise ApprovalError(f"case is {status}, not awaiting approval")
                self._record(session, message, body_sha256, actor, "approve", None)
            fault_point("after_approval")
            try:
                self._resume(case_id, "approval", {"action": "approve"})
            except SendBusy:
                return  # a concurrent approval got there first
            self.run(case_id)

    def _record(self, session, message, sha, actor, decision, reason) -> None:
        now = self.clock.now()
        session.add(
            db.Approval(
                message_id=message.id,
                body_sha256=sha,
                actor=actor,
                decision=decision,
                reason=reason,
                at=now,
            )
        )
        store.log(session, message.case_id, decision, now, message_id=message.id, actor=actor)

    def edit_draft(self, case_id: str, message_id: int, body: str) -> str:
        """Any earlier approval stops matching the new text."""
        with self._locks[case_id], Session(self.engine) as session, session.begin():
            message = session.get(db.Message, message_id)
            if message is None or message.case_id != case_id or message.sent_at:
                raise ApprovalError("only an unsent draft of this case can be edited")
            message.body, message.body_sha256 = body, store.body_hash(body)
            store.log(session, case_id, "draft_edited", self.clock.now(), message_id=message_id)
            return message.body_sha256

    def reject(self, case_id: str, reason: str, action: str, actor: str = "analyst") -> None:
        if action not in ("accept", "rework") or not reason.strip():
            raise ApprovalError("give a reason and choose accept or rework")
        with self._locks[case_id]:
            with Session(self.engine) as session, session.begin():
                status = session.get(db.Case, case_id).status
                if status not in (Status.AWAITING_APPROVAL, Status.ESCALATED):
                    raise ApprovalError("there is nothing to reject on this case")
                drafts = [m for m in store.outbound(session, case_id) if not m.sent_at]
                if status == Status.AWAITING_APPROVAL:
                    self._record(session, drafts[-1], drafts[-1].body_sha256, actor, action, reason)
            waiting = self.waiting_for(case_id)
            expected = "approval" if status == Status.AWAITING_APPROVAL else "escalated"
            if waiting and waiting["type"] == expected:
                self._resume(case_id, expected, {"action": action, "reason": reason})
                return
            # The graph is mid-step (for example after a crash): record the decision now.
            # The send step will find the approval gone and will not send.
            if action != "accept":
                raise ApprovalError("this case is mid-step: recover it before asking for rework")
            with Session(self.engine) as session, session.begin():
                case = session.get(db.Case, case_id)
                store.move(session, case, Status.ACCEPTED, self.clock.now(), reason=reason)

    # -- time ---------------------------------------------------------------------------

    def advance(self, days: int) -> None:
        self.clock.advance(days)
        self.tick()

    def tick(self) -> None:
        """Delivers carrier replies and fires follow-up or escalation timers."""
        self.recover()
        with Session(self.engine) as session:
            waiting = session.scalars(
                select(db.Case.id)
                .where(db.Case.status == Status.AWAITING_CARRIER)
                .order_by(db.Case.id)
            ).all()
        for case_id in waiting:
            self._tick_case(case_id)

    def _tick_case(self, case_id: str) -> None:
        now = self.clock.now()
        with Session(self.engine) as session:
            processed = set(
                session.scalars(
                    select(db.Message.idempotency_key).where(
                        db.Message.case_id == case_id, db.Message.direction == "inbound"
                    )
                )
            )
        for reply in self.carrier.replies(case_id, now):
            if f"{case_id}:in:{reply['reply_id']}" not in processed:
                self._resume(case_id, "carrier", {"type": "reply", "reply": reply})
                return
        with Session(self.engine) as session:
            case = session.get(db.Case, case_id)
            first_sent = min(m.sent_at for m in store.outbound(session, case_id) if m.sent_at)
            due = case.next_action_at
        if now >= first_sent + timedelta(days=ESCALATE_AFTER_DAYS):
            self._resume(case_id, "carrier", {"type": "overdue"})
        elif due and now >= due:
            self._resume(case_id, "carrier", {"type": "follow_up"})
