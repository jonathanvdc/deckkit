# Charts and diagrams

Use a chart when your data should determine mark positions and axis labels.
Use a timeline when you want to tell the story of an ordered series of events.
Use a canvas when you want to draw your own geometry at the size assigned by
layout. All three fit into a slide as views, so you can arrange them in stacks and
attach annotations to their measured geometry.

## Show a sequence of milestones

Use `Timeline` for an ordered list of events with a shared vertical rail.
Labels are display text, so they can repeat and can describe dates, phases,
or release versions. Each marker aligns with the first line of its event.
A string description starts beside the label and wraps to the text column.
For richer content, pass a view to `TimelineEvent` and it appears below the
label.

```python
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views.semantic import Timeline, TimelineEvent

timeline = (
    Timeline(
        TimelineEvent("May 6", "Pilot opens to the support team."),
        TimelineEvent("May 13", "Feedback review and accessibility checks."),
        TimelineEvent("May 13", "Updated onboarding goes live."),
        fill_height=True,
    )
    .style(
        marker_color=Color("#00675B"),
        spacing=pt(14),
    )
    .frame(width=pt(320), height=pt(260))
)
```

By default the timeline takes the height its events need. With
`fill_height=True`, a taller allocation spreads the gaps evenly while keeping
`spacing` as the minimum. In a stack, use `.flex()` on the timeline to let it
share spare room along the stack's main axis. To claim the offered width, use
`.frame(max_width=unbounded, alignment=RelativePoint.top_left)`.
Import `unbounded` from `deckkit.views` and `RelativePoint` from `deckkit.geometry`.

The rail, markers, labels, and spacing draw their defaults from the theme.
Use `.style(...)` for one timeline or override `Timeline.style_token` for
the whole theme. The style can also set `label_font` to a typography token
and hide the rail with `rail_width=pt(0)`. Give each event a distinct
`.key(...)` if events move or change across slide builds.

## Map data to marks

A `Chart` combines one or more marks with shared scales. Give `BarMark`
your rows and use `value()` to define how each row maps to a data channel.
In the example, the row `("Lower", 72)` produces a bar in the Lower category.
It reaches 72 on the y scale and displays “72 ms” above the bar. The same
rows can also supply the columns of a [table](authoring.md#present-exact-values-in-a-table).

```python
from deckkit.charts import Axis, BandScaleSpec, BarMark, Chart, value
from deckkit.themes import AccentColor, ChartSecondaryColor
from deckkit.units import pt
from deckkit.views import unbounded

passes = [
    ("Parse", 38),
    ("Lower", 72),
    ("Optimize", 118),
    ("Emit", 54),
]

chart = Chart(
    BarMark(
        passes,
        x=value("Pass", lambda row: row[0]),
        y=value("Duration", lambda row: row[1]),
        fill=lambda row: AccentColor if row[0] == "Optimize" else ChartSecondaryColor,
        label=lambda row: f"{row[1]} ms",
        key=lambda row: row[0],
    ),
    x_axis=Axis(grid=False),
    y_axis=None,
    x_scale=BandScaleSpec(padding_inner=0.32, padding_outer=0.1),
).frame(max_width=unbounded, height=pt(330))
```

![The gallery highlights Optimize. Its 118 ms account for 42% of the four passes combined.](assets/gallery-bars.png)

Charts show both axes by default. Here `y_axis=None` hides the value axis
because the labels include units. `x_axis=Axis(grid=False)` keeps the category
names and hides the vertical gridlines. Set `x_axis=None` to hide the value
axis on a horizontal bar chart.

The gallery uses `AccentColor` for the longest pass and
`ChartSecondaryColor` for the rest. The secondary color follows the theme's
surface and primary colors. Clarity uses caption-sized ticks and body-sized
data labels. Override `ChartTickTextStyle` and `ChartDataLabelTextStyle`
for smaller plots or larger projection screens.

Bars use a band scale for categories and a linear scale for values by default. Use
`Axis(title="Compiler pass", label_rotation=-45)` on the x axis for longer
category names. DeckKit reserves space for the rotated labels and the
title inside the frame. Automatic tick placement accounts for the final
distance between labels and keeps both endpoints when possible.
`Axis(label_policy="all")` and explicit tick lists keep every in-domain
tick even when labels overlap. If the plot becomes too short, increase the frame
height or shorten the labels. For horizontal bars, set
`orientation="horizontal"` on `BarMark` and map the numbers to `x` and
categories to `y`.

The chart infers domains from its marks. Specify `LinearScaleSpec(domain=...)`
to compare several charts on the same range, or `BandScaleSpec(domain=...)`
to enforce a category order. Pass `None` as `x_axis`, `y_axis`, or `legend` to
hide that decoration. An unconstrained chart prefers 320 × 180 pt. A proposed dimension takes
precedence. Use `.frame(ideal_width=..., ideal_height=...)` to provide a
different ideal size. The frame includes axes and the legend. Keep at
least 1 pt of plot space per axis after insets, axes and legends. If the
frame cannot accommodate these or a mandatory title, `ViewThatFits` can
choose a smaller alternative. For a chart that changes across build states, give
the marks stable per-row keys, and give separate mark sets distinct series
names when they share a chart. DeckKit exports marks as drawing elements
and labels, so in PowerPoint you can edit the individual shapes and text.

## Group bars by series

Use `position="grouped"` on a `BarMark` with a `color` channel to give
each series a slot within each category. Here the two engines share a
throughput axis. Compare the first build with the second by changing
`show_new` to `True`.

```python
from deckkit.charts import BarMark, Chart, Legend, value
from deckkit.units import pt

throughput = [
    ("VGG", "Baseline", 167),
    ("VGG", "SkeleShare", 164),
    ("TinyYolo", "Baseline", 608),
    ("TinyYolo", "SkeleShare", 645),
]
show_new = False
comparison = Chart(
    BarMark(
        throughput,
        x=value("Kernel", lambda r: r[0]),
        y=value("GOPS", lambda r: r[2]),
        color=value("Engine", lambda r: r[1]),
        position="grouped",
        visible=lambda r: show_new or r[1] == "Baseline",
        key=lambda r: r[0],
        label=lambda r: f"{r[2]}",
    ),
    legend=Legend(position="top", title=""),
).frame(width=pt(640), height=pt(300))
```

Each mark determines its own slots in order of first appearance. A missing
series leaves a gap. Pass `group_domain=("Baseline", "SkeleShare")` to
control slot order or reserve space for a series absent from the data.
The color scale controls the palette and legend order independently.
Keys only need to be unique within a group.

By default `color` supplies the group. To determine position and paint
independently, specify `group` explicitly. For example, this chart uses
the same highlight for every engine that reaches the target.

```python
from deckkit.themes import AccentColor, MutedColor

targets = Chart(
    BarMark(
        throughput,
        x=value("Kernel", lambda r: r[0]),
        y=value("GOPS", lambda r: r[2]),
        group=value("Engine", lambda r: r[1]),
        position="grouped",
        fill=lambda r: AccentColor if r[2] >= 600 else MutedColor,
        key=lambda r: r[0],
    )
)
```

Use one row per category and group. With the default `position="overlay"`,
each bar uses the full category band.

For [click builds](builds-and-export.md#add-a-build-to-a-slide), derive
`visible` from the current step. Hidden rows still contribute to scale
domains, legend entries and label measurements, so revealing a bar leaves
the other bars in place.

## Show missing values and clipped bars

Return `None` from a bar's numeric channel to keep its category and series
slot without drawing a bar. The missing row contributes to the legend and
category order. DeckKit excludes it from the numeric domain and skips the
value formatter. Set `missing_label="×"` to mark the gap at the baseline.
Zero remains a measurement on a linear scale.

Use an explicit quantitative domain to focus on a range of interest.
Bars stop at its limits. Set `clipped_label=True` to show the original
values beyond those limits. This example shows speedups from 0.5× to 2×,
with one missing result and one clipped bar in each direction.

```python
from deckkit.charts import Axis, BarMark, Chart, LogScaleSpec, RuleMark, value
from deckkit.units import pt

results = [("A", 0.17), ("B", None), ("C", 1.25), ("D", 10.4)]
limited = Chart(
    RuleMark(y=1),
    BarMark(
        results,
        x=value("Kernel", lambda r: r[0]),
        y=value("Speedup", lambda r: r[1]),
        baseline=1,
        missing_label="×",
        clipped_label=True,
    ),
    y_scale=LogScaleSpec(domain=(0.5, 2), base=2),
    y_axis=Axis(formatter=lambda t: f"{t:g}×"),
    x_axis=Axis(grid=False),
).frame(width=pt(480), height=pt(240))
```

For custom text, use `clipped_label=lambda r: f"{r[1]:g}×"`. This function
receives the original row only when its value is outside the domain.
Values exactly at a limit use the ordinary `label` function. By default
`label` also applies to clipped bars. Set `clipped_label=False` to suppress
those labels, or return `None` from either formatter to skip one label.

For horizontal bars, set the domain on `x_scale`. Both orientations support
linear and logarithmic scales. Log scales still require positive values
and a positive baseline. The [thesis defence](../examples/thesis_defence/charts.py)
combines these options with grouped bars in Figure 9.

## Place the legend

The default legend is a vertical column on the right. Use
`Legend(position="top")` for a horizontal legend above the chart or
`Legend(position="bottom")` to place it below the x-axis labels and title.
Both use the full width inside the chart insets. DeckKit measures each
entry with `ChartLegendTextStyle`, wraps long labels, and centers horizontal
rows. If the legend cannot fit vertically, increase the chart height or
shorten the entries. DeckKit raises a layout error for an oversized legend.

By default the legend title comes from the color channel. Set
`title="Engines"` to rename it or `title=""` to show only the entries.
Pass `legend=None` to hide the entire legend.

A color channel produces square, point or line samples matching its mark.
An explicit `OrdinalScaleSpec` domain sets the legend order. To describe
custom styles without a color channel, pass entries directly.

```python
from deckkit.charts import Legend, LegendEntry
from deckkit.themes import AccentColor, MutedColor

key = Legend(
    position="bottom",
    entries=(
        LegendEntry("Observation", AccentColor, "point"),
        LegendEntry("Target", MutedColor, "line"),
    ),
)
```

## Group lines by series

Map `color` to the category that identifies each series. A single
`LineMark` draws a separate line for each category and supplies the
legend. These observations alternate between two engines.

```python
from deckkit.canvas import Stroke
from deckkit.charts import Chart, Legend, LineMark, value
from deckkit.units import pt

samples = [
    (1, "Isolated", 85),
    (1, "Incremental", 10),
    (2, "Isolated", 185),
    (2, "Incremental", 20),
    (3, "Isolated", 220),
    (3, "Incremental", 30),
]
timings = Chart(
    LineMark(
        samples,
        x=value("Batch", lambda r: r[0]),
        y=value("Time (ms)", lambda r: r[2]),
        color=value("Engine", lambda r: r[1]),
        stroke=Stroke(width=pt(2)),
        key=lambda r: r[0],
    ),
    legend=Legend(position="bottom"),
).frame(width=pt(480), height=pt(270))
```

For multiple lines of the same color, pass a separate `group` channel
such as `group=value("Experiment", lambda r: r.experiment)`. Each group
must have a single color category. You can also omit `color` and set a
custom stroke per group. `group_domain` controls group drawing order.

Rows retain their input order within each series. A missing x or y value
(`None`) or a row hidden by `visible` breaks just that line. Hidden rows
still determine the axis limits and legend entries. Row keys can repeat
across series, so the batch number works as a key here.

The color scale sets the color of each line and its isolated points.
The stroke controls width, dash pattern, opacity, caps and joins. To
emphasize a series, pass a `stroke` function that takes its first row
and returns a `Stroke`. The [thesis defence](../examples/thesis_defence/charts.py)
uses a thicker stroke for total saturation on slide 49 and reveals the
other six series on click.

## Compare ratios on a log scale

A logarithmic axis gives equal space to equal ratios. For a speedup, set
the bar baseline to 1 and draw a `RuleMark` at parity. A speedup of 2×
extends as far above the line as 0.5× extends below it.

```python
from deckkit.canvas import Stroke
from deckkit.charts import (
    Axis,
    BarMark,
    Chart,
    DataLabel,
    LogScaleSpec,
    RuleMark,
    value,
)
from deckkit.themes import AccentColor, PrimaryColor
from deckkit.units import pt

ratios = [("A", 0.5), ("B", 2), ("C", 4)]
speedups = Chart(
    BarMark(
        ratios,
        x=value("Kernel", lambda r: r[0]),
        y=value("Speedup", lambda r: r[1]),
        baseline=1,
        label=DataLabel(suffix="×", color=AccentColor),
    ),
    RuleMark(y=1, stroke=Stroke(PrimaryColor, pt(2)), key="parity"),
    x_axis=Axis(grid=False),
    y_axis=Axis(formatter=lambda t: f"{t:g}×"),
    y_scale=LogScaleSpec(base=2),
).frame(width=pt(500), height=pt(280))
```

Pass original values to the marks, scale domain and rules. The axis
formatter also receives original values. Both `x_scale` and `y_scale`
accept `LogScaleSpec`. All values on that axis must be finite and positive,
including bar baselines. The default base is 10. DeckKit rounds inferred
limits out to powers of the base unless you pass `nice=False`. An explicit
`domain=(lower, upper)` sets the limits directly.

Set `Axis(ticks=(0.5, 1, 1.5, 2))` to choose exact tick positions in
original units, independently of the log base. Explicit ticks also work on
linear and band scales. DeckKit skips ticks outside the displayed domain.

A rule takes exactly one position. Use `y=` for a horizontal line or
`x=` for a vertical line. It inherits the axis kind, so `RuleMark(x=2024)`
can mark the center of a year band. Rules contribute to inferred domains
by default. Use `include_in_domain=False` to draw a reference only when
it falls within the existing domain.

[Shaded regions](chart-annotations.md#shade-a-band-or-rectangle) draw behind
the axes. Other marks draw above the axes, followed by data labels. Marks
within each layer follow argument order. See [chart annotations](chart-annotations.md)
for schematic axes and callouts at data coordinates.

Bars, points and lines accept `label=True`, a function returning text or
`None`, or a `DataLabel`. The default text is the magnitude for bars, the
y value for points and the group name for lines. Use
`DataLabel(position="inside")` to put a bar label inside its free end.
Literal units can surround either default or custom text, as in
`DataLabel(prefix="≈", suffix="×")`. A callback returning `None` hides the
entire label, including its units.
The default position is `"outside"` for bars and `"end"` for line labels.
Pass a color, a function of the row or `color="series"` to use the mark’s
paint. A clipped bar can have its own `clipped_label=DataLabel(...)`.
See the
[thesis defence charts](../examples/thesis_defence/charts.py) for a
logarithmic comparison of five engines and a two-step speedup reveal.

## Extend chart layout

For a mark with fixed values, subclass `PreparedChartContent` and implement
`domain_contributions()` and `plan(context)`. The chart resolves the
domains before calling `plan`. A simple mark can return
`MarkPlan(self.layout)`. To reserve space, pass `ChartOverflow` values
for `geometry` and `labels`. On each axis the chart reserves the larger
of the two margins at each end. If those margins would consume the
plot, it tries the geometry margins alone. If those still leave no
space, it drops both margins on that axis and clips symbols at the
frame. The layout callback receives the final ranges. It can close over
the label text and sizes chosen during planning.

In `layout`, use `context.contains("x", x)` to check a coordinate.
`context.data_bounds` spans the final scale ranges. The surrounding
`context.plot_bounds` includes the margins for labels and marker radii.
Lines and paths are clipped to the data bounds. Use `MarkLayout` to return
Canvas elements and `LabelRequest(text, mark)` values, where `text` is a
`CanvasText` at the preferred anchor. Pass the same `CanvasElement`
instance you put in `elements` as `mark`, exactly once in the chart. When wrapping it in a
`CanvasItem`, pass the inner element. Its label follows the mark’s
visibility and clip. Automatic `kind="inside"` placement checks the
visible bounds and ignores only the owning area during collision checks.
For custom symbols, inside placement checks the bounding rectangle, so
allow for empty corners on irregular shapes. Use `Bounds` for a standalone
guide without a painted owner. It does not exempt an
identical painted rectangle. Stroke clearance uses the centerline and half
the stroke width. It can underestimate the tips of sharp miter joins.
Add hidden marks with `layout.add(element, visible=False)` to reserve
space during automatic label placement.

For a data-driven mark, subclass `ChartContent` and implement `prepare()`.
Return a `PreparedChartContent` with the observations for this render.
DeckKit calls `prepare()` once before resolving scales, so domains,
measurement and drawing can all use the same data. This also works inside
`CompositeChartContent`.

## Label selected points

Use `PointMark` for a scatter chart. A missing x or y skips the point.
Hidden rows (`visible` returns false) still contribute to the scales.
Map its `color` channel to a category to distinguish series and get a
legend. When the series are easy to
separate, you can put their names next to the points and pass `legend=None`
to `Chart`.

![Debug and Release builds take longer as module count increases. Each series is labeled beside its rightmost point.](assets/gallery-scatter.png)

The [gallery's `ScatterChartSlide`](../examples/api_sketch.py) finds the
largest module count in each configuration. Its `PointMark` label function
returns the configuration name for that point and `None` for the others.
The chart keeps horizontal gridlines to help readers compare build times.

```python
from deckkit.charts import (
    Axis,
    Chart,
    LinearScaleSpec,
    OrdinalScaleSpec,
    PointMark,
    value,
)
from deckkit.themes import AccentColor, Color
from deckkit.units import pt
from deckkit.views import unbounded

runs = [
    ("Debug", 18, 8.4),
    ("Debug", 31, 12.1),
    ("Debug", 45, 16.8),
    ("Release", 22, 6.2),
    ("Release", 39, 9.7),
    ("Release", 54, 12.9),
]
configurations = ("Debug", "Release")
rightmost = {
    name: max(modules for config, modules, _ in runs if config == name)
    for name in configurations
}


def label(run):
    name, modules, _ = run
    return name if modules == rightmost[name] else None


scatter = Chart(
    PointMark(
        runs,
        x=value("Modules", lambda run: run[1]),
        y=value("Seconds", lambda run: run[2]),
        color=value("Configuration", lambda run: run[0]),
        label=label,
        radius=pt(9),
    ),
    color_scale=OrdinalScaleSpec(
        (Color("#626D84"), AccentColor), domain=configurations
    ),
    legend=None,
    label_policy="automatic",
    x_axis=Axis(title="Modules", grid=False),
    y_axis=Axis(title="Seconds", tick_count=4),
    y_scale=LinearScaleSpec(domain=(5, 20)),
).frame(max_width=unbounded, height=pt(355))
```

Labels use the point's fill color and `ChartDataLabelTextStyle`. DeckKit
measures the text to reserve room at the plot edges.

## Avoid overlapping data labels

Set `Chart(label_policy="automatic")` to place labels together across the
chart's points, lines and bars. This is independent of `Axis.label_policy`,
which controls tick labels. The default chart policy, `"all"`, keeps
the original label positions even when labels overlap.

- Point and line labels prefer the right side. DeckKit tries other sides when a label
  would cover another label, a point, a bar, a rule or a line segment.
  Labels aligned in a column spread vertically in point order, with short
  leader lines to connect
  displaced names to their points.
- Bar labels stagger along the length of the bars. Inside labels must fit
  inside their own bar. Hidden bars and their labels reserve space across
  click builds.
- If no candidate fits inside the plot without a collision, DeckKit omits
  that label. Earlier marks and rows have priority. Increase the frame size
  or select fewer labels if a particular label is essential.

## Label lines directly

Use `LineMark(label=True)` to place each series name beside its last
visible observation in the domain. For grouped lines, the name comes
from the group, which defaults to the color category. A single line uses
`series` if supplied, otherwise the y channel
label. Pass `legend=None` to hide the legend and `label_policy="automatic"`
to separate nearby labels. The [thesis defence](../examples/thesis_defence/charts.py)
uses this combination for seven series on slide 56.

```python
from deckkit.charts import Chart, LineMark, value
from deckkit.units import pt

samples = [
    ("Parse", 1, 10),
    ("Parse", 2, 22),
    ("Emit", 1, 16),
    ("Emit", 2, 21),
    ("Link", 1, 32),
    ("Link", 2, 20),
]
direct_labels = Chart(
    LineMark(
        samples,
        x=value("Batch", lambda r: r[1]),
        y=value("Time (ms)", lambda r: r[2]),
        color=value("Phase", lambda r: r[0]),
        label=True,
    ),
    label_policy="automatic",
    legend=None,
).frame(width=pt(460), height=pt(240))
```

For custom text, use `label=lambda r: f"{r[0]} ({r[2]} ms)"`. The function
receives the last drawable row in each series, in input order. Return
`None` to skip a label. Gaps and trailing missing values never create
extra labels. A fully hidden series reserves space for its eventual label
during click builds.

Labels match the line color and use `ChartDataLabelTextStyle`. The dot
at each labeled endpoint uses `point_radius`. Set `point_radius=pt(0)`
to remove the dots and suppress isolated observations.

## Show a trend over time

For forecasts, gaps or staged reveals, see
[change style at a data point](chart-annotations.md#change-style-at-a-data-point).

`LineMark` connects observations in the order you supply them. Sort by the
x value first if the data arrives out of order. The x channel accepts
numeric positions or categories, while the y channel takes numbers.
Return `None` from the y accessor to leave a gap at that x position.
An isolated observation draws as a dot. Set `point_radius=pt(0)` to
hide isolated points.

```python
from __future__ import annotations

from dataclasses import dataclass

from deckkit.charts import Axis, Chart, LineMark, value
from deckkit.units import pt


@dataclass(frozen=True)
class Run:
    number: int
    duration_ms: float | None


runs = [Run(1, 89), Run(2, 86), Run(3, None), Run(4, 82), Run(5, 73)]
trend = Chart(
    LineMark(
        runs,
        x=value("Run", lambda run: run.number),
        y=value("Duration", lambda run: run.duration_ms),
    ),
    x_axis=Axis(title="Run"),
    y_axis=Axis(title="Milliseconds"),
).frame(width=pt(420), height=pt(200))
```

Use `Sparkline` for a compact trend inside a table cell, metric, or
other view. It uses equally spaced observations and fills the width
offered by its parent. When the width is unspecified, it uses its
themed ideal width. Use `.frame(width=...)` to reserve a specific
width, or set the height through `.style(...)`.

```python
from deckkit.units import pt
from deckkit.views.semantic import Sparkline

recent = Sparkline(
    [0, -0.06, None, -0.14, -0.19],
    domain=(-0.25, 0.05),
    reference=0,
).style(height=pt(20))
```

Set the same y `domain` on sparklines that readers should compare. When
you omit it, the range includes the available observations and the
optional `reference` line. Set `Sparkline.style_token` for theme-wide
stroke and sizing defaults. The [timings table](../examples/tables.py)
uses a shared domain to compare relative changes across rows.

## Compare against a target or show an interval

`BulletGraph` draws a zero-based bar for an actual value and a tick for its
target. Both values must lie within the supplied domain. Optional
`BulletBand` values fill consecutive portions of that domain up to each
band's upper bound. The view uses the same colors for values above and
below the target, so the caller can use it for either a minimum or a limit.

`EstimateInterval` draws a point estimate, a line between the bounds, and
end caps. State what the bounds represent in the surrounding text or the
table header. Use the same domain for rows that readers should compare.
Without an explicit domain, the view fits the scale to the estimate and
its bounds. Both views take the offered width and use a compact themed
height. Set defaults through each view's `style_token`.

```python
from deckkit.themes import Color
from deckkit.views.semantic import BulletBand, BulletGraph, EstimateInterval

attainment = BulletGraph(
    78,
    target=85,
    domain=(0, 100),
    bands=(BulletBand(70, Color("#C7D8D1")), BulletBand(85, Color("#DEE9E4"))),
)
latency = EstimateInterval(24, lower=18, upper=31, domain=(0, 120))
```

Return either view from a table column's `cell` factory. The
[compact table examples](../examples/compact_tables.py) keep the exact values
beside the graphics and share a scale across the rows. To plot several
estimates together with chart axes, use `IntervalMark` with accessors for
the category, estimate, lower bound, and upper bound. Use
`orientation="vertical"` to put the numeric scale on the y axis.
If any of the three measurements is `None`, the category retains its slot
and the interval is omitted. Use `visible` to hide a complete observation
while keeping it in the scale domain.

## Draw at the allocated size

A `Canvas` calls its renderer with a drawing context and the resolved size.
Return a `CanvasScene` of elements such as `Rect`, `Ellipse`, `Line`, and
`Path` from `deckkit.canvas`. Work in physical lengths from the canvas's top
left. DeckKit translates your geometry into slide coordinates, so calculate
any size-dependent proportions in the renderer.

Use `Canvas(renderer, ideal_size=CanvasSize(width, height))` to give a
canvas a size for unconstrained measurements. The default is zero on
each unconstrained dimension.

A renderer can call `size.require(width=pt(120), height=pt(60), reason="Panel too small")`
to reject an insufficient offer. DeckKit records the failed dimensions in
a measurement trace and lets fitting try another candidate. Use an ordinary
exception for invalid inputs that changing the available size cannot fix.

Use `CanvasScene(..., clip=bounds)` to clip the scene. Pass
`CanvasItem(element, clip=bounds)` from `deckkit.canvas` for a local clip
that intersects the scene clip. Keys on lines and unfilled open polylines follow
the visible run. Filled paths export the bounds of the visible fill,
including any implicit closing edge. When the clip splits a path into several runs, the key
exports their combined bounds. A fully clipped path has no available
anchor. Explicit guide anchors remain independent of painted elements.

The [component gallery's `CanvasSlide`](../examples/api_sketch.py)
reserves four positions across the canvas and draws the first two
measurements. On one click, two more runs appear. Each point has a key,
so the slide can attach a `Label` to the highest visible point with
`Anchor.descendant`. The first two points stay in place as the peak
changes.

![The peak label moves from 68% of capacity on run 2 to 91% on run 3 when the last two runs appear.](assets/gallery-canvas.gif)

The same anchor works with other shapes. In this example, the label
follows the top edge of a bar when the canvas changes size.

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import CanvasScene, Rect
from deckkit.drawables import Bounds
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor
from deckkit.units import pt
from deckkit.views import Canvas


def draw_bar(context, size):
    return CanvasScene(
        Rect(
            Bounds(size.width / 4, size.height / 4, size.width / 2, size.height / 2),
            fill=AccentColor,
            key="bar",
        )
    )


diagram = Annotated(
    Canvas(draw_bar).key("plot").frame(width=pt(320), height=pt(180)),
    Label(
        Anchor.descendant("plot", "bar", RelativePoint.top, offset_y=pt(-6)),
        "Peak",
        alignment=RelativePoint.bottom,
    ),
)
```

Use `Anchor("view-key", RelativePoint.bottom)` to target a view directly.
A `Connector` takes two anchors, such as the right edge of one box and the
left edge of the next. For a horizontal sequence, `Pipeline` connects
adjacent `PipelineStage` views automatically and accepts extra annotations
through its `annotations` argument. The
[component gallery's `PipelineSlide`](../examples/api_sketch.py) highlights
one stage at a time. Each click updates the expression and explanation
below the pipeline while the stages and arrows stay in place.
