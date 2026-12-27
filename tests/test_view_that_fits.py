import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.layout import LayoutOverflow
from deckkit.units import pt
from deckkit.variables import Counter
from deckkit.views import (
    Code,
    Grid,
    GridRow,
    HStack,
    Rectangle,
    Text,
    ViewThatFits,
    VStack,
)


def texts(compiled):
    return [d for d in compiled.drawable.walk() if isinstance(d, DrawableText)]


@pytest.mark.parametrize(("width", "horizontal"), [(200, True), (120, False)])
def test_prefers_first_fitting_composition(compiler, width, horizontal):
    a = Text("one").frame(width=pt(80))
    b = Text("two").frame(width=pt(80))
    choice = ViewThatFits(HStack(a, b), VStack(a, b), "fallback")
    first, second = texts(compiler.compile_view(choice.frame(width=pt(width))))
    assert (first.bounds.y == second.bounds.y) == horizontal


def test_handles_unbounded_width_height_and_last_resort(compiler):
    wide = Text("wide").frame(width=pt(1000), height=pt(60))
    choice = ViewThatFits(wide, "short")
    assert texts(compiler.compile_view(HStack(choice)))[0].text == "wide"
    assert (
        texts(compiler.compile_view(HStack(choice).frame(height=pt(45))))[0].text
        == "short"
    )
    assert (
        texts(compiler.compile_view(choice.frame(width=pt(1), height=pt(1))))[0].text
        == "short"
    )


def test_considers_minimum_font_and_nested_frame_overflow(compiler):
    fitted = Code("this is too long").fit_font(minimum=pt(10), maximum=pt(40))
    for panel, expected in ((200, "this is too long"), (40, "x")):
        choice = ViewThatFits(fitted.frame(width=pt(panel)), Code("x"))
        assert texts(compiler.compile_view(choice))[0].text == expected


def test_skips_layout_overflow_unless_final_candidate(compiler):
    grid = Grid(GridRow(Rectangle().frame(width=pt(75))), columns=(pt(30),))
    assert texts(compiler.compile_view(ViewThatFits(grid, "ok")))[0].text == "ok"
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(ViewThatFits(grid))


def test_only_chosen_alternative_is_reconciled_and_exports_anchors(compiler):
    def option(s):
        return Code(s).anchor("term", s).key("same")

    choice = ViewThatFits(
        option("a long expression"), ViewThatFits(option("x"), option("y"))
    ).key("choice")
    view = Annotated(
        choice.frame(width=pt(60)),
        Label(
            Anchor.descendant("choice", "term", RelativePoint.top_left),
            Rectangle().frame(width=pt(1), height=pt(1)),
            alignment=RelativePoint.top_left,
        ),
    )
    compiled = compiler.compile_view(view)
    (text,) = texts(compiled)
    assert text.text == "x"
    (mark,) = (d for d in compiled.drawable.walk() if isinstance(d, DrawableRectangle))
    assert mark.bounds.x == text.content_bounds.x
    assert mark.bounds.y == text.content_bounds.y
    assert (
        sum(node.metadata.key == "same" for node in compiled.expanded_tree.walk()) == 1
    )


def test_occurrences_belong_to_the_wrapper(compiler):
    counter = Counter()
    chosen = counter.occurrence("chosen")
    view = chosen.anchor(ViewThatFits(chosen.label(), Text("other")))
    assert [
        d.text for d in texts(compiler.compile_view(VStack(view, counter.view())))
    ] == ["1", "1"]


def test_requires_at_least_one_valid_alternative():
    with pytest.raises(ValueError, match="at least one"):
        ViewThatFits()
    with pytest.raises(TypeError, match="Alternative"):
        ViewThatFits("a", None)


def test_decorations_do_not_veto_primary_content(compiler):
    for layer in ("background", "overlay"):
        v = getattr(Text("yes"), layer)(Text("decoration").frame(width=pt(1)))
        assert "yes" in [
            d.text for d in texts(compiler.compile_view(ViewThatFits(v, "no")))
        ]
    annotated = Annotated(
        Text("yes").anchor("term", "yes").key("main"),
        Label(
            Anchor.descendant("main", "term", RelativePoint.right),
            Rectangle().frame(width=pt(600), height=pt(10)),
        ),
    )
    choice = ViewThatFits(annotated, "no").frame(width=pt(100))
    assert texts(compiler.compile_view(choice))[0].text == "yes"


def test_position_checks_allocated_region_but_offset_is_visual(compiler):
    box = Text("ok")
    for v, expected in (
        (box.position(x=pt(98), y=pt(30)), "no"),
        (box.offset(x=pt(98)), "ok"),
    ):
        choice = ViewThatFits(v, "no").frame(width=pt(100), height=pt(60))
        assert texts(compiler.compile_view(choice))[0].text == expected


def test_hidden_choice_is_selected_and_can_be_measured_again(compiler):
    view = ViewThatFits(Code("preferred"), Code("x"))
    hidden = compiler.compile_view(view.hidden())
    assert not texts(hidden)
    assert len(hidden.expanded_tree.children) == 1
    assert len(hidden.expanded_tree.layout_children) == 2
    narrow = compiler.layout_engine.layout_result(hidden.expanded_tree, pt(30), pt(100))
    assert narrow.expanded_tree.children == hidden.expanded_tree.layout_children[1:]
    assert len(narrow.expanded_tree.layout_children) == 2


def test_choice_and_reserved_references_share_the_layout_protocol(compiler):
    from deckkit.views import SlideNumber, Variants

    def option(label):
        return ViewThatFits(Code("long expression").key("item"), label.key("item"))

    view = Variants(
        {"current": option(SlideNumber()), "reference": option(Text("ref"))},
        selection="current",
    ).frame(width=pt(80))
    compiled = compiler.compile_view(view, slide_number=5)
    assert [d.text for d in texts(compiled)] == ["5"]
    assert sum(n.metadata.key == "item" for n in compiled.expanded_tree.walk()) == 1


@pytest.mark.parametrize(
    ("measurement", "expected"), [("proposed", "one two three"), ("ideal", "short")]
)
def test_ideal_width_prefers_short_title_to_wrapping(compiler, measurement, expected):
    choice = ViewThatFits(
        "one two three", "short", axes="width", measurement=measurement
    )
    assert texts(compiler.compile_view(choice.frame(width=pt(80))))[0].text == expected


def test_ideal_height_preserves_wrapping_width(compiler):
    choice = ViewThatFits("one two three", "short", axes="height", measurement="ideal")
    assert (
        texts(compiler.compile_view(choice.frame(width=pt(80), height=pt(40))))[0].text
        == "short"
    )


@pytest.mark.parametrize(
    ("axes", "expected"), [("height", "yes"), ("width", "no"), ("both", "no")]
)
def test_checks_selected_axes_inside_fixed_frames(compiler, axes, expected):
    choice = ViewThatFits(Code("yes").frame(width=pt(2)), "no", axes=axes)
    assert texts(compiler.compile_view(choice))[0].text == expected


def test_ideal_probe_does_not_replace_final_allocation(compiler):
    from deckkit.views import unbounded

    primary = Text("ok").frame(max_width=unbounded).background(Rectangle())
    view = ViewThatFits(primary, "other", measurement="ideal").frame(width=pt(250))
    (background,) = (
        d
        for d in compiler.compile_view(view).drawable.walk()
        if isinstance(d, DrawableRectangle)
    )
    assert background.bounds.width == pt(250)
    with pytest.raises(ValueError, match="axes"):
        ViewThatFits("a", axes="only")
    with pytest.raises(ValueError, match="measurement"):
        ViewThatFits("a", measurement="natural")


@pytest.mark.parametrize("index", [0, 1])
def test_rejects_updates_in_every_adaptive_candidate(compiler, index):
    entry = Counter().occurrence("figure")
    views = [Text("one"), Text("two")]
    views[index] = VStack(entry.anchor(entry.label()))
    with pytest.raises(ValueError, match="figure.*ViewThatFits wrapper"):
        compiler.compile_view(ViewThatFits(*views))


def test_layout_preserves_ordinary_children_and_all_active_alternatives(compiler):
    from deckkit.layout import ChildRole, LayoutPlan
    from deckkit.views import LayoutView

    class Menu(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            title, ref, one, _unused, two = children
            assert title.occurrence.role is ChildRole.CONTENT
            assert ref.occurrence.role is ChildRole.REFERENCE
            assert one.occurrence.role is ChildRole.ALTERNATIVE
            return LayoutPlan.box(
                pt(200),
                pt(120),
                tuple(
                    c.measure(proposal).place(y=pt(i * 40))
                    for i, c in enumerate((title, two, one))
                ),
            )

    menu = Menu(
        Text("title"),
        references=(Text("reference"),),
        alternatives=(Text("one"), Text("unused"), Text("two")),
    )
    compiled = compiler.compile_view(menu)
    assert [n.text for n in compiled.expanded_tree.children] == ["title", "two", "one"]
    assert len(compiled.expanded_tree.layout_children) == 5
    assert [d.text for d in texts(compiled)] == ["title", "two", "one"]


def _annotated(alignment):
    return Annotated(
        Text("yes").anchor("term", "yes").key("main"),
        Label(
            Anchor.descendant("main", "term", RelativePoint.center),
            Rectangle().frame(width=pt(600), height=pt(10)),
            alignment=alignment,
        ),
    )


@pytest.mark.parametrize("alignment", [RelativePoint.left, RelativePoint.right])
def test_fitting_keeps_primary_centered_despite_asymmetric_annotation(
    compiler, alignment
):
    choice = ViewThatFits(_annotated(alignment), "no").frame(width=pt(100))
    (text,) = texts(compiler.compile_view(choice))
    assert text.text == "yes"
    assert text.bounds.center.x.points == pytest.approx(50)


@pytest.mark.parametrize(
    "wrap",
    [
        lambda v: v.padding(pt(0)),
        lambda v: v.padding(pt(8)),
        lambda v: v.offset(x=pt(0)),
        lambda v: VStack(v),
        lambda v: HStack(v),
        lambda v: v.rotation(0),
        lambda v: v.frame(min_width=pt(0)),
        lambda v: v.reserve_size("abc"),
        lambda v: Grid(GridRow(v), columns=(pt(100),)),
    ],
)
def test_wrappers_preserve_fitting_origin(compiler, wrap):
    choice = ViewThatFits(wrap(_annotated(RelativePoint.right)), "no").frame(
        width=pt(100)
    )
    (text,) = texts(compiler.compile_view(choice))
    assert text.text == "yes"
    assert text.bounds.x >= pt(0)
    assert text.bounds.x + text.bounds.width <= pt(100)


@pytest.mark.parametrize("axis", ["x", "y"])
def test_frame_aligns_required_content_protruding_from_its_allocation(compiler, axis):
    from deckkit.drawables import DrawableRectangle
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView

    class Overhang(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            patch = children[0].measure(proposal).place(**{axis: pt(-20)})
            return LayoutPlan.box(
                pt(10), pt(10), (patch,), fitting_bounds=patch.projected
            )

    required = Overhang(Rectangle().frame(width=pt(30), height=pt(30)))
    primary = required.frame(width=pt(30), height=pt(30))
    nodes = compiler.compile_view(ViewThatFits(primary, "fallback")).drawable.walk()
    rect = next(n for n in nodes if isinstance(n, DrawableRectangle))
    assert rect.bounds.x == rect.bounds.y == pt(0)
