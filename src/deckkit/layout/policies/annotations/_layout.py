"""Measure annotation layers against content and publish their final geometry."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from ...._path_labels import (
    InlinePath,
)
from ....drawables import Bounds
from ....geometry import (
    OrientedBounds,
)
from ....identity import ViewIdentity
from ....units import pt
from ... import (
    AnchorGeometry,
    Arrangement,
    ExportedAnchor,
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutPlan,
    LayoutResult,
    LayoutValues,
    PathCutouts,
    Placement,
    PlacementLayer,
    ProposedSize,
)
from ._plans import (
    ResolvedAnnotation,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from ._schedule import place_annotations
from ._scope import LABELS, AnchorScope, AnchorTarget, LabelFrames


@dataclass(frozen=True)
class AnnotatedLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    annotations: tuple[ResolvedAnnotation, ...]
    background_indices: frozenset[int] = frozenset()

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
        main = content_child.measure(proposal)
        anchors = AnchorScope()
        content = main.place()
        anchors.collect(content)
        bounds = anchors.bounds
        declared = self._annotations_for(main.result, bounds)
        # Extra leader children follow the authored ones so they never shift
        # a label's slot or need a synthetic authored key.
        leaders = tuple(
            a.leader_to(c.view_identity)
            for a, c in zip(declared, annotation_children)
            if isinstance(a, ResolvedLabel) and a.leader
        )
        annotations = (*declared, *leaders)
        if len(annotation_children) != len(annotations):
            raise ValueError("Annotated child and annotation counts differ")
        container = Bounds(pt(0), pt(0), main.width, main.height)
        annotation_placements = place_annotations(
            annotations, annotation_children, anchors, container
        )
        # Resolve dependencies in any order, then paint in declaration order
        # within each layer. The content keeps its original view identity.
        background: list[Placement] = []
        foreground: list[Placement] = []
        for index, annotation in enumerate(annotations):
            layer = (
                background
                if index >= len(declared) or index in self.background_indices
                else foreground
            )
            include = (
                isinstance(annotation, ResolvedLabel) and annotation.contributes_to_fit
            )
            layer.append(
                replace(annotation_placements[index], contributes_to_fit=include)
            )
        placements = [*background, content, *foreground]
        # Clip paint only after all dependents have sampled the complete route.
        cutouts: dict[ViewIdentity, dict[str | None, list[OrientedBounds]]] = {}
        for index, label in enumerate(annotations):
            if not isinstance(label, ResolvedLabel) or not isinstance(
                label.placement, InlinePath
            ):
                continue
            item = annotation_placements[index]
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
                (key.owner, key.name)
                if isinstance(key, ExportedAnchor)
                else (key, None)
            )
            cutouts.setdefault(owner, {}).setdefault(name, []).append(
                OrientedBounds.from_local(box, local)
            )
        if cutouts:
            decorations = PlacementLayer(
                {
                    identity: PathCutouts(
                        {key: tuple(items) for key, items in holes.items()}
                    )
                    for identity, holes in cutouts.items()
                }
            )
            placements = [p.decorating_subtree(decorations) for p in placements]
        arrangement = Arrangement.normalized(placements)
        labels = LabelFrames(
            frozenset(
                child.view_identity
                for annotation, child in zip(declared, annotation_children)
                if isinstance(annotation, ResolvedLabel)
            )
        )
        return LayoutPlan(
            arrangement.geometry,
            arrangement.placements,
            values=LayoutValues().with_value(LABELS, labels),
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
