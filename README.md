# DeckKit

DeckKit is a Python library for building presentations from reusable views. Compose
slides with text, charts, and diagrams, and let DeckKit calculate their layout.
Export editable text and shapes to PowerPoint, or render a slide as SVG. Give
a slide a sequence of states to create click-through builds in PowerPoint.

![DeckKit cover showing a benchmark slide with a −26% compile-time metric and a four-bar chart.](docs/assets/showcase.png)

## Make a slide

From a checkout with Python 3.9 or later, install DeckKit with PowerPoint support.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[pptx]'
```

In Windows PowerShell, use `.\.venv\Scripts\Activate.ps1` in place of the
`source` command.

Save the following as `metrics.py` and run `python metrics.py`. The example uses
Clarity's default Aptos font. If Aptos is unavailable, pass the path to a
TrueType or OpenType font as the first argument. For example, on macOS run
`python metrics.py /System/Library/Fonts/Helvetica.ttc`.

```python
import sys

from deckkit import Deck
from deckkit.fonts import FileFontResolver, Font
from deckkit.themes import ClarityTheme, MutedColor
from deckkit.units import pt
from deckkit.views import HStack, Text
from deckkit.views.semantic import Metric
from deckkit.views.slides import TitleAndContentSlide


class MetricsSlide(TitleAndContentSlide):
    @property
    def title(self):
        return Text("Illustrative compile times")

    def content(self, context):
        return HStack(
            Metric(Text("−26%"), Text("Compile time")),
            Text("282 ms before\n210 ms after").foreground_style(MutedColor),
            alignment="center",
            spacing=pt(56),
        )


deck = Deck([MetricsSlide()], theme=ClarityTheme())
resolver = FileFontResolver({Font("Aptos"): sys.argv[1]}) if len(sys.argv) > 1 else None
deck.write_pptx("metrics.pptx", font_resolver=resolver)
```

`TitleAndContentSlide` provides the title layout and margins, `HStack` arranges
the metrics horizontally, and `ClarityTheme` supplies their typography and
colors. The script writes `metrics.pptx` in your current directory. This detail
was rendered by DeckKit's SVG backend using the Helvetica font path.

![Example slide showing a 26% reduction in compile time, from 282 ms to 210 ms.](docs/assets/metrics.png)

## Run the showcase

The [showcase](examples/showcase.py) is a deck about DeckKit, made with
DeckKit. It follows an illustrative benchmark through composition, charting,
layout, a click-through build, and two theme treatments. Code excerpts show
how to reproduce each effect and how to export the result to PowerPoint or
SVG. Run it from the checkout and open `output/deckkit.pptx` in PowerPoint to
play the build.

```sh
python -m examples.render
```

The examples use Aptos and Aptos Mono by default. Pass
`--font /path/to/font.ttf` to use one local file for all faces. Use
`--display-font` or `--code-font` to supply separate files for display
type or code. Use `--output slides.pptx` to write to a different path.

Pass `--svg-dir output/svg` to also render every slide state as SVG, with
filenames such as `slide-01-state-00.svg`. The
[component gallery](examples/api_sketch.py) has individual examples of
semantic components, charts, canvas drawing, and annotations. Install
the highlighting extra to run its highlighted code example.

```sh
python -m pip install -e '.[pptx,highlight]'
python -m examples.render --gallery
```

The gallery writes `output/gallery.pptx`. Both decks use the same export
and font options.

## Documentation

Follow the guide that matches what you want to add to your deck.

- [Authoring slides](docs/authoring.md) covers reusable views, layout, and text.
- [Number and reference content](docs/variables.md) covers sections, figures, counters, and citations.
- [Charts and diagrams](docs/charts-and-diagrams.md) covers data marks, custom drawing, and annotations.
- [Themes and fonts](docs/themes-and-fonts.md) covers styling, font resolution, and embedding.
- [Builds and export](docs/builds-and-export.md) covers slide states, PowerPoint timing, and SVG previews.
- [Architecture](docs/design.md) explains compilation, custom layout, and how to run the project's checks.
