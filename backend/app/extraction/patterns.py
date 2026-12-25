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
        return [] if raw == "None" else [SERVICE_NAMES.get(n, n) for n in raw.split(", ")]
    return raw


def _header_fields(lines: list[str]) -> dict[str, str]:
    """Finds labelled values in any of the three layouts."""
    found: dict[str, str] = {}
    by_label = {label: key for key, labels in LABELS.items() for label in labels}
    for index, line in enumerate(lines):
        # "Label: value" and "LABEL ..... value"
        match = re.match(r"^(.+?)(?:: | \.{2,} )(.+)$", line)
        if match and match[1] in by_label:
            _keep(found, by_label[match[1]], match[2].strip(), match[1])
            continue
        # One or two labels on a line, their values on the next.
        keys = _split_labels(line, by_label)
        if not keys or index + 1 >= len(lines):
            continue
        rest = lines[index + 1]
        for key, label in keys:
            pattern = VALUE_PATTERNS.get(key, NUMBER)
            value = re.match(rf"\s*({pattern})", rest)
            if not value:
                break
            _keep(found, key, value[1].strip(), label)
            rest = rest[value.end() :]
    return found


def _keep(found: dict, key: str, raw: str, label: str) -> None:
    # "WT-LB" labels both the billed and the BOL weight.
    for name, labels in LABELS.items():
        if label in labels:
            found.setdefault(name, raw)


def _split_labels(line: str, by_label: dict) -> list[tuple[str, str]]:
    if line in by_label:
        return [(by_label[line], line)]
    for label, key in by_label.items():
        if line.startswith(label + " ") and (other := line[len(label) + 1 :]) in by_label:
            return [(key, label), (by_label[other], other)]
    return []


def document_type(first_page: list[str]) -> str | None:
    head = first_page[:3]
    for doc_type, titles in TITLES.items():
        if any(line in titles for line in head):
            return doc_type
    return None


def parse(pages: list[str], expected_type: str) -> Extraction:
    """`pages` is the text of each page. Unreadable input yields confidence 0."""
    split = [[line.strip() for line in page.splitlines() if line.strip()] for page in pages]
    fields: dict = {}
    where: dict[str, int] = {}

    def put(name, value, page):
        fields[name] = value
        where.setdefault(name, page)

    charges, fees, units, rates, services = [], [], [], [], {}
    charge_names = "|".join(CHARGE_NAMES)
    for number, lines in enumerate(split, start=1):
        for line in lines:
            if match := re.search(r"\(SCAC ([A-Z]{4})\)", line):
                put("scac", match[1], number)
                name = re.sub(r"^CARRIER: ", "", line[: match.start()]).strip()
                put("carrier_name", name, number)
            elif match := re.match(rf"^({charge_names}) ({MONEY})$", line):
                charges.append({"code": CHARGE_NAMES[match[1]], "amount": _money(match[2])})
                where.setdefault("charges", number)
                where.setdefault(CHARGE_NAMES[match[1]], number)
            elif match := re.match(rf"^([a-z_]+) ({MONEY})$", line):
                fees.append({"code": match[1], "amount": _money(match[2])})
                where.setdefault("fees", number)
            elif match := re.match(rf"^({'|'.join(SERVICE_NAMES)}) (YES|NO|UNKNOWN)$", line):
                services[SERVICE_NAMES[match[1]]] = match[2].lower()
                where.setdefault("services", number)
                where.setdefault(SERVICE_NAMES[match[1]], number)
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
    if model and detected == expected_type:
        try:
            fields = model.model_validate(fields).model_dump(mode="json")
            confidence = 1.0
        except ValidationError as error:
            missing = {str(e["loc"][0]) for e in error.errors()}
            confidence = round(max(0.0, 1 - len(missing) / len(model.model_fields)), 2)
            confidence = min(confidence, 0.5)  # anything missing needs a person
    return Extraction(type=expected_type, fields=fields, pages=where, confidence=confidence)
