"""Detached, immutable geometry for the placements of one compiled state."""

from __future__ import annotations

from collections.abc import Hashable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, cast

from .._matching import TreeIndex
from ..expanded_views import ExpandedLayout
from ..geometry import Bounds, Transform
from ..identity import KeyScope, RootSegment, ViewIdentity
from ..layout import (
    ChildRole,
    Layout,
    LayoutViolation,
    Measurement,
    Overflow,
    Placement,
    ProposedSize,
    ResolvedGeometry,
)
from ..units import Length
from .queries import LayoutQuery

if TYPE_CHECKING:
    from ..layout import _Child
    from ..views import View


@dataclass(frozen=True)
class LayoutNode(ResolvedGeometry, LayoutQuery):
    """One placement. Geometry and exports are local, derived bounds are on the slide."""

    identity: ViewIdentity
    key: str | None
    scope: KeyScope
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize | None
    local_transform: Transform
    selection: tuple[Hashable, ...]
    fitted_font_size: Length | None
    violations: tuple[LayoutViolation, ...]
    overflow: Overflow
    local_overflow: Overflow
    contributes_to_fit: bool
    children: tuple[LayoutNode, ...]

    @property
    def parent_bounds(self) -> Bounds:
        return self.local_transform.bounds(self.geometry.bounds)

    def walk(self) -> Iterator[LayoutNode]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(frozen=True)
class LayoutSnapshot(LayoutQuery):
    canvas: Bounds
    root: LayoutNode

    def walk(self) -> Iterator[LayoutNode]:
        return self.root.walk()

    @cached_property
    def _index(self) -> TreeIndex[ViewIdentity, LayoutNode]:
        return TreeIndex(self.root, lambda n: n.identity, lambda n: n.children)

    def lookup(self, identity: ViewIdentity) -> LayoutNode:
        try:
            return self._index.nodes[identity]
        except KeyError:
            raise LookupError(f"No placement for {identity}") from None

    def parent(self, node: LayoutNode) -> LayoutNode | None:
        """The actual enclosing placement, including when a key bypasses a wrapper."""
        self.require_member(node)
        identity = self._index.parents[node.identity]
        return self.lookup(identity) if identity is not None else None

    def require_member(self, node: LayoutNode) -> None:
        if self._index.nodes.get(node.identity) is not node:
            raise ValueError("Layout node must belong to the selected scene")


def capture(child: _Child, measurement: Measurement, canvas: Bounds) -> LayoutSnapshot:
    """Only visit placed children. Never store plans, handles or policy payloads."""

    def visit(
        placement: Placement,
        parent: ResolvedGeometry | None = None,
    ) -> LayoutNode:
        item = cast("_Child", placement.child)
        measured = placement.measurement
        resolved = placement.resolve(parent)
        meta = item.node.metadata
        segment = item.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        return LayoutNode(
            identity=item.view_identity,
            key=meta.key,
            scope=meta.key_scope,
            view_type=segment.view_type,
            layout_type=type(item.node.layout),
            role=item.role,
            proposal=measured.proposal,
            local_transform=placement.transform,
            selection=(
                item.node.selected_keys if isinstance(item.node, ExpandedLayout) else ()
            )
            + measured.plan.selection.alternatives,
            fitted_font_size=measured.plan.fitted_font_size,
            geometry=measured.geometry,
            violations=measured.plan.violations,
            overflow=measured.plan.overflow,
            local_overflow=measured.plan.local_overflow,
            transform=resolved.transform,
            anchors_available=resolved.anchors_available,
            obstacle=resolved.obstacle,
            exports=measured.plan.exports,
            hidden=resolved.hidden,
            contributes_to_fit=placement.contributes_to_fit,
            children=tuple(visit(p, resolved) for p in measured.plan.placements),
        )

    return LayoutSnapshot(canvas, visit(Placement(child, measurement)))
