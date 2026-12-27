"""Inspection of compiled presentation endpoints without reevaluating views."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from .._selection import state_at
from ..animation import StepEnum
from ..drawables import Drawable
from ..structure import SlideLocation
from ..units import Length
from .checks import Check, SceneCheck, SceneRule, check_boundaries, check_layout
from .comparison import DEFAULT_TOLERANCE, BuildComparison
from .diagnostics import DiagnosticLocation, Diagnostics
from .overlay import LayoutOverlay, OverlayGroup
from .queries import DrawingQuery, LayoutRoot
from .snapshot import FontSample, LayoutNode, LayoutSnapshot
from .trace import MeasurementTrace

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide, CompiledView

_DEFAULT_OVERLAY = LayoutOverlay()


@dataclass(frozen=True)
class SceneInspection:
    location: SlideLocation
    step: int
    layout: LayoutSnapshot
    drawing: DrawingQuery

    @property
    def trace(self) -> MeasurementTrace | None:
        return self.layout.trace

    def at(
        self, target: LayoutNode | Drawable | FontSample | None = None
    ) -> DiagnosticLocation:
        """Locate a custom finding on the scene, a placement or an emitted element."""
        component = None
        if isinstance(target, Drawable):
            node = self.owner(target)
            component = target.identity
        elif isinstance(target, FontSample):
            owner = target.identity.owner
            node = self.layout.get(owner) if owner else None
            if node is None or not any(sample is target for sample in node.fonts):
                raise ValueError("Font sample must belong to the selected scene")
            component = target.identity.component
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
            component,
            slide_key=self.location.key,
        )

    def check(self, *checks: SceneRule) -> Diagnostics:
        return Diagnostics(d for check in checks for d in check(self))

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return self.check(check_layout, check_boundaries)

    def owner(self, drawable: Drawable) -> LayoutNode | None:
        return self.drawing.owner(drawable)

    def render_svg(
        self,
        *,
        root: LayoutRoot | None = None,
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
        root: LayoutRoot | None = None,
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

    def check(self, *checks: Check | SceneRule) -> Diagnostics:
        rules = (c if isinstance(c, Check) else SceneCheck(c) for c in checks)
        return Diagnostics(d for rule in rules for d in rule.run(self))

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return Diagnostics(d for item in self.states for d in item.diagnostics)

    def state(self, step: int | StepEnum = 0) -> SceneInspection:
        return state_at(
            self.states,
            self.location.number,
            step,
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

    def check(self, *checks: Check | SceneRule) -> Diagnostics:
        return Diagnostics(d for slide in self.slides for d in slide.check(*checks))

    @cached_property
    def diagnostics(self) -> Diagnostics:
        return Diagnostics(d for item in self.slides for d in item.diagnostics)

    def slide(self, number: int | str) -> SlideInspection:
        return self.slides[self.compiled.outline.slide(number).number - 1]

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        slide: int | str = 1,
        step: int | StepEnum = 0,
        root: LayoutRoot | None = None,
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


def inspect_slide(slide: CompiledSlide) -> SlideInspection:
    location = slide.location
    states = tuple(
        inspect_view(view, location, step) for step, view in enumerate(slide.states)
    )
    return SlideInspection(location, states)


def inspect_deck(deck: CompiledDeck) -> DeckInspection:
    return DeckInspection(
        deck,
        tuple(inspect_slide(slide) for slide in deck.slides),
    )
