"""Test-only: turns ground truth into rules-engine inputs, bypassing PDFs and extraction."""

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from app.domain import models as m
from app.sim.paperwork import CHARGE_NAMES

CODES = {name: code for code, name in CHARGE_NAMES.items()}
SOURCE = m.Source(document_id=1)


def _units(table):
    return tuple(
        m.HandlingUnit(length_in=D(row[1]), width_in=D(row[2]), height_in=D(row[3]))
        for row in table["rows"]
    )


def audit_inputs(dataset: Path) -> dict[str, m.AuditInput]:
    documents = json.loads((dataset / "truth/documents.json").read_text())
    manifest = json.loads((dataset / "documents/manifest.json").read_text())
    agreements: dict[str, list] = {}
    by_pro: dict[str, dict] = {}
    invoices: list[tuple] = []

    for entry in manifest:
        doc = documents[entry["file"]]
        fields = doc["fields"]
        scac = entry["file"].split("-")[1] if doc["type"] == "agreement" else None
        if doc["type"] == "agreement":
            fees, rates = doc["tables"]
            end = fields["effective_to"]
            agreements.setdefault(scac, []).append(
                m.Agreement(
                    source=SOURCE,
                    version=fields["version"],
                    effective_from=date.fromisoformat(fields["effective_from"]),
                    effective_to=None if end == "open" else date.fromisoformat(end),
                    discount=D(fields["discount_percent"]) / 100,
                    minimum=D(fields["minimum_charge"]),
                    fuel_percent=D(fields["fuel_percent"]) / 100,
                    lane_rates={tuple(r[:3]): D(r[3]) for r in rates["rows"]},
                    fees={code: D(amount) for code, amount in fees["rows"]},
                )
            )
        elif doc["type"] == "invoice":
            invoices.append((fields["pro_number"], entry, fields, doc))
        else:
            by_pro.setdefault(fields["pro_number"], {})[doc["type"]] = doc

    built: list[m.Invoice] = []
    for number, (pro, entry, fields, doc) in enumerate(
        sorted(invoices, key=lambda i: i[1]["received_date"])
    ):
        scac = fields["invoice_number"].split("-")[0]
        built.append(
            m.Invoice(
                source=SOURCE,
                invoice_id=number,
                carrier_id=["ZBRF", "ZHLT", "ZCML"].index(scac) + 1,
                pro_number=pro,
                number=fields["invoice_number"],
                received_date=date.fromisoformat(entry["received_date"]),
                billed_weight_lb=D(fields["billed_weight_lb"]),
                billed_class=fields["billed_class"],
                charges=tuple(
                    m.Charge(code=CODES[name], amount=D(amount))
                    for name, amount in doc["tables"][0]["rows"]
                ),
                total=D(fields["total"]),
            )
        )

    result = {}
    for invoice in built:
        docs = by_pro.get(invoice.pro_number, {})
        bol = pod = certificate = None
        if "bol" in docs and not docs["bol"]["unreadable"]:
            f = docs["bol"]["fields"]
            wanted = f["requested_services"]
            bol = m.BillOfLading(
                source=SOURCE,
                ship_date=date.fromisoformat(f["ship_date"]),
                origin_zip=f["origin_zip"],
                dest_zip=f["dest_zip"],
                weight_lb=D(f["weight_lb"]),
                units=_units(docs["bol"]["tables"][0]),
                requested=frozenset()
                if wanted == "None"
                else frozenset(CODES[n] for n in wanted.split(", ")),
            )
        if "pod" in docs and not docs["pod"]["unreadable"]:
            pod = m.ProofOfDelivery(
                source=SOURCE,
                services={CODES[n]: v.lower() for n, v in docs["pod"]["tables"][0]["rows"]},
            )
        if "certificate" in docs:
            certificate = m.WeightCertificate(
                source=SOURCE,
                weight_lb=D(docs["certificate"]["fields"]["certified_weight_lb"]),
                units=_units(docs["certificate"]["tables"][0]),
            )
        result[invoice.number] = m.AuditInput(
            invoice=invoice,
            agreements=tuple(agreements[invoice.number.split("-")[0]]),
            bol=bol,
            pod=pod,
            certificate=certificate,
            earlier_invoices=tuple(e for e in built if e.invoice_id < invoice.invoice_id),
        )
    return result
