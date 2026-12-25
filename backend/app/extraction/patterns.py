"""Text-pattern extraction: the offline (fake mode) extractor and the "rules only" baseline."""

import re
from datetime import datetime

from pydantic import ValidationError

from app.extraction.schema import FIELD_MODELS, Extraction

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
    "requested": ("Requested Services", "Special Services Ordered", "SVC-REQ"),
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
TITLES = {
    "invoice": ("FREIGHT INVOICE", "Carrier Freight Bill", "INVOICE"),
    "bol": ("BILL OF LADING", "Straight Bill of Lading", "BOL"),
    "pod": ("PROOF OF DELIVERY", "Delivery Receipt", "POD"),
    "certificate": ("WEIGHT AND INSPECTION CERTIFICATE", "Certified Reweigh Record", "W&I CERT"),
    "agreement": ("RATE AGREEMENT", "Contract Pricing Schedule", "PRICING TARIFF"),
    "letter": ("CARRIER CORRESPONDENCE", "Carrier Reply", "REPLY"),
}
SERVICE_NAMES = {
    "Liftgate": "liftgate",
    "Residential Delivery": "residential",
    "Delivery Appointment": "appointment",
    "Inside Delivery": "inside_delivery",
}
CHARGE_NAMES = {"Linehaul": "linehaul", "Fuel Surcharge": "fuel", **SERVICE_NAMES}

DATE = r"\d{4}-\d\d-\d\d|[A-Z][a-z]{2} \d\d, \d{4}|\d\d/\d\d/\d{4}"
MONEY = r"\$[\d,]+\.\d\d"
VALUE_PATTERNS = {
    "pro_number": r"[A-Z0-9]+",
    "invoice_number": r"[A-Z0-9-]+",
    "corrects_invoice": r"[A-Z0-9-]+",
    "certificate_number": r"[A-Z0-9-]+",
    "invoice_date": DATE,
    "ship_date": DATE,
    "delivery_date": DATE,
    "effective_from": DATE,
    "effective_to": DATE + "|open",
    "total": MONEY,
    "minimum_charge": MONEY,
    "origin_zip": r"\d{5}",
    "dest_zip": r"\d{5}",
    "requested": r".+",
}
NUMBER = r"\d+(?:\.\d+)?"


def _ocr_key(name: str) -> str:
    """Compares names ignoring lost spaces and the I / l confusion."""
    return name.replace(" ", "").lower().replace("i", "l")


def _money(text: str) -> str:
    return text.replace("$", "").replace(",", "")


def _value(key: str, raw: str):
    if key.endswith("_date") or key.startswith("effective_"):
        if raw == "open":
            return None
        for pattern in ("%Y-%m-%d", "%b %d, %Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(raw, pattern).date().isoformat()
            except ValueError:
                continue
        return raw
    if key in ("total", "minimum_charge"):
        return _money(raw)
    if key == "requested":
        if raw == "None":
            return []
        codes = {_ocr_key(n): code for n, code in SERVICE_NAMES.items()}
        return [codes.get(_ocr_key(n), n) for n in raw.split(",")]
    return raw


def loose(name: str) -> str:
    """A regex for a printed label that tolerates the usual OCR slips."""
    return "".join(r"\s*" if c == " " else "[lI]" if c == "l" else re.escape(c) for c in name)


def _labels() -> list[tuple[str, str]]:
    """(label, regex), longest first."""
    names = {label for labels in LABELS.values() for label in labels}
    return [(label, loose(label)) for label in sorted(names, key=len, reverse=True)]


def _keys(label: str) -> list[str]:
    # "WT-LB" labels both the billed and the BOL weight.
    return [key for key, labels in LABELS.items() if label in labels]


def _header_fields(lines: list[str]) -> dict[str, str]:
    """Finds labelled values in any of the three layouts."""
    found: dict[str, str] = {}
    labels = _labels()
    for index, line in enumerate(lines):
        # One or two labels on a line, their values on the next.
        columns = _label_line(line, labels)
        if columns:
            rest = lines[index + 1] if index + 1 < len(lines) else ""
            for label in columns:
                pattern = VALUE_PATTERNS.get(_keys(label)[0], NUMBER)
                value = re.match(rf"\s*({pattern})", rest)
                if not value:
                    break
                for key in _keys(label):
                    found.setdefault(key, value[1].strip())
                rest = rest[value.end() :]
            continue
        # "Label: value", "LABEL ..... value", or the same with the dots lost.
        for label, regex in labels:
            match = re.match(rf"^{regex}(?::|[\s.]*\s)\s*(.+)$", line)
            if not match:
                continue
            raw = match[1].strip()
            for key in _keys(label):
                if re.fullmatch(VALUE_PATTERNS.get(key, NUMBER), raw):
                    found.setdefault(key, raw)
            break
    return found


def _label_line(line: str, labels: list[tuple[str, str]]) -> list[str]:
    for label, regex in labels:
        if re.fullmatch(regex, line):
            return [label]
    for first, regex in labels:
        if match := re.match(rf"^{regex}\s+", line):
            for second, other in labels:
                if re.fullmatch(other, line[match.end() :]):
                    return [first, second]
    return []


def _clean(line: str) -> str:
    """OCR often reads a dollar sign as S."""
    return re.sub(r"(?<![A-Za-z0-9])S(?=\d[\d,]*\.\d\d\b)", "$", line.strip())


def document_type(first_page: list[str]) -> str | None:
    head = first_page[:3]
    for doc_type, titles in TITLES.items():
        if any(re.fullmatch(loose(title), line) for line in head for title in titles):
            return doc_type
    return None


def parse(pages: list[str], expected_type: str) -> Extraction:
    """`pages` is the text of each page. Unreadable input yields confidence 0."""
    split = [[_clean(line) for line in page.splitlines() if line.strip()] for page in pages]
    fields: dict = {}
    where: dict[str, int] = {}

    def put(name, value, page):
        fields[name] = value
        where.setdefault(name, page)

    charges, fees, units, rates, services = [], [], [], [], {}
    unit_numbers: list[int] = []
    charge_names = "|".join(loose(n) for n in CHARGE_NAMES)
    service_names = "|".join(loose(n) for n in SERVICE_NAMES)
    by_name = {_ocr_key(n): code for n, code in CHARGE_NAMES.items()}

    def code_for(printed: str) -> str:
        return by_name[_ocr_key(printed)]

    for number, lines in enumerate(split, start=1):
        for line in lines:
            if match := re.search(r"\(\s*SCAC\s*([A-Z]{4})\s*\)", line):
                put("scac", match[1], number)
                name = re.sub(r"^CARRIER: ", "", line[: match.start()]).strip()
                put("carrier_name", name, number)
            elif match := re.match(rf"^({charge_names})\s*({MONEY})$", line):
                charges.append({"code": code_for(match[1]), "amount": _money(match[2])})
                where.setdefault("charges", number)
                where.setdefault(code_for(match[1]), number)
            elif match := re.match(rf"^([a-z_]+) ({MONEY})$", line):
                fees.append({"code": match[1], "amount": _money(match[2])})
                where.setdefault("fees", number)
            elif match := re.match(rf"^({service_names})\s*(YES|NO|UNKNOWN)$", line):
                services[code_for(match[1])] = match[2].lower()
                where.setdefault("services", number)
                where.setdefault(code_for(match[1]), number)
            elif match := re.match(rf"^(\d{{3}}) (\d{{3}}) ({NUMBER}) ({MONEY})$", line):
                keys = ("origin_zip3", "dest_zip3", "freight_class", "rate_per_cwt")
                rates.append(dict(zip(keys, (*match.groups()[:3], _money(match[4])), strict=True)))
                where.setdefault("lane_rates", number)
            elif match := re.match(r"^\d{1,2} (\d+) (\d+) (\d+)$", line):
                units.append(
                    dict(zip(("length_in", "width_in", "height_in"), match.groups(), strict=True))
                )
                where.setdefault("units", number)
        for key, raw in _header_fields(lines).items():
            put(key, _value(key, raw), number)

    if expected_type == "invoice":
        fields["charges"] = charges
    if expected_type == "agreement":
        fields |= {"fees": fees, "lane_rates": rates}
    if expected_type == "pod":
        fields["services"] = services
    if expected_type in ("bol", "certificate"):
        fields["units"] = units

    detected = document_type(split[0]) if split and split[0] else None
    confidence = 0.0
    model = FIELD_MODELS.get(expected_type)
    # An unreadable title is tolerated; a title naming another kind of document is not.
    if model and detected in (expected_type, None):
        try:
            fields = model.model_validate(fields).model_dump(mode="json")
            confidence = 1.0
        except ValidationError as error:
            missing = {str(e["loc"][0]) for e in error.errors()}
            confidence = round(max(0.0, 1 - len(missing) / len(model.model_fields)), 2)
            confidence = min(confidence, 0.5)  # anything missing needs a person
    # A skipped table row would silently change the freight class or the bill.
    if unit_numbers != list(range(1, len(unit_numbers) + 1)):
        confidence = min(confidence, 0.5)
    return Extraction(type=expected_type, fields=fields, pages=where, confidence=confidence)
