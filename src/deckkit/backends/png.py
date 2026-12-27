"""Raster previews of authored slide states."""

from __future__ import annotations

from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from . import svg
from ._raster import Rasterizer
from ._raster import rasterizer as _rasterizer
from ._slide_states import state_paths

if TYPE_CHECKING:
    from ..animation import StepEnum
    from ..compiler import CompiledDeck


def write_png(
    deck: CompiledDeck,
    path: str | PathLike[str],
    *,
    slide: int | str = 1,
    step: int | StepEnum = 0,
    width: int | None = None,
    rasterizer: Rasterizer = "librsvg",
) -> Path:
    """Write one state from an already compiled deck as a PNG."""
    compiled = deck.slide(slide)
    state = compiled.state(step)
    artwork = state.drawable
    target = Path(path)
    with (
        compiled.location.context(state.step),
        _rasterizer((artwork,), width, rasterizer) as convert,
    ):
        target.write_bytes(convert(svg.render(artwork)))
    return target


def write_pngs(
    deck: CompiledDeck,
    directory: str | PathLike[str],
    *,
    all_states: bool = False,
    width: int | None = None,
    rasterizer: Rasterizer = "librsvg",
) -> tuple[Path, ...]:
    """Write numbered PNGs in slide and build order from a compiled deck."""
    states = tuple(state_paths(deck, Path(directory), "png", all_states))
    with _rasterizer(
        (state.drawable for _, _, state, _ in states), width, rasterizer
    ) as convert:
        for location, step, state, path in states:
            with location.context(step):
                path.write_bytes(convert(svg.render(state.drawable)))
    return tuple(path for _, _, _, path in states)
