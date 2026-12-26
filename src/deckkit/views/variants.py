"""Select one view while reserving space for the alternatives."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import TypeVar

from ..context import Context
from ..geometry import RelativePoint
from ..layout import Axes, FitMeasurement, Layout, validate_axes
from .composite_view import CompositeView
from .layout_view import LayoutView
from .modifier_views import ReservedSize, SizeReservationSpec
from .view import View, _as_view

_Key = TypeVar("_Key", bound=Hashable)


@dataclass(frozen=True, init=False)
class Variants(CompositeView):
    """Display one alternative in a stable slot, with a private scope for keys.

    All alternatives are measured under the same proposal. Only the selected
    view is placed. Use matching keys within alternatives to track elements
    that persist across builds.
    """

    selected: Hashable
    _slot: ReservedSize

    def __init__(
        self,
        alternatives: Mapping[_Key, str | View],
        *,
        selected: _Key,
        axes: Axes = "both",
        alignment: RelativePoint = RelativePoint.center,
    ) -> None:
        if not isinstance(alternatives, Mapping):
            raise TypeError("Variants requires a mapping of alternatives")
        if not alternatives:
            raise ValueError("Variants requires at least one alternative")
        options = dict(alternatives)
        if selected not in options:
            raise ValueError(f"Unknown variant {selected!r}")
        content = _as_view(options.pop(selected), "Selected variant")
        object.__setattr__(self, "selected", selected)
        references = tuple(_as_view(v, "Variant") for v in options.values())
        spec = SizeReservationSpec(references, axes, alignment)
        object.__setattr__(self, "_slot", ReservedSize(content, spec))

    def body(self, context: Context) -> View:
        # The outer stack negotiates with the slot, independent of which
        # alternative happens to carry flex or cross-axis modifiers.
        return self._slot


@dataclass(frozen=True, init=False)
class ViewThatFits(LayoutView):
    """Choose the first alternative that fits, falling back to the last.

    All alternatives expand in private scopes before layout. Attach variable
    occurrences to this wrapper so they are independent of the available space.
    """

    axes: Axes
    measurement: FitMeasurement

    def __init__(
        self,
        *alternatives: str | View,
        axes: Axes = "both",
        measurement: FitMeasurement = "proposed",
    ) -> None:
        validate_axes(axes)
        if measurement not in ("ideal", "proposed"):
            raise ValueError("measurement must be 'ideal' or 'proposed'")
        object.__setattr__(self, "axes", axes)
        object.__setattr__(self, "measurement", measurement)
        if not alternatives:
            raise ValueError("ViewThatFits requires at least one alternative")
        super().__init__(
            alternatives=tuple(_as_view(v, "Alternative") for v in alternatives)
        )

    def resolve_layout(self, lookup: object) -> Layout:
        from ..layouts.modifiers import ViewThatFitsLayout

        return ViewThatFitsLayout(self.axes, self.measurement)
