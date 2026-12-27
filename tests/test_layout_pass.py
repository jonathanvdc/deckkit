"""Lifetime and dependency boundaries of a measurement pass."""

import pytest

from deckkit.layout import (
    LayoutDependencies,
    LayoutPlan,
    SharedWidth,
    SharedWidthGroup,
)
from deckkit.units import pt
from deckkit.views import LayoutView, Rectangle, VStack


class Policy(LayoutView):
    def resolve_layout(self, lookup):
        return self


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_child_and_width_queries_expire_together_on_exit(compiler, trace, fail):
    group = SharedWidthGroup()
    calls = []

    class Member(Policy):
        def relationships(self, children):
            return (SharedWidth(group, children[0]),)

        def measure(self, proposal, children, context):
            (child,) = children
            calls.extend(
                (lambda: child.measure(proposal), lambda: context.shared_width(group))
            )
            width = context.shared_width(group)
            if fail:
                raise ValueError("stop here")
            return LayoutPlan.box(width, pt(10))

    view = Member(Rectangle().frame(width=pt(40), height=pt(10)))
    if fail:
        with pytest.raises(ValueError, match="stop here"):
            compiler.compile_view(view, trace=trace)
    else:
        scene = compiler.compile_view(view, trace=trace)
        if trace:
            assert sum(r.parent is None for r in scene.layout.trace.walk()) == 1
    for call in calls:
        with pytest.raises(RuntimeError, match="active layout pass"):
            call()


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("declare_other", [False, True])
def test_width_read_requires_a_relationship_on_the_reader(
    compiler, trace, declare_other
):
    group = SharedWidthGroup()
    other = SharedWidthGroup()

    class Member(Policy):
        def relationships(self, children):
            return (SharedWidth(group, children[0]), SharedWidth(other, children[0]))

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.shared_width(group), pt(10))

    class Reader(Policy):
        def relationships(self, children):
            return (SharedWidth(other),) if declare_other else ()

        def dependencies(self, children):
            return LayoutDependencies(frozenset())

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.shared_width(group), pt(1))

    view = VStack(Member(Rectangle().frame(width=pt(30))), Reader())
    with pytest.raises(ValueError, match="relationships"):
        compiler.compile_view(view, trace=trace)


def test_handle_from_another_occurrence_cannot_be_placed(compiler):
    saved = []

    class Custom(Policy):
        def measure(self, proposal, children, context):
            previous = saved[0] if saved else None
            m = children[0].measure(proposal)
            if previous is None:
                saved.append(m)
            else:
                # Recompiling gives the same identity but a different occurrence.
                assert m.child.view_identity == previous.child.view_identity
            return LayoutPlan.wrapping((previous or m).place())

    view = Custom(Rectangle())
    compiler.compile_view(view)
    with pytest.raises(ValueError, match="unrelated child"):
        compiler.compile_view(view)


def test_shared_width_participation_is_unique_per_occurrence(compiler):
    group = SharedWidthGroup()
    widths = []

    class Member(Policy):
        def relationships(self, children):
            first, second = children
            return (
                SharedWidth(group, second),
                SharedWidth(group, first),
                SharedWidth(group, second),
            )

        def measure(self, proposal, children, context):
            width = context.shared_width(group)
            widths.append(width)
            return LayoutPlan.box(width, pt(10))

    compiler.compile_view(
        Member(Rectangle().frame(width=pt(20)), Rectangle().frame(width=pt(50))),
        trace=True,
    )
    (width,) = widths
    assert width.value == pt(50)
    assert [term.extent for term in width.source.inputs] == [pt(50), pt(20)]
