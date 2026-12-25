from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from ..canvas import CanvasContext, CanvasElement
from ..units import Length, pt, require_length
from .context import ChartContext

Datum = TypeVar("Datum")
ValueType_co = TypeVar("ValueType_co", covariant=True)
Channel = Literal["x", "y", "color"]
DomainKind = Literal["quantitative", "categorical"]


@dataclass(frozen=True)
class Value(Generic[Datum, ValueType_co]):
    label: str
    accessor: Callable[[Datum], ValueType_co]

    def __post_init__(self) -> None:
        if not self.label:
            raise ValueError("Chart value labels must not be empty")
        if not callable(self.accessor):
            raise TypeError("Chart value accessors must be callable")

    def __call__(self, datum: Datum) -> ValueType_co:
        return self.accessor(datum)


def value(
    label: str, accessor: Callable[[Datum], ValueType_co]
) -> Value[Datum, ValueType_co]:
    return Value(label, accessor)


@dataclass(frozen=True)
class DomainContribution:
    channel: Channel
    kind: DomainKind | None
    values: tuple[float | Hashable, ...]
    include_zero: bool = False
    label: str | None = None
    symbol: Literal["square", "line", "point"] = "square"

    @classmethod
    def quantitative(
        cls,
        channel: Channel,
        values: Iterable[float],
        *,
        include_zero: bool = False,
        label: str | None = None,
    ) -> DomainContribution:
        return cls(channel, "quantitative", tuple(values), include_zero, label)

    @classmethod
    def categorical(
        cls,
        channel: Channel,
        values: Iterable[Hashable],
        *,
        label: str | None = None,
        symbol: Literal["square", "line", "point"] = "square",
    ) -> DomainContribution:
        return cls(channel, "categorical", tuple(values), label=label, symbol=symbol)


@dataclass(frozen=True)
class ChartOverflow:
    top: Length = pt(0)
    right: Length = pt(0)
    bottom: Length = pt(0)
    left: Length = pt(0)

    def __post_init__(self) -> None:
        for value in (self.top, self.right, self.bottom, self.left):
            require_length(value)
            if value < pt(0):
                raise ValueError("Chart overflow must be non-negative")

    @classmethod
    def maximum(cls, values: Iterable[ChartOverflow]) -> ChartOverflow:
        items = tuple(values)
        if not items:
            return cls()
        return cls(
            max(item.top for item in items),
            max(item.right for item in items),
            max(item.bottom for item in items),
            max(item.left for item in items),
        )


class ChartContent(ABC):
    """Declarative chart content that contributes domains and lowers to Canvas."""

    @abstractmethod
    def domain_contributions(self) -> Iterable[DomainContribution]:
        raise NotImplementedError

    def overflow(self) -> ChartOverflow:
        return ChartOverflow()

    def measured_overflow(self, canvas: CanvasContext) -> ChartOverflow:
        """Reserve space around the scales, accounting for themed text if needed."""
        return self.overflow()

    @abstractmethod
    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        raise NotImplementedError


@dataclass(frozen=True, init=False)
class CompositeChartContent(ChartContent):
    children: tuple[ChartContent, ...]

    def __init__(self, *children: ChartContent) -> None:
        if not all(isinstance(child, ChartContent) for child in children):
            raise TypeError("Composite chart children must be ChartContent values")
        object.__setattr__(self, "children", tuple(children))

    def domain_contributions(self) -> Iterable[DomainContribution]:
        return (
            contribution
            for child in self.children
            for contribution in child.domain_contributions()
        )

    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        return (element for child in self.children for element in child.lower(context))

    def overflow(self) -> ChartOverflow:
        return ChartOverflow.maximum(child.overflow() for child in self.children)

    def measured_overflow(self, canvas: CanvasContext) -> ChartOverflow:
        return ChartOverflow.maximum(
            child.measured_overflow(canvas) for child in self.children
        )


def chart_content(children: Sequence[ChartContent]) -> ChartContent:
    if len(children) == 1:
        return children[0]
    return CompositeChartContent(*children)
