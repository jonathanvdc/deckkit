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

The metric slide uses the same layout and styling tools as a full deck. You
can reuse its benchmark as a component, add a breakdown from data, and decide
when the audience sees it.

### Compose reusable layouts

Use slide templates for standard layouts and nest stacks and grids to arrange
your own. A `VStack` places its children in order, so a chart below a caption
moves down when the caption wraps. Components such as `Metric`, `Table`, and
`ItemList` fit into the same layouts. Put a layout in a Python function or
define a custom view to reuse it with different content.
[Authoring slides](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md)
walks through composition, sizing, and alignment.

### Turn data into charts and diagrams

In the benchmark, `BarMark` maps each compiler pass to a category and its
duration to a bar height. Combine marks on shared scales for richer charts,
or use a `Canvas` to draw a diagram at the size layout gives it. Anchors let
an annotation follow the view it points to as the layout changes.
[Charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md)
shows how to map data, style axes, and draw custom geometry.

### Reveal and animate content on a slide

Describe the opening and subsequent states with `SlideTimeline`. DeckKit
compares them and writes the changes as PowerPoint animations. In the
showcase, the hidden chart reserves its space in the opening state, then
`Transition.fade()` brings it in on the next click while the metric stays
put. For a walkthrough with still images of both states, see
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide).

### Walk through code and terminal output

Use `Code` for syntax-highlighted listings, `Diff` to compare snippets, and
`CodeEvolution` to step through edits. Below, the listing inserts an
`if passes:` guard, slides `save(passes)` under it, and moves the focus
highlight from line to line. Beside it, `Terminal.replay()` types each
command and pauses before showing its output. Follow the examples in
[Presenting code](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md).

![Side-by-side animation of a Python listing adding a guard and moving its focus highlight, and a terminal typing two commands before showing their output.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/code-and-terminal.gif)

### Style the same content for different decks

Set typography, color, and spacing through a theme and override them for
one view when needed. The showcase applies Clarity on the left and
Editorial on the right to two instances of the same benchmark component.
[Themes and fonts](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md)
covers theme tokens, component styling, and font embedding.

![The same chart and metric use teal accents under Clarity and copper accents under the Editorial theme.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/theme-comparison.png)

### Keep numbers and references in sync

Add a source to a `Citations` catalog and cite it from a slide to get an
inline marker such as `[1]`. Use the same catalog to put the full reference
on its first-use slide or collect references in a bibliography. Figure
captions and slide and section numbers can also follow presentation order
as you rearrange the deck.
[Number and reference content](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md)
shows the citation footer and numbered figure patterns.

### Export for editing or preview

Use `deck.write_pptx()` to hand off slides with editable text and shapes.
Chart marks and labels export as shapes and text you can edit individually.
For a build preview, use `deck.write_svg()` or `deck.write_png()` to render
one state, or `deck.write_gif()` to replay the slide's builds in a loop.
[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md)
covers editable tables, static previews, and animation export.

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
