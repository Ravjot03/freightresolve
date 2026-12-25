"""Typed inputs and outputs of the rules engine. Pure data, no I/O."""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

LINEHAUL = "linehaul"
FUEL = "fuel"


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Source(Frozen):
    """Where facts came from: a document and the page of each field (page 1 if unlisted)."""

    document_id: int
    pages: dict[str, int] = Field(default_factory=dict)

    def ref(self, field: str) -> "Evidence":
        return Evidence(document_id=self.document_id, page=self.pages.get(field, 1), field=field)


class Evidence(Frozen):
    document_id: int
    page: int
    field: str


class Service(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class HandlingUnit(Frozen):
    length_in: Decimal
    width_in: Decimal
    height_in: Decimal


class Agreement(Frozen):
    source: Source
    version: int
    effective_from: date
    effective_to: date | None = None
    discount: Decimal
    minimum: Decimal
    fuel_percent: Decimal
    lane_rates: dict[tuple[str, str, str], Decimal]  # (origin zip3, dest zip3, class) -> per CWT
    fees: dict[str, Decimal]

    def in_force(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


class BillOfLading(Frozen):
    source: Source
    ship_date: date
    origin_zip: str
    dest_zip: str
    weight_lb: Decimal
    units: tuple[HandlingUnit, ...]
    requested: frozenset[str] = frozenset()


class ProofOfDelivery(Frozen):
    source: Source
    services: dict[str, Service] = Field(default_factory=dict)  # unlisted means unknown


class WeightCertificate(Frozen):
    source: Source
    weight_lb: Decimal
    units: tuple[HandlingUnit, ...] | None = None  # None: dimensions were not re-measured


class Charge(Frozen):
    code: str  # linehaul, fuel, or an accessorial code
    amount: Decimal


class Invoice(Frozen):
    source: Source
    invoice_id: int
    carrier_id: int
    pro_number: str
    number: str
    received_date: date
    billed_weight_lb: Decimal
    billed_class: str
    charges: tuple[Charge, ...]
    total: Decimal
    corrects_invoice_id: int | None = None
    void: bool = False


class AuditInput(Frozen):
    invoice: Invoice
    agreements: tuple[Agreement, ...]  # all versions for the invoice's carrier
    bol: BillOfLading | None = None
    pod: ProofOfDelivery | None = None
    certificate: WeightCertificate | None = None
    certificate_unreadable: bool = False
    earlier_invoices: tuple[Invoice, ...] = ()


class FindingType(StrEnum):
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    RATE_MISMATCH = "RATE_MISMATCH"
    FUEL_MISMATCH = "FUEL_MISMATCH"
    UNSUPPORTED_ACCESSORIAL = "UNSUPPORTED_ACCESSORIAL"
    REWEIGH_RECLASS = "REWEIGH_RECLASS"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"


class Decision(StrEnum):
    PAY = "PAY"
    DISPUTE = "DISPUTE"
    REQUEST_DOCUMENTS = "REQUEST_DOCUMENTS"
    ESCALATE = "ESCALATE"


class Flag(StrEnum):
    UNDERBILLED = "UNDERBILLED"
    TOTAL_DOES_NOT_ADD_UP = "TOTAL_DOES_NOT_ADD_UP"
    POSSIBLE_REBILL = "POSSIBLE_REBILL"
    REQUEST_WEIGHT_CERTIFICATE = "REQUEST_WEIGHT_CERTIFICATE"


class Finding(Frozen):
    type: FindingType
    action: Decision
    reason: str
    expected: Decimal | None = None
    billed: Decimal | None = None
    delta: Decimal | None = None
    charge_code: str | None = None
    evidence: tuple[Evidence, ...] = Field(min_length=1)


class CalcLine(Frozen):
    code: str
    billed: Decimal
    expected: Decimal | None


class AuditResult(Frozen):
    decision: Decision
    findings: tuple[Finding, ...] = ()
    flags: tuple[Flag, ...] = ()
    lines: tuple[CalcLine, ...]
    billed_total: Decimal
    expected_total: Decimal | None = None
    disputed_amount: Decimal | None = None
    agreement_version: int | None = None
    freight_class: str | None = None
    priced_weight_lb: Decimal | None = None

    @property
    def is_clean(self) -> bool:
        return self.decision is Decision.PAY and not self.findings and not self.flags
