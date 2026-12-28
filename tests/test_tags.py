import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.inspection import LayoutSelector, for_each, stable_bounds
from deckkit.views import HStack, Slide, Text


def test_tags_are_additive_local_and_selectable_in_scopes():
    item = Text("value").tag("term", "identifier").key("name").tag("term")
    group = HStack(item, Text("right").tag("identifier").hidden()).tag("group")
    layout = Deck([Slide(group)]).inspect().slide(1).state().layout
    root = layout.find(tag="group")
    assert root.tags == {"group"}
    assert root.find(tag="identifier", hidden=False).tags == {"term", "identifier"}
    assert len(root.find_all(tag="identifier")) == 2
    assert layout.find(tag="term", key="name") is root.find(tag="term")
    assert not root.find_all(tag="group", view_type=Text)
    assert not layout.find_all(tag="missing")
    with pytest.raises(LookupError, match="found 2"):
        root.find(tag="identifier")


@pytest.mark.parametrize("bad", [" ", "", 2, None])
def test_invalid_tags(bad):
    with pytest.raises(ValueError, match="tag"):
        Text("t").tag(bad)
    if bad is not None:
        with pytest.raises(ValueError, match="tag"):
            LayoutSelector(tag=bad)


def test_changing_only_tags_has_no_visual_or_animation_effect():
    class Retag(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            label = "old" if context.state["step"] == 0 else "new"
            return Text("text").key("label").tag("common", label)

    report = Deck([Retag()]).inspect()
    slide = report.slide(1)
    a, b = slide.states
    assert a.layout.find(tag="old").identity == b.layout.find(tag="new").identity
    assert not slide.check(for_each(LayoutSelector(tag="common"), stable_bounds()))
    comparison = slide.compare(0, 1)
    assert not comparison.find(tag="new").kinds
    assert not comparison.find_all(tag="old")
    assert not report.compiled.slides[0].animation.builds[0].effects


def test_annotations_keep_content_tags_and_survive_graph_projection():
    from deckkit.annotations import Connector, Label
    from deckkit.graphs import (
        Edge,
        Graph,
        GraphElements,
        GraphEvolution,
        LayeredLayout,
        Port,
    )

    graph = Graph(
        {"a": "A", "b": "B"},
        [Edge("a", "b").tag("operand", "link")],
        layout=LayeredLayout(),
        annotations=[
            Label(Port("a"), Text("5").tag("number")).tag("cost"),
            Connector("a", "b").tag("link"),
        ],
    ).tag("formula")
    link = graph.edges[0].key
    opening = GraphEvolution.revealing(
        graph, {0: GraphElements(), 1: GraphElements(edges=[link])}
    ).at(0)
    layout = Deck([Slide(opening)]).inspect().slide(1).state().layout
    edge = layout.graph(LayoutSelector(tag="formula")).edge(link)
    assert layout.find(tag="operand", hidden=True) is edge.placement
    assert len(layout.find_all(tag="link")) == 2
    assert layout.find(tag="cost").tags == {"number", "cost"}
    assert graph.edges[0].tags == {"operand", "link"}


def test_string_enum_tags_use_their_underlying_text():
    from enum import Enum

    class Tag(str, Enum):
        TERM = "term"

    layout = Deck([Slide(Text("x").tag(Tag.TERM))]).inspect().slide(1).state().layout
    term = layout.find(tag="term")
    assert layout.find(tag=Tag.TERM) is term
    assert all(type(name) is str for name in term.tags)
