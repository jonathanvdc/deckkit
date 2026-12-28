# DeckKit

**Build editable PowerPoint presentations in Python.**

![DeckKit banner with a compile-time metric and a bar chart.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/showcase.png)

[Quickstart](#build-your-first-deck) · [Agentic slide creation](#agentic-slide-creation) · [Features](#features) · [Where to go next](#where-to-go-next)

DeckKit brings SwiftUI-style declarative programming to presentations.
Compose slides from reusable views and describe what changes with each
click. DeckKit lays out the views and turns those changes into PowerPoint
animations.

Suppose you’re presenting a 26% drop in compile time. You want the
headline number to sit just above the chart that explains it. A
[vertical stack](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md#size-and-arrange-content)
expresses that relationship directly in Python.

```python
from deckkit.views import VStack
from deckkit.views.semantic import Card, Metric


def result(chart, change):
    label = "Compile time"
    return Card(VStack(Metric(change, label), chart))
```

During review, a colleague asks whether the result covers every module
in the benchmark. To make that clear on the slide, you change one line.

```diff
-    label = "Compile time"
+    label = "Compile time across every module in the benchmark"
```

![Two versions of the card side by side. A dashed arrow connects the top edges of the charts, showing that the longer label pushes the chart down one line.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/layout-reflow.png)

The label now takes up two lines. DeckKit moves the chart down and
makes the card taller, keeping the same gap between the label and the chart.

## Agentic slide creation

The distinction between describing a layout and specifying its coordinates
becomes particularly useful when working with coding agents.

Consider the decisions that go into designing a slide. Which finding
deserves emphasis? Would a chart or a table make the comparison clearer?
How should the different elements be arranged to guide the audience’s
attention?

With a low-level presentation API, an agent has to translate each of
these decisions into precise coordinates and dimensions. It has to
estimate how much space text will occupy, align related elements, and
check for overlaps. As the example above illustrates, even a small
editorial change can invalidate much of that work.

**DeckKit lets agents work at the level of composition.** An agent can
decide that a headline belongs above a chart and that the two should
form a card. DeckKit takes care of measuring and positioning the
individual elements, even as their content changes.

DeckKit’s standard components also encode design best practices, so
agents can draw on established conventions when composing slides.
Teams can capture their own design decisions in shared themes and
reusable views, making it easier for agents to produce presentations
consistent with the team’s visual identity.

The agent can run the script, inspect a preview, and refine the slide.
If a grid is too wide, for example, DeckKit’s [diagnostics](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#find-the-slide-behind-an-error)
identify the slide and report the required and available widths.

You can review the wording, calculations, and layout changes in Git
alongside the rendered slides. Your collaborators can keep editing the
finished deck in PowerPoint.

## Features

Whether you write the Python yourself or work with a coding agent, you
can build a whole presentation around a single result. The examples below
follow that result from a reusable card to a set of charts and tables,
then show how to keep references in sync, pace a talk, and share the deck.

### Reuse a design across presentations

The `result` function above combines a metric and a chart into one
[reusable view](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md#customize-a-slide).
Give the card new data for the next report, or use it in another
presentation and let it pick up that deck’s [theme](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md).

![The same metric and chart in two themes. Clarity uses teal on white and Editorial uses copper on cream.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/theme-comparison.png)

### Build several slides from one dataset

A single set of measurements can supply the headline figure, the chart
that explains it, and the table a reader will want to check later.
When the measurements change, rerun the script to update all three.

For a talk, pair a [chart and a diagram](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md).
The chart shows how much time each step took. The diagram shows which
step the new compiler skips. If readers need to edit the underlying
values, [export a native PowerPoint chart](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#export-charts-with-editable-data)
with its own workbook.

![A bar chart highlights the 72 ms spent in Lower. A dashed path in the adjacent diagram bypasses that stage.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-and-diagram.png)

For the appendix, turn the measurements into an
[editable PowerPoint table](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#export-tables-to-powerpoint)
that highlights any row where the timing changed.

![A before-and-after table highlights the only row that changed. The total falls from 282 ms to 210 ms.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/timing-comparison.png)

### Rearrange slides without losing track of references

Insert a figure earlier in the deck and DeckKit updates both “Figure 1”
in the caption and “See Figure 1” in the text. [Citations](https://github.com/jonathanvdc/deckkit/blob/main/docs/variables.md)
follow the order in which you use the sources.
You can also [link agenda items to slide or section keys](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md#link-to-a-slide-or-section)
so the links follow the slides when you move them.

![The text and caption share the number Figure 1. The citation beside the timings points to the source in the footer.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/citations-and-figures.png)

### Decide what the audience sees on each click

A reader can take in a chart at their own pace. In a talk, you might
want to give the audience a moment with the headline before revealing
the evidence.

![The percentage stays visible as four bars appear in sequence, followed by a callout explaining the time saved.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/chart-build.gif)

Describe the slide at each [step of the reveal](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide).
DeckKit compares successive steps to work out what appears, moves, or
disappears. A single click can start a whole sequence, as it does above.

The same idea works for a [code walkthrough](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md).
Supply successive versions of the code and a terminal transcript. DeckKit
can animate the edits and replay the commands in sync, all inside PowerPoint.

![A Python listing gains a guard clause and shifts focus while a terminal types commands and displays their output.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/code-and-terminal.gif)

### Animate an equation

Why does the square of `x + 3` contain a `6x` term? In
[Think in squares](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md#present-mathematics),
two strips in a diagram become two terms in an equation. Each click
simplifies the sum. The corner stays orange as it moves with the equation.

![Two strips of area 3x combine into 6x while the orange 9 stays at the right end of the equation.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/square-expansion.gif)

[Give terms names](https://github.com/jonathanvdc/deckkit/blob/main/docs/mathematics.md#track-terms-across-builds)
so `MathEvolution` can follow them across steps. You can still edit the
equations in PowerPoint.

### Share the same work in several formats

The stills and animations on this page come from the
[example decks](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md). You can
[export a single step](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#choose-an-export-format)
as SVG or PNG, replay a sequence as a looping GIF, or share the editable
PowerPoint deck with animations and speaker notes.

## Build your first deck

Start with two measurements. You’ll calculate the percentage change,
highlight it on a slide, and then turn the row into a two-column grid.

![A slide titled Compile time compares 282 ms before with 210 ms after and highlights the 26% reduction.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/metrics.png)

### Install DeckKit

DeckKit requires Python 3.9 or later. Install it from
[PyPI](https://pypi.org/project/deckkit/) with the `pptx` extra for PowerPoint export.

```sh
python -m pip install "deckkit[pptx]"
```

<details>
<summary>Virtual environments and Windows setup</summary>

To use a virtual environment, run these commands before installing DeckKit.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

In Windows PowerShell, replace the `source` command with `.\.venv\Scripts\Activate.ps1`.

</details>

### Compose the slide

Each `Metric` pairs a value with a label. A `MetricGroup` arranges the
three metrics in a row, and a `Card` gives them a shared background.
The index starts at zero, so `highlight=2` picks out the percentage.

```python
from deckkit import Deck
from deckkit.views.semantic import Card, Metric, MetricGroup
from deckkit.views.slides import TitledSlide

before, after = 282, 210
change = (after - before) / before

metrics = MetricGroup(
    Metric(str(before), "Before (ms)"),
    Metric(str(after), "After (ms)"),
    Metric(f"{change:+.0%}", "Change"),
    highlight=2,
)

slide = TitledSlide("Compile time", Card(metrics))
deck = Deck([slide])
deck.write_pptx("metrics.pptx")
```

Save this as `metrics.py` and run `python metrics.py`. Open `metrics.pptx`
in PowerPoint to see the slide and edit the individual values.

### Try a two-column grid

How much time did the change save? Add the difference as a fourth
metric and set `columns=2` in the same group.

```diff
     Metric(f"{change:+.0%}", "Change"),
+    Metric(str(before - after), "Saved (ms)"),
+    columns=2,
     highlight=2,
```

Run `python metrics.py` again. The two measurements now share the top
row, with the percentage and time saved together below.

![A two-column grid shows 282 and 210 ms across the top, with the highlighted −26% change and 72 ms saved below.](https://raw.githubusercontent.com/jonathanvdc/deckkit/main/docs/assets/metrics-grid.png)

Try changing `after` to `188` and rerun the script. The slide now shows
a 33% drop and 94 ms saved. To preview it in a browser, add
`deck.write_svg("metrics.svg", embed_fonts=True)` to the script.
SVG export works with the base `deckkit` package.

## Where to go next

The banner at the top of this page is a wider version of the showcase
cover. Open the deck to explore the examples from this README alongside
excerpts from the Python that produced them.

### Explore the showcase

The showcase lives in the DeckKit repository. After
[installing DeckKit](#install-deckkit), clone the repository and run the example.

```sh
git clone https://github.com/jonathanvdc/deckkit.git
cd deckkit
python -m examples.render
```

Open `output/deckkit.pptx` in PowerPoint. Try editing a chart label,
then start the slide show to play the animations.

[Browse the showcase source](https://github.com/jonathanvdc/deckkit/blob/main/examples/showcase.py) · [Explore the component gallery](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md)

For a longer example, run `python -m examples.thesis_defence` from the
same directory. The [66-slide thesis defence](https://github.com/jonathanvdc/deckkit/blob/main/examples/README.md#rebuild-a-thesis-defence)
combines animated code, equations, diagrams and editable charts. Run it
with `--inspect` to check the layout at every step.

### Build your own presentations

The [authoring guides](https://github.com/jonathanvdc/deckkit/blob/main/docs/README.md)
are organized by task. Start with the part of your deck you want to work on.

- [Compose layouts and reusable views](https://github.com/jonathanvdc/deckkit/blob/main/docs/authoring.md)
- [Visualize data with charts and diagrams](https://github.com/jonathanvdc/deckkit/blob/main/docs/charts-and-diagrams.md)
- [Customize a theme](https://github.com/jonathanvdc/deckkit/blob/main/docs/themes-and-fonts.md#customize-clarity)
- [Reveal content one click at a time](https://github.com/jonathanvdc/deckkit/blob/main/docs/builds-and-export.md#add-a-build-to-a-slide)
- [Typeset mathematics and animate a derivation](https://github.com/jonathanvdc/deckkit/blob/main/docs/mathematics.md)
- [Present code and replay terminal sessions](https://github.com/jonathanvdc/deckkit/blob/main/docs/presenting-code.md)

### Under the hood

The [architecture guide](https://github.com/jonathanvdc/deckkit/blob/main/docs/design.md)
follows a slide from a tree of Python views to editable PowerPoint objects.
It explains how DeckKit lays out the views and infers animations from the
changes between successive steps.

## License

DeckKit is available under the [MIT License](https://github.com/jonathanvdc/deckkit/blob/main/LICENSE).
Its bundled fonts use the SIL Open Font License 1.1.
