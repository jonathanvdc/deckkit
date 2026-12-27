from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pytest

from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.fonts import Font
from deckkit.geometry import RelativePoint
from deckkit.identity import ViewIdentity
from deckkit.layout import (
    Layout,
    LayoutContext,
    LayoutEngine,
    LayoutPlan,
    LayoutResult,
    ProposedSize,
)
from deckkit.layout.policies import StackLayout
from deckkit.theme import Typography
from deckkit.units import Length, pt
from deckkit.view_expansion import expand_view
from deckkit.views import (
    Context,
    Divider,
    EdgeInsets,
    EdgeSet,
    HStack,
    LayoutView,
    Rectangle,
    Spacer,
    State,
    Text,
    VerticalAlignment,
    View,
    VStack,
    ZStack,
    unbounded,
)


@pytest.mark.parametrize(
    ("alignment", "label", "line"),
    [("first_baseline", "Top", 0), ("last_baseline", "Bottom\nTwo", 1)],
)
def test_hstack_aligns_baselines_through_nested_content(
    compiler, alignment, label, line
):
    def text(value, size):
        return Text(value).font(Typography(Font("Source Sans 3"), pt(size)))

    decorated = (
        VStack(text("Top", 12), text("Bottom\nTwo", 24), spacing=pt(6))
        .padding(pt(10))
        .background(
            text("Decoration", 10).position(y=pt(-40), anchor=RelativePoint.top_left)
        )
    )
    view = HStack(
        text("Peer", 20),
        Divider(),
        decorated,
        Rectangle().frame(width=pt(8), height=pt(8)),
        alignment=alignment,
    )
    compiled = compiler.compile_view(view).drawable
    nodes = tuple(compiled.walk())
    texts = {node.text: node for node in nodes if isinstance(node, DrawableText)}
    peer = texts["Peer"]
    peer_baseline = peer.content_bounds.y + peer.metrics.baseline
    selected = texts[label]
    assert (
        selected.content_bounds.y
        + selected.metrics.baseline
        + selected.metrics.line_height * line
    ).points == pytest.approx(peer_baseline.points)
    (shape,) = [node for node in nodes if isinstance(node, DrawableRectangle)]
    assert (
        shape.content_bounds.y + shape.content_bounds.height
    ).points == pytest.approx(peer_baseline.points)
    (divider,) = [node for node in nodes if isinstance(node, DrawableLine)]
    assert (divider.start.y, divider.end.y) == (
        compiled.children[0].bounds.y,
        compiled.children[0].bounds.y + compiled.children[0].bounds.height,
    )


def test_hstack_aligns_shape_center_to_measured_cap_height(compiler):
    view = HStack(
        Text("CAPS").font(Typography(Font("Source Sans 3"), pt(22))),
        Rectangle().frame(width=pt(9), height=pt(9)),
        alignment="cap_center",
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    (text,) = [node for node in nodes if isinstance(node, DrawableText)]
    (swatch,) = [node for node in nodes if isinstance(node, DrawableRectangle)]
    assert text.metrics.cap_height is not None
    caps = text.content_bounds.y + text.metrics.baseline - text.metrics.cap_height / 2
    center = swatch.content_bounds.y + swatch.content_bounds.height / 2
    assert center.points == pytest.approx(caps.points)


def test_custom_vertical_guides_propagate_and_override_fallbacks(compiler):
    guide = VerticalAlignment(lambda plan: plan.height / 2)
    first = (
        Rectangle()
        .frame(width=pt(12), height=pt(20))
        .alignment_guide(guide, lambda plan: plan.height - pt(2))
    )
    second = Rectangle().frame(width=pt(8), height=pt(10))
    row = HStack(first.padding(pt(4)), second, alignment=guide)
    third = (
        Rectangle()
        .frame(width=pt(10), height=pt(26))
        .alignment_guide(guide, lambda plan: pt(25))
    )
    result = compiler.compile_view(HStack(row, third, alignment=guide)).drawable
    a, b, c = (node for node in result.walk() if isinstance(node, DrawableRectangle))
    assert a.content_bounds.y + pt(18) == b.content_bounds.y + pt(5)
    assert b.content_bounds.y + pt(5) == c.content_bounds.y + pt(25)


def test_offset_leaves_neighbors_in_their_original_positions(compiler):
    box = Rectangle().frame(width=pt(40), height=pt(20))
    result = compiler.compile_view(
        HStack(box.offset(x=pt(-10), y=pt(7)), box, spacing=pt(5))
    ).drawable
    shifted, neighbor = result.children[0].children
    shifted_shape = shifted.children[0].children[0]
    assert (shifted.bounds.x, shifted.bounds.y) == (pt(0), pt(0))
    assert (shifted_shape.bounds.x, shifted_shape.bounds.y) == (pt(-10), pt(7))
    assert (neighbor.bounds.x, neighbor.bounds.y) == (pt(45), pt(0))


def test_position_uses_local_coordinates_and_an_explicit_anchor(compiler, tmp_path):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    from deckkit import CompiledDeck
    from deckkit.drawables import DrawableRectangle

    view = (
        ZStack(
            Rectangle()
            .frame(width=pt(40), height=pt(20))
            .position(x=pt(100), y=pt(80)),
            Rectangle()
            .frame(width=pt(20), height=pt(10))
            .position(x=pt(15), y=pt(6), anchor=RelativePoint.top_left),
        )
        .frame(width=pt(200), height=pt(150))
        .offset(x=pt(5), y=pt(7))
    )
    compiled = compiler.compile_view(view)
    nodes = [
        node.bounds
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableRectangle)
    ]
    expected = [(85, 77), (20, 13)]
    assert [(bounds.x.points, bounds.y.points) for bounds in nodes] == expected
    markup = ET.fromstring(svg.render(compiled.drawable))
    assert [
        (float(element.attrib["x"]), float(element.attrib["y"]))
        for element in markup.findall(".//{*}g/{*}rect")
    ] == expected
    output = tmp_path / "positioned.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    assert [
        (shape.left.pt, shape.top.pt) for shape in Presentation(output).slides[0].shapes
    ] == expected


def test_independent_insets_propose_and_place_content(compiler):
    view = Rectangle().padding(
        EdgeInsets(top=pt(10), leading=pt(20), bottom=pt(30), trailing=pt(40))
    )
    padding = compiler.compile_view(view).drawable.children[0]
    (rect,) = padding.children
    assert (padding.bounds.width, padding.bounds.height) == (pt(960), pt(540))
    assert (rect.bounds.x, rect.bounds.y) == (pt(20), pt(10))
    assert (rect.bounds.width, rect.bounds.height) == (pt(900), pt(500))
    with pytest.raises(TypeError, match="does not take an edges argument"):
        view.padding(EdgeInsets(top=pt(5)), edges=EdgeSet.vertical)


def test_spacers_reserve_fixed_lengths_and_share_space_after_minimums(compiler):
    view = HStack(
        Rectangle().frame(width=pt(100), height=pt(20)),
        Spacer(pt(24)),
        Spacer(min_length=pt(530)).padding(pt(5), edges=EdgeSet.horizontal),
        Spacer(),
        Rectangle().frame(width=pt(100), height=pt(20)),
        spacing=pt(0),
    )
    stack = compiler.compile_view(view).drawable.children[0]
    assert [node.bounds.width for node in stack.children] == [
        pt(100),
        pt(24),
        pt(540),
        pt(196),
        pt(100),
    ]
    assert stack.bounds.height == pt(20)
    assert all(
        not node.children
        for node in (
            stack.children[1],
            stack.children[2].children[0],
            stack.children[3],
        )
    )
    assert svg.render(stack).count("<rect") == 3  # Canvas and two visible rectangles.


def test_spacer_expands_on_the_vertical_axis_and_uses_its_minimum_intrinsically(
    compiler,
):
    view = VStack(Spacer(min_length=pt(30)), Text("Footer"), spacing=pt(0))
    stack = compiler.compile_view(view).drawable.children[0]
    spacer, footer = stack.children
    assert spacer.bounds.width == pt(0)
    assert footer.bounds.y + footer.bounds.height == pt(540)
    intrinsic = compiler.compile_view(HStack(view)).drawable.children[0]
    # HStack offers the available vertical dimension to its child.
    assert intrinsic.bounds.height == pt(540)
    nested = compiler.compile_view(VStack(HStack(Spacer(min_length=pt(30))))).drawable
    assert nested.children[0].bounds.width == pt(960)
    context = Context(State(), compiler.environment)
    plan = compiler.layout_engine.measure(
        expand_view(view, context), ProposedSize(None, None)
    )
    assert plan.children[0].bounds.height == pt(30)


@pytest.mark.parametrize(
    ("stack", "alignment", "offset"),
    [
        (HStack, "top", 0),
        (HStack, "center", 10),
        (HStack, "bottom", 20),
        (VStack, "leading", 0),
        (VStack, "center", 10),
        (VStack, "trailing", 20),
    ],
)
def test_stack_alignment_places_children_on_the_cross_axis(
    compiler, stack, alignment, offset
):
    large = Rectangle().frame(width=pt(40), height=pt(40))
    small = Rectangle().frame(width=pt(20), height=pt(20))
    compiled = compiler.compile_view(stack(large, small, alignment=alignment))
    lower = compiled.drawable.children[0].children[1].bounds
    x, y = (56, offset) if stack is HStack else (offset, 56)
    assert (lower.x, lower.y) == (pt(x), pt(y))


def test_background_follows_primary_size_inside_annotation(compiler):
    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.drawables import DrawableRectangle, DrawableText

    badge = Text("Ready").padding(pt(6)).background(Rectangle()).key("badge")
    scene = compiler.compile_view(
        Annotated(
            Rectangle().frame(width=pt(400), height=pt(100)).key("container"),
            Label(Anchor("container"), badge),
        )
    ).drawable
    badge_node = next(node for node in scene.walk() if "key:badge:" in node.identity)
    background, primary = badge_node.children
    assert isinstance(background, DrawableRectangle)
    assert isinstance(primary.children[0], DrawableText)
    assert background.bounds == primary.bounds == badge_node.bounds
    assert badge_node.bounds.width == primary.children[0].bounds.width + pt(12)
    assert badge_node.bounds.width < pt(400)


def test_overlay_aligns_oversized_decoration_without_changing_layout(compiler):
    scene = compiler.compile_view(
        HStack(
            Rectangle()
            .frame(width=pt(60), height=pt(24))
            .overlay(
                Rectangle().frame(width=pt(100), height=pt(40)),
                alignment=RelativePoint.bottom_right,
            ),
            Rectangle().frame(width=pt(10), height=pt(10)),
            spacing=pt(0),
        )
    ).drawable
    overlay, neighbor = scene.children[0].children
    primary, decoration = overlay.children
    assert primary.bounds == overlay.bounds
    assert decoration.bounds.x == pt(-40)
    assert decoration.bounds.y == pt(-16)
    assert neighbor.bounds.x == pt(60)


@dataclass(frozen=True, init=False)
class CustomLayoutView(LayoutView):
    layout: Layout

    def __init__(self, layout: Layout, *children: View | None) -> None:
        object.__setattr__(self, "layout", layout)
        super().__init__(*children)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.layout


@dataclass(frozen=True)
class DiagonalLayout:
    """A user policy with no layout, node-kind or backend knowledge."""

    inset: Length = field(default_factory=lambda: pt(12))

    def measure(self, constraints, children, context):
        placements = []
        width = height = pt(0)
        for i, child in enumerate(children):
            offset = i * self.inset
            plan = child.measure(
                ProposedSize(
                    None if constraints.width is None else constraints.width - offset,
                    None if constraints.height is None else constraints.height - offset,
                )
            )
            # Identical proposals return the already measured plan.
            assert (
                plan.result
                is child.measure(
                    ProposedSize(
                        None
                        if constraints.width is None
                        else constraints.width - offset,
                        None
                        if constraints.height is None
                        else constraints.height - offset,
                    )
                ).result
            )
            placement = plan.place(offset, offset)
            assert placement.child is plan.child is child
            placements.append(placement)
            width = max(width, offset + plan.width)
            height = max(height, offset + plan.height)
        return LayoutPlan.box(width, height, tuple(placements))


def test_custom_layout_through_both_backends(compiler, tmp_path):
    from pptx import Presentation

    view = CustomLayoutView(
        DiagonalLayout(),
        Rectangle().frame(width=pt(30), height=pt(20)).key("box"),
        Text("Custom layout").key("label"),
    ).padding(pt(10))
    result = compiler.compile_view(view)
    container = result.drawable.children[0].children[0]
    first, second = container.children
    assert (first.bounds.x, first.bounds.y) == (pt(10), pt(10))
    assert (second.bounds.x, second.bounds.y) == (pt(22), pt(22))
    assert "Custom layout" in svg.render(result.drawable)
    target = tmp_path / "custom.pptx"
    from deckkit import CompiledDeck

    pptx.render(CompiledDeck.from_views(result), target)
    assert len(Presentation(target).slides[0].shapes) == 2


def test_placement_does_not_remeasure(compiler):
    class CountingMeasurer:
        calls = 0

        def measure(self, *args):
            self.calls += 1
            return compiler.measurer.measure(*args)

    measurer = CountingMeasurer()
    view = CustomLayoutView(DiagonalLayout(), Text("Once"))
    tree = expand_view(view, Context(State(), compiler.environment))
    assert measurer.calls == 0
    context = LayoutContext(measurer, compiler.font_resolver)
    LayoutEngine(context).layout_view(tree)
    assert measurer.calls == 1
    # Cache belongs to this compilation, not mutable global layout state.
    LayoutEngine(context).layout_view(tree)
    assert measurer.calls == 2


def test_vertical_flex_allocation(compiler):
    view = CustomLayoutView(
        StackLayout("vertical", pt(10)),
        Rectangle().frame(width=pt(30), height=pt(50)),
        Rectangle().flex(),
        Rectangle().flex(2),
    )
    layout = compiler.compile_view(view).drawable
    fixed, one, two = layout.children[0].children
    assert fixed.bounds.height == pt(50)
    assert two.bounds.height.points == pytest.approx(one.bounds.height.points * 2)
    assert (two.bounds.y + two.bounds.height).points == pytest.approx(
        layout.bounds.height.points
    )


def test_stack_may_exceed_an_insufficient_proposal(compiler):
    view = HStack(
        Rectangle().frame(width=pt(60), height=pt(20)),
        Rectangle().flex(),
    )
    tree = expand_view(view, Context(State(), compiler.environment))
    layout = LayoutEngine(
        LayoutContext(compiler.measurer, compiler.font_resolver)
    ).measure(tree, ProposedSize(pt(50), pt(20)))

    assert layout.bounds.width == pt(76)
    assert layout.children[1].bounds.width == pt(0)


def test_flex_applied_after_structural_modifier_allocates_the_wrapper(compiler):
    layout = compiler.compile_view(
        HStack(
            Rectangle().frame(width=pt(20), height=pt(20)),
            Rectangle().frame(height=pt(20)).padding(pt(5)).flex(),
        )
    ).drawable.children[0]

    assert layout.children[1].bounds.width == pt(924)


def test_custom_layout_may_place_content_outside_its_bounds(compiler):
    class OverflowingLayout:
        def measure(self, c, children, context):
            plan = children[0].measure(c)
            return LayoutPlan.box(plan.width, plan.height, (plan.place(pt(20), pt(0)),))

    layout = compiler.compile_view(
        CustomLayoutView(OverflowingLayout(), Text("Outside"))
    ).drawable.children[0]

    assert layout.children[0].bounds.x == layout.bounds.x + pt(20)
    assert layout.children[0].bounds.x + layout.children[0].bounds.width > (
        layout.bounds.x + layout.bounds.width
    )


def test_custom_layout_may_use_negative_child_offsets(compiler):
    class NegativeLayout:
        def measure(self, proposal, children, context):
            plan = children[0].measure(proposal)
            return LayoutPlan.box(
                plan.width,
                plan.height,
                (plan.place(pt(-10), pt(-5)),),
            )

    layout = compiler.compile_view(
        CustomLayoutView(NegativeLayout(), Text("Outside"))
    ).drawable.children[0]

    assert layout.children[0].bounds.x == pt(-10)
    assert layout.children[0].bounds.y == pt(-5)


def test_structural_frame_overflow_preserves_keyed_content(compiler):
    frame = (
        compiler.compile_view(
            Text("No space").key("title").frame(width=pt(1)).padding(pt(5))
        )
        .drawable.children[0]
        .children[0]
    )

    assert frame.bounds.width == pt(1)
    assert "key:title:" in frame.children[0].identity


def test_flexible_frame_fills_parent_and_aligns_intrinsic_child(compiler):
    layout = compiler.compile_view(
        Text("short").frame(max_width=unbounded, alignment=RelativePoint.left)
    ).drawable.children[0]
    text = layout.children[0]

    assert layout.bounds.width == pt(960)
    assert text.bounds.width < layout.bounds.width
    assert text.bounds.x == layout.bounds.x


def test_ideal_frame_dimension_is_used_for_unspecified_proposal(compiler):
    layout = (
        compiler.compile_view(HStack(Text("short").frame(ideal_width=pt(200))))
        .drawable.children[0]
        .children[0]
    )

    assert layout.bounds.width == pt(200)
    assert layout.children[0].bounds.width < layout.bounds.width


def test_edge_padding_is_structural(compiler):
    layout = compiler.compile_view(
        Text("short").padding(pt(10), edges=EdgeSet.horizontal)
    ).drawable.children[0]
    text = layout.children[0]

    assert layout.bounds.width == text.bounds.width + pt(20)
    assert layout.bounds.height == text.bounds.height
    assert text.bounds.x == layout.bounds.x + pt(10)


def test_child_measurements_are_cached_by_proposal_and_environment(compiler):
    from deckkit._font_fitting import FontSize

    class Probe:
        def measure(self, proposal, children, context):
            (child,) = children
            small = context.environment.with_value(FontSize, pt(12))
            large = context.environment.with_value(FontSize, pt(24))
            a = child.measure(proposal, environment=small)
            b = child.measure(proposal, environment=large)
            assert a.proposal == proposal
            assert isinstance(a.result, LayoutResult)
            assert a.result is child.measure(proposal, environment=small).result
            assert a.width < b.width
            assert (
                a.result is not child.measure(ProposedSize(), environment=small).result
            )
            return LayoutPlan.wrapping(a.place())

    tree = CustomLayoutView(Probe(), VStack(Text("Environment")))
    (text,) = (
        d
        for d in compiler.compile_view(tree).drawable.walk()
        if isinstance(d, DrawableText)
    )
    assert text.font_size == pt(12)


def test_measurement_values_are_typed_immutable_and_identity_scoped():
    from deckkit.layout import MeasurementEnvironment, MeasurementKey

    spacing = MeasurementKey("spacing", Length)
    other = MeasurementKey("spacing", Length)
    base = MeasurementEnvironment()
    a = base.with_value(spacing, pt(4)).with_value(other, pt(8))
    b = base.with_value(other, pt(8)).with_value(spacing, pt(4))
    assert a.get(spacing) == pt(4) and a.get(other) == pt(8)
    assert a == b and hash(a) == hash(b)
    assert a.without(spacing).get(spacing) is None
    assert base.get(spacing) is None
    with pytest.raises(TypeError, match="spacing"):
        base.with_value(spacing, 12)


def test_custom_layout_cache_defaults_to_all_values_and_honors_dependencies(compiler):
    from deckkit.layout import LayoutDependencies, MeasurementKey

    spacing = MeasurementKey("gap", Length)
    unrelated = MeasurementKey("unused", Length)

    class Inner:
        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.environment.get(spacing), pt(10))

    class Declared(Inner):
        def dependencies(self, children):
            return LayoutDependencies(frozenset({spacing}))

    class Parent:
        def measure(self, proposal, children, context):
            env = context.environment.with_value(spacing, pt(1))
            for child in children:
                a = child.measure(proposal, environment=env)
                b = child.measure(
                    proposal, environment=env.with_value(unrelated, pt(5))
                )
                assert (a.result is b.result) == (child is children[1])
                assert child.measure(
                    proposal, environment=env.with_value(spacing, pt(4))
                ).width == pt(4)
            return LayoutPlan.box(pt(10), pt(10))

    compiler.compile_view(
        CustomLayoutView(
            Parent(), CustomLayoutView(Inner()), CustomLayoutView(Declared())
        )
    )


def test_hidden_placement_reserves_geometry_and_updates_the_logical_tree(compiler):
    class Suppress:
        def measure(self, proposal, children, context):
            (child,) = children
            measured = child.measure(proposal)
            placement = measured.place(hidden=True)
            assert placement.is_hidden and not child.traits.hidden
            return LayoutPlan.wrapping(placement)

    view = HStack(
        CustomLayoutView(Suppress(), Text("Reserved").frame(width=pt(80)).key("slot")),
        Text("Next"),
        spacing=pt(10),
    )
    scene = compiler.compile_view(view)
    (slot,) = (v for v in scene.expanded_tree.walk() if v.metadata.key == "slot")
    assert slot.metadata.hidden
    (next_text,) = (d for d in scene.drawable.walk() if isinstance(d, DrawableText))
    assert next_text.text == "Next"
    assert next_text.bounds.x == pt(90)


@pytest.mark.parametrize("inspect", [False, True])
def test_repeated_child_placement_is_ambiguous(compiler, inspect):
    class Twice:
        def measure(self, proposal, children, context):
            (child,) = children
            first = child.measure(proposal).place()
            second = child.measure(ProposedSize()).place(pt(100))
            return LayoutPlan.box(pt(200), pt(40), (first, second))

    with pytest.raises(ValueError, match="placed child .*more than once"):
        compiler.compile_view(CustomLayoutView(Twice(), Text("copy")), inspect=inspect)


def test_stack_shares_are_invariant_to_large_finite_weights(compiler):
    stack = HStack(Rectangle().flex(1e308), Rectangle().flex(1e308), spacing=pt(0))
    layout = compiler.compile_view(stack).drawable.children[0]
    assert [child.bounds.width for child in layout.children] == [pt(480), pt(480)]


def test_layout_preferences_are_static_scoped_and_typed(compiler):
    from deckkit.layout import LayoutValueKey, LayoutValues

    order = LayoutValueKey("order", int)
    unrelated = LayoutValueKey("order", int)
    color = LayoutValueKey("color", str)
    observations = []

    class Leaf:
        def preferences(self, children):
            assert not children
            return LayoutValues().with_value(order, 1).with_value(color, "blue")

        def measure(self, proposal, children, context):
            return LayoutPlan.box(pt(10), pt(10))

    class Parent:
        def preferences(self, children):
            values = [child.traits.preferences for child in children]
            observations.append([v.get(order) for v in values])
            assert values[0].require(color) == "blue"
            assert values[0].get(unrelated) is None
            return LayoutValues()

        def measure(self, proposal, children, context):
            assert children[0].traits.preferences.require(order) == 4
            return LayoutPlan.box(pt(0), pt(0))

    leaf = CustomLayoutView(Leaf())
    compiler.compile_view(
        CustomLayoutView(
            Parent(),
            leaf.layout_preference(order, 3).padding(pt(3)).layout_preference(order, 4),
            leaf,
            HStack(leaf),
        )
    )
    assert observations == [[4, 1, None]]
    with pytest.raises(TypeError, match="order requires int"):
        leaf.layout_preference(order, "later")


def test_outer_weight_overrides_spacer_and_forwarded_flex(compiler):
    stack = HStack(
        Spacer().flex(4).padding(pt(0)).flex(2),
        Rectangle().flex().background(Rectangle().flex(8)),
        spacing=pt(0),
    )
    layout = compiler.compile_view(stack).drawable.children[0]
    assert [child.bounds.width for child in layout.children] == [pt(640), pt(320)]


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ((Rectangle().frame(min_width=pt(80)).flex(), Spacer()), [80, 20]),
        ((Spacer().frame(max_width=pt(20)), Spacer()), [20, 80]),
        ((Rectangle().padding(pt(40)).flex(), Spacer()), [80, 20]),
        ((Spacer(pt(15)).flex().padding(pt(5)), Spacer()), [25, 75]),
        (
            (
                Rectangle().frame(width=pt(20)).frame(max_width=unbounded).flex(),
                Spacer(),
            ),
            [50, 50],
        ),
        (
            (Spacer(min_length=pt(80)), Spacer().frame(max_width=pt(20)), Spacer()),
            [80, 10, 10],
        ),
        (
            (Spacer(min_length=pt(40)), Spacer().frame(max_width=pt(5)), Spacer()),
            [47.5, 5, 47.5],
        ),
        ((Spacer(min_length=pt(70)), Spacer(min_length=pt(60))), [70, 60]),
    ],
)
def test_stack_honors_effective_bounds_before_redistributing(compiler, items, expected):
    stack = HStack(*items, spacing=pt(0)).frame(width=pt(100))
    layout = compiler.compile_view(stack, trace=True).drawable.children[0].children[0]
    assert [item.bounds.width for item in layout.children] == [pt(w) for w in expected]


def test_vertical_flex_composes_padding_and_nested_limits(compiler):
    first = Spacer().frame(max_height=pt(10)).padding(pt(5)).frame(min_height=pt(25))
    stack = VStack(first, Spacer(), spacing=pt(0)).frame(height=pt(100))
    layout = compiler.compile_view(stack).drawable.children[0].children[0]
    assert [item.bounds.height for item in layout.children] == [pt(25), pt(75)]


def test_stack_flex_limits_follow_reserved_axes_and_rotation(compiler):
    from deckkit.views import Variants

    small = Rectangle().frame(width=pt(10), height=pt(20))
    large = Rectangle().frame(width=pt(80), height=pt(40))
    for view, expected in [
        (small.rotation(90), 20),
        (small.reserve_size(large, axes="height"), 10),
        (small.reserve_size(large, axes="width"), 80),
        (Variants({1: small, 2: large}, selection=1), 80),
        (Variants({1: small, 2: large}, selection=1, reserve=None), 10),
        (small.position(x=pt(0), y=pt(0), anchor=RelativePoint.top_left), 50),
    ]:
        stack = HStack(view.flex(), Spacer(), spacing=pt(0)).frame(width=pt(100))
        layout = compiler.compile_view(stack).drawable.children[0].children[0]
        assert [item.bounds.width for item in layout.children] == [
            pt(expected),
            pt(100 - expected),
        ]


@pytest.mark.parametrize("angle", [90, 270, -90, 450])
def test_quarter_turn_projects_proposal_and_stack_direction(compiler, angle):
    rotated = Rectangle().key("child").flex().rotation(angle)
    row = HStack(rotated, Spacer().rotation(angle), spacing=pt(0))
    scene = compiler.compile_view(row.frame(width=pt(100), height=pt(30)), trace=True)
    layout = scene.drawable.children[0].children[0]
    assert [child.bounds.width for child in layout.children] == [pt(50), pt(50)]
    assert layout.bounds.height == pt(30)
    offer = scene.layout.find(key="child").proposal
    assert offer.stack_axis == "vertical"
    assert offer.width.value == pt(30) and offer.height.value == pt(50)
    assert offer.source("height").inputs[0].axis == "width"
    assert offer.source("width").inputs[0].axis == "height"


def test_quarter_turned_divider_stretches_without_displacing_a_spacer(compiler):
    row = HStack(
        Divider().rotation(90),
        Rectangle().frame(width=pt(10), height=pt(20)),
        Spacer(),
        spacing=pt(0),
    )
    layout = (
        compiler.compile_view(row.frame(width=pt(100))).drawable.children[0].children[0]
    )
    line, box, gap = layout.children
    assert line.bounds.height == pt(20)
    assert line.bounds.width + box.bounds.width + gap.bounds.width == pt(100)


@pytest.mark.parametrize("trace", [False, True])
def test_flex_negotiates_actual_responses_across_component_boundaries(compiler, trace):
    from deckkit.views import CompositeView, Variants, ViewThatFits

    class Minimum(CompositeView):
        def body(self, context):
            return Spacer(min_length=pt(80))

    class Custom:
        def measure(self, proposal, children, context):
            return LayoutPlan.box(pt(80), pt(5))

    box = Rectangle().frame(width=pt(80), height=pt(5))
    for item in [
        Minimum(),
        VStack(box),
        HStack(Spacer(min_length=pt(80))),
        Rectangle().reserve_size(Minimum()),
        Variants({1: Rectangle(), 2: Minimum()}, selection=1),
        ViewThatFits(box, box),
        CustomLayoutView(Custom()),
    ]:
        row = HStack(item.flex(), Spacer(), spacing=pt(0)).frame(width=pt(100))
        scene = compiler.compile_view(row, trace=trace, inspect=True)
        layout = scene.drawable.children[0].children[0]
        assert [c.bounds.width for c in layout.children] == [pt(80), pt(20)]
        assert not scene.layout.root.overflow


def test_rotated_fixed_spacer_uses_its_actual_cross_axis(compiler):
    row = HStack(Spacer(pt(20)).rotation(45).flex(), Spacer(), spacing=pt(0))
    layout = (
        compiler.compile_view(row.frame(width=pt(100))).drawable.children[0].children[0]
    )
    assert layout.bounds.width == pt(100)
    assert layout.children[0].bounds.width.points == pytest.approx(20 / 2**0.5)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("sibling", [Spacer(), Rectangle().frame(width=pt(20)).flex()])
def test_flex_retries_a_rejected_offer_using_the_childs_own_minimum(
    compiler, trace, sibling
):
    from deckkit.views import Grid, GridRow

    item = Grid(GridRow("x"), columns=(pt(65),)).padding(pt(5)).flex()
    row = HStack(item, sibling, spacing=pt(0)).frame(width=pt(100))
    scene = compiler.compile_view(row, trace=trace, inspect=True)
    layout = scene.drawable.children[0].children[0]
    assert layout.children[0].bounds.width == pt(75)
    assert layout.children[1].bounds.width == (
        pt(25) if isinstance(sibling, Spacer) else pt(20)
    )
    assert not scene.layout.root.overflow


def test_flex_does_not_mask_a_broken_fixed_column(compiler):
    from deckkit.layout import LayoutOverflow
    from deckkit.views import Grid, GridRow

    cell = Rectangle().frame(width=pt(65), height=pt(10)).key("oversized")
    item = Grid(GridRow(cell), columns=(pt(40),)).flex()
    with pytest.raises(LayoutOverflow, match="oversized"):
        compiler.compile_view(HStack(item, Spacer()).frame(width=pt(100)))


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("stack", [HStack, VStack])
def test_rotated_divider_releases_or_consumes_main_axis_space_after_stretch(
    compiler, stack, trace
):
    shape = Rectangle().frame(width=pt(20), height=pt(20))
    view = stack(Divider().rotation(45), shape, Spacer(), spacing=pt(0))
    horizontal = stack is HStack
    w, h = (100, 30) if horizontal else (30, 100)
    scene = compiler.compile_view(
        view.frame(width=pt(w), height=pt(h)), trace=trace, inspect=True
    )
    row = scene.drawable.children[0].children[0]
    assert (
        row.bounds.width if horizontal else row.bounds.height
    ).points == pytest.approx(100)
    assert not scene.layout.root.overflow


def test_stretch_consumes_its_own_revised_flexible_allocation(compiler):
    from deckkit.layout.policies import StretchCrossAxis

    class Ratio:
        def measure(self, proposal, children, context):
            height = proposal.resolved("height")
            return LayoutPlan.box(height.on_axis("width") * 2, height)

    row = HStack(
        CustomLayoutView(Ratio()).layout_preference(StretchCrossAxis, True).flex(),
        Rectangle().frame(width=pt(10), height=pt(20)),
        Spacer(),
        spacing=pt(0),
    ).frame(width=pt(100))
    layout = compiler.compile_view(row, trace=True).drawable.children[0].children[0]
    assert [item.bounds.width for item in layout.children] == [pt(40), pt(10), pt(50)]


def test_components_choose_which_static_preferences_to_forward(compiler):
    from deckkit.layout.policies import FlexWeight
    from deckkit.views import CompositeView

    class Private(CompositeView):
        def body(self, context):
            return Spacer().flex(2)

    class Forwarding(Private):
        forwarded_layout_preferences = (FlexWeight,)

    row = HStack(Private(), Forwarding(), Forwarding().flex(1), spacing=pt(0))
    layout = compiler.compile_view(row).drawable.children[0]
    assert [c.bounds.width for c in layout.children] == [pt(0), pt(640), pt(320)]
