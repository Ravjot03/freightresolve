"""PRD section 14: three systems on the same cases.

python -m eval.run                 free: rules only, and the agent with a scripted model
python -m eval.run --live          prints a cost estimate and stops
python -m eval.run --live --yes    runs all three systems against the API
"""

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.config import ROOT, Settings
from app.extraction.schema import Extraction
from app.llm import LEDGER, Meter, Models
from eval import systems
from eval.extraction_accuracy import score as score_extraction
from eval.report import markdown
from eval.scoring import score

REPORTS = ROOT / "reports"
SPLITS = ("development", "held_out")


def cases_of(split: str, limit: int | None) -> list[dict]:
    cases = json.loads((systems.DATA / "truth" / "cases.json").read_text())
    chosen = [c for c in cases if c["split"] == split]
    return sorted(chosen, key=lambda c: c["pro_number"])[:limit]


def extraction_of(cases: list[dict], stored: dict) -> dict:
    documents = json.loads((systems.DATA / "truth" / "documents.json").read_text())
    names = [e["file"] for e in systems.manifest_for(cases)]

    def read(name, doc):
        digest = hashlib.sha256((systems.DATA / "documents" / name).read_bytes()).hexdigest()
        return stored[digest][0] if digest in stored else Extraction(
            doc_type=doc["type"], fields={}, confidence=0.0
        )  # fmt: skip

    return score_extraction({n: documents[n] for n in names}, read)


def mark_inputs(cases: list[dict], predictions: dict, extraction: dict) -> None:
    """A case's inputs are correct when none of its documents or agreements was misread."""
    wrong = {m["document"] for m in extraction["misses"]}
    wrong |= set(extraction["unreadable"]["wrongly_flagged"])
    for case in cases:
        mine = {
            name for name in wrong
            if name.split("-")[0] == case["pro_number"]
            or name.startswith(f"agreement-{case['scac']}")
        }  # fmt: skip
        predictions[case["pro_number"]]["inputs_correct"] = not mine


def measured(cases: list[dict], run: dict, extraction: dict | None) -> dict:
    predictions = run["predictions"]
    for case in cases:
        predictions.setdefault(case["pro_number"], dict(systems.NOT_OPENED))
    if extraction:
        mark_inputs(cases, predictions, extraction)
    else:
        for prediction in predictions.values():
            prediction["inputs_correct"] = None
    result = score(cases, predictions)
    result["cost_usd"] = str(run["cost_usd"])
    result["cost_per_case_usd"] = f"{run['cost_usd'] / len(cases):.4f}"
    result["seconds_per_case"] = sum(p["seconds"] for p in predictions.values()) / len(cases)
    if extraction:
        result["extraction"] = extraction
    for key in ("lifecycle", "failures", "invalid_citations"):
        if key in run:
            result[key] = run[key]
    return result


def estimate(splits: list[str], limit: int | None, done: dict) -> Decimal:
    """From the average cost of earlier calls of each kind, in the spend ledger."""
    seen: dict[str, list[Decimal]] = defaultdict(list)
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            entry = json.loads(line)
            seen[entry["node"]].append(Decimal(entry["cost_usd"]))

    def average(node: str, assumed: str) -> Decimal:
        return sum(seen[node]) / len(seen[node]) if seen[node] else Decimal(assumed)

    def left(system: str) -> list[list[dict]]:
        return [cases_of(s, limit) for s in splits if system not in done.get(s, {})]

    documents = sum(len(systems.manifest_for(cases)) for cases in left("agent"))
    disputes = sum(c["decision"] != "PAY" for cases in left("agent") for c in cases)
    single_calls = sum(len(cases) for cases in left("single"))
    # Per disputed case, averaged over the carrier behaviors: a case corrected at once takes
    # about 3 investigation turns and 1 draft; one that needs every follow-up about 12 and 4.
    parts = {
        "extraction": documents * average("extract", "0.0004"),
        "single call": single_calls * average("single_call", "0.025"),
        "agent": disputes
        * (8 * average("investigate", "0.01") + Decimal("2.5") * average("draft", "0.0015")),
    }
    for name, cost in parts.items():
        print(f"  {name}: ${cost:.2f}")
    return sum(parts.values(), Decimal(0))


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--live", action="store_true")
    arguments.add_argument("--yes", action="store_true", help="accept the estimated cost")
    arguments.add_argument(
        "--resume", action="store_true", help="keep systems an interrupted run already finished"
    )
    arguments.add_argument("--split", choices=(*SPLITS, "all"), default="all")
    arguments.add_argument("--limit", type=int, help="per split; writes to var/")
    args = arguments.parse_args()
    splits = list(SPLITS) if args.split == "all" else [args.split]
    settings = Settings()

    out = ROOT / "var" / "eval" if args.limit else REPORTS
    done: dict = {}
    if args.resume and (out / "eval.json").exists():
        earlier = json.loads((out / "eval.json").read_text())
        if earlier["live"] == args.live:
            done = earlier["splits"]

    live = None
    if args.live:
        meter = Meter(settings.max_spend_usd)
        print(f"Estimated cost of this live run (cap ${settings.max_spend_usd}, "
              f"${meter.spent():.2f} already spent):")  # fmt: skip
        total = estimate(splits, args.limit, done)
        print(f"  total: about ${total:.2f}")
        if not args.yes:
            print("Nothing was run. Repeat with --yes to run it.")
            return
        live = (Models(settings, meter), settings)

    report = {
        "date": date.today().isoformat(),
        "seed": 42,
        "live": args.live,
        "models": f"extraction {settings.model_extraction}, agent and single call "
        f"{settings.model_agent}" if args.live else "none called",  # fmt: skip
        "splits": {},
    }
    out.mkdir(parents=True, exist_ok=True)

    def save() -> None:
        # After every system, so a later failure does not lose what was already paid for.
        (out / "eval.json").write_text(json.dumps(report, indent=1) + "\n")
        (out / "eval.md").write_text(markdown(report))

    for split in splits:
        cases = cases_of(split, args.limit)
        block = report["splits"][split] = dict(done.get(split, {}))
        # Run even when its result is kept: it is free, and the single call needs what it read.
        print(f"{split}: rules only", flush=True)
        rules = systems.run_rules(cases)
        block["rules"] = measured(cases, rules, extraction_of(cases, rules["extractions"]))
        save()
        if live and "single" not in block:
            print(f"{split}: single call", flush=True)
            single = systems.run_single(
                cases, live[0], settings.model_agent, rules["extractions"]
            )
            block["single"] = measured(cases, single, None)
            save()
        if "agent" not in block:
            print(f"{split}: full agent", flush=True)
            if live:
                live[0].meter.record = None
                spent_before = live[0].meter.spent()
            agent = systems.run_agent(cases, live)
            if live:
                # Includes extraction, which is not tied to one case.
                agent["cost_usd"] = live[0].meter.spent() - spent_before
            block["agent"] = measured(cases, agent, extraction_of(cases, agent["extractions"]))
            save()

    print(f"wrote {out / 'eval.md'}")


if __name__ == "__main__":
    main()
