"""Inspection of compiled presentation endpoints without reevaluating views."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation
from .._selection import slide_at, state_at
from ..animation import StepEnum
from ..drawables import Drawable
from ..units import Length
from .checks import Check, SlideCheck, check_boundaries, check_layout
from .comparison import DEFAULT_TOLERANCE, BuildComparison
from .diagnostics import DiagnosticLocation, Diagnostics
from .overlay import LayoutOverlay, OverlayGroup, OverlayRoot
from .queries import DrawingQuery
from .snapshot import LayoutNode, LayoutSnapshot

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide, CompiledView

_DEFAULT_OVERLAY = LayoutOverlay()


@dataclass(frozen=True)
class SceneInspection:
    location: SlideLocation
    step: int
    layout: LayoutSnapshot
    drawing: DrawingQuery

    def at(self, target: LayoutNode | Drawable | None = None) -> DiagnosticLocation:
        """Locate a custom finding on the scene, a placement or an emitted element."""
        if isinstance(target, Drawable):
            node = self.owner(target)
        else:
            node = target
            if node is not None:
                self.layout.require_member(node)
        return DiagnosticLocation(
            self.location.number,
            self.step,
            node.identity if node else None,
            node.key if node else None,
            self.location.label,
            target.identity if isinstance(target, Drawable) else None,
        )

    def check(self, *checks: Check) -> Diagnostics:
        return Diagnostics(d for check in checks for d in check(self))

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return self.check(check_layout, check_boundaries)

    def owner(self, drawable: Drawable) -> LayoutNode | None:
        return self.drawing.owner(drawable)

    def render_svg(
        self,
        *,
        root: OverlayRoot | None = None,
        overlay: LayoutOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> str:
        """Render this state with a separate, optionally scoped layout overlay."""
        return self._render_svg(overlay.build(self, root=root), embed_fonts)

    def _render_svg(self, groups: tuple[OverlayGroup, ...], embed_fonts: bool) -> str:
        from ..backends import svg

        with self.location.context(self.step):
            return svg.render(
                self.drawing.root,
                embed_fonts=embed_fonts,
                overlay=groups,
            )

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        root: OverlayRoot | None = None,
        overlay: LayoutOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> Path:
        dest = Path(path)
        dest.write_text(
            self.render_svg(root=root, overlay=overlay, embed_fonts=embed_fonts),
            encoding="utf-8",
        )
        return dest


@dataclass(frozen=True)
class SlideInspection:
    location: SlideLocation
    states: tuple[SceneInspection, ...]

    def check(self, *checks: Check | SlideCheck) -> Diagnostics:
        per_scene = [c for c in checks if not isinstance(c, SlideCheck)]
        results = [d for state in self.states for d in state.check(*per_scene)]
        for check in checks:
            if isinstance(check, SlideCheck):
                results.extend(check.run(self))
        return Diagnostics(results)

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return Diagnostics(d for item in self.states for d in item.diagnostics)

    def state(self, step: int | StepEnum = 0) -> SceneInspection:
        return state_at(
            self.states,
            self.location.number,
            step.index if isinstance(step, StepEnum) else step,
        )

    def compare(
        self,
        before: int | StepEnum,
        after: int | StepEnum,
        *,
        tolerance: Length = DEFAULT_TOLERANCE,
    ) -> BuildComparison:
        return BuildComparison.between(self.state(before), self.state(after), tolerance)

    def comparisons(
        self, *, tolerance: Length = DEFAULT_TOLERANCE
    ) -> Iterator[BuildComparison]:
        """Compare consecutive endpoints in presentation order."""
        for step in range(1, len(self.states)):
            yield self.compare(step - 1, step, tolerance=tolerance)


@dataclass(frozen=True)
class DeckInspection:
    compiled: CompiledDeck
    slides: tuple[SlideInspection, ...]

    def check(self, *checks: Check | SlideCheck) -> Diagnostics:
        return Diagnostics(d for slide in self.slides for d in slide.check(*checks))

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return Diagnostics(d for item in self.slides for d in item.diagnostics)

    def slide(self, number: int) -> SlideInspection:
        return slide_at(self.slides, number)

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        slide: int = 1,
        step: int = 0,
        root: OverlayRoot | None = None,
        overlay: LayoutOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> Path:
        return (
            self.slide(slide)
            .state(step)
            .write_svg(path, root=root, overlay=overlay, embed_fonts=embed_fonts)
        )

    def scenes(self) -> Iterator[SceneInspection]:
        for slide in self.slides:
            yield from slide.states


def inspect_view(
    view: CompiledView, location: SlideLocation, step: int
) -> SceneInspection:
    if view.layout is None:
        raise ValueError("Layout inspection requires compiling with inspect=True")
    return SceneInspection(
        location, step, view.layout, DrawingQuery(view.drawable, view.layout)
    )


def inspect_slide(slide: CompiledSlide, number: int) -> SlideInspection:
    location = SlideLocation(number, slide.label)
    states = tuple(
        inspect_view(view, location, step) for step, view in enumerate(slide.states)
    )
    return SlideInspection(location, states)


def inspect_deck(deck: CompiledDeck) -> DeckInspection:
    return DeckInspection(
        deck,
        tuple(
            inspect_slide(slide, number) for number, slide in enumerate(deck.slides, 1)
        ),
    )
