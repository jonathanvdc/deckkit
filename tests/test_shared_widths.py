import pytest

from deckkit import Deck
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import FontSizeGroup, HStack, SharedWidthGroup, Slide, Text, VStack


def test_shared_width_aligns_across_independent_rows_and_forwards_anchors():
    group = SharedWidthGroup()

    def row(term, align):
        title = (
            Text(term)
            .anchor("word", term)
            .shared_width(group, alignment=align)
            .key(term)
        )
        return HStack(title, Text("Definition"), spacing=pt(10))

    rows = VStack(row("a", "leading"), row("longest", "center"), row("z", "trailing"))
    layout = Deck([Slide(rows)]).inspect().slide(1).state().layout
    left, center, right = [layout.find(key=k) for k in ("a", "longest", "z")]
    assert left.bounds.width == center.bounds.width == right.bounds.width
    assert left.anchor("word").bounds.x == left.bounds.x
    assert (
        right.anchor("word").bounds.point_at(RelativePoint.right).x
        == right.bounds.x + right.bounds.width
    )


def test_shared_width_remeasures_each_font_candidate_and_each_slide():
    group = SharedWidthGroup()

    def panel(name, label):
        return Text(label).fit_font().shared_width(group).key(name)

    pair = HStack(panel("a", "abcdefgh"), panel("b", "x"), spacing=pt(0))
    small = FontSizeGroup(pair, sizes=[pt(14), pt(30)]).frame(width=pt(140))
    large = FontSizeGroup(panel("b", "x"), sizes=[pt(14), pt(30)])
    first, second = Deck([Slide(small), Slide(large)]).inspect().scenes()
    assert (
        first.layout.find(key="a").bounds.width
        == first.layout.find(key="b").bounds.width
    )
    assert first.layout.find(key="b").font_samples()[0].size == pt(14)
    assert second.layout.find(key="b").font_samples()[0].size == pt(30)
    assert (
        second.layout.find(key="b").bounds.width
        < first.layout.find(key="b").bounds.width
    )


def test_shared_width_invalid_inputs():
    with pytest.raises(TypeError, match="SharedWidthGroup"):
        Text("hi").shared_width("group")
    with pytest.raises(ValueError, match="alignment"):
        Text("hi").shared_width(SharedWidthGroup(), alignment="invalid")


def test_shared_width_proposes_the_group_width_and_preserves_flexible_height():
    from deckkit.views import Rectangle

    group = SharedWidthGroup()
    pair = VStack(
        Rectangle().key("fill").flex().shared_width(group),
        Rectangle().frame(width=pt(30)).shared_width(group).flex(),
        spacing=pt(0),
    ).frame(height=pt(300))
    layout = Deck([Slide(pair)]).inspect().slide(1).state().layout
    box = layout.find(key="fill").bounds
    assert box.width == pt(30)
    assert box.height == pt(150)


@pytest.mark.parametrize("trace", [True, False])
@pytest.mark.parametrize("nested", [True, False])
def test_shared_width_requires_one_effective_sizing_environment(trace, nested):
    group = SharedWidthGroup()
    a = Text("longest").fit_font().shared_width(group)
    b = Text("b")
    right = (
        FontSizeGroup(b.fit_font().shared_width(group), sizes=[pt(9), pt(10)])
        if nested
        else b.shared_width(group)
    )
    pair = VStack(FontSizeGroup(a, sizes=[pt(12), pt(16)]), right)
    with pytest.raises(ValueError, match="SharedWidthGroup"):
        Deck([Slide(pair)]).inspect(trace=trace)


def test_independent_searches_may_select_the_same_effective_shared_width():
    group = SharedWidthGroup()
    panels = VStack(
        FontSizeGroup(
            Text("abc").fit_font().shared_width(group), sizes=[pt(12), pt(16)]
        ),
        FontSizeGroup(
            Text("b").fit_font().shared_width(group), sizes=[pt(16), pt(21)]
        ).frame(width=pt(29)),
    )
    layout = Deck([Slide(panels)]).inspect().slide(1).state().layout
    assert [f.size for f in layout.font_samples()] == [pt(16), pt(16)]


@pytest.mark.parametrize("reserve", [True, False])
def test_adaptive_choices_only_share_widths_when_the_group_is_reused(reserve):
    from deckkit.views import ViewThatFits

    first = SharedWidthGroup()
    second = first if reserve else SharedWidthGroup()
    choice = ViewThatFits(
        Text("A long unwrapped heading").shared_width(first),
        Text("OK").shared_width(second).key("short"),
    ).frame(width=pt(80))
    layout = Deck([Slide(choice)]).inspect().slide(1).state().layout
    assert (layout.find(key="short").bounds.width > pt(80)) is reserve


def test_conflicting_font_modifier_order_identifies_both_placements():
    group = SharedWidthGroup()
    content = VStack(
        Text("the widest string").shared_width(group).key("wide").fit_font(),
        Text("x").fit_font().shared_width(group).key("short"),
    )
    with pytest.raises(ValueError, match="fit_font") as caught:
        Deck([Slide(FontSizeGroup(content, sizes=[pt(12), pt(18)]))]).inspect()
    message = str(caught.value)
    assert "wide" in message and "short" in message
