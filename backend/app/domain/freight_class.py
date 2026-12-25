import json
from decimal import Decimal
from functools import cache
from pathlib import Path

CUBIC_INCHES_PER_FOOT = Decimal(1728)


@cache
def _breaks() -> tuple[tuple[Decimal, str], ...]:
    data = json.loads((Path(__file__).parent / "freight_classes.json").read_text())
    return tuple((Decimal(density), name) for density, name in data["breaks"])


def cubic_inches(units) -> Decimal:
    return sum((u.length_in * u.width_in * u.height_in for u in units), Decimal(0))


def freight_class(weight_lb: Decimal, volume_cubic_inches: Decimal) -> str:
    if weight_lb <= 0 or volume_cubic_inches <= 0:
        raise ValueError("weight and volume must be positive")
    for minimum_density, name in _breaks():
        # Cross-multiplied so that a density exactly on a break is never lost to division.
        if weight_lb * CUBIC_INCHES_PER_FOOT >= minimum_density * volume_cubic_inches:
            return name
    raise AssertionError("unreachable: the last break is zero")
