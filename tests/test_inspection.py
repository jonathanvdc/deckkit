from dataclasses import FrozenInstanceError

import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.backends import svg
from deckkit.geometry import Bounds
from deckkit.inspection import LayoutSnapshot
from deckkit.layout import ChildRole, ProposedSize
from deckkit.units import pt
from deckkit.views import Code, HStack, Rectangle, Slide, Text, Variants, ViewThatFits


class Reveal(Slide):
    def timeline(self):
        return SlideTimeline.steps(2)

    def body(self, context):
        return HStack(Text("Now").key("label")).hidden(when=context.state["step"] == 0)


def test_snapshots_are_opt_in_and_do_not_change_compilation(compiler):
    deck = Deck([Reveal()])
    normal = deck.compile()
    inspected = deck.compile(inspect=True)
    for a, b in zip(normal.slides[0].states, inspected.slides[0].states):
        assert a.layout is None
        assert isinstance(b.layout, LayoutSnapshot)
        assert svg.render(a.drawable) == svg.render(b.drawable)
        assert compiler.changes(a, b) == ()
    slide = compiler.compile_slide(Reveal(), inspect=True)
    assert [list(s.layout.walk())[-1].visible for s in slide.states] == [False, True]
    assert all(s.layout is None for s in compiler.compile_slide(Reveal()).states)
    assert compiler.compile_view(Text("x")).layout is None


def test_snapshot_records_final_placements_only(compiler):
    view = ViewThatFits(
        Rectangle().frame(width=pt(200)).key("rejected"),
        Variants(
            {"a": Text("A").key("value"), "b": Text("B").key("reference")},
            selection="a",
        ).key("chosen"),
        "fallback",
    ).frame(width=pt(90))
    snapshot = compiler.compile_view(view, inspect=True).layout
    assert snapshot.canvas == Bounds(pt(0), pt(0), pt(960), pt(540))
    assert snapshot.root.proposal == ProposedSize(pt(960), pt(540))
    nodes = [n for n in snapshot.walk() if n.key]
    assert [n.key for n in nodes] == ["chosen", "value"]
    assert nodes[0].role is ChildRole.ALTERNATIVE
    assert nodes[0].proposal.width == pt(90)
    with pytest.raises(FrozenInstanceError):
        nodes[0].key = "changed"


def test_measurement_probes_unchanged_and_no_handles_retained(compiler, monkeypatch):
    import gc
    import weakref

    from deckkit.layout import _Child
    from deckkit.layouts.primitives import TextLayout

    calls = []
    handles = []
    measure = TextLayout.measure
    place = _Child.place

    def count(self, proposal, children, context):
        calls.append(proposal)
        return measure(self, proposal, children, context)

    def remember(self, *args, **kwargs):
        handles.append(weakref.ref(self))
        return place(self, *args, **kwargs)

    monkeypatch.setattr(TextLayout, "measure", count)
    monkeypatch.setattr(_Child, "place", remember)
    view = (
        Code("long expression")
        .fit_font(minimum=pt(9), maximum=pt(24))
        .frame(width=pt(130))
    )
    compiler.compile_view(view)
    expected = calls[:]
    calls.clear()
    scene = compiler.compile_view(view, inspect=True)
    assert len(expected) > 1 and calls == expected
    gc.collect()
    assert scene.layout and handles and all(handle() is None for handle in handles)
