"""Tables from PRD section 9."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, ExactDecimal, Money


class Carrier(Base):
    __tablename__ = "carriers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    scac: Mapped[str] = mapped_column(String(4), unique=True)


class RateAgreement(Base):
    __tablename__ = "rate_agreements"
    __table_args__ = (UniqueConstraint("carrier_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    carrier_id: Mapped[int] = mapped_column(ForeignKey("carriers.id"))
    version: Mapped[int]
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    discount: Mapped[Decimal] = mapped_column(ExactDecimal)
    minimum: Mapped[Decimal] = mapped_column(Money)
    fuel_percent: Mapped[Decimal] = mapped_column(ExactDecimal)


class LaneRate(Base):
    __tablename__ = "lane_rates"
    agreement_id: Mapped[int] = mapped_column(ForeignKey("rate_agreements.id"), primary_key=True)
    origin_zip3: Mapped[str] = mapped_column(String(3), primary_key=True)
    dest_zip3: Mapped[str] = mapped_column(String(3), primary_key=True)
    freight_class: Mapped[str] = mapped_column(String(5), primary_key=True)
    rate_per_cwt: Mapped[Decimal] = mapped_column(ExactDecimal)


class AccessorialFee(Base):
    __tablename__ = "accessorial_fees"
    agreement_id: Mapped[int] = mapped_column(ForeignKey("rate_agreements.id"), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Money)


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (UniqueConstraint("carrier_id", "pro_number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    carrier_id: Mapped[int] = mapped_column(ForeignKey("carriers.id"))
    pro_number: Mapped[str]
    ship_date: Mapped[date | None]  # unknown until the BOL arrives
    origin_zip: Mapped[str | None] = mapped_column(String(5))
    dest_zip: Mapped[str | None] = mapped_column(String(5))


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    shipment_id: Mapped[int | None] = mapped_column(ForeignKey("shipments.id"))
    type: Mapped[str] = mapped_column(String(32))
    file_path: Mapped[str]
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    parsed_text: Mapped[str | None] = mapped_column(Text)
    extracted_json: Mapped[dict | None] = mapped_column(JSON)
    confidence: Mapped[float | None]


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    carrier_id: Mapped[int] = mapped_column(ForeignKey("carriers.id"))
    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.id"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    number: Mapped[str]
    received_date: Mapped[date]
    total: Mapped[Decimal] = mapped_column(Money)
    billed_weight_lb: Mapped[Decimal | None] = mapped_column(ExactDecimal)
    billed_class: Mapped[str | None] = mapped_column(String(5))
    corrects_invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
    status: Mapped[str] = mapped_column(String(16), default="open")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    code: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(Money)


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # FR-1001...
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), unique=True)
    status: Mapped[str] = mapped_column(String(32), default="NEW", index=True)
    decision: Mapped[str | None] = mapped_column(String(32))
    expected_total: Mapped[Decimal | None] = mapped_column(Money)
    disputed_amount: Mapped[Decimal | None] = mapped_column(Money)
    contest_by: Mapped[date]
    next_action_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)
    flags: Mapped[list | None] = mapped_column(JSON)
    calculation: Mapped[dict | None] = mapped_column(JSON)  # the rules engine's last result
    investigation: Mapped[dict | None] = mapped_column(JSON)
    recovered_amount: Mapped[Decimal | None] = mapped_column(Money)

    __mapper_args__ = {"version_id_col": version}


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str]
    charge_code: Mapped[str | None] = mapped_column(String(32))
    expected: Mapped[Decimal | None] = mapped_column(Money)
    billed: Mapped[Decimal | None] = mapped_column(Money)
    delta: Mapped[Decimal | None] = mapped_column(Money)
    evidence_json: Mapped[list] = mapped_column(JSON)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # outbound | inbound
    kind: Mapped[str] = mapped_column(String(24))  # dispute | document_request | follow_up | reply
    body: Mapped[str] = mapped_column(Text)
    body_sha256: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    sent_at: Mapped[datetime | None]


class Outbox(Base):
    __tablename__ = "outbox"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"))
    state: Mapped[str] = mapped_column(String(16))  # intent | sent | needs_human
    snapshot_json: Mapped[dict] = mapped_column(JSON)
    owner_pid: Mapped[int | None]
    result_json: Mapped[dict | None] = mapped_column(JSON)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"), index=True)
    body_sha256: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str]
    decision: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None]
    at: Mapped[datetime]


class ClockState(Base):
    """The one virtual clock."""

    __tablename__ = "clock"
    id: Mapped[int] = mapped_column(primary_key=True)
    now: Mapped[datetime]


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    type: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict] = mapped_column(JSON)
    at: Mapped[datetime]


class ModelCall(Base):
    __tablename__ = "model_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str | None] = mapped_column(String(16), index=True)
    node: Mapped[str] = mapped_column(String(32))
    model: Mapped[str]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[Decimal] = mapped_column(ExactDecimal)
    latency_ms: Mapped[int]
    at: Mapped[datetime]


APPEND_ONLY_TABLES = ("events", "approvals", "model_calls")
