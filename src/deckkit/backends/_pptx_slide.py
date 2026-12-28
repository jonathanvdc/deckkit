"""Assemble one physical PowerPoint slide and bind its shapes to the build plan."""

from __future__ import annotations

from collections.abc import Callable
from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import Any

from ..compiler import CompiledSlide
from ..drawables import Bounds, Drawable, DrawableGroup
from ..drawables.math import DrawableMath
from ..drawables.rich_text import has_inline_links
from ..drawables.table import DrawableTable
from ..effects import ResolvedShadow
from ..structure import SlideLink
from ..units import pt
from ._pptx_connections import bind_connections
from ._pptx_drawing import apply_shadow, emu, walk_shapes
from ._pptx_math import wrap_equations
from ._pptx_names import ShapeNameMode, ShapeNames
from ._pptx_native import NativeGraphic, incompatible
from ._pptx_order import (
    DrawingOrder,
    ExportItem,
    GroupAddress,
    export_items,
    reordered_shapes,
)
from ._pptx_shapes import add_shapes
from ._pptx_timing import OPENING, ShapeTarget, ShapeTargets, Version, append_timing
from .pptx_animation import PptxBehavior, PptxBehaviorKind, PptxBuild, plan


def _version_name(identity: str, build: int) -> str:
    return f"{identity}#build-{build}" if build else identity


def render_slide(
    slide: Any,
    compiled_slide: CompiledSlide,
    resolve: Callable[[SlideLink], Any],
    shape_names: ShapeNameMode,
) -> None:
    if compiled_slide.notes:
        notes = compiled_slide.notes.replace("\r\n", "\n").replace("\r", "\n")
        slide.notes_slide.notes_text_frame.text = notes
    writer = _SlideWriter(slide, compiled_slide, resolve, ShapeNames(shape_names))
    writer.write()
    bind_connections(slide.shapes, compiled_slide, writer.states, writer.targets)
    wrap_equations(writer.equations)


class _SlideWriter:
    """Keep groups, drawing order and animation targets local to one slide."""

    def __init__(
        self,
        slide: Any,
        compiled_slide: CompiledSlide,
        resolve: Callable[[SlideLink], Any],
        names: ShapeNames,
    ) -> None:
        self.slide = slide
        self.compiled = compiled_slide
        self.location = compiled_slide.location
        self.resolve = resolve
        self.names = names
        self.equations: list[tuple[Any, DrawableMath]] = []
        self.spaces = {
            space.identity: space for space in compiled_slide.animation.motion_spaces
        }
        self.native_groups = self.spaces.keys() | {
            node.identity
            for state in compiled_slide.states
            for node in state.drawable.walk()
            if isinstance(node, DrawableGroup) and node.metadata.shadow is not None
        }
        slots = {
            effect.local_slot
            for build in compiled_slide.animation.builds
            for effect in build.effects
            if effect.local_slot is not None
        }
        self.order = DrawingOrder(
            [
                export_items(state.drawable, self.native_groups, slots)
                for state in compiled_slide.states
            ]
        )
        self.states = self.order.states
        self.groups: dict[GroupAddress, Any] = {}
        self.targets: ShapeTargets = {}

    def write(self) -> None:
        for item in self.states[0].values():
            if not isinstance(item.node, DrawableGroup):
                self.add_shape(item.node, OPENING)
        if not self.compiled.is_animated:
            self._rotate_groups()
            return

        self._register_motion_spaces()
        animation = plan(self.compiled.animation, location=self.location)
        builds = []
        for step, build in enumerate(animation.builds, start=1):
            with self.location.context(step):
                lowered = _regroup(
                    build, self.states[step - 1], self.states[step], self.spaces.keys()
                )
            builds.append(lowered)
            self.order.begin_build(
                step,
                {b.identity for b in lowered.behaviors if b.replacement is not None},
            )
            for index, behavior in enumerate(lowered.behaviors):
                if behavior.replacement is None:
                    continue
                self.add_shape(
                    behavior.replacement,
                    (step, index),
                    local_slot=behavior.local_slot,
                    geometry=behavior.after,
                )

        self.order.finish()
        self._rotate_groups()
        append_timing(
            self.slide,
            self.compiled.initial.drawable.bounds,
            self._group_visibility(tuple(builds)),
            self.targets,
            self.location,
        )

    def _rotate_groups(self) -> None:
        # python-pptx recalculates group bounds as shapes arrive. Set the
        # layout pivot last so asymmetric padding rotates about the label center.
        for address, group in self.groups.items():
            self._rotate_group(address, group)

    @staticmethod
    def _rotate_group(address: GroupAddress, group: Any) -> None:
        key = address[-1]
        if key.pivot is None:
            return
        transform = group.element.grpSpPr.xfrm
        for axis, extent, pivot in (
            ("x", "cx", emu(key.pivot.x)),
            ("y", "cy", emu(key.pivot.y)),
        ):
            start = getattr(transform.off, axis)
            end = start + getattr(transform.ext, extent)
            radius = max(pivot - start, end - pivot, 1)
            for origin in (transform.off, transform.chOff):
                setattr(origin, axis, pivot - radius)
            for size in (transform.ext, transform.chExt):
                setattr(size, extent, 2 * radius)
        group.rotation = key.rotation

    def _add_group(self, containers: Any, item: ExportItem, build_index: int) -> Any:
        group = containers.add_group_shape()
        group.name = _version_name(item.node.identity, build_index)
        self.names.assign((group,), item.node, item.name, build_index)
        if item.node.metadata.shadow is not None:
            apply_shadow(
                group.element.grpSpPr,
                item.node.metadata.shadow,
                "a:scene3d",
                "a:extLst",
            )
        return group

    def _link_run(self, run: Any, link: SlideLink) -> None:
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT

        target = self.resolve(link)
        if target is not None:
            relationship = self.slide.part.relate_to(target.part, RT.SLIDE)
            element = run._r.get_or_add_rPr().add_hlinkClick(relationship)
            element.set("action", "ppaction://hlinksldjump")
            if link.tooltip:
                element.set("tooltip", link.tooltip)

    def _emit(
        self,
        tree: Any,
        node: Drawable,
        build_index: int,
        label: str | None,
        inherited_link: SlideLink | None,
    ) -> tuple[Any, ...]:
        if isinstance(node, DrawableGroup):
            return self._emit_artwork(tree, node, build_index, label, inherited_link)
        # Shape actions cover every run, including explicit optional links
        # with no target in this export. For mixed content, apply the
        # inherited action only to runs without their own destination.
        link = node.metadata.link or inherited_link
        mixed = link is not None and has_inline_links(
            node.source
            if isinstance(node, NativeGraphic)
            and isinstance(node.source, DrawableTable)
            else node
        )

        def link_run(run: Any, override: SlideLink | None) -> None:
            destination = override or (link if mixed else None)
            if destination is not None:
                self._link_run(run, destination)

        shapes = add_shapes(
            tree,
            node,
            self.location.number,
            name=_version_name(node.identity, build_index),
            link_run=link_run,
        )
        if isinstance(node, DrawableMath):
            (shape,) = shapes
            self.equations.append((shape.element, node))
        self.names.assign(shapes, node, node.metadata.name or label, build_index)
        if (
            not mixed
            and link is not None
            and (target := self.resolve(link)) is not None
        ):
            for shape in walk_shapes(shapes):
                if hasattr(shape, "shapes"):
                    continue
                action = shape.click_action
                action.target_slide = target
                if link.tooltip:
                    action._hlink.set("tooltip", link.tooltip)
        return shapes

    def _emit_artwork(
        self,
        tree: Any,
        root: DrawableGroup,
        step: int,
        label: str | None,
        inherited_link: SlideLink | None,
    ) -> tuple[Any, ...]:
        """Emit a temporary slot subtree under one animation target."""
        groups: dict[GroupAddress, Any] = {}
        shadows = {n.identity for n in root.walk() if n.metadata.shadow is not None}
        roots = []
        for item in export_items(root, shadows, set()).values():
            container = groups[item.parent].shapes if item.parent else tree
            if isinstance(item.node, DrawableGroup):
                group = self._add_group(container, item, step)
                groups[item.group_address] = group
                if not item.parent:
                    roots.append(group)
            else:
                parts = self._emit(
                    container,
                    item.node,
                    step,
                    item.name or (None if item.parent else label),
                    inherited_link,
                )
                if not item.parent:
                    roots.extend(parts)
        for address, group in reversed(groups.items()):
            self._rotate_group(address, group)
        return tuple(roots)

    def shape_tree(self, parent: GroupAddress, build_index: int) -> Any:
        if not parent:
            return self.slide.shapes
        if parent not in self.groups:
            state = self.states[build_index]
            item = state[parent[-1].identity]
            containers = self.shape_tree(item.parent, build_index)
            group = self._add_group(containers, item, build_index)
            self.groups[parent] = group
            self.order.record(
                containers, item.parent, item.node.identity, (group,), state
            )
        return self.groups[parent].shapes

    def add_shape(
        self,
        node: Drawable,
        version: Version,
        *,
        local_slot: str | None = None,
        geometry: Bounds | None = None,
    ) -> None:
        build_index, _ = version
        with self.location.context(build_index):
            reference = node.identity
            intermediate = local_slot is not None and (
                reference not in self.states[build_index]
                and reference not in self.states[max(0, build_index - 1)]
            )
            if intermediate:
                assert local_slot is not None
                reference = local_slot
            anchor_step = build_index
            if reference not in self.states[anchor_step] and build_index:
                anchor_step -= 1
            state = self.states[anchor_step]
            item = state[reference]
            parent = item.parent
            if intermediate and (
                item.node.metadata.grouped or reference in self.native_groups
            ):
                parent = item.group_address
            tree = self.shape_tree(parent, anchor_step)
            link = item.node.metadata.link if intermediate else None
            shapes = self._emit(tree, node, build_index, item.name, link)
            space = next(
                (
                    self.spaces[key.identity]
                    for key in reversed(parent)
                    if key.identity in self.spaces
                ),
                None,
            )
            bounds = node.bounds
            if space is not None:
                bounds = (
                    geometry
                    if geometry is not None
                    else space.local_bounds(bounds, anchor_step)
                )
                origin = space.origins[0]
                dx = emu(origin.x + bounds.x - node.bounds.x)
                dy = emu(origin.y + bounds.y - node.bounds.y)
                if dx or dy:
                    for shape in shapes:
                        shape.left += dx
                        shape.top += dy
                    tree._recalculate_extents()
            ids = tuple(shape.shape_id for shape in shapes)
            self.targets[(node.identity, version)] = ShapeTarget(ids, bounds)
            self.order.record(
                tree,
                parent,
                node.identity,
                shapes,
                state if build_index and parent == item.parent else None,
                slot=reference if intermediate and parent == item.parent else None,
            )

    def _register_motion_spaces(self) -> None:
        for identity, space in self.spaces.items():
            endpoints = [
                (i, state[identity])
                for i, state in enumerate(self.states)
                if identity in state
            ]
            addresses = {item.group_address for _, item in endpoints}
            if len(addresses) != 1:
                raise ValueError(
                    f"{identity}: moving views must retain the same PowerPoint group"
                )
            (address,) = addresses
            self.shape_tree(address, endpoints[0][0])
            origin = space.origins[0]
            bounds = Bounds(origin.x, origin.y, pt(0), pt(0))
            if space.parent is not None:
                bounds = self.spaces[space.parent].local_bounds(bounds, 0)
            self.targets[(identity, OPENING)] = ShapeTarget(
                (self.groups[address].shape_id,), bounds
            )

    def _group_visibility(self, builds: tuple[PptxBuild, ...]) -> tuple[PptxBuild, ...]:
        # Explicitly hide inactive versions so their shadows cannot show through
        # before their children enter or after their children leave.
        styles: dict[str, set[ResolvedShadow | None]] = {}
        for address in self.groups:
            key = address[-1]
            styles.setdefault(key.identity, set()).add(key.shadow)
        changing = {identity for identity, values in styles.items() if len(values) > 1}
        if not changing:
            return builds

        active: list[set[int]] = []
        for state in self.states:
            active_groups: set[int] = set()
            for item in state.values():
                if isinstance(item.node, DrawableGroup):
                    continue
                for depth, key in enumerate(item.parent, start=1):
                    if key.identity not in changing:
                        continue
                    shape_id = self.groups[item.parent[:depth]].shape_id
                    active_groups.add(shape_id)
            active.append(active_groups)
        for shape_id in active[0]:
            self.targets[(f"pptx:group:{shape_id}", OPENING)] = ShapeTarget((shape_id,))
        result = []
        for step, build in enumerate(builds, start=1):
            before, after = active[step - 1], active[step]
            behaviors = list(build.behaviors)
            for shape_id in sorted(before ^ after):
                identity = f"pptx:group:{shape_id}"
                if shape_id in after:
                    version = (step, len(behaviors))
                    self.targets[(identity, version)] = ShapeTarget((shape_id,))
                    kind = PptxBehaviorKind.APPEAR
                else:
                    kind = PptxBehaviorKind.DISAPPEAR
                behaviors.append(PptxBehavior(identity, kind, 0, 0))
            result.append(replace(build, behaviors=tuple(behaviors)))
        return tuple(result)


def _regroup(
    build: PptxBuild,
    before: dict[str, ExportItem],
    after: dict[str, ExportItem],
    spaces: AbstractSet[str],
) -> PptxBuild:
    """Enforce PowerPoint stacking after resolving the visual timeline."""
    behaviors = list(build.behaviors)
    indices = {behavior.identity: i for i, behavior in enumerate(behaviors)}
    reordered = reordered_shapes(before, after)
    for identity, new in after.items():
        if identity not in before:
            continue
        old = before[identity]
        if (old.parent == new.parent and identity not in reordered) or isinstance(
            new.node, DrawableGroup
        ):
            continue
        if isinstance(new.node, NativeGraphic):
            raise incompatible(
                new.node.source, "changes native stacking order across slide builds"
            )
        if old.parent != new.parent and any(
            key.identity in spaces for key in (*old.parent, *new.parent)
        ):
            raise ValueError(
                f"{identity}: cannot change PowerPoint groups within a motion space"
            )
        index = indices.get(identity)
        if index is not None:
            original = behaviors[index]
            if original.local_slot is not None:
                raise ValueError(
                    f"Build slot {original.local_slot} changes PowerPoint groups during its animation"
                )
            if original.replacement is not None:
                continue
            if old.parent == new.parent and original.kind in (
                PptxBehaviorKind.MOTION,
                PptxBehaviorKind.DISCRETE,
            ):
                # As for retargeted links, finish the original motion before
                # swapping in the shape at its new stacking position.
                behaviors[index] = replace(original, replacement=new.node)
                continue
        # A layer change requires a new native shape even if an authored
        # content update was superseded and the two visible states are equal.
        replacement = PptxBehavior(
            identity, PptxBehaviorKind.DISCRETE, 0, 0, replacement=new.node
        )
        if index is None:
            behaviors.append(replacement)
        else:
            behaviors[index] = replacement
    return replace(build, behaviors=tuple(behaviors))
