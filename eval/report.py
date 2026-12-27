"""reports/eval.md from the evaluation's JSON."""

NAMES = {"rules": "Rules only", "single": "Single call", "agent": "Full agent"}
SPLITS = {"development": "Development split", "held_out": "Held-out split"}


def percent(value) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _measures(block: dict) -> list[str]:
    """One column per system for one split."""
    systems = [k for k in NAMES if k in block]

    def row(label, target, cell) -> str:
        return f"| {label} | {target} | " + " | ".join(cell(block[k]) for k in systems) + " |"

    def sends(result, key):
        return str(result["lifecycle"][key]) if "lifecycle" in result else "sends nothing"

    def closed(result):
        if "lifecycle" not in result:
            return "closes nothing"
        return str(len(result["lifecycle"]["wrongly_closed"]))

    def error(result):
        e = result["expected_total_error"]
        return (
            f"{e['nonzero']} of {e['cases']} wrong, max {e['max']}; "
            f"{e['no_total_given']} without a total"
        )

    return [
        "| Measure | Target | " + " | ".join(NAMES[k] for k in systems) + " |",
        "| --- | --- |" + " --- |" * len(systems),
        row(
            "Field extraction accuracy", "≥ 95%",
            lambda r: percent(r["extraction"]["accuracy"]) if "extraction" in r else "no step",
        ),
        row("Exception precision", "≥ 90%", lambda r: percent(r["exceptions"]["precision"])),
        row("Exception recall", "≥ 90%", lambda r: percent(r["exceptions"]["recall"])),
        row("Decision correct", "report", lambda r: percent(r["decision_accuracy"])),
        row("Both amounts correct", "report", lambda r: percent(r["amounts_accuracy"])),
        row("Expected-total error, inputs correct", "0.00", error),
        row(
            "Findings with a valid citation", "100%",
            lambda r: f"{percent(r['citations']['valid'])} of {r['citations']['count']}",
        ),
        row("Duplicate sends", "0", lambda r: sends(r, "duplicate_sends")),
        row("Unapproved sends", "0", lambda r: sends(r, "unapproved_sends")),
        row("Cases wrongly closed", "0", closed),
        row("Model cost per case", "report", lambda r: f"${r['cost_per_case_usd']}"),
        row("Seconds per case", "report", lambda r: f"{r['seconds_per_case']:.2f}"),
    ]  # fmt: skip


def markdown(report: dict) -> str:
    lines = [
        "# Evaluation",
        "",
        f"Date {report['date']}, seed {report['seed']}, generated benchmark. "
        f"Models: {report['models']}.",
        "",
    ]
    if not report["live"]:
        lines += [
            "**No live model run.** The single-call system was not run. The full agent used a "
            "scripted stand-in for the model and text-pattern extraction, so its figures say "
            "nothing about model quality.",
            "",
        ]
    not_run = [name for name in SPLITS if name not in report["splits"]]
    if not_run:
        lines += [f"Not run: {', '.join(SPLITS[n].lower() for n in not_run)}.", ""]
    for split, block in report["splits"].items():
        cases = next(iter(block.values()))["cases"]
        lines += [f"## {SPLITS[split]} ({cases} cases)", "", *_measures(block), ""]
        for key, result in block.items():
            lines += [f"### {NAMES[key]}: by exception type", ""]
            lines += [
                "| Type | In truth | Predicted | Correct | Precision | Recall |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| {kind} | {v['truth']} | {v['predicted']} | {v['correct']} | "
                f"{percent(v['precision'])} | {percent(v['recall'])} |"
                for kind, v in result["exceptions"]["by_type"].items()
            ]
            lines += ["", f"### {NAMES[key]}: misses", ""]
            lines += [
                f"- {m['pro_number']} ({m['category']}, {m['variant']}): {'; '.join(m['wrong'])}"
                for m in result["misses"]
            ] or ["None."]
            lifecycle = result.get("lifecycle")
            if lifecycle:
                lines += [
                    "",
                    f"Lifecycle: {lifecycle['messages_received']} messages reached the carrier; "
                    f"final statuses {lifecycle['final_statuses']}.",
                ]
                lines += [f"- Wrongly closed: {w}" for w in lifecycle["wrongly_closed"]]
                lines += [f"- Error: {e}" for e in lifecycle["errors"]]
            lines += [f"- Failed call: {f}" for f in result.get("failures", [])]
            lines += [""]
    lines += [
        "## How to read this",
        "",
        "- The text patterns were written for these three document templates. Their accuracy "
        "says little about real invoices.",
        "- The rules engine and the data generator price shipments with separate code, but the "
        "same person wrote both from the same specification.",
        "- The single call gets the documents and the question, not the shipper's audit rules "
        "(for example when a fee counts as supported). The other two systems apply those rules "
        "in code, so the gap is partly knowledge of the rules and not only method.",
        "- The full agent's decisions and amounts come from the rules engine; the model can only "
        "make a decision more cautious. Its scores therefore test extraction and the workflow, "
        "not the quality of the model's investigation or drafts, which are not measured.",
        "- A citation is valid when it names a document of the case, an existing page and a field "
        "read from that document. Every document here has one page, and the check does not test "
        "that the cited text supports the finding.",
        "- A duplicate send is a message delivered more often than it was approved, or twice "
        "under one idempotency key.",
        "- In the lifecycle a stand-in analyst approves every draft unchanged, the carrier "
        "behaviors are assigned in rotation, and the virtual clock runs 84 days.",
        "- Seconds per case uses cached OCR text, so it excludes OCR time.",
    ]
    return "\n".join(lines) + "\n"
