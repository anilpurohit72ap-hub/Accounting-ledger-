"""Money helpers. Amounts are stored as integer minor units (cents / paise)."""
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def q(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def to_minor(x) -> int:
    return int(q(x) * 100)


def from_minor(n: int | None) -> Decimal:
    return (Decimal(n or 0) / 100).quantize(CENT)


def convert(minor: int, rate: Decimal) -> int:
    """Convert a minor-unit amount using an exchange rate, rounding half up."""
    return int((Decimal(minor) * Decimal(rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def pct_of(minor: int, rate_pct: Decimal) -> int:
    return int((Decimal(minor) * Decimal(rate_pct) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
