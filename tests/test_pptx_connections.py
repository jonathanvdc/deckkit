from shutil import which

import pytest
from pptx import Presentation

from deckkit import Deck
from deckkit.annotations import Anchor, Annotated, Connector
from deckkit.units import pt
from deckkit.views import Ellipse, HStack, Rectangle, Slide, Text, VStack, ZStack


def _export(tmp_path, view):
    path = tmp_path / "attached.pptx"
    Deck([view if isinstance(view, Slide) else Slide(view)]).write_pptx(path)
    return Presentation(path).slides[0].shapes


def _box(view, key):
    return view.frame(width=pt(40), height=pt(25)).key(key)


def _refs(shape):
    return [
        (int(s.get("id")), int(s.get("idx")))
        for s in shape.element.xpath(".//a:stCxn | .//a:endCxn")
    ]


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
def test_bind_both_ends_inside_native_groups_even_when_wire_is_behind(
    tmp_path, vertical, reverse
):
    stack = VStack if vertical else HStack
    boxes = stack(_box(Rectangle(), "a"), _box(Ellipse(), "b"), spacing=pt(40))
    keys = ("b", "a") if reverse else ("a", "b")
    (group,) = _export(
        tmp_path, Annotated(boxes, Connector(*keys, layer="background")).grouped()
    )
    wire, box, oval = group.shapes
    ends = [(box.shape_id, 2 if vertical else 3), (oval.shape_id, 0 if vertical else 2)]
    assert _refs(wire) == (ends[::-1] if reverse else ends)


def test_find_the_background_even_when_an_unrelated_shape_coincides(tmp_path):
    composite = Text("X").frame(width=pt(40), height=pt(25)).background(Rectangle())
    source = ZStack(_box(Rectangle(), "other"), composite.key("a"))
    view = HStack(source, _box(Rectangle(), "b"), spacing=pt(40))
    _, background, _, target, wire = _export(
        tmp_path, Annotated(view, Connector("a", "b"))
    )
    assert _refs(wire) == [(background.shape_id, 3), (target.shape_id, 1)]


def test_gap_center_and_ambiguous_backgrounds_preserve_free_ends(tmp_path):
    view = HStack(
        _box(ZStack(Rectangle(), Rectangle()), "a"),
        _box(Rectangle(), "b"),
        spacing=pt(40),
    )
    _, _, target, wire, center, gap = _export(
        tmp_path,
        Annotated(
            view,
            Connector("a", "b"),
            Connector("a", Anchor("b")),
            Connector("a", "b", gap=pt(2)),
        ),
    )
    assert _refs(wire) == [(target.shape_id, 1)]
    assert not _refs(center) and not _refs(gap)
    assert gap.end_x < target.left < center.end_x


@pytest.mark.parametrize("backdrop", [True, False])
def test_wire_can_appear_on_a_later_build_and_replacements_stay_free(
    tmp_path, backdrop
):
    from deckkit.animation import SlideTimeline
    from deckkit.themes import Color

    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            fill = Color("#000000" if step < 2 else "#114466")
            view = HStack(
                _box(
                    ZStack(Rectangle(), Rectangle(fill=fill))
                    if backdrop
                    else Rectangle(fill=fill),
                    "a",
                ),
                _box(Rectangle(), "b"),
                spacing=pt(40),
            )
            return Annotated(view, Connector("a", "b", visible=step > 0))

    shapes = _export(tmp_path, Reveal())
    (wire,) = [s for s in shapes if hasattr(s, "begin_x")]
    (target,) = [s for s in shapes if s.left == wire.end_x]
    assert _refs(wire) == [(target.shape_id, 1)]


def test_connector_cannot_bind_to_children_in_a_different_group(tmp_path):
    view = HStack(
        _box(Rectangle(), "a").grouped(), _box(Rectangle(), "b"), spacing=pt(40)
    )
    _, target, wire = _export(tmp_path, Annotated(view, Connector("a", "b")))
    assert _refs(wire) == [(target.shape_id, 1)]


def test_authored_offsets_and_gaps_survive_sub_emu_rounding(tmp_path):
    from deckkit.geometry import RelativePoint

    view = HStack(_box(Rectangle(), "a"), _box(Rectangle(), "b"), spacing=pt(40))
    _, target, wire, gap = _export(
        tmp_path,
        Annotated(
            view,
            Connector(Anchor("a", RelativePoint.right, offset_x=pt(0.00001)), "b"),
            Connector("a", "b", gap=pt(0.0001)),
        ),
    )
    assert _refs(wire) == [(target.shape_id, 1)]
    assert not _refs(gap)


def test_named_geometry_never_binds_to_a_sibling_at_the_same_site(tmp_path):
    from deckkit.canvas import Rect
    from deckkit.geometry import Bounds, RelativePoint
    from deckkit.views import Canvas

    canvas = Canvas(
        lambda c, s: (
            Rect(Bounds(pt(0), pt(0), pt(20), pt(20)), key="a"),
            Rect(Bounds(pt(25), pt(0), pt(20), pt(20)), key="other"),
            Rect(Bounds(pt(70), pt(0), pt(20), pt(20)), key="b"),
        )
    ).key("plot")
    wire = Connector(
        Anchor.descendant("plot", "a", RelativePoint.right, offset_x=pt(5)),
        Anchor.descendant("plot", "b", RelativePoint.left),
    )
    assert not _refs(_export(tmp_path, Annotated(canvas, wire))[-1])


def test_superseded_straight_wire_does_not_bind_a_group(tmp_path):
    from deckkit.animation import Animation, SlideTimeline, TimelineStep, WithPrevious
    from deckkit.annotations import InlinePath, Label, PathAnchor
    from deckkit.views import State

    class Cutout(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(
                        State(step=1), animation=Animation.discrete(delay=0.5)
                    ),
                    TimelineStep(State(step=2), WithPrevious(0.1)),
                ),
            )

        def body(self, context):
            return Annotated(
                HStack(_box(Rectangle(), "a"), _box(Rectangle(), "b"), spacing=pt(120)),
                Connector("a", "b", key="wire"),
                Label(
                    PathAnchor("wire"),
                    Text("Gap"),
                    placement=InlinePath(),
                    visible=context.state["step"] != 1,
                ),
            )

    shapes = _export(tmp_path, Cutout())
    (group,) = [s for s in shapes if hasattr(s, "shapes")]
    assert not _refs(group)


@pytest.mark.skipif(which("rsvg-convert") is None, reason="librsvg is optional")
@pytest.mark.parametrize("offset", [0, 4])
def test_shadow_images_cannot_receive_or_veto_an_attachment(tmp_path, offset):
    from deckkit.effects import Shadow, ShadowFallback

    def box(w):
        return Rectangle().frame(width=pt(w), height=pt(20))

    a = (
        ZStack(box(20), box(10))
        .shadow(Shadow(pt(0), x=pt(offset)))
        .frame(width=pt(20 + 2 * offset), height=pt(20))
        .key("a")
    )
    view = Annotated(HStack(a, box(20).key("b"), spacing=pt(20)), Connector("a", "b"))
    path = tmp_path / "shadow.pptx"
    Deck([Slide(view)]).write_pptx(path, shadow_fallback=ShadowFallback.RASTERIZE)
    shadow, first, _, last, wire = Presentation(path).slides[0].shapes
    assert hasattr(shadow, "image")
    assert _refs(wire) == ([(first.shape_id, 3)] if not offset else []) + [
        (last.shape_id, 1)
    ]


def test_fractional_site_near_midpoint_is_not_a_cardinal_anchor(tmp_path):
    from deckkit.geometry import RelativePoint

    view = HStack(_box(Rectangle(), "a"), _box(Rectangle(), "b"), spacing=pt(40))
    _, target, wire = _export(
        tmp_path,
        Annotated(
            view,
            Connector(
                Anchor("a", RelativePoint(1, 0.500001)), Anchor("b", RelativePoint.left)
            ),
        ),
    )
    assert _refs(wire) == [(target.shape_id, 1)]
