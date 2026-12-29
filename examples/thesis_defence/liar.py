"""The source programs, array language and changing e-graph on slides 9–13 and 61."""

from __future__ import annotations

from dataclasses import dataclass
from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import Anchor, Annotated, Connector, OuterChannel
from deckkit.canvas import Stroke
from deckkit.constraints import (
    AlignX,
    AlignY,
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
    Graph,
    GraphElements,
    GraphEvolution,
    LayeredLayout,
    LayerOrder,
    Port,
    RelativeLayout,
    SameLayer,
    Side,
)
from deckkit.themes import CodeFont
from deckkit.units import pt
from deckkit.views import (
    Inline,
    Rectangle,
    SharedWidthGroup,
    Text,
    TextSpan,
    Variants,
    View,
)

from . import illustrations as art
from .diagrams import eclass, enode, operand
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
    identifier,
    label,
    reveal,
    row,
    symbol,
    text,
)


class Recognition(StepEnum):
    RULE = auto()
    DOT = auto()
    MATCH_DOT = auto()
    NORM = auto()
    HIGHLIGHT = auto()
    TOTAL = auto()
    QUESTION = auto()
    LIAR = auto()
    MATCHES = auto()


class Programs(StepEnum):
    ORIGINAL = auto()
    REWRITTEN = auto()


@dataclass(frozen=True)
class Idiom:
    name: str
    operand: str
    term: str
    result: str
    reveal_at: Recognition

    def reduce_call(self, *, explicit_sum: bool = False) -> str:
        initial = "0, " if explicit_sum and self is TOTAL else ""
        return f"reduce(+, {initial}{self.operand})"

    @property
    def fold(self) -> str:
        return f"ifold(N, 0, λa. λi. a + {self.term})"


DOT = Idiom(
    "Dot product", "map(*, zip(xs, ys))", "xs@i * ys@i", "dot(xs, ys)", Recognition.DOT
)
NORM = Idiom(
    "Squared vector norm",
    "map(λx. x * x, xs)",
    "xs@i * xs@i",
    "dot(xs, xs)",
    Recognition.NORM,
)
TOTAL = Idiom("Array sum", "xs", "xs@i", "dot(xs, [1, 1, …])", Recognition.TOTAL)


def idioms(step: Recognition | Programs):
    # First show the mismatched second argument to reduce, then let LIAR
    # recognize the two less obvious variants together.
    compare = (
        isinstance(step, Recognition)
        and Recognition.HIGHLIGHT <= step < Recognition.MATCHES
    )
    expressions = SharedWidthGroup()
    version = step if isinstance(step, Programs) else Programs.ORIGINAL
    rewritten = version is Programs.REWRITTEN

    def example(entry: Idiom, picture: View):
        source = entry.reduce_call(explicit_sum=isinstance(step, Programs))
        definition = code(source, 22)
        if compare and entry is not DOT:
            definition = definition.style(entry.operand, emphasis(RED, ROSE))
        if isinstance(step, Recognition):
            visible = step >= entry.reveal_at
            match = step >= (
                Recognition.MATCH_DOT if entry is DOT else Recognition.MATCHES
            )
        else:
            visible = True
            match = entry is DOT or (entry is NORM and rewritten)

        # Both visits to these examples use the same space, even before
        # introducing ifold. A single click replaces all three reduce calls.
        expression = Variants(
            {
                Programs.ORIGINAL: definition,
                Programs.REWRITTEN: column(
                    code(entry.fold, 20).style("ifold", emphasis(TEAL)),
                    code(source, 16, GRAY),
                    gap=1,
                ),
            },
            selection=version,
            reserve="both",
            alignment=RelativePoint.top_left,
        )
        key = entry.reveal_at.name.lower()
        target = f"answer-{key}"
        equation = Annotated(
            row(
                expression.shared_width(expressions, alignment="leading"),
                reveal(symbol(entry.result, 22, TEAL).key(target), match),
                gap=72,
                align="top",
            ),
            Connector(
                Anchor(target, RelativePoint.left, offset_x=pt(-59)),
                Anchor(target, RelativePoint.left, offset_x=pt(-13)),
                stroke=Stroke(TEAL, pt(2.5)),
            ).tag("idiom-arrow"),
        )
        return reveal(
            row(
                picture,
                column(
                    text(entry.name, 21, INK, True).key(f"idiom-{key}").tag("idiom"),
                    equation,
                    gap=3,
                ),
                gap=14,
            ),
            visible,
        )

    indirect = column(
        example(
            NORM,
            art.fastener() if rewritten else art.fastener(threads=True, pointed=False),
        ),
        example(TOTAL, art.fastener(threads=True)),
        gap=22,
    )
    if step in (Recognition.QUESTION, Recognition.LIAR):
        # The question occupies the place where the two missing answers will appear.
        prompt = "?" if step is Recognition.QUESTION else "LIAR"
        indirect = indirect.overlay(
            art.programmer(scale=1.22, screen=prompt).frame(width=pt(240)),
            alignment=RelativePoint.right,
        )
    definition = DOT.fold if rewritten else DOT.reduce_call()
    rule = symbol(f"{DOT.result} = {definition}", 23, PAPER)
    if compare:
        rule = rule.highlight(DOT.operand, foreground=RED, background=PAPER)
    return column(
        row(
            art.hammer(),
            rule,
            gap=14,
        )
        .frame(width=pt(840), height=pt(66), alignment=RelativePoint.left)
        .background(Rectangle(fill=RED)),
        example(DOT, art.fastener()),
        indirect,
        gap=22,
    )


def bound_variable(index):
    return Text.compose("•", TextSpan.subscript(str(index)), text_role="code").font(
        face=CodeFont, weight="bold"
    )


def array_primitives(examples: tuple[View, View] | None = None):
    """The same reduction to two operators in the walkthrough and its recap."""
    compact = examples is None
    operators = (("build", BLUE), ("ifold", TEAL))
    return row(
        code("map\nreduce\nzip\njoin\nsplit\nconcat\n…", 22 if compact else 28, GRAY),
        text("→", 32 if compact else 47, RED),
        column(
            *(
                row(
                    block(
                        name,
                        98 if compact else 130,
                        48 if compact else 65,
                        color,
                        21 if compact else 26,
                        literal=True,
                    ),
                    examples[i] if examples else None,
                    gap=28,
                )
                for i, (name, color) in enumerate(operators)
            ),
            gap=24 if compact else 47,
        ),
        gap=11 if compact else 46,
    )


def binder_caption():
    return Text.compose(
        Inline(bound_variable(0), key="accumulator"),
        " = ",
        identifier("a"),
        "\u2003·\u2003",
        Inline(bound_variable(1), key="index"),
        " = ",
        identifier("i"),
    )


class Primitives(StepEnum):
    PRIMITIVES = auto()
    EXAMPLES = auto()


def minimalist(step: Primitives):
    def example(call, expansion, color):
        return reveal(
            column(
                code(call, 25),
                symbol(f"= {expansion}", 25, color),
                gap=4,
            ).frame(width=pt(430), alignment=RelativePoint.left),
            step >= Primitives.EXAMPLES,
        )

    return array_primitives(
        (
            example("build(3, f)", "[f(0), f(1), f(2)]", BLUE),
            # Use the argument order of every call on the following slides.
            example("ifold(3, init, f)", "f(f(f(init, 0), 1), 2)", TEAL),
        )
    )


class Fold(StepEnum):
    SUM = auto()
    MULTIPLY = auto()
    CONSTRUCT = auto()
    FILL = auto()
    DOT = auto()
    EXTRACT = auto()


def fold_graph(step: Fold | None = None):
    """Show the sum alone, or reserve space for the full rewrite sequence."""

    def item(value, width=36, fill=MIST, *, introduced=None):
        if step is not None and step is introduced:
            fill = TEAL
        return enode(value, width, fill, height=33, size=18)

    def single(value, width=36, fill=MIST):
        return eclass({"op": item(value, width, fill)})

    compact = step is None
    extracting = step is Fold.EXTRACT

    def extracted(fill):
        return RED if extracting else fill

    fold = {"fold": item("ifold N", 84)}
    load = {"index": item("@", 38, MIST, introduced=Fold.SUM)}
    if not compact:
        fold["dot"] = item("dot", 52, extracted(MIST), introduced=Fold.DOT)
        load["times"] = item("×", 36, MIST, introduced=Fold.MULTIPLY)

    nodes = {
        "fold": eclass(fold),
        "zero": single("0", fill=MINT),
        "lambda": single("λa"),
        "xs": single("xs", 42, extracted(ROSE)),
        "index": single("λi"),
        "add": single("+"),
        # The speaker numbers binders from the outside in.
        "a": single(bound_variable(0), fill=ROSE),
        "i": single(bound_variable(1), fill=ROSE),
        "load": eclass(load),
    }
    links = [
        operand("fold", "fold", "zero", departure=Side("bottom", at=0.18)),
        operand("fold", "fold", "lambda", aligned=True),
        operand("lambda", "op", "index"),
        operand("index", "op", "add"),
        operand("add", "op", "a"),
        operand(
            "add", "op", "load", destination=None if compact else Side("top", at=0.23)
        ),
        # Both indexing operators take an array and the same bound index.
        # These are references back to existing classes, outside the spine.
        operand(
            "load",
            "index",
            "xs",
            departure=Side("top", at=0.82),
            destination=Side("bottom", at=0.25),
            constrain=False,
        ),
        operand(
            "load",
            "index",
            "i",
            departure=Side("right") if compact else Side("bottom"),
            destination=Side("left") if compact else Distributed("top"),
            constrain=False,
        ),
    ]
    if compact:
        return Graph(
            nodes,
            links,
            layout=LayeredLayout(
                node_spacing=pt(24),
                layer_spacing=pt(25),
                constraints=[
                    SameLayer("zero", "lambda", "xs"),
                    SameLayer("a", "load", "i"),
                    LayerOrder("zero", "lambda", "xs"),
                    LayerOrder("a", "load", "i"),
                    Align(
                        Port("fold", "fold", side="bottom"),
                        "lambda",
                        "index",
                        "add",
                        strength="strong",
                    ),
                    Between("add", "a", "load", "x"),
                    RightOf("load", "a", gap=pt(30)),
                ],
            ),
        )

    nodes |= {
        "one": eclass(
            {
                "literal": item("1", 36, extracted(MINT)),
                "index": item("@", 38, MIST),
            }
        ),
        "array": eclass(
            {
                "fill": item("fill", 52, extracted(MIST), introduced=Fold.FILL),
                "build": item("build N", 83, introduced=Fold.CONSTRUCT),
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
            DistributeY("fold", "lambda", "index", "add", "load", "i", gap=pt(21)),
            AlignY("zero", "lambda", "xs"),
            DistributeX("zero", "lambda", "xs", gap=pt(16)),
            AlignX("zero", "a"),
            AlignX("lambda", "index", "add"),
            Between("fold", "lambda", "xs", "x", fraction=0.45),
            AlignY("a", "load", "one"),
            Between("i", "load", "one", "x"),
            RightOf("load", "a", gap=pt(52)),
            AlignY("index", "array"),
            AlignY("add", "body"),
            AlignX("array", "one"),
            AlignX("body", "one", at=1),
            RightOf("array", "index", gap=pt(84)),
        ]
    )
    links += [
        operand(
            "load", "times", "one", departure=Side("right"), destination=Side("left")
        ),
        operand("one", "index", "i"),
        operand(
            "load",
            "times",
            "load",
            key="reuse-load",
            departure=Side("right", at=0.2),
            destination=Side("top", at=0.78),
            route=Automatic(),
            constrain=False,
        ),
        operand("array", "build", "body"),
        operand("body", "op", "one"),
        operand("array", "fill", "one", selected=extracting),
        operand(
            "one",
            "index",
            "array",
            key="index-array",
            departure=Side("right"),
            destination=Side("right"),
            route=OuterChannel("return", "right", clearance=pt(16)),
        ),
        operand("fold", "dot", "xs", key="dot-xs", selected=extracting),
        operand(
            "fold", "dot", "array", destination=Side("top", at=0.2), selected=extracting
        ),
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
    return step.latest(rewrites.versions).frame(width=pt(375), height=pt(375))


def rewrites(step: Fold):
    expressions = {
        Fold.SUM: "xs@i",
        Fold.MULTIPLY: "xs@i * 1",
        Fold.CONSTRUCT: "xs@i * build(N, λj. 1)@i",
        Fold.FILL: "xs@i * fill(1)@i",
    }

    def expression(start, term):
        indent = "\n  " if start >= Fold.CONSTRUCT else " "
        line = code(f"ifold(N, 0, λa.λi.{indent}{term} + a)", 18, GRAY, leading=1.18)
        if step is start or (start is Fold.FILL and step is Fold.DOT):
            return line.style(term, emphasis(TEAL, MINT))
        return line

    # Keep the rules in one place as the list grows. On the last click the
    # entire field takes the same red as the extracted path in the graph.
    rule = (
        Variants(
            {
                Fold.SUM: code("", 20),
                Fold.MULTIPLY: code("x = x * 1", 27, PAPER),
                Fold.CONSTRUCT: code("x = (λa. x)(y)\nf(i) = build(N, f)@i", 23, PAPER),
                Fold.FILL: code("fill(c) = build(N, λi. c)", 23, PAPER),
                Fold.DOT: code(
                    "dot(A, B) =\n  ifold(N, 0, λa.λi. A@i * B@i + a)", 19, PAPER
                ).style("dot(A, B)", emphasis(PAPER)),
                Fold.EXTRACT: symbol("dot(xs, fill(1))", 24, PAPER),
            },
            selection=step,
            reserve="both",
            alignment=RelativePoint.center,
        )
        .padding(pt(13))
        .background(Rectangle(fill=RED if step is Fold.EXTRACT else INK))
    )

    return row(
        column(
            label("Expressions in the e-graph"),
            *(
                reveal(expression(start, term), step >= start)
                for start, term in expressions.items()
            ),
            reveal(rule, step > Fold.SUM),
            gap=18,
        ),
        fold_graph(step),
        gap=49,
    )
