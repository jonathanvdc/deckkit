"""Decorations positioned by measured text selections."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..canvas import Stroke
from ..geometry import Bounds, PathGeometry
from ..identity import ViewIdentity
from ..layout import (
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..theme import AccentColor, ColorStyle, HighlightColor
from ..units import Length, pt
from .layout_view import LayoutView
from .rectangle import Rectangle
from .view import View


@dataclass(frozen=True)
class LineBand:
    """Extend a fill or custom view to both edges of the listing."""

    fill: ColorStyle = HighlightColor
    content: View | None = None


@dataclass(frozen=True)
class Outline:
    color: ColorStyle = AccentColor
    width: Length = pt(1)


@dataclass(frozen=True)
class _Decoration:
    name: str
    content: View
    band: bool

    @classmethod
    def make(cls, name: str, decoration: View | LineBand | Outline) -> _Decoration:
        if isinstance(decoration, LineBand):
            content = (
                decoration.content
                if decoration.content is not None
                else Rectangle(fill=decoration.fill)
            )
        elif isinstance(decoration, Outline):
            content = Rectangle(
                fill_opacity=0, stroke=Stroke(decoration.color, decoration.width)
            )
        elif isinstance(decoration, View):
            content = decoration
        else:
            raise TypeError("Expected a decoration or view")
        return cls(name, content.key(name), isinstance(decoration, LineBand))


def place_decorations(
    children: Sequence[LayoutChild],
    decorations: tuple[_Decoration, ...],
    anchors: Mapping[str, Bounds | PathGeometry],
    width: Length,
    leading: Length = pt(0),
    trailing: Length = pt(0),
) -> list[Placement]:
    result = []
    for child, decoration in zip(children, decorations):
        box = anchors[decoration.name]
        assert isinstance(box, Bounds)
        if decoration.band:
            box = Bounds(-leading, box.y, width + leading + trailing, box.height)
        plan = child.measure(ProposedSize(box.width, box.height))
        result.append(Placement(child, plan, box.x, box.y, propagates_guides=False))
    return result


@dataclass(frozen=True)
class _DecorationLayout:
    decorations: tuple[_Decoration, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        primary, *rest = children
        plan = primary.measure(proposal)
        behind = place_decorations(rest, self.decorations, plan.anchors, plan.width)
        placement = Placement(primary, plan)
        return LayoutPlan(plan.width, plan.height, (*behind, placement)).forwarding(
            placement
        )


class DecoratedText(LayoutView):
    _scope_children = True
    _layout: _DecorationLayout

    def __init__(self, content: View, decorations: tuple[_Decoration, ...]) -> None:
        super().__init__(content, *(d.content for d in decorations))
        object.__setattr__(self, "_layout", _DecorationLayout(decorations))

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout
