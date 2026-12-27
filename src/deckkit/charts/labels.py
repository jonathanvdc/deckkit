"""Measure and place data labels across all marks in one chart."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Generic, Literal, TypeVar, Union

from .._label_placement import Obstacles, SegmentObstacle
from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasItem,
    CanvasText,
    Line,
    Stroke,
)
from ..drawables import Bounds
from ..geometry import OrientedBounds, Point
from ..theme import ColorStyle
from ..units import Length, pt
from .keys import leader_key

_GAP = pt(2)
_EPSILON = pt(1e-7)


Datum = TypeVar("Datum")
Datum_contra = TypeVar("Datum_contra", contravariant=True)


@dataclass(frozen=True)
class DataLabel(Generic[Datum_contra]):
    """Use a mark's default text and color unless overridden."""

    text: Callable[[Datum_contra], str | None] | None = None
    position: Literal["inside", "outside", "end"] | None = None
    color: (
        ColorStyle | Callable[[Datum_contra], ColorStyle] | Literal["series"] | None
    ) = None

    prefix: str = ""
    suffix: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.prefix, str) or not isinstance(self.suffix, str):
            raise TypeError("DataLabel prefix and suffix must be strings")
        if self.text is not None and not callable(self.text):
            raise TypeError("DataLabel text must be callable")
        if self.position not in (None, "inside", "outside", "end"):
            raise ValueError("Invalid label position")

    def resolve_text(self, row: Datum_contra, default: Callable[[], str]) -> str | None:
        """Evaluate only the selected formatter, adding units to visible text."""
        text = self.text(row) if self.text is not None else default()
        if text is None:
            return None
        if not isinstance(text, str):
            raise TypeError("DataLabel text callback must return a string or None")
        return self.prefix + text + self.suffix

    def paint(
        self, row: Datum_contra, series: ColorStyle, default: ColorStyle
    ) -> ColorStyle:
        if self.color is None:
            return default
        if self.color == "series":
            return series
        return self.color(row) if callable(self.color) else self.color


LabelSpec = Union[bool, Callable[[Datum], Union[str, None]], DataLabel[Datum]]


def resolve_label(
    spec: LabelSpec[Datum] | None, *, bar: bool = False
) -> DataLabel[Datum] | None:
    if spec is None or spec is False:
        return None
    if spec is True:
        return DataLabel()
    if isinstance(spec, DataLabel):
        if spec.position is not None and spec.position not in (
            ("inside", "outside") if bar else ("end",)
        ):
            raise ValueError("Unsupported label position for this mark")
        return spec
    if callable(spec):
        return DataLabel(text=spec)
    raise TypeError("Expected a boolean, callable or DataLabel for label")


@dataclass(frozen=True)
class LabelRequest:
    """Preferred text on a retained mark, or at independent guide bounds."""

    text: CanvasText
    mark: CanvasElement | Bounds
    kind: Literal["point", "outside", "inside"] = "point"
    visible: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.text, CanvasText):
            raise TypeError("LabelRequest.text must be CanvasText")
        if not isinstance(self.mark, (CanvasElement, Bounds)):
            raise TypeError("LabelRequest.mark must be a CanvasElement or Bounds")
        if self.kind not in ("inside", "outside", "point"):
            raise ValueError("Unknown LabelRequest kind")
        if not isinstance(self.visible, bool):
            raise TypeError("LabelRequest.visible must be a boolean")

    @property
    def keys(self) -> tuple[str, ...]:
        """All named parts, whether placed, omitted or waiting for a reveal."""
        key = self.text.key
        if key is None:
            return ()
        return (key, leader_key(key)) if self.kind == "point" else (key,)


@dataclass(frozen=True)
class _Label:
    text: CanvasText
    owner: OrientedBounds
    preferred: Bounds
    kind: Literal["point", "outside", "inside"]
    visible: bool
    keys: tuple[str, ...]
    target: CanvasElement | Bounds

    def at(self, box: Bounds, plot: Bounds) -> CanvasItem:
        text = self.text
        if box != self.preferred:
            text = replace(
                text,
                position=Point(
                    text.position.x + (box.x - self.preferred.x),
                    text.position.y + (box.y - self.preferred.y),
                ),
            )
        return CanvasItem(text, plot, visible=self.visible)

    def fixed(self, plot: Bounds) -> CanvasItem:
        box = self.preferred
        # A final inset can change a line's last visible observation and
        # hence its label width. Keep every point label that can fit in view.
        if (
            self.kind == "point"
            and not _contains(plot, box)
            and box.width <= plot.width
            and box.height <= plot.height
        ):
            # Flipping straight to the left can cover the line ending
            # at the point. Try the off-axis alternatives first.
            candidates = sorted(
                _candidates(self, box.y, plot), key=lambda c: c.y == box.y
            )
            for candidate in candidates:
                if _contains(plot, candidate):
                    return self.at(candidate, plot)
            box = replace(
                box,
                x=max(plot.x, min(box.x, plot.x + plot.width - box.width)),
                y=max(plot.y, min(box.y, plot.y + plot.height - box.height)),
            )
        return self.at(box, plot)

    @cached_property
    def tip(self) -> Point:
        """Rightmost boundary at the preferred height, or the nearest visible row."""
        y = self.text.position.y
        box = self.mark
        fallback = Point(box.x + box.width, max(box.y, min(box.y + box.height, y)))
        if isinstance(self.target, Bounds):
            return fallback

        def candidates() -> Iterable[Point]:
            assert isinstance(self.target, CanvasElement)
            for a, b in self.target.boundary_segments(box):
                if a.y == b.y:
                    yield max((a, b), key=lambda point: point.x)
                else:
                    t = (y - a.y) / (b.y - a.y)
                    yield (
                        a
                        if t <= 0
                        else b
                        if t >= 1
                        else Point(a.x.interpolate(b.x, t), y)
                    )

        return min(
            candidates(),
            key=lambda p: (abs((p.y - y).points), -p.x.points),
            default=fallback,
        )

    @property
    def mark(self) -> Bounds:
        return self.owner.box


def _contains(outer: Bounds, box: Bounds) -> bool:
    return (
        box.x >= outer.x - _EPSILON
        and box.y >= outer.y - _EPSILON
        and box.x + box.width <= outer.x + outer.width + _EPSILON
        and box.y + box.height <= outer.y + outer.height + _EPSILON
    )


def _stack(labels: list[_Label], plot: Bounds) -> dict[int, Length]:
    """Spread aligned point labels vertically without changing their order."""
    columns: dict[Length, list[int]] = {}
    for i, label in enumerate(labels):
        if label.kind == "point":
            columns.setdefault(label.preferred.x, []).append(i)

    tops: dict[int, Length] = {}
    for indices in columns.values():
        if len(indices) < 2:
            continue
        indices.sort(key=lambda i: labels[i].tip.y)
        # Subtract the cumulative heights to turn non-overlap into a simple
        # ordering constraint. Pool adjacent violations to minimize movement.
        offsets: list[Length] = []
        blocks: list[tuple[Length, int]] = []
        height = pt(0)
        for i in indices:
            box = labels[i].preferred
            offsets.append(height)
            total, count = box.y - height, 1
            while blocks and blocks[-1][0] / blocks[-1][1] > total / count:
                previous, size = blocks.pop()
                total += previous
                count += size
            blocks.append((total, count))
            height += box.height + _GAP
        last = plot.y + plot.height - height + _GAP
        if last < plot.y:
            continue
        start = 0
        for total, count in blocks:
            y = max(plot.y, min(last, total / count))
            for j in range(start, start + count):
                tops[indices[j]] = y + offsets[j]
            start += count
    return tops


def _candidates(label: _Label, top: Length, plot: Bounds) -> Iterable[Bounds]:
    box, mark = label.preferred, label.mark
    if label.kind == "point":
        yield replace(box, y=top)
        gap = box.x - mark.x - mark.width
        left = mark.x - gap - box.width
        yield replace(box, x=left)
        center = mark.x + (mark.width - box.width) / 2
        above, below = mark.y - pt(4) - box.height, mark.y + mark.height + pt(4)
        for x in (center, box.x, left):
            yield replace(box, x=x, y=above)
            yield replace(box, x=x, y=below)
        return

    # Stagger values along the bar direction, keeping each label over its
    # own bar. Inside labels may move toward the baseline but never beyond it.
    vertical = label.text.horizontal_alignment == "center"
    if vertical:
        x = max(plot.x, min(box.x, plot.x + plot.width - box.width))
        step = box.height + _GAP
        if label.text.vertical_alignment == "bottom":
            step = -step
        for i in range(3):
            yield replace(box, x=x, y=box.y + step * i)
    else:
        y = max(plot.y, min(box.y, plot.y + plot.height - box.height))
        step = box.width + _GAP
        if label.text.horizontal_alignment == "right":
            step = -step
        for i in range(3):
            yield replace(box, x=box.x + step * i, y=y)


def _leader(label: _Label, box: Bounds) -> Line | None:
    if (
        label.kind != "point"
        or box.x != label.preferred.x
        or abs((box.y - label.preferred.y).points) <= 1
    ):
        return None
    text = label.text
    return Line(
        label.tip,
        Point(box.x - _GAP, box.y + box.height / 2),
        Stroke(text.color, pt(1)),
        key=leader_key(text.key) if text.key else None,
    )


@dataclass
class LabelLayer:
    """Retain placed text and leader geometry, even before a reveal."""

    items: list[CanvasItem] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)

    @property
    def visible_count(self) -> int:
        return sum(
            item.visible and isinstance(item.element, CanvasText) for item in self.items
        )


@dataclass(frozen=True)
class _Owner:
    region: OrientedBounds | None
    visible: bool


@dataclass
class _LabelField:
    """Index the exact mark instances retained by the layout after clipping."""

    owners: dict[int, _Owner] = field(default_factory=dict)
    boxes: list[OrientedBounds] = field(default_factory=list)
    segments: list[SegmentObstacle] = field(default_factory=list)

    def add(
        self,
        canvas: CanvasContext,
        item: CanvasItem,
        *,
        reserve: bool,
        retain: bool = False,
    ) -> None:
        element = item.element
        reserve = reserve and item.obstacle
        area = element.has_interior
        if retain or (reserve and area):
            shape = item.anchor_geometry(canvas)
            if shape is not None and not isinstance(shape, Bounds):
                shape = shape.bounds
            region = OrientedBounds(shape) if shape is not None else None
            if retain:
                if id(element) in self.owners:
                    raise ValueError("LabelRequest refers to a repeated element")
                self.owners[id(element)] = _Owner(region, item.visible)
            if reserve and area and region is not None:
                self.boxes.append(region)
        if reserve:
            self.segments.extend(
                SegmentObstacle(a, b, width / 2)
                for a, b, width in item.stroke_segments()
            )

    def owner(self, mark: CanvasElement | Bounds) -> _Owner:
        if isinstance(mark, Bounds):
            return _Owner(OrientedBounds(mark), True)
        try:
            return self.owners[id(mark)]
        except KeyError:
            raise ValueError(
                "LabelRequest refers to an element missing from the mark layout"
            ) from None


def place_labels(
    canvas: CanvasContext,
    plot: Bounds,
    requests: Iterable[LabelRequest],
    marks: Iterable[CanvasItem],
    obstacles: Iterable[CanvasItem | CanvasElement | Bounds],
    *,
    automatic: bool,
) -> LabelLayer:
    layer = LabelLayer()
    pending = tuple(requests)
    if not pending:
        return layer
    layout = _LabelField()
    requested = {id(r.mark) for r in pending if isinstance(r.mark, CanvasElement)}
    for item in marks:
        layout.add(
            canvas, item, retain=id(item.element) in requested, reserve=automatic
        )
    if automatic:
        for entry in obstacles:
            if isinstance(entry, Bounds):
                layout.boxes.append(OrientedBounds(entry))
            else:
                item = entry if isinstance(entry, CanvasItem) else CanvasItem(entry)
                layout.add(canvas, item, reserve=True)
    labels = []
    for request in pending:
        owner = layout.owner(request.mark)
        if owner.region is None:
            layer.omitted.extend(request.keys)
            continue
        visible = owner.visible and request.visible
        label = _Label(
            request.text,
            owner.region,
            request.text.measured_anchor_bounds(canvas),
            request.kind,
            visible,
            request.keys,
            request.mark,
        )
        if automatic:
            labels.append(label)
        else:
            layer.items.append(label.fixed(plot))
            layer.omitted.extend(request.keys[1:])
    if labels:
        _place_automatically(labels, plot, layout, layer)
    return layer


def _place_automatically(
    labels: list[_Label], plot: Bounds, layout: _LabelField, layer: LabelLayer
) -> None:
    occupied, segments = layout.boxes, layout.segments
    reserved_labels: list[Bounds] = []
    tops = _stack(labels, plot)
    for i, label in enumerate(labels):
        preferred = label.preferred
        inside = label.kind == "inside"
        owner = label.owner if inside else None
        collisions = Obstacles(tuple(occupied), tuple(segments))
        for box in _candidates(label, tops.get(i, preferred.y), plot):
            if not _contains(plot, box) or (inside and not _contains(label.mark, box)):
                continue
            region = OrientedBounds(box.expanded(_GAP))
            if not collisions.clear(region, ignore=owner):
                continue
            leader = _leader(label, box)
            if leader is not None:
                line = SegmentObstacle(
                    leader.start, leader.end, leader.stroke.width / 2 + _GAP
                )
                if any(
                    line.crosses(OrientedBounds(other)) for other in reserved_labels
                ):
                    continue
                segments.append(
                    SegmentObstacle(leader.start, leader.end, leader.stroke.width / 2)
                )
            occupied.append(OrientedBounds(box))
            reserved_labels.append(box)
            if leader is not None:
                layer.items.append(CanvasItem(leader, plot, visible=label.visible))
            else:
                layer.omitted.extend(label.keys[1:])
            layer.items.append(label.at(box, plot))
            break
        else:
            layer.omitted.extend(label.keys)
