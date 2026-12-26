"""Build comparisons operate on final placements in one logical slide."""

import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.views import HStack, Slide, Text, VStack


def builds(*views):
    class Example(Slide):
        def timeline(self):
            return SlideTimeline.steps(len(views))

        def body(self, context):
            return views[context.state["step"]]

    return Deck([Example()]).inspect().slide(1)


def test_shared_index_tracks_actual_parent_of_keyed_occurrences(compiler):
    child = Text("hello").key("label")
    views = [VStack(HStack(child), HStack()), VStack(HStack(), HStack(child))]
    first, second = [compiler.compile_view(v, inspect=True) for v in views]
    before = first.layout.find(key="label")
    after = second.layout.lookup(before.identity)
    assert first.layout.parent(first.layout.root) is None
    left = first.layout.parent(before)
    right = second.layout.parent(after)
    assert left.identity != right.identity
    with pytest.raises(ValueError, match="selected scene"):
        second.layout.parent(before)
    (change,) = [c for c in compiler.changes(first, second) if c.kind == "reparent"]
    assert (change.before, change.after) == (str(left.identity), str(right.identity))


def test_reconciliation_matches_by_type_even_for_same_serialized_name(compiler):
    def make_type():
        class Label(Text):
            pass

        return Label

    before, after = [
        compiler.compile_view(make_type()("hello").key("same")) for _ in range(2)
    ]
    assert {change.kind for change in compiler.changes(before, after)} == {
        "insert",
        "remove",
    }
