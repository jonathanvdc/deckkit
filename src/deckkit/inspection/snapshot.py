"""Detached, immutable geometry for the placements of one compiled state."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from typing import TYPE_CHECKING, Literal, overload

from .._matching import TreeIndex
from ..drawables import Drawable, DrawableText
from ..drawables.drawable import TextSource
from ..drawables.geometry import drawing_elements
from ..drawables.math import DrawableMath
from ..fitting import FitDecision
from ..fonts import Font, ResolvedFont
from ..geometry import Bounds, Point, RelativePoint, Transform
from ..identity import DrawableIdentity, KeyScope, ViewIdentity
from ..layout import (
    AxisSet,
    ChildRole,
    ConstraintFailure,
    FitSummary,
    Layout,
    LayoutDecisions,
    LayoutViolation,
    ProposedSize,
    ResolvedGeometry,
    ResolvedPlacement,
)
from ..layout.evidence import MeasurementRequest
from ..layout.provenance import SizeDerivation
from ..spatial import Interference
from ..units import Length
from ._explanation import explain
from .queries import LayoutQuery, LayoutRoot, root_selector
from .trace import MeasurementTrace

if TYPE_CHECKING:
    from ..views import View


Space = Literal["slide", "parent", "local"]
BoundsKind = Literal["allocation", "visible", "fitting"]


@dataclass(frozen=True)
class FontSizeSample:
    """Point size of one emitted text component, independent of content and face."""

    identity: DrawableIdentity
    size: Length


@dataclass(frozen=True)
class FontSample(FontSizeSample):
    """An emitted component or role-specific measured fragment after fallback."""

    requested: Font
    resolved: ResolvedFont
    text: str
    text_role: str | None = None
    glyph_sizes: tuple[Length, ...] = ()

    def __post_init__(self) -> None:
        if not self.glyph_sizes:
            object.__setattr__(self, "glyph_sizes", (self.size,))


def _role_samples(
    identity: DrawableIdentity, source: TextSource
) -> Iterator[FontSample]:
    """Split only the evidence at role boundaries. Keep shaping intact."""
    if not source.roles:
        return
    for line in source.measured.lines:
        for run in line.reflow_runs():
            characters = (
                (source.roles[end - 1], c)
                for end, c in zip(run.source_offsets, run.text)
            )
            for role, group in groupby(characters, lambda pair: pair[0]):
                if role is not None:
                    yield FontSample(
                        identity,
                        run.glyph_size,
                        run.requested_font,
                        run.font,
                        "".join(c for _, c in group),
                        role,
                    )


@dataclass(frozen=True)
class LayoutNode(ResolvedGeometry, LayoutQuery):
    """One placement. Geometry and exports are local, derived bounds are on the slide."""

    identity: ViewIdentity
    key: str | None
    scope: KeyScope
    tags: frozenset[str]
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize | None
    local_transform: Transform
    measurement: MeasurementRequest | None
    decisions: LayoutDecisions
    fonts: tuple[FontSample, ...]
    role_fonts: tuple[FontSample, ...]
    violations: tuple[LayoutViolation, ...]
    overflow: AxisSet
    local_overflow: AxisSet
    contributes_to_fit: bool
    interference: Interference | None
    children: tuple[LayoutNode, ...]

    @cached_property
    def _font_index(self) -> dict[DrawableIdentity, list[FontSample]]:
        index: dict[DrawableIdentity, list[FontSample]] = {}
        for sample in (*self.fonts, *self.role_fonts):
            index.setdefault(sample.identity, []).append(sample)
        return index

    def owns_font_sample(self, sample: FontSample) -> bool:
        """Check exact scene membership even for repeated components."""
        return any(run is sample for run in self._font_index.get(sample.identity, ()))

    @cached_property
    def fit(self) -> FitDecision[object] | None:
        fit = self.measurement.result.fit if self.measurement else None
        return fit.bound(self.proposal.binding) if fit and self.proposal else fit

    @cached_property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        """Failures in this placement against its actual proposal."""
        return (
            self.measurement.assess(self.proposal, measured=self.proposal).constraints
            if self.measurement and self.proposal
            else ()
        )

    @cached_property
    def local_constraints(self) -> tuple[ConstraintFailure, ...]:
        """Failures introduced here, including measurements without a placement."""
        if self.measurement is None or self.proposal is None:
            return ()
        if not self.overflow or not self.children:
            return self.constraints
        local = FitSummary(self.identity, self.geometry, self.violations)
        return local.assess(self.proposal).constraints

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    def explain(self) -> str:
        """Describe local geometry and any recorded sizing and fitting decisions."""
        return explain(self)

    def transform_in(self, space: Space) -> Transform:
        if space == "slide":
            return self.transform
        if space == "parent":
            return self.local_transform
        if space == "local":
            return Transform()
        raise ValueError(f"Unknown coordinate space {space!r}")

    @overload
    def bounds_in(
        self,
        space: Space = "slide",
        *,
        kind: Literal["allocation", "fitting"] = "allocation",
    ) -> Bounds: ...

    @overload
    def bounds_in(
        self, space: Space = "slide", *, kind: BoundsKind
    ) -> Bounds | None: ...

    def bounds_in(
        self, space: Space = "slide", *, kind: BoundsKind = "allocation"
    ) -> Bounds | None:
        transform = self.transform_in(space)
        if kind == "allocation":
            return transform.bounds(self.geometry.bounds)
        if kind == "fitting":
            return transform.bounds(self.geometry.fitting_bounds)
        if kind == "visible":
            if self.hidden:
                return None
            area = self.exports.attachment
            return (
                area.visible_in(transform)
                if area is not None
                else transform.bounds(self.geometry.bounds)
            )
        raise ValueError(f"Unknown bounds kind {kind!r}")

    def position(
        self, anchor: RelativePoint = RelativePoint.top_left, *, space: Space = "slide"
    ) -> Point:
        """The indicated point on the axis-aligned allocation in the given space."""
        return self.transform_in(space).bounds(self.geometry.bounds).point_at(anchor)

    def walk(self) -> Iterator[LayoutNode]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(frozen=True)
class LayoutSnapshot(LayoutQuery):
    canvas: Bounds
    root: LayoutNode
    trace: MeasurementTrace | None = None

    def walk(self) -> Iterator[LayoutNode]:
        return self.root.walk()

    @cached_property
    def _index(self) -> TreeIndex[ViewIdentity, LayoutNode]:
        return TreeIndex(self.root, lambda n: n.identity, lambda n: n.children)

    def subtree(self, root: LayoutRoot) -> LayoutNode:
        """Resolve one root in this snapshot, checking ownership of supplied nodes."""
        if isinstance(root, LayoutNode):
            self.require_member(root)
            return root
        if isinstance(root, ViewIdentity):
            return self.lookup(root)
        return self.find(root_selector(root))

    def explain(self, root: LayoutRoot | None = None) -> str:
        """Describe a placement and its nested work in this build's trace."""
        return explain(self.root if root is None else self.subtree(root), self)

    def get(self, identity: ViewIdentity) -> LayoutNode | None:
        return self._index.nodes.get(identity)

    def lookup(self, identity: ViewIdentity) -> LayoutNode:
        try:
            return self._index.nodes[identity]
        except KeyError:
            raise LookupError(f"No placement for {identity}") from None

    def parent_identity(self, node: LayoutNode) -> ViewIdentity | None:
        self.require_member(node)
        return self._index.parents[node.identity]

    def parent(self, node: LayoutNode) -> LayoutNode | None:
        """The actual enclosing placement, including when a key bypasses a wrapper."""
        identity = self.parent_identity(node)
        return self.lookup(identity) if identity is not None else None

    def require_member(self, node: LayoutNode) -> None:
        if self._index.nodes.get(node.identity) is not node:
            raise ValueError("Layout node must belong to the selected scene")


def capture(
    root: ResolvedPlacement,
    canvas: Drawable,
    trace: MeasurementTrace | None = None,
) -> LayoutSnapshot:
    """Only visit placed children. Never store plans, handles or policy payloads."""

    fonts: dict[ViewIdentity, list[FontSample]] = {}
    role_fonts: dict[ViewIdentity, list[FontSample]] = {}
    for element in drawing_elements(canvas):
        d = element.drawable
        if (
            element.visible
            and element.owner is not None
            and isinstance(d, DrawableMath)
        ):
            sample = FontSample(
                element.identity,
                d.geometry.size,
                d.requested_font,
                d.geometry.font,
                d.text,
                "math",
                d.geometry.glyph_sizes,
            )
            fonts.setdefault(element.owner, []).append(sample)
            role_fonts.setdefault(element.owner, []).append(sample)
        source = d.metadata.text_source
        if (
            element.include_in_bounds
            and element.owner is not None
            and source is not None
            and source.roles
        ):
            role_fonts.setdefault(element.owner, []).extend(
                _role_samples(element.identity, source)
            )
        if (
            element.visible
            and element.owner is not None
            and isinstance(d, DrawableText)
            and d.text.strip()
        ):
            fonts.setdefault(element.owner, []).append(
                FontSample(
                    element.identity, d.font_size, d.requested_font, d.font, d.text
                )
            )

    def visit(resolved: ResolvedPlacement) -> LayoutNode:
        item = resolved.occurrence
        placement = resolved.placement
        result = placement.result
        return LayoutNode(
            identity=item.identity,
            key=item.key,
            scope=item.scope,
            tags=item.tags,
            view_type=item.view_type,
            layout_type=item.layout_type,
            role=item.role,
            proposal=resolved.proposal,
            measurement=resolved.request,
            local_transform=placement.transform,
            decisions=result.decisions.detached(),
            fonts=tuple(fonts.get(item.identity, ())),
            role_fonts=tuple(role_fonts.get(item.identity, ())),
            geometry=resolved.geometry,
            violations=resolved.violations,
            overflow=result.overflow,
            local_overflow=result.local_overflow,
            transform=resolved.transform,
            anchors_available=resolved.anchors_available,
            obstacle=resolved.obstacle,
            exports=resolved.exports,
            hidden=resolved.hidden,
            contributes_to_fit=placement.contributes_to_fit,
            interference=placement.interference,
            children=tuple(visit(p) for p in resolved.children),
        )

    return LayoutSnapshot(canvas.bounds, visit(root), trace)


def distinct_font_sizes(node: LayoutNode) -> tuple[Length, ...]:
    """An explicit aggregate, insensitive to which run uses which size."""
    return tuple(
        sorted({size for font in node.font_samples() for size in font.glyph_sizes})
    )
