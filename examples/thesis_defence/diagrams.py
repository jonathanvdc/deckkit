"""Small editable graphs reused in the talk and the backup slides."""

from __future__ import annotations

from enum import auto
from functools import cache

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Beside,
    BesidePath,
    Label,
    OuterChannel,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.constraints import (
    AlignX,
    AlignY,
    Below,
    Between,
    DistributeX,
    DistributeY,
    Pin,
    RightOf,
)
from deckkit.geometry import RelativePoint
from deckkit.graphs import (
    Align,
    Automatic,
    Distributed,
    Edge,
    EdgeEndpoint,
    Graph,
    GraphElements,
    GraphEvolution,
    KeepPositions,
    LayeredLayout,
    LayerOrder,
    NodeGroup,
    Port,
    RelativeLayout,
    SameLayer,
    Side,
)
from deckkit.themes import CodeFont
from deckkit.units import pt
from deckkit.views import (
    Grid,
    GridRow,
    Inline,
    Rectangle,
    Text,
    TextSpan,
    View,
)

from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    PAPER,
    RED,
    ROSE,
    TEAL,
    block,
    code,
    column,
    identifier,
    label,
    reveal,
    row,
    symbol,
    text,
)


def rewrite_rules(size, color, focus=None):
    def cell(value):
        snippet = code(value, size, color)
        if value == focus:
            return snippet.highlight(value, foreground=TEAL, background=MINT)
        return snippet

    return Grid(
        *(
            GridRow(cell(name), cell(before), symbol("⇒", size, color), cell(after))
            for name, before, after in (
                ('"pow n"', "pow(x, n)", "x * pow(x, n - 1)"),
                ('"mul 2"', "2 * y", "y + y"),
            )
        ),
        horizontal_spacing=pt(size),
        vertical_spacing=pt(3),
        vertical_alignment="first_baseline",
    ).key("rewrite-rules")


def bound_variable(index, prefix=""):
    return Text.compose(
        prefix + "•", TextSpan.subscript(str(index)), text_role="code"
    ).font(face=CodeFont, weight="bold")


def binder_caption():
    return Text.compose(
        Inline(bound_variable(0), key="index"),
        " = ",
        identifier("i"),
        "      ",
        Inline(bound_variable(1), key="accumulator"),
        " = ",
        identifier("a"),
    )


SOURCE = "2 * pow(v, 3)"
RESULT = "2 * v * pow(v, 2)"


def edge(source, target, *, gap=7):
    return Edge(
        source,
        target,
        key=f"{source}-to-{target}",
        stroke=GRAY,
        gap=pt(gap),
    )


def enode(value, width, fill, *, height=36, size=18):
    """One operator or literal, rendered as editable text on a solid outline."""
    return (
        symbol(value, size, PAPER if fill == RED else INK)
        .frame(width=pt(width), height=pt(height))
        .background(
            Rectangle(fill=fill, corner_radius=pt(5), stroke=Stroke(INK, pt(1)))
        )
    )


def eclass(members, *, name=None, outlined=True):
    """Keep space for later alternatives as the dotted outline grows."""
    outline: View = Rectangle(
        fill_opacity=0,
        stroke=Stroke(GRAY, pt(1.7), dash=(pt(0.25), pt(4)), line_cap="round"),
    ).key("boundary")
    if name is not None:
        tag = (
            symbol(name, 15, PAPER)
            .frame(width=pt(20), height=pt(20))
            .background(Rectangle(fill=INK, corner_radius=pt(10)))
        )
        outline = outline.overlay(
            tag.offset(x=pt(13), y=pt(-6)), alignment=RelativePoint.top_right
        )
    return NodeGroup(
        members,
        padding=pt(5),
        background=reveal(outline, outlined),
        reserve_hidden=True,
        enclosure="visible",
    ).tag("e-class")


def operand(
    source,
    member,
    target,
    *,
    aligned=False,
    key=None,
    route="straight",
    destination=None,
):
    """Pin the aligned chain and spread other operands along each side."""
    policy = Side if aligned else Distributed
    return Edge(
        Port(source, member, attachment=policy("bottom")),
        Port(target, attachment=destination or policy("top")),
        key=key or f"{source}-to-{target}",
        stroke=Stroke(GRAY, pt(1.6)),
        route=route,
    ).tag("operand")


class Analysis(StepEnum):
    QUESTION = auto()
    RULES = auto()
    LEAVES = auto()
    POWER = auto()
    PRODUCT = auto()
    ROOT = auto()
    LIMITS = auto()


class Rewrite(StepEnum):
    ORIGINAL = auto()
    PRODUCT = auto()
    SUM = auto()


@cache
def _rewrites(costs: Analysis | None, *, compact=False) -> GraphEvolution[Rewrite]:
    """Each rewrite adds an operator to the class containing its equivalent."""

    def item(value, fill):
        size = 18 if value not in ("×", "+") else 23
        if compact:
            return enode(value, 37, fill, height=26, size=size - 3)
        return enode(value, 46, fill, size=size)

    def op(value):
        return item(value, MIST)

    nodes = {
        "a": eclass({"times": op("×"), "plus": op("+")}, name="a"),
        "b": eclass({"two": item("2", MINT)}, name="b"),
        "c": eclass({"times": op("×"), "pow": op("pow")}, name="c"),
        "d": eclass({"var": item("v", ROSE)}, name="d"),
        "e": eclass({"three": item("3", MINT)}, name="e"),
        "f": eclass({"pow": op("pow")}, name="f"),
    }

    # Both operands of the addition reference c. Separate ports keep them legible.
    guide = Automatic(avoid_labels=costs is not None)
    links = [
        operand("a", "times", "b", route=guide),
        operand("a", "times", "c"),
        operand("c", "pow", "d", route=guide).tag("power-input"),
        operand("c", "pow", "e", route=guide).tag("power-input"),
        operand("c", "times", "f"),
        operand("c", "times", "d", key="mul-to-d"),
        operand("f", "pow", "d"),
        operand("f", "pow", "b"),
        operand("a", "plus", "c", key="sum-left"),
        operand("a", "plus", "c", key="sum-right"),
    ]

    # Mark each operand at the slot assigned to its own edge.
    annotations = [
        Label(
            EdgeEndpoint(key, "start"),
            Rectangle(fill=INK, corner_radius=pt(2)).frame(width=pt(4), height=pt(4)),
            key=f"slot-{key}",
        )
        for key in ("sum-left", "sum-right")
    ]
    if costs is not None:
        for key, value, threshold in (
            ("b", 1, Analysis.LEAVES),
            ("d", 1, Analysis.LEAVES),
            ("e", 1, Analysis.LEAVES),
            ("f", 12, Analysis.POWER),
            ("c", 12, Analysis.PRODUCT),
            ("a", 16, Analysis.ROOT),
        ):
            left = key in ("a", "b", "f")
            annotations.append(
                Label(
                    Port(key),
                    symbol(str(value), 18, RED),
                    placement=Beside(
                        "left" if left else "right", gap=pt(9), allow_sliding=True
                    ),
                    key=f"cost-{key}",
                    visible=costs >= threshold,
                ).tag("cost")
            )
    graph = Graph(
        nodes,
        links,
        layout=LayeredLayout(
            node_spacing=pt(30 if compact else 46),
            layer_spacing=pt(26 if compact else 34),
            constraints=[
                SameLayer("b", "d", "e"),
                Align("a", "c"),
            ],
        ),
        annotations=annotations,
    )
    return GraphEvolution.revealing(
        graph,
        {
            Rewrite.ORIGINAL: GraphElements(),
            Rewrite.PRODUCT: GraphElements(nodes=["f"], members=[("c", "times")]),
            Rewrite.SUM: GraphElements(members=[("a", "plus")]),
        },
    )


def egraph(phase: Rewrite = Rewrite.ORIGINAL, *, costs: Analysis | None = None):
    return _rewrites(costs).at(phase).frame(width=pt(366), height=pt(286))


class RewriteCycle(StepEnum):
    INPUT = auto()
    CONSTRUCT = auto()
    REWRITE = auto()
    REPEAT = auto()
    EXTRACT = auto()


class Programmable(StepEnum):
    CYCLE = auto()
    STRATEGIES = auto()
    PARALLEL = auto()


def _cycle_stage(phase, title):
    return column(
        text(title, 19, RED, True),
        _rewrites(None, compact=True).at(phase).frame(width=pt(221), height=pt(227)),
        align="center",
        gap=7,
    )


def _cycle_versions() -> GraphEvolution[RewriteCycle]:
    cycle = Graph(
        {
            "input": code(SOURCE, 16),
            "build": _cycle_stage(Rewrite.ORIGINAL, "Build e-graph"),
            "rewrite": _cycle_stage(Rewrite.SUM, "E-match + rewrite"),
            "extract": column(label("Extract"), code(RESULT, 16), gap=7),
        },
        [
            edge("input", "build"),
            edge("build", "rewrite"),
            edge("rewrite", "extract"),
            Edge(
                Anchor("rewrite", RelativePoint.bottom),
                Anchor("build", RelativePoint.bottom),
                key="feedback",
                constrain=False,
                route=OuterChannel(
                    "repeat", "bottom", clearance=pt(16), around="endpoints"
                ),
                stroke=RED,
                gap=pt(3),
            ),
        ],
        layout=LayeredLayout(direction="right", layer_spacing=pt(39)),
        annotations=[
            Label(
                PathAnchor("feedback", segment="longest"),
                text("Repeat until saturation", 18, RED, True),
                key="repeat-caption",
                placement=BesidePath(side="below", gap=pt(6)),
            )
        ],
    )
    return GraphEvolution.revealing(
        cycle,
        {
            RewriteCycle.INPUT: GraphElements(),
            RewriteCycle.CONSTRUCT: GraphElements(nodes=["build"]),
            RewriteCycle.REWRITE: GraphElements(nodes=["rewrite"]),
            RewriteCycle.REPEAT: GraphElements(edges=["feedback"]),
            RewriteCycle.EXTRACT: GraphElements(nodes=["extract"]),
        },
    )


CYCLE_VERSIONS = _cycle_versions()


def rewrite_cycle(step: RewriteCycle | Programmable):
    phase = step if isinstance(step, RewriteCycle) else RewriteCycle.EXTRACT
    return column(
        rewrite_rules(16, BLUE) if isinstance(step, RewriteCycle) else None,
        CYCLE_VERSIONS.at(phase),
        row(
            reveal(
                block("Saturation strategies", 255, 44, MIST),
                step >= Programmable.STRATEGIES,
            ),
            reveal(
                block("Parallel matching + rewriting", 295, 44, MINT),
                step >= Programmable.PARALLEL,
            ),
        )
        if isinstance(step, Programmable)
        else None,
        align="center",
        gap=16,
    )


class Fold(StepEnum):
    SUM = "Start with an array sum"
    MULTIPLY = "x = x * 1"
    CONSTRUCT = "f(i) = build(N, f)@i"
    FILL = "fill(c) = build(N, λi. c)"
    DOT = "Recognize the dot product"
    EXTRACT = "Extract the library call"


def fold_graph(step: Fold | None = None):
    """Show the sum alone, or reserve space for the full rewrite sequence."""

    def item(value, width=36, fill=MIST):
        return enode(value, width, fill, height=29, size=16)

    def single(value, width=36, fill=MIST):
        return eclass({"op": item(value, width, fill)})

    fold = {"fold": item("ifold N", 78)}
    load = {"index": item(bound_variable(0, "xs@"), 56, MINT)}
    if step is not None:
        fold["dot"] = item("dot", 52, RED if step is Fold.EXTRACT else MINT)
        load["times"] = item("×", 36, ROSE)

    nodes = {
        "fold": eclass(fold),
        "zero": single("0", fill=MINT),
        "lambda": single("λa"),
        "xs": single("xs", 42, RED if step is Fold.EXTRACT else MINT),
        "index": single("λi"),
        "add": single("+"),
        "a": single(bound_variable(1), fill=MINT),
        "load": eclass(load),
    }
    links = [
        operand("fold", "fold", "zero"),
        operand("fold", "fold", "lambda"),
        operand("fold", "fold", "xs"),
        operand("lambda", "op", "index"),
        operand("index", "op", "add"),
        operand("add", "op", "a"),
        operand("add", "op", "load"),
    ]
    if step is None:
        return Graph(
            nodes,
            links,
            layout=LayeredLayout(
                node_spacing=pt(34),
                layer_spacing=pt(25),
                constraints=[
                    LayerOrder("zero", "lambda", "xs"),
                    Align(
                        Port("fold", "fold", side="bottom"),
                        "lambda",
                        "index",
                        "add",
                        strength="strong",
                    ),
                    Between("add", "a", "load", "x"),
                    RightOf("load", "a", gap=pt(48)),
                ],
            ),
        )

    nodes |= {
        "one": eclass(
            {
                "literal": item("1", 36, RED if step is Fold.EXTRACT else MINT),
                "index": item(bound_variable(0, "@"), 38, ROSE),
            }
        ),
        "array": eclass(
            {
                "build": item("build N", 76),
                "fill": item("fill", 46, RED if step is Fold.EXTRACT else MINT),
            }
        ),
        "body": single("λj"),
    }
    # Share rows with the rewrite on the right, keeping the vertical
    # lambda chain and the two operands aligned as alternatives appear.
    layout = RelativeLayout(
        [
            Pin("zero", x=pt(10), anchor=RelativePoint.left),
            Pin("fold", y=pt(0), anchor=RelativePoint.top),
            DistributeY("fold", "lambda", "index", "add", "load", "one", gap=pt(21)),
            AlignY("zero", "lambda", "xs"),
            DistributeX("zero", "lambda", "xs", gap=pt(20)),
            AlignX("zero", "a"),
            AlignX("lambda", "index", "add"),
            AlignX("fold", "load"),
            AlignY("a", "load"),
            RightOf("load", "a", gap=pt(20)),
            AlignY("index", "array"),
            AlignY("add", "body"),
            AlignX("array", "body", "one"),
            RightOf("array", "index", gap=pt(74)),
        ]
    )
    links += [
        operand("load", "times", "one"),
        Edge(
            Port("load", "times", side="right"),
            Port("load", attachment=Side("top", at=0.78)),
            key="reuse-load",
            stroke=GRAY,
            constrain=False,
        ).tag("operand"),
        operand("array", "build", "body"),
        operand("body", "op", "one"),
        operand("array", "fill", "one"),
        Edge(
            Port("one", "index", side="right"),
            Port("array", side="right"),
            key="index-array",
            stroke=GRAY,
            route=OuterChannel("return", "right", clearance=pt(16)),
        ).tag("operand"),
        operand("fold", "dot", "xs", key="dot-xs"),
        operand("fold", "dot", "array"),
    ]
    rewrites = GraphEvolution.revealing(
        Graph(nodes, links, layout=layout),
        {
            Fold.SUM: GraphElements(),
            Fold.MULTIPLY: GraphElements(nodes=["one"], members=[("load", "times")]),
            Fold.CONSTRUCT: GraphElements(
                nodes=["array", "body"], members=[("one", "index")]
            ),
            Fold.FILL: GraphElements(members=[("array", "fill")]),
            Fold.DOT: GraphElements(members=[("fold", "dot")]),
        },
    )
    return step.latest(rewrites.versions).frame(width=pt(375), height=pt(340))


class Incremental(StepEnum):
    INITIAL = auto()
    SQUARE = auto()
    CUBE = auto()
    PRODUCT = auto()
    QUESTION = auto()


def _power_versions(*, named=False) -> GraphEvolution[Incremental]:
    """The old square and the new cube share the variable v."""

    def power(*, reverse=False):
        members = {
            "pow": enode("pow", 54, MIST),
            "times": enode("×", 42, MIST, size=22),
        }
        return eclass(
            dict(reversed(members.items())) if reverse else members,
            name=("c" if reverse else "a") if named else None,
        )

    nodes = {
        "square": power(reverse=True),
        "two": eclass({"n": enode("2", 42, MINT)}, name="e" if named else None),
        "v": eclass({"var": enode("v", 72, ROSE)}, name="d" if named else None),
    }
    links = [
        operand("square", "pow", "two"),
        operand("square", "pow", "v"),
        # Keep the left half of v free for the two cube operands.
        operand("square", "times", "v", key="square-left", destination=Side("top")),
        operand("square", "times", "v", key="square-right"),
    ]
    previous = RelativeLayout(
        [
            Pin("v", x=pt(160), y=pt(238)),
            AlignY("v", "two"),
            RightOf("two", "v", gap=pt(80)),
            Between("square", "v", "two", "x", fraction=0.64),
            Below("v", "square", gap=pt(64)),
        ]
    )
    square = GraphEvolution.revealing(
        Graph(nodes, links, layout=previous),
        {
            Incremental.INITIAL: GraphElements(),
            Incremental.SQUARE: GraphElements(members=[("square", "times")]),
        },
    )
    # Preserve the initial square even when jumping straight to the cube.
    cube = Graph(
        {
            **nodes,
            "cube": power(),
            "three": eclass({"n": enode("3", 42, MINT)}, name="b" if named else None),
        },
        [
            *links,
            operand("cube", "pow", "three"),
            operand("cube", "pow", "v"),
            operand("cube", "times", "v", key="reuse-v"),
            operand("cube", "times", "square"),
        ],
        layout=LayeredLayout(
            constraints=[
                KeepPositions(previous, *nodes, strength="required"),
                SameLayer("three", "v"),
                RightOf("v", "three", gap=pt(60)),
                Between("cube", "three", "v", "x"),
                Below("square", "cube", gap=pt(56)),
            ]
        ),
    )
    product = GraphEvolution.revealing(
        cube,
        {
            Incremental.CUBE: GraphElements(),
            Incremental.PRODUCT: GraphElements(members=[("cube", "times")]),
        },
    )
    return square.then(product)


POWER_VERSIONS = _power_versions()
ACTIVE_CLASSES = _power_versions(named=True).at(Incremental.PRODUCT)


def incremental_graph(step: Incremental):
    return (
        step.latest(POWER_VERSIONS.versions)
        .key("power-graph")
        .frame(width=pt(360), height=pt(270), alignment=RelativePoint.top_left)
    )
