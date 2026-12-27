from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Generic, Literal, TypeVar

from ..canvas import CanvasElement
from ..drawables import Bounds
from ..units import Length, pt, require_length
from .context import ChartContext
from .labels import LabelRequest

Datum = TypeVar("Datum")
Datum_contra = TypeVar("Datum_contra", contravariant=True)
ValueType_co = TypeVar("ValueType_co", covariant=True)
Channel = Literal["x", "y", "color"]
DomainKind = Literal["quantitative", "categorical"]


@dataclass(frozen=True)
class Value(Generic[Datum_contra, ValueType_co]):
    label: str
    accessor: Callable[[Datum_contra], ValueType_co]

    def __post_init__(self) -> None:
        if not self.label:
            raise ValueError("Chart value labels must not be empty")
        if not callable(self.accessor):
            raise TypeError("Chart value accessors must be callable")

    def __call__(self, datum: Datum_contra) -> ValueType_co:
        return self.accessor(datum)


def value(
    label: str, accessor: Callable[[Datum], ValueType_co]
) -> Value[Datum, ValueType_co]:
    return Value(label, accessor)


@dataclass(frozen=True)
class DomainContribution:
    """Unspecified kinds follow the shared axis. References extend data in order."""

    channel: Channel
    kind: DomainKind | None
    values: tuple[float | Hashable, ...]
    include_zero: bool = False
    label: str | None = None
    symbol: Literal["square", "line", "point"] = "square"

    role: Literal["data", "reference"] = "data"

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


@dataclass(frozen=True)
class MarkMeasurement:
    """Required geometry and preferred label insets, both relative to the scales."""

    geometry: ChartOverflow = ChartOverflow()
    labels: ChartOverflow = ChartOverflow()

    def fit(self, plot: Bounds) -> ChartOverflow:
        # Drop optional insets one dimension at a time. If even the symbols
        # cannot fit, clip them at the frame instead of reversing a scale.
        def fit_axis(
            size: Length, a: Length, b: Length, x: Length, y: Length
        ) -> tuple[Length, Length]:
            if max(a, x) + max(b, y) < size:
                return max(a, x), max(b, y)
            if a + b < size:
                return a, b
            return pt(0), pt(0)

        g, labels = self.geometry, self.labels
        left, right = fit_axis(plot.width, g.left, g.right, labels.left, labels.right)
        top, bottom = fit_axis(plot.height, g.top, g.bottom, labels.top, labels.bottom)
        return ChartOverflow(top, right, bottom, left)


@dataclass
class MarkLayout:
    """One layout pass. Hidden symbols can reserve space without being drawn."""

    elements: list[CanvasElement] = field(default_factory=list)
    labels: list[LabelRequest] = field(default_factory=list)
    obstacles: list[Bounds | CanvasElement] = field(default_factory=list)

    def add(self, element: CanvasElement, *, visible: bool = True) -> None:
        if visible:
            self.elements.append(element)
        else:
            self.obstacles.append(element)


class ChartContent(ABC):
    """A mark or composition that can be evaluated once for a chart."""

    @abstractmethod
    def prepare(self) -> PreparedChartContent:
        """Capture the observations shared by all passes of this render."""
        raise NotImplementedError


class PreparedChartContent(ChartContent):
    """Contribute domains, measure with resolved domains, then lay out marks."""

    def prepare(self) -> PreparedChartContent:
        return self

    @abstractmethod
    def domain_contributions(self) -> Iterable[DomainContribution]:
        raise NotImplementedError

    def measure(self, context: ChartContext) -> MarkMeasurement:
        return MarkMeasurement()

    @abstractmethod
    def layout(self, context: ChartContext) -> MarkLayout:
        raise NotImplementedError


@dataclass(frozen=True, init=False)
class CompositeChartContent(ChartContent):
    children: tuple[ChartContent, ...]

    def __init__(self, *children: ChartContent) -> None:
        if not all(isinstance(child, ChartContent) for child in children):
            raise TypeError("Composite chart children must be ChartContent values")
        object.__setattr__(self, "children", tuple(children))

    def prepare(self) -> PreparedChartContent:
        return _PreparedComposite(tuple(child.prepare() for child in self.children))


@dataclass(frozen=True)
class _PreparedComposite(PreparedChartContent):
    children: tuple[PreparedChartContent, ...]

    def domain_contributions(self) -> Iterable[DomainContribution]:
        return (
            contribution
            for child in self.children
            for contribution in child.domain_contributions()
        )

    def measure(self, context: ChartContext) -> MarkMeasurement:
        measurements = [child.measure(context) for child in self.children]
        return MarkMeasurement(
            ChartOverflow.maximum(m.geometry for m in measurements),
            ChartOverflow.maximum(m.labels for m in measurements),
        )

    def layout(self, context: ChartContext) -> MarkLayout:
        result = MarkLayout()
        for child in self.children:
            layout = child.layout(context)
            result.elements.extend(layout.elements)
            result.labels.extend(layout.labels)
            result.obstacles.extend(layout.obstacles)
        return result


def chart_content(children: Sequence[ChartContent]) -> ChartContent:
    if len(children) == 1 and isinstance(children[0], ChartContent):
        return children[0]
    return CompositeChartContent(*children)
