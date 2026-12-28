"""The 29-slide talk. Each function describes one slide or a recurring composition."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    BesidePath,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.charts import LineSegment, SeriesKeys
from deckkit.geometry import RelativePoint
from deckkit.graphs import Edge, Graph, GraphElements, GraphEvolution, TreeLayout
from deckkit.structure import CurrentOutline, SlideLink
from deckkit.units import pt
from deckkit.views import (
    CodeSelection,
    Ellipse,
    Grid,
    GridRow,
    InlineField,
    SharedWidthGroup,
    Text,
    Variants,
    View,
)

from . import charts, circuits, diagrams
from . import illustrations as art
from .diagrams import RESULT, SOURCE, Fold, Rewrite, egraph, fold_graph
from .listings import COMMAND_VERSIONS, COMMANDS, INDEPENDENT_ADDS, REMOVED_ADD
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    PAPER,
    RED,
    ROSE,
    TEAL,
    Page,
    at,
    block,
    box,
    code,
    column,
    identifier,
    label,
    panel,
    reveal,
    row,
    stage,
    symbol,
    text,
)

AUTHOR = "Jonathan Van der Cruysse"


TOPICS = {
    "introduction": (("Introduction", "traditional"),),
    "equality": (("Equality saturation", "equality"),),
    "contributions": (
        ("Latent idiom recognition", "liar"),
        ("Hardware sharing", "skeleshare"),
        ("Programmable, parallel EqSat", "foresight"),
    ),
    "conclusion": (("Conclusion", "conclusion"),),
}
Agenda = StepEnum.from_values("Agenda", ["title", *TOPICS])


def cover(step: StepEnum):
    topics = [
        reveal(
            row(
                text("→", 24, art.STRAW) if i else None,
                column(
                    *(
                        text(title, 20, PAPER, True).link_to(key, optional=True)
                        for title, key in links
                    ),
                    gap=3,
                ),
                gap=24,
            ),
            step >= Agenda(name),
        )
        for i, (name, links) in enumerate(TOPICS.items())
    ]
    return stage(
        box(960, 540, RED),
        at(
            text(
                "Cross-Abstraction Equality Saturation\nfor Idiom Recognition and Hardware Sharing",
                43,
                PAPER,
                True,
            ),
            50,
            135,
            RelativePoint.left,
        ),
        at(art.haystack(on_red=True), 817, 411),
        at(row(*topics, gap=20), 50, 294, RelativePoint.left),
        at(text(AUTHOR, 24, PAPER, True), 50, 455, RelativePoint.left),
        at(
            text("McGill University    /    Tuesday, March 10, 2026", 19, PAPER),
            50,
            490,
            RelativePoint.left,
        ),
        w=960,
        h=540,
    )


def chapter(number, name, authors, paper, venue, illustration):
    return Page(
        "",
        stage(
            box(960, 540, RED),
            at(box(665, 540, PAPER), 0, 0, RelativePoint.top_left),
            at(
                column(
                    label(f"Contribution {number}    /    Chapter {number + 3}"),
                    text(name, 65, INK, True),
                    text(paper, 26, INK, True),
                    text(authors, 20, GRAY),
                    text(venue, 18, RED, True),
                    gap=22,
                )
                .frame(width=pt(565), alignment=RelativePoint.left)
                .grouped(f"{name} publication"),
                50,
                265,
                RelativePoint.left,
            ),
            at(
                column(
                    text(f"{number:02}", 110, PAPER, True),
                    illustration.frame(width=pt(202), height=pt(202)).background(
                        Ellipse(fill=PAPER)
                    ),
                    align="center",
                    gap=15,
                ).grouped("Chapter number"),
                812,
                265,
            ),
            w=960,
            h=540,
        ),
    )


def ingredients(name, *items, resources=None):
    return Page(
        name,
        column(
            row(
                *(
                    column(picture, text(title, 23, INK, True), align="center", gap=22)
                    .frame(width=pt(260))
                    .link_to(key, optional=True)
                    for title, picture, key in items
                ),
                gap=30,
            ),
            resources,
            align="center",
            gap=45,
        ),
    )


class Traditional(StepEnum):
    SOURCE = auto()
    TARGET = auto()
    TRANSLATION = auto()
    COMPILER = auto()

    @property
    def show_translation(self) -> bool:
        return self >= Traditional.TRANSLATION


class Modern(StepEnum):
    HARDWARE = auto()
    QUESTION = auto()
    EQUALITY = auto()

    @property
    def show_translation(self) -> bool:
        return self >= Modern.QUESTION


def workflow(step: Traditional | Modern):
    modern = isinstance(step, Modern)
    source = "MatMul(A, B)" if modern else SOURCE
    if modern:
        target = column(art.chip("TPU"), art.chip("FPGA"), gap=18)
        middle = "Equality saturation" if step is Modern.EQUALITY else "Compiler?"
        show_middle = step.show_translation
    else:
        target = column(
            art.chip("CPU"),
            code("mul  x1, x0, x0\nmul  x1, x1, x0\nlsl  x0, x1, #1", 20),
            align="center",
        )
        middle = "Compiler"
        show_middle = step is Traditional.COMPILER
    return row(
        column(art.programmer(), code(source, 22), align="center").frame(width=pt(214)),
        reveal(
            column(
                reveal(text(middle, 25, RED, True), show_middle),
                row(box(284, 3, RED), text("→", 36, RED), gap=0),
                gap=0,
                align="center",
            ),
            step.show_translation,
        ),
        reveal(target.frame(width=pt(214)), modern or step >= Traditional.TARGET),
        gap=44,
    )


class Workloads(StepEnum):
    EARLY = auto()
    CPU = auto()
    TRAINING = auto()


def history_topic(key: str, topic: str) -> InlineField:
    """Show the backup chart's slide number only when it is in this deck."""
    jump = SlideLink(key, optional=True)

    def reference(context):
        outline = context.environment[CurrentOutline]
        target = jump.resolve(outline) if outline else None
        return f"{topic} (slide {target.number})" if target else topic

    return InlineField(reference, link=jump)


def workloads(step: Workloads):
    # Only the two break years are labelled in the original schematic.
    start = (1996, 0.05)
    bend = (2004, 0.59)
    training = (2012, 0.26)
    cpu = SeriesKeys("CPU")
    ai = SeriesKeys("Training")
    plot = charts.schematic(
        charts.trend(
            cpu.name,
            [start, bend, (2007, 0.68), (2012, 0.75), (2021, 0.82)],
            BLUE,
            segment=lambda a, b: LineSegment(
                starts_run=a == bend, visible=b[0] <= bend[0] or step >= Workloads.CPU
            ),
        ),
        charts.trend(
            ai.name,
            [start, training, (2013, 0.38), (2021, 1)],
            RED,
            visible=step >= Workloads.TRAINING,
        ),
        years=(start[0], 2021),
        title="Time",
    ).key("history")
    return Annotated(
        plot,
        Label(
            Anchor.descendant("history", cpu.vertex(bend[0]), offset_y=pt(-15)),
            text(str(bend[0]), 18, BLUE, True),
            alignment=RelativePoint.bottom,
        ),
        Label(
            PathAnchor.descendant("history", cpu.run(bend[0]), segment=1, at=0.88),
            text("CPU performance", 19, BLUE, True),
            placement=BesidePath("above", gap=pt(18)),
        ),
        Label(
            Anchor.descendant("history", ai.vertex(training[0]), offset_y=pt(16)),
            text(str(training[0]), 18, RED, True),
            alignment=RelativePoint.top,
        ),
        Label(
            PathAnchor.descendant("history", ai.run(start[0]), segment=2, at=0.48),
            text("AI training compute", 19, RED, True),
            placement=BesidePath("right_of_path", gap=pt(32)),
        ),
    )


class PhaseOrder(StepEnum):
    SOURCE = auto()
    CHOICES = auto()
    TERMS = auto()
    PREFERRED = auto()


def phase_order(step: PhaseOrder):
    outputs = (RESULT, "pow(v, 3) + pow(v, 3)")
    next_terms = (
        "2 * v * v * pow(v, 1)",
        "v * pow(v, 2) + v * pow(v, 2)",
        "v * pow(v, 2) + pow(v, 3)",
        "pow(v, 3) + v * pow(v, 2)",
    )
    choices = {f"choice-{i}": code(term, 16) for i, term in enumerate(outputs)}
    width = SharedWidthGroup()
    terms = {
        f"term-{i}": code(
            term, 16, RED if step is PhaseOrder.PREFERRED and i == 0 else INK
        ).shared_width(width, alignment="leading")
        for i, term in enumerate(next_terms)
    }
    links = []
    labels = []

    def branch(source, target, rule, *, inline=False, side="above"):
        key = f"{source}-to-{target}"
        links.append(
            Edge(
                Anchor(source, RelativePoint.right),
                Anchor(target, RelativePoint.left),
                key=key,
                route="straight",
                stroke=GRAY,
                gap=pt(9),
                label_clearance=pt(10 if inline else 24),
            )
        )
        labels.append(
            Label(
                PathAnchor(key),
                symbol(rule, 15, BLUE),
                key=f"rule-{key}",
                placement=InlinePath(padding=pt(5))
                if inline
                else BesidePath(
                    side="auto", allow_sliding=True, preferred_side=side, gap=pt(8)
                ),
                rotation="tangent" if inline else None,
            ).tag("rewrite-item")
        )

    branch("source", "choice-0", "pow n", inline=True)
    branch("source", "choice-1", "mul 2", inline=True)
    branch("choice-0", "term-0", "pow n")
    branch("choice-0", "term-1", "mul 2", side="below")
    branch("choice-1", "term-2", "pow n")
    branch("choice-1", "term-3", "pow n", side="below")

    expressions = {"source": code(SOURCE, 16), **choices, **terms}
    tree = Graph(
        {key: value.tag("rewrite-item") for key, value in expressions.items()},
        links,
        layout=TreeLayout(direction="right", node_spacing=pt(44)),
        annotations=labels,
    ).key("phase-tree")
    expansion = GraphEvolution.revealing(
        tree,
        {
            PhaseOrder.SOURCE: GraphElements(),
            PhaseOrder.CHOICES: GraphElements(nodes=choices),
            PhaseOrder.TERMS: GraphElements(nodes=terms),
        },
    )
    return column(
        diagrams.rewrite_rules(18, BLUE),
        step.latest(expansion.versions),
        align="center",
        gap=30,
    ).frame(width=pt(860), height=pt(350))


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


def idioms(step: Recognition | Programs):
    applied = isinstance(step, Programs)
    definitions = (
        "reduce(+, map(*, zip(xs, ys)))",
        "reduce(+, map(λx. x * x, xs))",
        "reduce(+, 0, xs)" if applied else "reduce(+, xs)",
    )
    folds = tuple(
        "ifold(N, 0, λa. λi. a + xs@i" + term + ")"
        for term in (" * ys@i", " * xs@i", "")
    )

    expressions = SharedWidthGroup()

    def example(i, name, result):
        definition = code(definitions[i], 20, INK)
        expression: View = definition
        if isinstance(step, Programs):
            expression = Variants(
                {
                    Programs.ORIGINAL: definition,
                    Programs.REWRITTEN: column(
                        code(folds[i], 19, BLUE), code(definitions[i], 15, GRAY), gap=2
                    ),
                },
                selection=step,
                reserve="both",
                alignment=RelativePoint.top_left,
            )
            visible = True
            match = i == 0 or (i == 1 and step is Programs.REWRITTEN)
        else:
            if i > 0 and Recognition.HIGHLIGHT <= step < Recognition.MATCHES:
                expression = definition.highlight(
                    "x * x" if i == 1 else "xs", foreground=RED, background=ROSE
                )
            visible = step >= (Recognition.DOT, Recognition.NORM, Recognition.TOTAL)[i]
            match = step >= (Recognition.MATCH_DOT if i == 0 else Recognition.MATCHES)
        left = column(
            text(name, 21, BLUE, True).key(f"idiom-{i}").tag("idiom"), expression, gap=2
        )
        return reveal(
            row(
                left.shared_width(expressions, alignment="leading"),
                reveal(text("→", 30, TEAL).tag("idiom-arrow"), match),
                reveal(symbol(result, 20, TEAL), match),
                gap=38,
            ),
            visible,
        )

    return column(
        block(
            "dot(xs, ys) = "
            + (folds[0] if step is Programs.REWRITTEN else definitions[0]),
            820,
            54,
            RED,
            21,
            literal=True,
        ),
        *(
            example(i, name, result)
            for i, (name, result) in enumerate(
                (
                    ("Dot product", "dot(xs, ys)"),
                    ("Squared vector norm", "dot(xs, xs)"),
                    ("Array sum", "dot(xs, [1, 1, …])"),
                )
            )
        ),
        reveal(
            text(
                "?" if step is Recognition.QUESTION else "LIAR",
                27,
                RED,
                True,
            ),
            step in (Recognition.QUESTION, Recognition.LIAR),
        )
        if not applied
        else None,
        gap=24 if not applied else 19,
    )


class Primitives(StepEnum):
    PRIMITIVES = auto()
    EXAMPLES = auto()


def minimalist(step: Primitives):
    return row(
        column(code("map\nreduce\nzip\njoin\nsplit\nconcat\n…", 23, GRAY)),
        text("→", 38, RED),
        column(
            block("build", 128, literal=True),
            block("ifold", 128, 54, TEAL, literal=True),
        ),
        reveal(
            column(
                panel(
                    "Construct an array",
                    code("build(3, f) = [f(0), f(1), f(2)]", 18),
                    435,
                ),
                panel(
                    "Accumulate a result",
                    code("ifold(3, f, init) =\n  f(f(f(init, 0), 1), 2)", 18),
                    435,
                    TEAL,
                ),
                gap=30,
            ),
            step >= Primitives.EXAMPLES,
        ),
        gap=45,
    )


def liar(step: Fold):
    expressions = {
        Fold.SUM: "xs@i",
        Fold.MULTIPLY: "xs@i * 1",
        Fold.CONSTRUCT: "xs@i * build(N, λj. 1)@i",
        Fold.FILL: "xs@i * fill(1)@i",
    }

    def expression(start, term):
        line = code(f"ifold(N, 0, λa.λi. {term} + a)", 15, GRAY)
        if step is start:
            return line.highlight(term, foreground=TEAL, background=MINT)
        return line

    return row(
        column(
            label("Expressions in the e-graph"),
            *(
                reveal(expression(start, term), step >= start)
                for start, term in expressions.items()
            ),
            Variants(
                {
                    Fold.SUM: code("", 17),
                    Fold.MULTIPLY: code(Fold.MULTIPLY.value, 19, BLUE),
                    Fold.CONSTRUCT: code(
                        "x = (λa. x)(y)\n" + Fold.CONSTRUCT.value, 18, BLUE
                    ),
                    Fold.FILL: code(Fold.FILL.value, 18, BLUE),
                    Fold.DOT: code(
                        "dot(A, B) =\n  ifold(N, 0, λa.λi. A@i * B@i + a)", 17, BLUE
                    ),
                    Fold.EXTRACT: block("dot(xs, fill(1))", 295, 48, RED, literal=True),
                },
                selection=step,
                reserve="both",
                alignment=RelativePoint.left,
            ),
            gap=18,
        ),
        fold_graph(step),
        gap=37,
    )


class Matching(StepEnum):
    INITIAL = auto()
    MATCH_POW = auto()
    MATCH_MUL = auto()
    APPLY = auto()
    EXPAND_POW = auto()
    ADD_TIMES = auto()
    EXPAND_MUL = auto()
    ADD_PLUS = auto()


def matching(step: Matching):
    focus = step.latest(
        {
            Matching.INITIAL: None,
            Matching.MATCH_POW: "pow(x, n)",
            Matching.MATCH_MUL: "2 * y",
            Matching.APPLY: None,
            Matching.EXPAND_POW: "x * pow(x, n - 1)",
            Matching.EXPAND_MUL: "y + y",
        }
    )
    rules = diagrams.rewrite_rules(16, GRAY, focus)
    message = step.latest(
        {
            Matching.INITIAL: "Apply matches",
            Matching.EXPAND_POW: Text.compose("Apply ", identifier("pow n")),
            Matching.ADD_TIMES: Text.compose(
                identifier("c"), " now contains ", identifier("×")
            ),
            Matching.EXPAND_MUL: Text.compose("Apply ", identifier("mul 2")),
            Matching.ADD_PLUS: Text.compose(
                identifier("a"), " now contains ", identifier("+")
            ),
        }
    )
    return column(
        rules,
        row(
            egraph(
                step.latest(
                    {
                        Matching.INITIAL: Rewrite.ORIGINAL,
                        Matching.ADD_TIMES: Rewrite.PRODUCT,
                        Matching.ADD_PLUS: Rewrite.SUM,
                    }
                )
            ),
            column(
                Grid(
                    *(
                        GridRow(
                            reveal(code(title, 17), step >= show) if title else None,
                            reveal(symbol("⇒", 17, TEAL), step >= show)
                            if not title
                            else None,
                            reveal(
                                code(value, 17, INK if title else TEAL), step >= show
                            ),
                        )
                        for show, title, value in (
                            (Matching.MATCH_POW, '"pow n" @ c', "pow(d, 3)"),
                            (Matching.EXPAND_POW, None, "d * pow(d, 2)"),
                            (Matching.MATCH_MUL, '"mul 2" @ a', "2 * c"),
                            (Matching.EXPAND_MUL, None, "c + c"),
                        )
                    ),
                    vertical_alignment="first_baseline",
                    horizontal_spacing=pt(12),
                    vertical_spacing=pt(19),
                ),
                reveal(
                    block(
                        message,
                        315,
                        48,
                        TEAL
                        if step in (Matching.ADD_TIMES, Matching.ADD_PLUS)
                        else INK,
                    ),
                    step >= Matching.APPLY,
                ),
                gap=19,
            ),
            gap=59,
        ),
        align="center",
        gap=10,
    )


class Commands(StepEnum):
    INITIAL = auto()
    REDUNDANT = auto()
    SIMPLIFY = auto()
    BATCH = auto()
    APPLY = auto()

    @property
    def version(self) -> str:
        return self.latest(
            {
                Commands.INITIAL: "initial",
                Commands.SIMPLIFY: "simplified",
                Commands.BATCH: "batched",
            }
        )


def commands(step: Commands):
    listing = code(
        COMMAND_VERSIONS.at(step.version, reserve="both", show_changes=False), 17
    ).key("commands")
    explanation = step.latest(
        {
            Commands.INITIAL: None,
            Commands.REDUNDANT: (
                REMOVED_ADD,
                Text.compose(
                    identifier("2"), " already exists in class ", identifier("b")
                ),
            ),
            Commands.SIMPLIFY: (
                CodeSelection.within("%1", "pow d, b"),
                Text.compose("Reuse class ", identifier("b")),
            ),
            Commands.BATCH: (INDEPENDENT_ADDS, "Batch independent adds"),
        }
    )
    if explanation is not None:
        focus, note = explanation
        color, fill = (RED, ROSE) if step < Commands.BATCH else (TEAL, MINT)
        listing = listing.highlight(
            focus, key="operation", foreground=color, background=fill
        )
        instructions: View = Annotated(
            listing,
            Label(
                Anchor.descendant("commands", "operation"),
                text(note, 18, color, True),
                placement=Beside("right", alternatives=(), gap=pt(24)),
                leader=Stroke(color, pt(1)),
                key="explanation",
            ),
        )
    else:
        instructions = listing
    return row(
        panel("SSA instructions", instructions, 454),
        egraph(
            step.latest(
                {Commands.INITIAL: Rewrite.ORIGINAL, Commands.APPLY: Rewrite.SUM}
            )
        ),
        gap=38,
    )


def introduction():
    return [
        Page(
            "",
            cover,
            Agenda,
        ).key("agenda"),
        Page(
            "Traditional workflow",
            workflow,
            Traditional,
        ).key("traditional"),
        Page(
            "CPU performance vs workloads",
            workloads,
            Workloads,
            caption=Text.compose(
                history_topic("cpu-history", "CPU performance"),
                "   /   ",
                history_topic("training", "AI training compute"),
                "     ·     Log scales",
            ).tag("history-caption"),
        ).key("workloads"),
        Page(
            "Modern hardware",
            workflow,
            Modern,
        ).key("modern"),
        Page(
            "",
            stage(
                box(960, 540, INK),
                at(
                    column(
                        art.haystack(on_dark=True),
                        text("Equality saturation", 56, PAPER, True),
                        gap=28,
                        align="center",
                    ).link_to("agenda", optional=True),
                    480,
                    260,
                ),
                w=960,
                h=540,
            ),
        ).key("equality"),
        Page(
            "Phase ordering problem",
            phase_order,
            PhaseOrder,
        ).key("phase-order"),
        Page(
            "Equality saturation",
            diagrams.rewrite_cycle,
            diagrams.RewriteCycle,
        ).key("saturation"),
    ]


def recognition():
    return [
        chapter(
            1,
            "LIAR",
            AUTHOR + " and Christophe Dubach",
            "Latent Idiom Recognition for a Minimalist Functional Array Language Using Equality Saturation",
            "CGO 2024   /   22nd ACM/IEEE International Symposium\non Code Generation and Optimization",
            art.abstraction(),
        ).key("liar"),
        Page(
            "Latent idiom recognition",
            idioms,
            Recognition,
        ).key("recognition"),
        ingredients(
            "LIAR",
            ("Minimalist IR", art.abstraction(), "minimal-ir"),
            ("Rewrite rules", art.rewrite(), "fold"),
            ("Equality saturation", art.haystack(), "saturation"),
        ).key("liar-ingredients"),
        Page(
            "Minimalist IR",
            minimalist,
            Primitives,
        ).key("minimal-ir"),
        Page(
            "Minimalist IR, applied",
            idioms,
            Programs,
        ).key("programs"),
        Page(
            "LIAR in action",
            liar,
            diagrams.Fold,
            caption=diagrams.binder_caption(),
        ).key("fold"),
        Page(
            "Run time speedup",
            charts.runtime,
            charts.Runtime,
            caption="Parallel CPU BLAS vs. PolyBench C",
        ).key("speedups"),
    ]


def hardware():
    return [
        chapter(
            2,
            "SkeleShare",
            AUTHOR + ", Tzung-Han Juang, Shakiba Bolbolian Khah and Christophe Dubach",
            "SkeleShare: Algorithmic Skeletons and Equality Saturation for Hardware Resource Sharing",
            "CGO 2026   /   24th IEEE/ACM International Symposium\non Code Generation and Optimization",
            art.network(),
        ).key("skeleshare"),
        Page(
            "FPGAs · Programmable circuits",
            circuits.fpga(),
        ).key("fpga"),
        Page(
            "Resource sharing for FPGAs",
            circuits.lowering,
            circuits.Lowering,
        ).key("lowering"),
        Page(
            "Resource sharing for FPGAs",
            circuits.invocation,
            circuits.Invocation,
        ).key("invocation"),
        ingredients(
            "SkeleShare",
            ("Skeleton IR", art.network(), "skeleton-ir"),
            ("Sharing extractor", art.network(shared=True), "extraction"),
            ("Equality saturation", art.haystack(), "saturation"),
        ).key("hardware-ingredients"),
        Page(
            "Skeleton IR",
            circuits.skeleton,
            circuits.Skeleton,
        ).key("skeleton-ir"),
        Page(
            "Equality saturation with sharing",
            circuits.extraction,
            circuits.Extraction,
        ).key("extraction"),
        Page(
            "Throughput compared with prior work",
            charts.throughput,
            charts.Throughput,
            caption="Approximate GOPS",
        ).key("throughput"),
    ]


class ParallelRewrite(StepEnum):
    MATCHES = auto()
    COMMANDS = auto()


def engine():
    return [
        chapter(
            3,
            "Foresight",
            AUTHOR + ", Abd-El-Aziz Zayed, Mai Jacob Peng and Christophe Dubach",
            "Parallel and Customizable Equality Saturation",
            "CC 2026   /   35th ACM SIGPLAN International Conference\non Compiler Construction",
            art.parallelism(),
        ).key("foresight"),
        ingredients(
            "Foresight",
            ("Strategies", art.strategies(), "strategies"),
            ("Parallelism", art.parallelism(), "matching"),
            ("Generalized metadata", art.metadata(), "metadata"),
            resources=text("Scala    /    GitHub", 19, GRAY, True),
        ).key("engine-ingredients"),
        Page(
            "E-matching and rewriting",
            matching,
            Matching,
        ).key("matching"),
        Page(
            "Parallel rewriting",
            lambda s: column(
                diagrams.rewrite_rules(17, BLUE),
                row(
                    egraph(),
                    column(
                        code(
                            '"pow n" @ c   ⇒ d * pow(d, 2)\n"mul 2" @ a   ⇒ c + c',
                            17,
                            TEAL,
                        ),
                        reveal(
                            panel("SSA instructions", code(COMMANDS[0], 17), 328),
                            s >= ParallelRewrite.COMMANDS,
                        ),
                        gap=18,
                    ),
                    gap=58,
                ),
                gap=18,
                align="center",
            ),
            ParallelRewrite,
        ).key("parallel"),
        Page(
            "Parallel rewriting",
            commands,
            Commands,
        ).key("command-order"),
        Page(
            "Speedups · LIAR idiom recognition",
            charts.saturation,
            charts.Saturation,
        ).key("saturation-speedups"),
    ]


def conclusion():
    return Page(
        "Conclusion",
        Annotated(
            stage(
                at(
                    column(
                        art.haystack(),
                        text("Equality saturation", 23, INK, True),
                        gap=4,
                        align="center",
                    ).key("eqsat"),
                    430,
                    140,
                ),
                *(
                    at(
                        text(name, 35, RED, True).link_to(key, optional=True).key(key),
                        x,
                        y,
                    )
                    for name, key, x, y in (
                        ("LIAR", "liar", 110, 66),
                        ("SkeleShare", "skeleshare", 725, 66),
                        ("Foresight", "foresight", 430, 325),
                    )
                ),
            ),
            *(
                Connector("eqsat", key, stroke=Stroke(INK, pt(2)), gap=pt(15))
                for key in ("liar", "skeleshare", "foresight")
            ),
        ),
    ).key("conclusion")
