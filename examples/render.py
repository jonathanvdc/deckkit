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
from deckkit.themes import (
    BaseFont,
    BodyTextStyle,
    ChartDataLabelTextStyle,
    ChartTickTextStyle,
    ClarityTheme,
    CodeFont,
    TitleTextStyle,
    Typography,
)
from deckkit.units import pt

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
                TitleTextStyle: TitleTextStyle.derive(
                    lambda title: replace(
                        title, font=replace(title.font, weight="bold")
                    )
                ),
                ChartTickTextStyle: ChartTickTextStyle.alias(BodyTextStyle),
                ChartDataLabelTextStyle: ChartDataLabelTextStyle.transform(
                    lambda values: Typography(
                        replace(values[BaseFont], weight="bold"), pt(24)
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
        svg.write_svgs(compiled, args.svg_dir, all_states=True, embed_fonts=not files)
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
