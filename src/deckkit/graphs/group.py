"""Compose individually addressable views into one graph node."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal

from ..geometry import Bounds, Point
from ..identity import ViewIdentity
from ..layout import (
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutExports,
    LayoutPlan,
    MemberGeometry,
    NodeGeometry,
    Placement,
    ProposedSize,
)
from ..layouts import StackLayout
from ..sizing import SizeContribution, SizeDerivation
from ..units import Length, pt, require_length
from ..views import LayoutView, View
from ..views.view import _as_view
from ._keys import _Key, _keyed

_Enclosure = Literal["reserved", "visible"]

_DEFAULT_LAYOUT = StackLayout(spacing=pt(6), cross_alignment=0.5)


def _visible_bounds(boxes: Iterable[Bounds], padding: Length) -> Bounds | None:
    corners = tuple(
        point
        for box in boxes
        for point in (
            Point(box.x - padding, box.y - padding),
            Point(box.x + box.width + padding, box.y + box.height + padding),
        )
    )
    return Bounds.enclosing(corners) if corners else None


@dataclass(frozen=True)
class _GroupLayout:
    names: tuple[str, ...]
    layout: Layout
    padding: Length
    reserve_hidden: bool
    enclosure: _Enclosure

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        pad = self.padding

        def inner(size: Length | None) -> Length | None:
            return None if size is None else max(pt(0), size - 2 * pad)

        all_members = children[: len(self.names)]
        members = tuple(c for c in all_members if self.reserve_hidden or not c.hidden)
        names = {
            child.view_identity: name for name, child in zip(self.names, all_members)
        }
        content = (
            self.layout.measure(
                ProposedSize(
                    inner(proposal.width), inner(proposal.height), proposal.stack_axis
                ),
                members,
                context,
            )
            if members
            else LayoutPlan.box(pt(0), pt(0))
        )
        width, height = content.width + 2 * pad, content.height + 2 * pad
        placements = tuple(
            replace(p, x=p.x + pad, y=p.y + pad) for p in content.placements
        )
        # A policy can paint members in a different order from their declaration.
        if len(placements) != len(members) or {
            p.child.view_identity for p in placements
        } != {c.view_identity for c in members}:
            raise ValueError("NodeGroup layout must place each member exactly once")
        bounds = {names[p.child.view_identity]: p.bounds for p in placements}
        hidden = frozenset(
            names[p.child.view_identity] for p in placements if p.is_hidden
        )
        visible = _visible_bounds(
            (b for k, b in bounds.items() if k not in hidden), pad
        )
        reserved = Bounds(pt(0), pt(0), width, height)
        fit = self.enclosure == "visible"
        geometry = NodeGeometry(
            reserved,
            visible,
            visible if fit and visible else reserved,
            {
                name: MemberGeometry(
                    bounds.get(name),
                    name in bounds and name not in hidden,
                    name in bounds and (not fit or name not in hidden),
                )
                for name in self.names
            },
        )
        sizing = None
        if context.tracing:
            inner_size = content.sizing
            if inner_size is None or content.geometry.fitting_bounds != content.bounds:
                inner_size = SizeDerivation(
                    SizeContribution(
                        "width", content.width, "fixed", label="member allocation"
                    ),
                    SizeContribution(
                        "height", content.height, "fixed", label="member allocation"
                    ),
                )
            sizing = inner_size.padded(2 * pad, 2 * pad)
        plan = LayoutPlan.box(
            width,
            height,
            placements,
            exports=LayoutExports(node=geometry),
            sizing=sizing,
        )
        if len(children) == len(all_members) or (fit and visible is None):
            return plan
        background = children[-1]
        box = plan.anchor_bounds
        frame = background.measure(ProposedSize(box.width, box.height))
        border = Placement(background, frame, box.x, box.y, propagates_guides=False)
        return replace(plan, placements=(border, *placements))


@dataclass(frozen=True, init=False)
class NodeGroup(LayoutView):
    """A single graph node with a local layout and named member bounds."""

    _scope_children = True
    _scope_child_contents = True
    members: Mapping[str, View]
    policy: _GroupLayout

    def __init__(
        self,
        members: Mapping[_Key, str | View],
        *,
        layout: Layout = _DEFAULT_LAYOUT,
        padding: Length = pt(0),
        background: View | None = None,
        reserve_hidden: bool = True,
        enclosure: _Enclosure = "reserved",
    ) -> None:
        views = {k: _as_view(v, "NodeGroup member") for k, v in _keyed(members).items()}
        if not views:
            raise ValueError("NodeGroup requires at least one member")
        if not callable(getattr(layout, "measure", None)):
            raise TypeError("NodeGroup requires a layout with a measure method")
        require_length(padding)
        if padding < pt(0):
            raise ValueError("NodeGroup padding must be nonnegative")
        if background is not None and not isinstance(background, View):
            raise TypeError("NodeGroup background must be a view")
        if not isinstance(reserve_hidden, bool):
            raise TypeError("NodeGroup reserve_hidden must be a bool")
        if enclosure not in ("reserved", "visible"):
            raise ValueError("NodeGroup enclosure must be 'reserved' or 'visible'")
        super().__init__(*(v.key(k) for k, v in views.items()), background)
        object.__setattr__(self, "members", MappingProxyType(views))
        object.__setattr__(
            self,
            "policy",
            _GroupLayout(tuple(views), layout, padding, reserve_hidden, enclosure),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy
