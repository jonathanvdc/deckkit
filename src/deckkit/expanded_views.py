"""Typed, resolved views ready for layout and drawable materialization."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol

from .animation import Animation, BuildChange, LocalAnimation, Transition
from .canvas import CanvasContext, CanvasElement, CanvasRenderer, Stroke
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
    DrawableMetadata,
    DrawableRectangle,
)
from .drawables.drawable import TextSource
from .drawables.rich_text import measured_text_drawable
from .effects import ResolvedShadow, resolve_shadow
from .geometry import ConnectorGeometry, PathGeometry, Point
from .identity import KeyScope, ViewIdentity
from .layout import ChildRole, Layout, LayoutResult, Placement, StackAxis
from .layout.policies.primitives import CanvasPayload, DividerPayload
from .measurement import StyledTextLine, TextFlow
from .paint import ResolvedLinearGradient
from .selection import SourceIndex
from .text_geometry import TextGeometry
from .units import Length, pt

if TYPE_CHECKING:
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
    hidden: bool = field(default=False, metadata={"tracked": True})
    opacity: float = field(default=1.0, metadata={"tracked": True})
    shadow: ResolvedShadow | None = field(default=None, metadata={"tracked": True})
    role: ChildRole = ChildRole.CONTENT
    grouped: bool = field(default=False, metadata={"tracked": True})


@dataclass(frozen=True)
class ExpandedView(ABC):
    """A resolved view occurrence with a concrete layout policy."""

    metadata: ExpandedMetadata
    layout: Layout
    _source: ExpandedView | None = field(
        default=None, init=False, repr=False, compare=False
    )

    @property
    def layout_source(self) -> ExpandedView:
        """The authored expansion, before any placement-dependent selections."""
        return self._source if self._source is not None else self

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

    def applying_selections(
        self, result: LayoutResult, *, hidden: bool = False
    ) -> ExpandedView:
        """Project one result onto the original tree, sharing unchanged subtrees."""
        source = self.layout_source
        selected = source
        if result._has_selections and isinstance(source, ExpandedContainer):
            selected = source._select_children(result)
        if hidden and not source.metadata.hidden:
            selected = replace(selected, metadata=replace(source.metadata, hidden=True))
        if selected is not source:
            # Link a new projection directly to the authored occurrence. Never
            # chain results across passes or retain measurement handles.
            object.__setattr__(selected, "_source", source)
        return selected

    def walk(self) -> Iterator[ExpandedView]:
        yield self
        for child in self.children:
            yield from child.walk()

    @abstractmethod
    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        raise RuntimeError("Deferred views must be resolved before layout")


@dataclass(frozen=True)
class ExpandedCanvas(ExpandedPrimitive):
    renderer: CanvasRenderer = tracked_field()

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        payload = placement.presentation_data(CanvasPayload)
        context, scene = payload.context, payload.scene
        origin = Point(bounds.x, bounds.y)

        def parts(element: CanvasElement) -> tuple[CanvasElement, ...]:
            key = element.key
            if key is None or key not in placement.exports.cutouts:
                return (element,)
            route = scene.anchors[key]
            if not isinstance(route, PathGeometry):
                raise TypeError("InlinePath requires a line or open polyline")
            runs = route.excluding(placement.exports.cutouts[key])
            if isinstance(element, CanvasLine):
                return tuple(
                    replace(
                        element,
                        start=r.points[0],
                        end=r.points[-1],
                    )
                    for r in runs
                )
            if isinstance(element, CanvasPath) and element.fill is None:
                return tuple(
                    replace(
                        element,
                        commands=(
                            MoveTo(r.points[0]),
                            *(LineTo(p) for p in r.points[1:]),
                        ),
                    )
                    for r in runs
                )
            raise ValueError("InlinePath requires an unfilled line or polyline")

        if placement.exports.cutouts.keys() - {e.key for e in scene.elements}:
            raise ValueError("InlinePath requires a painted Canvas element")

        def draw(index: int, element: CanvasElement, part: int) -> Drawable:
            if element.key is None:
                component = f"element:{index}"
            else:
                # A length-delimited key stays readable even when charts use
                # slashes. A longer key cannot impersonate a generated text
                # run or any other suffix appended to this component.
                component = f"named:{len(element.key)}/key:{element.key}"
                if element.key in placement.exports.cutouts:
                    component = f"fragment:{part}/{component}"
            drawable = element.make_drawable(
                f"{self.identity}/{component}",
                origin,
                context,
                metadata,
            )
            shadow = resolve_shadow(element.shadow, context.environment)
            if shadow is None:
                return drawable
            return replace(drawable, metadata=replace(drawable.metadata, shadow=shadow))

        drawables = tuple(
            draw(index, part, i)
            for index, element in enumerate(scene.elements)
            for i, part in enumerate(parts(element))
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

    def _select_children(self, result: LayoutResult) -> ExpandedContainer:
        decisions = {
            p.child.view_identity: p
            for p in result.placements
            if p.hidden or p.result._has_selections
        }

        def resolve(child: ExpandedView) -> ExpandedView:
            placement = decisions.get(child.view_identity)
            if placement is None:
                return child
            return child.applying_selections(placement.result, hidden=placement.hidden)

        children = tuple(map(resolve, self._children))
        if isinstance(self, ExpandedLayout):
            return replace(
                self,
                _children=children,
                alternatives=tuple(map(resolve, self.alternatives)),
                _selected=result.decisions.alternatives,
            )
        return replace(self, _children=children)

    @property
    def children(self) -> tuple[ExpandedView, ...]:
        return self._children

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        return DrawableGroup(self.identity, bounds, metadata, children)


class LayoutPresentation(Protocol):
    """Paint measured children in a container's local arrangement."""

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable: ...


@dataclass(frozen=True)
class ExpandedLayout(ExpandedContainer):
    spacing: Length | None = tracked_field()
    presentation: LayoutPresentation | None = tracked_field()
    alternatives: tuple[ExpandedView, ...] = ()

    _selected: tuple[ViewIdentity, ...] = ()

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        if self.presentation is not None:
            return self.presentation.make_drawable(
                placement, bounds, metadata, children
            )
        return super().make_drawable(placement, bounds, metadata, children)

    @property
    def children(self) -> tuple[ExpandedView, ...]:
        if not self._selected:
            return self._children
        options = {c.view_identity: c for c in self.alternatives}
        return self._children + tuple(options[key] for key in self._selected)

    @property
    def layout_children(self) -> tuple[ExpandedView, ...]:
        return self._children + self.alternatives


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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        geometry = placement.presentation_data(TextGeometry)
        return measured_text_drawable(
            self.identity,
            bounds,
            replace(
                metadata,
                text_source=TextSource(
                    SourceIndex(self.text, self.boundaries),
                    geometry,
                ),
            ),
            bounds,
            self.text,
            geometry.measured,
            geometry.measured.width,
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        effective_radius = Length(
            min(
                self.corner_radius.points,
                bounds.width.points / 2,
                bounds.height.points / 2,
            )
        )
        return DrawableRectangle(
            self.identity,
            bounds,
            metadata,
            bounds,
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        context = placement.presentation_data(CanvasContext)
        element = self.element
        local = self.intrinsic_bounds
        if isinstance(element, CanvasEllipse):
            element = replace(
                element,
                bounds=Bounds(Length(0), Length(0), bounds.width, bounds.height),
            )
            origin = Point(bounds.x, bounds.y)
        else:
            assert local is not None
            origin = Point(
                bounds.x - local.x + (bounds.width - local.width) / 2,
                bounds.y - local.y + (bounds.height - local.height) / 2,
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        payload = placement.presentation_data(DividerPayload)
        context = payload.context
        half = self.stroke.width / 2
        zero = Length(0)
        if payload.orientation == "horizontal":
            start, end = Point(zero, half), Point(bounds.width, half)
        else:
            start, end = Point(half, zero), Point(half, bounds.height)
        line = CanvasLine(start, end, self.stroke)
        origin = Point(bounds.x, bounds.y)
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        return DrawableImage(
            self.identity,
            bounds,
            metadata,
            bounds,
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
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        if placement.exports.path is None:
            raise TypeError("Connector must be placed by an Annotated layout")
        collapsed = bounds.width == bounds.height == pt(0)
        geometry = ConnectorGeometry.from_route(
            placement.exports.path, placement.exports.cutouts.get(None, ())
        )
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
