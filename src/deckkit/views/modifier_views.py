"""Structural views produced by layout modifiers."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass

from .._font_fitting import FontSizeRange, FontSizeSet, font_sizes
from ..geometry import RelativePoint
from ..layout import (
    Axes,
    AxisSet,
    Layout,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
    validate_axes,
)
from ..layout.policies.modifiers import (
    FitFontLayout,
    FontParticipantLayout,
    FrameLayout,
    LayeredLayout,
    PaddingLayout,
    PlacementLayout,
    ReservedSizeLayout,
    RotationLayout,
    SharedWidthLayout,
)
from ..layout.specifications import EdgeInsets, EdgeSet, FrameSpec, padding_insets
from ..units import Length, require_length
from .layout_view import LayoutView
from .view import View, _as_view


@dataclass(frozen=True, init=False)
class SharedWidthFrame(LayoutView):
    policy: SharedWidthLayout

    def __init__(self, content: View, policy: SharedWidthLayout) -> None:
        super().__init__(content)
        object.__setattr__(self, "policy", policy)

    def resolve_layout(self, lookup: object) -> Layout:
        return self.policy


@dataclass(frozen=True, init=False)
class FontParticipant(LayoutView):
    def resolve_layout(self, lookup: object) -> Layout:
        return FontParticipantLayout()


@dataclass(frozen=True, init=False)
class FontSizeGroup(LayoutView):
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
    vertical_alignment: VerticalAlignmentName | VerticalAlignment | None = None

    def __post_init__(self) -> None:
        validate_axes(self.axes)
        if not isinstance(self.alignment, RelativePoint):
            raise TypeError("Size reservation alignment must be a RelativePoint")

        if self.vertical_alignment is not None:
            resolve_vertical_alignment(self.vertical_alignment)
            if not AxisSet.of(self.axes).height:
                raise ValueError("Guide alignment requires reserving height")

    @classmethod
    def for_selection(
        cls,
        peers: Iterable[View],
        reserve: Axes | None,
        alignment: RelativePoint,
        vertical_alignment: VerticalAlignmentName | VerticalAlignment | None = None,
    ) -> SizeReservationSpec | None:
        """Leave peer construction lazy until a shared size is requested."""
        if reserve is not None:
            return cls(tuple(peers), reserve, alignment, vertical_alignment)
        if vertical_alignment is not None:
            raise ValueError("Guide alignment requires reserving height")
        if not isinstance(alignment, RelativePoint):
            raise TypeError("Expected a RelativePoint for alignment")
        return None

    def layout(self, variants: tuple[Hashable, ...] = ()) -> ReservedSizeLayout:
        guide = (
            resolve_vertical_alignment(self.vertical_alignment)
            if self.vertical_alignment is not None
            else None
        )
        return ReservedSizeLayout(self.axes, self.alignment, variants, guide)


@dataclass(frozen=True, init=False)
class ReservedSize(LayoutView):
    """Only the primary child participates in the presentation."""

    _preserves_content_slot = True

    spec: SizeReservationSpec

    def __init__(self, content: View, spec: SizeReservationSpec) -> None:
        object.__setattr__(self, "spec", spec)
        super().__init__(content, references=spec.references)

    def resolve_layout(self, lookup: object) -> Layout:
        return self.spec.layout()


@dataclass(frozen=True, init=False)
class Layered(LayoutView):
    _preserves_content_slot = True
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
class Placed(LayoutView):
    _preserves_content_slot = True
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
class Frame(LayoutView):
    _preserves_content_slot = True
    spec: FrameSpec

    def __init__(self, content: View, spec: FrameSpec) -> None:
        object.__setattr__(self, "spec", spec)
        super().__init__(content)

    def resolve_layout(self, lookup: object) -> Layout:
        return FrameLayout(self.spec)


@dataclass(frozen=True, init=False)
class Padding(LayoutView):
    _preserves_content_slot = True
    insets: EdgeInsets

    def __init__(
        self, content: View, amount: Length | EdgeInsets, edges: EdgeSet | None = None
    ) -> None:
        object.__setattr__(self, "insets", padding_insets(amount, edges))
        super().__init__(content)

    def resolve_layout(self, lookup: object) -> Layout:
        return PaddingLayout(self.insets)


@dataclass(frozen=True, init=False)
class Rotation(LayoutView):
    degrees: float

    def __init__(self, content: View, degrees: float) -> None:
        from math import isfinite

        if not isfinite(degrees):
            raise ValueError("Rotation must be finite")
        object.__setattr__(self, "degrees", degrees)
        super().__init__(content)

    def resolve_layout(self, lookup: object) -> Layout:
        return RotationLayout(self.degrees)
