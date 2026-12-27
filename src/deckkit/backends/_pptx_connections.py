"""Bind straight connectors only where native editing preserves the route."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from ..compiler import CompiledSlide
from ..drawables import (
    Drawable,
    DrawableConnector,
    DrawableEllipse,
    DrawableGroup,
    DrawableImage,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from ..geometry import Bounds, Point, RelativePoint
from ..identity import ViewIdentity
from ._pptx_drawing import walk_shapes
from ._pptx_order import ExportItem, GroupAddress
from ._pptx_timing import ShapeTargets


def _sites(shape: Any) -> Iterator[tuple[int, float, float]]:
    """Cardinal DrawingML sites in the shape's parent coordinate system."""
    presets = shape.element.xpath("./p:spPr/a:prstGeom/@prst")
    if presets not in (["rect"], ["roundRect"], ["ellipse"]) or shape.rotation:
        return
    x, y, w, h = shape.left, shape.top, shape.width, shape.height
    if not w or not h:
        return
    # An oval has four additional diagonal sites interleaved with these.
    stride = 2 if presets == ["ellipse"] else 1
    yield 0, x + w / 2, y
    yield stride, x, y + h / 2
    yield 2 * stride, x + w / 2, y + h
    yield 3 * stride, x + w, y + h / 2


def _stable_ids(
    states: Sequence[dict[str, ExportItem]], targets: ShapeTargets
) -> dict[str, int]:
    """An Office connection cannot be changed or detached by a build."""
    ids: dict[str, list[int]] = defaultdict(list)
    for (key, _), target in targets.items():
        ids[key].extend(target.ids)
    stable = {key: values[0] for key, values in ids.items() if len(values) == 1}
    first: dict[str, ExportItem] = {}
    for state in states:
        for key, item in state.items():
            if key in stable:
                previous = first.setdefault(key, item)
                if (
                    previous.node.bounds != item.node.bounds
                    or previous.parent != item.parent
                ):
                    del stable[key]
    return stable


def _members(
    root: Drawable, owners: set[ViewIdentity]
) -> dict[ViewIdentity, list[tuple[str, Bounds]]]:
    """Index actual descendants, including children with separately scoped keys."""
    result: dict[ViewIdentity, list[tuple[str, Bounds]]] = defaultdict(list)

    def visit(node: Drawable, path: tuple[ViewIdentity, ...]) -> None:
        owner = node.metadata.owner
        if owner is not None and owner in owners and owner not in path:
            path = (*path, owner)
        if isinstance(node, DrawableGroup):
            for child in node.children:
                visit(child, path)
        # Generated decoration (such as a raster shadow) has no source
        # owner and must neither receive nor veto an attachment.
        elif owner is not None and isinstance(
            node,
            (
                DrawableRectangle,
                DrawableEllipse,
                DrawableImage,
                DrawableText,
                DrawableRichText,
            ),
        ):
            for parent in path:
                result[parent].append((node.identity, node.content_bounds))

    visit(root, ())
    return result


@dataclass(frozen=True)
class _Request:
    edge: int
    start: bool
    owner: ViewIdentity
    point: Point
    parent: GroupAddress

    def resolve(
        self,
        members: list[tuple[str, Bounds]],
        state: dict[str, ExportItem],
        ids: dict[str, int],
        native: dict[int, Any],
    ) -> tuple[int, int] | None:
        # First require one candidate in the scene, *then* check whether it
        # survived as a single native shape. A replacement can hide a sibling.
        def same_position(point: Point) -> bool:
            return (
                max(
                    abs((point.x - self.point.x).points),
                    abs((point.y - self.point.y).points),
                )
                < 1e-8
            )

        matches = [
            key
            for key, box in members
            if any(
                same_position(box.point_at(side))
                for side in (
                    RelativePoint.top,
                    RelativePoint.left,
                    RelativePoint.bottom,
                    RelativePoint.right,
                )
            )
        ]
        if len(matches) != 1:
            return None
        key = matches[0]
        if key not in ids or state[key].parent != self.parent:
            return None
        connector = native[self.edge]
        x, y = (
            (connector.begin_x, connector.begin_y)
            if self.start
            else (connector.end_x, connector.end_y)
        )
        # The three independently rounded transforms can differ by two
        # English Metric Units, less than 0.0002 pt.
        sites = [
            index
            for index, sx, sy in _sites(native[ids[key]])
            if abs(x - sx) <= 2 and abs(y - sy) <= 2
        ]
        return (ids[key], sites[0]) if len(sites) == 1 else None


def bind_connections(
    shapes: Any,
    slide: CompiledSlide,
    states: Sequence[dict[str, ExportItem]],
    targets: ShapeTargets,
) -> None:
    """Resolve forward references after stacking, groups and builds are final."""
    from pptx.shapes.connector import Connector

    if not any(
        isinstance(item.node, DrawableConnector)
        for state in states
        for item in state.values()
    ):
        return
    ids = _stable_ids(states, targets)
    native = {s.shape_id: s for s in walk_shapes(shapes)}
    proposals: dict[tuple[int, bool], set[tuple[int, int] | None]] = defaultdict(set)
    for snapshot, state in zip(slide.states, states):
        requests = []
        for key, item in state.items():
            if key not in ids or not isinstance(native[ids[key]], Connector):
                continue
            edge = ids[key]
            line = item.node
            if (
                not isinstance(line, DrawableConnector)
                or line.targets is None
                or line.geometry.interrupted
                or len(line.geometry.route.points) != 2
            ):
                proposals[edge, True].add(None)
                proposals[edge, False].add(None)
                continue
            for start, target, boundary in (
                (True, line.targets.start, line.targets.start_boundary),
                (False, line.targets.end, line.targets.end_boundary),
            ):
                # Named geometry can be just one element of a canvas. Its
                # owner is not an interchangeable attachment.
                if not boundary or not isinstance(target, ViewIdentity):
                    proposals[edge, start].add(None)
                else:
                    requests.append(
                        _Request(
                            edge,
                            start,
                            target,
                            line.start if start else line.end,
                            item.parent,
                        )
                    )
        if not requests:
            continue
        members = _members(snapshot.drawable, {r.owner for r in requests})
        for request in requests:
            proposals[request.edge, request.start].add(
                request.resolve(members.get(request.owner, []), state, ids, native)
            )
    for (edge, start), choices in proposals.items():
        if len(choices) != 1 or (site_id := choices.pop()) is None:
            continue
        # begin_connect/end_connect also rewrite coordinates using rectangular
        # geometry. Add only the reference, retaining the measured endpoints.
        props = native[edge].element.nvCxnSpPr.cNvCxnSpPr
        ref = props.get_or_add_stCxn() if start else props.get_or_add_endCxn()
        ref.id, ref.idx = site_id
