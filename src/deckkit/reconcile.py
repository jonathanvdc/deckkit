"""Logical reconciliation first; geometry enrichment is a separate pass."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import Any, Literal

from ._matching import TreeIndex
from .animation import Animation, Transition
from .drawables import Bounds, Drawable
from .expanded_views import ExpandedView
from .identity import ViewIdentity


@dataclass(frozen=True)
class Change:
    identity: str
    kind: Literal["insert", "remove", "properties", "reparent", "bounds"]
    before: Mapping[str, Any] | Bounds | str | None = None
    after: Mapping[str, Any] | Bounds | str | None = None
    animation: Animation | None = None
    transition: Transition | None = None


def _properties(node: ExpandedView) -> dict[str, Any]:
    tracked = {
        item.name: getattr(node.metadata, item.name)
        for item in fields(node.metadata)
        if item.metadata.get("tracked", False)
    }
    tracked.update(
        {
            item.name: getattr(node, item.name)
            for item in fields(node)
            if item.metadata.get("tracked", False)
        }
    )
    return tracked


def _logical(root: ExpandedView) -> TreeIndex[ViewIdentity, ExpandedView]:
    return TreeIndex(root, lambda n: n.view_identity, lambda n: n.children)


def _drawing(root: Drawable) -> TreeIndex[str, Drawable]:
    return TreeIndex(root, lambda n: n.identity, lambda n: n.children)


def reconcile(before: ExpandedView, after: ExpandedView) -> tuple[Change, ...]:
    old, new = _logical(before), _logical(after)
    changes = []
    for identity, a, b in sorted(old.match(new), key=lambda pair: str(pair[0])):
        key = str(identity)
        if a is None:
            assert b is not None
            changes.append(
                Change(
                    key,
                    "insert",
                    after=_properties(b),
                    transition=b.transition,
                )
            )
        elif b is None:
            changes.append(
                Change(
                    key,
                    "remove",
                    before=_properties(a),
                    transition=a.transition,
                )
            )
        else:
            if (
                type(a) is not type(b)
                or _properties(a) != _properties(b)
                or a.modifiers != b.modifiers
            ):
                changes.append(
                    Change(
                        key,
                        "properties",
                        _properties(a),
                        _properties(b),
                        b.animation,
                    )
                )
            left, right = old.parents[identity], new.parents[identity]
            if left != right:
                changes.append(
                    Change(
                        key,
                        "reparent",
                        str(left) if left else None,
                        str(right) if right else None,
                    )
                )
    return tuple(changes)


def with_geometry(
    changes: Sequence[Change], before: Drawable, after: Drawable
) -> tuple[Change, ...]:
    old, new = _drawing(before), _drawing(after)
    result = list(changes)
    for key, a, b in sorted(old.match(new), key=lambda pair: pair[0]):
        if a is not None and b is not None and a.bounds != b.bounds:
            result.append(
                Change(key, "bounds", a.bounds, b.bounds, b.metadata.animation)
            )
    return tuple(result)
