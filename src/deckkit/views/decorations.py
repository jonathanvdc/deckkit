"""Decorations positioned by measured selections."""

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
    LayoutResult,
    LocalAnchor,
    ProposedSize,
)
from ..theme import AccentColor, ColorStyle, HighlightColor, _validate_colors
from ..units import Length, pt, require_length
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
    padding: Length = pt(0)


@dataclass(frozen=True)
class Highlight:
    """Fill the measured selection bounds, optionally padded on all sides."""

    fill: ColorStyle = HighlightColor
    padding: Length = pt(0)

    def __post_init__(self) -> None:
        _validate_colors(self.fill)


@dataclass(frozen=True)
class _Decoration:
    name: str
    content: View
    band: bool
    anchor_band: bool
    padding: Length
    region: Callable[[LayoutResult], LocalAnchor] | None

    @classmethod
    def make(
        cls,
        name: str,
        decoration: View | LineBand | Outline | Highlight,
        *,
        anchor_band: bool = False,
        region: Callable[[LayoutResult], LocalAnchor] | None = None,
    ) -> _Decoration:
        if isinstance(decoration, LineBand):
            content = (
                decoration.content
                if decoration.content is not None
                else Rectangle(fill=decoration.fill)
            )
        elif isinstance(decoration, Highlight):
            content = Rectangle(fill=decoration.fill)
        elif isinstance(decoration, Outline):
            content = Rectangle(
                fill_opacity=0, stroke=Stroke(decoration.color, decoration.width)
            )
        elif isinstance(decoration, View):
            content = decoration
        else:
            raise TypeError("Expected a decoration or view")
        padding = (
            decoration.padding
            if isinstance(decoration, (Outline, Highlight))
            else pt(0)
        )
        require_length(padding)
        if padding < pt(0):
            raise ValueError("Decoration padding must be nonnegative")
        return cls(
            name,
            content.key(name),
            isinstance(decoration, LineBand),
            anchor_band,
            padding,
            region,
        )


@dataclass(frozen=True)
class _DecorationLayout:
    decorations: tuple[_Decoration, ...]
    leading: Length
    trailing: Length
    fill_width: bool

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        if self.decorations:
            return LayoutDependencies.combining(children)
        return LayoutDependencies.boxes(children)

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
            anchor = (
                decoration.region(measured.result)
                if decoration.region is not None
                else measured.result.exports.anchors[decoration.name]
            )
            box = anchor.bounds
            assert isinstance(box, Bounds)
            box = box.expanded(decoration.padding)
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
                    box.x,
                    box.y,
                    propagates_guides=False,
                    contributes_to_fit=False,
                    hidden=not anchor.visible,
                )
            )
        placement = measured.place()
        return LayoutPlan.box(
            measured.width,
            measured.height,
            (*behind, placement),
            exports=LayoutExports(anchors=anchors),
        ).forwarding(placement)


class DecoratedContent(LayoutView):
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
