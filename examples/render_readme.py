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

from .showcase import CodeAndTerminal, Cover, Quickstart, Themes, showcase_deck

_OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "assets"
_STILLS = (
    (Cover, "showcase.png", 1200),
    (Quickstart, "metrics.png", 1000),
    (Themes, "theme-comparison.png", 1000),
)
_GIF = "code-and-terminal.gif"


def _render(directory: Path) -> list[str]:
    deck = showcase_deck()
    compiled = deck.compile()

    def slide_number(slide_type: type[Slide]) -> int:
        [number] = [
            i for i, slide in enumerate(deck, 1) if isinstance(slide, slide_type)
        ]
        return number

    for slide_type, name, width in _STILLS:
        png.write_png(
            compiled,
            directory / name,
            slide=slide_number(slide_type),
            width=width,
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
    return [name for _, name, _ in _STILLS] + [_GIF]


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
        "--output-dir", type=Path, default=_OUTPUT, help="directory for the four images"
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
            print("All four README assets are up to date.")
        else:
            options.output_dir.mkdir(parents=True, exist_ok=True)
            for name in names:
                target = options.output_dir / name
                copyfile(rendered / name, target)
                print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
