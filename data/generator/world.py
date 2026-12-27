"""Fictional carriers, lanes and rate agreements (seeded)."""

import random
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
LANES = [("606", "303"), ("606", "752"), ("303", "100"), ("752", "900"),
         ("481", "606"), ("191", "328"), ("972", "841"), ("551", "802")]  # fmt: skip
CLASS_FACTOR = {"60": D("0.85"), "65": D("0.92"), "70": D("1.00"), "85": D("1.15"),
                "92.5": D("1.25"), "100": D("1.35"), "125": D("1.60")}  # fmt: skip
CARRIERS = [
    {"id": 1, "name": "Blue Ridge Freightways", "scac": "ZBRF"},
    {"id": 2, "name": "Harbor Lantern Transport", "scac": "ZHLT"},
    {"id": 3, "name": "Copper Mesa Lines", "scac": "ZCML"},
]
PERIODS = {1: (date(2026, 1, 1), date(2026, 9, 30)), 2: (date(2026, 10, 1), None)}


def cents(value: Decimal) -> Decimal:
    return value.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def agreements(rng: random.Random) -> list[dict]:
    result = []
    for carrier in CARRIERS:
        base = {lane: D(rng.randrange(8000, 14000, 25)) / 100 for lane in LANES}
        if carrier["id"] == 1:
            base[("606", "303")] = D("100.00")  # the golden example
        for version, (start, end) in PERIODS.items():
            golden = carrier["id"] == 1
            older = D("0.92") if version == 1 else D("1.00")
            fees = {"liftgate": D("180.00"), "residential": D("95.00"),
                    "appointment": D("60.00"), "inside_delivery": D("120.00")}  # fmt: skip
            if not golden or version == 1:
                fees = {k: v - D("5.00") * (carrier["id"] + 2 - version) for k, v in fees.items()}
            discount = {1: D("0.65"), 2: D("0.60"), 3: D("0.62")}[carrier["id"]]
            fuel = {1: D("0.20"), 2: D("0.22"), 3: D("0.18")}[carrier["id"]]
            if version == 1:
                discount, fuel = discount - D("0.03"), fuel - D("0.02")
            result.append(
                {
                    "carrier_id": carrier["id"],
                    "version": version,
                    "effective_from": start,
                    "effective_to": end,
                    "discount": discount,
                    "minimum": D("150.00") if golden else D("165.00"),
                    "fuel_percent": fuel,
                    "fees": fees,
                    "rates": {
                        (*lane, cls): cents(base[lane] * factor * older)
                        for lane in LANES
                        for cls, factor in CLASS_FACTOR.items()
                    },
                }
            )
    return result
