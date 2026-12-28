"""Keep text around embedded views editable without painting object markers."""

from __future__ import annotations

from dataclasses import replace
from itertools import groupby

from ..geometry import Bounds
from ..measurement import MeasuredRichText
from ..paint import ResolvedLinearGradient
from ..units import pt
from .drawable import Drawable, DrawableMetadata
from .group import DrawableGroup
from .rectangle import DrawableRectangle
from .rich_text import measured_text_drawable


def inline_text_drawable(
    identity: str,
    bounds: Bounds,
    metadata: DrawableMetadata,
    measured: MeasuredRichText,
    gradient: ResolvedLinearGradient | None,
) -> DrawableGroup:
    # Keep one source for selections and font inspection. Each uninterrupted
    # stretch of text gets a textbox at its original baseline.
    parts: list[Drawable] = []
    y = bounds.y
    for i, line in enumerate(measured.lines):
        for j, (slot, group) in enumerate(
            groupby(line.runs, lambda run: run.inline_index)
        ):
            name = f"{identity}/line:{i}/part:{j}"
            runs = tuple(group)
            if slot is not None:
                (run,) = runs
                if run.background is not None:
                    region = line.run_bounds(run).translated(bounds.x, y)
                    parts.append(
                        DrawableRectangle(
                            name,
                            region,
                            replace(metadata.for_part(), link=None),
                            region,
                            run.background,
                        )
                    )
                continue
            extent = (
                Bounds(pt(0), pt(0), line.width, line.height)
                if len(runs) == len(line.runs)
                else Bounds.union(tuple(line.run_bounds(run) for run in runs))
            )
            box = extent.translated(bounds.x, y)
            row = replace(
                line,
                runs=tuple(replace(r, x=r.x - extent.x) for r in runs),
                baseline=line.baseline - extent.y,
                width=box.width,
                height=box.height,
                wrap_space=None,
            )
            parts.append(
                measured_text_drawable(
                    name,
                    box,
                    metadata.for_part(),
                    box,
                    "".join(run.text for run in runs),
                    MeasuredRichText((row,), box.width, box.height),
                    box.width,
                    gradient=gradient,
                    place_rows=True,
                )
            )
        y += line.height
    return DrawableGroup(identity, bounds, metadata, tuple(parts))
