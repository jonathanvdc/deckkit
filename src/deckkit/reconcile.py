"""Logical reconciliation first; geometry enrichment is a separate pass."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import Any, Literal

from ._matching import TreeIndex
from .animation import Animation, Transition
from .drawables import Bounds, Drawable
from .drawables.geometry import drawing_elements
from .expanded_views import ExpandedView
from .identity import DrawableIdentity, ViewIdentity


@dataclass(frozen=True)
class Change:
    identity: ViewIdentity | DrawableIdentity
    kind: Literal["insert", "remove", "properties", "reparent", "bounds"]
    before: Mapping[str, Any] | Bounds | ViewIdentity | None = None
    after: Mapping[str, Any] | Bounds | ViewIdentity | None = None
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


def _drawing(root: Drawable) -> TreeIndex[DrawableIdentity, Drawable]:
    ids = {id(e.drawable): e.identity for e in drawing_elements(root)}
    return TreeIndex(root, lambda n: ids[id(n)], lambda n: n.children)


def reconcile(before: ExpandedView, after: ExpandedView) -> tuple[Change, ...]:
    old, new = _logical(before), _logical(after)
    matches = old.match(new)
    changes = [
        Change(
            a.view_identity, "remove", before=_properties(a), transition=a.transition
        )
        for a in matches.removed
    ]
    changes.extend(
        Change(b.view_identity, "insert", after=_properties(b), transition=b.transition)
        for b in matches.inserted
    )
    for pair in matches.matched:
        a, b = pair.before, pair.after
        left, right = _properties(a), _properties(b)
        if type(a) is not type(b) or left != right or a.modifiers != b.modifiers:
            changes.append(
                Change(a.view_identity, "properties", left, right, b.animation)
            )
        if pair.reparented:
            changes.append(
                Change(
                    a.view_identity,
                    "reparent",
                    pair.before_parent,
                    pair.after_parent,
                )
            )
    return tuple(changes)


def with_geometry(
    changes: Sequence[Change], before: Drawable, after: Drawable
) -> tuple[Change, ...]:
    old, new = _drawing(before), _drawing(after)
    result = list(changes)
    for pair in old.match(new).matched:
        key, a, b = pair.identity, pair.before, pair.after
        if a.bounds != b.bounds:
            result.append(
                Change(key, "bounds", a.bounds, b.bounds, b.metadata.animation)
            )
    return tuple(result)
