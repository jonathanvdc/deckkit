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
