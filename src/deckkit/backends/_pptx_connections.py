"""Bind straight connectors only where native editing preserves the route."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Sequence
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
from ..identity import ViewIdentity
from ._pptx_drawing import walk_shapes
from ._pptx_order import ExportItem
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
) -> dict[ViewIdentity, list[str]]:
    """Index actual descendants, including children with separately scoped keys."""
    result: dict[ViewIdentity, list[str]] = defaultdict(list)

    def visit(node: Drawable, path: tuple[ViewIdentity, ...]) -> None:
        owner = node.metadata.owner
        if owner is not None and owner in owners and owner not in path:
            path = (*path, owner)
        if isinstance(node, DrawableGroup):
            for child in node.children:
                visit(child, path)
        elif isinstance(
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
                result[parent].append(node.identity)

    visit(root, ())
    return result


def bind_connections(
    shapes: Any,
    slide: CompiledSlide,
    states: Sequence[dict[str, ExportItem]],
    targets: ShapeTargets,
) -> None:
    """Resolve forward references after stacking, groups and builds are final."""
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
            line = item.node
            if (
                not isinstance(line, DrawableConnector)
                or key not in ids
                or line.targets is None
                or line.geometry.interrupted
                or len(line.points) != 2
            ):
                continue
            for start, target, boundary in (
                (True, line.targets.start, line.targets.start_boundary),
                (False, line.targets.end, line.targets.end_boundary),
            ):
                # Named geometry can be just one element of a canvas. Its
                # owner is not an interchangeable attachment.
                if not boundary or not isinstance(target, ViewIdentity):
                    proposals[ids[key], start].add(None)
                else:
                    requests.append((ids[key], start, target, item.parent))
        if not requests:
            continue
        members = _members(snapshot.drawable, {r[2] for r in requests})
        for edge, start, owner, parent in requests:
            connector = native[edge]
            x, y = (
                (connector.begin_x, connector.begin_y)
                if start
                else (connector.end_x, connector.end_y)
            )
            # The three independently rounded transforms can differ by two
            # English Metric Units, less than 0.0002 pt. Never snap a gap.
            matches = {
                (ids[key], site)
                for key in members.get(owner, ())
                if key in ids and state[key].parent == parent
                for site, sx, sy in _sites(native[ids[key]])
                if abs(x - sx) <= 2 and abs(y - sy) <= 2
            }
            proposals[edge, start].add(matches.pop() if len(matches) == 1 else None)
    for (edge, start), choices in proposals.items():
        if len(choices) != 1 or (site_id := choices.pop()) is None:
            continue
        # begin_connect/end_connect also rewrite coordinates using rectangular
        # geometry. Add only the reference, retaining the measured endpoints.
        props = native[edge].element.nvCxnSpPr.cNvCxnSpPr
        ref = props.get_or_add_stCxn() if start else props.get_or_add_endCxn()
        ref.id, ref.idx = site_id
