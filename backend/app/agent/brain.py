"""The two places a model is used: investigating and drafting. Fake mode is deterministic."""

from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel

from app.domain.models import AuditResult, Decision, Evidence


class Investigation(BaseModel):
    summary: str
    evidence: list[Evidence]
    recommended_decision: Decision
    open_questions: list[str] = []


class DraftContext(BaseModel):
    """Everything a draft may mention. Amounts come from the rules engine only."""

    kind: str  # dispute | document_request | follow_up
    case_id: str
    invoice_number: str
    pro_number: str
    carrier: str
    result: AuditResult


class Brain(Protocol):
    name: str

    def investigate(self, tools) -> Investigation: ...

    def draft(self, context: DraftContext) -> str: ...


def money(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def heading(context: DraftContext) -> str:
    return (
        f"To: {context.carrier}\n"
        f"Re: invoice {context.invoice_number}, PRO {context.pro_number} (case {context.case_id})"
    )


def figures(context: DraftContext) -> str:
    """Findings, amounts and requests. Written by code from the rules engine's result."""
    result = context.result
    lines = [
        f"- {f.reason}" + (f": {money(f.delta)} over" if f.delta is not None else "")
        for f in result.findings
    ]
    if result.expected_total is not None and result.disputed_amount:
        lines += [
            "",
            f"Billed total: {money(result.billed_total)}",
            f"Expected total: {money(result.expected_total)}",
            f"Disputed amount: {money(result.disputed_amount)}",
            "Please send a corrected invoice.",
        ]
    if result.decision is Decision.REQUEST_DOCUMENTS:
        lines += ["", "Please send the missing documents."]
    if "REQUEST_WEIGHT_CERTIFICATE" in [f.value for f in result.flags]:
        lines += ["", "Please send the weight and inspection certificate."]
    return "\n".join(lines)


def template(context: DraftContext) -> str:
    """The fixed message used by fake mode and as the fallback when a model draft is rejected."""
    opening = {
        "dispute": "We are disputing part of this bill.",
        "document_request": "We need documents before we can process this bill.",
        "follow_up": "We are following up on our earlier message about this bill.",
    }[context.kind]
    return f"{heading(context)}\n\n{opening}\n\n{figures(context)}\n"


class FakeBrain:
    """Offline stand-in. Its output is never reported as an evaluation result."""

    name = "fake"

    def investigate(self, tools) -> Investigation:
        result = tools.get_audit_findings()
        return Investigation(
            summary="; ".join(f.reason for f in result.findings) or "Needs a person to review.",
            evidence=[e for f in result.findings for e in f.evidence],
            recommended_decision=result.decision,
        )

    def draft(self, context: DraftContext) -> str:
        return template(context)
