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
from app.agent.graph import Deps, build_graph
from app.agent.outbox import Outbox
from app.clock import Clock
from app.db import models as db
from app.db.base import make_engine
from app.domain.lifecycle import ESCALATE_AFTER_DAYS, Status
from app.extraction.ingest import Extractor, Ingestor, pattern_extractor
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
    ):
        work_dir.mkdir(parents=True, exist_ok=True)
        self.engine = make_engine(database_url)
        self.clock = Clock(self.engine)
        self.carrier = carrier
        self.ingestor = Ingestor(work_dir / "uploads", extractor)
        self.outbox = Outbox(self.engine, carrier, self.clock)
        self._checkpoints = sqlite3.connect(work_dir / "checkpoints.db", check_same_thread=False)
        self.graph = build_graph(
            Deps(self.engine, self.clock, brain or FakeBrain(), self.ingestor, self.outbox),
            SqliteSaver(self._checkpoints),
        )
        self._locks: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)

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
            if not snapshot.values:
                self.graph.invoke({"case_id": case_id}, config, durability="sync")
            elif snapshot.next and self.waiting_for(case_id) is None:
                self.graph.invoke(None, config, durability="sync")

    def _resume(self, case_id: str, expected: str, value: dict) -> bool:
        with self._locks[case_id]:
            waiting = self.waiting_for(case_id)
            if waiting is None or waiting["type"] != expected:
                return False
            self.graph.invoke(Command(resume=value), self._config(case_id), durability="sync")
            return True

    # -- loading ------------------------------------------------------------------------

    def load_dataset(self, documents: Path) -> list[str]:
        manifest = json.loads((documents / "manifest.json").read_text())
        order = {"agreement": 0, "invoice": 2}
        manifest.sort(key=lambda e: (order.get(e["type"], 1), e.get("received_date", "")))
        invoices: list[int] = []
        for entry in manifest:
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
            self._resume(case_id, "approval", {"action": "approve"})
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
            waiting = self.waiting_for(case_id)
            if waiting is None or waiting["type"] not in ("approval", "escalated"):
                raise ApprovalError("there is nothing to reject on this case")
            if waiting["type"] == "approval":
                with Session(self.engine) as session, session.begin():
                    message = session.get(db.Message, waiting["message_id"])
                    self._record(session, message, message.body_sha256, actor, action, reason)
            self._resume(case_id, waiting["type"], {"action": action, "reason": reason})

    # -- time ---------------------------------------------------------------------------

    def advance(self, days: int) -> None:
        self.clock.advance(days)
        self.tick()

    def tick(self) -> None:
        """Delivers carrier replies and fires follow-up or escalation timers."""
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
