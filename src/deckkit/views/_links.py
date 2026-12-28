"""Shared navigation for whole placements and individual text fragments."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import overload

from typing_extensions import Self

from ..structure import SlideLink


class Linkable(ABC):
    __slots__ = ()

    @overload
    def link_to(
        self, slide: str, *, tooltip: str | None = None, optional: bool = False
    ) -> Self: ...
    @overload
    def link_to(
        self, *, section: str, tooltip: str | None = None, optional: bool = False
    ) -> Self: ...

    def link_to(
        self,
        slide: str | None = None,
        *,
        section: str | None = None,
        tooltip: str | None = None,
        optional: bool = False,
    ) -> Self:
        """Make this content jump to a slide or section by key."""
        return self._with_link(SlideLink(slide, section, tooltip, optional))

    @abstractmethod
    def _with_link(self, link: SlideLink) -> Self: ...
