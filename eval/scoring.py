"""Turns what a system did, case by case, into the PRD section 14 measures. Pure functions."""

from collections import Counter
from decimal import Decimal


def money(value) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value).replace("$", "").replace(",", "").strip()).quantize(Decimal("0.01"))


def ratio(right: int, of: int) -> float | None:
    return round(right / of, 4) if of else None


def exceptions(truth: list[dict], predicted: dict[str, dict]) -> dict:
    """Precision and recall of finding types: one (case, type) pair is one item."""
    found, right, wanted = Counter(), Counter(), Counter()
    for case in truth:
        got = set(predicted[case["pro_number"]]["findings"])
        want = set(case["findings"])
        found.update(got)
        wanted.update(want)
        right.update(got & want)
    by_type = {
        kind: {
            "truth": wanted[kind],
            "predicted": found[kind],
            "correct": right[kind],
            "precision": ratio(right[kind], found[kind]),
            "recall": ratio(right[kind], wanted[kind]),
        }
        for kind in sorted(set(found) | set(wanted))
    }
    return {
        "precision": ratio(sum(right.values()), sum(found.values())),
        "recall": ratio(sum(right.values()), sum(wanted.values())),
        "by_type": by_type,
    }


def score(truth: list[dict], predicted: dict[str, dict]) -> dict:
    """`predicted[pro]` has decision, findings, expected_total, disputed_amount, inputs_correct
    (None when the system has no separate extraction), citations (list of booleans), seconds."""
    misses, decisions, amounts = [], 0, 0
    errors: list[Decimal] = []
    unpriced = 0
    for case in truth:
        got = predicted[case["pro_number"]]
        wrong = []
        if got["decision"] == case["decision"]:
            decisions += 1
        else:
            wrong.append(f"decision {got['decision']}, truth {case['decision']}")
        if set(got["findings"]) != set(case["findings"]):
            wrong.append(f"findings {sorted(got['findings'])}, truth {case['findings']}")
        same_amounts = True
        for key in ("expected_total", "disputed_amount"):
            want, have = money(case[key]), money(got[key])
            if want != have:
                same_amounts = False
                wrong.append(f"{key} {have}, truth {want}")
        amounts += same_amounts
        # "Expected-total error when inputs are correct".
        if got["inputs_correct"] is not False and case["expected_total"] is not None:
            if got["expected_total"] is None:
                unpriced += 1
            else:
                errors.append(abs(money(got["expected_total"]) - money(case["expected_total"])))
        if wrong:
            misses.append(
                {"pro_number": case["pro_number"], "category": case["category"],
                 "variant": case["variant"], "wrong": wrong}
            )  # fmt: skip
    citations = [ok for case in truth for ok in predicted[case["pro_number"]]["citations"]]
    return {
        "cases": len(truth),
        "decision_accuracy": ratio(decisions, len(truth)),
        "amounts_accuracy": ratio(amounts, len(truth)),
        "exceptions": exceptions(truth, predicted),
        "expected_total_error": {
            "cases": len(errors),
            "nonzero": sum(1 for e in errors if e),
            "max": str(max(errors, default=Decimal("0.00"))),
            "no_total_given": unpriced,
        },
        "citations": {"count": len(citations), "valid": ratio(sum(citations), len(citations))},
        "misses": misses,
    }


def citation_valid(citation: dict, documents: dict) -> bool:
    """A citation must name a document of this case, a page it has, and a field it was read for.

    `documents` maps the reference a system uses (database id or file name) to
    {"pages": int, "fields": set of field names and charge or service codes}."""
    document = documents.get(citation["document"])
    return bool(
        document
        and 1 <= citation["page"] <= document["pages"]
        and citation["field"] in document["fields"]
    )
