"""Field extraction accuracy on the development split.

python -m eval.extraction_accuracy --extractor patterns|model

The model extractor calls the Anthropic API and counts against MAX_SPEND_USD.
"""

import argparse
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.config import ROOT, Settings
from app.extraction.patterns import CHARGE_NAMES, SERVICE_NAMES, parse
from app.extraction.text import cached, docling_reader

DATA = ROOT / "data"
REPORTS = ROOT / "reports"


def same(want, got) -> bool:
    try:
        return Decimal(str(want).replace("$", "").replace(",", "")) == Decimal(str(got))
    except InvalidOperation:
        return str(want) == str(got)


def expected_fields(name: str, doc: dict) -> dict:
    """Ground truth in the extractor's own shape. Each table counts as one field."""
    fields = dict(doc["fields"])
    tables = {tuple(t["headers"]): t["rows"] for t in doc["tables"]}
    result: dict = {}
    if doc["type"] == "agreement":
        result["scac"] = name.split("-")[1]
    else:
        result["scac"] = "Z" + name[:3]
    for key, value in fields.items():
        if key == "requested_services":
            wanted = [] if value == "None" else value.split(", ")
            result["requested"] = sorted(SERVICE_NAMES[n] for n in wanted)
        elif key == "effective_to" and value == "open":
            result[key] = None
        else:
            result[key] = value
    for headers, rows in tables.items():
        if headers[0] == "Charge":
            result["charges"] = sorted((CHARGE_NAMES[r[0]], Decimal(str(r[1]))) for r in rows)
        elif headers[0] == "Unit":
            result["units"] = sorted(tuple(Decimal(str(v)) for v in r[1:]) for r in rows)
        elif headers[0] == "Service":
            result["services"] = {SERVICE_NAMES[r[0]]: r[1].lower() for r in rows}
        elif headers[0] == "Code":
            result["fees"] = sorted((r[0], Decimal(str(r[1]))) for r in rows)
        else:
            result["lane_rates"] = sorted((*map(str, r[:3]), Decimal(str(r[3]))) for r in rows)
    return result


def actual_value(name: str, fields: dict):
    value = fields.get(name)
    if value is None:
        return None
    if name in ("charges", "fees"):
        return sorted((c["code"], Decimal(c["amount"])) for c in value)
    if name == "units":
        keys = ("length_in", "width_in", "height_in")
        return sorted(tuple(Decimal(u[k]) for k in keys) for u in value)
    if name == "requested":
        return sorted(value)
    if name == "lane_rates":
        keys = ("origin_zip3", "dest_zip3", "freight_class")
        return sorted((*(r[k] for k in keys), Decimal(r["rate_per_cwt"])) for r in value)
    return value


def matches(name: str, want, fields: dict) -> bool:
    got = actual_value(name, fields)
    if name in ("charges", "fees", "units", "requested", "services", "lane_rates"):
        return got == want
    if want is None:
        return got is None
    if isinstance(want, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", want):
        return got == date.fromisoformat(want).isoformat()
    if name in ("scac", "pro_number", "invoice_number", "certificate_number", "carrier_name",
                "origin_zip", "dest_zip"):  # fmt: skip
        return got == want
    return got is not None and same(want, got)


def development_documents() -> dict[str, dict]:
    cases = json.loads((DATA / "truth" / "cases.json").read_text())
    pros = {c["pro_number"] for c in cases if c["split"] == "development"}
    documents = json.loads((DATA / "truth" / "documents.json").read_text())
    return {
        name: doc
        for name, doc in documents.items()
        if doc["type"] == "agreement" or name.split("-")[0] in pros
    }


def score(documents: dict[str, dict], read) -> dict:
    """`read(name, doc)` returns the Extraction a system produced for that document."""
    totals = {"clean": [0, 0], "scanned": [0, 0]}
    by_field: dict[str, list[int]] = {}
    misses, unreadable = [], {"expected": 0, "flagged": 0, "wrongly_flagged": []}
    for name, doc in sorted(documents.items()):
        extraction = read(name, doc)
        if doc["unreadable"]:
            unreadable["expected"] += 1
            unreadable["flagged"] += not extraction.readable
            continue
        if not extraction.readable:
            unreadable["wrongly_flagged"].append(name)
        kind = "scanned" if doc["scanned"] else "clean"
        for field, want in expected_fields(name, doc).items():
            right = matches(field, want, extraction.fields)
            totals[kind][0] += right
            totals[kind][1] += 1
            tally = by_field.setdefault(field, [0, 0])
            tally[0] += right
            tally[1] += 1
            if not right:
                misses.append(
                    {"document": name, "field": field, "scanned": doc["scanned"],
                     "want": str(want), "got": str(extraction.fields.get(field))}
                )  # fmt: skip
    right = sum(v[0] for v in totals.values())
    count = sum(v[1] for v in totals.values())
    return {
        "documents": len(documents),
        "accuracy": round(right / count, 4) if count else None,
        "correct": right,
        "fields": count,
        "by_kind": totals,
        "by_field": by_field,
        "unreadable": unreadable,
        "misses": misses,
    }


def evaluate(parser, label: str, details: dict) -> dict:
    reader = cached(docling_reader, ROOT / "var" / "text-cache")
    result = score(
        development_documents(),
        lambda name, doc: parser(reader(DATA / "documents" / name).pages, doc["type"]),
    )
    return {
        "extractor": label,
        **details,
        "date": date.today().isoformat(),
        "split": "development",
        **result,
    }


def write(report: dict, stem: str) -> None:
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"{stem}.json").write_text(json.dumps(report, indent=1) + "\n")
    lines = [
        f"# Field extraction: {report['extractor']}",
        "",
        f"Date {report['date']}, seed {report['seed']}, {report['split']} split, "
        f"{report['documents']} documents, text from Docling with RapidOCR. Generated benchmark.",
        "",
        f"**Accuracy: {report['accuracy']:.1%}** ({report['correct']} of {report['fields']} "
        "fields; each table counts as one field)",
        "",
        "| Documents | Correct | Fields |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {kind} | {v[0]} | {v[1]} |" for kind, v in report["by_kind"].items()]
    flags = report["unreadable"]
    lines += [
        "",
        f"Deliberately unreadable documents flagged for review: {flags['flagged']} of "
        f"{flags['expected']}. Readable documents wrongly flagged: "
        f"{len(flags['wrongly_flagged'])}.",
        "",
        "## Misses",
        "",
    ]
    lines += [
        f"- `{m['document']}` {m['field']}{' (scan)' if m['scanned'] else ''}: "
        f"expected `{m['want'][:80]}`, got `{m['got'][:80]}`"
        for m in report["misses"]
    ] or ["None."]
    (REPORTS / f"{stem}.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--extractor", choices=("patterns", "model"), default="patterns")
    arguments.add_argument("--seed", type=int, default=42, help="seed the data was built with")
    args = arguments.parse_args()
    details: dict = {"seed": args.seed}
    if args.extractor == "patterns":
        report = evaluate(parse, "text patterns", details)
    else:
        from app.extraction.llm import ModelExtractor
        from app.llm import Meter, Models

        settings = Settings()
        meter = Meter(settings.max_spend_usd)
        before = meter.spent()
        extractor = ModelExtractor(Models(settings, meter), settings.model_extraction)
        report = evaluate(extractor, settings.model_extraction, details)
        report["cost_usd"] = str(meter.spent() - before)
    write(report, f"extraction-{args.extractor}")
    print(f"{report['extractor']}: {report['accuracy']:.1%} of {report['fields']} fields")


if __name__ == "__main__":
    main()
