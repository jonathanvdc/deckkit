"""Prepare PowerPoint shadows and optional per-state shadow images."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from shutil import which
from subprocess import run

from PIL import Image

from .._diagnostics import SlideLocation
from ..animation import EffectInstance, EffectKind, VisualState
from ..compiler import CompiledSlide, _visual_properties
from ..drawables import (
    Bounds,
    Drawable,
    DrawableConnector,
    DrawableEllipse,
    DrawableGroup,
    DrawableImage,
    DrawableLine,
    DrawableMetadata,
    DrawablePath,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from ..effects import ShadowFallback
from . import svg


def _visible(node: Drawable) -> bool:
    if node.metadata.opacity == 0:
        return False
    if isinstance(node, (DrawableGroup, DrawableRichText)):
        return any(_visible(child) for child in node.children)
    if isinstance(node, (DrawableRectangle, DrawableEllipse, DrawablePath)):
        fill = node.color if isinstance(node, DrawableRectangle) else node.fill
        return (fill is not None and node.fill_opacity > 0) or (
            node.stroke is not None
            and node.stroke_width.points > 0
            and node.stroke_opacity > 0
        )
    if isinstance(node, DrawableText):
        return bool(node.text.strip())
    if isinstance(node, (DrawableConnector, DrawableLine)):
        return node.width.points > 0 and node.opacity > 0
    return True


def _shadow_image(
    node: Drawable,
    viewport: Bounds,
    cache: dict[str, tuple[Bounds, bytes, tuple[int, int]] | None],
) -> DrawableImage | None:
    markup = svg._render(node, viewport, shadow_only=True)
    if markup not in cache:
        converter = which("rsvg-convert")
        if converter is None:
            raise ValueError("Rasterized PPTX shadows require rsvg-convert (librsvg)")
        result = run(
            [converter, "--dpi-x", "144", "--dpi-y", "144"],
            input=markup.encode(),
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise ValueError(
                f"Could not rasterize shadow on {node.identity}: "
                f"{result.stderr.decode(errors='replace').strip()}"
            )
        with Image.open(BytesIO(result.stdout)) as source:
            rgba = source.convert("RGBA")
        edges = rgba.getchannel("A").getbbox()
        cache[markup] = None
        if edges is not None:
            x, y, right, bottom = edges
            pixel_width = viewport.width / rgba.width
            pixel_height = viewport.height / rgba.height
            bounds = Bounds(
                viewport.x + pixel_width * x,
                viewport.y + pixel_height * y,
                pixel_width * (right - x),
                pixel_height * (bottom - y),
            )
            picture = rgba.crop(edges)
            data = BytesIO()
            picture.save(data, format="PNG")
            cache[markup] = bounds, data.getvalue(), picture.size
    asset = cache[markup]
    if asset is None:
        return None
    bounds, png, pixels = asset
    return DrawableImage(
        f"{node.identity}/shadow",
        bounds,
        DrawableMetadata(),
        bounds,
        png,
        "image/png",
        pixels,
        "contain",
    )


def prepare(
    slide: CompiledSlide, fallback: ShadowFallback, location: SlideLocation
) -> CompiledSlide:
    pictures: dict[str, tuple[Bounds, bytes, tuple[int, int]] | None] = {}
    snapshots: list[dict[str, DrawableImage]] = []
    stripped: list[dict[str, Drawable]] = []
    states = []

    def lower(
        node: Drawable,
        viewport: Bounds,
        images: dict[str, DrawableImage],
        clean_leaves: dict[str, Drawable],
    ) -> Drawable:
        shadow = node.metadata.shadow
        visible = _visible(node) if shadow is not None else False
        rasterize = node.metadata.shadow_clip is not None or (
            fallback is ShadowFallback.RASTERIZE
            and isinstance(
                node, (DrawableGroup, DrawableImage, DrawableText, DrawableRichText)
            )
        )
        if shadow is not None and (rasterize or not visible):
            if visible:
                if fallback is ShadowFallback.ERROR:
                    raise ValueError(
                        f"PPTX cannot render a native shadow on {node.identity}; "
                        "use shadow_fallback=ShadowFallback.RASTERIZE"
                    )
                image = _shadow_image(node, viewport, pictures)
                if image is not None:
                    images[image.identity] = image
            else:
                image = None
            clean = replace(
                node, metadata=replace(node.metadata, shadow=None, shadow_clip=None)
            )
            if isinstance(clean, DrawableGroup):
                children = tuple(
                    lower(child, viewport, images, clean_leaves)
                    for child in clean.children
                )
                return replace(clean, children=((image,) if image else ()) + children)
            clean_leaves[clean.identity] = clean
            if image is not None:
                return DrawableGroup(
                    f"{clean.identity}/effects",
                    clean.bounds,
                    DrawableMetadata(),
                    (image, clean),
                )
            return clean
        if isinstance(node, DrawableGroup):
            children = tuple(
                lower(child, viewport, images, clean_leaves) for child in node.children
            )
            if any(a is not b for a, b in zip(children, node.children)):
                return replace(node, children=children)
        return node

    for step, state in enumerate(slide.states):
        images: dict[str, DrawableImage] = {}
        clean_leaves: dict[str, Drawable] = {}

        with location.context(step):
            states.append(
                replace(
                    state,
                    drawable=lower(
                        state.drawable, state.drawable.bounds, images, clean_leaves
                    ),
                )
            )
        snapshots.append(images)
        stripped.append(clean_leaves)

    if not any(snapshots) and not any(stripped):
        return replace(slide, states=tuple(states))

    builds = []
    for i, build in enumerate(slide.animation.builds):
        effects = []
        for effect in build.effects:
            identity = effect.identity
            left, right = effect.before, effect.after
            if (
                left is not None
                and (clean_left := stripped[i].get(identity)) is not None
            ):
                left = replace(left, drawable=clean_left)
            if (
                right is not None
                and (clean_right := stripped[i + 1].get(identity)) is not None
            ):
                right = replace(right, drawable=clean_right)
            if left is effect.before and right is effect.after:
                effects.append(effect)
            elif left is not None and right is not None:
                if type(left.drawable) is not type(
                    right.drawable
                ) or _visual_properties(left.drawable) != _visual_properties(
                    right.drawable
                ):
                    effects.append(
                        replace(
                            effect, kind=EffectKind.CHANGE, before=left, after=right
                        )
                    )
                elif left.bounds != right.bounds:
                    effects.append(
                        replace(effect, kind=EffectKind.MOVE, before=left, after=right)
                    )
            else:
                effects.append(replace(effect, before=left, after=right))
        before, after = snapshots[i], snapshots[i + 1]
        for identity in sorted(before.keys() | after.keys()):
            old, new = before.get(identity), after.get(identity)
            if old == new:
                continue
            effects.append(
                EffectInstance(
                    identity,
                    EffectKind.INSERT
                    if old is None
                    else EffectKind.REMOVE
                    if new is None
                    else EffectKind.CHANGE,
                    VisualState(old.bounds, old) if old is not None else None,
                    VisualState(new.bounds, new) if new is not None else None,
                )
            )
        builds.append(replace(build, effects=tuple(effects)))
    return replace(
        slide,
        states=tuple(states),
        animation=replace(slide.animation, builds=tuple(builds)),
    )
