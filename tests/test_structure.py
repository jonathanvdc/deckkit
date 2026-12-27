import pytest

from deckkit import Deck
from deckkit.views import Slide


def test_keys_do_not_depend_on_slide_order_or_labels():
    first, last = Slide("A").key("start"), Slide("B").key("1")
    deck = Deck([first, last])
    assert deck.slide(1) is first
    assert deck.slide("1") is last
    assert deck[::-1].slide("start") is first
    assert deck[::-1].outline.slide("start").number == 2
    with pytest.raises(KeyError, match="missing"):
        deck[:1].slide("missing")


def test_slide_keys_must_be_nonempty_and_unique():
    with pytest.raises(ValueError, match="nonempty"):
        Deck([Slide("title").key("  ")])
    with pytest.raises(ValueError, match="Duplicate slide key"):
        Deck([Slide("a").key(1), Slide("b").key("1")])
