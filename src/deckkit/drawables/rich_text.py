from __future__ import annotations

from dataclasses import dataclass, replace

from ..measurement import MeasuredRichText, MeasuredText
from ..paint import ResolvedLinearGradient
from ..units import Length
from .bounds import Bounds
from .drawable import Drawable, DrawableMetadata
from .rectangle import DrawableRectangle
from .text import DrawableText, TextPlacement


@dataclass(frozen=True)
class DrawableRichText(Drawable):
    """Measured rich text with fallback children for simple drawing backends."""

    content_bounds: Bounds
    metrics: MeasuredRichText
    _children: tuple[Drawable, ...]
    gradient: ResolvedLinearGradient | None = None
    rotation: float = 0.0
    text_placement: TextPlacement = "block"

    @property
    def children(self) -> tuple[Drawable, ...]:
        return self._children


def has_inline_links(node: Drawable) -> bool:
    """Whether an enclosing action must be assigned to individual runs."""
    return any(
        isinstance(part, DrawableRichText) and part.metrics.has_links
        for part in node.walk()
    )


def uniform_drawable(
    identity: str,
    bounds: Bounds,
    metadata: DrawableMetadata,
    content_bounds: Bounds,
    text: str,
    measured_text: MeasuredRichText,
    *,
    gradient: ResolvedLinearGradient | None,
    rotation: float,
    placement: TextPlacement,
    is_slide_number: bool = False,
) -> DrawableText | None:
    """Project a single visual style to plain text, ignoring inline actions."""
    runs = tuple(run for line in measured_text.lines for run in line.runs)
    if not runs:
        return None
    first = runs[0]
    first_style = (
        first.font,
        first.requested_font,
        first.font_size,
        first.color,
        first.explicit_typeface,
    )
    if all(
        line.background is None
        and not line.indent.points
        and line.height == first.metrics.line_height
        and line.baseline == first.metrics.baseline
        for line in measured_text.lines
    ) and all(
        not run.baseline_shift
        and run.background is None
        and run.underline is None
        and run.strikethrough is None
        and (
            run.font,
            run.requested_font,
            run.font_size,
            run.color,
            run.explicit_typeface,
        )
        == first_style
        for run in runs
    ):
        metrics = MeasuredText(
            tuple(
                "".join(run.text for run in line.runs) for line in measured_text.lines
            ),
            measured_text.width,
            measured_text.height,
            first.metrics.ascent,
            first.metrics.line_height,
            first.metrics.family,
            first.metrics.style,
            first.metrics.cap_height,
            descent=first.metrics.descent,
        )
        return DrawableText(
            identity,
            bounds,
            metadata,
            content_bounds,
            text,
            first.color,
            first.font,
            first.requested_font,
            first.font_size,
            metrics,
            rotation=rotation,
            gradient=gradient,
            is_slide_number=is_slide_number,
            explicit_typeface=first.explicit_typeface,
            text_placement=placement,
        )
    return None


def measured_text_drawable(
    identity: str,
    bounds: Bounds,
    metadata: DrawableMetadata,
    content_bounds: Bounds,
    text: str,
    measured_text: MeasuredRichText,
    line_width: Length,
    *,
    gradient: ResolvedLinearGradient | None = None,
    rotation: float = 0.0,
    is_slide_number: bool = False,
    place_rows: bool = False,
) -> DrawableText | DrawableRichText:
    """Keep uniform text simple and carry measured runs for mixed text."""
    placement: TextPlacement = (
        "rows"
        if place_rows
        or any(line.background is not None for line in measured_text.lines)
        else "block"
    )
    if not measured_text.has_links:
        plain = uniform_drawable(
            identity,
            bounds,
            metadata,
            content_bounds,
            text,
            measured_text,
            gradient=gradient,
            rotation=rotation,
            placement=placement,
            is_slide_number=is_slide_number,
        )
        if plain is not None:
            return plain

    # Only glyphs carry actions in a mixed-link paragraph. Backgrounds
    # must not reactivate an overridden link behind an inert fragment.
    decoration = (
        replace(metadata, link=None)
        if metadata.link and measured_text.has_links
        else metadata
    )
    drawables: list[Drawable] = []
    glyphs: list[DrawableText] = []
    y = content_bounds.y
    for line_index, line in enumerate(measured_text.lines):
        if line.background is not None:
            line_bounds = Bounds(
                content_bounds.x,
                y,
                line_width,
                line.height,
            )
            drawables.append(
                DrawableRectangle(
                    f"{identity}/line:{line_index}:background",
                    line_bounds,
                    decoration,
                    line_bounds,
                    line.background,
                )
            )
        for run_index, run in enumerate(line.runs):
            run_x = content_bounds.x + run.x
            if run.background is not None:
                background_bounds = Bounds(
                    run_x,
                    y,
                    run.width,
                    line.height,
                )
                drawables.append(
                    DrawableRectangle(
                        f"{identity}/line:{line_index}/run:{run_index}:background",
                        background_bounds,
                        decoration,
                        background_bounds,
                        run.background,
                    )
                )
            for role, rule, dy in (
                ("underline", run.underline, run.font_size * 0.09),
                (
                    "strike",
                    run.strikethrough,
                    -(run.metrics.cap_height or run.font_size * 0.7) / 2,
                ),
            ):
                if rule and run.width.points > 0:
                    color, thickness = rule
                    box = Bounds(
                        run_x,
                        y + line.baseline - run.rise + dy - thickness / 2,
                        run.width,
                        thickness,
                    )
                    drawables.append(
                        DrawableRectangle(
                            f"{identity}/line:{line_index}/run:{run_index}:{role}",
                            box,
                            decoration,
                            box,
                            color,
                        )
                    )
        for run_index, run in enumerate(line.glyph_runs()):
            run_bounds = Bounds(
                content_bounds.x + run.x,
                y + line.baseline - run.rise - run.metrics.baseline,
                run.width,
                run.metrics.line_height if run.baseline_shift else line.height,
            )
            glyphs.append(
                DrawableText(
                    f"{identity}/line:{line_index}/run:{run_index}",
                    run_bounds,
                    replace(metadata, link=run.link)
                    if run.link is not None and metadata.opacity
                    else metadata,
                    run_bounds,
                    run.text,
                    run.color,
                    run.font,
                    run.requested_font,
                    run.font_size,
                    run.metrics,
                    explicit_typeface=run.explicit_typeface,
                )
            )
        y += line.height
    return DrawableRichText(
        identity,
        bounds,
        metadata,
        content_bounds,
        measured_text,
        (*drawables, *glyphs),
        gradient,
        rotation,
        placement,
    )
