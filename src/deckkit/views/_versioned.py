"""Preserve the selected view's public identity and measure peer styles locally."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from typing_extensions import Self

from ..animation import Animation, FallbackPolicy, Transition
from ..layout import AxisSet
from .composite_view import CompositeView
from .modifier_views import ReservedSize, SizeReservationSpec
from .view import Modifier, View


@dataclass(frozen=True, init=False)
class VersionedView(CompositeView):
    """Apply presentation defaults outside, version-specific styling inside."""

    _reservation: SizeReservationSpec | None = field(default=None, init=False)
    _local_style: tuple[Modifier, ...] = field(default=(), init=False)

    def _prepare_version(self, reservation: SizeReservationSpec | None) -> Self:
        # Local tokens and guides affect this version only. Authored actions,
        # keys and tags stay on the outer, publicly selectable occurrence.
        local = ("tokens", "alignment_guide")
        overrides = tuple(m for m in self._modifiers if m[0] in local)
        defaults: tuple[Modifier, ...] = (
            ("animation", Animation.smooth(fallback=FallbackPolicy.CROSSFADE)),
            ("transition", Transition.fade()),
        )
        result = self._copy(
            modifiers=defaults + tuple(m for m in self._modifiers if m[0] not in local)
        )
        object.__setattr__(result, "_local_style", overrides + self._local_style)
        object.__setattr__(result, "_reservation", reservation)
        return result

    def _version_body(self, content: View) -> View:
        if self._local_style:
            content = content._copy(modifiers=self._local_style + content._modifiers)
        if self._reservation is not None:
            return ReservedSize(content, self._reservation)
        return content

    def _inline_peers(self, compact: Callable[[View], View]) -> Self:
        result = self._copy()
        spec = self._reservation
        if spec is not None:
            guide = spec.vertical_alignment
            if guide is None and AxisSet.of(spec.axes).height:
                guide = "first_baseline"
            object.__setattr__(
                result,
                "_reservation",
                replace(
                    spec,
                    references=tuple(map(compact, spec.references)),
                    vertical_alignment=guide,
                ),
            )
        return result
