"""Structural views produced by layout modifiers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .._font_fitting import FontSizeRange, FontSizeSet, font_sizes
from ..geometry import RelativePoint
from ..layout import Axes, Layout, validate_axes
from ..layout.policies.modifiers import (
    FitFontLayout,
    FontParticipantLayout,
    FrameLayout,
    LayeredLayout,
    PaddingLayout,
    PlacementLayout,
    ReservedSizeLayout,
    RotationLayout,
)
from ..layout.specifications import EdgeInsets, EdgeSet, FrameSpec, padding_insets
from ..units import Length, require_length
from .layout_view import LayoutView
from .view import View, _as_view


class _ContentModifier(LayoutView):
    @property
    def _layout_flex(self) -> float:
        child = self.children[0]
        return super()._layout_flex or (0.0 if child is None else child._layout_flex)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length] | None:
        child = self.children[0]
        return None if child is None else child._layout_flex_minimum

    @property
    def _layout_stretches_cross_axis(self) -> bool:
        child = self.children[0]
        return child is not None and child._layout_stretches_cross_axis


@dataclass(frozen=True, init=False)
class FontParticipant(_ContentModifier):
    def resolve_layout(self, lookup: object) -> Layout:
        return FontParticipantLayout()


@dataclass(frozen=True, init=False)
class FontSizeGroup(_ContentModifier):
    """Negotiate a common base size for descendants marked with fit_font()."""

    sizes: FontSizeRange | FontSizeSet
    axes: Axes

    def __init__(
        self,
        content: View,
        *,
        minimum: Length | None = None,
        maximum: Length | None = None,
        step: Length | None = None,
        sizes: Sequence[Length] | None = None,
        axes: Axes = "both",
    ) -> None:
        validate_axes(axes)
        if not isinstance(content, View):
            raise TypeError(
                "FontSizeGroup requires a View with fit_font() participants"
            )
        super().__init__(content)
        object.__setattr__(
            self,
            "sizes",
            font_sizes(minimum, maximum, step, sizes),
        )
        object.__setattr__(self, "axes", axes)

    def resolve_layout(self, lookup: object) -> Layout:
        return FitFontLayout(self.sizes, self.axes)


@dataclass(frozen=True)
class SizeReservationSpec:
    references: tuple[View, ...]
    axes: Axes
    alignment: RelativePoint

    def __post_init__(self) -> None:
        validate_axes(self.axes)
        if not isinstance(self.alignment, RelativePoint):
            raise TypeError("Size reservation alignment must be a RelativePoint")

    def layout(self) -> Layout:
        return ReservedSizeLayout(self.axes, self.alignment)


@dataclass(frozen=True, init=False)
class ReservedSize(_ContentModifier):
    """Only the primary child participates in the presentation."""

    spec: SizeReservationSpec

    def __init__(self, content: View, spec: SizeReservationSpec) -> None:
        object.__setattr__(self, "spec", spec)
        super().__init__(content, references=spec.references)

    def resolve_layout(self, lookup: object) -> Layout:
        return self.spec.layout()


@dataclass(frozen=True, init=False)
class Layered(_ContentModifier):
    alignment: RelativePoint
    in_front: bool

    def __init__(
        self,
        content: View,
        decoration: str | View,
        *,
        alignment: RelativePoint | None,
        in_front: bool,
    ) -> None:
        if alignment is not None and not isinstance(alignment, RelativePoint):
            raise TypeError("Layer alignment must be a RelativePoint")
        object.__setattr__(
            self, "alignment", RelativePoint.center if alignment is None else alignment
        )
        object.__setattr__(self, "in_front", in_front)
        super().__init__(content, _as_view(decoration, "Background or overlay"))

    def resolve_layout(self, lookup: object) -> Layout:
        return LayeredLayout(self.alignment, self.in_front)


@dataclass(frozen=True, init=False)
class Placed(_ContentModifier):
    x: Length
    y: Length
    anchor: RelativePoint | None

    def __init__(
        self, content: View, x: Length, y: Length, *, anchor: RelativePoint | None
    ) -> None:
        require_length(x)
        require_length(y)
        if anchor is not None and not isinstance(anchor, RelativePoint):
            raise TypeError("Position anchor must be a RelativePoint")
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "anchor", anchor)
        super().__init__(content)

    def resolve_layout(self, lookup: object) -> Layout:
        return PlacementLayout(self.x, self.y, self.anchor)


@dataclass(frozen=True, init=False)
class Frame(_ContentModifier):
    spec: FrameSpec

    def __init__(self, content: View, spec: FrameSpec) -> None:
        object.__setattr__(self, "spec", spec)
        super().__init__(content)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length] | None:
        base = super()._layout_flex_minimum
        return self.spec.constrain_minimum(base) if base is not None else None

    def resolve_layout(self, lookup: object) -> Layout:
        return FrameLayout(self.spec)


@dataclass(frozen=True, init=False)
class Padding(_ContentModifier):
    insets: EdgeInsets

    def __init__(
        self, content: View, amount: Length | EdgeInsets, edges: EdgeSet | None = None
    ) -> None:
        object.__setattr__(self, "insets", padding_insets(amount, edges))
        super().__init__(content)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length] | None:
        base = super()._layout_flex_minimum
        if base is None:
            return None
        return (
            base[0] + self.insets.horizontal,
            base[1] + self.insets.vertical,
        )

    def resolve_layout(self, lookup: object) -> Layout:
        return PaddingLayout(self.insets)


@dataclass(frozen=True, init=False)
class Rotation(_ContentModifier):
    degrees: float

    def __init__(self, content: View, degrees: float) -> None:
        from math import isfinite

        if not isfinite(degrees):
            raise ValueError("Rotation must be finite")
        object.__setattr__(self, "degrees", degrees)
        super().__init__(content)

    def resolve_layout(self, lookup: object) -> Layout:
        return RotationLayout(self.degrees)
