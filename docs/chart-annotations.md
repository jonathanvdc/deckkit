# Annotate a chart

## Draw a schematic axis

A schematic can show the shape of a trend without implying measured values.
This example uses years on the horizontal axis and leaves the vertical axis
unnumbered.

```python
from deckkit.canvas import Stroke
from deckkit.charts import Axis, Chart, LineMark, value
from deckkit.units import pt

trend = LineMark(
    [(2018, 0.1), (2020, 0.5), (2022, 0.7), (2024, 0.8)],
    x=value("Year", lambda row: row[0]),
    y=value("Trend", lambda row: row[1]),
    stroke=Stroke(width=pt(3)),
    point_radius=pt(0),
)
years = Axis(ticks=(2018, 2020, 2024), tick_mark=None, grid=False)
schematic = Axis(ticks=(), line=Stroke(width=pt(2)))
chart = Chart(trend, x_axis=years, y_axis=schematic)
```

| Goal | Axis setting |
| --- | --- |
| Retain the baseline and optional title alone | `Axis(ticks=())` |
| Omit the baseline | `Axis(line=None)` |
| Omit the short strokes next to the labels | `Axis(tick_mark=None)` |
| Keep all tick positions and skip text formatting and measurement | `Axis(label_policy="none")` |
| Show only grid lines | `Axis(line=None, tick_mark=None, label_policy="none")` |
| Omit the whole axis | `Chart(trend, y_axis=None)` |

Both `line` and `tick_mark` accept a `Stroke`. Use the default shape export
for these controls. See [editable PowerPoint charts](builds-and-export.md#export-charts-with-editable-data)
for the subset supported by native charts.

## Attach views to data

Give the chart a key and name each attachment in `anchors`. Reuse the
ordinary [labels and connectors](connectors.md) for callouts. The chart
resolves each `PlotPoint` after fitting its axes, legend and mark margins.

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.charts import PlotFraction, PlotPoint
from deckkit.geometry import RelativePoint
from deckkit.views import Text

plot = Chart(
    trend,
    x_axis=years,
    y_axis=schematic,
    anchors={
        "bend": PlotPoint(2020, 0.5),
        "caption": PlotPoint(2022, PlotFraction(0.2)),
    },
).key("history")
annotated = Annotated(
    plot,
    Label(
        Anchor.descendant("history", "bend", offset_y=pt(-12)),
        Text("2020"),
        alignment=RelativePoint.bottom,
    ),
    Label(Anchor.descendant("history", "caption"), Text("Slower growth")),
)
```

- Numbers follow the scale, including logarithmic scales. Categories select
  the center of a whole band, even when it contains several bars. In
  [native PowerPoint charts](builds-and-export.md#export-charts-with-editable-data)
  Office uses half the gap width at each end. Set `padding_outer` to half of
  `padding_inner` to align the category centers, or export as shapes.
- `PlotFraction(0)` selects the left or bottom of the data area. `PlotFraction(1)`
  selects the right or top. Fractions measure physical distance on that scale.
- Attachments leave domains unchanged. Labels and connector endpoints inherit
  visibility by default. A point outside either domain hides them. Forcing a
  label to `visible=True` or routing a visible wire through an unavailable
  waypoint raises an error.
- A point inside the domain still exists when a mark there is hidden.
  To reveal a label while respecting clipping, use
  `Label(..., visible=None if revealed else False)`.
- For custom geometry, supply a function from `ChartContext` to `Bounds`,
  `PathGeometry`, `LocalAnchor` or `None`. Bare shapes are guides and do not
  obstruct automatic labels. Return a `LocalAnchor` from `deckkit.layout`
  to control visibility or reserve an obstacle for external `Annotated`
  labels. The default `obstacle=True` affects external labels only. Use
  `MarkLayout.obstacles` for automatic data labels. For a hidden guide, use `LocalAnchor(ctx.data_bounds, visible=False, obstacle=False)`.
  A callback such as `lambda ctx: ctx.data_bounds`
  exports the data area itself. Paths support `PathAnchor` sampling. Cutting a
  gap for an `InlinePath` label requires an actual painted line.

## Shade a band or rectangle

A `PlotRegion` describes the area between two data values. Leave an axis out
to span its entire range. A `RegionMark` shades the visible portion behind
the grid and data. Its key exports the same clipped bounds for a caption.

```python
from deckkit.charts import PlotRegion, RegionMark, RuleMark
from deckkit.themes import Color

earlier = PlotRegion(x=(2018, 2020))
compare = Chart(
    trend,
    RegionMark(earlier, fill=Color("#2359A0"), fill_opacity=0.1, key="first"),
    RuleMark(x=2020),
    x_axis=years,
    y_axis=schematic,
).key("history")
comparison = Annotated(
    compare,
    Label(
        Anchor.descendant("history", "first", RelativePoint.top, offset_y=pt(15)),
        Text("First phase"),
    ),
)
```

- Specify both `x` and `y` to shade a rectangle. Categories include the whole
  band at each end. Use `x=("A", "A")` to shade a single category.
- Like a `RuleMark`, a region contributes its data coordinates to scale
  inference. Use `include_in_domain=False` to keep the existing domain.
  `PlotFraction` positions never extend the domain.
- Supply a region directly in `Chart(anchors=...)` to export its bounds
  without painting it. A fully clipped or empty region is unavailable.
- Shading allows labels over it. In a custom mark, use `MarkLayout.background`
  for this layer. In a canvas, `CanvasItem(element, obstacle=False)` keeps
  a named element available without blocking nearby automatic labels.

## Control canvas attachments

Pass `CanvasItem(element, visible=False)` to keep a keyed element’s shape
available for layout without painting it. A label or connector attached to
that element inherits its visibility. The independent `obstacle=False`
setting allows other automatic labels to cross it.

In `CanvasScene(anchors=...)`, wrap a guide in `LocalAnchor` from
`deckkit.layout` to set its `obstacle` and `visible` flags. Chart guides are
nonblocking by default. For custom scenes, implement `attachments(context)`
and return a mapping of names to `LocalAnchor` values. This replaces
`measured_anchors(context)`. Use `scene.attachments(context)[name].geometry`
for the measured shape.

## Follow an observation or a line

Use `SeriesKeys` to attach to a mark itself. The caption in this example
follows the slope even if the aspect ratio changes. Hiding the whole series
also hides its caption.

```python
from deckkit.annotations import BesidePath, PathAnchor
from deckkit.charts import SeriesKeys

cpu = SeriesKeys("CPU")
performance = LineMark(
    [(2018, 0.1), (2020, 0.5), (2024, 0.8)],
    x=value("Year", lambda row: row[0]),
    y=value("Trend", lambda row: row[1]),
    series=cpu.name,
    key=lambda row: row[0],
)
explained = Annotated(
    Chart(performance, x_axis=years, y_axis=schematic).key("chart"),
    Label(
        PathAnchor.descendant("chart", cpu.run(2018), segment=1),
        Text("Slower growth"),
        placement=BesidePath("below", gap=pt(12)),
    ),
)
```

The table lists the names to pass to `Anchor.descendant` or, for continuous
paths, `PathAnchor.descendant`. Supply a `key` function for the row IDs.
Use a stable, explicit `series` name to avoid depending on the axis label.

| Attachment | Name |
| --- | --- |
| Observation on a bar or point mark | `cpu.datum(2018)` |
| Data label or optional point leader | `cpu.datum(2018, part="label")` or `part="leader"` |
| Missing-value marker on a bar | `cpu.datum(2018, part="missing")` |
| Interval, its estimate or caps | `cpu.datum(2018, part="interval")` or `part="estimate"`, `"lower"`, `"upper"` |
| Observation on a line | `cpu.vertex(2018)` |
| Connected run starting in 2018 | `cpu.run(2018)` |
| Direct line label | `cpu.end(part="label")` |
| Endpoint marker for that label | `cpu.end()` |

A line with `series` and no `key` uses the first observation’s index within
its group for each run. `cpu.run()` selects the run starting at index zero.
Use `Anchor.descendant("chart", cpu.vertex(2018))` to follow an
observation across style changes, including shared bends. A vertex
appears as soon as a connected stroke or its own dot is visible.
Missing and clipped observations suppress the callout. Coincident
observations keep their own keys.

A lone observation paints a dot when its radius is positive. Its `run`
attachment is unavailable, so a path callout disappears automatically.
Use `cpu.end()` for the marker carrying the direct label. A zero
`point_radius` suppresses the marker. The label on a connected run still
has its own attachment. A collapsed path or one clipped into disconnected
pieces suppresses a `run` callout, since there is no continuous arc to
sample. An interval with zero `cap_length` omits both caps.

Only automatic placement of point and line-end labels can add leaders
when a label moves. Use `part="leader"` to follow one. Missing leaders,
omitted labels and clipped observations suppress dependent callouts. Hidden
marks and labels retain measured geometry and pass visibility on to the
callout. The `key` callback runs once per observation, including filtered rows.

For grouped marks, select a group with `SeriesKeys("CPU", group="Old")`.
This is the `group` channel, or the `color` channel when grouping by color.
Use stable, distinct `repr` values for custom groups across the chart. A grouped
mark rejects ambiguous names during preparation.

Connect two `PlotPoint` anchors or opposite corners of a `PlotRegion`
with a [comparison bracket](connectors.md#compare-positions-with-a-bracket).
For example, select the left and right ends of the same band with
`RelativePoint.top_left` and `RelativePoint.top_right`.

## Change style at a data point

Set `LineMark(segment=...)` to choose how each neighboring pair connects.
For example, draw recorded values as a solid line, then switch to a dashed
projection at the last measurement. The two paths share the measurement.

```python
from deckkit.annotations import PathAnchor
from deckkit.charts import LineSegment, SeriesKeys

projection = Stroke(width=pt(3), dash=(pt(6), pt(3)))
names = SeriesKeys("Demand")
demand = LineMark(
    [(2022, 28), (2023, 35), (2024, 48), (2025, 55), (2026, 59)],
    x=value("Year", lambda row: row[0]),
    y=value("Demand", lambda row: row[1]),
    series=names.name,
    key=lambda row: row[0],
    stroke=Stroke(width=pt(3)),
    segment=lambda a, b: LineSegment(projection) if a[0] >= 2024 else LineSegment(),
)
forecast = Annotated(
    Chart(demand).key("demand"),
    Label(PathAnchor.descendant("demand", names.run(2024)), "Projection"),
)
```

The callback receives adjacent rows in input order within a group,
including rows awaiting a reveal. Missing observations and filtered categories
break the run before the callback. Returning `None` cuts a connection. Isolated observations use the
series stroke color and `point_radius`. Set the radius to zero to omit them.

Adjacent connections with the same stroke and visibility stay on one path.
Set `LineSegment(starts_run=True)` on the first connection of a new path
to give it a separate attachment even when both paths look the same. For a
staged reveal, keep `starts_run` stable and change `visible`. Hidden
connections reserve their stroke width and geometry. Opacity only changes
the paint. Use `visible=False` to hide labels and callouts as well. A group color channel
overrides the stroke color. A direct label follows the last visible endpoint.
Use shape export for segmented lines.
