from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck
from deckkit.animation import SlideTimeline
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
    Polyline,
)
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableConnector, DrawableText
from deckkit.geometry import Point, RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Slide, State, Text


def point(x, y):
    return Point(pt(x), pt(y))


def boxes():
    return HStack(
        Rectangle().frame(width=pt(40), height=pt(30)).key("a"),
        Rectangle().frame(width=pt(40), height=pt(30)).key("b"),
        spacing=pt(120),
    )


def loop(**kwargs):
    return Connector(
        Anchor("a", RelativePoint.bottom),
        Anchor("b", RelativePoint.bottom),
        route=Polyline(point(20, 90), point(180, 90)),
        key="loop",
        **kwargs,
    )


def label_bounds(compiled, text="Tag"):
    return next(
        d.bounds
        for d in compiled.drawable.walk()
        if isinstance(d, DrawableText) and d.text == text
    )


@pytest.mark.parametrize("visible", [True, False])
def test_path_anchor_uses_the_actual_route_even_when_defined_later(compiler, visible):
    view = Annotated(
        boxes(), Label(PathAnchor("loop"), "Tag", visible=True), loop(visible=visible)
    )
    bounds = label_bounds(compiler.compile_view(view))
    assert bounds.x + bounds.width / 2 == pt(100)
    assert bounds.y + bounds.height / 2 == pt(90)


def test_path_anchor_resolves_nested_coordinates_and_integer_keys(compiler):
    inner = Annotated(boxes(), Connector("a", "b", key=0, gap=pt(10))).padding(pt(12))
    view = Annotated(inner, Label(PathAnchor(0, at=0.25), "Tag"))
    bounds = label_bounds(compiler.compile_view(view))
    assert bounds.x + bounds.width / 2 == pt(87)
    assert bounds.y + bounds.height / 2 == pt(27)


def test_invalid_path_anchor(compiler):
    with pytest.raises(ValueError, match="path geometry"):
        compiler.compile_view(Annotated(boxes(), Label(PathAnchor("a"), "Tag")))
    with pytest.raises(ValueError, match="fraction"):
        PathAnchor("loop", at=1.1)


def test_two_labels_can_follow_different_legs(compiler):
    view = Annotated(
        boxes(),
        loop(),
        Label(PathAnchor("loop", segment="longest", at=pt(40)), "First"),
        Label(PathAnchor("loop", segment=-1, at=pt(-10)), "Last"),
    )
    compiled = compiler.compile_view(view)
    for name, x, y in (("First", 60, 90), ("Last", 180, 40)):
        bounds = label_bounds(compiled, name)
        assert bounds.x + bounds.width / 2 == pt(x)
        assert bounds.y + bounds.height / 2 == pt(y)


@pytest.mark.parametrize(
    "side,expected",
    [
        ("above", (90, 6)),
        ("below", (90, 16)),
        ("left", (79, 11)),
        ("right", (101, 11)),
        ("right_of_path", (90, 16)),
        ("left_of_path", (90, 6)),
    ],
)
def test_beside_path_measures_the_composite_label(compiler, side, expected):
    badge = Rectangle().frame(width=pt(16), height=pt(4)).padding(pt(2))
    label = Label(PathAnchor("edge"), badge, placement=BesidePath(side=side, gap=pt(1)))
    compiled = compiler.compile_view(
        Annotated(boxes(), Connector("a", "b", key="edge"), label)
    )
    bounds = compiled.drawable.children[0].children[-1].bounds
    assert (bounds.x, bounds.y) == tuple(map(pt, expected))


def test_normal_clearance_accounts_for_diagonal_and_reversal(compiler):
    label = Label(
        PathAnchor("edge", segment=0),
        Rectangle().frame(width=pt(20), height=pt(10)),
        placement=BesidePath(side="right_of_path", gap=pt(5)),
    )
    edge = Connector(
        Anchor("b"), Anchor("a"), route=Polyline(point(120, 95)), key="edge"
    )
    bounds = (
        compiler.compile_view(Annotated(boxes(), edge, label))
        .drawable.children[0]
        .children[-1]
        .bounds
    )
    # The nearest corner to the diagonal is exactly five points away.
    assert (
        (150 - bounds.x.points - 20) * 0.8 + (55 - bounds.y.points - 10) * 0.6
    ) == pytest.approx(5)


def test_beside_path_requires_a_path_and_supplies_its_own_alignment():
    with pytest.raises(TypeError, match="PathAnchor"):
        Label(Anchor("a"), "Tag", placement=BesidePath())
    with pytest.raises(ValueError, match="alignment"):
        Label(
            PathAnchor("edge"),
            "Tag",
            alignment=RelativePoint.top,
            placement=BesidePath(),
        )
    with pytest.raises(ValueError, match="side"):
        BesidePath(side="middle")
    with pytest.raises(ValueError, match="gap"):
        BesidePath(gap=pt(-1))


@pytest.mark.parametrize("route", ["straight", "orthogonal"])
def test_connector_can_branch_from_a_later_route(compiler, route):
    branch = Connector(
        PathAnchor("loop", segment=1, at=0.25), "b", route=route, key="branch"
    )
    view = Annotated(boxes(), branch, loop(), Label(PathAnchor("branch", at=0), "Tag"))
    compiled = compiler.compile_view(view)
    edge, _ = (d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    assert edge.start == point(60, 90)
    assert edge.end.x >= pt(160)
    bounds = label_bounds(compiled)
    assert bounds.x + bounds.width / 2 == edge.start.x


def test_connector_can_join_two_path_anchors_and_reports_cycles(compiler):
    bridge = Connector(PathAnchor("loop", segment=0), PathAnchor("loop", segment=-1))
    compiled = compiler.compile_view(Annotated(boxes(), loop(), bridge))
    _, edge = (d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    assert edge.points == (point(20, 60), point(180, 60))
    with pytest.raises(ValueError, match="cycle"):
        compiler.compile_view(
            Annotated(
                boxes(),
                Connector("a", PathAnchor("second"), key="first"),
                Connector(PathAnchor("first"), "b", key="second"),
            )
        )


def test_automatic_side_avoids_later_fixed_label_and_hidden_labels_reserve_space(
    compiler,
):
    def diagram(hidden):
        return Annotated(
            boxes(),
            Connector("a", "b", key="edge"),
            Label(PathAnchor("edge"), "Auto", placement=BesidePath(side="auto")),
            Label(
                PathAnchor("edge"),
                Rectangle().frame(width=pt(80), height=pt(20)).hidden(when=hidden),
                placement=BesidePath(side="above"),
            ),
        )

    for hidden in (True, False):
        compiled = compiler.compile_view(diagram(hidden))
        edge = next(
            d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector)
        )
        assert label_bounds(compiled, "Auto").y == edge.start.y + pt(4)


def test_auto_label_moves_along_path_to_avoid_another_connector(compiler):
    anchor = PathAnchor("edge")
    compiled = compiler.compile_view(
        Annotated(
            boxes(),
            Label(
                anchor,
                "CI",
                placement=BesidePath(
                    side="auto", allow_sliding=True, preferred_side="below"
                ),
            ),
            Connector("a", "b", key="edge"),
            Connector(
                Anchor("a", offset_x=pt(80), offset_y=pt(-50)),
                Anchor("b", offset_x=pt(-80), offset_y=pt(50)),
            ),
        )
    )
    label = label_bounds(compiled, "CI")
    assert label.x + label.width <= pt(100) or label.x >= pt(100)
    assert label.y == pt(54)


def test_inline_labels_leave_real_gaps_and_only_outer_arrowheads(compiler, tmp_path):
    from pptx import Presentation

    edge = Connector("a", "b", key="edge", start_marker="arrow")

    def tag(at):
        return Label(
            PathAnchor("edge", at=at),
            Rectangle().frame(width=pt(20), height=pt(12)),
            placement=InlinePath(padding=pt(5)),
        )

    compiled = compiler.compile_view(
        Annotated(boxes(), edge, tag(0.25), tag(0.75)), trace=True
    )
    placed = compiled.layout.find(key="edge")
    assert len(placed.exports.cutouts[None]) == 2
    assert placed.measurement.result.geometry == placed.geometry
    markup = ET.fromstring(svg.render(compiled.drawable))
    lines = markup.findall(".//{*}line")
    assert [(float(line.attrib["x1"]), float(line.attrib["x2"])) for line in lines] == [
        (40, 55),
        (85, 115),
        (145, 160),
    ]
    assert [bool(line.get("marker-start")) for line in lines] == [True, False, False]
    assert [bool(line.get("marker-end")) for line in lines] == [False, False, True]
    output = tmp_path / "inline.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    group = Presentation(output).slides[0].shapes[2]
    assert len(group.shapes) == 3
    assert (
        len(group.element.xpath(".//a:headEnd"))
        == len(group.element.xpath(".//a:tailEnd"))
        == 1
    )


def test_overlapping_inline_labels_at_a_bend_keep_the_original_anchor_geometry(
    compiler,
):
    def label(at):
        return Label(
            PathAnchor("loop", at=pt(at)),
            Rectangle().frame(width=pt(12), height=pt(12)),
            placement=InlinePath(),
        )

    compiled = compiler.compile_view(
        Annotated(
            Annotated(boxes(), loop()),
            label(60),
            label(65),
            Label(PathAnchor("loop"), "Tag"),
        )
    )
    edge = next(d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    first, last = edge.fragments()
    assert first.end == point(20, 80)
    assert last.points == (point(35, 90), point(180, 90), point(180, 30))
    bounds = label_bounds(compiled)
    assert bounds.x + bounds.width / 2 == pt(100)


def test_hidden_inline_label_does_not_cut_the_route(compiler):
    compiled = compiler.compile_view(
        Annotated(
            boxes(),
            loop(),
            Label(PathAnchor("loop"), Rectangle().hidden(), placement=InlinePath()),
        )
    )
    edge = next(d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    assert not edge.geometry.interrupted
    with pytest.raises(ValueError, match="padding"):
        InlinePath(padding=pt(-1))


def test_rotate_a_composite_label_and_preserve_editability(compiler, tmp_path):
    from pptx import Presentation
    from pptx.util import Pt

    badge = HStack(
        Text("Tag"), Rectangle().frame(width=pt(4), height=pt(6)), spacing=pt(2)
    ).frame(width=pt(54), height=pt(20))
    label = Label(
        PathAnchor("loop", segment=0),
        badge.key("badge"),
        rotation="tangent",
        placement=InlinePath(padding=pt(1)),
    )
    compiled = compiler.compile_view(Annotated(boxes(), loop(), label))
    rotated = next(d for d in compiled.drawable.walk() if d.metadata.group_rotation)
    assert rotated.metadata.group_rotation == -90
    assert (rotated.bounds.width, rotated.bounds.height) == (pt(20), pt(54))
    edge = next(d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    first, last = edge.fragments()
    assert first.end == point(20, 32)
    assert last.start == point(20, 88)
    assert 'transform="rotate(-90 20 60)"' in svg.render(compiled.drawable)
    output = tmp_path / "rotation.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    group = Presentation(output).slides[0].shapes[-1]
    assert group.rotation == 270
    assert group.left + group.width / 2 == Pt(20)
    assert group.top + group.height / 2 == Pt(60)
    assert group.shapes[0].text == "Tag"
    assert len(group.shapes) == 2


@pytest.mark.parametrize("reverse", [True, False])
def test_diagonal_tangent_stays_upright_and_projects_the_rotated_boundary(
    compiler, reverse
):
    p1, p2 = Anchor("a"), Anchor("b", offset_y=pt(80))
    edge = Connector(p2 if reverse else p1, p1 if reverse else p2, key="edge")
    label = Label(
        PathAnchor("edge"),
        Rectangle().frame(width=pt(30), height=pt(10)),
        placement=BesidePath(side="right_of_path", gap=pt(5)),
        rotation="tangent",
    )
    compiled = compiler.compile_view(Annotated(boxes(), edge, label))
    rotated = next(d for d in compiled.drawable.walk() if d.metadata.group_rotation)
    assert rotated.metadata.group_rotation == pytest.approx(26.565051, abs=1e-5)
    x = rotated.bounds.x + rotated.bounds.width / 2
    y = rotated.bounds.y + rotated.bounds.height / 2
    assert ((x.points - 100) ** 2 + (y.points - 55) ** 2) ** 0.5 == pytest.approx(10)


def test_tangent_change_exports_distinct_editable_builds(compiler, tmp_path):
    from pptx import Presentation

    class Angles(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(offset=40), State(offset=80))

        def body(self, context):
            return Annotated(
                boxes(),
                Connector(
                    Anchor("a"),
                    Anchor("b", offset_y=pt(context.state["offset"])),
                    key="edge",
                ),
                Label(PathAnchor("edge"), "Tag", rotation="tangent"),
            )

    output = tmp_path / "angles.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(Angles()),)), output)
    slide = Presentation(output).slides[0]
    angles = [shape.rotation for shape in slide.shapes if shape.rotation]
    assert angles == pytest.approx([14.03624, 26.56505], abs=1e-4)
    assert slide.element.xpath(".//p:timing")


def test_tangent_rotation_requires_a_path():
    with pytest.raises(ValueError, match="rotation"):
        Label(Anchor("box"), "Tag", rotation="tangent")


def test_automatic_side_keeps_clear_of_own_line_even_when_both_sides_are_busy(compiler):
    labels = [
        Label(
            PathAnchor("edge"),
            Rectangle().frame(width=pt(30), height=pt(10)),
            placement=BesidePath(side=side),
        )
        for side in ("above", "below", "auto")
    ]
    scene = compiler.compile_view(
        Annotated(boxes(), Connector("a", "b", key="edge"), *labels)
    )
    line = next(
        node for node in scene.drawable.walk() if isinstance(node, DrawableConnector)
    )
    tag = scene.drawable.children[0].children[-1].bounds
    assert tag.y >= line.start.y + pt(4) or tag.y + tag.height <= line.start.y - pt(4)


def test_rotation_modifier_preserves_child_path_coordinates(compiler):
    diagram = Annotated(boxes(), Connector("a", "b", key="link")).rotation(90)
    view = Annotated(diagram, Label(PathAnchor("link", at=0.25), "T"))
    compiled = compiler.compile_view(view)
    assert label_bounds(compiled, "T").center == point(15, 70)
    with pytest.raises(ValueError, match="finite"):
        diagram.rotation(float("nan"))


def test_inline_cutout_in_rotated_composite_label_uses_local_coordinates(compiler):
    inner = Annotated(
        HStack(
            Rectangle().frame(width=pt(5), height=pt(5)).key("c"),
            Rectangle().frame(width=pt(5), height=pt(5)).key("d"),
            spacing=pt(40),
        ),
        Connector("c", "d", key="inner"),
    )
    view = Annotated(
        boxes(),
        loop(),
        Label(PathAnchor("loop", segment=0), inner, rotation="tangent"),
        Label(
            PathAnchor("inner", at=0.25),
            Rectangle().frame(width=pt(4), height=pt(8)),
            placement=InlinePath(padding=pt(1)),
        ),
    )
    scene = compiler.compile_view(view)
    _, edge = (d for d in scene.drawable.walk() if isinstance(d, DrawableConnector))
    first, last = edge.fragments()
    assert first.end.x - edge.start.x == pt(5)
    assert last.start.x - edge.start.x == pt(15)


def test_automatic_label_can_report_exhausted_candidates(compiler):
    with pytest.raises(ValueError, match="side='auto'"):
        BesidePath(allow_sliding=True)
    diagram = Annotated(
        boxes(),
        Connector("a", "b", key="link"),
        Label(PathAnchor("link"), Rectangle().frame(width=pt(180), height=pt(200))),
        Label(
            PathAnchor("link"), "T", placement=BesidePath(side="auto", fallback="error")
        ),
    )
    with pytest.raises(ValueError, match="No clear placement"):
        compiler.compile_view(diagram)


def test_keying_a_container_does_not_change_automatic_placement(compiler):
    def result(key):
        nodes = boxes().padding(pt(40))
        if key:
            nodes = nodes.key(key)
        diagram = Annotated(
            nodes.padding(pt(10)),
            Connector("a", "b", key="link"),
            Label(
                PathAnchor("link"),
                "T",
                placement=BesidePath(side="auto", fallback="error"),
            ),
        )
        return label_bounds(compiler.compile_view(diagram), "T")

    assert result(None) == result("group")


def test_outer_label_inherits_nested_path_visibility(compiler):
    def diagram(show):
        inner = Annotated(boxes(), loop(visible=show)).padding(pt(12))
        return Annotated(
            inner, Label(PathAnchor("loop"), "Tag", placement=InlinePath())
        )

    before, after = [compiler.compile_view(diagram(show)) for show in (False, True)]
    assert "Tag" not in svg.render(before.drawable)
    assert "Tag" in svg.render(after.drawable)
    assert before.drawable.children[0].bounds == after.drawable.children[0].bounds


def test_forwarded_anchor_aliases_do_not_reweight_label_obstacles(compiler):
    from deckkit.canvas import CanvasScene, Line
    from deckkit.views import Canvas, ZStack

    def segment(x, y, ex, ey):
        return Canvas(
            lambda context, size: CanvasScene(
                Line(point(x, y), point(ex, ey), key="axis")
            )
        )

    def place(upper):
        content = ZStack(
            segment(10, 100, 190, 100).key("main"), upper, segment(100, 102, 100, 190)
        ).frame(width=pt(200), height=pt(200))
        label = Label(
            PathAnchor.descendant("main", "axis"),
            Rectangle().frame(width=pt(34), height=pt(26)),
            placement=BesidePath(side="auto", allow_sliding=False),
            key="tag",
        )
        scene = compiler.compile_view(Annotated(content, label), inspect=True)
        return scene.layout.find(key="tag").bounds

    upper = segment(100, 10, 100, 98)
    assert place(upper) == place(upper.padding(pt(0)))


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("sides", [(None, None), ("left_of_path", "right_of_path")])
def test_tangent_automatic_labels_use_rotated_geometry_for_lines_and_other_labels(
    compiler, reverse, sides
):
    a, b = Anchor("a"), Anchor("b", offset_y=pt(160))
    diagram = Annotated(
        boxes(),
        Connector(b if reverse else a, a if reverse else b, key="edge"),
        *(
            Label(
                PathAnchor("edge"),
                Rectangle().frame(width=pt(80), height=pt(12)),
                rotation="tangent",
                placement=BesidePath("auto", preferred_side=side, fallback="error"),
            )
            for side in sides
        ),
    )
    compiled = compiler.compile_view(diagram)
    labels = [n for n in compiled.drawable.walk() if n.metadata.group_rotation]
    assert len(labels) == 2
    for label in labels:
        assert label.metadata.group_rotation == pytest.approx(45)
    first, second = [n.bounds.center for n in labels]
    # Both labels can use the nearest lane, one on either side.
    assert (first.x - second.x).points ** 2 + (
        first.y - second.y
    ).points ** 2 == pytest.approx(20**2)


@pytest.mark.parametrize("gap", [4, 40])
def test_tangent_leaders_trim_to_oriented_label_edge(compiler, gap):
    from deckkit.canvas import Stroke

    diagram = Annotated(
        boxes(),
        Connector(Anchor("a"), Anchor("b", offset_y=pt(160)), key="edge"),
        Label(
            PathAnchor("edge"),
            Rectangle().frame(width=pt(80), height=pt(12)),
            rotation="tangent",
            placement=BesidePath("left_of_path", gap=pt(gap)),
            leader=Stroke(),
        ),
    )
    scene = compiler.compile_view(diagram, inspect=True).layout
    line = scene.root.children[0]
    assert line.path.length.points == pytest.approx(gap)


@pytest.mark.parametrize("padding", [None, 0, 10])
@pytest.mark.parametrize("crosses", [False, True])
def test_decorative_route_still_protects_its_own_label_through_wrappers(
    compiler, padding, crosses
):
    from deckkit.annotations import Beside
    from deckkit.canvas import CanvasItem, CanvasScene, Line
    from deckkit.views import Canvas

    line = Line(point(0, 100), point(180, 100), key="w")
    drawing = Canvas(lambda *_: CanvasScene(CanvasItem(line, obstacle=False)))
    if padding is not None:
        drawing = drawing.padding(pt(padding))
    label = Label(
        Anchor.descendant("plot", "w", offset_y=pt(10 if crosses else 0)),
        Rectangle().frame(width=pt(20), height=pt(20)),
        placement=Beside("above", alternatives=(), fallback="error"),
    )
    view = Annotated(drawing.key("plot"), label)
    if crosses:
        with pytest.raises(ValueError, match="No clear placement"):
            compiler.compile_view(view)
    else:
        compiler.compile_view(view)


@pytest.mark.parametrize("padding", [0, 8])
def test_canvas_backdrop_can_host_labels_on_connecting_routes(compiler, padding):
    from deckkit.canvas import CanvasScene
    from deckkit.geometry import Bounds
    from deckkit.views import Canvas

    scene = CanvasScene(
        anchors={
            key: Bounds(pt(x), pt(120), pt(0), pt(0))
            for key, x in (("a", 50), ("b", 350))
        }
    )
    canvas = (
        Canvas(lambda *_: scene)
        .frame(width=pt(400), height=pt(240))
        .padding(pt(padding))
        .key("sheet")
    )
    edge = Connector(
        Anchor.descendant("sheet", "a"), Anchor.descendant("sheet", "b"), key="edge"
    )
    caption = Label(
        PathAnchor("edge"), "Here", placement=BesidePath(side="auto", fallback="error")
    )
    compiler.compile_view(Annotated(canvas, edge, caption))


@pytest.mark.parametrize("wrapped", ["none", "inner", "outer"])
@pytest.mark.parametrize("declaration", ["before", "after", "nested"])
def test_canvas_inside_an_annotation_can_host_its_own_path_label(
    compiler, wrapped, declaration
):
    from deckkit.canvas import CanvasScene, Line
    from deckkit.views import Canvas

    main = Rectangle().frame(width=pt(200), height=pt(100)).key("a")
    canvas = Canvas(
        lambda *_: CanvasScene(Line(point(20, 50), point(180, 50), key="axis"))
    )
    if wrapped == "inner":
        host = Label(Anchor("a"), canvas.key("plot").padding(pt(0)))
    else:
        host = Label(
            Anchor("a"),
            canvas.padding(pt(0)) if wrapped == "outer" else canvas,
            key="plot",
        )
    note = Label(
        PathAnchor.descendant("plot", "axis"),
        Rectangle().frame(width=pt(8), height=pt(8)),
        placement=BesidePath(side="auto", fallback="error"),
        key="note",
    )
    if declaration == "nested":
        view = Annotated(Annotated(main, host), note)
    elif declaration == "before":
        view = Annotated(main, note, host)
    else:
        view = Annotated(main, host, note)
    scene = compiler.compile_view(view, inspect=True)
    assert scene.layout.find(key="note").bounds.center == point(100, 42)
