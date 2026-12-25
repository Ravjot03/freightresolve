"""The rules engine (PRD section 5). Code computes every amount."""

from collections import Counter
from decimal import Decimal

from app.domain.freight_class import cubic_inches, freight_class
from app.domain.models import (
    FUEL,
    LINEHAUL,
    Agreement,
    AuditInput,
    AuditResult,
    CalcLine,
    Decision,
    Evidence,
    Finding,
    FindingType,
    Flag,
    Invoice,
    Service,
)
from app.domain.money import TOLERANCE, ZERO, to_cents


def linehaul_charge(agreement: Agreement, rate_per_cwt: Decimal, weight_lb: Decimal) -> Decimal:
    gross = weight_lb / 100 * rate_per_cwt
    return to_cents(max(gross * (1 - agreement.discount), agreement.minimum))


def fuel_charge(agreement: Agreement, linehaul: Decimal) -> Decimal:
    return to_cents(linehaul * agreement.fuel_percent)


def _charge_counts(invoice: Invoice) -> Counter:
    return Counter((c.code, c.amount) for c in invoice.charges)


def _billed(invoice: Invoice, code: str) -> Decimal:
    return sum((c.amount for c in invoice.charges if c.code == code), ZERO)


def _earlier_same_shipment(data: AuditInput) -> list[Invoice]:
    inv = data.invoice
    return [
        e
        for e in data.earlier_invoices
        if e.invoice_id != inv.invoice_id
        and not e.void
        and (e.carrier_id, e.pro_number) == (inv.carrier_id, inv.pro_number)
    ]


def _duplicate(data: AuditInput) -> AuditResult | None:
    inv = data.invoice
    if inv.corrects_invoice_id is not None:
        return None
    original = next(
        (e for e in _earlier_same_shipment(data) if _charge_counts(e) == _charge_counts(inv)), None
    )
    if original is None:
        return None
    finding = Finding(
        type=FindingType.DUPLICATE_INVOICE,
        action=Decision.DISPUTE,
        reason=f"Same PRO and charges as earlier invoice {original.number}",
        expected=ZERO,
        billed=inv.total,
        delta=inv.total,
        evidence=(
            inv.source.ref("pro_number"),
            original.source.ref("pro_number"),
            original.source.ref("total"),
        ),
    )
    return AuditResult(
        decision=Decision.DISPUTE,
        findings=(finding,),
        lines=tuple(CalcLine(code=c.code, billed=c.amount, expected=ZERO) for c in inv.charges),
        billed_total=inv.total,
        expected_total=ZERO,
        disputed_amount=inv.total,
    )


def _missing(reason: str, action: Decision, *evidence: Evidence) -> Finding:
    return Finding(
        type=FindingType.MISSING_EVIDENCE, action=action, reason=reason, evidence=evidence
    )


def _cannot_price(data: AuditInput, finding: Finding) -> AuditResult:
    inv = data.invoice
    return AuditResult(
        decision=finding.action,
        findings=(finding,),
        lines=tuple(CalcLine(code=c.code, billed=c.amount, expected=None) for c in inv.charges),
        billed_total=inv.total,
    )


def audit(data: AuditInput) -> AuditResult:
    inv = data.invoice
    if duplicate := _duplicate(data):
        return duplicate

    bol = data.bol
    if bol is None:
        return _cannot_price(
            data,
            _missing(
                "Bill of lading is absent or unreadable",
                Decision.REQUEST_DOCUMENTS,
                inv.source.ref("pro_number"),
            ),
        )
    agreements = [a for a in data.agreements if a.in_force(bol.ship_date)]
    if len(agreements) != 1:
        return _cannot_price(
            data,
            _missing(
                f"{len(agreements)} rate agreement versions are in force on {bol.ship_date}",
                Decision.ESCALATE,
                bol.source.ref("ship_date"),
            ),
        )
    agreement = agreements[0]
    lane = (bol.origin_zip[:3], bol.dest_zip[:3])

    def price(weight: Decimal, class_name: str) -> Decimal | None:
        rate = agreement.lane_rates.get((*lane, class_name))
        return None if rate is None else linehaul_charge(agreement, rate, weight)

    bol_weight = bol.weight_lb
    bol_class = freight_class(bol_weight, cubic_inches(bol.units))
    weight, class_name = bol_weight, bol_class
    reweighed = (inv.billed_weight_lb, inv.billed_class) != (bol_weight, bol_class)
    findings: list[Finding] = []
    flags: list[Flag] = []

    cert = data.certificate
    if reweighed and data.certificate_unreadable:
        findings.append(
            _missing(
                "Weight certificate is unreadable",
                Decision.REQUEST_DOCUMENTS,
                inv.source.ref("billed_weight_lb"),
            )
        )
    if cert is not None:
        weight = cert.weight_lb
        class_name = freight_class(weight, cubic_inches(cert.units or bol.units))

    linehaul = price(weight, class_name)
    # What the invoice's own weight and class should cost: separates rate errors from reweighs.
    linehaul_as_billed = price(inv.billed_weight_lb, inv.billed_class)
    if linehaul is None or linehaul_as_billed is None:
        return _cannot_price(
            data,
            _missing(
                "No contracted rate for this lane and class",
                Decision.ESCALATE,
                agreement.source.ref("lane_rates"),
                inv.source.ref("billed_class"),
            ),
        )

    billed_linehaul = _billed(inv, LINEHAUL)
    rate_delta = billed_linehaul - linehaul_as_billed
    if rate_delta > TOLERANCE:
        findings.append(
            Finding(
                type=FindingType.RATE_MISMATCH,
                action=Decision.DISPUTE,
                reason="Billed linehaul is above the contracted rate, discount or minimum",
                expected=linehaul_as_billed,
                billed=billed_linehaul,
                delta=rate_delta,
                charge_code=LINEHAUL,
                evidence=(
                    inv.source.ref("linehaul"),
                    agreement.source.ref("lane_rates"),
                    agreement.source.ref("discount_percent"),
                ),
            )
        )

    reweigh_delta = linehaul_as_billed - linehaul
    if reweighed and reweigh_delta > TOLERANCE:
        if cert is None:
            flags.append(Flag.REQUEST_WEIGHT_CERTIFICATE)
            reason = "Billed weight or class differs from the BOL and no certificate supports it"
            proof = (bol.source.ref("weight_lb"),)
        else:
            reason = "Weight certificate contradicts the billed weight or class"
            proof = (cert.source.ref("certified_weight_lb"),)
        findings.append(
            Finding(
                type=FindingType.REWEIGH_RECLASS,
                action=Decision.DISPUTE,
                reason=reason,
                expected=linehaul,
                billed=linehaul_as_billed,
                delta=reweigh_delta,
                charge_code=LINEHAUL,
                evidence=(
                    inv.source.ref("billed_weight_lb"),
                    inv.source.ref("billed_class"),
                    *proof,
                ),
            )
        )

    billed_fuel = _billed(inv, FUEL)
    fuel_on_billed = fuel_charge(agreement, billed_linehaul)
    if billed_fuel - fuel_on_billed > TOLERANCE:
        findings.append(
            Finding(
                type=FindingType.FUEL_MISMATCH,
                action=Decision.DISPUTE,
                reason="Billed fuel is above the contract percent of the billed linehaul",
                expected=fuel_on_billed,
                billed=billed_fuel,
                delta=billed_fuel - fuel_on_billed,
                charge_code=FUEL,
                evidence=(inv.source.ref("fuel"), agreement.source.ref("fuel_percent")),
            )
        )

    fuel = fuel_charge(agreement, linehaul)
    lines = [
        CalcLine(code=LINEHAUL, billed=billed_linehaul, expected=linehaul),
        CalcLine(code=FUEL, billed=billed_fuel, expected=fuel),
    ]
    supported: set[str] = set()
    unchecked: list[str] = []  # fees that only a POD could confirm
    for charge in inv.charges:
        code = charge.code
        if code in (LINEHAUL, FUEL):
            continue
        fee = agreement.fees.get(code)
        expected: Decimal | None = ZERO
        problem: tuple[Decision, str, tuple[Evidence, ...]] | None = None
        requested = code in bol.requested
        if code in supported:
            problem = (Decision.DISPUTE, "Fee is billed twice", (inv.source.ref(code),))
        elif fee is None:
            problem = (
                Decision.DISPUTE,
                "Fee is not in the rate agreement",
                (agreement.source.ref("fees"),),
            )
        elif data.pod is None:
            expected = None
            unchecked.append(code)
        else:
            performed = data.pod.services.get(code, Service.UNKNOWN)
            pod_ref = data.pod.source.ref(code)
            if performed is Service.YES or (requested and performed is Service.UNKNOWN):
                supported.add(code)
                expected = fee
                if charge.amount - fee > TOLERANCE:
                    problem = (
                        Decision.DISPUTE,
                        "Fee is above the contracted amount",
                        (agreement.source.ref("fees"),),
                    )
            elif requested:
                problem = (
                    Decision.ESCALATE,
                    "BOL requested the service but the POD says it was not performed",
                    (bol.source.ref("requested"), pod_ref),
                )
            else:
                problem = (
                    Decision.DISPUTE,
                    "Service was not requested on the BOL and the POD does not show it",
                    (bol.source.ref("requested"), pod_ref),
                )
        lines.append(CalcLine(code=code, billed=charge.amount, expected=expected))
        if problem:
            action, reason, evidence = problem
            findings.append(
                Finding(
                    type=FindingType.UNSUPPORTED_ACCESSORIAL,
                    action=action,
                    reason=reason,
                    expected=expected,
                    billed=charge.amount,
                    delta=charge.amount - expected,
                    charge_code=code,
                    evidence=(inv.source.ref(code), *evidence),
                )
            )

    if unchecked:
        findings.append(
            _missing(
                f"Proof of delivery is needed to check: {', '.join(unchecked)}",
                Decision.REQUEST_DOCUMENTS,
                *(inv.source.ref(code) for code in unchecked),
            )
        )

    if sum((c.amount for c in inv.charges), ZERO) != inv.total:
        flags.append(Flag.TOTAL_DOES_NOT_ADD_UP)
    if inv.corrects_invoice_id is None and _earlier_same_shipment(data):
        flags.append(Flag.POSSIBLE_REBILL)

    priced = all(line.expected is not None for line in lines)
    expected_total = sum((line.expected for line in lines), ZERO) if priced else None
    disputed = None if expected_total is None else inv.total - expected_total
    if disputed is not None and disputed < -TOLERANCE:
        flags.append(Flag.UNDERBILLED)

    return AuditResult(
        decision=_decide(findings, flags, disputed),
        findings=tuple(findings),
        flags=tuple(flags),
        lines=tuple(lines),
        billed_total=inv.total,
        expected_total=expected_total,
        disputed_amount=None if disputed is None else max(disputed, ZERO),
        agreement_version=agreement.version,
        freight_class=class_name,
        priced_weight_lb=weight,
    )


def _decide(findings: list[Finding], flags: list[Flag], disputed: Decimal | None) -> Decision:
    """PRD 5.3 priority. Duplicates return earlier. Underbilling is never disputed."""
    actions = {f.action for f in findings}
    for decision in (Decision.ESCALATE, Decision.REQUEST_DOCUMENTS):
        if decision in actions:
            return decision
    if {Flag.TOTAL_DOES_NOT_ADD_UP, Flag.POSSIBLE_REBILL, Flag.UNDERBILLED} & set(flags):
        return Decision.ESCALATE
    if Decision.DISPUTE in actions:
        # Overcharges offset by undercharges leave nothing to dispute: a person decides.
        return Decision.DISPUTE if disputed and disputed > TOLERANCE else Decision.ESCALATE
    return Decision.PAY
