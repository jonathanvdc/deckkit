"""Select a view by key or by the space available to it."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar

from ..geometry import RelativePoint
from ..layout import (
    Axes,
    FitMeasurement,
    Layout,
    VerticalAlignment,
    VerticalAlignmentName,
    validate_axes,
)
from .layout_view import LayoutView
from .modifier_views import SizeReservationSpec
from .view import View, _as_view

_Key = TypeVar("_Key", bound=Hashable)


@dataclass(frozen=True, init=False)
class Variants(LayoutView, Generic[_Key]):
    """Select one view in a private key scope shared across builds.

    By default the slot reserves the maximum width and height across all
    alternatives. Use reserve=None to expand and measure only the selection.
    Matching keys track elements across selections in either mode.
    """

    _scope_children = True
    selection: _Key
    _reservation: SizeReservationSpec | None
    _reference_keys: tuple[_Key, ...]

    def __init__(
        self,
        alternatives: Mapping[_Key, str | View],
        *,
        selection: _Key,
        reserve: Axes | None = "both",
        alignment: RelativePoint = RelativePoint.center,
        vertical_alignment: VerticalAlignmentName | VerticalAlignment | None = None,
    ) -> None:
        if not isinstance(alternatives, Mapping):
            raise TypeError("Variants requires a mapping of alternatives")
        if not alternatives:
            raise ValueError("Variants requires at least one alternative")
        if selection not in alternatives:
            raise ValueError(f"Unknown variant {selection!r}")
        object.__setattr__(self, "selection", selection)
        if reserve is None:
            if vertical_alignment is not None:
                raise ValueError("Guide alignment requires reserving height")
            if not isinstance(alignment, RelativePoint):
                raise TypeError("Variants alignment must be a RelativePoint")
            content = alternatives[selection]
            spec = None
            reference_keys: tuple[_Key, ...] = ()
        else:
            options = dict(alternatives)
            content = options.pop(selection)
            reference_keys = tuple(options)
            references = tuple(_as_view(v, "Variant") for v in options.values())
            spec = SizeReservationSpec(
                references, reserve, alignment, vertical_alignment
            )
        object.__setattr__(self, "_reservation", spec)
        object.__setattr__(self, "_reference_keys", reference_keys)
        # Keep the selected child in the same slot regardless of reservation.
        super().__init__(
            _as_view(content, "Selected variant"),
            references=spec.references if spec else (),
        )

    @property
    def reserve(self) -> Axes | None:
        return self._reservation.axes if self._reservation else None

    def resolve_layout(self, lookup: object) -> Layout:
        from ..layout.policies.modifiers import VariantLayout

        spec = self._reservation
        reservation = (
            spec.layout((self.selection, *self._reference_keys)) if spec else None
        )
        return VariantLayout(self.selection, reservation)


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
        from ..layout.policies.modifiers import ViewThatFitsLayout

        return ViewThatFitsLayout(self.axes, self.measurement)
