from dataclasses import replace

import pytest

from deckkit.context import Environment
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.themes import ClarityTheme, Color, semantic_renderer
from deckkit.units import pt
from deckkit.views import Rectangle, Text, VStack
from deckkit.views.semantic import Step, StepList


def test_custom_markers_share_width_and_wrappers_follow_wrapped_rows(compiler):
    def marker(number):
        return Text(f"#{number}").frame(width=pt(20 if number < 10 else 35))

    def row(content):
        return content.padding(pt(6)).background(Rectangle(fill=Color("#EEEEEE")))

    steps = tuple(Step(f"Action {number}") for number in range(1, 10))
    steps += (Step(Text("Review the feedback and summarize the changes")),)
    procedure = StepList(*steps).style(marker=marker, row=row, marker_gap=pt(8))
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
    short = StepList(steps[0]).style(marker=marker, row=row, marker_gap=pt(8))
    combined = compiler.compile_view(
        VStack(procedure, short).frame(width=pt(170))
    ).drawable
    short_label = [node for node in combined.walk() if isinstance(node, DrawableText)][
        -1
    ]
    assert short_label.bounds.x == pt(6 + 20 + 8)


def test_theme_style_can_supply_factories_and_local_style_can_replace_one(compiler):
    token = StepList.style_token
    theme = ClarityTheme(
        overrides={
            token: token.derive(
                lambda style: replace(
                    style,
                    marker=lambda number: Text(f"Step {number}"),
                    row=lambda content: content.background(Rectangle()),
                )
            )
        }
    )
    compiler.environment = Environment(theme)
    inherited = StepList(Step("Draft"))
    local = StepList(Step("Publish")).style(marker=lambda number: Text(f"{number})"))
    drawable = compiler.compile_view(VStack(inherited, local)).drawable
    assert [
        node.text for node in drawable.walk() if isinstance(node, DrawableText)
    ] == [
        "Step 1",
        "Draft",
        "1)",
        "Publish",
    ]
    assert sum(isinstance(node, DrawableRectangle) for node in drawable.walk()) == 2


def test_keyed_step_keeps_its_identity_when_renumbered(compiler):
    review = Step("Review").key("review")

    def labels(procedure):
        return [
            node
            for node in compiler.compile_view(procedure).drawable.walk()
            if isinstance(node, DrawableText) and "key:review:" in node.identity
        ]

    before = labels(StepList(review))
    after = labels(StepList(Step("Draft"), review))
    assert [node.text for node in before] == ["1.", "Review"]
    assert [node.text for node in after] == ["2.", "Review"]
    assert [node.identity for node in before] == [node.identity for node in after]


def test_theme_can_replace_list_layout(compiler):
    class UnnumberedTheme(ClarityTheme):
        @semantic_renderer(StepList)
        def render_steps(self, component, context):
            return VStack(*component.steps)

    compiler.environment = Environment(UnnumberedTheme())
    nested_content = Step(Step("Nested content"))
    drawable = compiler.compile_view(StepList(nested_content)).drawable
    assert [
        node.text for node in drawable.walk() if isinstance(node, DrawableText)
    ] == ["Nested content"]


@pytest.mark.parametrize("field", ["marker", "row"])
def test_style_factories_must_return_a_view(compiler, field):
    procedure = StepList(Step("Draft")).style(**{field: lambda value: "invalid"})
    with pytest.raises(TypeError, match=f"StepList.Style.{field} must return a View"):
        compiler.compile_view(procedure)
