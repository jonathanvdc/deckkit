"""Prepare stable animation identities for editable equation parts."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Generic, TypeVar
from urllib.parse import quote

from ..animation import Animation, FallbackPolicy, Transition
from ..evolution import Versions
from ..geometry import RelativePoint
from ..layout import Axes, VerticalAlignment, VerticalAlignmentName
from ..math.comparison import MathComparison, TermReference
from ..math.expressions import MathExpr
from ..math.selection import Selection
from .math import Math
from .modifier_views import SizeReservationSpec

_K = TypeVar("_K", bound=Hashable)


@dataclass(frozen=True, init=False)
class MathEvolution(Generic[_K]):
    r"""Prepare equation versions in declaration order.

    Each outer atom is an editable motion unit. Use \term{name}{...} or a
    keyed expression to group atoms and to disambiguate repeated values.
    """

    versions: Versions[_K, Math]
    _comparisons: Mapping[_K, MathComparison] = field(repr=False)

    def __init__(self, versions: Mapping[_K, str | MathExpr | Math]) -> None:
        sources = Versions(versions).map(
            lambda _, source: source if isinstance(source, Math) else Math(source)
        )
        prepared: dict[_K, Math] = {}
        comparisons: dict[_K, MathComparison] = {}
        identities: dict[TermReference, str] = {}
        serial = 0
        for key, formula in sources.items():
            previous = sources.previous(key)
            comparison = MathComparison(
                previous.expression if previous is not None else None,
                formula.expression,
            )
            current: dict[TermReference, str] = {}
            for pair in comparison.alignment:
                term = pair.after
                if term is None:
                    continue
                if term.key is not None:
                    identity = "term:" + quote(term.key, safe="")
                elif pair.before is not None:
                    identity = identities[pair.before]
                else:
                    identity = f"auto:{serial}"
                    serial += 1
                current[term] = identity
            prepared[key] = formula._with_terms(tuple(current.items()))
            comparisons[key] = comparison
            identities = current
        object.__setattr__(self, "versions", Versions(prepared))
        object.__setattr__(self, "_comparisons", MappingProxyType(comparisons))

    def compare(self, version: _K, *, since: _K | None = None) -> MathComparison:
        """Compare sources without changing the motion identities of any build."""
        if since is None:
            return self._comparisons[version]
        return MathComparison(
            self.versions[since].expression, self.versions[version].expression
        )

    def at(
        self,
        version: _K,
        *,
        focus: Selection | None = None,
        axes: Axes | None = None,
        alignment: RelativePoint = RelativePoint.center,
        vertical_alignment: VerticalAlignmentName | VerticalAlignment | None = None,
    ) -> Math:
        """Show one version with optional emphasis and a shared layout envelope."""
        if axes is None and vertical_alignment is not None:
            raise ValueError("Guide alignment requires reserving height")
        selected = self.versions[version]
        formula = selected
        if axes is not None:
            peers = tuple(
                other for other in self.versions.values() if other is not selected
            )
            formula = formula._reserving(
                SizeReservationSpec(peers, axes, alignment, vertical_alignment)
            )
        formula = formula.animation(
            Animation.smooth(fallback=FallbackPolicy.CROSSFADE)
        ).transition(Transition.fade())
        return formula._focus(focus) if focus is not None else formula
