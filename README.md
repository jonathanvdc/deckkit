# DeckKit

DeckKit is a Python library for building PowerPoint presentations with a
declarative, SwiftUI-inspired API. Compose slides from reusable views, let
DeckKit calculate their layout, and describe how they change with each click.
The exported PowerPoint keeps text and shapes editable.

[Make a slide](#make-a-slide) · [Explore the features](#features) · [Run the showcase](#run-the-showcase) · [Browse the guides](https://github.com/jonathanvdc/deckkit/blob/main/docs/README.md)

![DeckKit showcase cover with an example that combines a metric and a bar chart.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/showcase.png)

## Make a slide

Use Python 3.9 or later. The example below uses string content and the
default theme introduced after [v0.4.0](https://github.com/jonathanvdc/deckkit/tree/v0.4.0#make-a-slide).
To try it from a checkout, run these commands in the repository root.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[pptx]'
```

In Windows PowerShell, use `.\.venv\Scripts\Activate.ps1` in place of the
`source` command. To use a [PyPI release](https://pypi.org/project/deckkit/),
run `python -m pip install 'deckkit[pptx]'` for the last step and follow
the README for that release.

This example puts a metric and two lines of text side by side using sample
compiler timings. Save it as `metrics.py` and run `python metrics.py`.
The default Clarity theme uses bundled fonts, so the example works
without installing fonts separately.

```python
from deckkit import Deck
from deckkit.fonts import Font
from deckkit.themes import MutedColor, SurfaceColor, Typography
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Text, unbounded
from deckkit.views.semantic import Metric
from deckkit.views.slides import TitleAndContentSlide


slide = TitleAndContentSlide.of(
    "Compose a metric and text",
    HStack(
        Metric("−26%", "Compile time").style(
            value_font=Typography(Font("Source Sans 3", "bold"), pt(86))
        ),
        Text("282 ms before\n210 ms after").foreground_style(MutedColor),
        alignment="center",
        spacing=pt(110),
    )
    .frame(max_width=unbounded, height=pt(280))
    .background(Rectangle(fill=SurfaceColor, corner_radius=pt(8))),
)
deck = Deck([slide])
deck.write_pptx("metrics.pptx")
```

`Metric` accepts the value and label as strings. Use `Text` when you want
to style the text directly, as with the muted timings above.
`TitleAndContentSlide.of()` provides the title layout and margins. `HStack`
places the metric and the timings side by side. The frame takes the width
inside the slide margins, so the panel adapts when you change the canvas
width. The script writes `metrics.pptx` with the bundled fonts embedded.

![The HStack lays out a large −26% metric next to two lines of timing text inside the title-and-content template.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/metrics.png)

To preview the same slide in a browser, replace the last line with
`deck.write_svg("metrics.svg", embed_fonts=True)`. SVG export works with
the base `deckkit` package. Next, [reveal the metric on a click](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide)
or [try a different layout](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md#compose-views).

## Features

The showcase reuses the same sample timings so you can see what each
DeckKit feature does with familiar content. Each preview below pairs the
rendered result with a guide to building it.

### Compose reusable layouts

Both cards use the same `VStack`. The extra line in the second label moves
its chart down. An overlay marks each chart's top edge, and a `Connector`
draws the dashed arrow between them.
[Authoring slides](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md)

![A dashed arrow connects the two chart edges, showing a drop of one line under the wrapped label.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/layout-reflow.png)

### Turn data into charts and diagrams

A `BarMark` maps pass names to positions and durations to heights. A
`Pipeline` connects the stages, and a `Canvas` adds the dashed branch from
Parse to Optimize. The teal accent ties that branch to the skipped stage.
[Charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md)

![A four-bar timing chart highlights Lower at 72 ms. Beside it, a dashed line connects Parse to Optimize while bypassing Lower.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-and-diagram.png)

### Reveal and animate content on a slide

A `SlideTimeline` starts the first bar on a click, staggers the remaining
bars, and waits for the last one before fading in the callout. Fixed scale
domains keep the bars in place as new ones appear.
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide)

![The −26% metric stays in place as the Parse, Lower, Optimize, and Emit bars fade in, followed by a callout showing 72 ms saved.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-build.gif)

### Walk through code and terminal output

On the first click, `CodeEvolution` inserts the guard and moves the matching
`save(passes)` line to its indented position. The next click moves the
focus highlight. On both clicks, `Terminal.replay()` types a command and
pauses before showing its output.
[Presenting code](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md)

![Side-by-side animation of a Python listing adding a guard and moving its focus highlight, and a terminal typing two commands before showing their output.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/code-and-terminal.gif)

### Style the same content for different decks

Both panels render the same metric and chart views. The left inherits
Clarity from the deck. The right applies Editorial's tokens to that copy
with `.with_tokens()`. [Themes and fonts](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md)

![The same chart and metric use teal accents under Clarity and copper accents under the Editorial theme.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/theme-comparison.png)

### Keep numbers and references in sync

The 26% reduction comes from the same timings as the chart. The `[1]`
marker points to the source in the footer. The reference to Figure 1
shares its number with the caption, even if you rearrange the slides.
[Number and reference content](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md)

![Compile time fell 26%, from 282 ms to 210 ms. The citation matches the source below and Figure 1 shows the baseline timings.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/citations-and-figures.png)

### Export for editing or preview

Edit the metric and chart as PowerPoint objects, export a single build
state as SVG or PNG, or replay the slide's builds in a looping GIF.
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md)

![Three export treatments show selection handles for an editable PowerPoint object, a still chart for SVG or PNG, and stacked frames for looping GIF playback.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/export-formats.png)

## Run the showcase

The showcase starts with the quickstart slide, then walks through the
features above. Each demo pairs the rendered slide with a Python excerpt
that explains which DeckKit calls produced what you see.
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

[Browse recipes by task](https://github.com/jonathanvdc/deckkit/blob/main/docs/README.md)
or [compare export formats and dependencies](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#choose-an-export-format).
The [architecture guide](https://github.com/jonathanvdc/deckkit/blob/main/docs/design.md)
explains how views become drawables, how the compiler compares build states,
and how to implement a custom layout.

## License

DeckKit is available under the [MIT License](https://github.com/jonathanvdc/deckkit/blob/main/LICENSE).
Its bundled fonts use the SIL Open Font License 1.1.
