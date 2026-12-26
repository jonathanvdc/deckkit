"""Detached, immutable geometry for the placements of one compiled state."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

from ..geometry import Bounds, PathGeometry, Point, Transform
from ..identity import KeyScope, RootSegment, ViewIdentity
from ..layout import (
    ChildRole,
    Layout,
    LayoutExports,
    LayoutGeometry,
    LayoutViolation,
    Measurement,
    Overflow,
    ProposedSize,
    VerticalAlignment,
)
from ..units import pt
from .queries import LayoutQuery

if TYPE_CHECKING:
    from ..layout import _Child
    from ..views import View


@dataclass(frozen=True)
class LayoutNode(LayoutQuery):
    """One placement. Geometry and exports are local, derived bounds are on the slide."""

    identity: ViewIdentity
    key: str | None
    scope: KeyScope
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize | None
    violations: tuple[LayoutViolation, ...]
    overflow: Overflow
    local_overflow: Overflow
    geometry: LayoutGeometry
    transform: Transform
    exports: LayoutExports
    hidden: bool
    contributes_to_fit: bool
    children: tuple[LayoutNode, ...]

    def walk(self) -> Iterator[LayoutNode]:
        yield self
        for child in self.children:
            yield from child.walk()

    @property
    def bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.bounds)

    @property
    def fitting_bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.fitting_bounds)

    @property
    def visible(self) -> bool:
        return not self.hidden

    @property
    def anchor_bounds(self) -> Bounds | None:
        if not self.exports.anchor_available:
            return None
        node = self.exports.node
        return self.transform.bounds(node.enclosure) if node else self.bounds

    @property
    def anchors(self) -> Mapping[str, Bounds | PathGeometry]:
        return MappingProxyType(
            {
                name: self.transform.path(anchor)
                if isinstance(anchor, PathGeometry)
                else self.transform.bounds(anchor)
                for name, anchor in self.exports.anchors.items()
            }
        )

    @property
    def path(self) -> PathGeometry | None:
        return self.transform.path(self.exports.path) if self.exports.path else None

    @property
    def guides(self) -> Mapping[VerticalAlignment, tuple[Point, Point]]:
        """Represent guides by line segments so rotations remain unambiguous."""
        return MappingProxyType(
            {
                guide: (
                    self.transform.point(Point(pt(0), y)),
                    self.transform.point(Point(self.geometry.bounds.width, y)),
                )
                for guide, y in self.exports.vertical_guides.items()
            }
        )


@dataclass(frozen=True)
class LayoutSnapshot(LayoutQuery):
    canvas: Bounds
    root: LayoutNode

    def walk(self) -> Iterator[LayoutNode]:
        return self.root.walk()


def capture(child: _Child, measurement: Measurement, canvas: Bounds) -> LayoutSnapshot:
    """Only visit placed children. Never store plans, handles or policy payloads."""

    def visit(
        item: _Child,
        measured: Measurement,
        transform: Transform,
        hidden: bool,
        contributes: bool,
    ) -> LayoutNode:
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
            geometry=measured.geometry,
            violations=measured.plan.violations,
            overflow=measured.plan.overflow,
            local_overflow=measured.plan.local_overflow,
            transform=transform,
            exports=measured.plan.exports,
            hidden=hidden,
            contributes_to_fit=contributes,
            children=tuple(
                visit(
                    cast("_Child", p.child),
                    p.measurement,
                    p.transform.then(transform),
                    hidden or p.is_hidden,
                    p.contributes_to_fit,
                )
                for p in measured.plan.placements
            ),
        )

    return LayoutSnapshot(
        canvas, visit(child, measurement, Transform(), child.hidden, True)
    )
