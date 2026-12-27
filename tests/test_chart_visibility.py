import pytest

from deckkit.annotations import Anchor, Annotated, Label, PathAnchor
from deckkit.charts import BarMark, Chart, LineMark, PointMark, value
from deckkit.drawables import DrawableText
from deckkit.units import pt


def _texts(compiler, mark, anchor, **kwargs):
    view = (
        Chart(mark, x_axis=None, y_axis=None, **kwargs)
        .frame(width=pt(500), height=pt(300))
        .key("chart")
    )
    result = compiler.compile_view(
        Annotated(
            view, Label(anchor, "Follows"), Label(anchor, "Override", visible=True)
        )
    )
    return {
        n.text: n.bounds for n in result.drawable.walk() if isinstance(n, DrawableText)
    }


@pytest.mark.parametrize("kind", [PointMark, BarMark, LineMark])
def test_labels_inherit_whole_mark_visibility(compiler, kind):
    def plot(show):
        mark = kind(
            [1, 2],
            x=value("x", str),
            y=value("y", float),
            series="Cost",
            key=str,
            visible=lambda _: show,
        )
        if kind is LineMark:
            anchor = PathAnchor.descendant("chart", "series:Cost/run:1")
        else:
            anchor = Anchor.descendant("chart", "series:Cost/datum:1")
        return _texts(compiler, mark, anchor)

    hidden = plot(False)
    shown = plot(True)
    assert hidden.keys() == {"Override"}
    assert hidden["Override"] == shown["Override"]
    assert shown["Follows"].center == shown["Override"].center


@pytest.mark.parametrize("kind", ["box", "line"])
def test_fully_clipped_custom_mark_does_not_obstruct_data_labels(compiler, kind):
    from deckkit.canvas import CanvasItem, Line, Rect, Stroke
    from deckkit.charts import MarkLayout, MarkPlan, PreparedChartContent
    from deckkit.geometry import Bounds, Point

    class Panel(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, ctx):
            return MarkPlan(self.layout)

        def layout(self, ctx):
            area = ctx.plot_bounds
            panel = (
                Rect(area, key="panel")
                if kind == "box"
                else Line(
                    Point(area.x, area.center.y),
                    Point(area.x + area.width, area.center.y),
                    stroke=Stroke(width=pt(150)),
                    key="panel",
                )
            )
            return MarkLayout(
                [CanvasItem(panel, clip=Bounds(pt(0), pt(0), pt(1), pt(1)))]
            )

    point = PointMark(
        [1], x=value("x", float), y=value("y", float), label=lambda _: "Point"
    )
    chart = Chart(
        Panel(), point, x_axis=None, y_axis=None, label_policy="automatic"
    ).frame(width=pt(400), height=pt(220))
    text = [
        n.text
        for n in compiler.compile_view(chart).drawable.walk()
        if isinstance(n, DrawableText)
    ]
    assert text == ["Point"]
