from __future__ import annotations

from collections.abc import Hashable, Iterable
from dataclasses import dataclass
from functools import cached_property
from math import ceil, floor, isfinite, log, log1p, nextafter, ulp
from sys import float_info
from typing import Generic, TypeVar

from ..units import Length, pt, require_length
from .ticks import check_tick_count, nice_domain, nice_step, nice_ticks

Category = TypeVar("Category", bound=Hashable)
Key_co = TypeVar("Key_co", bound=Hashable, covariant=True)
Output_co = TypeVar("Output_co", covariant=True)


def _categories(
    domain: tuple[Key_co, ...] | None, values: Iterable[Category]
) -> tuple[Key_co | Category, ...]:
    source: Iterable[Key_co | Category] = domain if domain is not None else values
    return tuple(dict.fromkeys(source))


def _number(value: float) -> float:
    result = float(value)
    if not isfinite(result):
        raise ValueError("Scale values must be finite")
    return result


@dataclass(frozen=True)
class LinearScaleSpec:
    domain: tuple[float, float] | None = None
    include_zero: bool = False
    nice: bool = True
    tick_count: int = 5

    def __post_init__(self) -> None:
        check_tick_count(self.tick_count)

    def infer_domain(self, values: Iterable[float]) -> tuple[float, float]:
        inferred = tuple(_number(value) for value in values)
        if self.domain is not None:
            lower, upper = map(_number, self.domain)
        elif inferred:
            lower, upper = min(inferred), max(inferred)
        else:
            lower, upper = 0.0, 1.0
        if lower > upper:
            raise ValueError("Linear scale domain must be ordered")
        if self.include_zero:
            lower, upper = min(lower, 0.0), max(upper, 0.0)
        if lower == upper:
            padding = max(abs(lower) * 0.05, ulp(lower)) if lower else 0.5
            lower = max(-float_info.max, lower - padding)
            upper = min(float_info.max, upper + padding)
        if self.nice and self.domain is None:
            return nice_domain((lower, upper), self.tick_count)
        return lower, upper

    def resolve(
        self,
        values: Iterable[float],
        output: tuple[Length, Length],
    ) -> LinearScale:
        return LinearScale(self.infer_domain(values), output)


@dataclass(frozen=True)
class LinearScale:
    domain: tuple[float, float]
    output: tuple[Length, Length]

    def __post_init__(self) -> None:
        if _number(self.domain[0]) >= _number(self.domain[1]):
            raise ValueError("Linear scale domain must be strictly increasing")
        require_length(self.output[0])
        require_length(self.output[1])

    def __call__(self, value: float) -> Length:
        lower, upper = self.domain
        position = _number(value) - lower
        span = upper - lower
        # Opposite finite extremes can differ by more than a float can hold.
        if not isfinite(position) or not isfinite(span):
            position = value / 2 - lower / 2
            span = upper / 2 - lower / 2
        amount = position / span
        return self.output[0] + (self.output[1] - self.output[0]) * amount

    def ticks(self, tick_count: int = 5) -> tuple[float, ...]:
        """Prefer round ticks, falling back to both limits on a sparse grid."""
        ticks = nice_ticks(self.domain, tick_count)
        return ticks if len(ticks) >= 2 else self.domain


def _positive(value: float) -> float:
    number = _number(value)
    if number <= 0:
        raise ValueError("Log scales require positive values, including bar baselines")
    return number


def _check_base(base: float) -> None:
    if not isfinite(base) or base <= 1:
        raise ValueError("Log scale base must be finite and greater than one")


def _power(base: float, exponent: int) -> float:
    # Rounding an extreme observation out to the next power can exceed the
    # floating-point range. Keep the original limit at that end of the axis.
    try:
        return float(base) ** exponent
    except OverflowError:
        return float("inf")


def _log_ratio(value: float, origin: float) -> float:
    # Subtraction of nearly equal logarithms can erase a narrow domain.
    if origin / 2 < value < origin * 2:
        return log1p((value - origin) / origin)
    return log(value) - log(origin)


@dataclass(frozen=True)
class LogScaleSpec:
    """A positive quantitative scale. Domains and marks use original units."""

    domain: tuple[float, float] | None = None
    base: float = 10.0
    nice: bool = True

    def __post_init__(self) -> None:
        _check_base(self.base)

    def infer_domain(self, values: Iterable[float]) -> tuple[float, float]:
        inferred = tuple(_positive(value) for value in values)
        if self.domain is not None:
            lower, upper = map(_positive, self.domain)
            if lower >= upper:
                raise ValueError("Log scale domain must be strictly increasing")
            return lower, upper
        if not inferred:
            return 1.0, self.base
        lower, upper = min(inferred), max(inferred)
        if lower == upper:
            lower = lower / self.base or lower
            upper = min(upper * self.base, float_info.max)
            if lower == upper:
                upper = nextafter(upper, float("inf"))
        if self.nice:
            # Avoid adding an extra decade when a power rounds just past an integer.
            low = _power(self.base, floor(log(lower, self.base) + 1e-12))
            high = _power(self.base, ceil(log(upper, self.base) - 1e-12))
            if 0 < low < lower:
                lower = low
            if upper < high < float("inf"):
                upper = high
        return lower, upper

    def resolve(
        self, values: Iterable[float], output: tuple[Length, Length]
    ) -> LogScale:
        return LogScale(self.infer_domain(values), output, self.base)


@dataclass(frozen=True)
class LogScale:
    domain: tuple[float, float]
    output: tuple[Length, Length]
    base: float = 10.0

    def __post_init__(self) -> None:
        _check_base(self.base)
        if _positive(self.domain[0]) >= _positive(self.domain[1]):
            raise ValueError("Log scale domain must be strictly increasing")
        require_length(self.output[0])
        require_length(self.output[1])

    def __call__(self, value: float) -> Length:
        lower, upper = self.domain
        amount = _log_ratio(_positive(value), lower) / _log_ratio(upper, lower)
        return self.output[0] + (self.output[1] - self.output[0]) * amount

    def ticks(self, tick_count: int = 5) -> tuple[float, ...]:
        """Return major powers, spacing them farther apart for wide domains."""
        lower, upper = self.domain
        start, end = log(lower, self.base), log(upper, self.base)
        span = _log_ratio(upper, lower) / log(self.base)
        stride = max(1, round(nice_step(span, tick_count)))
        first = ceil((start - 1e-12) / stride) * stride
        last = floor(end + 1e-12)
        powers = tuple(
            dict.fromkeys(
                power
                for i in range(first, last + 1, stride)
                if lower <= (power := _power(self.base, i)) <= upper
            )
        )
        if len(powers) >= 2:
            return powers
        # A narrow domain can fit entirely between two consecutive powers.
        return self.domain


@dataclass(frozen=True)
class BandScaleSpec(Generic[Key_co]):
    domain: tuple[Key_co, ...] | None = None
    padding_inner: float = 0.1
    padding_outer: float = 0.05

    def __post_init__(self) -> None:
        if not 0 <= self.padding_inner < 1:
            raise ValueError("Band scale inner padding must be between zero and one")
        if not isfinite(self.padding_outer) or self.padding_outer < 0:
            raise ValueError("Band scale outer padding must be non-negative")

    def infer_domain(self, values: Iterable[Category]) -> tuple[Key_co | Category, ...]:
        return _categories(self.domain, values)

    def resolve(
        self, values: Iterable[Category], output: tuple[Length, Length]
    ) -> BandScale[Key_co | Category]:
        return BandScale(
            self.infer_domain(values),
            output,
            self.padding_inner,
            self.padding_outer,
        )


@dataclass(frozen=True)
class _CategoricalScale(Generic[Key_co]):
    domain: tuple[Key_co, ...]

    @cached_property
    def _indices(self) -> dict[Hashable, int]:
        indices: dict[Hashable, int] = {}
        for i, key in enumerate(self.domain):
            indices.setdefault(key, i)
        return indices

    def __contains__(self, value: Hashable) -> bool:
        return value in self._indices


@dataclass(frozen=True)
class BandScale(_CategoricalScale[Key_co]):
    output: tuple[Length, Length]
    padding_inner: float
    padding_outer: float

    @property
    def step(self) -> Length:
        return -self._signed_step if self._signed_step < pt(0) else self._signed_step

    @property
    def _signed_step(self) -> Length:
        if not self.domain:
            return pt(0)
        extent = self.output[1] - self.output[0]
        denominator = len(self.domain) - self.padding_inner + 2 * self.padding_outer
        return extent / denominator

    @property
    def bandwidth(self) -> Length:
        return self.step * (1 - self.padding_inner)

    def __call__(self, value: Hashable) -> Length:
        index = self._indices[value]
        offset = self.padding_outer + index
        if self._signed_step < pt(0):
            offset += 1 - self.padding_inner
        return self.output[0] + self._signed_step * offset

    def center(self, value: Hashable) -> Length:
        return self(value) + self.bandwidth / 2


@dataclass(frozen=True)
class OrdinalScaleSpec(Generic[Key_co, Output_co]):
    output: tuple[Output_co, ...]
    domain: tuple[Key_co, ...] | None = None

    def __post_init__(self) -> None:
        if not self.output:
            raise ValueError("Ordinal scale requires at least one output")

    def resolve(
        self, values: Iterable[Category]
    ) -> OrdinalScale[Key_co | Category, Output_co]:
        return OrdinalScale(_categories(self.domain, values), self.output)


@dataclass(frozen=True)
class OrdinalScale(_CategoricalScale[Key_co], Generic[Key_co, Output_co]):
    output: tuple[Output_co, ...]

    def __call__(self, value: Hashable) -> Output_co:
        index = self._indices[value]
        return self.output[index % len(self.output)]
