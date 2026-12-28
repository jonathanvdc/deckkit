"""Graph attachments independent of the views they reference."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, Union

from ..annotations import Anchor, AnchorReference
from ..geometry import RelativePoint
from ..identity import ViewIdentity
from ..layout.policies.annotations import ResolvedAnchor
from ..units import Length, pt, require_length
from ._keys import _key

_Side = Literal["left", "right", "top", "bottom"]
_SIDES = {
    "left": RelativePoint.left,
    "right": RelativePoint.right,
    "top": RelativePoint.top,
    "bottom": RelativePoint.bottom,
}


@dataclass(frozen=True)
class Boundary:
    """Intersect the incident edge with the attachment box."""


@dataclass(frozen=True)
class Side:
    """A fractional position along a side, measured from the top or left."""

    side: _Side
    at: float = 0.5

    def __post_init__(self) -> None:
        if self.side not in _SIDES:
            raise ValueError(f"Unknown port side {self.side!r}")
        if not 0 <= self.at <= 1:
            raise ValueError("Side position must be between 0 and 1")

    @property
    def position(self) -> RelativePoint:
        mid = _SIDES[self.side]
        return (
            RelativePoint(self.at, mid.y)
            if self.side in ("top", "bottom")
            else RelativePoint(mid.x, self.at)
        )


@dataclass(frozen=True)
class Distributed:
    """Request a separate slot per incident graph edge."""

    side: _Side
    inset: Length = pt(0)
    spacing: Length | None = None
    order: Literal["geometry", "declared"] = "geometry"

    def __post_init__(self) -> None:
        require_length(self.inset)
        if self.inset < pt(0):
            raise ValueError("Inset must be nonnegative")
        if self.spacing is not None:
            require_length(self.spacing)
            if self.spacing <= pt(0):
                raise ValueError("Spacing must be positive")
        if self.order not in ("geometry", "declared"):
            raise ValueError("Order must be geometry or declared")
        if self.side not in _SIDES:
            raise ValueError(f"Unknown port side {self.side!r}")


Attachment = Union[Boundary, Side, Distributed, RelativePoint]


@dataclass(frozen=True, init=False)
class Port(AnchorReference):
    """Reference a node or member with an independent attachment policy."""

    node: str
    member: str | None
    attachment: Attachment
    offset_x: Length
    offset_y: Length

    def __init__(
        self,
        node: str | int,
        member: str | int | None = None,
        attachment: Attachment | None = None,
        *,
        side: _Side | None = None,
        offset_x: Length = pt(0),
        offset_y: Length = pt(0),
    ) -> None:
        if side is not None:
            if attachment is not None:
                raise ValueError("Choose either side or attachment")
            attachment = Side(side)
        if attachment is None:
            attachment = Boundary()
        if not isinstance(attachment, (Side, Distributed, Boundary, RelativePoint)):
            raise TypeError("Invalid port attachment")
        if isinstance(attachment, RelativePoint):
            x, y = attachment.x, attachment.y
            if y in (0, 1) and 0 <= x <= 1:
                attachment = Side("top" if y == 0 else "bottom", x)
            elif x in (0, 1) and 0 <= y <= 1:
                attachment = Side("left" if x == 0 else "right", y)
        require_length(offset_x)
        require_length(offset_y)
        if isinstance(attachment, Distributed):
            tangent = offset_x if attachment.side in ("top", "bottom") else offset_y
            if tangent != pt(0):
                raise ValueError(
                    "A distributed port cannot have an offset along its side"
                )
        object.__setattr__(self, "node", _key(node))
        object.__setattr__(self, "member", _key(member) if member is not None else None)
        object.__setattr__(self, "attachment", attachment)
        object.__setattr__(self, "offset_x", offset_x)
        object.__setattr__(self, "offset_y", offset_y)

    @property
    def side(self) -> _Side | None:
        return (
            self.attachment.side
            if isinstance(self.attachment, (Side, Distributed))
            else None
        )

    @property
    def distribute(self) -> bool:
        return isinstance(self.attachment, Distributed)

    @property
    def position(self) -> RelativePoint:
        if isinstance(self.attachment, Side):
            return self.attachment.position
        if isinstance(self.attachment, RelativePoint):
            return self.attachment
        return _SIDES[self.side] if self.side else RelativePoint.center

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        if self.distribute:
            raise ValueError("Distributed ports require a graph edge endpoint")
        return self.resolve_edge(lookup)

    def resolve_edge(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        anchor = Anchor(
            self.node, self.position, self.offset_x, self.offset_y, self.member
        ).resolve(lookup)
        return (
            replace(anchor, position=None)
            if isinstance(self.attachment, Boundary)
            else anchor
        )


def as_port(value: str | int | Anchor | Port) -> Port:
    """Normalize ordinary anchors for group routing and slot reservation."""
    if isinstance(value, Port):
        return value
    if not isinstance(value, Anchor):
        return Port(value)
    return Port(
        value.target,
        value.exported,
        value.position,
        offset_x=value.offset_x,
        offset_y=value.offset_y,
    )
