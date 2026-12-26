"""Select one view while reserving space for the alternatives."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import TypeVar

from ..geometry import RelativePoint
from .modifier_views import ReservedSize, SizeReservationSpec
from .view import SizeReservation, View, _as_view

_Key = TypeVar("_Key", bound=Hashable)


@dataclass(frozen=True, init=False)
class Variants(ReservedSize):
    """Display one alternative in a stable slot, with a private scope for keys.

    All alternatives are measured under the same proposal. Only the selected
    view is placed. Use matching keys within alternatives to track elements
    that persist across builds.
    """

    _scope_children = True
    selected: Hashable

    def __init__(
        self,
        alternatives: Mapping[_Key, str | View],
        *,
        selected: _Key,
        sizing: SizeReservation = "largest",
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
        super().__init__(content, SizeReservationSpec(references, sizing, alignment))
