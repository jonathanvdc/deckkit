import pytest

from deckkit import Deck
from deckkit.views import Slide, Text, VStack


def test_group_labels_are_independent_of_keys_and_build_identity(tmp_path):
    from pptx import Presentation

    from deckkit.backends import svg

    pair = VStack(Text("Revenue"), Text("Margin")).key("stats")
    deck = Deck([Slide(pair.grouped("Quarterly results"))])
    compiled = deck.compile()
    plain = Deck([Slide(pair)]).compile()
    assert [d.identity for d in compiled.slide(1).initial.drawable.walk()] == [
        d.identity for d in plain.slide(1).initial.drawable.walk()
    ]
    assert 'data-deckkit-name="Quarterly results"' in svg.render(
        compiled.slide(1).initial.drawable
    )
    path = tmp_path / "groups.pptx"
    deck.write_pptx(path)
    group = Presentation(path).slides[0].shapes[0]
    assert group.name == "Quarterly results"
    assert [s.text for s in group.shapes] == ["Revenue", "Margin"]
    with pytest.raises(ValueError, match="object name"):
        pair.grouped(" ")
