# DeckKit

DeckKit is a Python library for building PowerPoint presentations with a
declarative, SwiftUI-inspired API. Compose slides from reusable views, let
DeckKit calculate their layout, and describe how they change with each click.
The exported PowerPoint keeps text and shapes editable.

[Make a slide](#make-a-slide) · [Explore the features](#features) · [Run the showcase](#run-the-showcase)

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
from deckkit.fonts import Font
from deckkit.themes import ClarityTheme, MutedColor, SurfaceColor, Typography
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Text
from deckkit.views.semantic import Metric
from deckkit.views.slides import TitleAndContentSlide


slide = TitleAndContentSlide.of(
    "Illustrative compile times",
    HStack(
        Metric(Text("−26%"), Text("Compile time")).style(
            value_font=Typography(Font("Source Sans 3", "bold"), pt(86))
        ),
        Text("282 ms before\n210 ms after").foreground_style(MutedColor),
        alignment="center",
        spacing=pt(110),
    )
    .frame(width=pt(864), height=pt(280))
    .background(Rectangle(fill=SurfaceColor, corner_radius=pt(8))),
)
deck = Deck([slide], theme=ClarityTheme())
deck.write_pptx("metrics.pptx")
```

`TitleAndContentSlide.of()` provides the title layout and margins. `HStack`
places the metric and the before-and-after timings side by side.
The metric uses a larger display size, while the labels and panel color
come from `ClarityTheme`. The script writes `metrics.pptx` in your current
directory with the bundled fonts embedded.

![Example slide showing a 26% reduction in compile time, from 282 ms to 210 ms.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/metrics.png)

## Features

Follow one compile-time benchmark as DeckKit lays it out, reveals the data
on a click, and exports the result. The previews come from the showcase.

### Compose reusable layouts

These two cards use the same vertical stack. The longer label wraps onto a
second line, pushing the chart down. The arrow follows the two chart edges
as they move. [Authoring slides](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md)

![Two benchmark cards use the same stack. An arrow runs from the chart under the short label down to the chart under the wrapped label.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/layout-reflow.png)

### Turn data into charts and diagrams

The bars show the baseline time for each compiler pass. The dashed route
in the pipeline shows where a cache hit skips Lower, the teal bar worth
72 ms. [Charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md)

![A four-bar timing chart highlights Lower at 72 ms. Beside it, a dashed line connects Parse to Optimize while bypassing Lower.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-and-diagram.png)

### Reveal and animate content on a slide

One click brings in the timing bars in sequence, then highlights the 72 ms
saved by skipping Lower. The −26% metric and chart scale stay fixed
throughout the build.
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide)

![The −26% metric stays in place as the Parse, Lower, Optimize, and Emit bars fade in, followed by a callout showing 72 ms saved.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-build.gif)

### Walk through code and terminal output

The listing inserts an `if passes:` guard, indents `save(passes)`, and moves
the focus highlight to the next line. Beside it, the terminal types each
command and pauses before showing the output.
[Presenting code](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md)

![Side-by-side animation of a Python listing adding a guard and moving its focus highlight, and a terminal typing two commands before showing their output.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/code-and-terminal.gif)

### Style the same content for different decks

Clarity on the left and Editorial on the right use the same benchmark
component. The theme changes the type, colors, and spacing while the values
stay the same. [Themes and fonts](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md)

![The same chart and metric use teal accents under Clarity and copper accents under the Editorial theme.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/theme-comparison.png)

### Keep numbers and references in sync

The claim's `[1]` marker matches the full source in the footer. The text
also points to Figure 1, whose caption uses the same number. DeckKit keeps
these references in sync as you rearrange slides.
[Number and reference content](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md)

![The benchmark claim has a numbered citation that matches the footer, and the sentence pointing to Figure 1 matches the chart caption.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/citations-and-figures.png)

### Export for editing or preview

Edit the metric and chart as PowerPoint objects, export a single build
state as SVG or PNG, or replay the slide's builds in a looping GIF.
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md)

![Three export treatments show selection handles for an editable PowerPoint object, a still chart for SVG or PNG, and stacked frames for looping GIF playback.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/export-formats.png)

## Run the showcase

The showcase includes the quickstart slide and follows the benchmark
through charts, a native table, a pipeline diagram, and an annotated layout.
It also includes the code and terminal build shown above, a split diff,
the theme comparison, and a cited result. Each demo includes a code
excerpt alongside it or on the following slides.
[Showcase source](https://github.com/jonathanvdc/deckkit/blob/main/examples/showcase.py)

Run these commands from a checkout, then open `output/deckkit.pptx` in
PowerPoint. Advance once on the chart reveal and twice on the code and
terminal slide to play their builds.

```sh
python -m pip install -e '.[pptx]'
python -m examples.render
```

The [example instructions](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md) cover the component gallery,
SVG previews of the full deck, using your own fonts, and regenerating the
README images from the showcase.

## Documentation

The [authoring guides](https://github.com/jonathanvdc/deckkit/tree/main/docs)
contain runnable examples for the features above. If you want to extend
DeckKit, the [architecture guide](https://github.com/jonathanvdc/deckkit/blob/main/docs/design.md)
explains how views become drawables, how the compiler compares build states,
and how to implement a custom layout.

## License

DeckKit is available under the [MIT License](https://github.com/jonathanvdc/deckkit/blob/main/LICENSE).
Its bundled fonts use the SIL Open Font License 1.1.
