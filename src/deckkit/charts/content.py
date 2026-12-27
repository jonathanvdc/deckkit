from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from ..canvas import CanvasElement, CanvasItem, Line, Path
from ..drawables import Bounds
from ..drawables.chart import PlotData
from ..geometry import PathGeometry
from ..layout import LocalAnchor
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
class MarkPlan:
    """Insets and the layout that uses them once the scale ranges are final."""

    layout: Callable[[ChartContext], MarkLayout]

    geometry: ChartOverflow = ChartOverflow()
    labels: ChartOverflow = ChartOverflow()
    plot_data: Callable[[ChartContext], PlotData | str] | None = None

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


@dataclass(init=False)
class MarkLayout:
    """One layout pass. Hidden symbols can reserve space without being drawn."""

    elements: list[CanvasElement | CanvasItem]
    labels: list[LabelRequest]
    obstacles: list[Bounds | CanvasElement | CanvasItem]
    background: list[CanvasElement]
    anchors: dict[str, LocalAnchor]

    def __init__(
        self,
        elements: Iterable[CanvasElement | CanvasItem] = (),
        labels: Iterable[LabelRequest] = (),
        obstacles: Iterable[Bounds | CanvasElement | CanvasItem] = (),
        *,
        background: Iterable[CanvasElement] = (),
        anchors: Mapping[str, Bounds | PathGeometry | LocalAnchor | None] | None = None,
    ) -> None:
        self.elements = list(elements)
        self.labels = list(labels)
        self.obstacles = list(obstacles)
        self.background = list(background)
        self.anchors = {}
        for name, shape in (anchors or {}).items():
            self.anchor(name, shape)

    @classmethod
    def unavailable(cls, key: str | None) -> MarkLayout:
        """Retain a named attachment when a mark is completely clipped."""
        return cls(anchors={key: None} if key is not None else {})

    def anchor(
        self, name: str, shape: Bounds | PathGeometry | LocalAnchor | None
    ) -> None:
        """Export a guide, or declare an attachment unavailable after clipping."""
        if name in self.anchors:
            raise ValueError(f"Duplicate chart anchor {name!r}")
        self.anchors[name] = (
            shape
            if isinstance(shape, LocalAnchor)
            else LocalAnchor(shape, obstacle=False)
        )

    def extend(self, other: MarkLayout) -> None:
        """Merge one child's paint layers, label requests and geometry."""
        for name, shape in other.anchors.items():
            self.anchor(name, shape)
        self.background.extend(other.background)
        self.elements.extend(other.elements)
        self.labels.extend(other.labels)
        self.obstacles.extend(other.obstacles)

    def declare(self, names: Iterable[str]) -> None:
        """Finish a mark by declaring every conditional part of a keyed symbol.

        A part without a corresponding element or label request is unavailable.
        Keep these names local to the mark so a sibling cannot borrow its key.
        """
        active = {
            entry.element.key if isinstance(entry, CanvasItem) else entry.key
            for entry in self.elements
        }
        active.update(self.anchors)
        active.update(entry.key for entry in self.background)
        for request in self.labels:
            active.update(request.keys)
        for name in names:
            if name not in active:
                self.anchor(name, None)

    def add(self, element: CanvasElement, *, visible: bool = True) -> None:
        self.elements.append(element if visible else CanvasItem(element, visible=False))

    def items(self, context: ChartContext) -> Iterable[CanvasItem]:
        # Paths stop at the data domain. Symbols on its boundary may use
        # the extra plot space reserved for their radii.
        data = context.data_bounds
        for entry in self.elements:
            item = entry if isinstance(entry, CanvasItem) else CanvasItem(entry)
            clip = (
                data if isinstance(item.element, (Line, Path)) else context.plot_bounds
            )
            yield item.clipped(clip)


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

    @abstractmethod
    def plan(self, context: ChartContext) -> MarkPlan:
        """Select domain-dependent data and report margins for its final layout."""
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

    def plan(self, context: ChartContext) -> MarkPlan:
        plans = tuple(child.plan(context) for child in self.children)
        if len(plans) == 1:
            return plans[0]

        def layout(final: ChartContext) -> MarkLayout:
            result = MarkLayout()
            for plan in plans:
                result.extend(plan.layout(final))
            return result

        return MarkPlan(
            layout,
            ChartOverflow.maximum(p.geometry for p in plans),
            ChartOverflow.maximum(p.labels for p in plans),
        )


def chart_content(children: Sequence[ChartContent]) -> ChartContent:
    if len(children) == 1 and isinstance(children[0], ChartContent):
        return children[0]
    return CompositeChartContent(*children)
