"""Compose individually addressable views into one graph node."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from ..identity import ViewIdentity
from ..layout import (
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..layouts import StackLayout
from ..units import Length, pt, require_length
from ..views import LayoutView, View
from ..views.view import _as_view
from .layout import _Key, _keyed

_DEFAULT_LAYOUT = StackLayout(spacing=pt(6), cross_alignment=0.5)


@dataclass(frozen=True)
class _GroupPlan(LayoutPlan):
    """Each exported bound represents one member."""


@dataclass(frozen=True)
class _GroupLayout:
    names: tuple[str, ...]
    layout: Layout
    padding: Length

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        pad = self.padding

        def inner(size: Length | None) -> Length | None:
            return None if size is None else max(pt(0), size - 2 * pad)

        members = children[: len(self.names)]
        names = {child.view_identity: name for name, child in zip(self.names, members)}
        content = self.layout.measure(
            ProposedSize(
                inner(proposal.width), inner(proposal.height), proposal.stack_axis
            ),
            members,
            context,
        )
        width, height = content.width + 2 * pad, content.height + 2 * pad
        placements = tuple(
            replace(p, x=p.x + pad, y=p.y + pad) for p in content.placements
        )
        # A policy can paint members in a different order from their declaration.
        if (
            len(placements) != len(members)
            or {p.child.view_identity for p in placements} != names.keys()
        ):
            raise ValueError("NodeGroup layout must place each member exactly once")
        anchors = {names[p.child.view_identity]: p.bounds for p in placements}
        if len(children) > len(members):
            background = children[-1]
            frame = background.measure(ProposedSize(width, height))
            placements = (
                Placement(background, frame, propagates_guides=False),
                *placements,
            )
        return _GroupPlan(width, height, placements, anchors=anchors)


@dataclass(frozen=True, init=False)
class NodeGroup(LayoutView):
    """A single graph node with a local layout and named member bounds."""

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
        super().__init__(*(v.key(k) for k, v in views.items()), background)
        object.__setattr__(self, "members", MappingProxyType(views))
        object.__setattr__(self, "policy", _GroupLayout(tuple(views), layout, padding))

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy
