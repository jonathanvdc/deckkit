"""Measure and place data labels across all marks in one chart."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Generic, Literal, TypeVar, Union

from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasText,
    Ellipse,
    Line,
    LineTo,
    MoveTo,
    Path,
    Rect,
    Stroke,
)
from ..canvas.clipping import clip_segment
from ..drawables import Bounds
from ..geometry import Point
from ..theme import ColorStyle
from ..units import Length, pt

_GAP = pt(2)
_EPSILON = pt(1e-7)


Datum = TypeVar("Datum")


@dataclass(frozen=True)
class DataLabel(Generic[Datum]):
    """Use a mark's default text and color unless overridden."""

    text: Callable[[Datum], str | None] | None = None
    position: Literal["inside", "outside", "end"] | None = None
    color: ColorStyle | Callable[[Datum], ColorStyle] | Literal["series"] | None = None

    def __post_init__(self) -> None:
        if self.text is not None and not callable(self.text):
            raise TypeError("DataLabel text must be callable")
        if self.position not in (None, "inside", "outside", "end"):
            raise ValueError("Invalid label position")

    def paint(self, row: Datum, series: ColorStyle, default: ColorStyle) -> ColorStyle:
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
    """A preferred text anchor and the bounds of its owning mark."""

    text: CanvasText
    mark: Bounds
    kind: Literal["point", "outside", "inside"] = "point"
    visible: bool = True


@dataclass(frozen=True)
class _Label:
    text: CanvasText
    mark: Bounds
    preferred: Bounds
    kind: Literal["point", "outside", "inside"]
    visible: bool


def _contains(outer: Bounds, box: Bounds) -> bool:
    return (
        box.x >= outer.x - _EPSILON
        and box.y >= outer.y - _EPSILON
        and box.x + box.width <= outer.x + outer.width + _EPSILON
        and box.y + box.height <= outer.y + outer.height + _EPSILON
    )


def _overlap(a: Bounds, b: Bounds) -> bool:
    gap = _GAP - _EPSILON
    return (
        a.x < b.x + b.width + gap
        and b.x < a.x + a.width + gap
        and a.y < b.y + b.height + gap
        and b.y < a.y + a.height + gap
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
        indices.sort(key=lambda i: labels[i].text.position.y)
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


def _segments(element: CanvasElement) -> Iterable[tuple[Point, Point, Length]]:
    if isinstance(element, Line):
        yield element.start, element.end, element.stroke.width / 2
    elif isinstance(element, Path) and element.stroke is not None:
        # LineMark emits a polyline. Test each segment independently so that
        # the empty space inside a diagonal path's bounds remains available.
        previous = None
        for command in element.commands:
            if isinstance(command, LineTo) and previous is not None:
                yield previous, command.point, element.stroke.width / 2
            previous = command.point if isinstance(command, (MoveTo, LineTo)) else None


def _crosses(box: Bounds, start: Point, end: Point, radius: Length) -> bool:
    pad = radius + _GAP - _EPSILON
    expanded = Bounds(
        box.x - pad, box.y - pad, box.width + pad * 2, box.height + pad * 2
    )
    return clip_segment(start, end, expanded) is not None


def _leader(label: _Label, box: Bounds) -> Line | None:
    if (
        label.kind != "point"
        or box.x != label.preferred.x
        or abs((box.y - label.preferred.y).points) <= 1
    ):
        return None
    text = label.text
    return Line(
        Point(label.mark.x + label.mark.width, text.position.y),
        Point(box.x - _GAP, box.y + box.height / 2),
        Stroke(text.color, pt(1)),
        key=f"leader:{text.key}" if text.key else None,
    )


def place_labels(
    canvas: CanvasContext,
    plot: Bounds,
    data: Bounds,
    requests: Iterable[LabelRequest],
    obstacles: Iterable[CanvasElement | Bounds],
    *,
    automatic: bool,
) -> Iterable[CanvasElement]:
    if not automatic:
        yield from (r.text for r in requests if r.visible)
        return
    labels = [
        _Label(r.text, r.mark, r.text.measured_anchor_bounds(canvas), r.kind, r.visible)
        for r in requests
    ]
    if not labels:
        return
    occupied: list[Bounds] = []
    segments: list[tuple[Point, Point, Length]] = []
    for element in obstacles:
        if isinstance(element, Bounds):
            occupied.append(element)
        elif isinstance(element, (Rect, Ellipse)):
            occupied.append(element.bounds)
        elif isinstance(element, CanvasText):
            occupied.append(element.measured_anchor_bounds(canvas))
        else:
            for start, end, radius in _segments(element):
                clipped = clip_segment(start, end, data)
                if clipped:
                    segments.append((*clipped, radius))

    reserved_labels: list[Bounds] = []
    tops = _stack(labels, plot)
    for i, label in enumerate(labels):
        preferred = label.preferred
        inside = label.kind == "inside"
        for box in _candidates(label, tops.get(i, preferred.y), plot):
            if not _contains(plot, box) or (inside and not _contains(label.mark, box)):
                continue
            if any(
                _overlap(box, other)
                for other in occupied
                if not (inside and other is label.mark)
            ):
                continue
            if any(_crosses(box, *segment) for segment in segments):
                continue
            leader = _leader(label, box)
            if leader is not None:
                if any(
                    _crosses(other, leader.start, leader.end, leader.stroke.width / 2)
                    for other in reserved_labels
                ):
                    continue
                segments.extend(_segments(leader))
            occupied.append(box)
            reserved_labels.append(box)
            if label.visible:
                if leader is not None:
                    yield leader
                text = label.text
                yield replace(
                    text,
                    position=Point(
                        text.position.x + (box.x - preferred.x),
                        text.position.y + (box.y - preferred.y),
                    ),
                )
            break
