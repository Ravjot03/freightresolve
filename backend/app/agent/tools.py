"""Read-only tools for the investigation step. Nothing here can send or change a status."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import facts, store
from app.db import models as db
from app.domain.models import AuditResult

MAX_TOOL_CALLS = 8
TOOL_NAMES = (
    "get_shipment",
    "get_documents",
    "get_document_text",
    "get_rate_agreement",
    "get_invoice_history",
    "get_audit_findings",
)


class ToolLimitReached(Exception):
    pass


class CaseTools:
    """Bound to one case: a tool cannot reach another shipment's documents."""

    def __init__(self, session: Session, case_id: str):
        self.session = session
        self.case = session.get(db.Case, case_id)
        self.invoice = store.invoice_chain(session, self.case)[-1]
        self.calls = 0

    def _document_ids(self) -> set[int]:
        rows = select(db.Document.id).where(db.Document.shipment_id == self.invoice.shipment_id)
        return set(self.session.scalars(rows))

    def _count(self) -> None:
        self.calls += 1
        if self.calls > MAX_TOOL_CALLS:
            raise ToolLimitReached(f"more than {MAX_TOOL_CALLS} tool calls")

    def get_shipment(self) -> dict:
        self._count()
        s = self.session.get(db.Shipment, self.invoice.shipment_id)
        return {
            "pro_number": s.pro_number,
            "ship_date": str(s.ship_date),
            "origin_zip": s.origin_zip,
            "dest_zip": s.dest_zip,
        }

    def get_documents(self) -> list[dict]:
        self._count()
        rows = self.session.scalars(
            select(db.Document).where(db.Document.shipment_id == self.invoice.shipment_id)
        )
        return [{"document_id": d.id, "type": d.type, "confidence": d.confidence} for d in rows]

    def get_document_text(self, document_id: int) -> str:
        self._count()
        document = self.session.get(db.Document, document_id)
        allowed = document is not None and (
            document.shipment_id == self.invoice.shipment_id or document.type == "agreement"
        )
        if not allowed:
            return "No such document for this case."
        return document.parsed_text or ""

    def get_rate_agreement(self) -> list[dict]:
        self._count()
        return [
            a.model_dump(mode="json", exclude={"lane_rates"})
            for a in facts.agreements(self.session, self.invoice.carrier_id)
        ]

    def get_invoice_history(self) -> list[dict]:
        self._count()
        rows = self.session.scalars(
            select(db.Invoice).where(db.Invoice.shipment_id == self.invoice.shipment_id)
        )
        return [
            {"number": i.number, "received": str(i.received_date), "total": str(i.total),
             "status": i.status}
            for i in rows
        ]  # fmt: skip

    def get_audit_findings(self) -> AuditResult:
        self._count()
        return AuditResult.model_validate(self.case.calculation)
