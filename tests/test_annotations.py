from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET

import pytest

from deckkit.annotations import (
    Anchor,
    Annotated,
    Connector,
    Label,
)
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import DrawableConnector, DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor, Color
from deckkit.units import pt
from deckkit.views import CompositeView, Context, HStack, Rectangle, Text, View, VStack


def test_annotation_content_accepts_plain_text():
    assert Annotated("Start").children == (Text("Start"),)
    assert Label(Anchor("point"), "Peak").view == Text("Peak")


def test_connector_resolves_nested_keyed_bounds(compiler):
    result = compiler.compile_view(
        Annotated(
            HStack(
                Rectangle().frame(width=pt(40), height=pt(30)).key("from"),
                Rectangle().frame(width=pt(50), height=pt(30)).key("to"),
                spacing=pt(20),
            ),
            Connector(
                Anchor("from", RelativePoint.right),
                Anchor("to", RelativePoint.left),
            ),
        )
    )
    connector = next(
        node for node in result.drawable.walk() if isinstance(node, DrawableConnector)
    )

    assert connector.start.x == pt(40)
    assert connector.end.x == pt(60)
    assert connector.start.y == connector.end.y == pt(15)


def test_label_aligns_any_view_to_an_anchor(compiler):
    result = compiler.compile_view(
        Annotated(
            Rectangle().frame(width=pt(200), height=pt(100)).key("target"),
            Label(
                Anchor("target", RelativePoint(0.25, 0.75)),
                Text("Here"),
                alignment=RelativePoint.center,
            ),
        )
    )
    label = next(
        node
        for node in result.drawable.walk()
        if isinstance(node, DrawableText) and node.text == "Here"
    )

    assert label.bounds.x + label.bounds.width / 2 == pt(50)
    assert label.bounds.y + label.bounds.height / 2 == pt(75)


def test_annotations_expand_layout_bounds(compiler):
    result = compiler.compile_view(
        Annotated(
            Rectangle().frame(width=pt(100), height=pt(40)).key("target"),
            Label(
                Anchor(
                    "target",
                    RelativePoint.bottom,
                    offset_y=pt(10),
                ),
                Text("Below"),
                alignment=RelativePoint.top,
            ),
            Label(
                Anchor(
                    "target",
                    RelativePoint.left,
                    offset_x=pt(-10),
                ),
                Text("Left"),
                alignment=RelativePoint.right,
            ),
        )
    )
    annotated = result.drawable.children[0]
    target = next(
        node for node in annotated.walk() if isinstance(node, DrawableRectangle)
    )
    labels = {
        node.text: node for node in annotated.walk() if isinstance(node, DrawableText)
    }

    assert annotated.bounds.width > pt(100)
    assert annotated.bounds.height > pt(50)
    assert target.bounds.x > annotated.bounds.x
    assert labels["Left"].bounds.x == annotated.bounds.x
    assert labels["Below"].bounds.y == target.bounds.y + pt(50)


def test_connector_can_anchor_to_a_later_label(compiler):
    result = compiler.compile_view(
        Annotated(
            Rectangle().frame(width=pt(200), height=pt(100)).key("target"),
            Connector(
                Anchor("label", RelativePoint.right),
                Anchor("target", RelativePoint.right),
            ),
            Label(
                Anchor("target", RelativePoint.center),
                Text("Here").key("label"),
                alignment=RelativePoint.center,
            ),
        )
    )
    label = next(
        node
        for node in result.drawable.walk()
        if isinstance(node, DrawableText) and node.text == "Here"
    )
    connector = next(
        node for node in result.drawable.walk() if isinstance(node, DrawableConnector)
    )

    assert connector.start.x == label.bounds.x + label.bounds.width
    assert connector.start.y == label.bounds.y + label.bounds.height / 2
    assert connector.end.x == pt(200)
    assert connector.end.y == pt(50)


def test_annotation_dependency_cycle_is_diagnosed(compiler):
    with pytest.raises(ValueError, match="Annotation dependencies.*cycle"):
        compiler.compile_view(
            Annotated(
                Rectangle().frame(width=pt(200), height=pt(100)),
                Label(Anchor("second"), Text("First").key("first")),
                Label(Anchor("first"), Text("Second").key("second")),
            )
        )


def test_reusable_annotated_components_have_scoped_keys(compiler):
    @dataclass(frozen=True)
    class Pipeline(CompositeView):
        def body(self, context: Context) -> View:
            return Annotated(
                HStack(
                    Rectangle().frame(width=pt(20), height=pt(20)).key("from"),
                    Rectangle().frame(width=pt(20), height=pt(20)).key("to"),
                ),
                Connector(Anchor("from"), Anchor("to")),
            )

    result = compiler.compile_view(VStack(Pipeline(), Pipeline()))

    assert (
        len(
            [
                node
                for node in result.drawable.walk()
                if isinstance(node, DrawableConnector)
            ]
        )
        == 2
    )


def test_unknown_anchor_key_is_diagnosed(compiler):
    with pytest.raises(ValueError, match="Unknown key 'missing'"):
        compiler.compile_view(
            Annotated(Rectangle(), Connector(Anchor("missing"), Anchor("missing")))
        )


@pytest.mark.parametrize("custom_stroke", [False, True])
def test_connector_renders_in_both_backends(compiler, tmp_path, custom_stroke):
    from pptx import Presentation

    stroke = (
        Stroke(
            style=AccentColor,
            width=pt(3),
            dash=(pt(6), pt(3)),
            opacity=0.5,
            line_cap="round",
        )
        if custom_stroke
        else AccentColor
    )
    compiled = compiler.compile_view(
        Annotated(
            HStack(
                Rectangle().frame(width=pt(20), height=pt(20)).key("a"),
                Rectangle().frame(width=pt(20), height=pt(20)).key("b"),
            ),
            Connector(Anchor("a"), Anchor("b"), stroke=stroke),
        ).with_token(AccentColor, AccentColor.set(Color("#123456")))
    )
    drawable = compiled.drawable

    markup = ET.fromstring(svg.render(drawable))
    namespace = {"svg": "http://www.w3.org/2000/svg"}
    line = markup.find(".//svg:line", namespace)
    arrow = markup.find(".//svg:marker/svg:path", namespace)
    assert line is not None and arrow is not None
    assert line.get("marker-end")
    assert float(line.get("stroke-width")) == (3 if custom_stroke else 2)

    target = tmp_path / "connector.pptx"
    from deckkit import CompiledDeck

    pptx.render(CompiledDeck.from_views(compiled), target)
    connector = Presentation(target).slides[0].shapes[-1]
    assert "tailEnd" in connector.element.xml
    assert connector.line.width.pt == (3 if custom_stroke else 2)
    if custom_stroke:
        assert line.get("stroke") == arrow.get("fill") == "#123456"
        assert line.get("stroke-opacity") == arrow.get("fill-opacity") == "0.5"
        assert line.get("stroke-dasharray") == "6.0 3.0"
        assert line.get("stroke-linecap") == "round"
        assert str(connector.line.color.rgb) == "123456"
        assert connector.element.xpath(".//a:ln/@cap") == ["rnd"]
        assert connector.element.xpath(".//a:ln//a:alpha/@val") == ["50000"]
        assert connector.element.xpath(".//a:ln/a:custDash/a:ds/@d") == ["200000"]


def test_labels_follow_hidden_ancestors_and_forward_references(compiler):
    def diagram(show):
        return Annotated(
            HStack(Text("Node").key("target")).hidden(when=not show),
            Label(Anchor("first"), "Second"),
            Label(Anchor("target"), "First", key="first"),
            Label(Anchor("first"), "Override", visible=True),
            Label(Anchor("target"), "Never", visible=False),
            Label(Anchor("target"), Text("Hidden content").hidden(), visible=True),
        )

    before, after = [compiler.compile_view(diagram(show)) for show in (False, True)]

    def texts(scene):
        return {
            d.text: d.bounds
            for d in scene.drawable.walk()
            if isinstance(d, DrawableText)
        }

    assert set(texts(before)) == {"Override"}
    assert set(texts(after)) == {"Node", "First", "Second", "Override"}
    assert texts(before)["Override"] == texts(after)["Override"]
    assert before.drawable.children[0].bounds == after.drawable.children[0].bounds


def test_hidden_text_range_visibility_is_forwarded_through_wrappers(compiler):
    def render(show):
        source = Text("call(x)").anchor("arg", "x").hidden(when=not show)
        anchor = Anchor.descendant("source", "arg")
        scene = compiler.compile_view(
            Annotated(
                source.padding(pt(10)).frame(width=pt(160)).key("source"),
                Label(anchor, "Argument"),
                Label(anchor, "Always", visible=True),
            )
        )
        return {
            d.text: d.bounds
            for d in scene.drawable.walk()
            if isinstance(d, DrawableText)
        }

    before, after = render(False), render(True)
    assert set(before) == {"Always"}
    assert "Argument" in after
    assert before["Always"] == after["Always"]


def test_annotation_retains_main_content_size_derivation(compiler):
    main = Rectangle().frame(width=pt(80), height=pt(20)).key("box")
    node = compiler.compile_view(Annotated(main), trace=True).layout.root
    assert node.sizing.width.extent == pt(80)
    assert node.sizing.width.request.identity == node.find(key="box").identity
    assert node.sizing.height.extent == pt(20)


@pytest.mark.parametrize("order", ["direct", "forward", "nested"])
def test_unavailable_annotation_suppresses_keyed_descendants(compiler, order):
    from deckkit.graphs import NodeGroup, Port
    from deckkit.views import HStack

    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    caption = Label(Port("g", "gone"), HStack(Text("cue").key("mark")), key="caption")
    follower = Label(Anchor("mark"), Text("note"), key="follower")
    if order == "nested":
        view = Annotated(Annotated(group, caption), follower)
    else:
        labels = (follower, caption) if order == "forward" else (caption, follower)
        view = Annotated(group, *labels)
    scene = compiler.compile_view(view, inspect=True)
    for key in ("caption", "follower"):
        item = scene.layout.find(key=key)
        assert item.hidden and not item.anchors_available


def test_missing_named_anchor_is_not_a_dependency_cycle(compiler):
    view = Annotated(
        Text("text").key("owner"), Label(Anchor.descendant("owner", "missing"), "note")
    )
    with pytest.raises(ValueError, match="Unknown attachment 'missing'.*owner"):
        compiler.compile_view(view)


def test_custom_annotation_receives_target_geometry_mapping(compiler):
    from deckkit.annotations import Annotation
    from deckkit.layout import ProposedSize
    from deckkit.layout.policies.annotations import ResolvedAnnotation

    class Custom(Annotation):
        @property
        def view(self):
            return Text("Label").key("placed")

        def resolve(self, lookup):
            target = lookup("content")

            class Plan(ResolvedAnnotation):
                dependencies = (target,)

                def place(self, child, context):
                    box = context.bounds[target].bounds
                    assert context.container == box
                    with pytest.raises(TypeError):
                        context.bounds[target] = None
                    return child.measure(ProposedSize()).place(box.x + box.width, box.y)

            return Plan()

    scene = compiler.compile_view(
        Annotated(Text("Input").key("content"), Custom().tag("badge")), inspect=True
    )
    content = scene.layout.find(key="content").bounds
    assert (
        scene.layout.find(key="placed", tag="badge").bounds.x
        == content.x + content.width
    )


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("inherit", [False, True])
def test_custom_visibility_input_can_be_independent_of_geometry(
    compiler, forward, inherit
):
    from deckkit.annotations import Annotation
    from deckkit.layout import ProposedSize
    from deckkit.layout.policies.annotations import ResolvedAnnotation

    class Custom(Annotation):
        @property
        def view(self):
            return Text("Label").key("placed")

        def resolve(self, lookup):
            class Plan(ResolvedAnnotation):
                dependencies = (lookup("content"),)
                visibility_dependencies = (lookup("gate"),)
                inherit_visibility = inherit

                def place(self, child, context):
                    return child.measure(ProposedSize()).place()

            return Plan()

    gate = Label(Anchor("content"), "hidden", key="gate", visible=False)
    annotations = (Custom(), gate) if forward else (gate, Custom())
    view = Annotated(Text("Input").key("content"), *annotations)
    placed = compiler.compile_view(view, inspect=True).layout.find(key="placed")
    assert placed.anchors_available and placed.hidden is inherit
