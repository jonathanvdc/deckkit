"""Typed, resolved views ready for layout and drawable materialization."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from .animation import Animation, BuildChange, LocalAnimation, Transition
from .canvas import CanvasContext, CanvasElement, CanvasRenderer, CanvasScene, Stroke
from .canvas.clipping import clip_drawable
from .canvas.elements import Ellipse as CanvasEllipse
from .canvas.elements import Line as CanvasLine
from .canvas.path import LineTo, MoveTo
from .canvas.path import Path as CanvasPath
from .context import Context
from .drawables import (
    Bounds,
    Drawable,
    DrawableConnector,
    DrawableGroup,
    DrawableImage,
    DrawableLine,
    DrawableMetadata,
    DrawableRectangle,
)
from .drawables.drawable import TextSource
from .drawables.rich_text import measured_text_drawable
from .drawables.table import DrawableTable, TableGeometry
from .effects import ResolvedShadow, resolve_shadow
from .geometry import ConnectorGeometry, PathGeometry, Point
from .identity import KeyScope, ViewIdentity
from .layout import ChildRole, Layout, LayoutPlan, LayoutSelection, StackAxis
from .layouts.table import TableLayout
from .measurement import MeasuredRichText, StyledTextLine, TextFlow
from .paint import ResolvedLinearGradient
from .selection import SourceIndex
from .theme import Color
from .units import Length, pt
from .views.view import Modifier


def tracked_field() -> Any:
    """Declare a required dataclass field that participates in change tracking."""
    return field(metadata={"tracked": True})


@dataclass(frozen=True)
class ExpandedMetadata:
    """Compiler-owned identity and behavior shared by every expanded view."""

    view_identity: ViewIdentity
    key: str | None
    key_scope: KeyScope
    modifiers: tuple[Modifier, ...]
    animation: Animation | None = tracked_field()
    transition: Transition | None = tracked_field()
    animation_boundary: bool = tracked_field()
    flex: float = 0.0
    hidden: bool = field(default=False, metadata={"tracked": True})
    flex_minimum: tuple[Length, Length] | None = None
    opacity: float = field(default=1.0, metadata={"tracked": True})
    stretches_cross_axis: bool = False
    shadow: ResolvedShadow | None = field(default=None, metadata={"tracked": True})
    role: ChildRole = ChildRole.CONTENT
    grouped: bool = field(default=False, metadata={"tracked": True})


@dataclass(frozen=True)
class ExpandedView(ABC):
    """A resolved view occurrence with a concrete layout policy."""

    metadata: ExpandedMetadata
    layout: Layout

    @property
    def identity(self) -> str:
        return str(self.metadata.view_identity)

    @property
    def view_identity(self) -> ViewIdentity:
        return self.metadata.view_identity

    @property
    def modifiers(self) -> tuple[Modifier, ...]:
        return self.metadata.modifiers

    @property
    def animation(self) -> Animation | None:
        return self.metadata.animation

    @property
    def transition(self) -> Transition | None:
        return self.metadata.transition

    @property
    def animation_boundary(self) -> bool:
        return self.metadata.animation_boundary

    @property
    def children(self) -> tuple[ExpandedView, ...]:
        return ()

    @property
    def layout_children(self) -> tuple[ExpandedView, ...]:
        """Include sizing references only during layout, never in reconciliation."""
        return self.children

    def applying_selections(self, plan: LayoutPlan) -> ExpandedView:
        """Use only decisions from the final plan, including hidden subtrees."""
        if not plan.selection or not isinstance(self, ExpandedContainer):
            return self
        plans = {
            p.child.view_identity: p.plan for p in plan.placements if p.plan.selection
        }

        def resolve(child: ExpandedView) -> ExpandedView:
            child_plan = plans.get(child.view_identity)
            return (
                child if child_plan is None else child.applying_selections(child_plan)
            )

        children = tuple(map(resolve, self._children))
        if isinstance(self, ExpandedLayout):
            return replace(
                self,
                _children=children,
                alternatives=tuple(map(resolve, self.alternatives)),
                selection=plan.selection,
            )
        return replace(self, _children=children)

    def walk(self) -> Iterator[ExpandedView]:
        yield self
        for child in self.children:
            yield from child.walk()

    @abstractmethod
    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        """Materialize this resolved node after layout has been measured."""
        raise NotImplementedError


@dataclass(frozen=True)
class ExpandedPrimitive(ExpandedView, ABC):
    """A resolved rendering leaf."""


@dataclass(frozen=True)
class ExpandedDeferred(ExpandedPrimitive):
    """An expanded leaf whose content needs the completed deck evaluation."""

    resolve: Callable[[Context], ExpandedView]
    context: Context

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        raise RuntimeError("Deferred views must be resolved before layout")


@dataclass(frozen=True)
class ExpandedCanvas(ExpandedPrimitive):
    renderer: CanvasRenderer = tracked_field()

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        context = plan.properties.get("canvas_context")
        scene = plan.properties.get("canvas_scene")
        if not isinstance(context, CanvasContext) or not isinstance(scene, CanvasScene):
            raise TypeError("Canvas layout must provide a context and resolved scene")
        origin = Point(content_bounds.x, content_bounds.y)

        def parts(element: CanvasElement) -> tuple[CanvasElement, ...]:
            key = element.key
            if key is None or key not in plan.cutouts:
                return (element,)
            route = scene.anchors[key]
            if not isinstance(route, PathGeometry):
                raise TypeError("InlinePath requires a line or open polyline")
            runs = route.excluding(plan.cutouts[key])
            if isinstance(element, CanvasLine):
                return tuple(
                    replace(
                        element,
                        start=r.points[0],
                        end=r.points[-1],
                        key=f"{key}/part:{i}",
                    )
                    for i, r in enumerate(runs)
                )
            if isinstance(element, CanvasPath) and element.fill is None:
                return tuple(
                    replace(
                        element,
                        commands=(
                            MoveTo(r.points[0]),
                            *(LineTo(p) for p in r.points[1:]),
                        ),
                        key=f"{key}/part:{i}",
                    )
                    for i, r in enumerate(runs)
                )
            raise ValueError("InlinePath requires an unfilled line or polyline")

        if plan.cutouts.keys() - {e.key for e in scene.elements}:
            raise ValueError("InlinePath requires a painted Canvas element")

        def draw(index: int, element: CanvasElement) -> Drawable:
            drawable = element.make_drawable(
                f"{self.identity}/key:{element.key}"
                if element.key is not None
                else f"{self.identity}/element:{index}",
                origin,
                context,
                metadata,
            )
            shadow = resolve_shadow(element.shadow, context.environment)
            if shadow is None:
                return drawable
            return replace(drawable, metadata=replace(drawable.metadata, shadow=shadow))

        drawables = tuple(
            draw(index, part)
            for index, element in enumerate(scene.elements)
            for part in parts(element)
        )
        if scene.clip is not None:
            clip = Bounds(
                origin.x + scene.clip.x,
                origin.y + scene.clip.y,
                scene.clip.width,
                scene.clip.height,
            )
            clipped = (clip_drawable(drawable, clip) for drawable in drawables)
            drawables = tuple(
                replace(drawable, metadata=replace(drawable.metadata, shadow_clip=clip))
                if drawable.metadata.shadow is not None
                else drawable
                for drawable in clipped
            )
        return DrawableGroup(self.identity, bounds, metadata, drawables)


@dataclass(frozen=True)
class ExpandedContainer(ExpandedView):
    _children: tuple[ExpandedView, ...]

    @property
    def children(self) -> tuple[ExpandedView, ...]:
        return self._children

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        return DrawableGroup(self.identity, bounds, metadata, children)


@dataclass(frozen=True)
class ExpandedLayout(ExpandedContainer):
    spacing: Length | None = tracked_field()
    alternatives: tuple[ExpandedView, ...] = ()

    selection: LayoutSelection = field(default_factory=LayoutSelection)

    @property
    def children(self) -> tuple[ExpandedView, ...]:
        if not self.selection.alternatives:
            return self._children
        options = {c.view_identity: c for c in self.alternatives}
        return self._children + tuple(
            options[key] for key in self.selection.alternatives
        )

    @property
    def layout_children(self) -> tuple[ExpandedView, ...]:
        return self._children + self.alternatives


@dataclass(frozen=True)
class ExpandedTable(ExpandedContainer):
    layout: TableLayout

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        widths: tuple[Length, ...] = plan.properties["column_widths"]
        paint = DrawableMetadata(opacity=metadata.opacity)

        def rule(
            suffix: str, start: Point, end: Point, stroke: Stroke | None
        ) -> DrawableLine | None:
            if stroke is None:
                return None
            assert isinstance(stroke.style, Color)
            return DrawableLine(
                suffix,
                Bounds(start.x, start.y, end.x - start.x, end.y - start.y),
                paint,
                start,
                end,
                stroke.style.hex,
                stroke.width,
                stroke.dash,
                stroke.opacity,
                stroke.line_cap,
                stroke.line_join,
            )

        rows = []
        for row, geometry in zip(children, self.layout.rows):
            assert isinstance(row, DrawableGroup)
            fills = []
            if geometry.background is not None:
                fills.append(
                    DrawableRectangle(
                        f"{row.identity}/fill",
                        row.bounds,
                        paint,
                        row.bounds,
                        geometry.background,
                    )
                )
            x = row.bounds.x
            # Each row group contains its row layout, which holds the keyed cells.
            (grid,) = row.children
            for cell, style, width in zip(grid.children, geometry.cells, widths):
                if style.background is not None:
                    area = Bounds(x, row.bounds.y, width, row.bounds.height)
                    fills.append(
                        DrawableRectangle(
                            f"{cell.identity}/fill", area, paint, area, style.background
                        )
                    )
                x += width
            rows.append(replace(row, children=(*fills, grid)))

        right = bounds.x + bounds.width
        bottom = bounds.y + bounds.height
        horizontal = tuple(
            rule(
                f"{row.identity}/leading-rule",
                Point(bounds.x, row.bounds.y),
                Point(right, row.bounds.y),
                stroke,
            )
            for row, stroke in zip(rows, self.layout.horizontal_rules)
        ) + (
            rule(
                f"{self.identity}/bottom-rule",
                Point(bounds.x, bottom),
                Point(right, bottom),
                self.layout.horizontal_rules[-1],
            ),
        )

        x = bounds.x
        vertical = []
        (header_grid,) = children[0].children
        for cell, width, stroke in zip(
            header_grid.children, widths, self.layout.vertical_rules
        ):
            x += width
            vertical.append(
                rule(
                    f"{cell.identity}/trailing-rule",
                    Point(x, bounds.y),
                    Point(x, bottom),
                    stroke,
                )
            )
        layers = (
            *rows,
            *(line for line in (*horizontal, *vertical) if line is not None),
        )
        if self.layout.native:
            return DrawableTable(
                self.identity,
                bounds,
                metadata,
                layers,
                TableGeometry(widths, self.layout.rows, horizontal, tuple(vertical)),
                self.layout.native_error,
            )
        return DrawableGroup(self.identity, bounds, metadata, layers)


@dataclass(frozen=True)
class ExpandedComponent(ExpandedContainer):
    component_type: str = tracked_field()
    semantic: tuple[tuple[str, Any], ...] = tracked_field()
    build_state: Any = field(default=None, repr=False, compare=False)
    animate_build: (
        Callable[[BuildChange[Any], Context], LocalAnimation | None] | None
    ) = field(default=None, repr=False, compare=False)
    build_context: Context | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ExpandedText(ExpandedPrimitive):
    flow: TextFlow = tracked_field()
    styled_lines: tuple[StyledTextLine, ...] = tracked_field()
    gradient: ResolvedLinearGradient | None = field(
        default=None, metadata={"tracked": True}
    )
    is_slide_number: bool = field(default=False, metadata={"tracked": True})
    boundaries: tuple[tuple[str, int], ...] = ()
    preserve_rows: bool = False

    @property
    def text(self) -> str:
        return "\n".join(
            "".join(span.text for span in line.spans) for line in self.styled_lines
        )

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        measured_text = plan.properties["measured_text"]
        if not isinstance(measured_text, MeasuredRichText):
            raise TypeError("Text layout must produce MeasuredRichText")
        line_width = plan.properties["line_width"]
        if not isinstance(line_width, Length):
            raise TypeError("Text layout must produce a line width")
        return measured_text_drawable(
            self.identity,
            bounds,
            replace(
                metadata,
                text_source=TextSource(
                    SourceIndex(self.text, self.boundaries),
                    plan.properties["text_geometry"],
                ),
            ),
            content_bounds,
            self.text,
            measured_text,
            line_width,
            gradient=self.gradient,
            is_slide_number=self.is_slide_number,
            place_rows=self.preserve_rows,
        )


@dataclass(frozen=True)
class ExpandedRectangle(ExpandedPrimitive):
    color: str = tracked_field()
    corner_radius: Length = field(default=Length(0), metadata={"tracked": True})
    stroke: str | None = field(default=None, metadata={"tracked": True})
    stroke_width: Length = field(default=Length(0), metadata={"tracked": True})
    dash: tuple[Length, ...] = field(default=(), metadata={"tracked": True})
    fill_opacity: float = field(default=1.0, metadata={"tracked": True})
    stroke_opacity: float = field(default=1.0, metadata={"tracked": True})
    line_cap: Literal["butt", "round", "square"] = field(
        default="butt", metadata={"tracked": True}
    )
    line_join: Literal["miter", "round", "bevel"] = field(
        default="miter", metadata={"tracked": True}
    )
    gradient: ResolvedLinearGradient | None = field(
        default=None, metadata={"tracked": True}
    )

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        effective_radius = Length(
            min(
                self.corner_radius.points,
                content_bounds.width.points / 2,
                content_bounds.height.points / 2,
            )
        )
        return DrawableRectangle(
            self.identity,
            bounds,
            metadata,
            content_bounds,
            self.color,
            effective_radius,
            self.stroke,
            self.stroke_width,
            self.dash,
            self.fill_opacity,
            self.stroke_opacity,
            self.line_cap,
            self.line_join,
            self.gradient,
        )


@dataclass(frozen=True)
class ExpandedDrawing(ExpandedPrimitive):
    element: CanvasEllipse | CanvasLine | CanvasPath = tracked_field()
    intrinsic_bounds: Bounds | None = None

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        context = plan.properties["canvas_context"]
        assert isinstance(context, CanvasContext)
        element = self.element
        local = self.intrinsic_bounds
        if isinstance(element, CanvasEllipse):
            element = replace(
                element,
                bounds=Bounds(
                    Length(0), Length(0), content_bounds.width, content_bounds.height
                ),
            )
            origin = Point(content_bounds.x, content_bounds.y)
        else:
            assert local is not None
            origin = Point(
                content_bounds.x - local.x + (content_bounds.width - local.width) / 2,
                content_bounds.y - local.y + (content_bounds.height - local.height) / 2,
            )
        return replace(
            element.make_drawable(self.identity, origin, context, metadata),
            bounds=bounds,
        )


@dataclass(frozen=True)
class ExpandedDivider(ExpandedPrimitive):
    stroke: Stroke = tracked_field()
    orientation: StackAxis | None = tracked_field()

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        context = plan.properties["canvas_context"]
        assert isinstance(context, CanvasContext)
        half = self.stroke.width / 2
        zero = Length(0)
        if plan.properties["orientation"] == "horizontal":
            start, end = Point(zero, half), Point(content_bounds.width, half)
        else:
            start, end = Point(half, zero), Point(half, content_bounds.height)
        line = CanvasLine(start, end, self.stroke)
        origin = Point(content_bounds.x, content_bounds.y)
        return replace(
            line.make_drawable(self.identity, origin, context, metadata), bounds=bounds
        )


@dataclass(frozen=True)
class ExpandedImage(ExpandedPrimitive):
    data: bytes = tracked_field()
    mime: str = tracked_field()
    intrinsic_pixels: tuple[int, int] = tracked_field()
    fit: Literal["contain", "cover"] = tracked_field()

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        return DrawableImage(
            self.identity,
            bounds,
            metadata,
            content_bounds,
            self.data,
            self.mime,
            self.intrinsic_pixels,
            self.fit,
        )


@dataclass(frozen=True)
class ExpandedConnector(ExpandedPrimitive):
    color: str = tracked_field()
    start_marker: Literal["none", "arrow"] = tracked_field()
    end_marker: Literal["none", "arrow"] = tracked_field()
    width: Length = tracked_field()
    dash: tuple[Length, ...] = tracked_field()
    opacity: float = tracked_field()
    line_cap: Literal["butt", "round", "square"] = tracked_field()
    line_join: Literal["miter", "round", "bevel"] = tracked_field()

    def make_drawable(
        self,
        plan: LayoutPlan,
        bounds: Bounds,
        content_bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        if plan.path is None:
            raise TypeError("Connector must be placed by an Annotated layout")
        collapsed = bounds.width == bounds.height == pt(0)
        geometry = ConnectorGeometry.from_route(plan.path, plan.cutouts.get(None, ()))
        if not geometry.visible_paths:
            return DrawableGroup(self.identity, bounds, metadata)
        return DrawableConnector(
            self.identity,
            bounds,
            metadata,
            geometry,
            self.color,
            "none" if collapsed else self.start_marker,
            "none" if collapsed else self.end_marker,
            self.width,
            self.dash,
            self.opacity,
            self.line_cap,
            self.line_join,
        )
