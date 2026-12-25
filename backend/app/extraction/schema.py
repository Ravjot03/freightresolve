"""Typed fields read from documents. Every value remembers its page."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal["invoice", "bol", "pod", "certificate", "agreement", "letter"]
MIN_CONFIDENCE = 0.9  # below this a person has to look


class Charge(BaseModel):
    code: str
    amount: Decimal


class Unit(BaseModel):
    length_in: Decimal
    width_in: Decimal
    height_in: Decimal


class Fields(BaseModel):
    scac: str


class InvoiceFields(Fields):
    pro_number: str
    invoice_number: str
    invoice_date: date
    corrects_invoice: str | None = None
    billed_weight_lb: Decimal
    billed_class: str
    total: Decimal
    charges: list[Charge]


class BolFields(Fields):
    pro_number: str
    ship_date: date
    origin_zip: str
    dest_zip: str
    weight_lb: Decimal
    units: list[Unit] = Field(min_length=1)
    requested: list[str]


class PodFields(Fields):
    pro_number: str
    delivery_date: date
    services: dict[str, Literal["yes", "no", "unknown"]]


class CertificateFields(Fields):
    pro_number: str
    certificate_number: str
    certified_weight_lb: Decimal
    units: list[Unit] = []


class LaneRateRow(BaseModel):
    origin_zip3: str
    dest_zip3: str
    freight_class: str
    rate_per_cwt: Decimal


class AgreementFields(Fields):
    carrier_name: str
    version: int
    effective_from: date
    effective_to: date | None = None
    discount_percent: Decimal
    minimum_charge: Decimal
    fuel_percent: Decimal
    fees: list[Charge] = Field(min_length=1)
    lane_rates: list[LaneRateRow] = Field(min_length=1)


FIELD_MODELS: dict[str, type[Fields]] = {
    "invoice": InvoiceFields,
    "bol": BolFields,
    "pod": PodFields,
    "certificate": CertificateFields,
    "agreement": AgreementFields,
}


class Extraction(BaseModel):
    type: DocType
    fields: dict  # validated against FIELD_MODELS[type] when confidence is high enough
    pages: dict[str, int] = {}
    confidence: float

    @property
    def readable(self) -> bool:
        return self.confidence >= MIN_CONFIDENCE

    def data(self):
        return FIELD_MODELS[self.type].model_validate(self.fields)
