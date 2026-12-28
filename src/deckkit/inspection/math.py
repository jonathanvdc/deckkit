"""Inspect a logical formula before its projection to independently moving parts."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType

from ..geometry import Bounds, Point
from ..layout.policies.math import MathDecisions
from ..math.expressions import MathExpr, Path, Row, linear_text, term_paths
from ..math.geometry import MathGeometry
from ..math.selection import Match, resolve
from ..math.selection import Selection as MathQuery
from ..units import Length, pt
from ..views.math import Math
from .queries import LayoutQuery, Selection, root_selector
from .snapshot import LayoutNode


@dataclass(frozen=True)
class MathTerm:
    expression: MathExpr
    bounds: Bounds
    visible: bool
    font_sizes: tuple[Length, ...]

    @property
    def text(self) -> str:
        return linear_text(self.expression)


@dataclass(frozen=True)
class MathInspection:
    """The authored root and the actual formula placement inside its reservation."""

    root: LayoutNode
    placement: LayoutNode
    geometry: MathGeometry

    @property
    def expression(self) -> MathExpr:
        return self.geometry.expression

    @property
    def text(self) -> str:
        return linear_text(self.expression)

    @property
    def bounds(self) -> Bounds:
        return self.placement.bounds

    @property
    def baseline(self) -> Point:
        """The left end of the baseline in slide coordinates."""
        return self.placement.transform.point(Point(pt(0), self.geometry.baseline))

    @cached_property
    def _nodes(self) -> Mapping[Path, MathExpr]:
        return MappingProxyType(dict(self.expression.walk()))

    def _term(self, paths: Match) -> MathTerm:
        parts = tuple(self._nodes[p] for p in paths)
        return MathTerm(
            parts[0] if len(parts) == 1 else Row(*parts),
            self.placement.transform.bounds(self.geometry.bounds_for(paths)),
            self.placement.visible,
            self.geometry.sizes_for(paths),
        )

    @cached_property
    def terms(self) -> Mapping[str, MathTerm]:
        return MappingProxyType(
            {
                name: self._term((path,))
                for name, path in term_paths(self.expression).items()
            }
        )

    def term(self, name: str) -> MathTerm:
        return self.terms[name]

    def select(self, selection: MathQuery) -> tuple[MathTerm, ...]:
        return tuple(self._term(match) for match in resolve(self.expression, selection))


def _formula_nodes(root: LayoutNode) -> Iterator[LayoutNode]:
    # A custom decoration can contain its own formula.
    for child in root.children:
        if not issubclass(child.view_type, Math):
            yield child
            yield from _formula_nodes(child)


def inspect_equations(
    layout: LayoutQuery, selector: Selection | None
) -> Iterator[MathInspection]:
    query = root_selector(selector) if selector is not None else None
    for root in layout.find_all(view_type=Math):
        if query is not None and not query.matches(root):
            continue
        for node in _formula_nodes(root):
            decisions = node.decisions
            if isinstance(decisions, MathDecisions) and decisions.equation is not None:
                yield MathInspection(root, node, decisions.equation)
                break
