"""Inspection must observe the existing layout pass without repeating measurements."""

import gc
import weakref
from dataclasses import FrozenInstanceError

import pytest

from deckkit import Deck
from deckkit.backends import svg
from deckkit.layout import ChildRole, LayoutPlan, Placement, ProposedSize
from deckkit.units import pt
from deckkit.views import LayoutView, Rectangle, Slide, Text, ViewThatFits


def test_tracing_is_per_build_opt_in_and_detached(compiler):
    calls = []
    handles = []

    class Policy:
        def measure(self, proposal, children, context):
            calls.append(proposal)
            (child,) = children
            handles.append(weakref.ref(child))
            child.measure(ProposedSize())
            a = child.measure(proposal)
            assert a is child.measure(proposal)
            return LayoutPlan.wrapping(Placement(child, a))

    class Probe(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = Probe(Text("memoized").key("label"))
    plain = compiler.compile_view(view, inspect=True)
    assert plain.inspect().trace is None
    scene = compiler.compile_view(view, trace=True).inspect()
    assert len(calls) == 2
    assert svg.render(plain.drawable) == svg.render(scene.drawing.root)
    trace = scene.trace
    root = scene.layout.root.measurement
    ideal, actual, hit = trace.children(root)
    assert trace.find_all(key="label") == (ideal, actual, hit)
    assert scene.layout.find(key="label").measurement is actual
    assert ideal.proposal == ProposedSize()
    assert trace.find(cache_hit=True).cached_from == actual.index
    assert hit.geometry == actual.geometry and not trace.children(hit)
    with pytest.raises(FrozenInstanceError):
        actual.index = 99
    gc.collect()
    assert all(ref() is None for ref in handles)
    assert compiler.compile_view(view).layout is None
    assert compiler.compile_view(view, inspect=True).inspect().trace is None


def test_rejected_attempts_are_queryable_outside_placed_tree():
    trial = ViewThatFits(
        Rectangle().frame(width=pt(120)).key("wide"),
        Text("short").key("small"),
        axes="width",
    ).frame(width=pt(80))
    report = Deck([Slide(trial), Slide(trial)]).inspect(trace=True)
    first, second = report.scenes()
    assert not first.layout.find_all(key="wide")
    wide = first.trace.find(key="wide", role=ChildRole.ALTERNATIVE)
    assert wide.geometry.bounds.width == pt(120)
    assert first.trace.find(key="small").index > wide.index
    with pytest.raises(ValueError, match="belong"):
        second.trace.children(wide)
