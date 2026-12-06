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

These examples take the compile-time benchmark from reusable views and
raw timings through a click-through slide and its exported files.

### Compose reusable layouts

Put a layout in a Python function to reuse it with different content.
Here, each `VStack` places a label above its timing, and an `HStack` puts
the two timings side by side. Pass `comparison` as the content of a slide.

```python
from deckkit.units import pt
from deckkit.views import HStack, Text, VStack


def timing(label, milliseconds):
    return VStack(Text(label), Text(f"{milliseconds} ms"), spacing=pt(4))


comparison = HStack(timing("Before", 282), timing("After", 210), spacing=pt(40))
```

[Authoring slides](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md)
walks through slide templates, stacks, grids, and tables.

### Turn data into charts and diagrams

Each row below supplies a compiler pass and its duration. `BarMark` uses
the pass name to place the bar, the duration to set its height, and the
formatted duration to label it.

```python
from deckkit.charts import BarMark, Chart, value
from deckkit.units import pt

passes = [("Parse", 38), ("Lower", 72), ("Optimize", 118), ("Emit", 54)]
chart = Chart(
    BarMark(
        passes,
        x=value("Pass", lambda row: row[0]),
        y=value("Milliseconds", lambda row: row[1]),
        label=lambda row: f"{row[1]} ms",
    ),
    y_axis=None,
).frame(width=pt(600), height=pt(260))
```

[Charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md)
shows how to combine marks, style axes, and draw custom diagrams with `Canvas`.

### Reveal and animate content on a slide

This slide uses `chart` from the previous example. `SlideTimeline.steps(2)`
gives it an opening state and one click. The hidden chart reserves its
space, then fades in while the summary above it stays put.

```python
from deckkit.animation import SlideTimeline, Transition
from deckkit.units import pt
from deckkit.views import Slide, Text, VStack


class Breakdown(Slide):
    def timeline(self):
        return SlideTimeline.steps(2)

    def body(self, context):
        breakdown = chart.hidden(when=context.state["step"] == 0)
        return VStack(
            Text("Compile time fell by 26%."),
            breakdown.transition(Transition.fade()),
            spacing=pt(24),
        ).padding(pt(48))
```

For a walkthrough with still images of both states, see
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

A `Citations` catalog assigns numbers in citation order. Here, `cite()`
places `[1]` beside the claim, and `bibliography()` supplies the matching
reference for the slide footer.

```python
from deckkit.citations import Citations, Reference
from deckkit.units import pt
from deckkit.views import HStack, Text

benchmark = Reference("Illustrative compiler timings", authors=("DeckKit showcase",))
sources = Citations({"benchmark": benchmark})
claim = HStack(
    Text("Compile time fell from 282 ms to 210 ms."),
    sources.cite("benchmark"),
    alignment="first_baseline",
    spacing=pt(4),
)
footer = sources.bibliography()
```

[Number and reference content](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md)
shows how to place the footer and keep figures, slides, and sections numbered
as you rearrange the deck.

### Export for editing or preview

The same `Breakdown` slide can become an editable PowerPoint, a still of the
revealed chart, or a looping GIF. For the raster previews, install
`rsvg-convert` and use the editable setup under
[Run the showcase](#run-the-showcase).

```python
from deckkit import Deck
from deckkit.themes import ClarityTheme

deck = Deck([Breakdown()], theme=ClarityTheme())
deck.write_pptx("benchmark.pptx")
deck.write_png("benchmark-revealed.png", step=1, width=1200)
deck.write_gif("benchmark.gif", width=960, click_hold=1)
```

[Builds and export](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md)
covers SVG previews, editable tables, and raster export options.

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
