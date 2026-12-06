"""Regenerate the showcase images embedded in the README."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from PIL import Image, ImageSequence

from deckkit.backends import gif, png
from deckkit.views import Slide

from .showcase import (
    Build,
    CodeAndTerminal,
    Cover,
    Export,
    Layout,
    Quickstart,
    References,
    Themes,
    TimingsAndPipeline,
    showcase_deck,
)

_OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "assets"
_STILLS = (
    (Cover, "showcase.png", 1200, None),
    (Quickstart, "metrics.png", 1000, None),
    (Layout, "layout-reflow.png", 960, (46, 143, 914, 507)),
    (TimingsAndPipeline, "chart-and-diagram.png", 960, (46, 143, 914, 430)),
    (Themes, "theme-comparison.png", 960, (46, 143, 914, 513)),
    (References, "citations-and-figures.png", 960, (46, 142, 914, 497)),
    (Export, "export-formats.png", 960, (46, 127, 914, 390)),
)
_GIF = "code-and-terminal.gif"
_BUILD = "chart-build.gif"


def _render(directory: Path) -> list[str]:
    deck = showcase_deck()
    compiled = deck.compile()

    def slide_number(slide_type: type[Slide]) -> int:
        [number] = [
            i for i, slide in enumerate(deck, 1) if isinstance(slide, slide_type)
        ]
        return number

    for slide_type, name, width, crop in _STILLS:
        path = directory / name
        png.write_png(
            compiled,
            path,
            slide=slide_number(slide_type),
            width=width,
            rasterizer="resvg",
        )
        if crop is not None:
            with Image.open(path) as image:
                panel = image.crop(crop)
            panel.save(path)

    gif.write_gif(
        compiled,
        directory / _BUILD,
        slide=slide_number(Build),
        width=960,
        click_hold=0.95,
        end_hold=2.0,
        crop=(46, 145, 914, 464),
        rasterizer="resvg",
    )

    gif.write_gif(
        compiled,
        directory / _GIF,
        slide=slide_number(CodeAndTerminal),
        width=960,
        click_hold=1.0,
        end_hold=2.15,
        crop=(46, 147, 914, 429),
        rasterizer="resvg",
    )
    return [name for _, name, _, _ in _STILLS] + [_BUILD, _GIF]


def _matches(rendered: Path, checked_in: Path) -> bool:
    # PNG compression and GIF metadata can differ across platforms. Compare
    # what readers see, including when each GIF frame is displayed.
    try:
        with Image.open(rendered) as fresh, Image.open(checked_in) as existing:
            if (fresh.size, fresh.n_frames, fresh.info.get("loop")) != (
                existing.size,
                existing.n_frames,
                existing.info.get("loop"),
            ):
                return False
            return all(
                a.info.get("duration") == b.info.get("duration")
                and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()
                for a, b in zip(
                    ImageSequence.Iterator(fresh), ImageSequence.Iterator(existing)
                )
            )
    except (OSError, EOFError):
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="check images without replacing them"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_OUTPUT,
        help="directory for the README images",
    )
    options = parser.parse_args()

    with TemporaryDirectory(prefix="deckkit-readme-") as temp:
        rendered = Path(temp)
        names = _render(rendered)
        if options.check:
            stale = [
                name
                for name in names
                if not _matches(rendered / name, options.output_dir / name)
            ]
            if stale:
                for name in stale:
                    print(
                        f"Stale README asset: {options.output_dir / name}",
                        file=sys.stderr,
                    )
                print(
                    "Regenerate with python -m examples.render_readme", file=sys.stderr
                )
                return 1
            print("All README assets are up to date.")
        else:
            options.output_dir.mkdir(parents=True, exist_ok=True)
            for name in names:
                target = options.output_dir / name
                copyfile(rendered / name, target)
                print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
