"""Preserve each PowerPoint container's drawing order across slide builds."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Any, TypeVar

from ..drawables import Drawable, DrawableGroup
from ..effects import ResolvedShadow
from ..geometry import Point
from ._pptx_native import NativeGraphic


@dataclass(frozen=True)
class _GroupKey:
    identity: str
    shadow: ResolvedShadow | None
    rotation: float
    pivot: Point | None
    version: int


GroupAddress = tuple[_GroupKey, ...]


@dataclass(frozen=True)
class ExportItem:
    node: Drawable
    parent: GroupAddress
    version: int = 0
    name: str | None = None
    placeholder: bool = False

    @property
    def group_address(self) -> GroupAddress:
        angle = self.node.metadata.group_rotation
        b = self.node.bounds
        pivot = Point(b.x + b.width / 2, b.y + b.height / 2) if angle else None
        return (
            *self.parent,
            _GroupKey(
                self.node.identity,
                self.node.metadata.shadow,
                angle,
                pivot,
                self.version,
            ),
        )


def export_items(
    root: Drawable,
    native_groups: set[str],
    slots: set[str],
) -> dict[str, ExportItem]:
    """Retain authored groups and groups needed to carry a native shadow."""
    items: dict[str, ExportItem] = {}

    def visit(node: Drawable, parent: GroupAddress, name: str | None = None) -> None:
        name = node.metadata.name or name
        if isinstance(node, DrawableGroup):
            if node.metadata.grouped or node.identity in native_groups:
                item = ExportItem(node, parent, name=name)
                items[node.identity] = item
                parent = item.group_address
                name = None
            elif node.identity in slots:
                # Index the slot to place intermediate artwork without
                # treating the slot itself as a painted sibling.
                items[node.identity] = ExportItem(
                    node, parent, name=name, placeholder=True
                )
            for child in node.children:
                visit(child, parent, name)
        else:
            items[node.identity] = ExportItem(node, parent, name=name)

    visit(root, ())
    return items


_Key = TypeVar("_Key", bound=Hashable)


def _retained(old: Sequence[_Key], new: Sequence[_Key]) -> set[_Key]:
    matches = SequenceMatcher(None, old, new, autojunk=False)
    return {key for _, j, n in matches.get_matching_blocks() for key in new[j : j + n]}


def _version_groups(
    states: Sequence[dict[str, ExportItem]], conflicts: set[GroupAddress]
) -> list[dict[str, ExportItem]]:
    """Give displaced native groups a fresh stacking position.

    A group address is also its children's physical container. Changing
    that address lets ordinary regrouping replace the child shapes, even
    through nested groups. Keep compatible sibling orders shared.
    """
    result = []
    previous: dict[GroupAddress, list[str]] = {}
    versions: dict[str, int] = {}
    for step, state in enumerate(states):
        siblings: dict[GroupAddress, list[str]] = {}
        # The first child establishes each native group's paint position.
        active = dict.fromkeys(item.parent for item in state.values() if item.parent)
        for address in active:
            if address[:-1] in conflicts:
                siblings.setdefault(address[:-1], []).append(address[-1].identity)
        for parent, keys in siblings.items():
            for key in set(keys) - _retained(previous.get(parent, []), keys):
                versions[key] = step
        previous = siblings
        # Export items are in preorder, so the parent's physical address is known.
        current: dict[str, ExportItem] = {}
        for key, item in state.items():
            parent = (
                current[item.parent[-1].identity].group_address if item.parent else ()
            )
            current[key] = replace(item, parent=parent, version=versions.get(key, 0))
        result.append(current)
    return result


def _leaf_slots(order: list[str], fixed: set[str]) -> list[tuple[str, int]]:
    slot = 0
    result = []
    for key in order:
        if key in fixed:
            slot += 1
        else:
            result.append((key, slot))
    return result


def reordered_shapes(
    before: dict[str, ExportItem], after: dict[str, ExportItem]
) -> set[str]:
    """Keep a common subsequence of persistent siblings in their existing slots."""
    common = {
        key
        for key, item in before.items()
        if key in after
        and not item.placeholder
        and not after[key].placeholder
        and item.parent == after[key].parent
        and (
            not isinstance(item.node, DrawableGroup)
            or item.group_address == after[key].group_address
        )
    }

    def siblings(state: dict[str, ExportItem]) -> dict[GroupAddress, list[str]]:
        result: dict[GroupAddress, list[str]] = {}
        for key, item in state.items():
            if key in common:
                result.setdefault(item.parent, []).append(key)
        return result

    old = siblings(before)
    displaced: set[str] = set()
    for parent, keys in siblings(after).items():
        if old[parent] == keys:
            continue

        # Reissue ordinary leaves that cross an editable graphic or group.
        # Duplicating an Office chart would fork its embedded workbook.
        fixed = {
            k for k in keys if isinstance(after[k].node, (DrawableGroup, NativeGraphic))
        }
        if [k for k in old[parent] if k in fixed] != [k for k in keys if k in fixed]:
            displaced.update(
                k for k in fixed if isinstance(after[k].node, NativeGraphic)
            )

        new = _leaf_slots(keys, fixed)
        kept = _retained(_leaf_slots(old[parent], fixed), new)
        displaced.update(key for key, slot in new if (key, slot) not in kept)
    return displaced


def _drawing_orders(
    states: Sequence[dict[str, ExportItem]],
) -> dict[GroupAddress, tuple[str, ...] | None]:
    predecessors: dict[GroupAddress, dict[str, dict[str, None]]] = {}
    for state in states:
        previous: dict[GroupAddress, str] = {}
        for identity, item in state.items():
            parent = item.parent
            siblings = predecessors.setdefault(parent, {})
            earlier = siblings.setdefault(identity, {})
            if parent in previous:
                earlier[previous[parent]] = None
            previous[parent] = identity

    return {
        parent: _order_siblings(siblings) for parent, siblings in predecessors.items()
    }


def _order_siblings(predecessors: dict[str, dict[str, None]]) -> tuple[str, ...] | None:
    # Visit siblings in the order they first appear, moving their predecessors
    # forward only when needed. Use a stack so long shape chains can be sorted.
    remaining = set(predecessors)
    active: set[str] = set()
    ordered: list[str] = []
    for identity, dependencies in predecessors.items():
        if identity not in remaining:
            continue
        active.add(identity)
        pending = [(identity, iter(dependencies))]
        while pending:
            current, earlier = pending[-1]
            dependency = next(earlier, None)
            if dependency is None:
                pending.pop()
                active.remove(current)
                remaining.remove(current)
                ordered.append(current)
            elif dependency in active:
                # An authored layer swap needs multiple stacking orders.
                return None
            elif dependency in remaining:
                active.add(dependency)
                pending.append((dependency, iter(predecessors[dependency])))
    return tuple(ordered)


def _order_shape_elements(
    tree: Any, order: tuple[str, ...], elements: dict[str, list[Any]]
) -> None:
    previous = tree.grpSpPr
    # Build-local elements without an authored position stay in emission
    # order after the siblings with authored positions.
    for identity in order:
        for element in elements.get(identity, ()):
            if previous.getnext() is not element:
                previous.addnext(element)
            previous = element


class DrawingOrder:
    """Index emitted XML by parent and logical sibling, including all versions."""

    def __init__(self, states: Sequence[dict[str, ExportItem]]) -> None:
        self._orders = _drawing_orders(states) if len(states) > 1 else {}
        conflicts = {parent for parent, order in self._orders.items() if order is None}
        if conflicts:
            states = _version_groups(states, conflicts)
            self._orders = _drawing_orders(states)
        self.states = states
        self._elements: dict[GroupAddress, dict[str, list[Any]]] = {}
        self._trees: dict[GroupAddress, Any] = {}

    def begin_build(self, step: int, replaced: set[str]) -> None:
        state = self.states[step]
        groups = {key for key, item in state.items() if item.version == step}
        # Obsolete versions must not anchor other insertions in this build.
        for identity in replaced | groups:
            item = state.get(identity)
            if item is not None and self._orders.get(item.parent) is None:
                self._elements.get(item.parent, {}).pop(identity, None)

    def record(
        self,
        shapes: Any,
        parent: GroupAddress,
        identity: str,
        added: tuple[Any, ...],
        state: dict[str, ExportItem] | None,
        *,
        slot: str | None = None,
    ) -> None:
        if parent not in self._orders:
            return
        tree = shapes._spTree
        siblings = self._elements.setdefault(parent, {})
        elements = [shape._element for shape in added]
        anchor = slot if slot is not None else identity
        if self._orders[parent] is not None:
            siblings.setdefault(anchor, []).extend(elements)
            self._trees[parent] = tree
            return

        # With a layer swap, use the slot to position an intermediate shape
        # but only index actual siblings as anchors for subsequent insertions.
        siblings[identity] = elements
        if state is None:
            return
        names = (key for key, item in state.items() if item.parent == parent)
        for key in names:
            if key == anchor:
                break
        later = {el for key in names for el in siblings.get(key, ())}
        if not later:
            return
        # Only the latest version of each sibling can anchor this build.
        for candidate in tree.iter_shape_elms():
            if candidate in later:
                for element in elements:
                    candidate.addprevious(element)
                break

    def finish(self) -> None:
        for parent, tree in self._trees.items():
            order = self._orders[parent]
            assert order is not None
            _order_shape_elements(tree, order, self._elements[parent])
