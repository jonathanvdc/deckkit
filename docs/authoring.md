# Authoring slides

A `Deck` holds an ordered sequence of slides, a theme, and a canvas size.
`Deck(slides)` uses Clarity. Pass `theme=` to [customize the theme](themes-and-fonts.md#customize-clarity).
A slide describes its content as a tree of views. DeckKit measures and places
that tree before exporting it. The [first-slide example](../README.md#build-your-first-deck)
shows the entire workflow.

## Compose views

Import the slide classes from `deckkit.views.slides`. Choose a layout based
on how much work you want the theme to do.

| Constructor | Layout |
| --- | --- |
| `Slide(layout)` | Use a complete layout across the canvas, without adding margins. |
| `SlideWithMargins(layout)` | Inset the layout by the theme’s slide margins. |
| `TitledSlide("Results", chart)` | Place a heading above the chart inside those margins. |
| `SectionSlide("Results", subtitle="Benchmarks")` | Start a numbered section with a centered heading and optional subtitle. |

Use a string for plain text in a slide, stack, grid cell, or component.
DeckKit turns it into a `Text` view when you construct the containing view.
Use `Text` explicitly for modifiers, styled spans, or verbatim spacing.
Format numbers yourself, for example `Metric(f"{elapsed} ms", "Compile time")`.
Structured inputs keep their own types, so a `MetricGroup` takes `Metric`
instances and a `Pipeline` takes `PipelineStage` instances.

The cover below supplies its own label and headline. The summary uses a
themed title. The results slide keeps the same layout and reads a timing
from the state at compile time.

```python
from deckkit import Deck
from deckkit.context import State
from deckkit.themes import MutedColor, TitleTextStyle
from deckkit.units import pt
from deckkit.views import Text, VStack
from deckkit.views.slides import SlideWithMargins, TitledSlide

summary = TitledSlide("Benchmark", "Run complete.")
cover = SlideWithMargins(
    VStack(
        Text("Compiler benchmark").foreground_style(MutedColor),
        Text("Performance review").font(TitleTextStyle),
        spacing=pt(12),
    )
)


class Results(TitledSlide):
    title = "Build time"

    def content(self, context):
        return f"{context.state['duration_ms']} ms after optimization"


deck = Deck([cover, summary, Results()])
deck.write_svg("results.svg", slide=3, state=State(duration_ms=210))
```

### Customize a slide

Override `content(context)` to change the content while keeping the slide’s
layout. The method can return a string or a view. DeckKit calls it for each
[build state](builds-and-export.md#add-a-build-to-a-slide). To control the
entire layout, subclass `Slide` and implement `body(context)`, which must
return a view. For a reusable part of a slide, implement
`CompositeView.body(context)` instead.

Use a class attribute for a fixed title, as in `Results` above. A property
can compute the title from instance data. Here the constructor supplies the
content and the property supplies the title.

```python
from deckkit.views.slides import TitledSlide


class Benchmark(TitledSlide):
    def __init__(self, name, duration_ms):
        super().__init__(content=f"{duration_ms} ms")
        self.name = name

    @property
    def title(self):
        return f"{self.name} time"


benchmark = Benchmark("Build", 210)
```

Supply each value once. For example, if a subclass defines `title`, pass
`content=...` to the constructor and leave out `title=`. Passing both a
constructor value and an override for the same slot raises `TypeError`.
A section opener can override `title` and `subtitle` in the same way.

### Combine views

Stacks and primitives live in `deckkit.views`. Components such as `Card`,
`Pill`, `Metric`, `BeforeAfter`, and `Pipeline` live in
`deckkit.views.semantic`. You can mix strings and views in a single stack.

```python
from deckkit.units import pt
from deckkit.views import HStack, Spacer
from deckkit.views.semantic import Pill

status = HStack(
    "Release build",
    Spacer(min_length=pt(12)),
    Pill("Ready"),
    alignment="center",
)
```

## Address slides by key

Assign a unique key to a slide to select it across edits and reordering.

```python
from deckkit import Deck
from deckkit.views import Slide

deck = Deck([Slide("Introduction"), Slide("Revenue").key("results")])
deck = deck.with_notes({"results": "Discuss the annual totals."})
report = deck.inspect()
results = report.slide("results")
warnings = report.diagnostics.filter(slide="results").warnings
```

`deck.slide("results")`, `deck.compile().slide("results")`, and
`deck.write_svg("results.svg", slide="results")` use the same address.
Integers are one-based numbers and strings are keys, even `"2"`.
Sequence indexing such as `deck[0]` stays zero-based. Pass a step enum
member or its index to `state()` or the `step=` argument of image export.
When you expand builds into individual slides, the first build keeps the key.

The key also identifies the root of the layout tree. When a descendant
uses the same key, narrow layout queries with a view type or scope.
`dataclasses.replace` on a custom slide reinitializes it without modifiers.
Apply the key, notes and other modifiers after replacing its fields.

### Link to a slide or section

```python
from deckkit import Deck, Section
from deckkit.views import Slide, Text

deck = Deck(
    [
        Slide(Text("Details").link_to(section="appendix")).key("home"),
        Section(
            "Appendix",
            [Slide(Text("Back").link_to("home", tooltip="Show the agenda"))],
            key="appendix",
        ),
    ]
)
```

`link_to` attaches a click action to the visible contents of a view. A child
can supply its own target. Give exactly one slide key or section key.
Section links go to the first slide in the section. The target resolves
in the final deck order, including after expanding builds into slides.
PowerPoint shapes keep native jump actions. `write_svgs` creates relative
links to opening states in the same directory. Individual SVGs and raster
images are static previews.

By default a missing destination fails linked export. Use
`link_to("home", optional=True)` on a return link if you plan to export
the appendix independently. A view with a missing optional target stays
visible without a click action.

## Number slides and sections

Use `SlideNumber()` wherever you would place text, including in a shared
footer. It measures using the one-based logical slide number and exports as
a live number field in PowerPoint. All build states of a logical slide share
that number. If you [expand builds into static slides](builds-and-export.md#export-powerpoint),
each resulting PowerPoint slide receives its own number.

Insert `SectionSlide("Performance", subtitle="What we measured")` from
`deckkit.views.slides` to start a section. The title and subtitle each accept
a string or a view. The default theme displays the section number above the
title. Set `.style(show_number=False)` to hide that label while still
starting the section. Use `SectionNumber()`
from `deckkit.views` to show the active section on subsequent slides. It
displays nothing outside a section. See [Number and reference content](variables.md)
for figures, build-by-build counters, and citations.

### Organize the deck into sections

```python
from deckkit import Deck, Section
from deckkit.views import Slide
from deckkit.views.slides import SectionSlide

deck = Deck(
    [
        Slide("Overview"),
        Section(
            "Results",
            [SectionSlide("Results"), Slide("Latency").key("latency")],
            key="results",
        ),
        Slide("Questions"),
    ]
)
part = deck.section("results")
location = deck.outline.slide("latency")
```

A top-level `SectionSlide` starts an implicit section running up to the
next opener or explicit section. Its plain-text title and optional key
identify that section. Override `section_title` to name a custom heading.
An explicit `Section` groups exactly its children. Openers inside it display
the same number. Loose slides outside a section have no section number.
PowerPoint receives native sections with any intervening loose slides
grouped as “Unsectioned”.

A custom slide can read `context.environment[CurrentSlide]` and
`context.environment[CurrentOutline]` from `deckkit.structure`. Use the
location’s `section.title`, `section.slide_numbers` or `section.number` for
a running heading or progress display. Check for a missing section first.
Standalone compilation has no deck outline.

Partial slices preserve membership as explicit groups, even when the
selection leaves out an opener. A full slice keeps the original entries.
Use your own `Counter` for custom numbering. Built-in slide and section
counts are read-only. Reordering an authored deck regenerates
numbers and headings. Combining compiled slides leaves rendered text intact.
Adjacent compiled pieces with the same section key and title rejoin.
Independent anonymous sections stay separate, even with identical titles.
Use `entries=` for the deck constructor’s sequence when passing it by name.
`deck.entries` includes the authored groups and `deck.slides` is flat.

## Add speaker notes

Pass `notes=` to a built-in slide constructor to attach presenter cues. Notes are
plain text. Use `\n` to start a new paragraph.

```python
from deckkit.views.slides import TitledSlide

results = TitledSlide(
    "Build time",
    "210 ms after optimization",
    notes="Ask for guesses.\n\nExplain how the benchmark was measured.",
)
```

Use `slide.with_notes(text)` or `deck.with_notes({"results": text, 3: None})`
to replace or clear selected notes. Other slides keep their notes.
Slides that compute their own notes control that value themselves.

To compute notes on a custom slide, override the `speaker_notes` property
and return a string. PowerPoint displays it in the Notes pane and Presenter View. See
[PowerPoint export](builds-and-export.md#export-powerpoint) for how builds
share notes.

## Size and arrange content

Use `HStack` for rows, `VStack` for columns, and `ZStack` for layered views.
Set stack spacing and other physical dimensions with `pt(...)`, `inch(...)`,
or `cm(...)`. For example, `pt(72)` and `inch(1)` describe the same length.
The default deck is 960 × 540 points. Pass `width` and `height` to `Deck` for
a different canvas.

Stacks align children across their main axis. `HStack` accepts `"top"`,
`"center"`, and `"bottom"`. `VStack` accepts `"leading"`, `"center"`, and
`"trailing"`. Use `Spacer()` to take up spare room along the stack axis,
`Spacer(pt(12))` for a fixed gap, or `Divider()` for a rule perpendicular to
the stack axis. The stack applies its normal spacing around spacers and
dividers.

Use `.flex(weight)` to divide the remaining space in proportion to each
child's weight. The weight defaults to 1. Each child responds with its
actual size. The stack redistributes unused space and makes room for
children that need more. For example, in a 100 pt row with no gap, a
spacer capped at 20 pt leaves 80 pt for the other spacer. This also works
with nested stacks and custom components. When minimums exceed the
available space, the stack keeps them and can overflow.

Use `HStack(alignment="first_baseline")` to align the first lines of
mixed-size text, or `"last_baseline"` to align the last lines of multiline
labels. A view without text aligns by its bottom edge. For a swatch or icon
beside a label, use `"cap_center"` to align the shape's center with the
middle of the capitals on the first text line. When cap height is unavailable,
DeckKit uses the center of that line's measured box. Guides follow the
positions of text through nested stacks, padding, and frames.
PowerPoint still determines where text sits inside each editable textbox.

To change a particular child's guide, use `.alignment_guide()` with a
function that returns an offset from the top of its measured box. For
example, `icon.alignment_guide("first_baseline", lambda box: box.height / 2)`
places the icon's center on the baseline. You can also create a
`VerticalAlignment` with a fallback function and pass it both to
`HStack` and to `.alignment_guide()`. A custom guide averages the positions
reported by nested children unless you supply a different combining function.

Layout modifiers wrap views in call order. In the following badge, the
background follows the size of the text including its padding. Moving the
padding call after the background call puts that space outside the badge.

```python
from deckkit.themes import SurfaceColor
from deckkit.units import pt
from deckkit.views import Rectangle, Text

badge = (
    Text("Ready")
    .padding(pt(6))
    .background(Rectangle(fill=SurfaceColor, corner_radius=pt(4)))
)
```

Use `frame(width=..., height=...)` for a fixed allocation. To negotiate size
with the parent, use minimum, ideal, and maximum dimensions. For example,
`frame(min_width=pt(120), max_width=unbounded)` takes the offered width when
it is large enough and uses the child's ideal size when the parent leaves
the width unspecified. Import `unbounded` from `deckkit.views`. Frames can
align an oversized child, and their contents can extend past their edges.

Use `background()` and `overlay()` for decoration by reference to a single
view's measured size. Use `ZStack` when the layers should contribute to the
size of the composition. For different padding on each edge, pass an
`EdgeInsets` value to `padding()`. Omitted edges default to zero.

`offset(x=..., y=...)` shifts the drawing while
preserving its layout space. `position(x=..., y=...)` places the view's center
at coordinates measured from the top left of its container. Pass an
`anchor` such as `RelativePoint.top_left` to place another point on the view.
Apply `.key()` before positioning a view when annotations should follow its
moved bounds.

An `Image` uses 96 DPI for its intrinsic size unless you provide a `dpi`
value. A frame and the image's contain or cover fit determine how it is
drawn. For vector graphics inside a layout, use `Rectangle`, `Ellipse`,
`Line`, or `Path` from `deckkit.views`. For size-dependent drawing, see
[Charts and diagrams](charts-and-diagrams.md).

Pass a `LinearGradient` as the fill for text or a rectangle when you need
more than one color. Use `.opacity(0.5)` to make a view translucent without
changing its layout. Nested opacity values multiply and apply to individual
paint operations, so overlapping shapes remain visible through one another.

### Fit text to a frame

Apply `.fit_font()` inside the frame that supplies its available space.

```python
from deckkit.units import pt
from deckkit.views import Code

listing = (
    Code("return transform(value)")
    .fit_font(minimum=pt(12), maximum=pt(18))
    .frame(width=pt(210), height=pt(40))
)
```

DeckKit tries the maximum first, then searches in 0.1 pt increments above
the minimum. Pass `step=pt(0.5)` for larger increments or supply
`sizes=(pt(18), pt(16), pt(12))` in place of the range. The largest
fitting candidate wins. Use `axes="width"` or `axes="height"` to check
only one dimension. It remeasures line breaks, styled spans and range anchors at
each size. Unconstrained dimensions impose no limit. If even the minimum
overflows, the content keeps that size and the usual overflow behavior.
For a stable size across builds, apply fitting **after** `.reserve_size()`
or to the whole `Variants` view with reservation enabled so all references
participate.

Reuse a `FontSizeRange` across several views or use a `FontSizeSet` for
a fixed typographic scale. Both are immutable sequences of increasing
sizes. A range always includes the maximum, even if the last step is
shorter. A set takes a snapshot and removes duplicate values.

```python
from deckkit.units import pt
from deckkit.views import Code, FontSizeRange, FontSizeSet, Text

listing_sizes = FontSizeRange(pt(12), pt(18), step=pt(0.5))
heading_sizes = FontSizeSet((pt(24), pt(30), pt(36)))
listing = Code("return normalize(value)").fit_font(listing_sizes)
heading = Text("Normalization").fit_font(heading_sizes)
```

### Share a font size across a layout

Wrap the composition in a `FontSizeGroup`. Both columns below use the
largest common base size that fits the row and each individual frame.

```python
from deckkit.units import pt
from deckkit.views import Code, FontSizeGroup, HStack

comparison = FontSizeGroup(
    HStack(
        Code("return x").fit_font().frame(width=pt(180)),
        Code("return normalize(x)").fit_font().frame(width=pt(180)),
    ),
    minimum=pt(12),
    maximum=pt(20),
)
```

Call `.fit_font()` without arguments on each participating view. The nearest
group sets its base size, including the text inside a marked composition.
Unmarked headings and captions retain their typography and still take up
space. Styled spans retain their proportions. Spacing and padding stay fixed.
Supplying a range or explicit sizes to `.fit_font(...)` creates an independent
group for that view, even within another group. To reuse a scale, pass
`sizes=listing_sizes` to `FontSizeGroup`. The group requires a view with
participating content. For a string, use `Text("label").fit_font()` inside
the group.

### Choose a layout that fits

`ViewThatFits` tries alternatives in order under the same proposal.
The first one that fits both available dimensions wins. For example,
switch from side by side to stacked when space is tight.

```python
from deckkit.units import pt
from deckkit.views import Code, HStack, VStack, ViewThatFits

before = Code("return x + 0")
after = Code("return x")
rewrite = ViewThatFits(
    HStack(before, after),
    VStack(before, after),
).frame(width=pt(190))
```

By default, `measurement="proposed"` allows wrapping and font fitting under
the parent proposal. For example, choose the shorter title before wrapping
by checking the natural width.

```python
from deckkit.units import pt
from deckkit.views import ViewThatFits

title = ViewThatFits(
    "Average request duration",
    "Latency",
    axes="width",
    measurement="ideal",
).frame(width=pt(140))
```

`measurement="ideal"` first removes constraints along the tested axes.
For `axes="height"` this preserves the proposed width for wrapping.
The selected view always receives the actual proposal for placement.
A missing dimension imposes no outer limit. If nothing fits, the last
alternative keeps its normal behavior, including any layout overflow error.
Decorations and annotations may extend beyond the primary content. Fixed
frames retain their internal overflow along each constrained axis.

Each alternative expands in a private key scope. Only the chosen one
participates in drawing and build reconciliation. Put keys for external
annotations and variable occurrences on the wrapper. Alternatives can
read variables. Updates inside any candidate raise an error because variable
evaluation precedes layout. For example, use
`entry.anchor(ViewThatFits(entry.label(), "…"))` to advance a counter
once, regardless of the selected alternative.

### Reserve space across builds

Use `.reserve_size()` when you know what else should fit in a slot. For
example, leave room for a longer status message throughout a build.

```python
from deckkit.geometry import RelativePoint
from deckkit.views import Text

status = Text("Queued").reserve_size(
    "Processing data", "Complete", axes="width", alignment=RelativePoint.left
)
```

DeckKit measures the content and each reference with the same parent proposal.
The default `axes="both"` takes the maximum width and height independently.
Choose `"width"` or `"height"` to reserve one dimension. The content keeps its
own size and defaults to center alignment. Apply shared font and theme modifiers
**after** `.reserve_size()` so the references inherit them too.

References are measured in their own key scopes. They can read variables and
slide numbers. Only the displayed content updates variables, contributes
alignment guides and anchors, or participates in builds and export.

### Select a variant

Use `Variants` when a build selects one of several alternatives. For example,
the following row keeps its second label in place when the first one changes.

```python
from deckkit.geometry import RelativePoint
from deckkit.views import HStack, Variants


def progress(phase):
    status = Variants(
        {"start": "Starting", "run": "Processing data", "end": "Complete"},
        selection=phase,
        reserve="width",
        alignment=RelativePoint.left,
    )
    return HStack(status, "Step 1 of 3")
```

Pass a nonempty mapping of keys to strings or views. Set `selection` to
one of the keys. The view preserves the key type, so a mapping keyed by
a `StepEnum` can use the current member directly as its selection.

By default, `reserve="both"` takes the maximum width and height independently,
as in [size reservation](#reserve-space-across-builds). Use `reserve="width"`
to let the height follow the selection or `reserve="height"` to let the width
follow it. All alternatives must be measurable in the current state.
Only the selected view updates variables, supplies anchors and participates
in builds.

Pass `reserve=None` to size the slot to the selected view. DeckKit looks up,
expands and measures only that view. The private key scope stays the same
as the selection changes, but neighbors can move and `.fit_font()` can
choose a different size for each selection. Alignment has no effect without
reserved space.

Apply `.flex()` to `Variants` itself to share space with other views in a
stack. An individual alternative's flex weight cannot change the slot's share.

Each `Variants` has a private key scope. The selected view always occupies
the same slot, regardless of mapping order. Use matching keys for elements
that should persist or distinct keys to animate removal and insertion.
Apply `.key("status")` to the wrapper to address it from outside. Named
anchors such as `Anchor.descendant("status", "term")` follow the selected
view, including its alignment offset. Any anchor you refer to must exist
on the selected view.

## Compare metrics in a group

Use `MetricGroup` to present related values in equal-width columns. By
default the group puts all metrics in one row. Set `columns=2` to fill
two columns from left to right, or `columns=1` to stack metrics vertically.
Here a single `Card` gives four metrics and their heading a shared surface.

```python
from deckkit.themes import MutedColor
from deckkit.units import pt
from deckkit.views import Text, VStack
from deckkit.views.semantic import Card, Metric, MetricGroup

metrics = MetricGroup(
    Metric("2.7×", "Throughput"),
    Metric("−38%", "Compile time"),
    Metric("−22%", "Memory"),
    Metric("−14%", "Binary size"),
    columns=2,
    highlight=0,
)
summary = Card(
    VStack(
        Text("Illustrative benchmarks").foreground_style(MutedColor),
        metrics,
        spacing=pt(24),
    )
).style(padding=pt(24))
```

![A two-by-two grid of compiler benchmarks highlights throughput in the upper left.](assets/gallery-metrics.png)

The zero-based `highlight` index follows the order of the arguments across
the whole group. For example, `highlight=2` would emphasize memory. Omit
`highlight` to use the primary color for every value.

The group gives each [Grid](#align-views-in-a-grid) column one equal share
of the width with `fr(1)`. Wrapped labels increase the
height of their row. A short final row starts at the left and keeps the
same column widths. If a value is too wide, choose fewer columns or a
smaller `value_font`. The group keeps your column count as the slide resizes.

For a narrow space beside a chart, use a single column.

```python
results = MetricGroup(
    Metric("2.7×", "Throughput"),
    Metric("+170", "Modules per minute"),
    columns=1,
    highlight=0,
)
```

![The gallery places two metrics in one column beside a throughput chart.](assets/gallery-results.png)

Inside an `HStack`, the group sizes its columns to the widest metric.
Apply `.flex()` to the group to give it a share of the available width.
For a single value, use `Metric` on its own.

The group uses large bold values and body-sized labels. If you
[pin your own fonts](themes-and-fonts.md#resolve-fonts-on-the-build-machine),
include the bold face. Use `metrics.style(spacing=pt(16))` to adjust the
row and column gaps, or set `value_font` and `label_font` on the group. A style set
directly on a child `Metric` takes precedence. To resize just one value
while keeping the group's bold weight, use
`Metric(Text("2.7×").font(size=pt(52)), "Throughput")`. See
[which style wins](themes-and-fonts.md#choose-which-style-wins) for
content overrides. Use `MetricGroup.style_token` to change group defaults
throughout a deck.

## Align views in a grid

Use `Grid` when views in different rows need to share column widths. Each
`GridRow` places its views in successive columns, and each row is as tall
as its tallest cell after text wraps. The example gives the rollout twice
the width of the pilot, with a divider above a note that spans both.

```python
from deckkit.units import fr, pt
from deckkit.views import Divider, Grid, GridCell, GridRow

overview = Grid(
    GridRow("Pilot", "Full rollout"),
    GridRow("One support team", "All support teams"),
    Divider(),
    GridRow(GridCell("Both plans use the same training material.", column_span=2)),
    columns=(fr(1), fr(2)),
    horizontal_spacing=pt(24),
    vertical_spacing=pt(8),
).frame(width=pt(504))
```

After the 24 pt gap, the grid divides 480 pt into three shares. The pilot
gets 160 pt and the rollout gets 320 pt. Use `columns=(fr(1),) * 3` for
three equal columns, or `columns=(pt(120), fr(1), fr(1))` for a fixed label
column and two equal data columns.

Grids and [tables](#present-exact-values-in-a-table) use the same sizing rules.

| Width | Behavior |
| --- | --- |
| `pt(120)` | Reserve exactly 120 pt. |
| `ColumnWidth()` | Fit the content. This is the default for unspecified columns. |
| `ColumnWidth(weight=1)` | Start at the preferred width and share extra space by weight when there are no fractional columns. |
| `fr(2)` | Take two shares of the space left after gaps, fixed widths, and content-sized columns. |

Import `ColumnWidth` from `deckkit.views` to set a `minimum`, `ideal`, or
`maximum`. Equal weights can yield different widths when the content
differs. Equal fractions always give equal widths. Use positive, finite
shares. With no width proposal, DeckKit sizes each share to fit the
widest requirement per share. If a narrower frame cannot fit the content
at the requested proportions, DeckKit reports a layout overflow.

Use `None` inside a row to leave a column empty before the next cell.
A view placed directly in the grid, like the divider, spans the whole grid.

The grid aligns content to the top left of each cell by default. Use a
`RelativePoint` on the grid, a row, or a cell to change that alignment.
For a row of text, code and [formulas](mathematics.md), set
`vertical_alignment="first_baseline"` on the grid. It aligns the first
baselines in each row and preserves the horizontal alignment. You can also
pass a custom vertical guide. Use the same option on `Variants` or
`.reserve_size()` when reserving height to hold a baseline across builds.
Set `contributes_width=False` on a `GridCell` when the view should take the
width assigned to it without influencing the width of the columns.

### Give wrapping content more room before reducing the type

Use `GridCell(..., keep_together=True)` to reserve a heading’s ideal width.
This also works across a span. A fixed column or a column maximum can still
make the request impossible. In that case the grid reports a width conflict.
A cell that reserves its width must contribute to column sizing.

For a row of explanations, allow the grid to trade width between columns
when the ordinary allocation needs too much height. Wrap the grid in a
`FontSizeGroup` to try this at each candidate size. Only the marked views
change size.

```python
from deckkit.units import pt
from deckkit.views import ColumnWidth, FontSizeGroup, Grid, GridCell, GridRow, Text

details = Grid(
    GridRow(GridCell("Parsing", keep_together=True), "Codegen"),
    GridRow(
        Text("Reuse the syntax tree after a small edit.").fit_font(),
        Text("Emit code.").fit_font(),
    ),
    columns=[ColumnWidth(weight=1), ColumnWidth(weight=1)],
    reflow=True,
).key("details")
panel = FontSizeGroup(details, sizes=[pt(14), pt(16)]).frame(
    width=pt(280), height=pt(110)
)
```

`reflow=True` keeps the initial allocation when it fits. With a positive
width offer, the grid can retry a tall layout or an overflowing child.
It probes the widths needed for shorter rows, reuses the column solver
and measures the revised layout. Fixed widths, column limits, gaps,
fractions and spans still apply. The search tries a shared reduction
and a bounded number of individual rows. A short row can wrap onto
an extra line when another row saves more height. This search can miss a feasible split,
especially with custom views that grow taller at greater widths.
If it finds no verified fit, the original measurement explains the failure.
Hard width conflicts that prevent an initial layout still fail immediately.

### Share widths between separate rows

A grid is convenient when the whole composition has columns. To align
just one part of several independent views, use the same `SharedWidthGroup`
for those parts.

```python
from deckkit.views import HStack, SharedWidthGroup, Text, VStack

terms = SharedWidthGroup()


def entry(term, description):
    label = Text(term).shared_width(terms, alignment="leading")
    return HStack(label, Text(description))


glossary = VStack(
    entry("IR", "Intermediate representation"),
    entry("Backend", "Target-specific code generator"),
    alignment="leading",
)
```

Each frame offers its child the widest intrinsic width in the group
and forwards the height proposal. Alignment can be `"leading"`, `"center"`
(the default) or `"trailing"`. Hidden participants still reserve space.
The group includes every registered participant in the layout pass, even
those in rejected `ViewThatFits` alternatives. Give each alternative its
own group for independent sizing. Widths are computed afresh on each pass.
When combining the two features, use
`Text(term).fit_font().shared_width(terms)` inside a `FontSizeGroup`.
The width calculation then sees each participant at the candidate font
size. Fixed-size members can omit `fit_font()`. Putting the font modifier
outside the width modifier changes the sizing scope. Incompatible
widths across chosen placements raise an error naming the two views.

## Present a list of items

Use `ItemList` to present related points or a sequence. It accepts strings
and views, keeps them in the order you supply them, and uses bullets by
default. Pass `ordered=True` when the sequence matters and you want numbered
markers. Both marker styles inherit the text color. Clarity leaves 10 pt
after the marker column and 12 pt between rows.

```python
from deckkit.views.semantic import ItemList

requirements = ItemList(
    "Support Python 3.9 and later.",
    "Keep PowerPoint export optional.",
)
```

Rows take the width offered by the parent and grow with their content. Use
`.frame(width=...)` to wrap longer labels to a specific width. With no width
proposal, rows use their natural widths. DeckKit sizes the shared marker
column to the widest marker and aligns markers with the first line of text,
so wrapped lines start at the same inset as the first line.

A custom `marker` factory receives the one-based ordinal for a numbered
list or `None` for a bulleted list. A `row` factory receives the assembled
marker and content together. Here the marker adds a leading zero to
each step number, and the row factory wraps the whole step in a card.

```python
from typing import Optional

from deckkit.themes import AccentColor
from deckkit.units import pt
from deckkit.views import Text, View
from deckkit.views.semantic import Card, ItemList


def step_marker(ordinal: Optional[int]) -> View:
    label = f"{ordinal:02d}" if ordinal is not None else "•"
    return Text(label).foreground_style(AccentColor)


def step_row(content: View) -> View:
    return Card(content).style(padding=pt(12))


procedure = ItemList(
    "Run the benchmark.",
    "Compare against the baseline.",
    ordered=True,
).style(marker=step_marker, row=step_row)
```

To add a stripe to the card, supply a custom `surface` factory to
`Card.style(...)`. The [banded surface example](../examples/card_surfaces.py)
draws bands along any edge of the padded row and layers overlapping bands
in the order supplied.

Set `ItemList.style_token` in a theme to share the factories and spacing
across a deck. A list's `.style(...)` can override individual fields.
Use consistent leading padding across rows to keep their content aligned.
Wrap content in `ListItem` and give it a distinct `.key(...)` when you want
the whole row to keep its identity as it moves across builds.
For a different arrangement, register a
[semantic renderer](themes-and-fonts.md#customize-a-component) for `ItemList`.

## Present exact values in a table

Use `Table` when readers need to compare or look up values. A `TableColumn`
gives a header and selects or computes a value for each row. The example
uses sample timings to show both cases. The first three columns read
fields on the row, and the last computes a change and formats it as a
percentage. DeckKit still aligns that formatted number to the trailing
edge. Headers follow their column's alignment by default.

```python
from dataclasses import dataclass

from deckkit.themes import SurfaceColor
from deckkit.units import fr, pt
from deckkit.views.semantic import RowStyle, Table, TableColumn


@dataclass(frozen=True)
class Timing:
    name: str
    before_ms: int
    after_ms: int


timings = [
    Timing("Parse", 40, 38),
    Timing("Optimize", 160, 112),
    Timing("Emit", 60, 54),
]
comparison = (
    Table(
        timings,
        row_key=lambda row: row.name,
        columns=(
            TableColumn("Compiler pass", lambda row: row.name, width=pt(170)),
            TableColumn("Before (ms)", lambda row: row.before_ms, width=fr(1)),
            TableColumn("After (ms)", lambda row: row.after_ms, width=fr(1)),
            TableColumn(
                "Change",
                lambda row: row.after_ms / row.before_ms - 1,
                format=lambda change: f"{change:+.0%}",
                width=fr(1),
            ),
        ),
    )
    .style(alternate_row=RowStyle(background=SurfaceColor))
    .frame(width=pt(590))
)
```

The first column reserves 170 pt. Each numeric column gets 140 pt,
including cell padding. Headers and text labels can wrap, and the tallest
cell determines the row height. Fractional columns reserve enough room to
keep formatted numbers together. See [grid sizing](#align-views-in-a-grid)
for the other width options.

Use `cell=` to turn the selected value into a view. The
[timings example](../examples/tables.py) returns a `Sparkline` on a shared
scale for each row and reserves a fixed width for its column. Its `style_cell`
callback tints selected values while keeping their ordinary text formatting.
`TableColumn.style` and `header_style` can set a cell's background,
foreground, font, padding, and alignment. A header can also be a view.

Use `Table.style_token` for a theme's header, body, alternate rows,
cell defaults, and row separators. Fields set on `alternate_row` augment
the body style. A table's `row_style` callback can adjust the result for
each body row, such as adding a rule above a total. From there, column
overrides and `style_cell` refine each cell. A cell fill sits over the row
fill, and the rules draw over both. Use `separator=` on a column for a rule
at its trailing edge. At a shared row boundary, the following row's
`rule_above` takes precedence over the preceding row's `rule_below`.

The [showcase comparison](../examples/showcase.py) uses `fr(1.5)` for
the compiler pass and `fr(1)` for each of three numeric columns. Its
`row_style` highlights the changed pass and draws a rule above the total.
The last column subtracts the new time from the original time and displays
a dash for zero. With `pptx="native"`, the result is one editable PowerPoint
table.

![Skipping Lower saves 72 ms. The total falls from 282 ms to 210 ms while the other three passes stay unchanged.](assets/timing-comparison.png)

Use distinct row and column keys if they can move across builds. The
[PowerPoint export guide](builds-and-export.md#export-tables-to-powerpoint)
covers native tables and the default shape export.

## Add shadows and preserve groups

Attach `.shadow()` to the view that should cast the shadow. In this example
the rounded background casts the shadow and the text sits above it. Moving
`.shadow(lift)` after `.background(surface)` uses the assembled view's
combined silhouette. Shadows can extend beyond a view's layout bounds,
while its measured size and annotation anchors stay in place.

```python
from deckkit.effects import Shadow
from deckkit.themes import Color, SurfaceColor
from deckkit.units import pt
from deckkit.views import Rectangle, Text
from deckkit.views.semantic import Card

lift = Shadow.drop(color=Color("#142033"), opacity=0.18, radius=pt(8), y=pt(3))
surface = Rectangle(fill=SurfaceColor, corner_radius=pt(10))
badge = Text("Ready").padding(pt(8)).background(surface.shadow(lift))
card = Card("Release complete").style(shadow=lift)
```

`Card` applies its `shadow` style field to the default recipe's surface. Set
that field through `Card.style_token` for a shared theme treatment.
`.shadow()` also accepts a `DesignToken[Shadow]`, and `Shadow.color` accepts
a color token. Canvas elements such as `Rect` and `CanvasText` accept the
same shadow values via their `shadow` argument.

### Name and group editable objects

Use `.named("Current revenue")` to label an editable object independently of
its layout key. For a composite, `.grouped("Results")` keeps its children
together in the PowerPoint Selection Pane. You can still edit, reveal
and move the children independently. PowerPoint also creates a group
when a native shadow spans several shapes.

```python
from deckkit.views import Text, VStack

results = (
    VStack(
        Text("Q2 results").named("Heading"),
        Text("Sales rose by 14%").named("Finding"),
    )
    .grouped("Quarterly results")
    .key("results")
)
```

An ungrouped composite passes its name to its painted children. The
closest name wins. For decorated text, name the text before adding the
background or group the complete object. Names apply when a shape first
appears. A new shape on a later build includes the build number. DeckKit
disambiguates repeated names and uses text, keys or shape types for
unnamed objects. To inspect the underlying drawing paths, export with
`deck.write_pptx("debug.pptx", shape_names="identity")`.

When migrating custom drawables, replace `DrawableMetadata.group_name`
with `name`. Only an explicitly authored label populates this field and
SVG’s `data-deckkit-name` attribute. PowerPoint derives its fallback labels
at export time, including labels based on keys.

See [Builds and export](builds-and-export.md#export-shadows-to-powerpoint)
for PowerPoint shadow support.

## Set text

`Text` accepts plain strings or structured `TextLine` and `TextSpan` values.
Use spans to style parts of a line, and a line background when the highlight
should follow every wrapped line. The default wrapped flow uses whitespace
breaks and collapses ordinary space sequences. Use a nonbreaking space
(`"40\u00a0MB"`), a narrow nonbreaking space (`"40\u202fMB"`) or a
figure space (`"40\u2007MB"`) to keep a value and its unit together, even
across style changes. Legends also keep such words intact. Allow enough
width for the whole word and its swatch.

Choose `flow="verbatim"` to preserve spaces and line breaks. If text
is too long for the available width, adjust the text, layout, or typography
explicitly.

See [Present source code and terminal output](presenting-code.md) for syntax
highlighting, code marks, diffs, and animated walkthroughs.

### Compose a paragraph

Use `Text.compose` for prose with styled fragments. String parts can
contain line breaks. A `TextSpan` holds a single line of text. Plain
strings, spans and `TextBoundary` positions form one source for wrapping,
styling and selection.

```python
from deckkit.themes import SpanStyle
from deckkit.views import Text, TextSelection, TextSpan

call = TextSpan.code("map", SpanStyle(weight="bold"), key="function")
caption = Text.compose(
    "On this map, ",
    call,
    " runs once per point. ",
    TextSpan("See the results").link_to("results", optional=True),
)
assert caption.text == "On this map, map runs once per point. See the results"
focused = caption.highlight(TextSelection.span("function"))
```

The `function` anchor identifies just the second occurrence of “map”.
Use the same key with [a range annotation](#anchor-a-text-range) or pass
`TextSelection.span("function")` to `style`, `highlight` or `decorate`. Keys must be
unique in the paragraph. Keys and links must cover whole graphemes.
Inline slide and section links work in PowerPoint runs, native table
cells and linked SVG previews. If the whole paragraph has a destination,
an explicit fragment link takes precedence. A missing optional destination
leaves that fragment inert. In this case only the text runs are clickable,
including in native PowerPoint tables.

Use `Text.compose("x", TextSpan.superscript("2"))` for a power or
`Text.compose("H", TextSpan.subscript("2"), "O")` for a chemical formula.
Both accept a style and a key. A nonzero `SpanStyle(baseline_shift=0.3)`
sets reduced script text and raises its baseline by a fraction of the
surrounding font size. Negative values lower it. The supported range is
−1 to 1, with zero restoring ordinary lettering. PowerPoint retains the
nominal point size and native baseline setting. The SVG preview estimates
script lettering at 65% of the parent size.
For stacked fractions, radicals, large operators or aligned equations,
see [Typeset mathematics](mathematics.md).

`TextSpan.code` selects `CodeFont` and the `"code"` text role. It keeps the
paragraph size and spacing. The code face supplies its own weight and
italic setting. Pass a `SpanStyle` to override either one. You can still
style a selection spanning several fragments on the resulting `Text`.

### Put a view inside a paragraph

```python
from deckkit.units import pt
from deckkit.views import Inline, Rectangle, Text, TextSelection

marker = Rectangle().frame(width=pt(14), height=pt(10)).key("swatch")
legend = Text.compose("Look for ", Inline(marker, key="sample"), " on the map.")
focused = legend.highlight(TextSelection.span("sample"))
```

`Inline` measures its child at its ideal size, aligns its first baseline
(or bottom edge) with the text and wraps it as one object. Give flexible
views a frame. Add `.alignment_guide("first_baseline", ...)` to adjust
the child. The `Inline` key names a range and gives the embedded view a
stable position in the paragraph's identity tree, even if another object
is inserted before it. An explicit `.key()` on the child takes precedence
and can follow the view between paragraphs in the same key scope.

Each object occupies one source position (U+FFFC). A range can highlight
the reserved space. Style the child itself to change its appearance.
A hidden child keeps its space and hides its own range anchor. PowerPoint
uses separate editable objects and text boxes. Use shape-based tables
for these paragraphs. To let a component participate directly, implement
`as_inline(self) -> Inline` on it.

### Include computed values

```python
from deckkit import Deck
from deckkit.citations import Citations, Reference
from deckkit.variables import slide_count
from deckkit.views import Slide, Text

papers = Citations({"trees": Reference("Drawing trees")})
claim = Text.compose(
    "See ",
    papers.inline("trees", locator="p. 7").link_to("references"),
    " on slide ",
    slide_count.inline(),
    " of ",
    slide_count.inline(final=True),
    ".",
)
reading = Deck([Slide(claim), Slide(papers.bibliography()).key("references")])
```

A variable or numbered occurrence supplies an `inline()` field with the
same formatting options as its standalone value. A citation registers
its source in reading order and shares numbering with standalone citations.
Use `link_to` on a field to make just its rendered value clickable.
See [variables and references](variables.md).

Inside `ViewThatFits`, register the citation on the wrapper. Each
alternative can read the label with `citation.inline_reference()`.
This method only reads an existing number. Use `papers.inline("trees")`
to cite the work directly in a paragraph.

A hidden graph node or label can still register its citations when the
graph reserves space for it. To number a reference on its first visible
build, use `inline_reference()` inside the graph and apply
`citation.occurrence.anchor(diagram)` on the build that introduces it.

```python
from deckkit.views import Text, ViewThatFits

citation = papers.cite("trees", locator="p. 7")
adaptive = citation.occurrence.anchor(
    ViewThatFits(
        Text.compose("The root comes first ", citation.inline_reference()),
        Text.compose("Root first ", citation.inline_reference()),
        axes="width",
        measurement="ideal",
    )
)
```

With a field, `Text.compose` returns a `SelectableText`. Its `style`,
`highlight` and `anchor` selections resolve separately in each build after
all fields have values. Use a span key or boundaries to follow a range
when those values change length.

```python
from deckkit.variables import slide_count
from deckkit.views import SelectableText, Text, TextBoundary, TextSelection

number = TextSelection.between("start", "end")
footer: SelectableText = Text.compose(
    "Page ", TextBoundary("start"), slide_count.inline(), TextBoundary("end")
).highlight(number, key="page")
```

Selections must match in every build where the paragraph occurs.
Without fields, composition returns a `Text` with immediate source access
and support for block decorations. Arbitrary views remain separate layout
elements.

### Anchor a text range

Use a named range to point at words inside a keyed view. The anchor follows
the text through wrapping, padding and placement. Its rectangle encloses
the selected parts of all rendered rows, including their line heights.

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.geometry import RelativePoint
from deckkit.views import Text

sentence = Text("Reuse the first result").anchor("reuse", "first").key("claim")
example = Annotated(
    sentence,
    Label(
        Anchor.descendant("claim", "reuse", RelativePoint.bottom),
        Text("↑"),
        alignment=RelativePoint.top,
    ),
)
```

A string selects one exact match. Import `TextSelection` from
`deckkit.views` to be more specific. All selections refer to the source
before wrapping and tab expansion. `Text` and `Code` convert CRLF and CR
line endings to LF, including in literal queries. Count offsets in
`view.source.text`, where every line break occupies one position. Endpoints
must respect grapheme boundaries. For typed helpers, `Selection` accepts a
string or any `TextSelection`, including a `TextRange`.

A style change inside a grapheme takes effect after the whole character.
For example, a combining accent inherits the style of its base letter.
Highlights and rules preserve glyph shaping when the text color stays
the same. Range geometry assumes left-to-right text. A right-to-left
word may render correctly while its range anchors are out of place.

| Selection | Meaning |
| --- | --- |
| `TextSelection.literal("x", occurrence=2)` | Second non-overlapping match |
| `TextSelection.literal("x", occurrence="all")` | All non-overlapping matches |
| `TextSelection.range(2, 6)` | Python slice with an exclusive end |
| `TextSelection.lines(2, 4)` | One-based lines 2 through 4, including blank rows |
| `TextSelection.between("a", "b")` | Text between named `TextBoundary` positions |

For a custom query, subclass `TextSelection` and implement `select(source)`.
Move custom matching logic from older `resolve` overrides into this method.
Use `source.resolve(query)` or `query.resolve(source)` to validate the result.
Return ordered, disjoint text ranges or one inclusive line span. DeckKit
derives the corresponding ranges for whole lines, including blank ones.

```python
from deckkit.selection import ResolvedSelection, SourceIndex, TextSelection


class LastLine(TextSelection):
    def select(self, source: SourceIndex) -> ResolvedSelection:
        last = len(source.starts)
        return ResolvedSelection((), lines=(last, last))
```

### Style a range

Use `SpanStyle` for authored spans, syntax rules and selection overrides.
Later styles override only the properties they specify. For example, the
second call here retains the first call’s font. Changing paint alone keeps
the original wrapping and glyph advances.

```python
from deckkit.themes import AccentColor, CodeFont, SpanStyle
from deckkit.views import Text

summary = (
    Text("Calling sum twice repeats the work.")
    .style("sum", SpanStyle(face=CodeFont))
    .style("sum twice", SpanStyle(foreground=AccentColor))
)
```

Use `face=CodeFont` or a concrete `Font` to retain the surrounding size,
line spacing and fallback fonts. The same option works on a whole view,
as in `Text("sum").font(face=CodeFont)`. A face supplies its own weight
and italic setting. In overlapping span styles, an explicit
`weight` or `italic` remains in effect until another span style sets
that field. [Whole-view modifiers](themes-and-fonts.md) apply in order.
For a complete typography role, use `SpanStyle(font=CodeTextStyle)`.
You can combine these options to change the face of a role.

### Highlight a range

`highlight` uses the theme’s `HighlightColor` (18% accent mixed
into the surface color) unless you specify a `background`. It preserves
the original text colors unless you pass `foreground`. The fill follows
each selected run across line breaks.

On `Code`, use `.highlight(TextSelection.lines(2, 4))` or
`.highlight(CodeSelection.line("result"))` to draw one band across the
full listing width, including indentation and blank lines. The band spans
the reserved width of a `CodeEvolution` listing and extends through the
padding of a `CodeBlock`. Literal, token and character selections stay
tight to the text, even when a match occupies an entire line.

Both `highlight` and `style` accept a `key` for annotations. A line
highlight exports the band bounds, so a callout can follow its outer edge.
Use `.anchor()` separately to target the text itself. Give the view its
own key for `Anchor.descendant`.

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.geometry import RelativePoint
from deckkit.views import Code, TextSelection

source = (
    Code("return pow(d, 3) + pow(d, 3)")
    .highlight(TextSelection.literal("pow(d, 3)", occurrence=2), key="repeat")
    .key("expression")
)
example = Annotated(
    source,
    Label(
        Anchor.descendant("expression", "repeat", RelativePoint.bottom),
        "↑ reuse",
        alignment=RelativePoint.top,
    ),
)
```

### Decorate selected text

`decorate(selection, decoration, key=...)` works on both text and code.
An `Underline` or `Strikethrough` follows each fragment across visual rows.
An `Outline` or custom view uses one enclosing rectangle, even for disjoint
matches. A `LineBand` spans the block width across the selected rows. Use
`LineBand(content=view)` for a custom band. The optional key names the
selection for annotations and keeps a box decoration identifiable across builds.

```python
from deckkit.themes import AccentColor
from deckkit.views import LineBand, Text, TextSelection, Underline

description = (
    Text("Measured once\nReused across slides")
    .decorate(TextSelection.lines(2), LineBand())
    .decorate("once", Underline(AccentColor))
)
```

## Migrate to deck entries

| Previous usage | With explicit sections |
| --- | --- |
| `Deck(slides=items)` | `Deck(items)` or `Deck(entries=items)` |
| `replace(deck, slides=items)` | `replace(deck, entries=tuple(items))` |
| `compiled_slide.label` | `compiled_slide.location.label` |

To reverse all slides and retain section membership, use `deck[::-1]`.
`Deck(reversed(deck))` rebuilds the flat slide sequence and drops explicit
section headings. Reorder `deck.entries` if you want to move whole groups.

## Upgrade slides from 0.4 to 0.5

Import `Slide`, `SlideWithMargins`, and `TitledSlide` from
`deckkit.views.slides`. The constructors still accept `notes=`.

| In 0.4 | In 0.5 |
| --- | --- |
| `Slide.from_view(view)` | `Slide(view)` |
| `TitleAndContentSlide.of(title, view)` | `TitledSlide(title, view)` |
| Subclass `TitleAndContentSlide` | Subclass `TitledSlide` and keep your `title` and `content(context)` overrides |
| Override `SlideWithMargins.body_without_margins(self, context)` | Rename the method to `content(self, context)` |
| Read `section.notes` on a `SectionSlide` | Read `section.speaker_notes` |

If you style text inside a component, check the rendered slides after
upgrading. Explicit styles on the content now take precedence over
[component defaults](themes-and-fonts.md#choose-which-style-wins).
