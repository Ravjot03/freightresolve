"""Plain-code checks on model output."""

import re
from decimal import Decimal

from app.domain.models import AuditResult, Decision


def guard_decision(rules: Decision, recommended: Decision) -> tuple[Decision, bool]:
    """The rules decision wins. A model may only make DISPUTE or PAY more cautious."""
    disagreed = rules is not recommended
    if recommended is Decision.ESCALATE and rules in (Decision.DISPUTE, Decision.PAY):
        return Decision.ESCALATE, disagreed
    return rules, disagreed


_AMOUNT = re.compile(
    r"(?:\$|USD\s?)\s?(\d[\d,]*(?:\.\d+)?)"  # $1,080 or USD 180
    r"|(\d[\d,]*(?:\.\d+)?)\s?(?:USD|dollars?)\b"
    r"|(?<![\w.])(\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})(?![\w%])",
    re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"\b(?=[A-Z0-9-]*\d{5})[A-Z]{2,5}-?\d[A-Z0-9-]*\b", re.IGNORECASE)


def allowed_amounts(result: AuditResult) -> set[Decimal]:
    values = [result.billed_total, result.expected_total, result.disputed_amount]
    values += [v for line in result.lines for v in (line.billed, line.expected)]
    values += [v for f in result.findings for v in (f.billed, f.expected, f.delta)]
    return {v for v in values if v is not None}


def draft_problems(body: str, result: AuditResult, identifiers: set[str]) -> list[str]:
    """Amounts and reference numbers in a draft that are not in the case record."""
    amounts = allowed_amounts(result)
    problems = []
    for match in _AMOUNT.finditer(body):
        raw = next(g for g in match.groups() if g)
        if Decimal(raw.replace(",", "")) not in amounts:
            problems.append(f"amount {match[0].strip()}")
    known = {i.upper() for i in identifiers}
    for match in _IDENTIFIER.finditer(body):
        if match[0].upper() not in known:
            problems.append(f"reference {match[0]}")
    return problems
