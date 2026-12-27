"""Animation inheritance, endpoint artwork and local motion spaces."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from graphlib import CycleError, TopologicalSorter

from ..context import Context
from ..drawables import (
    Bounds,
    Drawable,
    DrawableGroup,
    DrawableRichText,
)
from ..geometry import Point
from ..units import pt
from . import (
    Animation,
    EffectInstance,
    EffectKind,
    MotionSpace,
    Transition,
    VisualState,
)
from ._changes import same_position


@dataclass(frozen=True)
class _AnimatedDrawable:
    drawable: Drawable
    animation: Animation
    transition: Transition | None

    def timing(
        self, kind: EffectKind, offset: float = 0
    ) -> tuple[Animation, Transition | None]:
        animation = self.animation
        transition = (
            self.transition if kind in (EffectKind.INSERT, EffectKind.REMOVE) else None
        )
        if offset:
            animation = replace(animation, delay=offset + animation.delay)
            if transition:
                timing = transition.animation
                transition = replace(
                    transition, animation=replace(timing, delay=offset + timing.delay)
                )
        return animation, transition


def animation_index(
    root: Drawable,
    default: Animation,
    groups: frozenset[str] = frozenset(),
) -> dict[str, _AnimatedDrawable]:
    result: dict[str, _AnimatedDrawable] = {}

    def visit(
        node: Drawable,
        inherited_animation: Animation,
        inherited_transition: Transition | None,
    ) -> None:
        if node.metadata.animation_boundary:
            inherited_animation = Animation.discrete()
            inherited_transition = None
        animation = (
            node.metadata.animation
            if node.metadata.animation is not None
            else inherited_animation
        )
        transition = node.metadata.transition or inherited_transition
        if node.identity in groups:
            result[node.identity] = _AnimatedDrawable(node, animation, transition)
        if isinstance(node, DrawableRichText) or (
            not node.children and not isinstance(node, DrawableGroup)
        ):
            result[node.identity] = _AnimatedDrawable(node, animation, transition)
            return
        for child in node.children:
            visit(child, animation, transition)

    visit(root, default, None)
    return result


def visual_state(node: Drawable, space: MotionSpace | None, step: int) -> VisualState:
    return VisualState(
        space.local_bounds(node.bounds, step) if space else node.bounds, node
    )


@dataclass(frozen=True)
class BuildSlotEndpoint:
    node: Drawable
    context: Context

    def artwork(self, pair: BuildPair, scene: BuildScene) -> dict[str, VisualState]:
        return {
            node.identity: visual_state(node, pair.space_for(node.identity), scene.step)
            for node in self.node.walk()
            if node.identity in scene.items and node.identity not in pair.spaces
        }


def _motion_members(root: Drawable, spaces: set[str]) -> dict[str, str | None]:
    members: dict[str, str | None] = {}

    def visit(node: Drawable, parent: str | None) -> None:
        members[node.identity] = parent
        for child in node.children:
            visit(child, node.identity if node.identity in spaces else parent)

    visit(root, None)
    return members


def motion_spaces(
    states: tuple[Drawable, ...],
    animated: Sequence[set[str]],
) -> tuple[dict[str, MotionSpace], tuple[dict[str, str | None], ...]]:
    # Both owners and slots can establish a local coordinate system. Select
    # ancestors first so simultaneous translations can reinforce or cancel.
    active: dict[str, list[int]] = {}
    for i, updates in enumerate(animated):
        for key in updates:
            active.setdefault(key, []).append(i)
    if not active:
        return {}, tuple({} for _ in states)
    origins = [
        {
            d.identity: Point(d.bounds.x, d.bounds.y)
            for d in state.walk()
            if d.identity in active
        }
        for state in states
    ]
    candidates = set(active)
    ancestors = tuple(_motion_members(state, candidates) for state in states)
    dependencies = {
        key: sorted({p for tree in ancestors if (p := tree.get(key)) is not None})
        for key in sorted(active)
    }
    try:
        order = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as error:
        raise ValueError(
            "Moving views must retain their parent motion space"
        ) from error

    zero = Point(pt(0), pt(0))
    moving: set[str] = set()

    def position(key: str, index: int) -> Point:
        points = origins[index]
        parent = ancestors[index][key]
        while parent is not None and parent not in moving:
            parent = ancestors[index][parent]
        origin = points[parent] if parent is not None else zero
        p = points[key]
        return Point(p.x - origin.x, p.y - origin.y)

    for key in order:
        if any(
            key in origins[i]
            and key in origins[i + 1]
            and not same_position(position(key, i), position(key, i + 1))
            for i in active[key]
        ):
            moving.add(key)
    if not moving:
        return {}, tuple({} for _ in states)
    members = tuple(_motion_members(state, moving) for state in states)
    spaces: dict[str, MotionSpace] = {}
    for owner in order:
        if owner not in moving:
            continue
        parents = {items[owner] for items in members if owner in items}
        if len(parents) != 1:
            raise ValueError(
                f"{owner}: moving views must retain their parent motion space"
            )
        (parent,) = parents
        parent_positions = spaces[parent].origins if parent else (zero,) * len(states)
        # Keep an unmounted group at its last local position until it returns.
        offsets = [
            Point(points[owner].x - p.x, points[owner].y - p.y)
            if owner in points
            else None
            for points, p in zip(origins, parent_positions)
        ]
        offset = next(point for point in offsets if point is not None)
        positions = []
        for point, origin in zip(offsets, parent_positions):
            if point is not None:
                offset = point
            positions.append(Point(origin.x + offset.x, origin.y + offset.y))
        spaces[owner] = MotionSpace(owner, parent, tuple(positions))
    return spaces, members


@dataclass(frozen=True)
class BuildScene:
    step: int
    items: dict[str, _AnimatedDrawable]
    parents: dict[str, str | None]


@dataclass(frozen=True)
class BuildPair:
    spaces: dict[str, MotionSpace]
    before: BuildScene
    after: BuildScene

    def space_for(self, identity: str) -> MotionSpace | None:
        previous, current = (
            self.before.parents.get(identity),
            self.after.parents.get(identity),
        )
        if (
            identity in self.before.parents
            and identity in self.after.parents
            and previous != current
        ):
            raise ValueError(
                f"{identity}: cannot move between motion spaces during a build"
            )
        owner = current or previous
        return self.spaces[owner] if owner else None

    def group_effects(self) -> list[EffectInstance]:
        effects = []
        for identity, space in self.spaces.items():
            old, new = self.before.items.get(identity), self.after.items.get(identity)
            if new is None:
                continue
            parent = self.spaces.get(space.parent) if space.parent else None
            left, right = space.origins[self.before.step : self.after.step + 1]
            states = []
            for index, point, item in (
                (self.before.step, left, old or new),
                (self.after.step, right, new),
            ):
                bounds = Bounds(point.x, point.y, pt(0), pt(0))
                if parent is not None:
                    bounds = parent.local_bounds(bounds, index)
                states.append(VisualState(bounds, item.drawable))
            if not same_position(states[0].bounds, states[1].bounds):
                effects.append(
                    EffectInstance(
                        identity,
                        EffectKind.MOVE,
                        states[0],
                        states[1],
                        new.animation if old else Animation.discrete(),
                        space=space.parent,
                    )
                )
        return effects
