"""Measure annotation layers against content and publish their final geometry."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from ...._path_labels import InlinePath
from ....drawables import Bounds
from ....geometry import OrientedBounds
from ....identity import ViewIdentity
from ....units import pt
from ... import (
    AnchorGeometry,
    AnchorTarget,
    Arrangement,
    ExportedAnchor,
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutPlan,
    LayoutResult,
    LayoutValues,
    Measurement,
    PathCutouts,
    Placement,
    PlacementLayer,
    ProposedSize,
)
from ._plans import ResolvedAnnotation, ResolvedLabel, ResolvedPathAnchor
from ._schedule import place_annotations
from ._scope import LABELS, AnchorScope, LabelFrames


@dataclass(frozen=True)
class AnnotatedLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    annotations: tuple[ResolvedAnnotation, ...]
    background_indices: frozenset[int] = frozenset()

    def _measure_content(
        self,
        content: LayoutChild,
        proposal: ProposedSize,
        annotations: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> Measurement:
        """Allow the content policy to account for intrinsic annotation sizes."""
        return content.measure(proposal)

    def _annotations_for(
        self, main: LayoutResult, bounds: Mapping[AnchorTarget, AnchorGeometry]
    ) -> tuple[ResolvedAnnotation, ...]:
        """Allow layouts to supply geometry after measuring the content."""
        return self.annotations

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        content_child, *annotation_children = children
        main = self._measure_content(
            content_child, proposal, annotation_children, context
        )
        anchors = AnchorScope()
        content = main.place()
        anchors.collect(content)
        container = Bounds(pt(0), pt(0), main.width, main.height)
        bounds = anchors.context(container).bounds
        declared = self._annotations_for(main.result, bounds)
        plans = _with_leaders(declared, annotation_children)
        placements = place_annotations(plans, annotation_children, anchors, container)
        return self._assemble(
            content, tuple(zip(plans, placements)), len(declared), bounds
        )

    def _assemble(
        self,
        content: Placement,
        placed: Sequence[tuple[ResolvedAnnotation, Placement]],
        authored: int,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
    ) -> LayoutPlan:
        """Restore declaration order within each layer, keeping leaders behind content."""
        background: list[Placement] = []
        foreground: list[Placement] = []
        labels = set()
        for index, (annotation, item) in enumerate(placed):
            behind = index >= authored or index in self.background_indices
            layer = background if behind else foreground
            if isinstance(annotation, ResolvedLabel):
                labels.add(item.child.view_identity)
            include = (
                isinstance(annotation, ResolvedLabel) and annotation.contributes_to_fit
            )
            layer.append(replace(item, contributes_to_fit=include))

        placements = [*background, content, *foreground]
        decorations = _cutouts(placed, bounds)
        if decorations:
            placements = [p.decorating_subtree(decorations) for p in placements]
        arrangement = Arrangement.normalized(placements)
        return LayoutPlan(
            arrangement.geometry,
            arrangement.placements,
            values=LayoutValues().with_value(LABELS, LabelFrames(frozenset(labels))),
        )


def _with_leaders(
    declared: tuple[ResolvedAnnotation, ...], children: Sequence[LayoutChild]
) -> tuple[ResolvedAnnotation, ...]:
    # Extra leader children follow the authored ones so they never shift
    # a label's slot or need a synthetic authored key.
    leaders = tuple(
        a.leader_to(c.view_identity)
        for a, c in zip(declared, children)
        if isinstance(a, ResolvedLabel) and a.leader
    )
    annotations = (*declared, *leaders)
    if len(children) != len(annotations):
        raise ValueError("Annotated child and annotation counts differ")
    return annotations


def _cutouts(
    placed: Sequence[tuple[ResolvedAnnotation, Placement]],
    bounds: Mapping[AnchorTarget, AnchorGeometry],
) -> PlacementLayer | None:
    # Clip paint only after all dependents have sampled the complete route.
    cutouts: dict[ViewIdentity, dict[str | None, list[OrientedBounds]]] = {}
    for label, item in placed:
        if not isinstance(label, ResolvedLabel) or not isinstance(
            label.placement, InlinePath
        ):
            continue
        if item.is_hidden:
            continue
        assert isinstance(label.anchor, ResolvedPathAnchor)
        target = label.anchor.target
        # The keyed wrapper is the sampling target. Apply the cutout in
        # the original painting occurrence's local frame.
        key = bounds[target].origin or target
        local = item.transform.then(bounds[target].transform.inverse())
        box = item.result.bounds.expanded(label.placement.padding)
        owner, name = (
            (key.owner, key.name) if isinstance(key, ExportedAnchor) else (key, None)
        )
        cutouts.setdefault(owner, {}).setdefault(name, []).append(
            OrientedBounds.from_local(box, local)
        )
    if not cutouts:
        return None
    return PlacementLayer(
        {
            identity: PathCutouts({key: tuple(items) for key, items in holes.items()})
            for identity, holes in cutouts.items()
        }
    )


@dataclass(frozen=True)
class ConnectorLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return LayoutPlan.box(proposal.width or pt(0), proposal.height or pt(0))
