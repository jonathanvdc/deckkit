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


@pytest.mark.parametrize("trace", [False, True])
def test_relayout_recomputes_visibility_from_authored_tree(compiler, trace):
    from deckkit.annotations import Annotated, Label
    from deckkit.graphs import NodeGroup, Port
    from deckkit.views import ViewThatFits

    def tag(width):
        return Rectangle().frame(width=pt(width), height=pt(20))

    choice = ViewThatFits(
        NodeGroup({"tag": tag(180).hidden()}), NodeGroup({"tag": tag(30)})
    ).key("g")
    view = Annotated(choice, Label(Port("g", "tag"), tag(7), key="badge"))
    wide = compiler.compile_view(view, inspect=True, trace=trace)
    assert not wide.layout.find(key="badge").visible
    tree = wide.expanded_tree
    for width, visible in [(100, True), (960, False), (100, True)]:
        scene = compiler.layout_engine.layout_result(
            tree, pt(width), pt(100), inspect=True, trace=trace
        )
        tree = scene.expanded_tree
        assert tree.layout_source is wide.expanded_tree.layout_source
        assert scene.layout.find(key="badge").visible is visible
        assert tree.children[-1].metadata.hidden is not visible
    assert wide.expanded_tree.children[-1].metadata.hidden


def test_relayout_clears_a_previously_selected_alternative(compiler):
    class Optional(Policy):
        def measure(self, proposal, children, context):
            if proposal.width.value >= pt(500):
                return LayoutPlan.wrapping(children[0].measure(proposal).place())
            return LayoutPlan.box(pt(0), pt(0))

    wide = compiler.compile_view(Optional(alternatives=(Rectangle(),)))
    assert len(wide.expanded_tree.children) == 1
    narrow = compiler.layout_engine.layout_result(wide.expanded_tree, pt(100), pt(100))
    assert narrow.expanded_tree.children == ()
    assert len(narrow.expanded_tree.layout_children) == 1
    again = compiler.layout_engine.layout_result(narrow.expanded_tree, pt(960), pt(100))
    assert again.expanded_tree.children == wide.expanded_tree.children


def test_plain_measure_policy_can_use_declaration_names_for_data(compiler):
    from deckkit.layout import LayoutValues

    class Data(Policy):
        preferences = LayoutValues()
        relationships = ()
        dependencies = frozenset()

        def measure(self, proposal, children, context):
            return LayoutPlan.box(pt(20), pt(10))

    assert compiler.compile_view(Data(), inspect=True).layout.root.bounds.width == pt(
        20
    )
