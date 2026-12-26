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
    matches = old.match(new)
    changes = [
        Change(a.identity, "remove", before=_properties(a), transition=a.transition)
        for a in matches.removed
    ]
    changes.extend(
        Change(b.identity, "insert", after=_properties(b), transition=b.transition)
        for b in matches.inserted
    )
    for pair in matches.matched:
        a, b = pair.before, pair.after
        left, right = _properties(a), _properties(b)
        if type(a) is not type(b) or left != right or a.modifiers != b.modifiers:
            changes.append(Change(a.identity, "properties", left, right, b.animation))
        if pair.reparented:
            changes.append(
                Change(
                    a.identity,
                    "reparent",
                    str(pair.before_parent) if pair.before_parent else None,
                    str(pair.after_parent) if pair.after_parent else None,
                )
            )
    return tuple(sorted(changes, key=lambda c: c.identity))


def with_geometry(
    changes: Sequence[Change], before: Drawable, after: Drawable
) -> tuple[Change, ...]:
    old, new = _drawing(before), _drawing(after)
    result = list(changes)
    for pair in sorted(old.match(new).matched, key=lambda pair: pair.identity):
        key, a, b = pair.identity, pair.before, pair.after
        if a.bounds != b.bounds:
            result.append(
                Change(key, "bounds", a.bounds, b.bounds, b.metadata.animation)
            )
    return tuple(result)
