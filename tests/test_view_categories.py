from __future__ import annotations

from dataclasses import dataclass

import pytest

from deckkit.expanded_views import (
    ExpandedComponent,
    ExpandedMetadata,
    ExpandedRectangle,
    ExpandedText,
)
from deckkit.layouts import ShapeLayout
from deckkit.themes import (
    AccentColor,
    DesignToken,
    ForegroundColor,
    TextStyle,
    TitleTextStyle,
)
from deckkit.views import (
    CompositeView,
    Context,
    HStack,
    Image,
    LayoutView,
    PrimitiveView,
    Rectangle,
    Slide,
    Text,
    View,
    VStack,
    ZStack,
)
from deckkit.views.semantic import Metric, SemanticView
from deckkit.views.slides import SlideWithMargins, TitleAndContentSlide
from deckkit.views.stack import Stack


def test_only_composites_have_body():
    for view in (
        View,
        PrimitiveView,
        Text,
        Image,
        Rectangle,
        LayoutView,
        HStack,
        VStack,
        ZStack,
    ):
        assert not hasattr(view, "body")
    assert issubclass(Slide, CompositeView)
    assert issubclass(Slide, SemanticView)
    assert issubclass(SemanticView, CompositeView)
    assert issubclass(Metric, CompositeView)
    for view in (Text, Image, Rectangle):
        assert issubclass(view, PrimitiveView)
    for view in (HStack, VStack, ZStack):
        assert issubclass(view, LayoutView)


@pytest.mark.parametrize(
    "base",
    [
        CompositeView,
        Slide,
        SemanticView,
        SlideWithMargins,
        TitleAndContentSlide,
        LayoutView,
        Stack,
    ],
)
def test_incomplete_categories_are_abstract(base):
    with pytest.raises(TypeError, match="abstract"):
        base()


def test_composite_expansion(compiler):
    class Greeting(CompositeView):
        def body(self, context: Context) -> View:
            return Text("Hello")

    result = compiler.compile_view(Greeting().key("greeting"))
    assert isinstance(result.expanded_tree, ExpandedComponent)
    assert isinstance(result.expanded_tree.children[0], ExpandedText)


def test_composite_and_primitive_share_inherited_environment(compiler):
    observed = []

    class Greeting(CompositeView):
        def body(self, context: Context) -> View:
            observed.append(
                (
                    context.environment[TextStyle],
                    context.environment[ForegroundColor],
                )
            )
            return Text("Hello")

    result = compiler.compile_view(
        Greeting().font(TitleTextStyle).foreground_style(AccentColor)
    )
    text = result.expanded_tree.children[0]

    assert observed == [
        (
            compiler.environment[TitleTextStyle],
            compiler.environment[AccentColor],
        )
    ]
    assert isinstance(text, ExpandedText)
    span = text.styled_lines[0].spans[0]
    assert span.color == compiler.environment[AccentColor].hex


def test_custom_environment_modifier_reaches_subtree(compiler):
    density = DesignToken[int]("test.density", lambda values: 1)

    observed = []

    class ReadsDensity(CompositeView):
        def body(self, context: Context) -> View:
            observed.append(context.environment[density])
            return Text("Density")

    compiler.compile_view(ReadsDensity().with_token(density, density.set(2)))

    assert observed == [2]


def test_component_instances_scope_their_internal_keys(compiler):
    class KeyedContent(CompositeView):
        def body(self, context: Context) -> View:
            return Text("Content").key("content")

    result = compiler.compile_view(VStack(KeyedContent(), KeyedContent()))
    keyed = [
        node for node in result.expanded_tree.walk() if node.metadata.key == "content"
    ]

    assert len(keyed) == 2
    assert keyed[0].view_identity != keyed[1].view_identity


@pytest.mark.parametrize("stack", [HStack, VStack, ZStack])
def test_stack_strings_preserve_optional_slots_and_view_identity(stack, compiler):
    end = Text("End").key("end")
    view = stack("Start", None, end)
    assert view.children == (Text("Start"), None, end)
    assert view.children[2] is end
    assert (
        compiler.compile_view(view).drawable
        == compiler.compile_view(stack(Text("Start"), None, end)).drawable
    )
    with pytest.raises(TypeError, match="string or a View"):
        stack(42)


def test_text_in_decoration_slots():
    label = Text("Ready")
    assert label.overlay("A") == label.overlay(Text("A"))
    assert label.background("B") == label.background(Text("B"))
    with pytest.raises(TypeError, match="string or a View"):
        label.overlay(None)


def test_plain_view_body_is_not_implicitly_called(compiler):
    class Unsupported(View):
        def body(self, context):
            raise AssertionError("Must not be called")

    with pytest.raises(TypeError, match="inherit CompositeView"):
        compiler.compile_view(Unsupported())


def test_primitive_must_implement_expansion():
    class Unsupported(PrimitiveView):
        pass

    with pytest.raises(TypeError, match="abstract"):
        Unsupported()


def test_custom_primitive_expands_polymorphically(compiler):
    @dataclass(frozen=True)
    class ExpandedBadge(ExpandedRectangle):
        pass

    class Badge(PrimitiveView):
        def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedBadge:
            return ExpandedBadge(
                metadata,
                ShapeLayout(),
                context.environment[ForegroundColor].hex,
            )

    result = compiler.compile_view(Badge().foreground_style(AccentColor))

    assert isinstance(result.expanded_tree, ExpandedBadge)
    assert result.expanded_tree.color == compiler.environment[AccentColor].hex


def test_invalid_composite_body_has_explicit_error(compiler):
    class Invalid(CompositeView):
        def body(self, context):
            return "not a view"

    with pytest.raises(TypeError, match=r"body\(\) must return a View"):
        compiler.compile_view(Invalid())
