"""Document dicts a carrier prints. Values stay typed; the renderer formats them per layout."""

from decimal import Decimal

CHARGE_NAMES = {
    "linehaul": "Linehaul",
    "fuel": "Fuel Surcharge",
    "liftgate": "Liftgate",
    "residential": "Residential Delivery",
    "appointment": "Delivery Appointment",
    "inside_delivery": "Inside Delivery",
}
SERVICE_CODES = ("liftgate", "residential", "appointment", "inside_delivery")


def carrier_line(name: str, scac: str) -> str:
    return f"{name} (SCAC {scac})"


def invoice_doc(
    *, carrier, pro_number, number, invoice_date, weight_lb, freight_class, charges,
    corrects=None, notes=(),
) -> dict:  # fmt: skip
    fields = [
        ["invoice_number", number],
        ["invoice_date", invoice_date],
        ["pro_number", pro_number],
    ]
    if corrects:
        fields.append(["corrects_invoice", corrects])
    total = sum((amount for _, amount in charges), Decimal("0.00"))
    fields += [["billed_weight_lb", weight_lb], ["billed_class", freight_class], ["total", total]]
    rows = [[CHARGE_NAMES[code], amount] for code, amount in charges]
    return {
        "type": "invoice",
        "carrier": carrier,
        "fields": fields,
        "tables": [{"headers": ["Charge", "Amount"], "rows": rows}],
        "notes": list(notes),
    }


def units_table(units) -> dict:
    return {
        "title": "Handling units",
        "headers": ["Unit", "Length (in)", "Width (in)", "Height (in)"],
        "rows": [[index + 1, *unit] for index, unit in enumerate(units)],
    }


def bol_doc(*, carrier, pro_number, ship_date, origin_zip, dest_zip, weight_lb, units, requested):
    services = ", ".join(CHARGE_NAMES[code] for code in SERVICE_CODES if code in requested)
    return {
        "type": "bol",
        "carrier": carrier,
        "fields": [
            ["pro_number", pro_number],
            ["ship_date", ship_date],
            ["origin_zip", origin_zip],
            ["dest_zip", dest_zip],
            ["weight_lb", weight_lb],
            ["requested_services", services or "None"],
        ],
        "tables": [units_table(units)],
    }


def pod_doc(*, carrier, pro_number, delivery_date, services, notes=()):
    rows = [[CHARGE_NAMES[c], services.get(c, "unknown").upper()] for c in SERVICE_CODES]
    return {
        "type": "pod",
        "carrier": carrier,
        "fields": [["pro_number", pro_number], ["delivery_date", delivery_date]],
        "tables": [{"headers": ["Service", "Performed"], "rows": rows}],
        "notes": ["Received in good condition.", *notes],
    }


def certificate_doc(*, carrier, pro_number, number, weight_lb, units):
    return {
        "type": "certificate",
        "carrier": carrier,
        "fields": [
            ["certificate_number", number],
            ["pro_number", pro_number],
            ["certified_weight_lb", weight_lb],
        ],
        "tables": [units_table(units)],
    }


def letter_doc(*, carrier, pro_number, lines):
    return {
        "type": "letter",
        "carrier": carrier,
        "fields": [["pro_number", pro_number]],
        "notes": list(lines),
    }
