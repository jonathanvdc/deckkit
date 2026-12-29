"""Small editable graphs reused in the talk and the backup slides."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import auto
from functools import cache

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Beside,
    BesidePath,
    Connector,
    InlinePath,
    Label,
    OuterChannel,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.constraints import (
    AlignY,
    Below,
    Between,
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
    NodeGroup,
    Port,
    RelativeLayout,
    SameLayer,
    Side,
)
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    Grid,
    GridRow,
    Rectangle,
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
    emphasis,
    ink_on,
    node_frame,
    reveal,
    symbol,
    text,
)


@dataclass(frozen=True)
class RuleMatch:
    """One rule, the e-node it matches, and its substitution in this example."""

    name: str
    pattern: str
    replacement: str
    subject: tuple[str, str]
    before: str
    after: str

    @property
    def site(self):
        return f'"{self.name}" @ {self.subject[0]}'


POWER = RuleMatch(
    "pow n",
    "pow(x, n)",
    "x * pow(x, n - 1)",
    ("c", "pow"),
    "pow(d, 3)",
    "d * pow(d, 2)",
)
DOUBLE = RuleMatch("mul 2", "2 * y", "y + y", ("a", "times"), "2 * c", "c + c")


def _rewrite_rules(focus):
    size = 20

    def cell(value):
        snippet = code(value, size, INK)
        if value == focus:
            return snippet.style(value, emphasis(TEAL, MINT))
        return snippet

    return Grid(
        *(
            GridRow(
                symbol(f'"{rule.name}"', size, BLUE),
                cell(rule.pattern),
                symbol("⇒", size, BLUE),
                cell(rule.replacement),
            )
            for rule in (POWER, DOUBLE)
        ),
        horizontal_spacing=pt(size),
        vertical_spacing=pt(3),
        vertical_alignment="first_baseline",
    ).key("rewrite-rules")


SOURCE = "2 * pow(v, 3)"
RESULT = "2 * v * pow(v, 2)"


def edge(source, target, *, gap=7, stroke=GRAY):
    return Edge(
        source,
        target,
        key=f"{source}-to-{target}",
        stroke=stroke,
        gap=pt(gap),
    )


def enode(value, width, fill, *, height=36, size=18):
    """One operator or literal, rendered as editable text on a solid outline."""
    title = symbol(value, size, ink_on(fill))
    return node_frame(title, width, height, fill, outlined=True)


def class_tag(name):
    return (
        symbol(name, 15, PAPER)
        .frame(width=pt(20), height=pt(20))
        .background(Rectangle(fill=INK, corner_radius=pt(10)))
    )


def class_outline(scale: float = 1) -> Rectangle:
    """Mark e-classes in both diagrams and command operands."""
    return Rectangle(
        fill_opacity=0,
        stroke=Stroke(
            GRAY,
            pt(2 * scale),
            dash=(pt(0.25 * scale), pt(4.5 * scale)),
            line_cap="round",
        ),
        corner_radius=pt(8 * scale),
    )


def eclass(members, *, name=None, outlined=True):
    """Keep space for later alternatives as the dotted outline grows."""
    outline: View = class_outline().key("boundary")
    if name is not None:
        outline = outline.overlay(
            class_tag(name).offset(x=pt(13), y=pt(-6)),
            alignment=RelativePoint.top_right,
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
    departure=None,
    destination=None,
    selected=False,
    constrain=True,
):
    """Pin the aligned chain and spread other operands along each side."""
    policy = Side if aligned else Distributed
    return Edge(
        Port(source, member, attachment=departure or policy("bottom")),
        Port(target, attachment=destination or policy("top")),
        key=key or f"{source}-to-{target}",
        stroke=Stroke(RED, pt(2.6)) if selected else Stroke(GRAY, pt(1.85)),
        route=route,
        constrain=constrain,
    ).tag("operand")


class Analysis(StepEnum):
    QUESTION = auto()
    RULES = auto()
    LEAVES = auto()
    SQUARE = auto()
    CUBE = auto()
    ROOT = auto()
    LIMITS = auto()


@dataclass(frozen=True)
class Minimum:
    value: int
    member: str
    step: Analysis


# The side table in the metadata example is the result of this same analysis.
COSTS = {
    "a": Minimum(16, "times", Analysis.ROOT),
    "b": Minimum(1, "two", Analysis.LEAVES),
    "c": Minimum(12, "pow", Analysis.CUBE),
    "d": Minimum(1, "var", Analysis.LEAVES),
    "e": Minimum(1, "three", Analysis.LEAVES),
    "f": Minimum(12, "pow", Analysis.SQUARE),
}


class Rewrite(StepEnum):
    ORIGINAL = auto()
    PRODUCT = auto()
    SUM = auto()


# Highlight the same three e-nodes in the loop, the SSA walkthrough and the API.
ADDED_OPERATORS = (("a", "plus"), ("c", "times"), ("f", "pow"))


@dataclass(frozen=True)
class _GraphStyle:
    width: int
    height: int
    size: int
    spacing: int
    layers: int
    name_classes: bool = False


_DETAILED = _GraphStyle(49, 36, 20, 46, 34, name_classes=True)
_CYCLE = _GraphStyle(40, 27, 17, 32, 25)
_INSET = _GraphStyle(33, 26, 16, 29, 20)


@cache
def _rewrites(
    costs: Analysis | None,
    *,
    style: _GraphStyle = _DETAILED,
    focus: tuple[tuple[str, str], ...] = (),
    accent: Color = TEAL,
) -> GraphEvolution[Rewrite]:
    """Each rewrite adds an operator to the class containing its equivalent."""

    def group(name, **members):
        def item(key, value):
            fill = {"two": MINT, "three": MINT, "var": ROSE}.get(key, MIST)
            if (name, key) in focus:
                fill = accent
            size = style.size + (5 if value in ("×", "+") else 0)
            return enode(value, style.width, fill, height=style.height, size=size)

        # The introductory diagrams don't refer to classes by letter.
        return eclass(
            {key: item(key, value) for key, value in members.items()},
            name=name if style.name_classes else None,
        )

    nodes = {
        "a": group("a", times="×", plus="+"),
        "b": group("b", two="2"),
        "c": group("c", times="×", pow="pow"),
        "d": group("d", var="v"),
        "e": group("e", three="3"),
        "f": group("f", pow="pow"),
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
        for key, minimum in COSTS.items():
            left = key in ("a", "b", "f")
            annotations.append(
                Label(
                    Port(key),
                    symbol(
                        str(minimum.value), 21, RED if costs is minimum.step else INK
                    ),
                    placement=Beside(
                        "left" if left else "right", gap=pt(9), allow_sliding=True
                    ),
                    key=f"cost-{key}",
                    visible=costs >= minimum.step,
                ).tag("cost")
            )
    graph = Graph(
        nodes,
        links,
        layout=LayeredLayout(
            node_spacing=pt(style.spacing),
            layer_spacing=pt(style.layers),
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


def egraph(
    phase: Rewrite = Rewrite.ORIGINAL,
    *,
    costs: Analysis | None = None,
    focus: tuple[tuple[str, str], ...] = (),
    accent: Color = TEAL,
    width=366,
):
    return (
        _rewrites(costs, focus=focus, accent=accent)
        .at(phase)
        .frame(width=pt(width), height=pt(286))
    )


def rewrite_example(example, *, focus=None, show_rules=True):
    """Keep the two rules in place from the search tree to the parallel algorithm."""
    return column(
        reveal(_rewrite_rules(focus), show_rules),
        example.frame(height=pt(316)),
        align="center",
        gap=16,
    )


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


# Process flow stays visually distinct from operands, including in the
# inset beside the saturation-loop code. Return through the gaps between
# leaves so the arrow never appears to consume a variable.
_FLOW = Stroke(INK, pt(2.5))


def _flow(source, target):
    return edge(source, target, gap=4, stroke=_FLOW)


def _feedback():
    return Edge(
        Anchor("rewrite", RelativePoint(0.69, 1)),
        Anchor("build", RelativePoint(0.31, 1)),
        key="feedback",
        constrain=False,
        route=OuterChannel("repeat", "bottom", clearance=pt(16), around="endpoints"),
        stroke=_FLOW,
        gap=pt(5),
    )


def saturation_loop():
    """Recall the same graph transformation beside the library code."""
    states = _rewrites(None, style=_INSET, focus=ADDED_OPERATORS)
    return Graph(
        {"build": states.at(Rewrite.ORIGINAL), "rewrite": states.at(Rewrite.SUM)},
        [_flow("build", "rewrite"), _feedback()],
        layout=LayeredLayout(direction="right", layer_spacing=pt(45)),
        annotations=[
            Label(
                PathAnchor("build-to-rewrite", at=0.37),
                column(
                    text("E-match", 17, INK, True),
                    text("+ rewrite", 17, INK, True),
                    gap=0,
                    align="center",
                ),
                placement=BesidePath(side="above", gap=pt(10)),
                key="rewrite-label",
            ),
            Label(
                PathAnchor("feedback", segment="longest"),
                text("Repeat", 17, INK, True),
                placement=InlinePath(padding=pt(9)),
                key="repeat-label",
            ),
        ],
    )


def _cycle_stage(phase, title, *, highlight=False):
    return column(
        block(title, 221, 30, RED, 17)
        if highlight
        else text(title, 20, INK, True).frame(height=pt(30)),
        _rewrites(None, style=_CYCLE, focus=ADDED_OPERATORS)
        .at(phase)
        .frame(width=pt(221), height=pt(227)),
        align="center",
        gap=4,
    )


@cache
def _cycle_versions(controls: Programmable | None) -> GraphEvolution[RewriteCycle]:
    strategies = controls is not None and controls >= Programmable.STRATEGIES
    parallel = controls is Programmable.PARALLEL
    cycle = Graph(
        {
            "input": code(SOURCE, 17),
            "build": _cycle_stage(Rewrite.ORIGINAL, "Build e-graph"),
            "rewrite": _cycle_stage(
                Rewrite.SUM,
                "Parallel e-match + rewrite" if parallel else "E-match + rewrite",
                highlight=parallel,
            ),
            "extract": column(
                text("Extract", 21, RED, True), symbol(RESULT, 17, RED), gap=2
            ),
        },
        [
            _flow("input", "build"),
            _flow("build", "rewrite"),
            _flow("rewrite", "extract"),
            _feedback(),
        ],
        layout=LayeredLayout(direction="right", layer_spacing=pt(34)),
        annotations=[
            Label(
                PathAnchor("feedback", segment="longest"),
                block("Saturation strategies", 221, 30, RED, 17)
                if strategies
                else text("Repeat until saturation", 18, INK, True).frame(
                    height=pt(30)
                ),
                key="repeat-caption",
                placement=BesidePath(side="below", gap=pt(4)),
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


def rewrite_cycle(step: RewriteCycle | Programmable):
    if isinstance(step, RewriteCycle):
        return rewrite_example(_cycle_versions(None).at(step))
    return rewrite_example(_cycle_versions(step).at(RewriteCycle.EXTRACT))


class Incremental(StepEnum):
    INITIAL = auto()
    SQUARE = auto()
    CUBE = auto()
    PRODUCT = auto()
    QUESTION = auto()


# The side table and the two views of the graph share the same class IDs.
POWER_CLASSES = {"cube": "a", "three": "b", "two": "c", "v": "d", "square": "e"}
_DONE = {"square", "two"}
ACTIVITY = {
    name: "done" if key in _DONE else "active" for key, name in POWER_CLASSES.items()
}


def _power_versions(*, named=False, dim_previous=True) -> GraphEvolution[Incremental]:
    """The old square and the new cube share the variable v."""

    def group(key, members):
        return eclass(members, name=POWER_CLASSES[key] if named else None)

    def power(key, *, added=False):
        members = {
            "pow": enode("pow", 54, MIST),
            "times": enode("×", 42, TEAL if added else MIST, size=22),
        }
        # Put the exponent beside its own pow operator.
        if key == "square":
            members = dict(reversed(members.items()))
        return group(key, members)

    nodes = {
        "square": power("square", added=not named),
        "two": group("two", {"n": enode("2", 42, MINT)}),
        "v": group("v", {"var": enode("v", 72, ROSE)}),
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
    nodes["square"] = power("square")
    if dim_previous:
        # The variable v is still active as an operand of the cube.
        for key in _DONE:
            nodes[key] = nodes[key].opacity(0.68)
    cube = Graph(
        {
            **nodes,
            "cube": power("cube", added=not named),
            "three": group("three", {"n": enode("3", 42, MINT)}),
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
ALL_CLASSES = _power_versions(named=True, dim_previous=False).at(Incremental.PRODUCT)


def incremental_graph(step: Incremental):
    graph = step.latest(POWER_VERSIONS.versions)
    question = column(
        text("Did this e-class already exist?", 22, RED, True),
        text("→ Not an e-class analysis", 22, INK, True),
        gap=3,
    )
    cue = Label(
        Anchor("two", RelativePoint.bottom, offset_x=pt(29), offset_y=pt(48)),
        question,
        alignment=RelativePoint.top_right,
        visible=step is Incremental.QUESTION,
        key="question",
    )
    arrow = Connector(
        Anchor("question", RelativePoint.top_right, offset_x=pt(-29)),
        Anchor("two", RelativePoint.bottom),
        stroke=Stroke(RED, pt(2.25)),
        gap=pt(6),
        key="previous-class",
    )
    return (
        replace(graph, annotations=[cue, arrow])
        .key("power-graph")
        .frame(width=pt(376), height=pt(363), alignment=RelativePoint.top_left)
    )
