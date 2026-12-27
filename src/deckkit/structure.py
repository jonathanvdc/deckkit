"""Stable slide addresses shared by authors, compilation, inspection and export."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import groupby
from typing import TYPE_CHECKING, Optional

from ._selection import require_slide_number, slide_at
from .tokens import DesignToken

if TYPE_CHECKING:
    from .views import Slide


def validate_heading(title: str, key: str | None) -> None:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Section title must be a nonempty string")
    if key is not None and (not isinstance(key, str) or not key.strip()):
        raise ValueError("Section key must be a nonempty string")


@dataclass(frozen=True)
class SectionInfo:
    """A contiguous slide range with one-based section and slide numbers."""

    title: str
    key: str | None
    number: int
    first_slide: int
    slide_count: int

    def __post_init__(self) -> None:
        validate_heading(self.title, self.key)
        for n in (self.number, self.first_slide, self.slide_count):
            if type(n) is not int or n < 1:
                raise ValueError(
                    "Section numbers and slide counts must be positive integers"
                )

    @property
    def slide_numbers(self) -> range:
        return range(self.first_slide, self.first_slide + self.slide_count)


@dataclass(frozen=True)
class SlideLocation:
    number: int
    label: str | None = None
    key: str | None = None
    section: SectionInfo | None = None

    def __post_init__(self) -> None:
        require_slide_number(self.number)
        if self.number < 1:
            raise ValueError("Slide number must be positive")
        if self.key is not None and (
            not isinstance(self.key, str) or not self.key.strip()
        ):
            raise ValueError("Slide keys must be nonempty")

    @classmethod
    def for_slide(
        cls, slide: Slide, number: int, section: SectionInfo | None = None
    ) -> SlideLocation:
        return cls(number, slide._diagnostic_label(), slide.slide_key, section)

    @contextmanager
    def context(self, step: int | None = None) -> Iterator[None]:
        try:
            yield
        except Exception as error:
            # Export can call a helper that already knows the specific build.
            if not vars(error).get("_deckkit_slide_context"):
                message = f"Slide {self.number}"
                if self.key is not None:
                    message += f" [{self.key!r}]"
                if self.label:
                    message += f" ({self.label})"
                if step == 0:
                    message += ", opening state"
                elif step is not None:
                    message += f", build step {step}"

                vars(error)["_deckkit_slide_context"] = True
                if (
                    type(error).__str__ is BaseException.__str__
                    and len(error.args) == 1
                    and isinstance(error.args[0], str)
                ):
                    error.args = (f"{message}: {error.args[0]}",)
                elif callable(add_note := getattr(error, "add_note", None)):
                    add_note(message)
                else:
                    # Keep structured exceptions such as KeyError intact on Python 3.9.
                    context = _SlideContext(message)
                    context.__cause__ = error.__cause__ or error.__context__
                    raise error from context
            raise


class _SlideContext(Exception):
    """A traceback context for exceptions that need to retain their arguments."""


def section_runs(
    locations: Iterable[SlideLocation],
) -> Iterator[tuple[SectionInfo | None, tuple[SlideLocation, ...]]]:
    """Only share an anonymous heading within the same source section.

    A keyed section may span independently compiled pieces with different
    numbering. Adjacent pieces must agree about the section title.
    """

    def identity(location: SlideLocation) -> str | int | None:
        section = location.section
        if section is None:
            return None
        return section.key if section.key is not None else id(section)

    for _, group in groupby(locations, identity):
        batch = tuple(group)
        section = batch[0].section
        if section is not None and any(
            item.section and item.section.title != section.title for item in batch
        ):
            raise ValueError(f"Conflicting titles for section {section.key!r}")
        yield section, batch


@dataclass(frozen=True)
class DeckOutline:
    """Presentation order and key lookup, independent of slide contents."""

    locations: tuple[SlideLocation, ...]

    def __post_init__(self) -> None:
        seen = set()
        for number, location in enumerate(self.locations, 1):
            if number != location.number:
                raise ValueError("Slide numbers must be consecutive starting at one")
            if location.key is not None:
                if location.key in seen:
                    raise ValueError(f"Duplicate slide key {location.key!r}")
                seen.add(location.key)

        section_keys: set[str] = set()
        ordinal = 0
        for section, batch in section_runs(self.locations):
            if section is None:
                continue
            ordinal += 1
            if section.key is not None:
                if section.key in section_keys:
                    raise ValueError(f"Duplicate section key {section.key!r}")
                section_keys.add(section.key)
            if (
                section.number != ordinal
                or section.first_slide != batch[0].number
                or section.slide_count != len(batch)
                or any(item.section != section for item in batch)
            ):
                raise ValueError(
                    f"Inconsistent slide range for section {section.title!r}"
                )

    @classmethod
    def reindex(cls, locations: Iterable[SlideLocation]) -> DeckOutline:
        """Renumber a selection or expansion, keeping contiguous sections together."""
        result: list[SlideLocation] = []
        number = 0
        for section, batch in section_runs(locations):
            if section is not None:
                number += 1
                # Reuse an unchanged heading. Every location in this run
                # must point to one instance, even after a partial reorder.
                if (section.number, section.first_slide, section.slide_count) != (
                    number,
                    len(result) + 1,
                    len(batch),
                ):
                    section = replace(
                        section,
                        number=number,
                        first_slide=len(result) + 1,
                        slide_count=len(batch),
                    )
            for item in batch:
                index = len(result) + 1
                if item.number != index or item.section is not section:
                    item = replace(item, number=index, section=section)
                result.append(item)
        return cls(tuple(result))

    @cached_property
    def sections(self) -> tuple[SectionInfo, ...]:
        return tuple(
            section
            for section, _ in section_runs(self.locations)
            if section is not None
        )

    def section(self, key: str) -> SectionInfo:
        if not isinstance(key, str):
            raise TypeError("Section keys must be strings")
        for section in self.sections:
            if section.key == key:
                return section
        raise KeyError(f"Unknown section key {key!r}")

    @cached_property
    def _by_key(self) -> dict[str, SlideLocation]:
        return {loc.key: loc for loc in self.locations if loc.key is not None}

    def slide(self, number: int | str) -> SlideLocation:
        """Resolve a one-based number or a stable slide key."""
        if isinstance(number, str):
            try:
                return self._by_key[number]
            except KeyError:
                raise KeyError(f"Unknown slide key {number!r}") from None
        return slide_at(self.locations, number)


CurrentSlide = DesignToken[SlideLocation](
    "presentation.slide", lambda _: SlideLocation(1), value_type=SlideLocation
)
CurrentOutline = DesignToken[Optional[DeckOutline]](
    "presentation.outline", lambda _: None, value_type=(DeckOutline, type(None))
)


@dataclass(frozen=True)
class SlideLink:
    """An internal navigation action. Resolve keys against the final deck."""

    slide: str | None = None
    section: str | None = None
    tooltip: str | None = None
    optional: bool = False

    def __post_init__(self) -> None:
        if (self.slide is None) == (self.section is None):
            raise ValueError("A link needs exactly one slide or section key")
        key = self.slide if self.slide is not None else self.section
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Link targets must be nonempty keys")
        if self.tooltip is not None and not isinstance(self.tooltip, str):
            raise TypeError("Link tooltip must be a string")

        if self.tooltip and any(
            ord(c) < 32
            and c not in "\t\n\r"
            or 0xD800 <= ord(c) <= 0xDFFF
            or c in "\ufffe\uffff"
            for c in self.tooltip
        ):
            raise ValueError("Link tooltip contains an invalid XML character")
        if not isinstance(self.optional, bool):
            raise TypeError("optional must be a boolean")

    def resolve(self, outline: DeckOutline) -> SlideLocation | None:
        try:
            if self.slide is not None:
                return outline.slide(self.slide)
            assert self.section is not None
            return outline.slide(outline.section(self.section).first_slide)
        except KeyError as exc:
            if self.optional:
                return None
            raise ValueError(f"Unresolved link. {exc.args[0]}") from exc
