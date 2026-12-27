"""Relative positions for named views."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from .._keys import K, Key, key_name, keyed
from ..constraints import PositionConstraint
from ..identity import ViewIdentity
from ..layout.policies import PositionLayout
from .layout_view import LayoutView
from .view import View, _as_view


@dataclass(frozen=True, init=False)
class ConstraintLayout(LayoutView):
    """Arrange views by named spatial relationships, with optional guide points."""

    policy: PositionLayout

    def __init__(
        self,
        items: Mapping[K, str | View],
        constraints: Iterable[PositionConstraint],
        *,
        guides: Iterable[Key] = (),
    ):
        named = keyed(items, "layout")
        super().__init__(
            *(
                _as_view(item, "ConstraintLayout item").key(key)
                for key, item in named.items()
            )
        )
        object.__setattr__(
            self,
            "policy",
            PositionLayout(
                tuple(named),
                tuple(constraints),
                tuple(key_name(k, "guide") for k in guides),
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> PositionLayout:
        return self.policy
