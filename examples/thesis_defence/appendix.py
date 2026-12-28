"""Backup slides 30–49. Walk through Foresight's implementation choices."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Bracket,
    Channel,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
)
from deckkit.charts import (
    Axis,
    Chart,
    LinearScaleSpec,
    LineSegment,
    LogScaleSpec,
    PlotFraction,
    PlotPoint,
    PlotRegion,
    RegionMark,
    SeriesKeys,
)
from deckkit.geometry import RelativePoint
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    AlignedMath,
    CodeEvolution,
    CodeFormat,
    FontSizeGroup,
    FontSizeRange,
    Grid,
    GridRow,
    Highlight,
    MathEvolution,
    MathSelection,
    Text,
    TextSelection,
    TextSpan,
    Underline,
    Variants,
    ViewThatFits,
)

from . import charts, listings
from .diagrams import (
    ACTIVE_CLASSES,
    Analysis,
    Incremental,
    Programmable,
    Rewrite,
    binder_caption,
    egraph,
    fold_graph,
    incremental_graph,
    rewrite_cycle,
    rewrite_rules,
)
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    RED,
    ROSE,
    TEAL,
    Page,
    block,
    code,
    column,
    comparison,
    identifier,
    label,
    panel,
    reveal,
    row,
    text,
)


class CpuHistory(StepEnum):
    SINGLE = auto()
    MULTICORE = auto()


def cpu_history(step: CpuHistory):
    multicore = step >= CpuHistory.MULTICORE
    # Trace the trend drawn over the normalized SPECint scatterplot. The
    # source does not contain the underlying per-processor measurements.
    transition = (2005, 3.6)
    cpu = SeriesKeys("CPU")
    plot = Chart(
        RegionMark(
            PlotRegion(x=(1993, 2005)), fill=BLUE, fill_opacity=0.06, key="single"
        ),
        charts.trend(
            cpu.name,
            [
                (1993, 0.045),
                (2003, 2.8),
                transition,
                (2007, 4.7),
                (2010, 11),
                (2014, 23),
                (2019, 32),
                (2025, 40),
            ],
            BLUE,
            segment=lambda a, b: (
                LineSegment(charts.trend_stroke(RED), visible=multicore)
                if a[0] >= transition[0]
                else LineSegment()
            ),
        ),
        x_scale=LinearScaleSpec(domain=(1993, 2025)),
        y_scale=LogScaleSpec(domain=(1 / 32, 128), base=2),
        x_axis=Axis(ticks=(1993, 1997, 2001, 2005, 2010, 2015, 2020, 2025), grid=False),
        y_axis=Axis(
            title="Normalized SPECint",
            ticks=(1 / 16, 1 / 4, 1, 4, 16, 64),
            formatter=lambda t: f"1/{1 / t:g}" if t < 1 else f"{t:g}",
        ),
        legend=None,
        anchors={
            "mmx": PlotPoint(1997, PlotFraction(0.15)),
            "power": PlotPoint(2001, PlotFraction(0.59)),
        },
    ).key("history")
    return Annotated(
        plot,
        Connector(
            Anchor.descendant(
                "history",
                "single",
                RelativePoint.top_left,
                offset_x=pt(12),
                offset_y=pt(52),
            ),
            Anchor.descendant(
                "history",
                "single",
                RelativePoint.top_right,
                offset_x=pt(-12),
                offset_y=pt(52),
            ),
            route=Bracket("top", depth=pt(12)),
            stroke=BLUE,
            end_marker="none",
            key="era",
        ),
        Label(
            PathAnchor("era", segment=1),
            label("Single-core era", BLUE),
            placement=InlinePath(padding=pt(9)),
        ),
        Label(
            Anchor.descendant("history", "power"),
            text("POWER4", 17, GRAY),
            alignment=RelativePoint.right,
        ),
        Label(
            Anchor.descendant("history", "mmx", offset_x=pt(10)),
            text("Pentium MMX\nadds SIMD", 17),
            alignment=RelativePoint.left,
        ),
        Label(
            Anchor.descendant(
                "history", cpu.vertex(transition[0]), offset_x=pt(16), offset_y=pt(48)
            ),
            text("First x86\nmulticore CPUs", 17),
            alignment=RelativePoint.left,
        ),
        Label(
            PathAnchor.descendant(
                "history", cpu.run(transition[0]), segment=3, at=0.78
            ),
            label("Multicore era"),
            placement=BesidePath("below", gap=pt(88)),
        ),
    )


LISTING_SIZES = FontSizeRange(pt(12), pt(18))
Loop = StepEnum.from_values("Loop", listings.LOOPS)


def loops(step: StepEnum):
    call = (
        code("saturate(egraph, rules, condition, scheduler)", 18, BLUE)
        .soft_breaks("condition", align_after="(")
        .anchor("graph", "egraph")
        .anchor("condition", "condition")
        .key("library-call")
    )
    caption = Variants(
        {
            Loop("stable"): text("Rewrite until stable", 24, RED, True),
            Loop("timeout"): text("Add timeout and backoff", 24, RED, True),
            Loop("rebase"): text("Rebase after extraction", 24, RED, True),
            Loop("alternate"): text("Alternate two sets of rules", 24, RED, True),
        },
        selection=step,
        reserve=None,
    ).key("loop-caption")
    return row(
        panel(
            "Library interface",
            ViewThatFits(
                row(call, caption, gap=25),
                column(call, caption, gap=25),
                axes="width",
                measurement="ideal",
            ).key("library-layout"),
            372,
        ).key("library-panel"),
        Variants(
            {Loop(name): code(loop) for name, loop in listings.LOOPS.items()},
            selection=step,
            alignment=RelativePoint.top_left,
        )
        .fit_font(LISTING_SIZES)
        .key("loop-listing")
        .flex(),
        gap=72,
    )


Strategy = StepEnum.from_values("Strategy", listings.STRATEGIES)


def format_strategy(step: StepEnum, listing: CodeFormat) -> CodeFormat:
    if step is Strategy("extract"):
        return listing.soft_breaks("rules, n, c)", "phase(rules2")
    return listing


STRATEGY_VERSIONS = CodeEvolution.from_text(
    {step: listings.STRATEGIES[step.value] for step in Strategy}
).formatted(format_strategy)


def strategies(step: StepEnum):
    changes = STRATEGY_VERSIONS.compare(step)
    if step in (Strategy("timeout"), Strategy("backoff")):
        (focus,) = changes.lines("added", "edited")
    elif step is Strategy("combine"):
        # Keep the new second phase in focus as the first phase is parameterized.
        focus = TextSelection.covering_lines(".thenApply(", ".repeatUntilStable)")
    else:
        focus = step.latest(
            {
                Strategy("stable"): TextSelection.covering_lines(".repeatUntilStable"),
                Strategy("rebase"): TextSelection.covering_lines(
                    ".thenRebase", ".withIterationLimit"
                ),
                Strategy("extract"): TextSelection.covering_lines(".thenApply("),
            }
        )
    strategy = code(STRATEGY_VERSIONS.at(step, show_changes=False, reserve="both"), 17)
    strategy = strategy.highlight(focus, background=MINT, foreground=TEAL, key="change")
    return row(
        panel("Compose the strategy", strategy, 440).key("strategy-panel"),
        panel("Run it", code("egraph' = strategy(egraph)", 17), 326, TEAL),
        gap=56,
    )


class Landscape(StepEnum):
    EXTREMES = auto()
    CUSTOMIZED = auto()
    PROGRAMMABLE = auto()


def landscape(step: Landscape):
    return column(
        label("Easier to use   ↑", TEAL),
        row(
            block("Vanilla EqSat library", 286, 60, MIST),
            text("egg (POPL ’21), egglog (PLDI ’23), slotted (PLDI ’25)", 18),
        ),
        reveal(
            row(
                block("Library with custom tweaks", 286, 60, BLUE),
                text(
                    "Isaria (ASPLOS ’24), SymPy (GECCO ’23),\nIncremental EqSat (EGRAPHS ’25)",
                    18,
                ),
            ),
            step >= Landscape.CUSTOMIZED,
        ),
        row(
            block("Custom implementation", 286, 60, MIST),
            text(
                "Peggy (PLDI ’11), Herbie (PLDI ’15),\nLIAR (CGO ’24), SkeleShare (CGO ’26)",
                18,
            ),
        ),
        row(
            label("More flexible   ↓", TEAL),
            reveal(
                text(
                    "Foresight",
                    20,
                    RED,
                    True,
                ),
                step >= Landscape.PROGRAMMABLE,
            ),
            gap=40,
        ),
        gap=20,
    )


class LoopOptions(StepEnum):
    LOOP = auto()
    TIMEOUT = auto()
    BACKOFF = auto()
    OUTER = auto()


def api(step: LoopOptions):
    listing = code(listings.API, 14.3)
    settings = []
    arrows = []
    for name, expression, setting, color, fill, start in (
        (
            "Backoff",
            "scheduler(rules, i)",
            "scheduler = BACKOFF(n, c)",
            TEAL,
            MINT,
            LoopOptions.BACKOFF,
        ),
        (
            "Timeout",
            "condition(egraph')",
            "condition = TIMEOUT(60s)",
            RED,
            ROSE,
            LoopOptions.TIMEOUT,
        ),
    ):
        visible = step >= start
        listing = listing.anchor(name, expression)
        if visible:
            listing = listing.highlight(expression, foreground=color, background=fill)
        title = Text.compose(
            TextSpan(name, SpanStyle(foreground=color), key="term"),
        )
        if step is start:
            title = title.highlight(TextSelection.span("term"), background=fill)
        heading = text(title, 20, INK, True).key(name)
        settings.append(
            reveal(
                column(
                    heading,
                    code("saturate(egraph, rules,\n  " + setting + ")", 17),
                    gap=5,
                ),
                visible,
            )
        )
        arrows.append(
            Connector(
                Anchor.descendant(name, "term", RelativePoint.left),
                Anchor.descendant("loop", name, RelativePoint.right),
                route=Channel("settings", "vertical", spacing=pt(16)),
                stroke=color,
                gap=pt(13),
                key=f"{name}-link",
            ).tag("api-callout")
        )
    return Annotated(
        row(
            panel("Saturation loop", listing.key("loop"), 437, BLUE),
            column(
                *settings,
                reveal(
                    text(
                        "Rebasing? Multiple phases?\nE-graph segmentation?\n→ Write an outer loop",
                        20,
                        GRAY,
                    ),
                    step >= LoopOptions.OUTER,
                ),
                gap=26,
            ),
            gap=67,
        ),
        *arrows,
    )


class Parallelism(StepEnum):
    SEQUENTIAL = auto()
    PARALLEL = auto()
    POLICIES = auto()


def parallel(step: Parallelism):
    full = code("egraph' = strategy(egraph, ParallelMap.parallel)", 25, BLUE)
    invocation = (
        full.decorate("ParallelMap.parallel", Underline(TEAL, pt(2)))
        if step >= Parallelism.PARALLEL
        else code("egraph' = strategy(egraph)", 25, BLUE)
    )
    return column(
        invocation.reserve_size(full, axes="width", alignment=RelativePoint.left).key(
            "invocation"
        ),
        reveal(
            panel(
                "Other execution policies",
                code("ParallelMap.sequential\nParallelMap.fixedThreadParallel(n)", 19),
                580,
            ),
            step >= Parallelism.POLICIES,
        ),
        gap=54,
    )


def compare(title, versions):
    headings = ("Custom implementation", "Traditional library", "Foresight")
    colors = (GRAY, BLUE, RED)
    panels = comparison(
        *(
            (name, code(source, leading=1.24).fit_font(), color)
            for name, source, color in zip(headings, versions, colors)
        )
    )
    return Page(
        "Saturation strategies  /  " + title,
        FontSizeGroup(panels, sizes=LISTING_SIZES).key("comparison-listings"),
    )


def analyses(step: Analysis):
    return row(
        column(
            text(
                "Derive a cost for each e-node.\nKeep the minimum in each e-class.",
                22,
                INK,
                True,
            ),
            reveal(
                AlignedMath(
                    r"c(x+y) &= 1 + c(x) + c(y)",
                    r"c(x \times y) &= 3 + c(x) + c(y)",
                    r"c(x^y) &= 10 + c(x) + c(y)",
                    r"c(\text{variable or constant}) &= 1",
                    vertical_spacing=pt(7),
                )
                .font(size=pt(21))
                .foreground_style(BLUE)
                .key("cost-equations"),
                step >= Analysis.RULES,
            ),
            reveal(
                text("What if the metadata does not\nfit this scheme?", 21, RED, True),
                step >= Analysis.LIMITS,
            ),
            gap=26,
        ),
        egraph(Rewrite.SUM, costs=step),
        gap=55,
    )


SQUARE = MathSelection.term("square")
POWER_DERIVATION = MathEvolution(
    {
        Incremental.INITIAL: r"\term{square}{v^2}",
        Incremental.SQUARE: r"\term{square}{v^2} = v \cdot v",
        Incremental.CUBE: r"\term{square}{v^2} = v \cdot v",
        Incremental.PRODUCT: r"v^3 = v \cdot \term{square}{v^2}",
        Incremental.QUESTION: r"v^3 = v \cdot \term{square}{(v \cdot v)}",
    }
)


def incremental(step: Incremental):
    reuse = POWER_DERIVATION.at(
        step, reserve="both", vertical_alignment="first_baseline"
    ).style(SQUARE, foreground=TEAL)
    if step >= Incremental.PRODUCT:
        reuse = reuse.decorate(SQUARE, Highlight(MINT, padding=pt(2.5)))
    return row(
        column(
            label("Previous expression"),
            code("pow(v, 2)", 21),
            reveal(code("→ v * v", 21, TEAL), step >= Incremental.SQUARE),
            reveal(label("New expression"), step >= Incremental.CUBE),
            reveal(code("pow(v, 3)", 21), step >= Incremental.CUBE),
            reveal(code("→ v * v * v", 21, TEAL), step >= Incremental.PRODUCT),
            reveal(
                text(
                    "Which e-classes already existed?\n→ Not an e-class analysis",
                    21,
                    RED,
                    True,
                ),
                step >= Incremental.QUESTION,
            ),
            gap=10,
        ),
        column(
            incremental_graph(step),
            reuse.font(size=pt(25)).key("reuse"),
            align="center",
        ),
        gap=92,
    )


class Metadata(StepEnum):
    GRAPH = auto()
    ARROW = auto()
    VALUES = auto()
    OBSERVE = auto()


def metadata(step: Metadata, *, active=False):
    values = (
        ("active", "active", "done", "active", "done")
        if active
        else (16, 1, 12, 1, 1, 12)
    )
    return row(
        ACTIVE_CLASSES.frame(width=pt(370), height=pt(277))
        if active
        else egraph(Rewrite.SUM, costs=Analysis.ROOT),
        reveal(text("→", 36, RED), step >= Metadata.ARROW),
        column(
            label("Track active e-classes" if active else "Derive and join costs"),
            reveal(
                code(
                    "\n".join(f"{k}  →  {v}" for k, v in zip("abcdef", values)),
                    20,
                    BLUE,
                ),
                step >= Metadata.VALUES,
            ),
            reveal(
                text("E-node additions + e-class unions", 21, TEAL, True),
                step >= Metadata.OBSERVE,
            ),
            gap=19,
        ),
        gap=49,
    )


class ParallelMatch(StepEnum):
    MATCHES = auto()
    PARALLEL = auto()


class AttachAnalyses(StepEnum):
    STRATEGY = auto()
    ANALYSES = auto()


def attach_analyses(step: AttachAnalyses):
    return column(
        code(listings.STRATEGIES["stable"], 22),
        reveal(
            code(
                "  .addAnalyses(costAnalysis, extractionAnalysis, typeAnalysis)",
                22,
                TEAL,
            ),
            step is AttachAnalyses.ANALYSES,
        ),
        gap=0,
    )


def backup():
    return [
        Page(
            "Single-threaded integer performance",
            cpu_history,
            CpuHistory,
            caption="B. A. Sylla   ·   SPECint with and without SIMD   ·   Approximate trend",
        ).key("cpu-history"),
        Page(
            "Compute used to train AI systems",
            charts.compute_history(),
            caption="Approximate values   ·   Doubling time  2 years → 3.4 months",
        ).key("training"),
        Page(
            "Saturation loops",
            loops,
            Loop,
        ).key("loops"),
        Page(
            "Saturation strategies",
            strategies,
            Strategy,
        ).key("strategies"),
        Page(
            "Parallel e-matching",
            lambda s: column(
                rewrite_rules(16, BLUE),
                row(
                    egraph(),
                    column(
                        label("Find matches"),
                        code('"pow n" @ c   pow(d, 3)\n"mul 2" @ a   2 * c', 18),
                        reveal(
                            block("Thread-safe e-graph", 261, 52, TEAL),
                            s >= ParallelMatch.PARALLEL,
                        ),
                    ),
                    gap=73,
                ),
                align="center",
            ),
            ParallelMatch,
        ).key("parallel-matching"),
        Page(
            "Programmable, parallel equality saturation",
            rewrite_cycle,
            Programmable,
        ).key("programmable"),
        Page(
            "The equality saturation landscape",
            landscape,
            Landscape,
        ).key("libraries"),
        Page(
            "Saturation loops and library APIs",
            api,
            LoopOptions,
        ).key("loop-api"),
        Page(
            "Parallel e-matching",
            parallel,
            Parallelism,
        ).key("parallelism"),
        compare("Vanilla", listings.VANILLA).key("vanilla"),
        compare("Timeout + backoff", listings.BACKOFF).key("backoff"),
        compare("Rebase + timeout + backoff", listings.REBASE).key("rebase"),
        Page(
            "E-class analyses",
            analyses,
            Analysis,
        ).key("analyses"),
        Page(
            "Incremental equality saturation",
            incremental,
            Incremental,
        ).key("incremental"),
        Page(
            "Generalized metadata",
            metadata,
            Metadata,
        ).key("metadata"),
        Page(
            "Generalized metadata",
            lambda s: metadata(s, active=True),
            Metadata,
        ).key("metadata-active"),
        Page(
            "Generalized metadata",
            attach_analyses,
            AttachAnalyses,
        ).key("attach"),
        Page(
            "Metadata interface",
            code(
                "interface Metadata:\n\n  def onAddMany(added: Seq[(ENode, EClass)], after: EGraph) → Metadata\n\n"
                "  def onUnionMany(equivalences: Set[Set[EClass]], after: EGraph) → Metadata",
                18,
            )
            .style("onAddMany", SpanStyle(foreground=BLUE, weight="bold"))
            .style("onUnionMany", SpanStyle(foreground=TEAL, weight="bold")),
        ).key("metadata-api"),
        Page(
            "Saturation time · Horner and matrix chains",
            charts.relative_time,
            charts.RelativeTime,
            caption="Baseline   egg = 1×    ·    Lower is faster",
        ).key("horn"),
        Page(
            Text.compose(
                "Parallel scaling on LIAR’s ",
                identifier("stencil2d").link_to(
                    "component-scaling",
                    optional=True,
                    tooltip="Open the annotated figure",
                ),
                " kernel",
            ),
            charts.scaling,
            charts.Scaling,
            caption="Approximate speedups   ·   One thread = 1×",
        ).key("scaling"),
    ]


class Ingredients(StepEnum):
    INITIAL = auto()
    PRIMITIVES = auto()
    RULES = auto()
    GRAPH = auto()


def three_ingredients(step: Ingredients):
    return row(
        column(
            label("Minimalist IR"),
            reveal(
                code(
                    "map, reduce, zip, join, split, concat, …\n→ build, ifold", 17
                ).style("build, ifold", SpanStyle(weight="bold", foreground=TEAL)),
                step >= Ingredients.PRIMITIVES,
            ),
            label("Language rules and library idioms"),
            reveal(
                column(
                    code("build(N, f)@i = f(i)", 18, BLUE),
                    text("8 language rules", 17, GRAY),
                    code("fill(c) = build(N, λi. c)", 18, BLUE),
                    text("10 BLAS idioms and 11 PyTorch idioms", 17, GRAY),
                ),
                step >= Ingredients.RULES,
            ),
        ),
        column(
            label("Equality saturation"),
            reveal(fold_graph(), step >= Ingredients.GRAPH),
            align="center",
            gap=16,
        ),
        gap=80,
    )


class Approach(StepEnum):
    INITIAL = auto()
    DSL = auto()
    SKELETON = auto()
    SATURATION = auto()
    TRANSFORMATIONS = auto()
    DECISION = auto()
    SHARING = auto()
    SYNTHESIS = auto()


def approach(step: Approach):
    stages = (
        ("DSL", Approach.DSL),
        ("Skeleton IR", Approach.SKELETON),
        ("Equality saturation", Approach.SATURATION),
        ("IR with sharing", Approach.SHARING),
        ("Synthesis", Approach.SYNTHESIS),
    )
    return column(
        row(
            reveal(code("MatVec(A, b)", 15), step >= Approach.DSL),
            reveal(
                code("MatVecSk(A, b,\n  c,d → Dot(c,d))", 15), step >= Approach.SKELETON
            ),
            reveal(
                code("let dot = c,d → Dot(c, d)\nMatVecSk(A, b, dot)", 15),
                step >= Approach.SHARING,
            ),
            gap=62,
        ),
        row(
            *(
                reveal(
                    row(
                        text("→", 21, RED) if i else None,
                        block(
                            name,
                            161 if i == 2 else 133,
                            52,
                            TEAL if i == 2 else INK,
                            17,
                        ),
                        gap=10,
                    ),
                    step >= start,
                )
                for i, (name, start) in enumerate(stages)
            ),
            gap=8,
        ),
        row(
            reveal(
                text("Multiple levels\nof abstraction", 18, BLUE, True),
                step >= Approach.SKELETON,
            ),
            reveal(
                column(
                    *(
                        block(s, 196, 38, MIST, 16)
                        for s in (
                            "Cost model",
                            "Outlining extractor",
                            "Transform rules",
                        )
                    ),
                    gap=5,
                ),
                step >= Approach.SATURATION,
            ),
            column(
                reveal(
                    text("Decision-making mechanism", 18, RED, True),
                    step >= Approach.DECISION,
                ),
                reveal(
                    text("Transformations", 18, TEAL, True),
                    step >= Approach.TRANSFORMATIONS,
                ),
            ),
            gap=56,
        ),
        gap=33,
        align="center",
    )


class SkeletonIR(StepEnum):
    SOURCE = auto()
    MATVEC = auto()
    CONVOLUTION = auto()


class Tiling(StepEnum):
    INITIAL = auto()
    TILE = auto()
    PAD = auto()
    SHARED = auto()


def transformations(step: SkeletonIR | Tiling):
    tiling = isinstance(step, Tiling)
    forms = [
        reveal(
            code("MatVecSk(A, b, c,d → Dot(c, d))", 18, TEAL),
            tiling or step >= SkeletonIR.MATVEC,
        )
    ]
    if tiling:
        for start, prefix in ((Tiling.TILE, "Tiled"), (Tiling.PAD, "Padded")):
            alternative = code(
                f"= {prefix}MatVecSk(A, B, C,D → MatVecSk(C, D, …))", 18, BLUE
            )
            if step is Tiling.SHARED:
                alternative = alternative.highlight(
                    "MatVecSk(C, D, …)", background=MINT, foreground=TEAL
                )
            forms.append(reveal(alternative, step >= start))
    return Grid(
        GridRow(label("DSL"), None, label("Skeleton IR", TEAL)),
        GridRow(
            code("MatVec(A, b)", 18),
            reveal(text("→", 24, RED), tiling or step >= SkeletonIR.MATVEC),
            column(*forms, gap=17),
        ),
        GridRow(
            code("Conv(Wgt, In)", 18),
            reveal(text("→", 24, RED), tiling or step >= SkeletonIR.CONVOLUTION),
            reveal(
                code("ConvSk(Wgt, In, A,b → MatVecSk(A, b, …))", 18, TEAL),
                tiling or step >= SkeletonIR.CONVOLUTION,
            ),
        ),
        horizontal_spacing=pt(35),
        vertical_spacing=pt(36),
        alignment=RelativePoint.top_left,
    )


def additional_examples():
    return [
        Page(
            "Three ingredients",
            three_ingredients,
            Ingredients,
            caption=binder_caption(),
        ).key("ingredients"),
        Page(
            "Throughput with fewer multipliers",
            lambda s: charts.throughput(s, data=charts.SMALL, maximum=150),
            charts.Throughput,
            caption="Approximate GOPS",
        ).key("small-fpga"),
        Page(
            "How SkeleShare chooses hardware to share",
            approach,
            Approach,
        ).key("approach"),
        Page(
            "Skeleton IR",
            transformations,
            SkeletonIR,
        ).key("skeleton-details"),
        Page(
            "Transformations",
            comparison(
                (
                    "Convolution",
                    column(
                        code("Conv", 19, RED),
                        text(
                            "Tile width and height\nTile output channels\nTile input channels\nPad width and height",
                            20,
                        ),
                    ),
                    RED,
                ),
                (
                    "Matrix–vector product",
                    column(code("MatVec", 19, TEAL), text("Tile\nPad", 20)),
                    TEAL,
                ),
                (
                    "Dot product",
                    column(code("Dot", 19, BLUE), text("Change parallelism", 20)),
                    BLUE,
                ),
                gap=36,
            ),
        ).key("transformations"),
        Page(
            "Tiling and padding",
            transformations,
            Tiling,
        ).key("tiling"),
    ]
