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
