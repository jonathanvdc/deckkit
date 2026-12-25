from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck
from deckkit.annotations import (
    Anchor,
    Annotated,
    AutoPathLabel,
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
from deckkit.views import HStack, Rectangle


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
    view = Annotated(boxes(), Label(PathAnchor("loop"), "Tag"), loop(visible=visible))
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
        ("positive_normal", (90, 16)),
        ("negative_normal", (90, 6)),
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
        placement=BesidePath(side="positive_normal", gap=pt(5)),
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
            Label(anchor, "CI", placement=AutoPathLabel(preferred_side="below")),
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

    edge = Connector("a", "b", key="edge", start_cap="arrow")

    def tag(at):
        return Label(
            PathAnchor("edge", at=at),
            Rectangle().frame(width=pt(20), height=pt(12)),
            placement=InlinePath(padding=pt(5)),
        )

    compiled = compiler.compile_view(Annotated(boxes(), edge, tag(0.25), tag(0.75)))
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
    assert edge.pieces is None
    with pytest.raises(ValueError, match="padding"):
        InlinePath(padding=pt(-1))
