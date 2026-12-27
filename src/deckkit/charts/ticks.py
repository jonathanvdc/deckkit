"""Round tick grids without rounding data or changing which observations fit."""

from __future__ import annotations

from decimal import Context, Decimal, localcontext
from math import ceil, floor, isfinite, ulp
from sys import float_info


def check_tick_count(count: int) -> None:
    if type(count) is not int or count < 2:
        raise ValueError("Axis tick count must be an integer of at least two")


def _step(span: Decimal, count: int) -> Decimal:
    check_tick_count(count)
    if not span.is_finite() or span <= 0:
        raise ValueError("Tick span must be positive and finite")
    rough = span / (count - 1)
    magnitude = Decimal(1).scaleb(rough.adjusted())
    normalized = float(rough / magnitude)
    if normalized >= 50**0.5:
        factor = 10
    elif normalized >= 10**0.5:
        factor = 5
    elif normalized >= 2**0.5:
        factor = 2
    else:
        factor = 1
    return factor * magnitude


def nice_step(span: float, tick_count: int) -> float:
    """Choose a positive 1, 2 or 5 times a power of ten."""
    with localcontext(Context(prec=34)):
        step = _step(Decimal(str(span)), tick_count)
        return min(float_info.max, max(ulp(0.0), float(step)))


def _grid(domain: tuple[float, float], count: int) -> tuple[Decimal, Decimal, Decimal]:
    # Decimal indices preserve authored decimal boundaries such as 0.6 / 0.1.
    # Use more than the round-trip precision of a double, even when the
    # application has changed the global decimal precision.
    if not all(isfinite(v) for v in domain):
        raise ValueError("Tick domain must be finite")
    lo, hi = (Decimal(str(v)) for v in domain)
    step = _step(hi - lo, count)
    return lo / step, hi / step, step


def nice_domain(
    domain: tuple[float, float], tick_count: int = 5
) -> tuple[float, float]:
    """Enclose the observations, retaining a finite limit at either extreme."""
    with localcontext(Context(prec=34)):
        low, high, step = _grid(domain, tick_count)
        a, b = float(floor(low) * step), float(ceil(high) * step)
        return (a if isfinite(a) else domain[0], b if isfinite(b) else domain[1])


def nice_ticks(domain: tuple[float, float], tick_count: int = 5) -> tuple[float, ...]:
    """Enumerate in-domain tick values once, even between adjacent floats."""
    with localcontext(Context(prec=34)):
        low, high, step = _grid(domain, tick_count)
        return tuple(
            dict.fromkeys(float(i * step) for i in range(ceil(low), floor(high) + 1))
        )
