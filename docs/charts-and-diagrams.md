# Charts and diagrams

Use a chart when your data should determine mark positions and axis labels.
Use a canvas when you want to draw your own geometry at the size assigned by
layout. Both fit into a slide as views, so you can arrange them in stacks and
attach annotations to their measured geometry.

## Map data to marks

A `Chart` combines one or more marks with shared scales. Use `value()` to
name a data channel and supply an accessor for each row. This example
maps compiler passes to horizontal positions and their durations to bar
heights.

```python
from deckkit.charts import Axis, BarMark, Chart, value
from deckkit.units import pt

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
        label=lambda row: f"{row[1]} ms",
        key=lambda row: row[0],
    ),
    x_axis=Axis(title="Compiler pass"),
    y_axis=Axis(title="Milliseconds"),
).frame(width=pt(640), height=pt(300))
```

Bars use a band scale for categories and a linear scale for values. Use
`PointMark` for a scatter chart. Map its `color` channel to a category to
distinguish series and get a legend. The [component gallery](../examples/api_sketch.py)
includes a complete scatter plot in `ScatterChartSlide`.

The chart infers domains from its marks. Specify `LinearScaleSpec(domain=...)`
to compare several charts on the same range, or `BandScaleSpec(domain=...)`
to enforce a category order. Pass `None` as `x_axis`, `y_axis`, or `legend` to
hide that decoration. The frame includes axes and the legend, so leave enough
room for their labels. For a chart that changes across build states, give
the marks stable per-row keys, and give separate mark sets distinct series
names when they share a chart. DeckKit exports marks as drawing elements
and labels, so in PowerPoint you can edit the individual shapes and text.

## Draw at the allocated size

A `Canvas` calls its renderer with a drawing context and the resolved size.
Return a `CanvasScene` of elements such as `Rect`, `Ellipse`, `Line`, and
`Path` from `deckkit.canvas`. Work in physical lengths from the canvas's top
left. DeckKit translates your geometry into slide coordinates, so calculate
any size-dependent proportions in the renderer. The
[component gallery's `CanvasSlide`](../examples/api_sketch.py) draws a
size-dependent chart and attaches a label to its highest bar.

A keyed element on a keyed canvas can expose its bounds to an annotation.
Here the label follows the top edge of the bar when the canvas changes size.

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import CanvasScene, Rect
from deckkit.drawables import Bounds
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor
from deckkit.units import pt
from deckkit.views import Canvas, Text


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
        Text("Peak"),
        alignment=RelativePoint.bottom,
    ),
)
```

Use `Anchor("view-key", RelativePoint.bottom)` to target a view directly.
A `Connector` takes two anchors, such as the right edge of one box and the
left edge of the next. For a horizontal sequence, `Pipeline` connects
adjacent `PipelineStage` views automatically and accepts extra annotations
through its `annotations` argument. The
[component gallery's `PipelineSlide`](../examples/api_sketch.py) adds a
label and connector to one stage.
