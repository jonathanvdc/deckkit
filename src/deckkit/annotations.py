"""Anchor-relative annotations resolved after their content has been measured."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Literal, Protocol, runtime_checkable

from ._path_labels import AutoPathLabel, BesidePath, InlinePath, PathPlacement
from ._routing import (
    ConnectorRoute,
    Endpoint,
    Orthogonal,
    Route,
    RoutingContext,
    Straight,
    router,
)
from .canvas import Stroke
from .context import Context
from .drawables.connector import DEFAULT_CONNECTOR_WIDTH
from .expanded_views import ExpandedConnector, ExpandedMetadata
from .geometry import (
    PathGeometry,
    Point,
    RelativePoint,
    SegmentSelector,
    _validate_position,
)
from .identity import ViewIdentity
from .layout import ExportedAnchor
from .layouts import AnnotatedLayout, ConnectorLayout
from .layouts.annotations import (
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from .theme import Color, ColorStyle, PrimaryColor
from .units import Length, pt, require_length
from .views.layout_view import LayoutView
from .views.primitive_view import PrimitiveView
from .views.view import View, _as_view

__all__ = [
    "Anchor",
    "Annotated",
    "Annotation",
    "AnnotationLayer",
    "AutoPathLabel",
    "BesidePath",
    "Connector",
    "ConnectorRoute",
    "Endpoint",
    "InlinePath",
    "Label",
    "Orthogonal",
    "PathAnchor",
    "Polyline",
    "RoutingContext",
    "Straight",
    "WaypointRoute",
]


@dataclass(frozen=True)
class Anchor:
    target: str
    position: RelativePoint = RelativePoint.center
    offset_x: Length = pt(0)
    offset_y: Length = pt(0)
    exported: str | None = None

    def __post_init__(self) -> None:
        if not self.target:
            raise ValueError("Anchor target must not be empty")
        if self.exported is not None and not self.exported:
            raise ValueError("Exported anchor name must not be empty")
        require_length(self.offset_x)
        require_length(self.offset_y)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        owner = lookup(self.target)
        return ResolvedAnchor(
            ExportedAnchor(owner, self.exported)
            if self.exported is not None
            else owner,
            self.position,
            self.offset_x,
            self.offset_y,
        )

    @classmethod
    def descendant(
        cls,
        owner: str,
        name: str,
        position: RelativePoint = RelativePoint.center,
        *,
        offset_x: Length = pt(0),
        offset_y: Length = pt(0),
    ) -> Anchor:
        """Target named geometry exported by a keyed descendant layout."""
        return cls(owner, position, offset_x, offset_y, name)


@dataclass(frozen=True)
class PathAnchor:
    """Select a point on the measured route of a keyed view."""

    target: str | int
    at: float | Length = 0.5
    segment: SegmentSelector | None = None
    exported: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target, (str, int)) or self.target == "":
            raise ValueError("PathAnchor requires a nonempty key")
        if self.exported == "":
            raise ValueError("Exported anchor name must not be empty")
        _validate_position(self.at, self.segment)

    @classmethod
    def descendant(
        cls,
        owner: str | int,
        name: str,
        at: float | Length = 0.5,
        *,
        segment: SegmentSelector | None = None,
    ) -> PathAnchor:
        """Sample a named path exported by a descendant layout or Canvas."""
        return cls(owner, at, segment, name)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedPathAnchor:
        owner = lookup(str(self.target))
        return ResolvedPathAnchor(
            ExportedAnchor(owner, self.exported)
            if self.exported is not None
            else owner,
            self.at,
            self.segment,
        )


@runtime_checkable
class WaypointRoute(ConnectorRoute, Protocol):
    """A router that declares additional dependencies for layout to resolve."""

    @property
    def waypoints(self) -> tuple[Point | Anchor | PathAnchor, ...]: ...


@dataclass(frozen=True, init=False)
class Polyline:
    """Travel via content-relative points or measured anchors in order."""

    waypoints: tuple[Point | Anchor | PathAnchor, ...]

    def __init__(self, *waypoints: Point | Anchor | PathAnchor) -> None:
        if not waypoints:
            raise ValueError("Polyline requires at least one waypoint")
        if not all(isinstance(p, (Point, Anchor, PathAnchor)) for p in waypoints):
            raise TypeError("Polyline waypoints must be Points, Anchors or PathAnchors")
        object.__setattr__(self, "waypoints", waypoints)

    def route(self, context: RoutingContext) -> PathGeometry:
        return context.via(*context.waypoints)


AnnotationLayer = Literal["background", "foreground"]


def _validate_layer(layer: AnnotationLayer) -> None:
    if layer not in ("background", "foreground"):
        raise ValueError("Annotation layer must be 'background' or 'foreground'")


class Annotation(ABC):
    layer: AnnotationLayer = "foreground"

    @property
    @abstractmethod
    def view(self) -> View:
        raise NotImplementedError

    @abstractmethod
    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnnotation:
        raise NotImplementedError


@dataclass(frozen=True)
class _Connector(PrimitiveView):
    start_cap: Literal["none", "arrow"]
    end_cap: Literal["none", "arrow"]
    stroke: Stroke

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedConnector:
        style = self.stroke.style
        color = style if isinstance(style, Color) else context.environment[style]
        return ExpandedConnector(
            metadata,
            ConnectorLayout(),
            color.hex,
            self.start_cap,
            self.end_cap,
            self.stroke.width,
            self.stroke.dash,
            self.stroke.opacity,
            self.stroke.line_cap,
            self.stroke.line_join,
        )


@dataclass(frozen=True)
class Connector(Annotation):
    """An anchor-to-anchor line. An explicit stroke overrides the default 2 pt style."""

    start: Anchor | PathAnchor | str
    end: Anchor | PathAnchor | str
    start_cap: Literal["none", "arrow"] = "none"
    end_cap: Literal["none", "arrow"] = "arrow"
    style: ColorStyle = PrimaryColor
    stroke: Stroke | None = None
    route: Route = "straight"
    gap: Length = pt(0)
    key: str | int | None = None
    visible: bool = True
    layer: AnnotationLayer = "foreground"

    def __post_init__(self) -> None:
        _validate_layer(self.layer)
        if not isinstance(self.visible, bool):
            raise TypeError("Connector visible must be a boolean")
        if self.key is not None and not isinstance(self.key, (str, int)):
            raise TypeError("Connector key must be a string or integer")
        if self.key == "":
            raise ValueError("Connector key must not be empty")
        for endpoint in (self.start, self.end):
            if not isinstance(endpoint, (str, Anchor, PathAnchor)):
                raise TypeError(
                    "Connector endpoints must be keys, Anchors or PathAnchors"
                )
            if endpoint == "":
                raise ValueError("Connector key must not be empty")
        require_length(self.gap)
        if self.gap < pt(0):
            raise ValueError("Connector gap must be nonnegative")
        router(self.route)

    @property
    def view(self) -> View:
        stroke = self.stroke
        if stroke is None:
            stroke = Stroke(style=self.style, width=DEFAULT_CONNECTOR_WIDTH)
        view = _Connector(self.start_cap, self.end_cap, stroke)
        if self.key is not None:
            view = view.key(self.key)
        return view.hidden(when=not self.visible)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedConnector:
        def resolve_endpoint(
            endpoint: Anchor | PathAnchor | str,
        ) -> ResolvedAnchor | ResolvedPathAnchor:
            if isinstance(endpoint, str):
                return ResolvedAnchor(lookup(endpoint), None, pt(0), pt(0))
            return endpoint.resolve(lookup)

        strategy = router(self.route)
        waypoints = strategy.waypoints if isinstance(strategy, WaypointRoute) else ()
        return ResolvedConnector(
            resolve_endpoint(self.start),
            resolve_endpoint(self.end),
            strategy,
            self.gap,
            tuple(p if isinstance(p, Point) else p.resolve(lookup) for p in waypoints),
        )


@dataclass(frozen=True, init=False)
class Label(Annotation):
    anchor: Anchor | PathAnchor
    content: View
    alignment: RelativePoint = RelativePoint.center
    placement: PathPlacement | None = None
    rotation: Literal["tangent"] | None = None
    layer: AnnotationLayer = "foreground"

    def __init__(
        self,
        anchor: Anchor | PathAnchor,
        content: str | View,
        alignment: RelativePoint = RelativePoint.center,
        *,
        layer: AnnotationLayer = "foreground",
        placement: PathPlacement | None = None,
        rotation: Literal["tangent"] | None = None,
    ) -> None:
        _validate_layer(layer)
        if rotation is not None and (
            rotation != "tangent" or not isinstance(anchor, PathAnchor)
        ):
            raise ValueError(
                "Label rotation requires a PathAnchor and rotation='tangent'"
            )
        object.__setattr__(self, "rotation", rotation)
        if placement is not None:
            if not isinstance(placement, (BesidePath, AutoPathLabel, InlinePath)):
                raise TypeError("Expected a path label placement")
            if not isinstance(anchor, PathAnchor):
                raise TypeError("Path placement requires a PathAnchor")
            if alignment != RelativePoint.center:
                raise ValueError("Path placement determines alignment")
        object.__setattr__(self, "placement", placement)
        object.__setattr__(self, "layer", layer)
        object.__setattr__(self, "anchor", anchor)
        object.__setattr__(self, "content", _as_view(content, "Label.content"))
        object.__setattr__(self, "alignment", alignment)

    @property
    def view(self) -> View:
        return self.content

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedLabel:
        return ResolvedLabel(
            self.anchor.resolve(lookup),
            self.alignment,
            self.placement,
            self.rotation == "tangent",
        )


@dataclass(frozen=True, init=False)
class Annotated(LayoutView):
    annotations: tuple[Annotation, ...]

    def __init__(self, content: str | View, *annotations: Annotation) -> None:
        if not all(isinstance(annotation, Annotation) for annotation in annotations):
            raise TypeError("Annotated annotations must inherit Annotation")
        object.__setattr__(self, "annotations", tuple(annotations))
        super().__init__(
            _as_view(content, "Annotated.content"),
            *(annotation.view for annotation in annotations),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> AnnotatedLayout:
        return AnnotatedLayout(
            tuple(a.resolve(lookup) for a in self.annotations),
            background_indices=frozenset(
                i
                for i, annotation in enumerate(self.annotations)
                if annotation.layer == "background"
            ),
        )
