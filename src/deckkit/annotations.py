"""Anchor-relative annotations resolved after their content has been measured."""

from __future__ import annotations

from abc import ABC, abstractmethod
from copy import copy
from dataclasses import dataclass, field
from typing import Callable, Literal, Protocol, runtime_checkable

from typing_extensions import Self

from ._channels import Bracket, Channel, OuterChannel
from ._label_placement import Beside
from ._path_labels import BesidePath, InlinePath, PathPlacement
from ._routing import (
    ConnectorRoute,
    Endpoint,
    GroupedRoute,
    LabelAwareRoute,
    Orthogonal,
    Route,
    RoutingContext,
    Straight,
    router,
)
from ._tags import tag_set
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
from .layout.policies import AnnotatedLayout, ConnectorLayout
from .layout.policies.annotations import (
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from .theme import Color, ColorStyle, PrimaryColor
from .tokens import DesignToken
from .units import Length, pt, require_length
from .views.layout_view import LayoutView
from .views.primitive_view import PrimitiveView
from .views.view import View, _as_view

__all__ = [
    "Anchor",
    "AnchorReference",
    "Annotated",
    "Annotation",
    "AnnotationLayer",
    "Beside",
    "BesidePath",
    "Bracket",
    "Channel",
    "Connector",
    "ConnectorRoute",
    "EdgeEndpoint",
    "Endpoint",
    "GroupedRoute",
    "InlinePath",
    "Label",
    "LabelAwareRoute",
    "Orthogonal",
    "OuterChannel",
    "PathAnchor",
    "Polyline",
    "RoutingContext",
    "Straight",
    "WaypointRoute",
]


def _validate_key(key: str | int) -> None:
    if not isinstance(key, (str, int)):
        raise TypeError("Annotation key must be a string or integer")
    if key == "":
        raise ValueError("Annotation key must not be empty")


class AnchorReference(ABC):
    """An attachment resolved against the local annotation scope."""

    @abstractmethod
    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor: ...


@dataclass(frozen=True)
class Anchor(AnchorReference):
    target: str | int
    position: RelativePoint = RelativePoint.center
    offset_x: Length = pt(0)
    offset_y: Length = pt(0)
    exported: str | None = None

    def __post_init__(self) -> None:
        _validate_key(self.target)
        if self.exported is not None and not self.exported:
            raise ValueError("Exported anchor name must not be empty")
        require_length(self.offset_x)
        require_length(self.offset_y)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        owner = lookup(str(self.target))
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
        owner: str | int,
        name: str,
        position: RelativePoint = RelativePoint.center,
        *,
        offset_x: Length = pt(0),
        offset_y: Length = pt(0),
    ) -> Anchor:
        """Target named geometry exported by a keyed descendant layout."""
        return cls(owner, position, offset_x, offset_y, name)


@dataclass(frozen=True)
class EdgeEndpoint(AnchorReference):
    """Select one resolved attachment of a keyed edge or connector, before its gap."""

    edge: str | int
    end: Literal["start", "end"]
    offset_x: Length = pt(0)
    offset_y: Length = pt(0)

    def __post_init__(self) -> None:
        _validate_key(self.edge)
        if self.end not in ("start", "end"):
            raise ValueError("Edge endpoint must be 'start' or 'end'")
        require_length(self.offset_x)
        require_length(self.offset_y)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        return ResolvedAnchor(
            ExportedAnchor(lookup(str(self.edge)), self.end),
            RelativePoint.center,
            self.offset_x,
            self.offset_y,
        )


@dataclass(frozen=True)
class PathAnchor:
    """Select a point on the measured route of a keyed view."""

    target: str | int
    at: float | Length = 0.5
    segment: SegmentSelector | None = None
    exported: str | None = None

    def __post_init__(self) -> None:
        _validate_key(self.target)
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
    def waypoints(self) -> tuple[Point | AnchorReference | PathAnchor, ...]: ...


@dataclass(frozen=True, init=False)
class Polyline:
    """Travel via content-relative points or measured anchors in order."""

    waypoints: tuple[Point | AnchorReference | PathAnchor, ...]

    def __init__(self, *waypoints: Point | AnchorReference | PathAnchor) -> None:
        if not waypoints:
            raise ValueError("Polyline requires at least one waypoint")
        if not all(
            isinstance(p, (Point, AnchorReference, PathAnchor)) for p in waypoints
        ):
            raise TypeError("Polyline waypoints must be Points, Anchors or PathAnchors")
        object.__setattr__(self, "waypoints", waypoints)

    def route(self, context: RoutingContext) -> PathGeometry:
        return context.via(*context.waypoints)


AnnotationLayer = Literal["background", "foreground"]


def _validate_annotation(
    layer: AnnotationLayer, key: str | int | None, visible: bool | None
) -> None:
    if key is not None:
        _validate_key(key)
    if visible is not None and not isinstance(visible, bool):
        raise TypeError("Annotation visible must be a boolean or None")
    if layer not in ("background", "foreground"):
        raise ValueError("Annotation layer must be 'background' or 'foreground'")


class Annotation(ABC):
    layer: AnnotationLayer = "foreground"
    key: str | int | None = None
    visible: bool | None = None

    tags: frozenset[str] = frozenset()

    def tag(self, name: str, *others: str) -> Self:
        """Add inspection tags to the annotation's placement."""
        result = copy(self)
        object.__setattr__(result, "tags", self.tags | tag_set((name, *others)))
        return result

    def _apply_modifiers(self, view: View) -> View:
        if self.tags:
            view = view._with(("tags", self.tags))
        if self.key is not None:
            view = view.key(self.key)
        return view.hidden(when=self.visible is False)

    @property
    @abstractmethod
    def view(self) -> View:
        raise NotImplementedError

    @abstractmethod
    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnnotation:
        raise NotImplementedError


@dataclass(frozen=True)
class _Connector(PrimitiveView):
    start_marker: Literal["none", "arrow"]
    end_marker: Literal["none", "arrow"]
    stroke: Stroke

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedConnector:
        style = self.stroke.style
        color = style if isinstance(style, Color) else context.environment[style]
        return ExpandedConnector(
            metadata,
            ConnectorLayout(),
            color.hex,
            self.start_marker,
            self.end_marker,
            self.stroke.width,
            self.stroke.dash,
            self.stroke.opacity,
            self.stroke.line_cap,
            self.stroke.line_join,
        )


@dataclass(frozen=True)
class Connector(Annotation):
    """An anchor-to-anchor line. An explicit stroke overrides the default 2 pt style."""

    start: AnchorReference | PathAnchor | str | int
    end: AnchorReference | PathAnchor | str | int
    start_marker: Literal["none", "arrow"] = "none"
    end_marker: Literal["none", "arrow"] = "arrow"
    stroke: Stroke | ColorStyle = PrimaryColor
    route: Route = "straight"
    gap: Length = pt(0)
    key: str | int | None = None
    visible: bool | None = None
    layer: AnnotationLayer = "foreground"
    tags: frozenset[str] = field(default_factory=frozenset, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "tags", tag_set(self.tags))
        _validate_annotation(self.layer, self.key, self.visible)
        if not isinstance(self.stroke, (Stroke, Color, DesignToken)):
            raise TypeError("Connector stroke must be a Stroke, color or color token")
        for marker in (self.start_marker, self.end_marker):
            if marker not in ("none", "arrow"):
                raise ValueError("Unknown connector marker")
        for endpoint in (self.start, self.end):
            if not isinstance(endpoint, (AnchorReference, PathAnchor)):
                _validate_key(endpoint)
        require_length(self.gap)
        if self.gap < pt(0):
            raise ValueError("Connector gap must be nonnegative")
        router(self.route)

    @property
    def view(self) -> View:
        stroke = self.stroke
        if not isinstance(stroke, Stroke):
            stroke = Stroke(style=stroke, width=DEFAULT_CONNECTOR_WIDTH)
        return self._apply_modifiers(
            _Connector(self.start_marker, self.end_marker, stroke)
        )

    def _resolve_endpoint(
        self,
        endpoint: AnchorReference | PathAnchor | str | int,
        lookup: Callable[[str], ViewIdentity],
    ) -> ResolvedAnchor | ResolvedPathAnchor:
        if isinstance(endpoint, (str, int)):
            return ResolvedAnchor(lookup(str(endpoint)), None, pt(0), pt(0))
        return endpoint.resolve(lookup)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedConnector:
        strategy = router(self.route)
        waypoints = strategy.waypoints if isinstance(strategy, WaypointRoute) else ()
        return ResolvedConnector(
            self._resolve_endpoint(self.start, lookup),
            self._resolve_endpoint(self.end, lookup),
            strategy,
            self.gap,
            tuple(p if isinstance(p, Point) else p.resolve(lookup) for p in waypoints),
            inherit_visibility=self.visible is None,
        )


@dataclass(frozen=True, init=False)
class Label(Annotation):
    anchor: AnchorReference | PathAnchor
    content: View
    alignment: RelativePoint = RelativePoint.center
    placement: Beside | PathPlacement | None = None
    rotation: Literal["tangent"] | None = None
    priority: int = 0
    contributes_to_fit: bool = False
    leader: Stroke | None = None
    layer: AnnotationLayer = "foreground"
    key: str | int | None = None
    visible: bool | None = None
    tags: frozenset[str] = field(default_factory=frozenset, compare=False)

    def __init__(
        self,
        anchor: AnchorReference | PathAnchor,
        content: str | View,
        alignment: RelativePoint = RelativePoint.center,
        *,
        layer: AnnotationLayer = "foreground",
        key: str | int | None = None,
        visible: bool | None = None,
        placement: Beside | PathPlacement | None = None,
        rotation: Literal["tangent"] | None = None,
        priority: int = 0,
        contributes_to_fit: bool = False,
        leader: Stroke | None = None,
        tags: frozenset[str] = frozenset(),
    ) -> None:
        object.__setattr__(self, "tags", tag_set(tags))
        _validate_annotation(layer, key, visible)
        if type(priority) is not int:
            raise TypeError("Label priority must be an integer")
        if not isinstance(contributes_to_fit, bool):
            raise TypeError("contributes_to_fit must be a boolean")
        if leader is not None and not isinstance(leader, Stroke):
            raise TypeError("Label leader must be a Stroke")
        if leader is not None and isinstance(placement, InlinePath):
            raise ValueError("Inline labels cannot have a leader")
        object.__setattr__(self, "leader", leader)
        object.__setattr__(self, "priority", priority)
        object.__setattr__(self, "contributes_to_fit", contributes_to_fit)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "visible", visible)
        if rotation is not None and (
            rotation != "tangent" or not isinstance(anchor, PathAnchor)
        ):
            raise ValueError(
                "Label rotation requires a PathAnchor and rotation='tangent'"
            )
        object.__setattr__(self, "rotation", rotation)
        if placement is not None:
            if isinstance(placement, Beside):
                if isinstance(anchor, PathAnchor):
                    raise TypeError("Use BesidePath for a PathAnchor")
            elif isinstance(placement, (BesidePath, InlinePath)):
                if not isinstance(anchor, PathAnchor):
                    raise TypeError("Path placement requires a PathAnchor")
            else:
                raise TypeError("Expected a label placement")
            if alignment != RelativePoint.center:
                raise ValueError("Label placement determines alignment")
        object.__setattr__(self, "placement", placement)
        object.__setattr__(self, "layer", layer)
        object.__setattr__(self, "anchor", anchor)
        object.__setattr__(self, "content", _as_view(content, "Label.content"))
        object.__setattr__(self, "alignment", alignment)

    @property
    def view(self) -> View:
        return self._apply_modifiers(self.content)

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedLabel:
        return ResolvedLabel(
            self.anchor.resolve(lookup),
            self.alignment,
            self.placement,
            self.rotation == "tangent",
            inherit_visibility=self.visible is None,
            priority=self.priority,
            contributes_to_fit=self.contributes_to_fit,
            leader=self.leader is not None,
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
            *(
                _Connector("none", "none", a.leader)
                for a in annotations
                if isinstance(a, Label) and a.leader is not None
            ),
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
