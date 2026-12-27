"""Let measured labels reserve space before planning automatic paths."""

import pytest

from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    Connector,
    Label,
    PathAnchor,
)
from deckkit.geometry import Point, RelativePoint
from deckkit.graphs import Automatic, Edge, ExplicitLayout, Graph
from deckkit.inspection import no_overlap
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def box(size=20):
    return Rectangle().frame(width=pt(size), height=pt(size))


def diagram(avoid, visible=True, *, automatic=False):
    tag = Label(
        Anchor("a", offset_x=pt(80)) if not automatic else Anchor("a"),
        box(26),
        key="tag",
        visible=visible,
        placement=Beside("right", gap=pt(57)) if automatic else None,
    )
    return Graph(
        {"a": box(), "b": box()},
        [Edge("a", "b", key="edge", gap=pt(2), route=Automatic(avoid_labels=avoid))],
        layout=ExplicitLayout({"a": Point(pt(0), pt(0)), "b": Point(pt(160), pt(0))}),
        annotations=[Label(PathAnchor("edge"), box(5), key="on-path"), tag],
    )


@pytest.mark.parametrize("automatic", [False, True])
def test_graph_can_route_around_independent_labels_before_placing_its_own(
    compiler, automatic
):
    def draw(avoid, visible=True):
        return compiler.compile_view(
            diagram(avoid, visible, automatic=automatic), inspect=True
        ).inspect()

    straight = draw(False)
    scene = draw(True)
    link = scene.layout.find(key="edge")
    assert len(straight.layout.find(key="edge").path.points) == 2
    assert len(link.path.points) > 2
    assert not scene.check(no_overlap("edge", "tag"))
    assert scene.layout.find(key="on-path").bounds.center == link.path.sample(0.5).point
    hidden = draw(True, False)
    assert hidden.layout.find(key="edge").path == link.path


def test_ordinary_connector_can_take_a_label_detour_and_ignore_internal_captions(
    compiler,
):
    view = Annotated(
        HStack(box().key("a"), box().key("b"), spacing=pt(120)),
        Connector("a", "b", key="link", route=Automatic(avoid_labels=True)),
        Label(Anchor("a"), box(8)),
        Label(Anchor("b", RelativePoint.left, offset_x=pt(-50)), box(10), key="label"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "label"))
    assert len(scene.layout.find(key="link").path.points) > 2
    with pytest.raises(TypeError, match="avoid_labels"):
        Automatic(avoid_labels=1)
