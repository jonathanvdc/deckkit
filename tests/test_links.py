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
