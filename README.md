# DeckKit

DeckKit is a Python library for building presentations from reusable views. Compose
slides with text, charts, and diagrams, and let DeckKit calculate their layout.
Export editable text and shapes to PowerPoint, or render a slide as SVG. Give
a slide a sequence of states to create click-through builds in PowerPoint.

![DeckKit cover showing a benchmark slide with a −26% compile-time metric and a four-bar chart.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/showcase.png)

## Make a slide

With Python 3.9 or later, install DeckKit with PowerPoint support from
[PyPI](https://pypi.org/project/deckkit/).

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install 'deckkit[pptx]'
```

In Windows PowerShell, use `.\.venv\Scripts\Activate.ps1` in place of the
`source` command.

Save the following as `metrics.py` and run `python metrics.py`. Clarity uses
fonts bundled with DeckKit, so the example works without installing fonts
separately.

```python
from deckkit import Deck
from deckkit.themes import ClarityTheme, MutedColor
from deckkit.units import pt
from deckkit.views import HStack, Text
from deckkit.views.semantic import Metric
from deckkit.views.slides import TitleAndContentSlide


slide = TitleAndContentSlide.of(
    "Illustrative compile times",
    HStack(
        Metric(Text("−26%"), Text("Compile time")),
        Text("282 ms before\n210 ms after").foreground_style(MutedColor),
        alignment="center",
        spacing=pt(56),
    ),
)
deck = Deck([slide], theme=ClarityTheme())
deck.write_pptx("metrics.pptx")
```

`TitleAndContentSlide.of()` provides the title layout and margins. `HStack`
arranges the metrics horizontally, and `ClarityTheme` supplies their
typography and colors. The script writes `metrics.pptx` in your current
directory and embeds its font in the file.

![Example slide showing a 26% reduction in compile time, from 282 ms to 210 ms.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/metrics.png)

Once you have a slide, you can [compose your own layout](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md#compose-views),
[reveal the metric on a click](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide),
or [preview a specific build as SVG](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#preview-a-state-in-svg).

## Run the showcase

The [showcase](https://github.com/jonathanvdc/deckkit/blob/main/examples/showcase.py) is a deck about DeckKit, made with
DeckKit. It follows an illustrative benchmark through composition, charting,
layout, a click-through build, and two theme treatments. Code excerpts show
how to reproduce each effect and how to export the result to PowerPoint or
SVG. Run these commands from a checkout to use the matching library and examples.
Open `output/deckkit.pptx` in PowerPoint to play the build.

```sh
python -m pip install -e '.[pptx]'
python -m examples.render
```

The [example instructions](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md) cover the component gallery,
SVG previews of the full deck, and using your own fonts.

## Documentation

Follow the guide that matches what you want to add to your deck.

- [Authoring slides](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md) covers slide templates, reusable views, and layout.
- [Number and reference content](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md) covers citations, figures, sections, and values that carry across builds.
- [Present source code and terminal output](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md) covers listings, diffs, and animated code walkthroughs.
- [Charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md) covers data marks, custom drawing, and annotations.
- [Themes and fonts](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md) covers styling, font resolution, and embedding.
- [Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md) covers slide states, PowerPoint timing, and SVG previews.
- [Architecture](https://github.com/jonathanvdc/deckkit/blob/main/docs/design.md) explains compilation, custom layout, and how to run the project's checks.

## License

DeckKit is available under the [MIT License](https://github.com/jonathanvdc/deckkit/blob/main/LICENSE).
Its bundled fonts use the SIL Open Font License 1.1.
