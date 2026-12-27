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
