"""Replace compatible vector layers with atomic native PowerPoint graphics."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..compiler import CompiledSlide
from ..drawables import Drawable, DrawableGroup
from ..drawables.chart import DrawableChart
from ..drawables.table import DrawableTable
from ..structure import SlideLocation


@dataclass(frozen=True)
class NativeGraphic(Drawable):
    """A single export item replacing the graphic's vector layers."""

    source: DrawableTable | DrawableChart


def incompatible(source: DrawableTable | DrawableChart, reason: str) -> ValueError:
    kind = "table" if isinstance(source, DrawableTable) else "chart"
    return ValueError(
        f"Native PowerPoint {kind} {source.identity} {reason}. Use pptx='shapes' for this {kind}."
    )


def lower_native_graphics(
    slide: CompiledSlide, location: SlideLocation
) -> CompiledSlide:
    """Keep static native graphics atomic while the rest of the slide can build."""
    snapshots = [
        {
            node.identity: node
            for node in state.drawable.walk()
            if isinstance(node, (DrawableTable, DrawableChart))
        }
        for state in slide.states
    ]
    graphics = {
        identity: graphic for state in snapshots for identity, graphic in state.items()
    }
    for identity, graphic in graphics.items():
        first = snapshots[0].get(identity)
        for step, snapshot in enumerate(snapshots):
            current = snapshot.get(identity)
            with location.context(step):
                if current is not None:
                    if (
                        isinstance(current, DrawableChart)
                        and current.native_error is not None
                    ):
                        raise incompatible(current, current.native_error)
                    if (
                        current.metadata.opacity != 1
                        or current.metadata.shadow is not None
                    ):
                        raise incompatible(current, "uses opacity or a shadow")
                if current != first or (
                    isinstance(current, DrawableTable)
                    and isinstance(first, DrawableTable)
                    and current.wrap_spaces != first.wrap_spaces
                ):
                    raise incompatible(graphic, "changes across slide builds")
    targets: dict[str, int] = {}
    for step, build in enumerate(slide.animation.builds, start=1):
        for effect in build.effects:
            targets.setdefault(effect.identity, step)
            if effect.local_slot is not None and effect.after is not None:
                for child in effect.after.drawable.walk():
                    if isinstance(child, (DrawableTable, DrawableChart)):
                        with location.context(step):
                            raise incompatible(child, "contains animated content")
    if not graphics:
        return slide
    for graphic in graphics.values():
        first_step = min(
            (
                targets[node.identity]
                for node in graphic.walk()
                if node.identity in targets
            ),
            default=None,
        )
        if first_step is not None:
            with location.context(first_step):
                raise incompatible(graphic, "contains animated content")

    def lower(node: Drawable) -> Drawable:
        if isinstance(node, (DrawableTable, DrawableChart)):
            return NativeGraphic(node.identity, node.bounds, node.metadata, node)
        if isinstance(node, DrawableGroup):
            children = tuple(lower(child) for child in node.children)
            if any(
                before is not after for before, after in zip(node.children, children)
            ):
                return replace(node, children=children)
        return node

    return replace(
        slide,
        states=tuple(
            replace(state, drawable=lower(state.drawable)) for state in slide.states
        ),
    )
