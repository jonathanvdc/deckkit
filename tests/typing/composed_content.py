"""Check type preservation across composition, graph versions and inspection."""

from __future__ import annotations

from enum import auto

from typing_extensions import assert_type

from deckkit.animation import StepEnum
from deckkit.graphs import (
    Edge,
    Graph,
    GraphChanges,
    GraphElements,
    GraphEvolution,
    Port,
)
from deckkit.inspection import (
    GraphEdge,
    GraphEndpoint,
    GraphInspection,
    LayoutNode,
    LayoutSelector,
)
from deckkit.layout.policies import GridDecisions
from deckkit.units import Length
from deckkit.variables import Counter, Variable
from deckkit.views import (
    Code,
    ColumnWidth,
    Grid,
    GridCell,
    GridRow,
    InlineField,
    SelectableText,
    SharedWidthGroup,
    Text,
    TextSpan,
    View,
)


class Rewrite(StepEnum):
    INITIAL = auto()
    EXPANDED = auto()


def inspect_rewrite(graph: Graph, step: Rewrite, layout: LayoutNode) -> None:
    versions = GraphEvolution.revealing(
        graph.tag("program"),
        {
            Rewrite.INITIAL: GraphElements(),
            Rewrite.EXPANDED: GraphElements(nodes=["sum"]),
        },
    )
    assert_type(versions, GraphEvolution[Rewrite])
    assert_type(versions.compare(step).changes, GraphChanges)
    earlier = GraphEvolution({Rewrite.INITIAL: graph})
    later = GraphEvolution({Rewrite.EXPANDED: graph})
    assert_type(earlier.then(later), GraphEvolution[Rewrite])
    assert_type(versions.at(step), Graph)
    assert_type(step.latest(versions.versions), Graph)
    assert_type(Edge("sum", "x").tag("operand"), Edge)
    diagram = layout.graph(LayoutSelector(tag="program"))
    assert_type(diagram, GraphInspection)
    assert_type(diagram.visible_elements, GraphElements)
    assert_type(diagram.changes_from(diagram), GraphChanges)
    assert_type(diagram.node("x"), LayoutNode)
    assert_type(diagram.find_nodes(tag="op"), tuple[LayoutNode, ...])
    assert_type(
        diagram.find_edges(hidden=False, where=lambda e: e.source.port.node == "x"),
        tuple[GraphEdge, ...],
    )
    assert_type(diagram.edge(1), GraphEdge)
    assert_type(diagram.edge(1).source, GraphEndpoint)
    assert_type(diagram.edge(1).source.port, Port)
    assert_type(diagram.node("x").tags, frozenset[str])


def select(content: SelectableText, code: Code, text: Text) -> None:
    assert_type(content.highlight("x").anchor("name", "x"), SelectableText)
    assert_type(code.highlight("x"), Code)
    assert_type(text.highlight("x"), Text)


def compose(counter: Variable[int], node: LayoutNode) -> None:
    term = TextSpan.code("name", key="variable").link_to("glossary")
    heading = Text.compose("The ", term, " variable").tag("header")
    assert_type(heading, Text)
    assert_type(counter.inline().link_to("glossary"), InlineField)
    assert_type(counter.set(2, key="two").inline(), InlineField)
    body = Text.compose(term, " occurs ", counter.inline(), " times")
    assert_type(body, SelectableText)
    assert_type(body.highlight("times"), SelectableText)
    grid = Grid(
        GridRow(GridCell(heading, keep_together=True), body),
        columns=[ColumnWidth(weight=1)] * 2,
        reflow=True,
    )
    assert_type(grid.shared_width(SharedWidthGroup(), alignment="leading"), View)
    if isinstance(node.decisions, GridDecisions):
        assert_type(node.decisions.column_widths, tuple[Length, ...])


def format_present_values(count: Counter, topic: Variable[str | None]) -> None:
    def page(n: int) -> str:
        return f"p. {n:02d}"

    occurrence = count.occurrence("first")
    assert_type(count.inline(format=page), InlineField)
    assert_type(count.view(format=lambda n: str(n + 1)), View)
    assert_type(occurrence.inline(format=page), InlineField)
    assert_type(occurrence.view(format=page), View)
    assert_type(occurrence.label(format=page), View)
    assert_type(topic.inline(format=str.upper), InlineField)
    assert_type(topic.set(None, key="clear").inline(format=str.upper), InlineField)
    count.inline(format=str.upper)  # type: ignore[arg-type]
    topic.inline(format=page)  # type: ignore[arg-type]
    count.set("two", key="next")  # type: ignore[arg-type]


def format_union(mixed: Variable[int | str]) -> None:
    def render(value: int | str) -> str:
        return str(value)

    captured = mixed.set(1, key="one")
    assert_type(mixed.view(format=render), View)
    assert_type(mixed.inline(format=render), InlineField)
    assert_type(captured.label(format=render), View)
    assert_type(captured.inline(format=render), InlineField)
    mixed.inline(format=str.upper)  # type: ignore[arg-type]
