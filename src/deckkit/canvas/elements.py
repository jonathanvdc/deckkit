from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Literal

from ..drawables import (
    Bounds,
    Drawable,
    DrawableEllipse,
    DrawableLine,
    DrawableMetadata,
    DrawableRectangle,
)
from ..drawables.rich_text import measured_text_drawable
from ..effects import ShadowStyle
from ..geometry import PathGeometry, Point, Transform
from ..measurement import (
    MeasuredRichText,
    StyledTextLine,
    StyledTextSpan,
    layout_styled_text,
)
from ..paint import validate_opacity
from ..theme import ColorStyle, ForegroundColor, TextStyle, Typography
from ..tokens import DesignToken
from ..units import Length, pt, require_length
from ._contours import (
    ClippedContours,
    Contour,
    area_overlap,
    clip_contours,
    clip_segment,
    clipped_runs,
    ellipse_contour,
    rectangle_contour,
)
from ._geometry import (
    point_bounds,
    translate_bounds,
    translate_point,
    validate_bounds,
    validate_key,
)
from .context import CanvasContext
from .style import Stroke


class CanvasElement(ABC):
    key: str | None
    shadow: ShadowStyle | None = None

    @property
    @abstractmethod
    def anchor_bounds(self) -> Bounds:
        """Return this element's visible bounds in Canvas-local coordinates."""
        raise NotImplementedError

    def anchor_geometry(
        self, context: CanvasContext | None = None
    ) -> Bounds | PathGeometry:
        """Export local geometry, using measured bounds when a context is available."""
        return self.anchor_bounds

    def clip_anchor(
        self, shape: Bounds | PathGeometry, clip: Bounds
    ) -> Bounds | PathGeometry | None:
        """Restrict a partially clipped attachment to its painted geometry."""
        if isinstance(shape, Bounds):
            return clip.intersection(shape)
        runs = tuple(clipped_runs(shape.points, clip))
        if not runs:
            return None
        if len(runs) == 1:
            return PathGeometry(runs[0])
        # A disconnected path has a bounding box but no continuous arc
        # on which to sample a PathAnchor.
        return Bounds.enclosing(tuple(p for run in runs for p in run))

    @property
    def has_interior(self) -> bool:
        """Whether this element reserves its bounds in addition to its strokes."""
        return True

    def stroke_segments(self) -> Iterable[tuple[Point, Point, Length]]:
        """Centerline segments and full widths, for measured obstacle avoidance."""
        return ()

    def boundary_segments(self, within: Bounds) -> Iterable[tuple[Point, Point]]:
        """Offer the visible outline to annotations needing a precise attachment."""
        for start, end, _ in self.stroke_segments():
            segment = clip_segment(start, end, within)
            if segment is not None:
                yield segment

    def path_fragment(self, run: PathGeometry) -> CanvasElement:
        """Rebuild a painted run left after cutting out inline labels."""
        raise ValueError("InlinePath requires an unfilled line or polyline")

    @abstractmethod
    def make_drawable(
        self,
        identity: str,
        origin: Point,
        context: CanvasContext,
        metadata: DrawableMetadata,
    ) -> Drawable:
        raise NotImplementedError


@dataclass(frozen=True)
class CanvasText(CanvasElement):
    text: str
    position: Point
    typography: DesignToken[Typography] | Typography = TextStyle
    color: ColorStyle = ForegroundColor
    horizontal_alignment: Literal["left", "center", "right"] = "left"
    vertical_alignment: Literal["top", "center", "bottom"] = "top"
    key: str | None = None
    rotation: float = 0.0
    shadow: ShadowStyle | None = None

    def __post_init__(self) -> None:
        validate_key(self.key)
        if not isinstance(self.text, str):
            raise TypeError("CanvasText.text must be a string")
        if "\n" in self.text:
            raise ValueError("CanvasText currently supports one line")
        if self.horizontal_alignment not in ("left", "center", "right"):
            raise ValueError("Unknown horizontal CanvasText alignment")
        if self.vertical_alignment not in ("top", "center", "bottom"):
            raise ValueError("Unknown vertical CanvasText alignment")
        if not isfinite(self.rotation):
            raise ValueError("CanvasText rotation must be finite")

    def clip_anchor(self, shape: Bounds | PathGeometry, clip: Bounds) -> Bounds | None:
        # Both backends retain the entire editable text on any intersection.
        assert isinstance(shape, Bounds)
        return shape if area_overlap(clip, shape) is not None else None

    def _measure(self, context: CanvasContext) -> MeasuredRichText:
        typography = (
            self.typography
            if isinstance(self.typography, Typography)
            else context.environment[self.typography]
        )
        span = StyledTextSpan(
            self.text,
            typography.font,
            typography.size,
            typography.line_spacing,
            context.color(self.color).hex,
            line_height=typography.line_height,
            fallback_fonts=typography.fallback_fonts,
        )
        return layout_styled_text(
            context.measurer,
            context.font_resolver,
            (StyledTextLine((span,)),),
            pt(1_000_000_000),
            "verbatim",
        )

    def _local_bounds(self, metrics: MeasuredRichText) -> Bounds:
        horizontal = {"left": 0.0, "center": 0.5, "right": 1.0}[
            self.horizontal_alignment
        ]
        vertical = {"top": 0.0, "center": 0.5, "bottom": 1.0}[self.vertical_alignment]
        return Bounds(
            self.position.x - metrics.width * horizontal,
            self.position.y - metrics.height * vertical,
            metrics.width,
            metrics.height,
        )

    @property
    def anchor_bounds(self) -> Bounds:
        return Bounds(self.position.x, self.position.y, pt(0), pt(0))

    def anchor_geometry(self, context: CanvasContext | None = None) -> Bounds:
        return (
            self.anchor_bounds
            if context is None
            else self.measured_anchor_bounds(context)
        )

    def measured_anchor_bounds(self, context: CanvasContext) -> Bounds:
        return _rotated_bounds(
            self._local_bounds(self._measure(context)), self.rotation
        )

    def make_drawable(
        self,
        identity: str,
        origin: Point,
        context: CanvasContext,
        metadata: DrawableMetadata,
    ) -> Drawable:
        metrics = self._measure(context)
        metrics.check_coverage()
        content_bounds = translate_bounds(self._local_bounds(metrics), origin)
        bounds = _rotated_bounds(content_bounds, self.rotation)
        return measured_text_drawable(
            identity,
            bounds,
            metadata,
            content_bounds,
            self.text,
            metrics,
            metrics.width,
            rotation=self.rotation,
        )


class _Shape(CanvasElement):
    """Share contour clipping between paint, attachments and outline queries."""

    stroke: Stroke | None

    @abstractmethod
    def _contours(self) -> Iterable[Contour]:
        raise NotImplementedError

    def _clipped(self, clip: Bounds) -> ClippedContours:
        return clip_contours(
            self._contours(),
            clip,
            filled=self.has_interior,
            stroked=self.stroke is not None,
        )

    def clip_anchor(
        self, shape: Bounds | PathGeometry, clip: Bounds
    ) -> Bounds | PathGeometry | None:
        if isinstance(shape, PathGeometry):
            return super().clip_anchor(shape, clip)
        return self._clipped(clip).bounds

    def stroke_segments(self) -> Iterable[tuple[Point, Point, Length]]:
        if self.stroke is not None:
            for contour in self._contours():
                yield from contour.segments(self.stroke.width)

    def boundary_segments(self, within: Bounds) -> Iterable[tuple[Point, Point]]:
        parts = self._clipped(within)
        for contour in (*parts.fills, *parts.strokes):
            points = contour.outline
            yield from zip(points, points[1:])


@dataclass(frozen=True)
class Rect(_Shape):
    bounds: Bounds
    fill: ColorStyle = ForegroundColor
    stroke: Stroke | None = None
    corner_radius: Length = pt(0)
    fill_opacity: float = 1.0
    key: str | None = None
    shadow: ShadowStyle | None = None

    def __post_init__(self) -> None:
        validate_key(self.key)
        validate_bounds(self.bounds)
        require_length(self.corner_radius)
        if self.corner_radius < pt(0):
            raise ValueError("Rectangle corner radius must be non-negative")
        validate_opacity(self.fill_opacity)

    @property
    def anchor_bounds(self) -> Bounds:
        return self.bounds

    def _contours(self) -> Iterable[Contour]:
        yield rectangle_contour(self.bounds, self.corner_radius)

    def clip_anchor(self, shape: Bounds | PathGeometry, clip: Bounds) -> Bounds | None:
        if self.stroke is None and not self.corner_radius.points:
            return area_overlap(clip, self.bounds)
        return self._clipped(clip).bounds

    def make_drawable(self, identity, origin, context, metadata):  # type: ignore[no-untyped-def]
        bounds = translate_bounds(self.bounds, origin)
        radius = Length(
            min(
                self.corner_radius.points,
                bounds.width.points / 2,
                bounds.height.points / 2,
            )
        )
        return DrawableRectangle(
            identity,
            bounds,
            metadata,
            bounds,
            context.color(self.fill).hex,
            radius,
            context.color(self.stroke.style).hex if self.stroke else None,
            self.stroke.width if self.stroke else pt(0),
            self.stroke.dash if self.stroke else (),
            self.fill_opacity,
            self.stroke.opacity if self.stroke else 1.0,
            self.stroke.line_cap if self.stroke else "butt",
            self.stroke.line_join if self.stroke else "miter",
        )


@dataclass(frozen=True)
class Line(CanvasElement):
    start: Point
    end: Point
    stroke: Stroke = field(default_factory=Stroke)
    key: str | None = None
    shadow: ShadowStyle | None = None

    def __post_init__(self) -> None:
        validate_key(self.key)

    @property
    def anchor_bounds(self) -> Bounds:
        return point_bounds(self.start, self.end)

    def anchor_geometry(self, context: CanvasContext | None = None) -> PathGeometry:
        return PathGeometry((self.start, self.end))

    @property
    def has_interior(self) -> bool:
        return False

    def stroke_segments(self) -> Iterable[tuple[Point, Point, Length]]:
        yield self.start, self.end, self.stroke.width

    def path_fragment(self, run: PathGeometry) -> Line:
        return replace(self, start=run.points[0], end=run.points[-1])

    def make_drawable(
        self,
        identity: str,
        origin: Point,
        context: CanvasContext,
        metadata: DrawableMetadata,
    ) -> DrawableLine:
        start = translate_point(self.start, origin)
        end = translate_point(self.end, origin)
        bounds = point_bounds(start, end)
        return DrawableLine(
            identity,
            bounds,
            metadata,
            start,
            end,
            context.color(self.stroke.style).hex,
            self.stroke.width,
            self.stroke.dash,
            self.stroke.opacity,
            self.stroke.line_cap,
            self.stroke.line_join,
        )


@dataclass(frozen=True)
class Ellipse(_Shape):
    bounds: Bounds
    fill: ColorStyle | None = ForegroundColor
    stroke: Stroke | None = None
    fill_opacity: float = 1.0
    key: str | None = None
    shadow: ShadowStyle | None = None

    def __post_init__(self) -> None:
        validate_key(self.key)
        validate_bounds(self.bounds)
        validate_opacity(self.fill_opacity)

    @property
    def anchor_bounds(self) -> Bounds:
        return self.bounds

    @property
    def has_interior(self) -> bool:
        return self.fill is not None

    def _contours(self) -> Iterable[Contour]:
        yield ellipse_contour(self.bounds)

    def make_drawable(
        self,
        identity: str,
        origin: Point,
        context: CanvasContext,
        metadata: DrawableMetadata,
    ) -> DrawableEllipse:
        bounds = translate_bounds(self.bounds, origin)
        return DrawableEllipse(
            identity,
            bounds,
            metadata,
            bounds,
            context.color(self.fill).hex if self.fill is not None else None,
            context.color(self.stroke.style).hex if self.stroke else None,
            self.stroke.width if self.stroke else pt(0),
            self.stroke.dash if self.stroke else (),
            self.fill_opacity,
            self.stroke.opacity if self.stroke else 1.0,
            self.stroke.line_cap if self.stroke else "butt",
            self.stroke.line_join if self.stroke else "miter",
        )


def _rotated_bounds(bounds: Bounds, rotation: float) -> Bounds:
    return Transform.rotation(rotation, bounds.center).bounds(bounds)
