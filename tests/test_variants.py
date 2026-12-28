import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.animation import SlideTimeline
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.backends import pptx
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import Code, HStack, Rectangle, Slide, Spacer, Text, Variants


def test_changing_variant_keeps_geometry_keys_and_animation_identity(
    compiler, tmp_path
):
    class Demo(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            alternatives = {
                0: Text("short").key("value"),
                1: Text("a wider label").key("value"),
                2: Code("measurement only").type_in().key("value"),
            }
            if step:
                alternatives = dict(reversed(alternatives.items()))
            return HStack(
                Variants(alternatives, selection=step).key("status"),
                Text("neighbor").key("value"),
            )

    slide = compiler.compile_slide(Demo())

    def pair(state):
        current, neighbor = [
            d for d in state.drawable.walk() if isinstance(d, DrawableText)
        ]
        assert not any(
            "reference:" in node.identity for node in state.expanded_tree.walk()
        )
        return current, neighbor

    (a, left), (b, right) = map(pair, slide.states)
    assert a.identity == b.identity
    assert left.bounds == right.bounds
    assert a.text == "short" and b.text == "a wider label"
    assert a.bounds.center.x.points == pytest.approx(b.bounds.center.x.points)

    path = tmp_path / "variants.pptx"
    pptx.render(CompiledDeck((slide,)), path)
    shapes = Presentation(path).slides[0].shapes
    assert {s.text for s in shapes if s.has_text_frame} == {
        "short",
        "a wider label",
        "neighbor",
    }


@pytest.mark.parametrize("selected", ["a", "b"])
def test_only_selected_anchor_follows_aligned_content(compiler, selected):
    choices = {
        "a": Text("a").anchor("term", "a"),
        "b": Code("a long expression").anchor("term", "a long expression"),
    }
    status = Variants(
        choices, selection=selected, alignment=RelativePoint.bottom_right
    ).key("status")
    view = Annotated(
        status,
        Label(
            Anchor.descendant("status", "term", RelativePoint.top_left),
            Rectangle().frame(width=pt(1), height=pt(1)),
            alignment=RelativePoint.top_left,
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    (mark,) = (n for n in nodes if isinstance(n, DrawableRectangle))
    (text,) = (n for n in nodes if isinstance(n, DrawableText))
    assert mark.bounds.x == text.content_bounds.x
    assert mark.bounds.y == text.content_bounds.y


def test_variant_sizing_and_validation(compiler):
    alternatives = {"only": "one"}
    original = Variants(alternatives, selection="only")
    alternatives.clear()
    assert original.selection == "only"
    (text,) = [
        n
        for n in compiler.compile_view(original).drawable.walk()
        if isinstance(n, DrawableText)
    ]
    assert text.text == "one"
    with pytest.raises(TypeError, match="mapping"):
        Variants(["one"], selection=0)
    with pytest.raises(ValueError, match="at least one"):
        Variants({}, selection=0)
    with pytest.raises(ValueError, match="Unknown variant"):
        Variants({0: "ok"}, selection=1)
    with pytest.raises(TypeError, match="string or a View"):
        Variants({"a": "ok", "b": 1}, selection="a")
    with pytest.raises(ValueError, match="width"):
        Variants({0: "ok"}, selection=0, reserve="depth")
    with pytest.raises(TypeError, match="RelativePoint"):
        Variants({0: "ok"}, selection=0, reserve=None, alignment="left")
    with pytest.raises(ValueError, match="Unknown variant"):
        Variants({0: "ok"}, selection=1, reserve=None)


def test_stack_space_is_negotiated_by_the_slot(compiler):
    options = {1: Text("a"), 2: Text("a longer label").flex()}

    def neighbor(selected, flexible):
        status = Variants(options, selection=selected)
        row = HStack(
            status.flex() if flexible else status, Text("neighbor"), Spacer()
        ).frame(width=pt(240))
        return next(
            d.bounds
            for d in compiler.compile_view(row).drawable.walk()
            if isinstance(d, DrawableText) and d.text == "neighbor"
        )

    fixed = neighbor(1, False)
    flexible = neighbor(1, True)
    assert fixed == neighbor(2, False)
    assert flexible == neighbor(2, True)
    assert fixed.x > flexible.x


def test_selected_variant_can_update_variables_while_references_only_measure(compiler):
    from deckkit.variables import Variable

    value = Variable(initial=0)
    options = {
        n: value.set(n, key="count").anchor(value.view().key("number")) for n in (1, 22)
    }
    for n in options:
        scene = compiler.compile_view(Variants(options, selection=n))
        (text,) = (d for d in scene.drawable.walk() if isinstance(d, DrawableText))
        assert text.text == str(n)
        assert len(scene.expanded_tree.children) == 1
        assert len(scene.expanded_tree.layout_children) == 2


@pytest.mark.parametrize(
    "reserve, width, height", [("both", 60, 70), ("width", 60, 20), ("height", 10, 70)]
)
def test_enum_selection_reserves_the_requested_axes(compiler, reserve, width, height):
    from deckkit.animation import StepEnum

    class Phase(StepEnum):
        START = 10
        NEXT = 20

    view = Variants(
        {
            Phase.START: Rectangle().frame(width=pt(10), height=pt(20)),
            Phase.NEXT: Rectangle().frame(width=pt(60), height=pt(70)),
        },
        selection=Phase.START,
        reserve=reserve,
    )
    assert view.selection is Phase.START
    assert view.reserve == reserve
    bounds = compiler.compile_view(view).drawable.children[0].bounds
    assert (bounds.width, bounds.height) == (pt(width), pt(height))


def test_no_reservation_skips_inactive_content_and_preserves_identity(compiler):
    from deckkit.views import CompositeView

    class Unused(CompositeView):
        def body(self, context):
            pytest.fail("inactive variant was expanded")

    options = {
        "short": Text("short").key("value"),
        "long": Text("longer expression").key("value"),
        "unused": Unused(),
    }

    def render(key):
        view = Variants(options, selection=key, reserve=None)
        assert view.reserve is None
        assert not view.references
        scene = compiler.compile_view(HStack(view, Text("Neighbor").key("value")))
        active, neighbor = (
            d for d in scene.drawable.walk() if isinstance(d, DrawableText)
        )
        return active, neighbor

    first, left = render("short")
    second, right = render("long")
    assert first.identity == second.identity
    assert left.identity == right.identity
    assert left.bounds.x < right.bounds.x


def test_only_reserved_alternatives_constrain_font_fitting(compiler):
    options = {"short": Code("x"), "long": Code("xxxxxxxxxx")}

    def size(reserve):
        view = Variants(options, selection="short", reserve=reserve)
        scene = compiler.compile_view(
            view.fit_font([pt(10), pt(20)]).frame(width=pt(80))
        )
        (text,) = (d for d in scene.drawable.walk() if isinstance(d, DrawableText))
        return text.font_size

    assert size("both") == pt(10)
    assert size(None) == pt(20)


def test_reserve_size_and_variants_share_vertical_guides(compiler):
    from deckkit.views import VerticalAlignment

    guide = VerticalAlignment(lambda v: v.height / 2)

    def element(y):
        return (
            Rectangle()
            .frame(width=pt(40), height=pt(20))
            .alignment_guide(guide, lambda _: pt(y))
        )

    versions = {0: element(3), 1: element(15)}
    for index, expected in [(0, 12), (1, 0)]:
        for view in [
            Variants(versions, selection=index, vertical_alignment=guide),
            versions[index].reserve_size(versions[1 - index], vertical_alignment=guide),
        ]:
            scene = compiler.compile_view(view.key("test"), inspect=True)
            assert scene.layout.find(key="test").bounds.height == pt(32)
            rect = next(
                d for d in scene.drawable.walk() if isinstance(d, DrawableRectangle)
            )
            assert rect.bounds.y == pt(expected)
    with pytest.raises(ValueError, match="reserving height"):
        Variants(
            versions, selection=0, reserve="width", vertical_alignment="first_baseline"
        )


def test_reserved_guide_survives_a_child_with_an_implicit_baseline(compiler):
    items = [
        Rectangle().frame(width=pt(12), height=pt(13)),
        Text("tall").font(size=pt(34)),
    ]

    def neighbor(view):
        row = HStack(view, Text("next"), alignment="first_baseline")
        scene = compiler.compile_view(row)
        return next(
            n
            for n in scene.drawable.walk()
            if isinstance(n, DrawableText) and n.text == "next"
        ).bounds

    results = [
        neighbor(
            Variants(
                dict(enumerate(items)), selection=i, vertical_alignment="first_baseline"
            )
        )
        for i in range(2)
    ]
    assert results[0] == results[1]
    assert results[0] == neighbor(
        items[0].reserve_size(items[1], vertical_alignment="first_baseline")
    )
