"""Builds rules-engine inputs from stored documents, and writes the engine's result to a case."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import models as db
from app.domain import models as m
from app.domain.audit import audit
from app.extraction.schema import Extraction


def _extraction(document: db.Document) -> Extraction:
    return Extraction.model_validate(document.extracted_json)


def _source(document: db.Document) -> m.Source:
    return m.Source(document_id=document.id, pages=_extraction(document).pages)


def shipment_documents(session: Session, shipment_id: int, doc_type: str) -> list[db.Document]:
    documents = session.scalars(
        select(db.Document)
        .where(db.Document.shipment_id == shipment_id, db.Document.type == doc_type)
        .order_by(db.Document.id)
    )
    return [d for d in documents if _extraction(d).readable]


def agreements(session: Session, carrier_id: int) -> tuple[m.Agreement, ...]:
    carrier = session.get(db.Carrier, carrier_id)
    sources = {}
    for document in session.scalars(select(db.Document).where(db.Document.type == "agreement")):
        extraction = _extraction(document)
        if extraction.readable and extraction.fields["scac"] == carrier.scac:
            sources[extraction.fields["version"]] = _source(document)
    result = []
    for row in session.scalars(
        select(db.RateAgreement).where(db.RateAgreement.carrier_id == carrier_id)
    ):
        rates = session.scalars(select(db.LaneRate).where(db.LaneRate.agreement_id == row.id))
        fees = session.scalars(
            select(db.AccessorialFee).where(db.AccessorialFee.agreement_id == row.id)
        )
        result.append(
            m.Agreement(
                source=sources[row.version],
                version=row.version,
                effective_from=row.effective_from,
                effective_to=row.effective_to,
                discount=row.discount,
                minimum=row.minimum,
                fuel_percent=row.fuel_percent,
                lane_rates={
                    (r.origin_zip3, r.dest_zip3, r.freight_class): r.rate_per_cwt for r in rates
                },
                fees={f.code: f.amount for f in fees},
            )
        )
    return tuple(result)


def domain_invoice(session: Session, row: db.Invoice) -> m.Invoice:
    shipment = session.get(db.Shipment, row.shipment_id)
    lines = session.scalars(
        select(db.InvoiceLine)
        .where(db.InvoiceLine.invoice_id == row.id)
        .order_by(db.InvoiceLine.id)
    )
    return m.Invoice(
        source=_source(session.get(db.Document, row.document_id)),
        invoice_id=row.id,
        carrier_id=row.carrier_id,
        pro_number=shipment.pro_number,
        number=row.number,
        received_date=row.received_date,
        billed_weight_lb=row.billed_weight_lb,
        billed_class=row.billed_class,
        charges=tuple(m.Charge(code=line.code, amount=line.amount) for line in lines),
        total=row.total,
        corrects_invoice_id=row.corrects_invoice_id,
        void=row.status == "void",
    )


def pods_conflict(pods: list[db.Document]) -> bool:
    """Two delivery records that disagree about a service: neither can be trusted alone."""
    seen: dict[str, str] = {}
    for pod in pods:
        for code, value in _extraction(pod).data().services.items():
            if value != "unknown" and seen.setdefault(code, value) != value:
                return True
    return False


def audit_input(session: Session, row: db.Invoice) -> m.AuditInput:
    bols = shipment_documents(session, row.shipment_id, "bol")
    pods = shipment_documents(session, row.shipment_id, "pod")
    certificates = shipment_documents(session, row.shipment_id, "certificate")
    bol = pod = certificate = None
    if bols:
        data = _extraction(bols[-1]).data()
        bol = m.BillOfLading(
            source=_source(bols[-1]),
            ship_date=data.ship_date,
            origin_zip=data.origin_zip,
            dest_zip=data.dest_zip,
            weight_lb=data.weight_lb,
            units=tuple(m.HandlingUnit(**u.model_dump()) for u in data.units),
            requested=frozenset(data.requested),
        )
    if pods:
        pod = m.ProofOfDelivery(
            source=_source(pods[-1]), services=_extraction(pods[-1]).data().services
        )
    if certificates:
        data = _extraction(certificates[-1]).data()
        certificate = m.WeightCertificate(
            source=_source(certificates[-1]),
            weight_lb=data.certified_weight_lb,
            units=tuple(m.HandlingUnit(**u.model_dump()) for u in data.units) or None,
        )
    earlier = session.scalars(
        select(db.Invoice).where(
            db.Invoice.carrier_id == row.carrier_id, db.Invoice.shipment_id == row.shipment_id
        )
    )
    return m.AuditInput(
        invoice=domain_invoice(session, row),
        agreements=agreements(session, row.carrier_id),
        bol=bol,
        pod=pod,
        certificate=certificate,
        earlier_invoices=tuple(
            domain_invoice(session, e)
            for e in earlier
            if (e.received_date, e.id) < (row.received_date, row.id)
        ),
    )


def audit_case(session: Session, case: db.Case, invoice: db.Invoice) -> m.AuditResult:
    result = audit(audit_input(session, invoice))
    case.decision = result.decision.value
    case.expected_total = result.expected_total
    case.disputed_amount = result.disputed_amount
    case.flags = [flag.value for flag in result.flags]
    case.calculation = result.model_dump(mode="json")
    session.execute(delete(db.Finding).where(db.Finding.case_id == case.id))
    session.add_all(
        db.Finding(
            case_id=case.id,
            type=f.type.value,
            action=f.action.value,
            reason=f.reason,
            charge_code=f.charge_code,
            expected=f.expected,
            billed=f.billed,
            delta=f.delta,
            evidence_json=[e.model_dump() for e in f.evidence],
        )
        for f in result.findings
    )
    return result
