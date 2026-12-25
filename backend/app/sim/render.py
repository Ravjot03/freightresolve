"""Renders carrier paperwork to PDF. Used by the data generator and the carrier simulator.

A document is a plain dict: {"type", "carrier", "fields": [[key, value]], "tables": [...],
"notes": [str]}. Three layouts print the same facts with different labels and arrangement.
"""

import io
import random
from datetime import date
from decimal import Decimal

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

WIDTH, HEIGHT = letter
MARGIN = 54

TITLES = {
    "invoice": ("FREIGHT INVOICE", "Carrier Freight Bill", "INVOICE"),
    "bol": ("BILL OF LADING", "Straight Bill of Lading", "BOL"),
    "pod": ("PROOF OF DELIVERY", "Delivery Receipt", "POD"),
    "certificate": ("WEIGHT AND INSPECTION CERTIFICATE", "Certified Reweigh Record", "W&I CERT"),
    "agreement": ("RATE AGREEMENT", "Contract Pricing Schedule", "PRICING TARIFF"),
    "letter": ("CARRIER CORRESPONDENCE", "Carrier Reply", "REPLY"),
}

LABELS = {
    "pro_number": ("PRO Number", "Tracking No.", "PRO#"),
    "invoice_number": ("Invoice Number", "Bill No.", "INV#"),
    "invoice_date": ("Invoice Date", "Billing Date", "DATE"),
    "corrects_invoice": ("Corrects Invoice", "Replaces Bill No.", "CORR-TO"),
    "billed_weight_lb": ("Billed Weight (lb)", "Charged Weight, lbs", "WT-LB"),
    "billed_class": ("Freight Class", "Rated Class", "CLASS"),
    "total": ("Total Due", "Amount Payable", "TOTAL"),
    "ship_date": ("Ship Date", "Pickup Date", "SHIPPED"),
    "origin_zip": ("Origin ZIP", "Shipper Postal Code", "ORIG"),
    "dest_zip": ("Destination ZIP", "Consignee Postal Code", "DEST"),
    "weight_lb": ("Total Weight (lb)", "Gross Weight, lbs", "WT-LB"),
    "requested_services": ("Requested Services", "Special Services Ordered", "SVC-REQ"),
    "delivery_date": ("Delivery Date", "Date Delivered", "DLVD"),
    "certificate_number": ("Certificate Number", "Inspection Ref.", "CERT#"),
    "certified_weight_lb": ("Certified Weight (lb)", "Verified Scale Weight, lbs", "CERT-WT"),
    "version": ("Agreement Version", "Schedule Revision", "VER"),
    "effective_from": ("Effective From", "Valid Starting", "EFF"),
    "effective_to": ("Effective To", "Valid Through", "EXP"),
    "discount_percent": ("Linehaul Discount %", "Discount Off Gross %", "DISC%"),
    "minimum_charge": ("Minimum Charge", "Floor Charge per Shipment", "MIN"),
    "fuel_percent": ("Fuel Surcharge %", "Fuel Adjustment %", "FSC%"),
}

FONTS = (
    ("Helvetica", "Helvetica-Bold"),
    ("Times-Roman", "Times-Bold"),
    ("Courier", "Courier-Bold"),
)


class _Page:
    def __init__(self, layout: int):
        self.buffer = io.BytesIO()
        self.canvas = Canvas(self.buffer, pagesize=letter, invariant=1)
        self.font, self.bold = FONTS[layout]
        self.y = HEIGHT - MARGIN

    def text(self, x, text, size=10, bold=False):
        self.canvas.setFont(self.bold if bold else self.font, size)
        self.canvas.drawString(x, self.y, str(text))

    def down(self, amount=16):
        self.y -= amount
        if self.y < MARGIN:
            self.canvas.showPage()
            self.y = HEIGHT - MARGIN

    def finish(self) -> bytes:
        self.canvas.save()
        return self.buffer.getvalue()


DATE_FORMATS = ("%Y-%m-%d", "%b %d, %Y", "%m/%d/%Y")


def _show(value, layout: int) -> str:
    if isinstance(value, date):
        return value.strftime(DATE_FORMATS[layout])
    if isinstance(value, Decimal):
        return f"${value:,.2f}"
    return str(value)


def _header(page: _Page, layout: int, doc: dict) -> None:
    title = TITLES[doc["type"]][layout]
    if layout == 0:
        page.text(MARGIN, title, 16, bold=True)
        page.down(20)
        page.text(MARGIN, doc["carrier"], 12)
    elif layout == 1:
        page.text(MARGIN, doc["carrier"], 18, bold=True)
        page.down(18)
        page.text(MARGIN, title, 12)
        page.canvas.line(MARGIN, page.y - 6, WIDTH - MARGIN, page.y - 6)
    else:
        page.text(WIDTH - MARGIN - 230, title, 14, bold=True)
        page.down(18)
        page.text(MARGIN, f"CARRIER: {doc['carrier']}", 11, bold=True)
    page.down(28)


def _fields(page: _Page, layout: int, fields: list) -> None:
    named = [(LABELS[key][layout], _show(value, layout)) for key, value in fields]
    if layout == 0:
        for label, value in named:
            page.text(MARGIN, f"{label}: {value}", 11)
            page.down(17)
    elif layout == 1:
        for start in range(0, len(named), 2):
            row = named[start : start + 2]
            for column, (label, _) in enumerate(row):
                page.text(MARGIN + column * 260, label, 8)
            page.down(13)
            for column, (_, value) in enumerate(row):
                page.text(MARGIN + column * 260, value, 12, bold=True)
            page.down(20)
    else:
        for label, value in named:
            page.text(MARGIN, f"{label} {'.' * max(2, 30 - len(label))} {value}", 10)
            page.down(15)
    page.down(8)


def _table(page: _Page, layout: int, table: dict) -> None:
    if table.get("title"):
        page.text(MARGIN, table["title"], 11, bold=True)
        page.down(18)
    columns = len(table["headers"])
    step = (WIDTH - 2 * MARGIN) / columns

    def row(cells, bold=False):
        for index, cell in enumerate(cells):
            page.text(MARGIN + index * step + 4, _show(cell, layout), 10, bold)
        if layout == 0:
            page.canvas.rect(MARGIN, page.y - 4, WIDTH - 2 * MARGIN, 15)
        page.down(15)

    if layout == 1:
        page.canvas.setFillGray(0.85)
        page.canvas.rect(MARGIN, page.y - 4, WIDTH - 2 * MARGIN, 15, stroke=0, fill=1)
        page.canvas.setFillGray(0)
    row(table["headers"], bold=True)
    for cells in table["rows"]:
        row(cells)
    page.down(12)


def render(doc: dict, layout: int) -> bytes:
    page = _Page(layout)
    _header(page, layout, doc)
    _fields(page, layout, doc.get("fields", []))
    for table in doc.get("tables", []):
        _table(page, layout, table)
    for note in doc.get("notes", []):
        page.text(MARGIN, note, 9)
        page.down(14)
    return page.finish()


def scan(pdf: bytes, seed: str, unreadable: bool = False) -> bytes:
    """Turns a clean PDF into an image-only one, like a mediocre (or useless) scanner would."""
    rng = random.Random(seed)
    output = io.BytesIO()
    canvas = Canvas(output, pagesize=letter, invariant=1)
    source = pdfium.PdfDocument(pdf)
    for page in source:
        image = page.render(scale=(30 if unreadable else 120) / 72, grayscale=True).to_pil()
        image = image.convert("L")
        angle = rng.uniform(0.4, 1.6) * rng.choice((-1, 1))
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
        noise = Image.frombytes("L", image.size, rng.randbytes(image.width * image.height))
        strength = 0.55 if unreadable else 0.08
        image = ImageChops.add(
            image, noise.point(lambda v, k=strength: int((v - 128) * k) + 128), 1, -128
        )
        if unreadable:
            image = image.filter(ImageFilter.GaussianBlur(2.2))
        canvas.drawImage(ImageReader(image), 0, 0, WIDTH, HEIGHT)
        canvas.showPage()
    source.close()
    canvas.save()
    return output.getvalue()
