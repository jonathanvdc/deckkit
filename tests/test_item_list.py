from dataclasses import replace

import pytest

from deckkit.context import Environment
from deckkit.drawables import DrawableEllipse, DrawableRectangle, DrawableText
from deckkit.themes import ClarityTheme, Color, semantic_renderer
from deckkit.units import pt
from deckkit.views import Rectangle, Text, VStack
from deckkit.views.semantic import ItemList, ListItem


def test_custom_markers_share_width_and_wrappers_follow_wrapped_rows(compiler):
    def marker(number):
        assert number is not None
        return Text(f"#{number}").frame(width=pt(20 if number < 10 else 35))

    def row(content):
        return content.padding(pt(6)).background(Rectangle(fill=Color("#EEEEEE")))

    items = tuple(f"Action {number}" for number in range(1, 10))
    procedure = ItemList(
        *items,
        ListItem(Text("Review the feedback and summarize the changes")),
        ordered=True,
    ).style(marker=marker, row=row, marker_gap=pt(8))
    drawable = compiler.compile_view(procedure.frame(width=pt(170))).drawable
    labels = [node for node in drawable.walk() if isinstance(node, DrawableText)]
    backgrounds = [
        node for node in drawable.walk() if isinstance(node, DrawableRectangle)
    ]
    assert [node.text for node in labels[::2]] == [f"#{n}" for n in range(1, 11)]
    assert {node.bounds.x for node in labels[1::2]} == {pt(6 + 35 + 8)}
    assert {node.bounds.width for node in backgrounds} == {pt(170)}
    assert backgrounds[-1].bounds.height > backgrounds[0].bounds.height
    assert len(labels[-1].metrics.lines) > 1

    # Measuring the same list elsewhere cannot inherit a previous list's column.
    short = ItemList(items[0], ordered=True).style(
        marker=marker, row=row, marker_gap=pt(8)
    )
    combined = compiler.compile_view(
        VStack(procedure, short).frame(width=pt(170))
    ).drawable
    short_label = [node for node in combined.walk() if isinstance(node, DrawableText)][
        -1
    ]
    assert short_label.bounds.x == pt(6 + 20 + 8)


def test_theme_style_can_supply_factories_and_local_style_can_replace_one(compiler):
    token = ItemList.style_token
    theme = ClarityTheme(
        overrides={
            token: token.derive(
                lambda style: replace(
                    style,
                    marker=lambda ordinal: Text(
                        f"Step {ordinal}" if ordinal is not None else "*"
                    ),
                    row=lambda content: content.background(Rectangle()),
                )
            )
        }
    )
    compiler.environment = Environment(theme)
    inherited = ItemList("Draft", ordered=True)
    local = ItemList("Publish").style(
        marker=lambda ordinal: Text("+" if ordinal is None else f"{ordinal})")
    )
    drawable = compiler.compile_view(VStack(inherited, local)).drawable
    assert [
        node.text for node in drawable.walk() if isinstance(node, DrawableText)
    ] == [
        "Step 1",
        "Draft",
        "+",
        "Publish",
    ]
    assert sum(isinstance(node, DrawableRectangle) for node in drawable.walk()) == 2


def test_keyed_item_keeps_its_identity_when_renumbered(compiler):
    review = ListItem("Review").key("review")

    def labels(procedure):
        return [
            node
            for node in compiler.compile_view(procedure).drawable.walk()
            if isinstance(node, DrawableText) and "key:review:" in node.identity
        ]

    before = labels(ItemList(review, ordered=True))
    after = labels(ItemList("Draft", review, ordered=True))
    assert [node.text for node in before] == ["1.", "Review"]
    assert [node.text for node in after] == ["2.", "Review"]
    assert [node.identity for node in before] == [node.identity for node in after]


def test_theme_can_replace_list_layout(compiler):
    class UnnumberedTheme(ClarityTheme):
        @semantic_renderer(ItemList)
        def render_list(self, component, context):
            return VStack(
                Text("Ordered" if component.ordered else "Unordered"), *component.items
            )

    compiler.environment = Environment(UnnumberedTheme())
    nested_content = ListItem(ListItem("Nested content"))
    drawable = compiler.compile_view(ItemList(nested_content, ordered=True)).drawable
    assert [
        node.text for node in drawable.walk() if isinstance(node, DrawableText)
    ] == ["Ordered", "Nested content"]


def test_unordered_items_use_dots_and_preserve_the_supplied_order(compiler):
    ink = Color("#243526")
    design = ItemList("Zebra", Text("Aardvark"), ListItem("Moose")).foreground_style(
        ink
    )
    assert [item.content for item in design.items] == [
        Text("Zebra"),
        Text("Aardvark"),
        Text("Moose"),
    ]
    nodes = tuple(compiler.compile_view(design).drawable.walk())
    labels = [node for node in nodes if isinstance(node, DrawableText)]
    dots = [node for node in nodes if isinstance(node, DrawableEllipse)]
    assert [label.text for label in labels] == ["Zebra", "Aardvark", "Moose"]
    assert len(dots) == 3
    assert {dot.fill for dot in dots} == {ink.hex}
    assert {(dot.bounds.width, dot.bounds.height) for dot in dots} == {(pt(5), pt(5))}
    assert {label.bounds.x for label in labels} == {pt(15)}
    first, second = labels[0].bounds, labels[1].bounds
    assert second.y - (first.y + first.height) == pt(12)


def test_ordered_markers_inherit_the_text_color(compiler):
    ink = Color("#243526")
    design = ItemList("Draft", "Review", ordered=True).foreground_style(ink)
    nodes = compiler.compile_view(design).drawable.walk()
    labels = [node for node in nodes if isinstance(node, DrawableText)]
    assert [label.text for label in labels] == ["1.", "Draft", "2.", "Review"]
    assert {label.color for label in labels} == {ink.hex}


def test_nested_list_uses_its_own_ordering_and_marker_column(compiler):
    outer_markers = []
    inner_markers = []

    def outer_marker(ordinal):
        outer_markers.append(ordinal)
        return Text(f"{ordinal}.").frame(width=pt(22))

    def inner_marker(ordinal):
        inner_markers.append(ordinal)
        return Rectangle().frame(width=pt(6), height=pt(6))

    nested = ItemList("Nested A", "Nested B").style(marker=inner_marker)
    outer = ItemList(
        "Before", ListItem(VStack(Text("Group"), nested)), "After", ordered=True
    ).style(marker=outer_marker)
    nodes = tuple(compiler.compile_view(outer).drawable.walk())
    assert outer_markers == [1, 2, 3]
    assert inner_markers == [None, None]
    labels = {node.text: node for node in nodes if isinstance(node, DrawableText)}
    assert labels["Before"].bounds.x == labels["After"].bounds.x == pt(32)
    assert labels["Nested A"].bounds.x == labels["Nested B"].bounds.x == pt(48)


def test_list_validates_items_and_ordering():
    with pytest.raises(TypeError, match="ListItem.content"):
        ItemList(42)
    with pytest.raises(TypeError, match="ItemList.ordered"):
        ItemList("One", ordered=1)


@pytest.mark.parametrize("field", ["marker", "row"])
def test_style_factories_must_return_a_view(compiler, field):
    procedure = ItemList("Draft").style(**{field: lambda value: "invalid"})
    with pytest.raises(TypeError, match=f"ItemList.Style.{field} must return a View"):
        compiler.compile_view(procedure)
