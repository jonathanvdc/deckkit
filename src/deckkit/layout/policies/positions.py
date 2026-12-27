"""Position intrinsically measured children in a shared plane."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...constraints import (
    PositionConstraint,
    PreferenceViolation,
    Relation,
    Term,
    solve_positions,
)
from ...geometry import Bounds
from ...units import Length, pt
from .. import (
    Arrangement,
    LayoutChild,
    LayoutContext,
    LayoutDecisions,
    LayoutDependencies,
    LayoutExports,
    LayoutPlan,
    LocalAnchor,
    ProposedSize,
)


@dataclass(frozen=True)
class PositionError:
    """An unmet preference, detached from the authored rule and solver."""

    relation: Relation
    error: Length


@dataclass(frozen=True)
class PositionDecisions(LayoutDecisions):
    unmet: tuple[PositionError, ...] = ()

    @classmethod
    def from_violations(
        cls, issues: Sequence[PreferenceViolation]
    ) -> PositionDecisions:
        return cls(unmet=tuple(PositionError(i.relation, i.error) for i in issues))

    def detached(self) -> PositionDecisions:
        # An authored relation or term may carry additional policy state.
        # Retain just the comparison for inspection and diagnostic grouping.
        def project(issue: PositionError) -> PositionError:
            r = issue.relation
            relation = Relation(
                r.axis,
                tuple(Term(t.key, float(t.coefficient), float(t.at)) for t in r.terms),
                r.op,
                pt(r.value.points),
                r.strength,
                str(r.label) if r.label is not None else None,
            )
            return PositionError(relation, pt(issue.error.points))

        return PositionDecisions(
            self.variant,
            self.alternatives,
            self.font_size,
            tuple(project(issue) for issue in self.unmet),
        )


@dataclass(frozen=True)
class PositionLayout:
    """Apply linear position constraints to a fixed set of measured boxes."""

    keys: tuple[str, ...]
    constraints: tuple[PositionConstraint, ...]
    guides: tuple[str, ...] = ()

    dependencies = staticmethod(LayoutDependencies.combining)

    def __post_init__(self) -> None:
        names = (*self.keys, *self.guides)
        if len(set(names)) != len(names):
            raise ValueError("Layout items and guides require distinct names")

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        if len(children) != len(self.keys):
            raise ValueError("PositionLayout needs one key per child")
        measurements = {
            k: child.measure(ProposedSize()) for k, child in zip(self.keys, children)
        }
        boxes = {k: m.result.bounds for k, m in measurements.items()}
        boxes.update({name: Bounds(pt(0), pt(0), pt(0), pt(0)) for name in self.guides})
        result = solve_positions(boxes, self.constraints)
        centers = result.centers
        arranged = Arrangement.centered(measurements, centers)
        anchors = {
            name: LocalAnchor(
                Bounds(
                    centers[name].x + arranged.offset.x,
                    centers[name].y + arranged.offset.y,
                    pt(0),
                    pt(0),
                ),
                obstacle=False,
            )
            for name in self.guides
        }
        return LayoutPlan(
            arranged.geometry,
            arranged.placements,
            exports=LayoutExports(anchors=anchors),
            decisions=PositionDecisions.from_violations(result.unmet),
        )
