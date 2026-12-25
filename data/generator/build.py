"""Writes documents, the carrier's books and ground truth from one seed.

python -m data.generator.build --seed 42 --count 60
"""

import argparse
import json
import random
import shutil
from datetime import timedelta
from pathlib import Path

from app.sim.paperwork import (
    SERVICE_CODES,
    bol_doc,
    carrier_line,
    certificate_doc,
    invoice_doc,
    pod_doc,
)
from app.sim.render import render, scan
from data.generator.cases import build_cases, split_cases
from data.generator.world import CARRIERS, agreements

DATA = Path(__file__).resolve().parents[1]


def _json(value) -> str:
    return json.dumps(value, indent=1, default=str, sort_keys=True) + "\n"


def agreement_doc(agreement: dict) -> dict:
    carrier = CARRIERS[agreement["carrier_id"] - 1]
    percent = lambda value: str(int(value * 100))  # noqa: E731
    return {
        "type": "agreement",
        "carrier": carrier_line(carrier["name"], carrier["scac"]),
        "fields": [
            ["version", agreement["version"]],
            ["effective_from", agreement["effective_from"]],
            ["effective_to", agreement["effective_to"] or "open"],
            ["discount_percent", percent(agreement["discount"])],
            ["minimum_charge", agreement["minimum"]],
            ["fuel_percent", percent(agreement["fuel_percent"])],
        ],
        "tables": [
            {
                "title": "Accessorial fee schedule",
                "headers": ["Code", "Fee"],
                "rows": [[code, agreement["fees"][code]] for code in SERVICE_CODES],
            },
            {
                "title": "Lane rates per CWT",
                "headers": ["Origin ZIP3", "Dest ZIP3", "Class", "Rate per CWT"],
                "rows": [[*key, rate] for key, rate in agreement["rates"].items()],
            },
        ],
    }


def build(out: Path, seed: int = 42, count: int = 60) -> None:
    rng = random.Random(seed)
    contracts = agreements(rng)
    cases = build_cases(rng, count, contracts)
    split_cases(random.Random(seed + 1), cases)

    documents, truth_dir, carrier_dir = out / "documents", out / "truth", out / "carrier"
    for directory in (documents, truth_dir, carrier_dir):
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)

    manifest: list[dict] = []
    truth_documents: dict[str, dict] = {}
    scan_rng = random.Random(seed + 2)

    def write(name: str, doc: dict, layout: int, *, scanned=False, unreadable=False, **meta):
        pdf = render(doc, layout)
        if scanned or unreadable:
            pdf = scan(pdf, f"{seed}:{name}", unreadable=unreadable)
        (documents / name).write_bytes(pdf)
        manifest.append({"file": name, "type": doc["type"], **meta})
        truth_documents[name] = {
            "type": doc["type"],
            "scanned": scanned or unreadable,
            "unreadable": unreadable,
            "fields": dict(doc["fields"]),
            "tables": doc.get("tables", []),
        }

    for agreement in contracts:
        scac = CARRIERS[agreement["carrier_id"] - 1]["scac"]
        write(
            f"agreement-{scac}-v{agreement['version']}.pdf",
            agreement_doc(agreement),
            agreement["carrier_id"] - 1,
        )

    truth_cases, books = [], []
    for index, case in enumerate(cases):
        carrier = CARRIERS[case["carrier_id"] - 1]
        layout = case["carrier_id"] - 1
        line = carrier_line(carrier["name"], carrier["scac"])
        pro = f"{carrier['scac'][1:]}{4100000 + index * 37}"
        number = f"{carrier['scac']}-{52000 + index * 13}"
        stem = f"{pro}"
        # The golden example is the demo walkthrough, so it is never scanned.
        scanned = lambda: scan_rng.random() < 0.25 and case["variant"] != "golden"  # noqa: B023,E731
        invoice_fields = dict(
            carrier=line,
            pro_number=pro,
            weight_lb=case["billed_weight"],
            freight_class=case["billed_class"],
            charges=case["billed"],
            notes=case["notes"],
        )
        if case["category"] == "duplicate":
            original = f"{carrier['scac']}-{40000 + index * 13}"
            write(
                f"{stem}-invoice-a.pdf",
                invoice_doc(number=original, invoice_date=case["invoice_date"], **invoice_fields),
                layout,
                scanned=scanned(),
                received_date=case["received_date"],
                history=True,  # already paid; kept so the duplicate can be recognised
            )
            case["received_date"] += timedelta(days=9)
            case["invoice_date"] += timedelta(days=9)
        write(
            f"{stem}-invoice.pdf",
            invoice_doc(number=number, invoice_date=case["invoice_date"], **invoice_fields),
            layout,
            scanned=scanned(),
            received_date=case["received_date"],
            history=False,
        )
        if case["bol_present"]:
            write(
                f"{stem}-bol.pdf",
                bol_doc(
                    carrier=line,
                    pro_number=pro,
                    ship_date=case["ship_date"],
                    origin_zip=case["origin_zip"],
                    dest_zip=case["dest_zip"],
                    weight_lb=case["weight"],
                    units=case["units"],
                    requested=case["requested"],
                ),
                layout,
                scanned=scanned(),
            )
        pod = pod_doc(
            carrier=line,
            pro_number=pro,
            delivery_date=case["ship_date"] + timedelta(days=3),
            services=case["pod"],
            notes=case["pod_notes"],
        )
        if case["pod_status"] != "missing":
            write(
                f"{stem}-pod.pdf",
                pod,
                layout,
                scanned=scanned(),
                unreadable=case["pod_status"] == "unreadable",
            )
        if case["certificate"]:
            write(
                f"{stem}-cert.pdf",
                certificate_doc(
                    carrier=line,
                    pro_number=pro,
                    number=f"WI-{70000 + index}",
                    weight_lb=case["certificate"]["weight"],
                    units=case["certificate"]["units"],
                ),
                layout,
            )
        truth_cases.append(
            {
                "invoice_number": number,
                "pro_number": pro,
                "scac": carrier["scac"],
                **{
                    key: case[key]
                    for key in (
                        "category",
                        "variant",
                        "split",
                        "decision",
                        "findings",
                        "expected_total",
                        "disputed_amount",
                        "agreement_version",
                    )  # fmt: skip
                },
                "billed_total": sum(amount for _, amount in case["billed"]),
            }
        )
        books.append(
            {
                "scac": carrier["scac"],
                "carrier": line,
                "layout": layout,
                "pro_number": pro,
                "invoice_number": number,
                "billed": case["billed"],
                "correct": case["correct"],
                "billed_weight_lb": case["billed_weight"],
                "billed_class": case["billed_class"],
                "correct_weight_lb": case["certificate"]["weight"]
                if case["certificate"]
                else case["weight"],
                "correct_class": case["class"],
                "delivery_date": case["ship_date"] + timedelta(days=3),
                "services": case["pod"],
                "units": case["units"],
                "duplicate": case["category"] == "duplicate",
                "ship_date": case["ship_date"],
                "origin_zip": case["origin_zip"],
                "dest_zip": case["dest_zip"],
                "bol_weight_lb": case["weight"],
                "requested": case["requested"],
            }
        )

    (documents / "manifest.json").write_text(_json(manifest))
    (carrier_dir / "books.json").write_text(_json(books))
    (truth_dir / "cases.json").write_text(_json(truth_cases))
    (truth_dir / "documents.json").write_text(_json(truth_documents))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    build(args.out, args.seed, args.count)
    print(f"wrote {args.count} cases (seed {args.seed}) to {args.out}")


if __name__ == "__main__":
    main()
