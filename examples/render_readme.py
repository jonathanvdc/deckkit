"""Regenerate images for the README and authoring guides."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from PIL import Image, ImageSequence

from deckkit import Deck
from deckkit.backends import gif, png
from deckkit.views import Slide

from ._docs import run_examples
from .api_sketch import (
    BarChartSlide,
    CanvasSlide,
    MetricsSlide,
    ResultsSlide,
    ScatterChartSlide,
)
from .mathematics import Expand, discriminant
from .render import gallery_deck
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
    TimingsTable,
    showcase_deck,
)

_DOCS = Path(__file__).resolve().parents[1] / "docs"
_OUTPUT = _DOCS / "assets"
_STILLS = (
    (Quickstart, "metrics.png", 1000, None),
    (Layout, "layout-reflow.png", 960, (46, 143, 914, 485)),
    (TimingsAndPipeline, "chart-and-diagram.png", 960, (46, 143, 914, 430)),
    (TimingsTable, "timing-comparison.png", 960, (46, 148, 914, 477)),
    (Themes, "theme-comparison.png", 960, (46, 143, 914, 507)),
    (References, "citations-and-figures.png", 960, (46, 142, 914, 497)),
    (Export, "export-formats.png", 960, (46, 127, 914, 390)),
)
_GIF = "code-and-terminal.gif"
_BUILD = "chart-build.gif"


def _render_guides(directory: Path) -> list[str]:
    # The first Python block in each illustrated section builds the deck.
    # The subsequent blocks write files in the reader's chosen formats.
    illustrations = (
        (
            "builds-and-export.md",
            "Add a build to a slide",
            (("metrics-opening.png", 1, 0), ("metrics-revealed.png", 1, 1)),
        ),
        (
            "variables.md",
            "Cite a source on its first-use slide",
            (("metrics-citation.png", 1, 0),),
        ),
        (
            "variables.md",
            "Number figures and refer to them from other slides",
            (("figure-reference.png", 1, 0), ("figure-caption.png", 2, 0)),
        ),
    )
    names = []
    for guide, title, previews in illustrations:
        deck: Deck = run_examples(_DOCS / guide, first_in=title)["deck"]
        compiled = deck.compile()
        for name, slide, step in previews:
            png.write_png(
                compiled,
                directory / name,
                slide=slide,
                step=step,
                width=960,
                rasterizer="resvg",
            )
            names.append(name)
    return names


def _render(directory: Path) -> list[str]:
    deck = showcase_deck()
    compiled = deck.compile()

    def slide_number(slide_type: type[Slide]) -> int:
        [number] = [
            i for i, slide in enumerate(deck, 1) if isinstance(slide, slide_type)
        ]
        return number

    # Reflow the cover on a 5:2 canvas so the banner keeps the full artwork.
    banner = Deck(
        [Cover()], theme=deck.theme, width=deck.width, height=deck.width * 0.4
    )
    banner.write_png(directory / "showcase.png", width=1200, rasterizer="resvg")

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
    names = ["showcase.png", *(name for _, name, _, _ in _STILLS), _BUILD, _GIF]
    Deck([Quickstart(grid=True)]).write_png(
        directory / "metrics-grid.png", width=1000, rasterizer="resvg"
    )
    names.append("metrics-grid.png")
    Deck([discriminant()]).write_png(
        directory / "quadratic.png", width=960, rasterizer="resvg"
    )
    names.append("quadratic.png")
    gif.write_gif(
        Deck([Expand()]).compile(),
        directory / "square-expansion.gif",
        width=960,
        click_hold=1.6,
        end_hold=2.5,
        crop=(48, 145, 912, 475),
        rasterizer="resvg",
    )
    names.append("square-expansion.gif")

    # Compile just the illustrated gallery slides so the code highlighter
    # remains optional for the documentation image generator.
    gallery = gallery_deck()
    canvas = next(slide for slide in gallery if isinstance(slide, CanvasSlide))
    Deck([canvas], theme=gallery.theme).write_gif(
        directory / "gallery-canvas.gif",
        width=960,
        click_hold=1.5,
        end_hold=2.5,
        rasterizer="resvg",
    )
    names.append("gallery-canvas.gif")
    for slide_type, name, step in (
        (MetricsSlide, "gallery-metrics.png", 0),
        (ResultsSlide, "gallery-results.png", 1),
        (ScatterChartSlide, "gallery-scatter.png", 0),
        (BarChartSlide, "gallery-bars.png", 0),
    ):
        slide = next(slide for slide in gallery if isinstance(slide, slide_type))
        Deck([slide], theme=gallery.theme).write_png(
            directory / name, step=step, width=960, rasterizer="resvg"
        )
        names.append(name)
    return names + _render_guides(directory)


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
        help="directory for the README and guide images",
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
                        f"Stale documentation asset: {options.output_dir / name}",
                        file=sys.stderr,
                    )
                print(
                    "Regenerate with python -m examples.render_readme", file=sys.stderr
                )
                return 1
            print("All README and guide assets are up to date.")
        else:
            options.output_dir.mkdir(parents=True, exist_ok=True)
            for name in names:
                target = options.output_dir / name
                copyfile(rendered / name, target)
                print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
