"""Structural views produced by layout modifiers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar, Union

from .._font_fitting import FontSizeRange, FontSizeSet, font_sizes
from ..geometry import RelativePoint
from ..layout import Axes, Layout, validate_axes
from ..units import Length, pt, require_length
from .layout_view import LayoutView
from .view import View, _as_view


class _Unbounded:
    def __repr__(self) -> str:
        return "unbounded"


unbounded = _Unbounded()
FrameMaximum = Union[Length, _Unbounded]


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
        from ..layout.policies.modifiers import FontParticipantLayout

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
        from ..layout.policies.modifiers import FitFontLayout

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
        from ..layout.policies.modifiers import ReservedSizeLayout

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
        from ..layout.policies.modifiers import LayeredLayout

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
        from ..layout.policies.modifiers import PlacementLayout

        return PlacementLayout(self.x, self.y, self.anchor)


class Edge(Enum):
    top = "top"
    leading = "leading"
    bottom = "bottom"
    trailing = "trailing"


@dataclass(frozen=True)
class EdgeSet:
    values: frozenset[Edge]
    all: ClassVar[EdgeSet]
    horizontal: ClassVar[EdgeSet]
    vertical: ClassVar[EdgeSet]

    def __init__(self, *values: Edge) -> None:
        if not all(isinstance(value, Edge) for value in values):
            raise TypeError("EdgeSet values must be Edge values")
        object.__setattr__(self, "values", frozenset(values))


EdgeSet.all = EdgeSet(*Edge)
EdgeSet.horizontal = EdgeSet(Edge.leading, Edge.trailing)
EdgeSet.vertical = EdgeSet(Edge.top, Edge.bottom)


@dataclass(frozen=True)
class EdgeInsets:
    """Independent padding lengths for the four edges."""

    top: Length = pt(0)
    leading: Length = pt(0)
    bottom: Length = pt(0)
    trailing: Length = pt(0)

    def __post_init__(self) -> None:
        for value in (self.top, self.leading, self.bottom, self.trailing):
            require_length(value)
            if value < pt(0):
                raise ValueError("Padding must be nonnegative")

    @property
    def horizontal(self) -> Length:
        return self.leading + self.trailing

    @property
    def vertical(self) -> Length:
        return self.top + self.bottom


def _padding_insets(amount: Length | EdgeInsets, edges: EdgeSet | None) -> EdgeInsets:
    if isinstance(amount, EdgeInsets):
        if edges is not None:
            raise TypeError("Padding with EdgeInsets does not take an edges argument")
        return amount
    require_length(amount)
    if amount < pt(0):
        raise ValueError("Padding must be nonnegative")
    selected = EdgeSet.all if edges is None else edges
    if not isinstance(selected, EdgeSet):
        raise TypeError("padding edges must be an EdgeSet")

    def inset(edge: Edge) -> Length:
        return amount if edge in selected.values else pt(0)

    return EdgeInsets(
        top=inset(Edge.top),
        leading=inset(Edge.leading),
        bottom=inset(Edge.bottom),
        trailing=inset(Edge.trailing),
    )


@dataclass(frozen=True)
class FrameSpec:
    width: Length | None = None
    height: Length | None = None
    min_width: Length | None = None
    ideal_width: Length | None = None
    max_width: FrameMaximum | None = None
    min_height: Length | None = None
    ideal_height: Length | None = None
    max_height: FrameMaximum | None = None
    alignment: RelativePoint = RelativePoint.center

    def __post_init__(self) -> None:
        if not isinstance(self.alignment, RelativePoint):
            raise TypeError("Frame alignment must be a RelativePoint")
        self._validate_axis(
            "width", self.width, self.min_width, self.ideal_width, self.max_width
        )
        self._validate_axis(
            "height", self.height, self.min_height, self.ideal_height, self.max_height
        )
        if all(
            value is None
            for value in (
                self.width,
                self.height,
                self.min_width,
                self.ideal_width,
                self.max_width,
                self.min_height,
                self.ideal_height,
                self.max_height,
            )
        ):
            raise ValueError("frame() requires at least one dimension")

    @staticmethod
    def _validate_axis(
        name: str,
        exact: Length | None,
        minimum: Length | None,
        ideal: Length | None,
        maximum: FrameMaximum | None,
    ) -> None:
        if exact is not None and any(v is not None for v in (minimum, ideal, maximum)):
            raise ValueError(f"Exact {name} cannot be combined with flexible {name}")
        for value in (exact, minimum, ideal):
            if value is not None:
                require_length(value)
                if value < pt(0):
                    raise ValueError("Frame dimensions must be nonnegative")
        if maximum is not None and not isinstance(maximum, _Unbounded):
            require_length(maximum)
            if maximum < pt(0):
                raise ValueError("Frame dimensions must be nonnegative")
        if minimum is not None and isinstance(maximum, Length) and minimum > maximum:
            raise ValueError(f"Minimum {name} exceeds maximum {name}")
        if ideal is not None and (
            (minimum is not None and ideal < minimum)
            or (isinstance(maximum, Length) and ideal > maximum)
        ):
            raise ValueError(f"Ideal {name} is outside the frame range")


@dataclass(frozen=True, init=False)
class Frame(_ContentModifier):
    spec: FrameSpec

    def __init__(self, content: View, spec: FrameSpec) -> None:
        object.__setattr__(self, "spec", spec)
        super().__init__(content)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length] | None:
        from ..layout.policies.modifiers import _clamp

        base = super()._layout_flex_minimum
        if base is None:
            return None
        s = self.spec
        return (
            s.width or _clamp(base[0], s.min_width, s.max_width),
            s.height or _clamp(base[1], s.min_height, s.max_height),
        )

    def resolve_layout(self, lookup: object) -> Layout:
        from ..layout.policies import FrameLayout

        return FrameLayout(self.spec)


@dataclass(frozen=True, init=False)
class Padding(_ContentModifier):
    insets: EdgeInsets

    def __init__(
        self, content: View, amount: Length | EdgeInsets, edges: EdgeSet | None = None
    ) -> None:
        object.__setattr__(self, "insets", _padding_insets(amount, edges))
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
        from ..layout.policies import PaddingLayout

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
        from ..layout.policies.modifiers import RotationLayout

        return RotationLayout(self.degrees)
