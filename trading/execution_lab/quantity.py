"""Exact share quantities for the execution core. LOCAL / OFFLINE code; no network.

Two separate rules:
- **Broker-reported quantities** (fills, filled and ordered quantities, positions, open orders) are kept EXACTLY as
  reported, as `Decimal`. Nothing is truncated or rounded: a 0.4-share execution stays 0.4, and a 0.4-share position is
  never shown as flat. A value that is not a finite decimal number raises `InvalidQuantity` (an explicit failure); it
  is never replaced by zero.
- **Orders we send** are whole shares only (`whole_shares`). That restriction is separate: it never changes how a
  reported fill or position is recorded.

Fractional broker quantities are recorded exactly but are UNSUPPORTED for further action: the ledger flags them, new
entries are blocked, protective stops and exits for the fractional part are refused, and the owner is alerted.
Alpaca does not document whether paper partial fills of a whole-share order can be fractional (checked 2026-11-12).
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation

_DECIMAL = re.compile(r"^[+-]?\d+(\.\d+)?$")
ZERO = Decimal(0)


class InvalidQuantity(ValueError):
    """A quantity that is missing, not a finite decimal number, or negative where it must not be."""


def qty(x, what: str = "quantity", *, allow_negative: bool = False) -> Decimal:
    """Parse one quantity exactly. Accepts int, Decimal, a plain decimal string ("0.4", "12", "-3" when allowed) or a
    finite float (taken by its shortest decimal form). Anything else raises InvalidQuantity."""
    if isinstance(x, bool) or x is None:
        raise InvalidQuantity(f"{what}: {x!r} is not a quantity")
    try:
        if isinstance(x, Decimal):
            d = x
        elif isinstance(x, int):
            d = Decimal(x)
        elif isinstance(x, float):
            if not math.isfinite(x):
                raise InvalidQuantity(f"{what}: {x!r} is not finite")
            d = Decimal(repr(x))
        elif isinstance(x, str):
            s = x.strip()
            if not _DECIMAL.match(s):
                raise InvalidQuantity(f"{what}: {x!r} is not a plain decimal number")
            d = Decimal(s)
        else:
            raise InvalidQuantity(f"{what}: {type(x).__name__} {x!r} is not a quantity")
    except InvalidOperation as exc:
        raise InvalidQuantity(f"{what}: {x!r} ({exc})") from exc
    if not d.is_finite():
        raise InvalidQuantity(f"{what}: {x!r} is not finite")
    if d < 0 and not allow_negative:
        raise InvalidQuantity(f"{what}: {x!r} is negative")
    return d


def is_whole(d: Decimal) -> bool:
    return d == d.to_integral_value()


def whole_shares(x, what: str = "order quantity") -> int:
    """Quantity for an order WE send: a positive whole number of shares, or InvalidQuantity."""
    d = qty(x, what)
    if d <= 0 or not is_whole(d):
        raise InvalidQuantity(f"{what}: {x!r} is not a positive whole number of shares (whole-share orders only)")
    return int(d)


def money(q: Decimal, price) -> Decimal:
    """Quantity × price, exactly in decimal (the price is taken by its shortest decimal form)."""
    return q * (price if isinstance(price, Decimal) else Decimal(repr(float(price))))


def text(d: Decimal) -> str:
    """Exact plain text (no exponent): Decimal("0.40") -> "0.4", Decimal("2") -> "2"."""
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s


def jsonable(obj):
    """For JSON views (the city). A Decimal becomes a number for DISPLAY (int when whole, else float), and every dict
    entry holding a Decimal also gets an exact text sibling `<key>_exact` ("0.4"). The ledger and the `_exact` fields
    are authoritative; the browser's number is display only and must never be used for accounting."""
    if isinstance(obj, Decimal):
        return int(obj) if is_whole(obj) else float(obj)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[k] = jsonable(v)
            if isinstance(v, Decimal):
                out[f"{k}_exact"] = text(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    return obj
