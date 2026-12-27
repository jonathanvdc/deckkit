"""Animation inheritance, endpoint artwork and local motion spaces."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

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
    animated_owners: Sequence[set[str]],
    animated_slots: Sequence[set[str]],
) -> tuple[dict[str, MotionSpace], tuple[dict[str, str | None], ...]]:
    owners = {owner for updates in animated_owners for owner in updates}
    if not owners:
        return {}, tuple({} for _ in states)
    slots = {slot for updates in animated_slots for slot in updates}
    origins = [
        {
            node.identity: Point(
                pt(round(node.bounds.x.points, 9)), pt(round(node.bounds.y.points, 9))
            )
            for node in state.walk()
            if node.identity in owners or node.identity in slots
        }
        for state in states
    ]
    moving = {
        owner
        for i, updates in enumerate(animated_owners)
        for owner in updates
        if owner in origins[i]
        and owner in origins[i + 1]
        and origins[i][owner] != origins[i + 1][owner]
    }
    zero = Point(pt(0), pt(0))
    members = tuple(_motion_members(state, moving) for state in states)

    def position(slot: str, index: int) -> tuple[float, float]:
        points = origins[index]
        parent = members[index][slot]
        origin = points[parent] if parent is not None else zero
        p = points[slot]
        return round((p.x - origin.x).points, 9), round((p.y - origin.y).points, 9)

    moving_slots = {
        slot
        for i, updates in enumerate(animated_slots)
        for slot in updates
        if position(slot, i) != position(slot, i + 1)
    }
    if moving_slots:
        moving.update(moving_slots)
        members = tuple(_motion_members(state, moving) for state in states)
    if not moving:
        return {}, tuple({} for _ in states)
    spaces: dict[str, MotionSpace] = {}
    pending: set[str] = set()

    def resolve(owner: str) -> MotionSpace:
        if owner in spaces:
            return spaces[owner]
        parents = {items[owner] for items in members if owner in items}
        if len(parents) != 1 or owner in pending:
            raise ValueError(
                f"{owner}: moving views must retain their parent motion space"
            )
        pending.add(owner)
        (parent,) = parents
        parent_positions = resolve(parent).origins if parent else (zero,) * len(states)
        # Keep an unmounted group at its last local position until it returns.
        offsets = [
            Point(points[owner].x - p.x, points[owner].y - p.y)
            if owner in points
            else None
            for points, p in zip(origins, parent_positions)
        ]
        offset = next(point for point in offsets if point is not None)
        positions = []
        for point, p in zip(offsets, parent_positions):
            if point is not None:
                offset = point
            positions.append(Point(p.x + offset.x, p.y + offset.y))
        space = MotionSpace(owner, parent, tuple(positions))
        spaces[owner] = space
        pending.remove(owner)
        return space

    for identity in sorted(moving):
        resolve(identity)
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
            if states[0].bounds != states[1].bounds:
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
