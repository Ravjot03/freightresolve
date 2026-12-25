"""Stores a document once (by hash) and turns its fields into shipments, invoices and rates."""

import hashlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db
from app.extraction.patterns import parse
from app.extraction.schema import Extraction
from app.extraction.text import PageText, pypdf_reader

Extractor = Callable[[Path, str], tuple[list[str], Extraction]]
MIN_OCR_CONFIDENCE = 0.85


def make_extractor(reader: Callable[[Path], PageText], parser=parse) -> Extractor:
    """`parser` turns page texts into fields: text patterns, or the model."""

    def extract(path: Path, doc_type: str) -> tuple[list[str], Extraction]:
        text = reader(path)
        extraction = parser(text.pages, doc_type)
        if text.ocr_confidence is not None:
            poor = text.ocr_confidence < MIN_OCR_CONFIDENCE
            # On a scan, lines that do not add up most likely mean a misread.
            if doc_type == "invoice" and extraction.readable:
                data = extraction.data()
                poor = poor or sum(c.amount for c in data.charges) != data.total
            if poor:
                extraction.confidence = min(extraction.confidence, 0.5)
        return text.pages, extraction

    return extract


pattern_extractor = make_extractor(pypdf_reader)


@dataclass
class Ingested:
    document_id: int
    invoice_id: int | None
    readable: bool
    duplicate: bool = False


class Ingestor:
    def __init__(self, store_dir: Path, extractor: Extractor = pattern_extractor):
        self.store_dir = store_dir
        self.extractor = extractor

    def ingest(
        self,
        session: Session,
        path: Path,
        doc_type: str,
        *,
        received_date: date | None = None,
        history: bool = False,
    ) -> Ingested:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        existing = session.scalar(select(db.Document).where(db.Document.sha256 == digest))
        if existing:
            invoice = session.scalar(
                select(db.Invoice).where(db.Invoice.document_id == existing.id)
            )
            return Ingested(existing.id, invoice.id if invoice else None, True, duplicate=True)

        self.store_dir.mkdir(parents=True, exist_ok=True)
        stored = self.store_dir / f"{digest}.pdf"
        shutil.copyfile(path, stored)
        pages, extraction = self.extractor(stored, doc_type)
        document = db.Document(
            type=doc_type,
            file_path=str(stored),
            sha256=digest,
            parsed_text="\f".join(pages),
            extracted_json=extraction.model_dump(mode="json"),
            confidence=extraction.confidence,
        )
        session.add(document)
        session.flush()
        if not extraction.readable:
            return Ingested(document.id, None, False)

        data = extraction.data()
        if doc_type == "agreement":
            self._agreement(session, data)
            return Ingested(document.id, None, True)

        carrier = session.scalar(select(db.Carrier).where(db.Carrier.scac == data.scac))
        if carrier is None:
            document.confidence = 0.0  # unknown carrier: a person has to look
            return Ingested(document.id, None, False)
        shipment = session.scalar(
            select(db.Shipment).where(
                db.Shipment.carrier_id == carrier.id, db.Shipment.pro_number == data.pro_number
            )
        )
        if shipment is None:
            shipment = db.Shipment(carrier_id=carrier.id, pro_number=data.pro_number)
            session.add(shipment)
            session.flush()
        document.shipment_id = shipment.id
        if doc_type == "bol":
            shipment.ship_date = data.ship_date
            shipment.origin_zip, shipment.dest_zip = data.origin_zip, data.dest_zip
        if doc_type != "invoice":
            return Ingested(document.id, None, True)

        corrects = None
        if data.corrects_invoice:
            corrects = session.scalar(
                select(db.Invoice).where(
                    db.Invoice.carrier_id == carrier.id,
                    db.Invoice.shipment_id == shipment.id,
                    db.Invoice.number == data.corrects_invoice,
                )
            )
            if corrects:
                corrects.status = "superseded"
        invoice = db.Invoice(
            carrier_id=carrier.id,
            shipment_id=shipment.id,
            document_id=document.id,
            number=data.invoice_number,
            received_date=received_date or data.invoice_date,
            total=data.total,
            billed_weight_lb=data.billed_weight_lb,
            billed_class=data.billed_class,
            corrects_invoice_id=corrects.id if corrects else None,
            status="history" if history else "open",
        )
        session.add(invoice)
        session.flush()
        session.add_all(
            db.InvoiceLine(invoice_id=invoice.id, code=c.code, amount=c.amount)
            for c in data.charges
        )
        return Ingested(document.id, invoice.id, True)

    def _agreement(self, session: Session, data) -> None:
        carrier = session.scalar(select(db.Carrier).where(db.Carrier.scac == data.scac))
        if carrier is None:
            carrier = db.Carrier(name=data.carrier_name, scac=data.scac)
            session.add(carrier)
            session.flush()
        hundred = Decimal(100)
        agreement = db.RateAgreement(
            carrier_id=carrier.id,
            version=data.version,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            discount=data.discount_percent / hundred,
            minimum=data.minimum_charge,
            fuel_percent=data.fuel_percent / hundred,
        )
        session.add(agreement)
        session.flush()
        session.add_all(
            db.LaneRate(agreement_id=agreement.id, **row.model_dump()) for row in data.lane_rates
        )
        session.add_all(
            db.AccessorialFee(agreement_id=agreement.id, code=f.code, amount=f.amount)
            for f in data.fees
        )
