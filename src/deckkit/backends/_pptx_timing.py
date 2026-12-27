"""Bind a PowerPoint animation plan to emitted shapes and write slide timing XML."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count
from typing import Any

from ..drawables import Bounds
from ..structure import SlideLocation
from ._pptx_drawing import xml_element
from .pptx_animation import (
    PptxBehavior,
    PptxBehaviorKind,
    PptxBuild,
    PptxTrigger,
)

# The opening state uses (0, 0). A later shape version is identified by the
# one-based build and zero-based effect that first puts it on the slide.
Version = tuple[int, int]
OPENING: Version = (0, 0)


@dataclass(frozen=True)
class ShapeTarget:
    ids: tuple[int, ...]
    origin: Bounds | None = None


ShapeTargets = dict[tuple[str, Version], ShapeTarget]


def _effect_targets(
    behavior: PptxBehavior,
    version: Version,
    targets: ShapeTargets,
    active: dict[str, ShapeTarget],
) -> tuple[tuple[PptxBehaviorKind, ShapeTarget], ...]:
    """Advance the active shape only when the slide writer emitted a version."""
    identity, kind = behavior.identity, behavior.kind
    if kind in (PptxBehaviorKind.DISAPPEAR, PptxBehaviorKind.FADE_OUT):
        return ((kind, active[identity]),)
    if (
        kind in (PptxBehaviorKind.DISCRETE, PptxBehaviorKind.MOTION)
        and (identity, version) not in targets
    ):
        return ((PptxBehaviorKind.MOTION, active[identity]),)

    incoming = targets[identity, version]
    previous = active.get(identity)
    active[identity] = incoming
    if kind is PptxBehaviorKind.CROSSFADE:
        assert previous is not None
        return (
            (PptxBehaviorKind.FADE_OUT, previous),
            (PptxBehaviorKind.FADE_IN, incoming),
        )
    if kind in (PptxBehaviorKind.DISCRETE, PptxBehaviorKind.MOTION):
        assert previous is not None
        swap = (
            (PptxBehaviorKind.DISAPPEAR, previous),
            (PptxBehaviorKind.APPEAR, incoming),
        )
        # A native action is fixed on its shape. Finish a move before
        # exchanging that shape for one with the new destination.
        return ((kind, previous), *swap) if kind is PptxBehaviorKind.MOTION else swap
    return ((kind, incoming),)


def _motion_path(behavior: PptxBehavior, target: ShapeTarget, slide: Bounds) -> str:
    # Every path is relative to the shape's emitted position, including chained moves.
    origin = target.origin
    assert (
        origin is not None
        and behavior.before is not None
        and behavior.after is not None
    )
    start_x = (behavior.before.x - origin.x) / slide.width
    start_y = (behavior.before.y - origin.y) / slide.height
    end_x = (behavior.after.x - origin.x) / slide.width
    end_y = (behavior.after.y - origin.y) / slide.height
    return f"M {start_x:g} {start_y:g} L {end_x:g} {end_y:g} E"


def _walk_shapes(shapes: Any) -> Iterator[Any]:
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):
            yield from _walk_shapes(shape.shapes)


def _common_behavior(
    parent: Any,
    ids: Iterator[int],
    duration: int,
    shape_id: int,
    *,
    delay: int | None = None,
    hold: bool = True,
) -> Any:
    behavior = xml_element("p:cBhvr")
    parent.append(behavior)
    time_node = xml_element("p:cTn", id=next(ids), dur=duration)
    if hold:
        time_node.set("fill", "hold")
    if delay is not None:
        conditions = xml_element("p:stCondLst")
        conditions.append(xml_element("p:cond", delay=delay))
        time_node.append(conditions)
    behavior.append(time_node)
    target = xml_element("p:tgtEl")
    target.append(xml_element("p:spTgt", spid=shape_id))
    behavior.append(target)
    return behavior


def _set_visibility(
    shape_id: int, ids: Iterator[int], visible: bool, *, delay: int = 0
) -> Any:
    result = xml_element("p:set")
    behavior = _common_behavior(result, ids, 1, shape_id, delay=delay)
    names = xml_element("p:attrNameLst")
    name = xml_element("p:attrName")
    name.text = "style.visibility"
    names.append(name)
    behavior.append(names)
    destination = xml_element("p:to")
    destination.append(
        xml_element("p:strVal", val=("visible" if visible else "hidden"))
    )
    result.append(destination)
    return result


@dataclass(frozen=True)
class _Effect:
    """One concrete animation on one editable PowerPoint shape."""

    kind: PptxBehaviorKind
    shape_id: int
    delay: int
    duration: int
    motion_path: str | None


def _bind_effects(
    build: PptxBuild,
    step: int,
    targets: ShapeTargets,
    active: dict[str, ShapeTarget],
    slide_bounds: Bounds,
) -> Iterator[_Effect]:
    for index, behavior in enumerate(build.behaviors):
        for kind, target in _effect_targets(behavior, (step, index), targets, active):
            path = (
                _motion_path(behavior, target, slide_bounds)
                if kind is PptxBehaviorKind.MOTION
                else None
            )
            # PowerPoint visibility sets last 1 ms. Motion and fades also
            # require a nonzero duration, even for discrete moves.
            duration = (
                1
                if kind in (PptxBehaviorKind.APPEAR, PptxBehaviorKind.DISAPPEAR)
                else max(behavior.duration_ms, 1)
            )
            delay = behavior.delay_ms
            if (
                behavior.kind is PptxBehaviorKind.MOTION
                and kind is not PptxBehaviorKind.MOTION
            ):
                delay += behavior.duration_ms
            for shape_id in target.ids:
                yield _Effect(kind, shape_id, delay, duration, path)


def _effect_elements(effect: _Effect, ids: Iterator[int]) -> tuple[Any, ...]:
    kind, shape_id, duration = effect.kind, effect.shape_id, effect.duration
    if kind is PptxBehaviorKind.MOTION:
        assert effect.motion_path is not None
        result = xml_element(
            "p:animMotion",
            origin="layout",
            path=effect.motion_path,
            pathEditMode="relative",
            ptsTypes="",
        )
        behavior = _common_behavior(result, ids, duration, shape_id)
        names = xml_element("p:attrNameLst")
        for value in ("ppt_x", "ppt_y"):
            item = xml_element("p:attrName")
            item.text = value
            names.append(item)
        behavior.append(names)
        return (result,)
    if kind in (PptxBehaviorKind.APPEAR, PptxBehaviorKind.DISAPPEAR):
        return (_set_visibility(shape_id, ids, kind is PptxBehaviorKind.APPEAR),)
    transition = "out" if kind is PptxBehaviorKind.FADE_OUT else "in"
    result = xml_element("p:animEffect", transition=transition, filter="fade")
    _common_behavior(result, ids, duration, shape_id, hold=False)
    if kind is PptxBehaviorKind.FADE_IN:
        return _set_visibility(shape_id, ids, True), result
    return result, _set_visibility(shape_id, ids, False, delay=duration - 1)


def _preset(kind: PptxBehaviorKind) -> tuple[int | None, str | None]:
    if kind is PptxBehaviorKind.MOTION:
        # PowerPoint classifies native motion effects separately from generic
        # behaviors. Without the path preset metadata, clients can retain the
        # timing row but ignore the animMotion payload during playback.
        return 42, "path"
    if kind in (PptxBehaviorKind.FADE_IN, PptxBehaviorKind.FADE_OUT):
        return 10, "exit" if kind is PptxBehaviorKind.FADE_OUT else "entr"
    if kind in (PptxBehaviorKind.APPEAR, PptxBehaviorKind.DISAPPEAR):
        return 1, "exit" if kind is PptxBehaviorKind.DISAPPEAR else "entr"
    return None, None


def _parallel_group(
    parent: Any,
    ids: Iterator[int],
    delay: int | str,
    *,
    begin_with: str | None = None,
    attributes: dict[str, object] | None = None,
) -> Any:
    """Open a parallel group and return the list for its children."""
    group = xml_element("p:par")
    parent.append(group)
    time = xml_element("p:cTn", id=next(ids), fill="hold", **(attributes or {}))
    group.append(time)
    conditions = xml_element("p:stCondLst")
    conditions.append(xml_element("p:cond", delay=delay))
    if begin_with is not None:
        begin = xml_element("p:cond", evt="onBegin", delay=0)
        begin.append(xml_element("p:tn", val=begin_with))
        conditions.append(begin)
    time.append(conditions)
    children = xml_element("p:childTnLst")
    time.append(children)
    return children


def _append_effect(
    parent: Any,
    ids: Iterator[int],
    effect: _Effect,
    group_id: int,
    delay: int,
    trigger: PptxTrigger,
) -> None:
    attributes: dict[str, object] = {
        "grpId": group_id,
        "nodeType": {
            PptxTrigger.ON_CLICK: "clickEffect",
            PptxTrigger.AFTER_PREVIOUS: "afterEffect",
            PptxTrigger.WITH_PREVIOUS: "withEffect",
        }[trigger],
    }
    preset_id, preset_class = _preset(effect.kind)
    if preset_id is not None:
        attributes.update(presetID=preset_id, presetClass=preset_class, presetSubtype=0)
    children = _parallel_group(parent, ids, delay, attributes=attributes)
    children.extend(_effect_elements(effect, ids))


def append_timing(
    slide: Any,
    slide_bounds: Bounds,
    builds: tuple[PptxBuild, ...],
    targets: ShapeTargets,
    location: SlideLocation,
) -> None:
    timing = xml_element("p:timing")
    timing_list = xml_element("p:tnLst")
    timing.append(timing_list)
    root = xml_element("p:par")
    timing_list.append(root)
    root_time = xml_element(
        "p:cTn", id=1, dur="indefinite", restart="never", nodeType="tmRoot"
    )
    root.append(root_time)
    root_children = xml_element("p:childTnLst")
    root_time.append(root_children)
    sequence_node = xml_element("p:seq", concurrent=1, nextAc="seek")
    root_children.append(sequence_node)
    sequence_time = xml_element("p:cTn", id=2, dur="indefinite", nodeType="mainSeq")
    sequence_node.append(sequence_time)
    sequence_children = xml_element("p:childTnLst")
    sequence_time.append(sequence_children)

    ids = count(3)
    active = {
        identity: target
        for (identity, version), target in targets.items()
        if version == OPENING
    }
    effect_counts: dict[int, int] = {}
    click_children: Any = None
    effects_element: Any = None
    group_start = 0
    for step, build in enumerate(builds, start=1):
        on_click = build.trigger is PptxTrigger.ON_CLICK
        if on_click or click_children is None:
            # Back and Forward seek between these groups. An automatic first
            # build also starts when the main sequence begins.
            click_children = _parallel_group(
                sequence_children,
                ids,
                "indefinite",
                begin_with=None if on_click else sequence_time.get("id"),
            )
            effects_element = None

        after_previous = build.trigger is PptxTrigger.AFTER_PREVIOUS
        build_start = build.start_ms
        # With Previous shares the current group. After Previous starts a new
        # one, so its delay is measured from the beginning of the click.
        if effects_element is None or after_previous:
            group_start = build_start
            effects_element = _parallel_group(click_children, ids, group_start)

        with location.context(step):
            effects = _bind_effects(build, step, targets, active, slide_bounds)
            for index, effect in enumerate(effects):
                group_id = effect_counts.get(effect.shape_id, 0)
                effect_counts[effect.shape_id] = group_id + 1
                start = build_start + effect.delay
                _append_effect(
                    effects_element,
                    ids,
                    effect,
                    group_id,
                    start - group_start,
                    build.trigger if index == 0 else PptxTrigger.WITH_PREVIOUS,
                )

    for name, event in (("p:prevCondLst", "onPrev"), ("p:nextCondLst", "onNext")):
        navigation = xml_element(name)
        condition = xml_element("p:cond", evt=event, delay=0)
        target = xml_element("p:tgtEl")
        target.append(xml_element("p:sldTgt"))
        condition.append(target)
        navigation.append(condition)
        sequence_node.append(navigation)
    power_point_builds = xml_element("p:bldLst")
    # Paragraph builds target shapes with text. Other shapes animate through
    # their timing targets without an entry in the paragraph build list.
    for shape in _walk_shapes(slide.shapes):
        if shape.has_text_frame and shape.text:
            for group_id in range(effect_counts.get(shape.shape_id, 0)):
                power_point_builds.append(
                    xml_element("p:bldP", spid=shape.shape_id, grpId=group_id)
                )
    if len(power_point_builds):
        timing.append(power_point_builds)
    slide._element.append(timing)
