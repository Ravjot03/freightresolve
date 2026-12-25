from datetime import date
from decimal import Decimal as D

import pytest

from app.domain.audit import audit
from app.domain.freight_class import cubic_inches, freight_class
from app.domain.models import Decision, FindingType, Flag, WeightCertificate
from app.domain.money import to_cents
from tests.unit import factories as f


def types(result):
    return [finding.type for finding in result.findings]


GOLDEN_FEES = (("appointment", "60.00"), ("liftgate", "180.00"))


def test_golden_example():
    result = audit(f.inputs(invoice=f.invoice(fees=GOLDEN_FEES)))
    assert result.billed_total == D("1080.00")
    assert cubic_inches(f.bol().units) == D(184320)
    assert D(2000) * 1728 / D(184320) == D("18.75")
    assert result.freight_class == "70"
    assert [(x.code, x.expected) for x in result.lines] == [
        ("linehaul", D("700.00")),
        ("fuel", D("140.00")),
        ("appointment", D("60.00")),
        ("liftgate", D("0.00")),
    ]
    assert result.expected_total == D("900.00")
    assert types(result) == [FindingType.UNSUPPORTED_ACCESSORIAL]
    assert result.disputed_amount == D("180.00")
    assert result.decision is Decision.DISPUTE
    assert result.findings[0].evidence


@pytest.mark.parametrize(
    "requested,performed,decision",
    [
        (True, "yes", Decision.PAY),
        (False, "yes", Decision.PAY),
        (True, "unknown", Decision.PAY),
        (True, "no", Decision.ESCALATE),
        (False, "no", Decision.DISPUTE),
        (False, "unknown", Decision.DISPUTE),
        (True, None, Decision.REQUEST_DOCUMENTS),
        (False, None, Decision.REQUEST_DOCUMENTS),
    ],
)
def test_accessorial_evidence_table(requested, performed, decision):
    result = audit(
        f.inputs(
            invoice=f.invoice(fees=(("liftgate", "180.00"),)),
            bol=f.bol(requested=frozenset({"liftgate"} if requested else ())),
            pod=None if performed is None else f.pod(liftgate=performed),
        )
    )
    assert result.decision is decision


def test_ship_date_selects_agreement_version():
    old = audit(
        f.inputs(
            bol=f.bol(ship_date=date(2026, 9, 30)),
            invoice=f.invoice(linehaul="720.00", fuel="129.60", fees=(("appointment", "50.00"),)),
        )
    )
    assert (old.agreement_version, old.decision, old.expected_total) == (
        1,
        Decision.PAY,
        D("899.60"),
    )
    new = audit(f.inputs(bol=f.bol(ship_date=date(2026, 10, 1))))
    assert (new.agreement_version, new.expected_total) == (2, D("900.00"))


def test_no_agreement_in_force_escalates():
    result = audit(f.inputs(bol=f.bol(ship_date=date(2025, 1, 1))))
    assert result.decision is Decision.ESCALATE
    assert result.expected_total is None


@pytest.mark.parametrize(
    "value,expected", [("1.005", "1.01"), ("1.0049", "1.00"), ("2.675", "2.68")]
)
def test_half_up_rounding(value, expected):
    assert to_cents(D(value)) == D(expected)


def test_rounds_each_line():
    # 1003 lb x 100.00/CWT x 0.35 = 351.05; 20% of that = 70.21
    result = audit(
        f.inputs(
            bol=f.bol(weight_lb=D(1003), units=(f.UNIT,)),
            invoice=f.invoice(linehaul="351.05", fuel="70.21", fees=(), billed_weight_lb=D(1003)),
        )
    )
    assert [x.expected for x in result.lines] == [D("351.05"), D("70.21")]
    assert result.decision is Decision.PAY


def test_minimum_charge():
    result = audit(
        f.inputs(
            bol=f.bol(weight_lb=D(300), units=(f.UNIT.model_copy(update={"height_in": D(14)}),)),
            invoice=f.invoice(linehaul="150.00", fuel="30.00", fees=(), billed_weight_lb=D(300)),
        )
    )
    assert result.decision is Decision.PAY


@pytest.mark.parametrize(
    "density,name",
    [("0.5", "400"), ("1", "300"), ("9.99", "100"), ("10", "92.5"), ("15", "70"),
     ("22.5", "65"), ("50", "50"), ("80", "50")],
)  # fmt: skip
def test_freight_class_breaks(density, name):
    assert freight_class(D(density) * 10, D(1728) * 10) == name


@pytest.mark.parametrize(
    "linehaul,decision", [("701.00", Decision.PAY), ("701.01", Decision.DISPUTE)]
)
def test_one_dollar_tolerance(linehaul, decision):
    fuel = str(to_cents(D(linehaul) * D("0.20")))
    assert audit(f.inputs(invoice=f.invoice(linehaul=linehaul, fuel=fuel))).decision is decision


def test_wrong_linehaul_does_not_also_raise_fuel():
    result = audit(f.inputs(invoice=f.invoice(linehaul="800.00", fuel="160.00")))
    assert types(result) == [FindingType.RATE_MISMATCH]
    assert result.disputed_amount == D("120.00")


def test_fuel_mismatch():
    result = audit(f.inputs(invoice=f.invoice(fuel="175.00")))
    assert types(result) == [FindingType.FUEL_MISMATCH]
    assert result.disputed_amount == D("35.00")


def test_underbilled_is_reviewed_not_disputed():
    result = audit(f.inputs(invoice=f.invoice(linehaul="600.00", fuel="120.00")))
    assert result.decision is Decision.ESCALATE
    assert Flag.UNDERBILLED in result.flags
    assert result.findings == ()
    assert result.disputed_amount == D("0.00")


def test_supported_fee_above_contract_is_disputed():
    result = audit(f.inputs(invoice=f.invoice(fees=(("appointment", "90.00"),))))
    assert result.disputed_amount == D("30.00")


def test_fee_billed_twice():
    fees = (("appointment", "60.00"), ("appointment", "60.00"))
    result = audit(f.inputs(invoice=f.invoice(fees=fees)))
    assert result.disputed_amount == D("60.00")


def test_duplicate_disputes_full_amount_over_everything():
    earlier = f.invoice(fees=GOLDEN_FEES)
    later = f.invoice(fees=GOLDEN_FEES, invoice_id=2, number="INV-2")
    result = audit(f.inputs(invoice=later, earlier_invoices=(earlier,), pod=None))
    assert types(result) == [FindingType.DUPLICATE_INVOICE]
    assert result.decision is Decision.DISPUTE
    assert result.disputed_amount == D("1080.00")
    assert result.expected_total == D("0.00")


@pytest.mark.parametrize("change", [{"void": True}, {"carrier_id": 2}, {"pro_number": "PRO-2"}])
def test_not_a_duplicate(change):
    later = f.invoice(invoice_id=2)
    result = audit(f.inputs(invoice=later, earlier_invoices=(f.invoice(**change),)))
    assert result.decision is Decision.PAY


def test_correction_is_not_a_duplicate():
    later = f.invoice(invoice_id=2, corrects_invoice_id=1)
    assert audit(f.inputs(invoice=later, earlier_invoices=(f.invoice(),))).is_clean


def test_same_pro_different_charges_escalates():
    later = f.invoice(invoice_id=2, fees=())
    result = audit(f.inputs(invoice=later, earlier_invoices=(f.invoice(),)))
    assert result.decision is Decision.ESCALATE


# A reweigh: 2400 lb in the same space is density 22.5, class 65.
REWEIGHED = dict(billed_weight_lb=D(2400), billed_class="65")
CLASS_65 = f.agreement_v2(
    lane_rates={("606", "303", "70"): D("100.00"), ("606", "303", "65"): D("95.00")}
)


def reweigh_inputs(**changes):
    invoice = f.invoice(linehaul="798.00", fuel="159.60", **REWEIGHED)
    return f.inputs(invoice=invoice, agreements=(CLASS_65,), **changes)


def test_reweigh_supported_by_certificate_is_accepted():
    result = audit(
        reweigh_inputs(certificate=WeightCertificate(source=f.source(6), weight_lb=D(2400)))
    )
    assert result.is_clean
    assert result.expected_total == D("1017.60")


def test_reweigh_contradicted_by_certificate():
    result = audit(
        reweigh_inputs(certificate=WeightCertificate(source=f.source(6), weight_lb=D(2000)))
    )
    assert types(result) == [FindingType.REWEIGH_RECLASS]
    assert result.disputed_amount == D("117.60")
    assert Flag.REQUEST_WEIGHT_CERTIFICATE not in result.flags


def test_reweigh_without_certificate_disputes_and_requests_it():
    result = audit(reweigh_inputs())
    assert result.decision is Decision.DISPUTE
    assert result.disputed_amount == D("117.60")
    assert Flag.REQUEST_WEIGHT_CERTIFICATE in result.flags


def test_unreadable_certificate_requests_documents():
    result = audit(reweigh_inputs(certificate_unreadable=True))
    assert result.decision is Decision.REQUEST_DOCUMENTS


def test_missing_bol_requests_documents():
    result = audit(f.inputs(bol=None))
    assert result.decision is Decision.REQUEST_DOCUMENTS
    assert result.disputed_amount is None


def test_escalate_outranks_request_and_dispute():
    result = audit(
        f.inputs(
            invoice=f.invoice(linehaul="900.00", fuel="180.00", fees=(("liftgate", "180.00"),)),
            bol=f.bol(requested=frozenset({"liftgate"})),
            pod=f.pod(liftgate="no"),
        )
    )
    assert result.decision is Decision.ESCALATE
    assert len(result.findings) == 2
