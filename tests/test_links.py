import pytest

from deckkit import Deck, Section
from deckkit.drawables import DrawableText
from deckkit.views import Slide, Text, VStack


def linked_deck():
    return Deck(
        [
            Slide(
                VStack(Text("Open details"), Text("Last").link_to("end")).link_to(
                    section="details", tooltip="Show details"
                )
            ).key("intro"),
            Section(
                "Details",
                [Slide(Text("Back").link_to("intro")), Slide("End").key("end")],
                key="details",
            ),
        ]
    )


def test_links_inherit_and_resolve_by_key_against_final_order():
    deck = linked_deck().compile()
    links = [
        n.metadata.link
        for n in deck.slide(1).initial.drawable.walk()
        if isinstance(n, DrawableText)
    ]
    assert [link.resolve(deck.outline).number for link in links] == [2, 3]
    assert [link.tooltip for link in links] == ["Show details", None]
    assert [link.resolve(linked_deck()[::-1].outline).number for link in links] == [
        1,
        1,
    ]


def test_invalid_targets_do_not_turn_into_numeric_links():
    for params in ({}, {"slide": 1}, {"slide": " "}, {"slide": "a", "section": "b"}):
        with pytest.raises(ValueError):
            Text("go").link_to(**params)


def test_native_jumps_follow_forward_backward_and_section_targets(tmp_path):
    from pptx import Presentation

    path = tmp_path / "links.pptx"
    linked_deck().write_pptx(path)
    prs = Presentation(path)
    one, two, three = prs.slides
    first, second = one.shapes
    assert first.click_action.target_slide == two
    assert first.click_action._hlink.get("tooltip") == "Show details"
    assert second.click_action.target_slide == three
    assert two.shapes[0].click_action.target_slide == one
    assert three.shapes[0].click_action.target_slide is None


def test_missing_links_report_the_source_and_target_on_export(tmp_path):
    deck = Deck([Slide(Text("More").link_to("absent")).key("home")])
    with pytest.raises(ValueError, match="Slide 1 .*home.*absent"):
        deck.write_pptx(tmp_path / "missing.pptx")


def test_changing_only_the_target_across_builds_gets_a_new_click_action(tmp_path):
    from pptx import Presentation

    from deckkit.animation import SlideTimeline

    class Next(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return Text("Details").link_to("two" if context.state["step"] else "one")

    deck = Deck([Next(), Slide("first").key("one"), Slide("second").key("two")])
    path = tmp_path / "switch.pptx"
    deck.write_pptx(path)
    intro, one, two = Presentation(path).slides
    assert [s.click_action.target_slide for s in intro.shapes] == [one, two]
    assert intro._element.xpath("./p:timing")


def test_svg_series_links_point_to_opening_files_and_standalone_files_are_portable(
    tmp_path,
):
    from xml.etree import ElementTree as ET

    deck = linked_deck()
    first, _, last = deck.write_svgs(tmp_path / "preview", all_states=True)
    jumps = ET.parse(first).findall(".//{*}a")
    assert [e.get("href") for e in jumps] == ["slide-02-state-00.svg", last.name]
    assert jumps[0].find("{*}title").text == "Show details"
    single = deck.write_svg(tmp_path / "standalone.svg")
    assert not ET.parse(single).findall(".//{*}a")


def test_link_changes_respect_superseded_artwork(tmp_path):
    from pptx import Presentation

    from deckkit.animation import (
        Animation,
        OnAdvance,
        SlideTimeline,
        TimelineStep,
        WithPrevious,
    )
    from deckkit.views import State

    class Superseded(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(State(step=1), OnAdvance()),
                    TimelineStep(State(step=2), WithPrevious()),
                ),
            )

        def body(self, context):
            i = context.state["step"]
            return (
                Text("never" if i == 1 else "keep")
                .animation(Animation.discrete(delay=0.5 if i == 1 else 0))
                .link_to("b" if i else "a")
            )

    path = tmp_path / "skip.pptx"
    Deck([Superseded(), Slide("A").key("a"), Slide("B").key("b")]).write_pptx(path)
    intro, a, b = Presentation(path).slides
    assert [(s.text, s.click_action.target_slide) for s in intro.shapes] == [
        ("keep", a),
        ("keep", b),
    ]


def test_move_and_retarget_finishes_native_motion_before_swapping_actions(tmp_path):
    from pptx import Presentation

    from deckkit.animation import Animation, SlideTimeline
    from deckkit.units import pt

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return (
                Text("More")
                .offset(x=pt(100 * step))
                .link_to("b" if step else "a")
                .animation(Animation.smooth(delay=0.125))
            )

    path = tmp_path / "move.pptx"
    Deck([Moving(), Slide("A").key("a"), Slide("B").key("b")]).write_pptx(path)
    intro, a, b = Presentation(path).slides
    assert [s.click_action.target_slide for s in intro.shapes] == [a, b]
    xml = intro._element
    assert xml.xpath(".//p:animMotion/p:cBhvr/p:cTn/@dur") == ["400"]
    assert "125" in xml.xpath(".//p:cond/@delay")
    assert "525" in xml.xpath(".//p:cond/@delay")


def test_local_slot_can_replace_text_and_change_the_action_at_once(tmp_path):
    from pptx import Presentation

    from deckkit.animation import (
        Endpoint,
        LocalAnimation,
        LocalStep,
        SetSlot,
        SlideTimeline,
    )
    from deckkit.views import BuildAnimatedView, BuildSlot

    class Step(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            step = self.build_state(context)
            return BuildSlot("msg", Text(str(step))).link_to("b" if step else "a")

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((SetSlot("msg", Endpoint.AFTER),)),))

    path = tmp_path / "local.pptx"
    Deck([Step(), Slide("A").key("a"), Slide("B").key("b")]).write_pptx(path)
    intro, a, b = Presentation(path).slides
    assert [(s.text, s.click_action.target_slide) for s in intro.shapes] == [
        ("0", a),
        ("1", b),
    ]


def test_native_shadow_group_links_every_leaf(tmp_path):
    from pptx import Presentation

    from deckkit.effects import Shadow
    from deckkit.themes import Color
    from deckkit.units import pt
    from deckkit.views import TextLine

    highlight = (
        Text(TextLine("More", background_style=Color("#FFEBAA")))
        .shadow(Shadow.drop(radius=pt(4)))
        .link_to("a")
    )
    path = tmp_path / "group.pptx"
    Deck([Slide(highlight), Slide("A").key("a")]).write_pptx(path)
    intro, a = Presentation(path).slides
    assert [s.click_action.target_slide for s in intro.shapes[0].shapes] == [a, a]


@pytest.mark.parametrize("mode", ["shapes", "native"])
def test_table_links_cover_cell_fills_and_rules(tmp_path, mode):
    from pptx import Presentation

    from deckkit.views.semantic import Table, TableColumn

    table = Table(
        ["A"], columns=[TableColumn("Group", lambda v: v)], pptx=mode
    ).link_to("a")
    path = tmp_path / "table.pptx"
    deck = Deck([Slide(table), Slide("A").key("a")])
    deck.write_pptx(path)
    intro, a = Presentation(path).slides
    assert len(intro.shapes) > 0
    assert all(s.click_action.target_slide == a for s in intro.shapes)


def test_optional_links_in_an_excerpt_do_not_create_broken_actions(tmp_path):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    deck = Deck(
        [
            Slide(Text("intro").link_to("other", optional=True, tooltip="More")),
            Slide("Details").key("other"),
        ]
    )
    for part, enabled in [(deck, True), (deck[:1], False)]:
        path = tmp_path / "test.pptx"
        part.write_pptx(path)
        action = Presentation(path).slides[0].shapes[0].click_action
        assert (action.target_slide is not None) == enabled
        file = part.write_svgs(tmp_path)[0]
        assert bool(ET.parse(file).findall(".//{*}a")) == enabled
    with pytest.raises(ValueError, match="tooltip"):
        Text("More").link_to("details", tooltip="a\x00b")


def test_superseded_group_motion_does_not_create_a_group_action(tmp_path):
    from pptx import Presentation

    from deckkit.animation import (
        Animation,
        Endpoint,
        LocalAnimation,
        LocalStep,
        OnAdvance,
        SetSlot,
        SlideTimeline,
        TimelineStep,
        WithPrevious,
    )
    from deckkit.units import pt
    from deckkit.views import BuildAnimatedView, BuildSlot, State
    from deckkit.views.composite_view import CompositeView

    class Label(CompositeView, BuildAnimatedView[int]):
        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            return BuildSlot("msg", Text("Details"))

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((SetSlot("msg", Endpoint.AFTER),)),))

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(State(step=1), OnAdvance()),
                    TimelineStep(State(step=2), WithPrevious()),
                ),
            )

        def body(self, context):
            i = context.state["step"]
            return (
                Label()
                .link_to("b" if i else "a")
                .offset(x=pt(100 if i == 1 else 0))
                .animation(Animation.smooth(delay=0.5 if i == 1 else 0))
            )

    path = tmp_path / "skip-motion.pptx"
    Deck([Moving(), Slide("A").key("a"), Slide("B").key("b")]).write_pptx(path)
    intro = Presentation(path).slides[0]
    assert not intro.element.xpath(".//p:animMotion")
    assert len(intro.element.xpath(".//a:hlinkClick")) == 2


def test_transparent_elements_do_not_intercept_visible_links(tmp_path):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    from deckkit.views import ZStack

    deck = Deck(
        [
            Slide(ZStack(Text("go").link_to("a"), Text("go").link_to("b").opacity(0))),
            Slide("A").key("a"),
            Slide("B").key("b"),
        ]
    )
    path = tmp_path / "see-through.pptx"
    deck.write_pptx(path)
    intro, a, _ = Presentation(path).slides
    assert [s.click_action.target_slide for s in intro.shapes] == [a, None]
    svg = ET.parse(deck.write_svgs(tmp_path)[0])
    assert len(svg.findall(".//{*}a")) == 1
    assert svg.find(".//*[@pointer-events='none']") is not None
