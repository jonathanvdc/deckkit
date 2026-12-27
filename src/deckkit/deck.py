"""An immutable, ordered presentation of slides."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from itertools import islice
from os import PathLike
from typing import TYPE_CHECKING, Any, Protocol, overload

from .effects import ShadowFallback
from .structure import DeckOutline, SectionInfo, SlideLocation, section_runs
from .theme import Theme
from .units import Length, pt, require_length
from .views.slide import Slide


class _Notes(Protocol):
    def items(self) -> Iterable[tuple[int | str, str | None]]: ...


if TYPE_CHECKING:
    from pathlib import Path

    from .animation import StepEnum
    from .backends._raster import Rasterizer
    from .compiler import CompiledDeck
    from .context import State
    from .fonts import EmbeddedFont, FontResolver
    from .inspection import DeckInspection
    from .measurement import TextMeasurer
    from .variables import Variable


@dataclass(frozen=True, init=False)
class Section:
    """A titled group of slides, with an optional stable key."""

    title: str
    slides: tuple[Slide, ...]
    key: str | None

    def __init__(
        self, title: str, slides: Iterable[Slide], *, key: str | None = None
    ) -> None:
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Section title must be a nonempty string")
        if key is not None and (not isinstance(key, str) or not key.strip()):
            raise ValueError("Section key must be a nonempty string")
        items = tuple(slides)
        if not items:
            raise ValueError("Section must contain at least one slide")
        if not all(isinstance(v, Slide) for v in items):
            raise TypeError("Section entries must be Slide instances")
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "slides", items)
        object.__setattr__(self, "key", key)


def _group_openers(entries: Iterable[Slide | Section]) -> Iterator[Slide | Section]:
    """A top-level opener starts a section ending at the next section boundary."""
    from .views.slides import SectionSlide

    opener: SectionSlide | None = None
    members: list[Slide] = []
    for entry in entries:
        if isinstance(entry, (Section, SectionSlide)) and opener is not None:
            yield Section(opener.section_title, members, key=opener.slide_key)
            opener = None
            members = []
        if isinstance(entry, SectionSlide):
            opener = entry
        if opener is not None and isinstance(entry, Slide):
            members.append(entry)
        else:
            yield entry
    if opener is not None:
        yield Section(opener.section_title, members, key=opener.slide_key)


def _flatten(
    entries: Iterable[Slide | Section],
) -> tuple[tuple[Slide, ...], DeckOutline]:
    items: list[Slide] = []
    locations = []
    number = 0
    keys: set[str] = set()
    for entry in _group_openers(entries):
        section = None
        if isinstance(entry, Section):
            if entry.key is not None:
                if entry.key in keys:
                    raise ValueError(f"Duplicate section key {entry.key!r}")
                keys.add(entry.key)
            number += 1
            section = SectionInfo(
                entry.title, entry.key, number, len(items) + 1, len(entry.slides)
            )
            slides = entry.slides
        elif isinstance(entry, Slide):
            slides = (entry,)
        else:
            raise TypeError("Deck entries must be Slide or Section instances")
        for slide in slides:
            items.append(slide)
            locations.append(SlideLocation.for_slide(slide, len(items), section))
    return tuple(items), DeckOutline(tuple(locations))


def _entries(
    slides: tuple[Slide, ...], locations: tuple[SlideLocation, ...]
) -> Iterator[Slide | Section]:
    remaining = iter(slides)
    for section, group in section_runs(locations):
        members = islice(remaining, len(group))
        if section is None:
            yield from members
        else:
            yield Section(section.title, members, key=section.key)


@dataclass(frozen=True, init=False)
class Deck(Sequence[Slide]):
    """An ordered presentation. Each deck defaults to its own Clarity theme."""

    entries: tuple[Slide | Section, ...]
    slides: tuple[Slide, ...] = field(init=False, repr=False)
    outline: DeckOutline = field(init=False, repr=False)
    theme: Theme
    width: Length
    height: Length
    variables: tuple[Variable[Any], ...]

    def __init__(
        self,
        entries: Iterable[Slide | Section],
        *,
        theme: Theme | None = None,
        width: Length = pt(960),
        height: Length = pt(540),
        variables: Iterable[Variable[Any]] = (),
    ) -> None:
        from .variables import Variable

        source = tuple(entries)
        items, outline = _flatten(source)
        object.__setattr__(self, "entries", source)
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
        object.__setattr__(self, "outline", outline)
        object.__setattr__(self, "slides", items)
        object.__setattr__(self, "theme", theme)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        object.__setattr__(self, "variables", registered_variables)

    def slide(self, number: int | str) -> Slide:
        """Select by one-based number or key. Sequence indexing stays zero-based."""
        return self.slides[self.outline.slide(number).number - 1]

    def section(self, key: str) -> Deck:
        """Return the section as an independently compilable deck."""
        numbers = self.outline.section(key).slide_numbers
        return self[numbers.start - 1 : numbers.stop - 1]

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
            if range(len(self))[index] == range(len(self)):
                return self
            selected = _entries(self.slides[index], self.outline.locations[index])
            return replace(self, entries=tuple(selected))
        return self.slides[index]

    def with_notes(
        self,
        notes: _Notes,
    ) -> Deck:
        """Apply sparse speaker notes by key or one-based number."""
        slides = list(self.slides)
        updated: set[int] = set()
        for address, text in notes.items():
            number = self.outline.slide(address).number
            if number in updated:
                raise ValueError(f"Multiple notes for slide {number}")
            updated.add(number)
            slides[number - 1] = slides[number - 1].with_notes(text)
        # Leave implicit openers implicit so future additions inherit them.
        remaining = iter(slides)
        entries = tuple(
            replace(entry, slides=tuple(islice(remaining, len(entry.slides))))
            if isinstance(entry, Section)
            else next(remaining)
            for entry in self.entries
        )
        return replace(self, entries=entries)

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
        step: int | StepEnum = 0,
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
        step: int | StepEnum = 0,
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
