"""Builders for the golden example (PRD 5.4). Tests override single fields."""

from datetime import date
from decimal import Decimal as D

from app.domain import models as m

UNIT = m.HandlingUnit(length_in=D(48), width_in=D(40), height_in=D(48))
FEES = {
    "liftgate": D("180.00"),
    "residential": D("95.00"),
    "appointment": D("60.00"),
    "inside_delivery": D("120.00"),
}


def source(document_id: int) -> m.Source:
    return m.Source(document_id=document_id)


def agreement_v1() -> m.Agreement:
    return m.Agreement(
        source=source(1),
        version=1,
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 9, 30),
        discount=D("0.60"),
        minimum=D("140.00"),
        fuel_percent=D("0.18"),
        lane_rates={("606", "303", "70"): D("90.00")},
        fees={"liftgate": D("150.00"), "appointment": D("50.00")},
    )


def agreement_v2(**changes) -> m.Agreement:
    values = dict(
        source=source(2),
        version=2,
        effective_from=date(2026, 10, 1),
        discount=D("0.65"),
        minimum=D("150.00"),
        fuel_percent=D("0.20"),
        lane_rates={
            ("606", "303", "70"): D("100.00"),
            ("606", "303", "85"): D("120.00"),
        },
        fees=FEES,
    )
    return m.Agreement(**(values | changes))


def bol(**changes) -> m.BillOfLading:
    values = dict(
        source=source(3),
        ship_date=date(2026, 11, 10),
        origin_zip="60601",
        dest_zip="30301",
        weight_lb=D(2000),
        units=(UNIT, UNIT),
        requested=frozenset({"appointment"}),
    )
    return m.BillOfLading(**(values | changes))


def pod(**services) -> m.ProofOfDelivery:
    return m.ProofOfDelivery(source=source(4), services=services or {"appointment": "yes"})


def invoice(
    linehaul="700.00", fuel="140.00", fees=(("appointment", "60.00"),), **changes
) -> m.Invoice:
    charges = tuple(
        m.Charge(code=code, amount=D(amount))
        for code, amount in (("linehaul", linehaul), ("fuel", fuel), *fees)
    )
    values = dict(
        source=source(5),
        invoice_id=1,
        carrier_id=1,
        pro_number="PRO-1",
        number="INV-1",
        received_date=date(2026, 11, 20),
        billed_weight_lb=D(2000),
        billed_class="70",
        charges=charges,
        total=sum(c.amount for c in charges),
    )
    return m.Invoice(**(values | changes))


def inputs(**changes) -> m.AuditInput:
    values = dict(
        invoice=invoice(),
        agreements=(agreement_v1(), agreement_v2()),
        bol=bol(),
        pod=pod(appointment="yes", liftgate="no"),
    )
    return m.AuditInput(**(values | changes))
