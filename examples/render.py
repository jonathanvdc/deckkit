"""Render the DeckKit showcase or the component gallery."""

import argparse
from dataclasses import replace
from pathlib import Path

from deckkit import Compiler, Deck
from deckkit.backends import pptx, svg
from deckkit.fonts import (
    FileFontResolver,
    Font,
    FontFile,
    FontNotFoundError,
    FontResolver,
    ResolvedFont,
)
from deckkit.themes import BaseFont, ClarityTheme, CodeFont
from deckkit.units import pt
from deckkit.views.semantic import Card, Pill

from .api_sketch import (
    BarChartSlide,
    CanvasSlide,
    CodeSlide,
    ComparisonSlide,
    MetricsSlide,
    PipelineSlide,
    ResultsSlide,
    ScatterChartSlide,
)
from .showcase import showcase_deck


def gallery_deck() -> Deck:
    return Deck(
        [
            MetricsSlide(),
            ComparisonSlide(),
            CodeSlide(),
            PipelineSlide(),
            ResultsSlide(),
            CanvasSlide(),
            ScatterChartSlide(),
            BarChartSlide(),
        ],
        theme=ClarityTheme(
            {
                Card.style_token: Card.style_token.transform(
                    lambda values: replace(
                        values.inherited(Card.style_token), corner_radius=pt(0)
                    )
                ),
                Pill.style_token: Pill.style_token.transform(
                    lambda values: replace(
                        values.inherited(Pill.style_token), corner_radius=pt(0)
                    )
                ),
            }
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, help="PowerPoint output path")
    parser.add_argument(
        "--gallery", action="store_true", help="render the component gallery"
    )
    parser.add_argument(
        "--svg-dir", type=Path, help="also write an SVG for each slide state"
    )
    parser.add_argument(
        "--font", type=Path, help="substitute font file for the example's font roles"
    )
    parser.add_argument(
        "--display-font", type=Path, help="override the bold display face"
    )
    parser.add_argument("--code-font", type=Path, help="override the monospace face")
    args = parser.parse_args()

    output = args.output or Path(
        "output/gallery.pptx" if args.gallery else "output/deckkit.pptx"
    )
    deck = gallery_deck() if args.gallery else showcase_deck()
    tokens = deck.theme.token_resolver()
    body_font = tokens[BaseFont]
    files = {
        request: FontFile(str(path))
        for request, path in (
            (body_font, args.font),
            (Font(body_font.family, "bold"), args.display_font or args.font),
            (tokens[CodeFont], args.code_font or args.font),
        )
        if path is not None
    }
    resolver = (
        ExampleFontResolver(files, Compiler(deck.theme).font_resolver)
        if files
        else None
    )
    try:
        compiled = deck.compile(font_resolver=resolver)
    except FontNotFoundError as error:
        parser.error(
            f"{error}. Use --font to provide a local TrueType or OpenType file."
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    pptx.render(compiled, output)
    print(f"Wrote {len(deck)} slides to {output}")

    if args.svg_dir:
        args.svg_dir.mkdir(parents=True, exist_ok=True)
        for number, slide in enumerate(compiled.slides, start=1):
            for index, state in enumerate(slide.states):
                path = args.svg_dir / f"slide-{number:02d}-state-{index:02d}.svg"
            path.write_text(
                svg.render(state.drawable, embed_fonts=not files), encoding="utf-8"
            )
        print(f"Wrote SVG previews to {args.svg_dir}")


class ExampleFontResolver:
    """Use pinned faces for the selected roles and the defaults for the rest."""

    def __init__(self, files: dict[Font, FontFile], fallback: FontResolver) -> None:
        self._files = files
        self._pinned = FileFontResolver(files)
        self._fallback = fallback

    def resolve(self, request: Font) -> ResolvedFont:
        if request in self._files:
            return self._pinned.resolve(request)
        return self._fallback.resolve(request)


if __name__ == "__main__":
    main()
