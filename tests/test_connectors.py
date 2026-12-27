from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck
from deckkit.animation import EffectKind, SlideTimeline
from deckkit.annotations import (
    Anchor,
    Annotated,
    Connector,
    EdgeEndpoint,
    Label,
    Orthogonal,
    PathAnchor,
    Polyline,
)
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import DrawableConnector, DrawableRectangle
from deckkit.geometry import Point, RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Slide, State, Text, VStack


def point(x, y):
    return Point(pt(x), pt(y))


def boxes(spacing=40):
    return HStack(
        Rectangle().frame(width=pt(40), height=pt(20)).key("a"),
        Rectangle().frame(width=pt(40), height=pt(20)).key("b"),
        spacing=pt(spacing),
    )


def connector(compiled):
    (node,) = (d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    return node


def test_polyline_expands_bounds_and_exports_one_open_path(compiler, tmp_path):
    from pptx import Presentation
    from pptx.util import Pt

    compiled = compiler.compile_view(
        Annotated(
            boxes(),
            Connector(
                Anchor("b", RelativePoint.top),
                Anchor("a", RelativePoint.top),
                route=Polyline(point(100, -15), point(20, -10)),
                start_marker="arrow",
                stroke=Stroke(width=pt(3), line_join="round"),
            ),
        )
    )
    node = connector(compiled)
    assert node.points == (point(100, 15), point(100, 0), point(20, 5), point(20, 15))
    assert node.bounds.width == pt(80)
    assert node.bounds.height == pt(15)
    assert compiled.drawable.children[0].bounds.height == pt(35)
    markup = ET.fromstring(svg.render(compiled.drawable))
    (path,) = markup.findall(".//{*}polyline")
    assert path.get("points") == "100.0,15.0 100.0,0.0 20.0,5.0 20.0,15.0"
    assert path.get("fill") == "none"
    assert path.get("stroke-linejoin") == "round"
    assert path.get("marker-start") and path.get("marker-end")

    target = tmp_path / "route.pptx"
    pptx.render(CompiledDeck.from_views(compiled), target)
    shapes = Presentation(target).slides[0].shapes
    assert len(shapes) == 3
    shape = shapes[-1]
    assert shape.left == Pt(20)
    assert shape.line.width == Pt(3)
    assert shape.element.xpath(".//a:path/a:lnTo/a:pt/@y") == [
        str(Pt(y)) for y in (0, 5, 15)
    ]
    assert not shape.element.xpath(".//a:close")
    assert shape.element.xpath(".//a:headEnd/@type") == ["triangle"]
    assert shape.element.xpath(".//a:tailEnd/@type") == ["triangle"]


def test_invalid_routes():
    with pytest.raises(ValueError, match="waypoint"):
        Polyline()
    with pytest.raises(TypeError, match="Point"):
        Polyline((0, 0))
    with pytest.raises(ValueError, match="route"):
        Connector(Anchor("a"), Anchor("b"), route="curved")


def test_keys_attach_to_facing_boundaries_and_explicit_centers_stay_fixed(compiler):
    def points(start, end):
        return connector(
            compiler.compile_view(Annotated(boxes(), Connector(start, end, gap=pt(3))))
        ).points

    assert points("b", "a") == (point(77, 10), point(43, 10))
    assert points(Anchor("a"), "b") == (point(23, 10), point(77, 10))
    assert points("a", Anchor("b", RelativePoint.left, offset_x=pt(5))) == (
        point(43, 10),
        point(82, 10),
    )


def test_diagonal_boundary_and_gap_follow_the_adjacent_segments(compiler):
    link = Connector("a", "b", route=Polyline(point(60, 40)), gap=pt(5))
    path = connector(compiler.compile_view(Annotated(boxes(), link)))
    # The diagonal exits through the bottom, not the nearest side's midpoint.
    assert path.start.y == path.end.y == pt(23)
    assert path.start.x.points == pytest.approx(20 + 40 / 3 + 4)
    assert path.end.x.points == pytest.approx(100 - 40 / 3 - 4)


@pytest.mark.parametrize(
    "start,end,spacing,gap",
    [
        ("a", "a", 40, 0),
        ("a", "b", 0, 0),
        ("a", "b", 10, 20),
        ("a", Anchor("a", RelativePoint(0.75, 0.5)), 40, 0),
    ],
)
def test_exhausted_segments_do_not_reverse(compiler, start, end, spacing, gap):
    link = Connector(start, end, gap=pt(gap))
    path = connector(compiler.compile_view(Annotated(boxes(spacing), link)))
    assert path.start == path.end
    assert path.end_marker == "none"


def test_invalid_gap():
    with pytest.raises(ValueError, match="gap"):
        Connector("a", "b", gap=pt(-1))
    with pytest.raises(TypeError, match="Length"):
        Connector("a", "b", gap=1)


def test_automatic_orthogonal_route_reacts_to_box_sizes_and_direction(compiler):
    link = Connector("b", "a", route="orthogonal", gap=pt(2))
    assert connector(compiler.compile_view(Annotated(boxes(), link))).points == (
        point(78, 10),
        point(42, 10),
    )
    content = VStack(
        Rectangle().frame(width=pt(40), height=pt(20)).key("a"),
        Rectangle().frame(width=pt(80), height=pt(20)).key("b"),
        spacing=pt(60),
    )
    assert connector(compiler.compile_view(Annotated(content, link))).points == (
        point(40, 78),
        point(40, 50),
        point(20, 50),
        point(20, 22),
    )


def test_orthogonal_route_below_the_content(compiler):
    link = Connector(
        Anchor("b", RelativePoint.bottom),
        Anchor("a", RelativePoint.bottom),
        route=Orthogonal(clearance=pt(30)),
        gap=pt(3),
    )
    compiled = compiler.compile_view(Annotated(boxes(), link))
    assert connector(compiled).points == (
        point(100, 23),
        point(100, 53),
        point(20, 53),
        point(20, 23),
    )
    assert compiled.drawable.children[0].bounds.height == pt(53)


def test_orthogonal_perpendicular_ports(compiler):
    end = Anchor("b", RelativePoint.top)
    # The end is above the departure point. Turn in the gap between boxes.
    link = Connector(Anchor("a", RelativePoint.right), end, route="orthogonal")
    assert connector(compiler.compile_view(Annotated(boxes(), link))).points == (
        point(40, 22),
        point(52, 22),
        point(52, 0),
        point(100, 0),
        point(100, 12),
    )
    # The same pair with an offset can share one elbow.
    start = Anchor("a", RelativePoint.right, offset_y=pt(-30))
    link = Connector(end, start, route="orthogonal")
    assert connector(compiler.compile_view(Annotated(boxes(), link))).points == (
        point(100, 20),
        point(100, 0),
        point(40, 0),
    )


def test_outward_ports_route_around_both_boxes(compiler):
    link = Connector(
        Anchor("a", RelativePoint.left),
        Anchor("b", RelativePoint.right),
        route=Orthogonal(clearance=pt(10)),
    )
    compiled = compiler.compile_view(Annotated(boxes(), link))
    assert connector(compiled).points == (
        point(10, 20),
        point(0, 20),
        point(0, 0),
        point(140, 0),
        point(140, 20),
        point(130, 20),
    )
    assert compiled.drawable.children[0].bounds.width == pt(140)


def test_invalid_clearance():
    with pytest.raises(ValueError, match="clearance"):
        Orthogonal(clearance=pt(0))
    with pytest.raises(TypeError, match="Length"):
        Orthogonal(clearance=10)


def test_keyed_connector_keeps_identity_when_another_edge_is_inserted(compiler):
    link = Connector("a", "b", key="forward")
    before = connector(compiler.compile_view(Annotated(boxes(), link)))
    after = compiler.compile_view(
        Annotated(boxes(), Connector("b", "a", key="back"), link)
    )
    back, forward = (
        d for d in after.drawable.walk() if isinstance(d, DrawableConnector)
    )
    assert forward.identity == before.identity
    assert back.identity != before.identity


def test_connector_key_targets_its_measured_bounds(compiler):
    label = Label(Anchor("0"), Rectangle().frame(width=pt(8), height=pt(4)).key("tag"))
    compiled = compiler.compile_view(
        Annotated(boxes(), label, Connector("a", "b", key=0))
    )
    tag = compiled.drawable.children[0].children[1]
    assert tag.bounds.x == pt(56)
    assert tag.bounds.y == pt(8)


def test_connector_keys_share_the_view_scope(compiler):
    with pytest.raises(ValueError, match="Duplicate key 'a'"):
        compiler.compile_view(Annotated(boxes(), Connector("a", "b", key="a")))
    with pytest.raises(ValueError, match="Duplicate key 'edge'"):
        compiler.compile_view(
            Annotated(
                boxes(),
                Connector("a", "b", key="edge"),
                Connector("b", "a", key="edge"),
            )
        )
    with pytest.raises(ValueError, match="key"):
        Connector("a", "b", key="")
    with pytest.raises(TypeError, match="key"):
        Connector("a", "b", key=[])


def test_hidden_connector_reserves_its_route_and_remains_an_anchor(compiler, tmp_path):
    from pptx import Presentation

    class RevealLoop(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            return Annotated(
                boxes(),
                Connector(
                    Anchor("b", RelativePoint.top),
                    Anchor("a", RelativePoint.top),
                    route="orthogonal",
                    key="loop",
                    visible=context.state["show"],
                ),
                Label(Anchor("loop"), "Repeat", visible=True),
            )

    compiled = compiler.compile_slide(RevealLoop())
    before, after = compiled.states
    assert "<polyline" not in svg.render(before.drawable)
    assert "<polyline" in svg.render(after.drawable)
    assert {d.identity: d.bounds for d in before.drawable.walk()} == {
        d.identity: d.bounds for d in after.drawable.walk()
    }
    (effect,) = compiled.animation.builds[0].effects
    assert effect.kind is EffectKind.INSERT
    assert effect.identity == connector(after).identity

    output = tmp_path / "reveal.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    (arrow,) = [shape for shape in slide.shapes if shape.element.xpath(".//a:tailEnd")]
    assert slide.element.xpath(f'.//p:spTgt[@spid="{arrow.shape_id}"]')


def test_connector_visibility_must_be_boolean():
    with pytest.raises(TypeError, match="visible"):
        Connector("a", "b", visible=1)


def test_annotation_layers_preserve_declaration_order_and_dependencies(
    compiler, tmp_path
):
    from pptx import Presentation

    # The background connector needs the foreground label's bounds before it
    # can be placed. The second background label depends on the connector.
    compiled = compiler.compile_view(
        Annotated(
            Rectangle().frame(width=pt(80), height=pt(50)).key("box"),
            Label(Anchor("box", RelativePoint.bottom), "Caption"),
            Connector("box", Anchor("tag"), layer="background", key="link"),
            Label(Anchor("link"), "Behind", layer="background"),
            Label(
                Anchor("box", RelativePoint.right, offset_x=pt(50)),
                Text("Tag").key("tag"),
            ),
        )
    )
    expected = ["line", "Behind", "rect", "Caption", "Tag"]
    svg_root = ET.fromstring(svg.render(compiled.drawable))
    tags = []
    for element in svg_root.findall("./{*}g//*"):
        tag = element.tag.split("}")[-1]
        if tag in ("line", "rect"):
            tags.append(tag)
        elif tag == "text":
            tags.append("".join(element.itertext()))
    assert tags == expected

    output = tmp_path / "layers.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    shapes = Presentation(output).slides[0].shapes
    assert [
        (shape.text or "rect") if shape.has_text_frame else "line" for shape in shapes
    ] == expected


def test_background_connector_revealed_behind_existing_shapes(compiler, tmp_path):
    from pptx import Presentation

    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            return Annotated(
                boxes(),
                Connector("a", "b", key="above"),
                Connector(
                    "b",
                    "a",
                    key="below",
                    visible=context.state["show"],
                    layer="background",
                ),
            )

    compiled = compiler.compile_slide(Reveal())
    output = tmp_path / "build-layers.pptx"
    pptx.render(CompiledDeck((compiled,)), output, shape_names="identity")
    shapes = Presentation(output).slides[0].shapes
    assert len(shapes) == 4
    assert "key:below:" in shapes[0].name
    assert "key:above:" in shapes[-1].name


def test_invalid_annotation_layer():
    with pytest.raises(ValueError, match="layer"):
        Connector("a", "b", layer="middle")
    with pytest.raises(ValueError, match="layer"):
        Label(Anchor("a"), "Tag", layer="middle")


@pytest.mark.parametrize("reverse", [False, True])
def test_same_side_ports_with_different_heights_avoid_both_nodes(compiler, reverse):
    ports = (Anchor("a", RelativePoint.right), Anchor("b", RelativePoint(1, 0.75)))
    link = Connector(*(ports[::-1] if reverse else ports), route="orthogonal")
    compiled = compiler.compile_view(Annotated(boxes(), link))
    path = connector(compiled).points
    assert len(path) == 6
    for node in compiled.drawable.walk():
        if isinstance(node, DrawableRectangle):
            b = node.bounds
            for a, z in zip(path, path[1:]):
                assert (
                    max(a.x, z.x) <= b.x
                    or min(a.x, z.x) >= b.x + b.width
                    or max(a.y, z.y) <= b.y
                    or min(a.y, z.y) >= b.y + b.height
                )


def test_layer_only_builds_switch_powerpoint_versions(compiler, tmp_path):
    from pptx import Presentation

    class Layers(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(layer="background"),
                State(layer="foreground"),
                State(layer="background"),
            )

        def body(self, context):
            return Annotated(
                boxes(), Connector("a", "b", key="edge", layer=context.state["layer"])
            )

    output = tmp_path / "layers.pptx"
    pptx.render(
        CompiledDeck((compiler.compile_slide(Layers()),)),
        output,
        shape_names="identity",
    )
    slide = Presentation(output).slides[0]
    first, last, _a, _b, middle = slide.shapes
    assert "#build-2" in last.name and "#build-1" in middle.name
    targets = set(slide.element.xpath(".//p:spTgt/@spid"))
    assert targets == {str(s.shape_id) for s in (first, last, middle)}


def test_custom_route_reuses_attachment_and_gap(compiler):
    class Detour:
        def route(self, context):
            y = context.container.height + pt(10)
            return context.via(
                Point(context.start.point.x, y), Point(context.end.point.x, y)
            )

    scene = compiler.compile_view(
        Annotated(boxes(), Connector("a", "b", route=Detour(), gap=pt(2)))
    )
    assert connector(scene).points == (
        point(20, 22),
        point(20, 30),
        point(100, 30),
        point(100, 22),
    )


def test_coincident_waypoints_do_not_cancel_automatic_attachment(compiler):
    link = Connector(
        "a", "b", route=Polyline(Anchor("a"), Anchor("a"), Anchor("b")), gap=pt(4)
    )
    assert connector(compiler.compile_view(Annotated(boxes(), link))).points == (
        point(44, 10),
        point(76, 10),
    )


def test_waypoints_depend_on_anchors_and_later_paths(compiler):
    from deckkit.annotations import PathAnchor

    def route(spacing):
        diagram = Annotated(
            boxes(spacing),
            Connector(
                Anchor("a"),
                Anchor("b"),
                route=Polyline(
                    Anchor("a", RelativePoint.bottom, offset_y=pt(8)),
                    PathAnchor("other"),
                ),
            ),
            Connector("a", "b", key="other"),
        )
        scene = compiler.compile_view(diagram)
        edge = next(
            n for n in scene.drawable.walk() if isinstance(n, DrawableConnector)
        )
        return edge.points[1:-1]

    assert route(40) == (point(20, 28), point(60, 10))
    assert route(80) == (point(20, 28), point(80, 10))
    with pytest.raises(ValueError, match="cycle"):
        compiler.compile_view(
            Annotated(
                boxes(),
                Connector("a", "b", key="edge", route=Polyline(PathAnchor("edge"))),
            )
        )


def test_integer_endpoints_and_hidden_label_keys(compiler):
    nodes = HStack(
        Rectangle().frame(width=pt(10), height=pt(10)).key(0),
        Rectangle().frame(width=pt(10), height=pt(10)).key(1),
        spacing=pt(50),
    )
    diagram = Annotated(
        nodes,
        Connector(0, 1, key=2),
        Label(Anchor(2), "Hidden", key=3, visible=False),
        Connector(Anchor(3), Anchor(0), visible=True),
    )
    scene = compiler.compile_view(diagram)
    first, second = (
        n for n in scene.drawable.walk() if isinstance(n, DrawableConnector)
    )
    assert second.start == first.bounds.center
    assert "Hidden" not in svg.render(scene.drawable)
    with pytest.raises(TypeError, match="stroke"):
        Connector(0, 1, stroke=None)
    with pytest.raises(ValueError, match="marker"):
        Connector(0, 1, end_marker="invalid")
    with pytest.raises(TypeError, match="visible"):
        Label(Anchor(0), "label", visible=1)


@pytest.mark.parametrize("hidden", ["a", "b"])
def test_endpoint_visibility_drives_chained_annotations_and_pptx(
    compiler, tmp_path, hidden
):
    from pptx import Presentation

    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return Annotated(
                HStack(
                    *(
                        Rectangle()
                        .frame(width=pt(40), height=pt(20))
                        .key(key)
                        .hidden(when=key == hidden and context.state["step"] == 0)
                        for key in ("a", "b")
                    ),
                    spacing=pt(80),
                ),
                Label(PathAnchor("line"), "Tag", key="tag"),
                Label(EdgeEndpoint("line", "start"), "Dot", key="dot"),
                Connector("a", "b", key="line", layer="background"),
            )

    compiled = compiler.compile_slide(Reveal())
    before, after = compiled.states
    for key in ("line", "tag", "dot"):

        def lookup(scene, key=key):
            (node,) = (v for v in scene.expanded_tree.walk() if v.metadata.key == key)
            (drawn,) = (d for d in scene.drawable.walk() if d.identity == node.identity)
            return node.metadata.hidden, drawn.bounds

        assert lookup(before) == (True, lookup(after)[1])
        assert not lookup(after)[0]
    assert not any(isinstance(d, DrawableConnector) for d in before.drawable.walk())
    assert "Tag" not in svg.render(before.drawable)
    assert "Tag" in svg.render(after.drawable)

    output = tmp_path / "together.pptx"
    pptx.render(CompiledDeck((compiled,)), output, shape_names="identity")
    slide = Presentation(output).slides[0]
    assert len(slide.element.xpath('.//*[@nodeType="clickEffect"]')) == 1
    assert len(slide.shapes) == 5
    for key in ("line", "tag", "dot"):
        (shape,) = (s for s in slide.shapes if f"key:{key}:" in s.name)
        assert shape.name.endswith("#build-1")


def test_hidden_waypoint_guides_route_without_controlling_visibility(compiler):
    scene = compiler.compile_view(
        Annotated(
            boxes(),
            Label(Anchor("a", offset_y=pt(50)), "Guide", key="guide", visible=False),
            Connector("a", "b", route=Polyline(Anchor("guide"))),
        )
    )
    box = next(d for d in scene.drawable.walk() if isinstance(d, DrawableRectangle))
    assert (
        Point(box.bounds.center.x, box.bounds.center.y + pt(50))
        in connector(scene).points
    )
    assert "Guide" not in svg.render(scene.drawable)


def test_connector_inherits_visibility_from_paths_and_edge_endpoints(compiler):
    scene = compiler.compile_view(
        Annotated(
            boxes(),
            Connector(PathAnchor("line"), "a"),
            Connector("b", EdgeEndpoint("line", "start")),
            Connector("a", "b", key="line", visible=False),
        )
    )
    assert not any(isinstance(d, DrawableConnector) for d in scene.drawable.walk())


def test_boundary_ray_can_exit_after_the_segment_and_touch_a_corner():
    from deckkit.geometry import Bounds

    box = Bounds(pt(0), pt(0), pt(40), pt(20))
    origin = point(20, 10)
    assert box.clip_interval(origin, point(10, 10)) == (0, 1)
    assert box.ray_interval(origin, point(10, 10)) == (0, 2)
    assert box.ray_interval(point(-1, 3), point(-4, 3)) is None
    assert box.ray_interval(point(-2, 2), point(2, -2)) == (0.5, 0.5)
    assert box.clip_interval(point(-2, 2), point(2, -2)) is None
    assert box.clip_interval(point(-2, 2), point(2, -2), include_touch=True) == (
        0.5,
        0.5,
    )
    assert box.clip_interval(origin, origin) == (0, 1)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("transpose", [True, False])
def test_orthogonal_route_uses_open_corridor_between_staggered_ports(
    reverse, transpose
):
    from deckkit.annotations import Endpoint, RoutingContext
    from deckkit.geometry import Bounds

    def endpoint(x, y, side):
        box = Bounds(*map(pt, (y, x, 20, 40) if transpose else (x, y, 40, 20)))
        position = RelativePoint(0.5, side) if transpose else RelativePoint(side, 0.5)
        return Endpoint(box.point_at(position), box, position)

    a, b = endpoint(20, 90, 1), endpoint(40, 30, 0)
    if reverse:
        a, b = b, a
    route = Orthogonal().route(
        RoutingContext(a, b, pt(0), Bounds(pt(0), pt(0), pt(150), pt(150)))
    )
    assert route.points[0] == a.point and route.points[-1] == b.point
    assert any((p.x if transpose else p.y) == pt(70) for p in route.points)
    for p, q in zip(route.points, route.points[1:]):
        assert p.x == q.x or p.y == q.y
        assert a.bounds.clip_interval(p, q) is None
        assert b.bounds.clip_interval(p, q) is None


def test_gap_continues_past_short_bend_and_preserves_original_attachment(compiler):
    link = Connector(
        "a",
        "b",
        key="edge",
        route=Polyline(point(25, 10), point(25, 22), point(100, 22)),
        gap=pt(5),
    )
    scene = compiler.compile_view(
        Annotated(
            boxes(),
            link,
            Label(
                EdgeEndpoint("edge", "start"),
                Rectangle().frame(width=pt(2), height=pt(2)),
            ),
        )
    )
    path = connector(scene)
    assert path.points == (point(28, 22), point(97, 22))
    marker = next(
        n
        for n in scene.drawable.walk()
        if isinstance(n, DrawableRectangle) and n.bounds.width == pt(2)
    )
    assert marker.bounds.center == point(25, 20)


def test_painted_connector_retains_scoped_attachment_targets(compiler):
    result = compiler.compile_view(
        Annotated(boxes(), Connector("a", "b")), inspect=True
    )
    wire = connector(result)
    layout = result.inspect().layout
    assert wire.targets.start == layout.find(key="a").identity
    assert wire.targets.end == layout.find(key="b").identity
