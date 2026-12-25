"""One LangGraph graph per case (PRD 7). The thread id is the case id.

A node that is re-run after a crash or an interrupt must be harmless: status moves are no-ops when
already done, drafts and replies are keyed, and sending goes through the outbox.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.agent import facts, outbox, store
from app.agent.brain import Brain, DraftContext, template
from app.agent.guard import draft_problems, guard_decision
from app.agent.tools import CaseTools
from app.clock import Clock
from app.db import models as db
from app.domain.lifecycle import Status
from app.domain.models import AuditResult, Decision, FindingType
from app.extraction.ingest import Ingestor


class CaseState(TypedDict, total=False):
    case_id: str
    goto: str
    kind: str  # what to draft next
    message_id: int
    reply: dict


@dataclass
class Deps:
    engine: Engine
    clock: Clock
    brain: Brain
    ingestor: Ingestor
    outbox: outbox.Outbox


def build_graph(deps: Deps, checkpointer):
    def now():
        return deps.clock.now()

    def audit_node(state: CaseState) -> CaseState:
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            if case.status != Status.NEW:
                return {"goto": "end" if case.status == Status.CLEAN else "investigate"}
            result = facts.audit_case(session, case, store.invoice_chain(session, case)[-1])
            store.log(session, case.id, "audited", now(), decision=result.decision.value)
            if result.is_clean:
                store.move(session, case, Status.CLEAN, now())
                return {"goto": "end"}
            store.move(session, case, Status.INVESTIGATING, now())
        return {"goto": "investigate"}

    def investigate_node(state: CaseState) -> CaseState:
        with Session(deps.engine) as session, session.begin():
            tools = CaseTools(session, state["case_id"])
            investigation = deps.brain.investigate(tools)
            tools.case.investigation = investigation.model_dump(mode="json")
            store.log(session, tools.case.id, "investigated", now(), tool_calls=tools.calls)
        return {"goto": "guard"}

    def guard_node(state: CaseState) -> CaseState:
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            rules = AuditResult.model_validate(case.calculation).decision
            recommended = Decision(case.investigation["recommended_decision"])
            final, disagreed = guard_decision(rules, recommended)
            case.decision = final.value
            if disagreed:
                store.log(
                    session, case.id, "model_disagreed", now(),
                    rules=rules.value, model=recommended.value, final=final.value,
                )  # fmt: skip
            if final in (Decision.ESCALATE, Decision.PAY):
                store.move(session, case, Status.ESCALATED, now(), why="needs a person")
                return {"goto": "escalated"}
            sent = [m for m in store.outbound(session, case.id) if m.sent_at]
            if final is Decision.REQUEST_DOCUMENTS:
                kind = "document_request"
            else:
                kind = "follow_up" if sent else "dispute"
        return {"goto": "draft", "kind": kind}

    def draft_node(state: CaseState) -> CaseState:
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            invoice = store.invoice_chain(session, case)[-1]
            shipment = session.get(db.Shipment, invoice.shipment_id)
            context = DraftContext(
                kind=state["kind"],
                case_id=case.id,
                invoice_number=invoice.number,
                pro_number=shipment.pro_number,
                carrier=session.get(db.Carrier, invoice.carrier_id).name,
                result=AuditResult.model_validate(case.calculation),
            )
            identifiers = {i.number for i in store.invoice_chain(session, case)}
            identifiers |= {shipment.pro_number, case.id}
            # One retry, then the fixed template.
            for attempt in (1, 2):
                body = deps.brain.draft(context)
                problems = draft_problems(body, context.result, identifiers)
                if not problems:
                    break
                store.log(
                    session, case.id, "draft_rejected", now(),
                    attempt=attempt, problems=problems,
                )  # fmt: skip
            else:
                body = template(context)

            messages = store.outbound(session, case.id)
            settled = set(session.scalars(select(db.Outbox.message_id)))
            rejected = set(
                session.scalars(
                    select(db.Approval.message_id).where(db.Approval.decision != "approve")
                )
            )
            current = messages[-1] if messages else None
            if current and not current.sent_at and current.id not in settled | rejected:
                message = current  # this node is running again: keep the same key
                message.body, message.kind = body, context.kind
                message.body_sha256 = store.body_hash(body)
            else:
                action = "request" if context.kind == "document_request" else context.kind
                message = db.Message(
                    case_id=case.id,
                    direction="outbound",
                    kind=context.kind,
                    body=body,
                    body_sha256=store.body_hash(body),
                    idempotency_key=f"{case.id}:{action}:{len(messages) + 1}",
                )
                session.add(message)
                session.flush()
            store.log(session, case.id, "drafted", now(), message_id=message.id)
            store.move(session, case, Status.AWAITING_APPROVAL, now())
            message_id = message.id
        return {"goto": "approval", "message_id": message_id}

    def approval_node(state: CaseState) -> CaseState:
        answer = interrupt({"type": "approval", "message_id": state["message_id"]})
        if answer["action"] == "approve":
            return {"goto": "send"}
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            if answer["action"] == "accept":
                store.move(session, case, Status.ACCEPTED, now(), reason=answer["reason"])
                return {"goto": "end"}
            store.move(session, case, Status.INVESTIGATING, now(), reason=answer["reason"])
        return {"goto": "investigate"}

    def send_node(state: CaseState) -> CaseState:
        outcome = deps.outbox.send(state["message_id"])
        if outcome == outbox.BUSY:
            raise RuntimeError("another worker is sending this message")
        if outcome == outbox.SENT:
            return {"goto": "wait"}
        with Session(deps.engine) as session:
            status = session.get(db.Case, state["case_id"]).status
        return {"goto": "escalated" if status == Status.ESCALATED else "end"}

    def wait_node(state: CaseState) -> CaseState:
        answer = interrupt({"type": "carrier"})
        if answer["type"] == "reply":
            return {"goto": "ingest_reply", "reply": answer["reply"]}
        if answer["type"] == "follow_up":
            return {"goto": "draft", "kind": "follow_up"}
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            store.move(session, case, Status.ESCALATED, now(), why="no resolution in 60 days")
        return {"goto": "escalated"}

    def ingest_reply_node(state: CaseState) -> CaseState:
        reply = state["reply"]
        key = f"{state['case_id']}:in:{reply['reply_id']}"
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            seen = session.scalar(select(db.Message).where(db.Message.idempotency_key == key))
            if seen is None:
                session.add(
                    db.Message(
                        case_id=case.id,
                        direction="inbound",
                        kind="reply",
                        body=reply["text"],
                        body_sha256=store.body_hash(reply["text"]),
                        idempotency_key=key,
                        sent_at=now(),
                    )
                )
                # Attachments are data: they are read for their fields and nothing else.
                for attachment in reply["files"]:
                    deps.ingestor.ingest(
                        session,
                        Path(attachment["path"]),
                        attachment["type"],
                        received_date=now().date(),
                    )
                store.log(session, case.id, "reply_received", now(), reply_id=reply["reply_id"])
            store.move(session, case, Status.VERIFYING, now())
        return {"goto": "verify"}

    def verify_node(state: CaseState) -> CaseState:
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            if case.status != Status.VERIFYING:
                return {"goto": "end" if case.status == Status.RESOLVED else "investigate"}
            chain = store.invoice_chain(session, case)
            first, latest = chain[0], chain[-1]
            pods = facts.shipment_documents(session, latest.shipment_id, "pod")
            was_duplicate = any(
                f == FindingType.DUPLICATE_INVOICE
                for f in session.scalars(
                    select(db.Finding.type).where(db.Finding.case_id == case.id)
                )
            )
            # Re-audited from scratch. A voided duplicate is corrected by a zero bill.
            voided = was_duplicate and latest is not first and latest.total == 0
            if not voided:
                result = facts.audit_case(session, case, latest)
            if facts.pods_conflict(pods):
                why = "the carrier's evidence conflicts with ours"
                store.move(session, case, Status.ESCALATED, now(), why=why)
                return {"goto": "escalated"}
            if voided or result.is_clean:
                case.recovered_amount = first.total - latest.total
                case.next_action_at = None
                store.move(session, case, Status.RESOLVED, now(), invoice=latest.number)
                return {"goto": "end"}
            store.move(session, case, Status.INVESTIGATING, now(), why="re-audit did not pass")
        return {"goto": "investigate"}

    def escalated_node(state: CaseState) -> CaseState:
        answer = interrupt({"type": "escalated"})
        with Session(deps.engine) as session, session.begin():
            case = session.get(db.Case, state["case_id"])
            if answer["action"] == "accept":
                store.move(session, case, Status.ACCEPTED, now(), reason=answer["reason"])
                return {"goto": "end"}
            store.move(session, case, Status.INVESTIGATING, now(), reason=answer["reason"])
        return {"goto": "investigate"}

    nodes = {
        "audit": (audit_node, ("investigate",)),
        "investigate": (investigate_node, ("guard",)),
        "guard": (guard_node, ("draft", "escalated")),
        "draft": (draft_node, ("approval",)),
        "approval": (approval_node, ("send", "investigate")),
        "send": (send_node, ("wait", "escalated")),
        "wait": (wait_node, ("ingest_reply", "draft", "escalated")),
        "ingest_reply": (ingest_reply_node, ("verify",)),
        "verify": (verify_node, ("investigate", "escalated")),
        "escalated": (escalated_node, ("investigate",)),
    }
    builder = StateGraph(CaseState)
    for name, (function, _) in nodes.items():
        builder.add_node(name, function)
    builder.add_edge(START, "audit")
    for name, (_, targets) in nodes.items():
        routes = {target: target for target in targets} | {"end": END}
        builder.add_conditional_edges(name, lambda state: state["goto"], routes)
    return builder.compile(checkpointer=checkpointer)
