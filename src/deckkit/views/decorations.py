"""Decorations positioned by measured text selections."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..canvas import Stroke
from ..geometry import Bounds
from ..identity import ViewIdentity
from ..layout import (
    Layout,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutExports,
    LayoutPlan,
    LocalAnchor,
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
    anchor_band: bool

    @classmethod
    def make(
        cls, name: str, decoration: View | LineBand | Outline, *, anchor_band: bool
    ) -> _Decoration:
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
        return cls(
            name, content.key(name), isinstance(decoration, LineBand), anchor_band
        )


@dataclass(frozen=True)
class _DecorationLayout:
    guide_exports = ()
    decorations: tuple[_Decoration, ...]
    leading: Length
    trailing: Length
    fill_width: bool

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        if self.decorations:
            return LayoutDependencies.combining(children)
        return LayoutDependencies.preserving(children)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        primary, *rest = children
        measured = primary.measure(proposal)
        width = (
            proposal.width.value
            if self.fill_width and proposal.width is not None
            else measured.width
        )
        behind = []
        anchors = {}
        for child, decoration in zip(rest, self.decorations):
            box = measured.result.exports.anchors[decoration.name].bounds
            assert isinstance(box, Bounds)
            if decoration.band:
                box = Bounds(
                    -self.leading,
                    box.y,
                    width + self.leading + self.trailing,
                    box.height,
                )
                if decoration.anchor_band:
                    anchors[decoration.name] = LocalAnchor(box)
            layer = child.measure(ProposedSize(box.width, box.height))
            behind.append(
                layer.place(
                    box.x, box.y, propagates_guides=False, contributes_to_fit=False
                )
            )
        placement = measured.place()
        return LayoutPlan.box(
            measured.width,
            measured.height,
            (*behind, placement),
            exports=LayoutExports(anchors=anchors),
        ).forwarding(placement)


class DecoratedText(LayoutView):
    _scope_children = True
    _layout: _DecorationLayout

    def __init__(
        self,
        content: View,
        decorations: tuple[_Decoration, ...],
        *,
        leading: Length = pt(0),
        trailing: Length = pt(0),
        fill_width: bool = False,
    ) -> None:
        super().__init__(content, *(d.content for d in decorations))
        object.__setattr__(
            self,
            "_layout",
            _DecorationLayout(decorations, leading, trailing, fill_width),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout
