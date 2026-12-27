"""An immutable, ordered presentation of slides."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from os import PathLike
from typing import TYPE_CHECKING, Any, overload

from .effects import ShadowFallback
from .structure import DeckOutline, SlideLocation
from .theme import Theme
from .units import Length, pt, require_length
from .views.slide import Slide

if TYPE_CHECKING:
    from pathlib import Path

    from .backends._raster import Rasterizer
    from .compiler import CompiledDeck
    from .context import State
    from .fonts import EmbeddedFont, FontResolver
    from .inspection import DeckInspection
    from .measurement import TextMeasurer
    from .variables import Variable


@dataclass(frozen=True, init=False)
class Deck(Sequence[Slide]):
    """An ordered presentation. Each deck defaults to its own Clarity theme."""

    slides: tuple[Slide, ...]
    outline: DeckOutline
    theme: Theme
    width: Length
    height: Length
    variables: tuple[Variable[Any], ...]

    def __init__(
        self,
        slides: Iterable[Slide],
        *,
        theme: Theme | None = None,
        width: Length = pt(960),
        height: Length = pt(540),
        variables: Iterable[Variable[Any]] = (),
    ) -> None:
        from .variables import Variable

        items = tuple(slides)
        if any(not isinstance(slide, Slide) for slide in items):
            raise TypeError("Deck entries must be Slide instances")
        if theme is None:
            from .themes import ClarityTheme

            theme = ClarityTheme()
        if not isinstance(theme, Theme):
            raise TypeError("Deck theme must be a Theme")
        registered_variables = tuple(variables)
        if any(not isinstance(variable, Variable) for variable in registered_variables):
            raise TypeError("Deck variables must be Variable instances")
        require_length(width)
        require_length(height)
        if width.points <= 0 or height.points <= 0:
            raise ValueError("Deck dimensions must be positive")
        outline = DeckOutline(
            tuple(SlideLocation.for_slide(slide, n) for n, slide in enumerate(items, 1))
        )
        object.__setattr__(self, "outline", outline)
        object.__setattr__(self, "slides", items)
        object.__setattr__(self, "theme", theme)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "variables", registered_variables)

    def slide(self, number: int | str) -> Slide:
        """Select by one-based number or key. Sequence indexing stays zero-based."""
        return self.slides[self.outline.slide(number).number - 1]

    def __len__(self) -> int:
        return len(self.slides)

    def __iter__(self) -> Iterator[Slide]:
        return iter(self.slides)

    @overload
    def __getitem__(self, index: int) -> Slide: ...
    @overload
    def __getitem__(self, index: slice) -> Deck: ...

    def __getitem__(self, index: int | slice) -> Slide | Deck:
        if isinstance(index, slice):
            return Deck(
                self.slides[index],
                theme=self.theme,
                width=self.width,
                height=self.height,
                variables=self.variables,
            )
        return self.slides[index]

    def compile(
        self,
        state: State | None = None,
        *,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        inspect: bool = False,
        trace: bool = False,
    ) -> CompiledDeck:
        """Compile this deck using its theme and canvas configuration."""
        from .compiler import Compiler

        return Compiler(
            self.theme,
            width=self.width,
            height=self.height,
            measurer=measurer,
            font_resolver=font_resolver,
        ).compile_deck(self, state, inspect=inspect, trace=trace)

    def inspect(
        self,
        state: State | None = None,
        *,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        trace: bool = False,
    ) -> DeckInspection:
        """Compile once and expose final layout and drawing queries for every build."""
        return self.compile(
            state,
            measurer=measurer,
            font_resolver=font_resolver,
            inspect=True,
            trace=trace,
        ).inspect()

    def write_pptx(
        self,
        path: str | PathLike[str],
        state: State | None = None,
        *,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        embed_fonts: bool = False,
        embedded_fonts: Sequence[EmbeddedFont] = (),
        shadow_fallback: ShadowFallback = ShadowFallback.ERROR,
    ) -> None:
        """Export PowerPoint, optionally embedding all resolved text faces."""
        from .backends import pptx

        pptx.render(
            self.compile(
                state,
                measurer=measurer,
                font_resolver=font_resolver,
            ),
            path,
            embed_fonts=embed_fonts,
            embedded_fonts=embedded_fonts,
            shadow_fallback=shadow_fallback,
        )

    def write_svg(
        self,
        path: str | PathLike[str],
        state: State | None = None,
        *,
        slide: int | str = 1,
        step: int = 0,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        embed_fonts: bool = False,
    ) -> Path:
        """Write one slide state, with one-based slides and zero-based steps."""
        from .backends import svg

        return svg.write_svg(
            self.compile(state, measurer=measurer, font_resolver=font_resolver),
            path,
            slide=slide,
            step=step,
            embed_fonts=embed_fonts,
        )

    def write_svgs(
        self,
        directory: str | PathLike[str],
        state: State | None = None,
        *,
        all_states: bool = False,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        embed_fonts: bool = False,
    ) -> tuple[Path, ...]:
        """Compile once and write opening states or every build endpoint."""
        from .backends import svg

        return svg.write_svgs(
            self.compile(state, measurer=measurer, font_resolver=font_resolver),
            directory,
            all_states=all_states,
            embed_fonts=embed_fonts,
        )

    def write_png(
        self,
        path: str | PathLike[str],
        state: State | None = None,
        *,
        slide: int | str = 1,
        step: int = 0,
        width: int | None = None,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        rasterizer: Rasterizer = "librsvg",
    ) -> Path:
        """Write one slide state as a PNG, optionally setting its pixel width."""
        from .backends import png

        return png.write_png(
            self.compile(state, measurer=measurer, font_resolver=font_resolver),
            path,
            slide=slide,
            step=step,
            width=width,
            rasterizer=rasterizer,
        )

    def write_pngs(
        self,
        directory: str | PathLike[str],
        state: State | None = None,
        *,
        all_states: bool = False,
        width: int | None = None,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        rasterizer: Rasterizer = "librsvg",
    ) -> tuple[Path, ...]:
        """Compile once and write opening states or every build endpoint as PNG."""
        from .backends import png

        return png.write_pngs(
            self.compile(state, measurer=measurer, font_resolver=font_resolver),
            directory,
            all_states=all_states,
            width=width,
            rasterizer=rasterizer,
        )

    def write_gif(
        self,
        path: str | PathLike[str],
        state: State | None = None,
        *,
        slide: int | str = 1,
        width: int | None = None,
        click_hold: float = 1,
        end_hold: float = 2,
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
        rasterizer: Rasterizer = "librsvg",
    ) -> Path:
        """Replay one slide's builds in a loop, with pauses measured in seconds."""
        from .backends import gif

        return gif.write_gif(
            self.compile(state, measurer=measurer, font_resolver=font_resolver),
            path,
            slide=slide,
            width=width,
            click_hold=click_hold,
            end_hold=end_hold,
            rasterizer=rasterizer,
        )
