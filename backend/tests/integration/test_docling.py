"""Real OCR on a few development documents (downloads the local models on first run)."""

import json
from decimal import Decimal

import pytest

from app.extraction.ingest import make_extractor
from app.extraction.text import docling_reader


@pytest.fixture(scope="module")
def extract():
    return make_extractor(docling_reader)


def pick(dataset, **wanted):
    documents = json.loads((dataset / "truth/documents.json").read_text())
    cases = json.loads((dataset / "truth/cases.json").read_text())
    development = {c["pro_number"] for c in cases if c["split"] == "development"}
    for name, doc in sorted(documents.items()):
        if name.split("-")[0] in development and all(doc[k] == v for k, v in wanted.items()):
            return name, doc
    raise LookupError(wanted)


def test_scanned_invoice_is_read(extract, dataset):
    name, doc = pick(dataset, type="invoice", scanned=True)
    _, extraction = extract(dataset / "documents" / name, "invoice")
    assert extraction.readable
    data = extraction.data()
    assert data.invoice_number == doc["fields"]["invoice_number"]
    assert data.total == Decimal(doc["fields"]["total"])
    assert extraction.pages["total"] == 1


def test_unreadable_scan_is_flagged_not_guessed(extract, dataset):
    name, _ = pick(dataset, unreadable=True)
    _, extraction = extract(dataset / "documents" / name, "pod")
    assert not extraction.readable
