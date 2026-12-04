"""Money helpers. All amounts are stored as integer cents; tax rates as basis points."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_CENTS = 10_000_000 * 100  # $10M sanity cap


def parse_int(text, max_digits=6):
    """Strict ASCII whole number ("²" or "1e3" are rejected). Returns None if invalid."""
    s = str(text or "").strip().lstrip("#")
    return int(s) if re.fullmatch(r"[0-9]{1,%d}" % max_digits, s) else None


def parse_money(text):
    """'$1,234.5' -> 123450 cents. Returns None for blank; raises ValueError if invalid."""
    if text is None:
        return None
    s = str(text).strip().replace("$", "").replace(",", "")
    if s == "":
        return None
    if not re.fullmatch(r"[0-9]*\.?[0-9]+|[0-9]+\.", s):
        raise ValueError(f"'{text}' is not a valid amount")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not a valid amount")
    cents = int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents > MAX_CENTS:
        raise ValueError(f"'{text}' is too large")
    return cents


def fmt_money(cents):
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"


def parse_rate(text):
    """'8.25' (percent) -> 825 basis points."""
    s = str(text).strip().replace("%", "")
    if s == "":
        return 0
    if not re.fullmatch(r"[0-9]*\.?[0-9]+", s):
        raise ValueError(f"'{text}' is not a valid tax rate")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not a valid tax rate")
    if d < 0 or d > 25:
        raise ValueError("Tax rate must be between 0 and 25%")
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def fmt_rate(bp):
    d = (Decimal(bp) / 100).normalize()
    return f"{d:f}%"


def tax_for(subtotal_cents, rate_bp):
    """Tax on a subtotal, rounded half-up to the cent."""
    d = Decimal(subtotal_cents) * Decimal(rate_bp) / Decimal(10000)
    return int(d.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
