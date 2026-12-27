"""Render compiled slide builds into a looping GIF."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from io import BytesIO
from math import isfinite
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageChops

from .._diagnostics import SlideLocation
from ..animation._playback import Playback
from . import svg
from ._raster import Rasterizer
from ._raster import rasterizer as _rasterizer
from ._slide_states import select_slide

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide
    from ..drawables import Drawable


def _artwork(slide: CompiledSlide) -> Iterator[Drawable]:
    for state in slide.states:
        yield state.drawable
    for build in slide.animation.builds:
        for effect in build.effects:
            for visual in (effect.before, effect.after):
                if visual is not None:
                    yield visual.drawable


def _palette(
    frames: list[bytes], decode: Callable[[bytes], Image.Image]
) -> Image.Image:
    # Sample across the sequence so long animations keep a bounded palette
    # input and retain consistent colors between frames.
    samples = frames[:: (len(frames) + 63) // 64]
    if samples[-1] is not frames[-1]:
        samples.append(frames[-1])
    # Summarize each full-resolution frame in color space so even isolated
    # pixels contribute. Keep only the palette entries from each frame.
    colors = bytearray()
    for sample in samples:
        entries = decode(sample).quantize(colors=256).getpalette()
        assert entries is not None
        colors.extend(entries)
    sheet = Image.frombytes("RGB", (len(colors) // 3, 1), bytes(colors))
    return sheet.quantize(colors=256)


def _milliseconds(value: float, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise TypeError(f"{name} must be a duration in seconds")
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return round(value * 1000)


def write_gif(
    deck: CompiledDeck,
    path: str | PathLike[str],
    *,
    slide: int = 1,
    width: int | None = None,
    click_hold: float = 1,
    end_hold: float = 2,
    crop: tuple[int, int, int, int] | None = None,
    rasterizer: Rasterizer = "librsvg",
) -> Path:
    """Replay one compiled slide with automatic pauses at presenter clicks."""
    compiled = select_slide(deck, slide)
    hold = _milliseconds(click_hold, "click_hold")
    final_hold = _milliseconds(end_hold, "end_hold")
    if crop is not None and (
        len(crop) != 4 or any(type(value) is not int for value in crop)
    ):
        raise TypeError("GIF crop must be four integer pixel coordinates")
    target = Path(path)
    location = SlideLocation(slide, compiled.label)
    with (
        location.context(),
        _rasterizer(_artwork(compiled), width, rasterizer) as convert,
    ):
        playback = Playback(compiled, hold)
        # Retain discrete typing events between interpolation samples. Round
        # to 20 ms and avoid zero delays in the encoded GIF.
        times = playback.sample_times(interval_ms=40, quantum_ms=20)

        def decode(data: bytes) -> Image.Image:
            with Image.open(BytesIO(data)) as image:
                frame: Image.Image = image.convert("RGB")
            if crop is not None:
                left, top, right, bottom = crop
                if not (
                    0 <= left < right <= frame.width
                    and 0 <= top < bottom <= frame.height
                ):
                    raise ValueError("GIF crop is outside the rendered slide")
                frame = frame.crop(crop)
            return frame

        # Keep the sampled frames compressed until palette sampling and GIF
        # encoding to avoid holding a full RGB canvas for every timestamp.
        frames = [convert(svg._render_frame(playback.frame(time))) for time in times]
        sampled = dict(zip(times, frames))
        for step, time in playback.settled_steps():
            with location.context(step):
                actual = sampled.get(time)
                if actual is None:
                    actual = convert(svg._render_frame(playback.frame(time)))
                expected = convert(svg.render(compiled.states[step].drawable))
                if ImageChops.difference(decode(actual), decode(expected)).getbbox():
                    raise ValueError(
                        "Animation does not finish at the authored slide state"
                    )
        durations = [right - left for left, right in zip(times, times[1:])]
        durations.append(max(20, round(final_hold / 10) * 10))
        palette = _palette(frames, decode)
        indexed = (
            decode(frame).quantize(palette=palette, dither=Image.Dither.NONE)
            for frame in frames
        )
        encoded = BytesIO()
        next(indexed).save(
            encoded,
            format="GIF",
            save_all=True,
            append_images=indexed,
            duration=durations,
            loop=0,
        )
        target.write_bytes(encoded.getvalue())
    return target
