"""Run with python -m examples.thesis_defence from the repository root."""

from __future__ import annotations

import argparse
import sys
from io import TextIOWrapper
from pathlib import Path

from pptx import Presentation

from deckkit.backends import pptx, svg
from deckkit.inspection import ComparisonOverlay, LayoutOverlay

from . import check_builds, defence_deck


def slide_address(value: str) -> int | str:
    """Allow a stable key or the one-based number in the original deck."""
    return int(value) if value.isdecimal() else value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("output/thesis-defence.pptx")
    )
    parser.add_argument(
        "--notes-from",
        type=Path,
        help="Copy notes by slide number from the original defence",
    )
    parser.add_argument("--svg-dir", type=Path, help="Preview every click as an SVG")
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Report layout diagnostics across all builds",
    )
    parser.add_argument(
        "--overlay",
        nargs=2,
        metavar=("SLIDE", "STEP"),
        help="Inspect the deck and write one .layout.svg next to the PowerPoint file",
    )
    parser.add_argument(
        "--compare",
        nargs=3,
        metavar=("SLIDE", "BEFORE", "AFTER"),
        help="Compare two builds and write a .comparison.svg alongside the presentation",
    )
    parser.add_argument(
        "--explain",
        nargs=3,
        metavar=("SLIDE", "STEP", "KEY"),
        help="Explain a unique placement key and write a .fit.svg showing limiting measurements",
    )
    args = parser.parse_args(argv)
    deck = defence_deck()

    def build(address: str, step: str) -> tuple[int, int]:
        number = deck.outline.slide(slide_address(address)).number
        index = int(step)
        # Inspection indexes timed builds as well as presenter advances.
        if not 0 <= index <= len(deck.slide(number).timeline().subsequent):
            raise IndexError(f"Build step {index} is out of range for slide {address}")
        return number, index

    # Validate all selections before compiling the deck or writing a preview.
    try:
        explain = build(*args.explain[:2]) if args.explain else None
        overlay = build(*args.overlay) if args.overlay else None
        comparison = None
        if args.compare:
            address, first, last = args.compare
            number, before = build(address, first)
            _, after = build(address, last)
            comparison = (number, before, after)
    except (ValueError, LookupError) as error:
        parser.error(str(error))

    if args.notes_from:
        notes = [
            slide.notes_slide.notes_text_frame.text
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame
            else None
            for slide in Presentation(str(args.notes_from)).slides
        ]
        if len(notes) != len(deck):
            parser.error(f"Expected notes from {len(deck)} slides, got {len(notes)}")
        deck = deck.with_notes(dict(enumerate(notes, 1)))
    if args.inspect or args.overlay or args.compare or args.explain:
        report = deck.inspect(trace=bool(args.explain))
        details = None
        if explain:
            scene = report.slide(explain[0]).state(explain[1])
            key = args.explain[2]
            matches = scene.layout.find_all(key=key)
            if len(matches) != 1:
                parser.error(
                    f"Slide {args.explain[0]}, step {scene.step} has {len(matches)} placements with key {key!r}. Choose a unique key."
                )
            details = scene, matches[0]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        print(report.diagnostics.summary())
        stability = check_builds(report)
        print(
            stability.summary() if stability else "All build stability checks passed."
        )
        if details:
            scene, node = details
            print(scene.layout.explain(node))
            preview = scene.write_svg(
                args.output.with_suffix(".fit.svg"),
                root=node,
                overlay=LayoutOverlay(
                    hidden=node.hidden,
                    bounds=node.hidden or node.fit is None,
                    constraints=True,
                ),
                embed_fonts=True,
            )
            print(preview)
        if comparison:
            number, before, after = comparison
            diff = report.slide(number).compare(before, after)
            preview = diff.write_svg(
                args.output.with_suffix(".comparison.svg"),
                overlay=ComparisonOverlay(
                    inherited=False, attachments=True, anchors=True
                ),
                embed_fonts=True,
            )

            print(diff.summary())
            print(preview)
        if overlay:
            scene = report.slide(overlay[0]).state(overlay[1])
            scene.write_svg(
                args.output.with_suffix(".layout.svg"),
                overlay=LayoutOverlay(bounds=False, fitting_bounds=True, paths=True),
                embed_fonts=True,
            )
        compiled = report.compiled
    else:
        compiled = deck.compile()
        args.output.parent.mkdir(parents=True, exist_ok=True)
    pptx.render(compiled, args.output, embed_fonts=True)
    if args.svg_dir:
        svg.write_svgs(compiled, args.svg_dir, all_states=True, embed_fonts=True)


if __name__ == "__main__":
    # Diagnostics can include keys and symbols outside the console encoding.
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    main()
