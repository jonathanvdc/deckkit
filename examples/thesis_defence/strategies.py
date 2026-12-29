"""Present the same saturation policies as loops, library calls and strategies."""

from __future__ import annotations

from enum import auto
from typing import Union

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Channel,
    Connector,
)
from deckkit.geometry import RelativePoint
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeEvolution,
    CodeFormat,
    FontSizeGroup,
    FontSizeRange,
    LineBand,
    Rectangle,
    Text,
    TextSelection,
    TextSpan,
    Variants,
    ViewThatFits,
)

from . import listings
from .diagrams import saturation_loop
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
    code,
    column,
    comparison,
    emphasis,
    identifier,
    panel,
    reveal,
    row,
    text,
)

LISTING_SIZES = FontSizeRange(pt(12), pt(18))
Loop = StepEnum.from_values("Loop", listings.LOOPS)


PolicyTerms = tuple[Union[str, TextSelection], ...]


def style_policies(
    listing: Code,
    *,
    stop: PolicyTerms = (),
    schedule: PolicyTerms = (),
    compose: PolicyTerms = (),
    highlight: bool = False,
) -> Code:
    """Carry each policy's color between the pseudocode and its API equivalent."""
    for terms, ink, fill in (
        (stop, RED, ROSE),
        (schedule, TEAL, MINT),
        (compose, BLUE, MIST),
    ):
        for term in terms:
            selection = (
                TextSelection.literal(term, occurrence="all")
                if isinstance(term, str)
                else term
            )
            listing = listing.style(
                selection,
                emphasis(ink, fill if highlight else None),
            )
    return listing


def _changed_lines() -> LineBand:
    """Use the edge of the band as a cue even when the projector washes out its tint."""
    edge = Rectangle(fill=BLUE).frame(width=pt(4)).offset(x=pt(-7))
    return LineBand(
        content=Rectangle(fill=MIST).overlay(edge, alignment=RelativePoint.left)
    )


def loops(step: StepEnum):
    call = (
        style_policies(
            code("saturate(egraph, rules, condition, scheduler)", 18),
            stop=("condition",),
            schedule=("scheduler",),
        )
        .soft_breaks("condition", align_after="(")
        .anchor("graph", "egraph")
        .anchor("condition", "condition")
        .key("library-call")
    )
    caption = Variants(
        {
            Loop("stable"): text("Rewrite until stable", 24, INK, True),
            Loop("timeout"): text("Add timeout and backoff", 24, INK, True),
            Loop("rebase"): text("Rebase after extraction", 24, INK, True),
            Loop("alternate"): text("Alternate two sets of rules", 24, INK, True),
        },
        selection=step,
        reserve=None,
    ).key("loop-caption")
    focus = {
        "stable": TextSelection.covering_lines("return saturate("),
        "timeout": TextSelection.covering_lines("condition =", "scheduler ="),
        "rebase": TextSelection.covering_lines("expression =", "egraph_from("),
        "alternate": TextSelection.covering_lines("egraph'' =", "BACKOFF(n2"),
    }

    def implementation(name, source):
        body = code(source, leading=1.25).decorate(focus[name], _changed_lines())
        if name != "stable":
            body = style_policies(body, stop=("TIMEOUT",), schedule=("BACKOFF",))
        if name in ("rebase", "alternate"):
            body = style_policies(body, compose=("extract", "egraph_from"))
        return body

    return row(
        panel(
            "Library interface",
            column(
                ViewThatFits(
                    row(call, caption, gap=16),
                    column(call, caption, gap=16),
                    axes="width",
                    measurement="ideal",
                ).key("library-layout"),
                saturation_loop().key("loop-inset"),
                gap=26,
            ),
            420,
            BLUE,
        ).key("library-panel"),
        Variants(
            {
                Loop(name): implementation(name, loop)
                for name, loop in listings.LOOPS.items()
            },
            selection=step,
            alignment=RelativePoint.top_left,
        )
        .fit_font(LISTING_SIZES)
        .key("loop-listing")
        .flex(),
        gap=24,
    )


Strategy = StepEnum.from_values("Strategy", listings.STRATEGIES)


def format_strategy(step: StepEnum, listing: CodeFormat) -> CodeFormat:
    if step is Strategy("extract"):
        return listing.soft_breaks("rules, n, c)", "phase(rules2")
    return listing


STRATEGY_VERSIONS = CodeEvolution.from_text(
    {step: listings.STRATEGIES[step.value] for step in Strategy}
).formatted(format_strategy)


def compose(step: StepEnum):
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
                Strategy("extract"): TextSelection.covering_lines(
                    "def phase",
                    TextSelection.literal(".repeatUntilStable", occurrence=1),
                ),
            }
        )
    strategy = code(
        STRATEGY_VERSIONS.at(step, show_changes=False, reserve="both"), 19, leading=1.24
    )
    strategy = strategy.decorate(focus, _changed_lines(), key="change")
    strategy = style_policies(
        strategy,
        stop=("repeatUntilStable",) if step is Strategy("stable") else ("withTimeout",),
        schedule=("BackoffRuleApplication",)
        if step >= Strategy("backoff")
        else ("MaximalRuleApplication",),
        compose=("thenRebase", "withIterationLimit")
        if step >= Strategy("rebase")
        else (),
    )
    if step >= Strategy("combine"):
        strategy = style_policies(strategy, compose=("thenApply",))
    if step is Strategy("extract"):
        strategy = style_policies(strategy, compose=("phase",))
    return row(
        panel("Compose the strategy", strategy, 510, BLUE).key("strategy-panel"),
        panel(
            "Run it", code("egraph' = strategy(egraph)", 19, leading=1.24), 300, BLUE
        ),
        gap=50,
        align="top",
    )


class LoopOptions(StepEnum):
    LOOP = auto()
    TIMEOUT = auto()
    BACKOFF = auto()
    OUTER = auto()


def api(step: LoopOptions):
    listing = (
        code(listings.API, 17)
        .soft_breaks("condition, scheduler", align_after="saturate(")
        .soft_breaks("egraph, scheduler", "or condition", indent=2)
    )
    settings = []
    if step >= LoopOptions.BACKOFF:
        listing = style_policies(listing, schedule=("i = 0", "i += 1"))
    arrows = []
    for name, expression, setting, color, fill, start in (
        (
            "Exponential backoff",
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
            listing = listing.style(expression, emphasis(color, fill))
            listing = listing.style(
                TextSelection.literal(expression.split("(")[0], occurrence=1),
                emphasis(color),
            )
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
                    code("saturate(egraph, rules,\n  " + setting + ")", 18).style(
                        setting, emphasis(color)
                    ),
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
            panel("Saturation loop", listing.key("loop"), 380, BLUE),
            column(
                *settings,
                reveal(
                    column(
                        text("Rebasing? Multiple phases?\nE-graph segmentation?", 21),
                        text("No built-in option", 20, GRAY),
                        text(
                            Text.compose("→ Build on ", identifier("saturate")),
                            23,
                            BLUE,
                            True,
                        ),
                        gap=4,
                    ),
                    step >= LoopOptions.OUTER,
                ),
                gap=26,
            ),
            gap=116,
        ),
        *arrows,
    )


class Parallelism(StepEnum):
    SEQUENTIAL = auto()
    PARALLEL = auto()
    POLICIES = auto()


def parallel(step: Parallelism):
    prefix = "egraph' = strategy(egraph"
    parallel_map = "ParallelMap.parallel"
    full = code(f"{prefix}, {parallel_map})", 26).style(parallel_map, emphasis(RED))
    invocation = full if step >= Parallelism.PARALLEL else code(f"{prefix})", 26)
    return column(
        invocation.reserve_size(full, axes="width", alignment=RelativePoint.left).key(
            "invocation"
        ),
        row(
            code(prefix + ", ", 26).hidden(),
            reveal(
                code(
                    "ParallelMap.sequential\nParallelMap.fixedThreadParallel(n)",
                    21,
                    GRAY,
                ),
                step >= Parallelism.POLICIES,
            ),
            gap=0,
        ),
        gap=12,
    )


def _vanilla():
    custom, library, foresight = (
        code(source, leading=1.2) for source in listings.VANILLA
    )
    return (
        style_policies(
            custom,
            stop=("while True", "egraph' == egraph", "return egraph'"),
            schedule=(TextSelection.literal("rules", occurrence=2),),
            highlight=True,
        ),
        style_policies(
            library,
            stop=("UNTIL_SATURATION",),
            schedule=("MAXIMAL_RULE_APPLICATION",),
            highlight=True,
        ),
        style_policies(
            foresight,
            stop=("repeatUntilStable",),
            schedule=("MaximalRuleApplication",),
            highlight=True,
        ),
    )


def _timed(*, rebase):
    # The tint moves to the new policy. Earlier choices keep their ink.
    sources = listings.REBASE if rebase else listings.BACKOFF
    custom, library, foresight = (code(source, leading=1.2) for source in sources)
    library = style_policies(
        library, stop=("TIMEOUT",), schedule=("BACKOFF",), highlight=not rebase
    )
    foresight = style_policies(
        foresight,
        stop=("withTimeout",),
        schedule=("BackoffRuleApplication",),
        highlight=not rebase,
    )
    if not rebase:
        custom = style_policies(
            custom,
            stop=("end_time = now() + timeout", "now() > end_time"),
            schedule=("i = 0", "scheduler(rules, i)", "i += 1"),
            highlight=True,
        )
        return custom, library, foresight

    custom = style_policies(
        custom,
        stop=("condition(egraph')",),
        schedule=("j = 0", "scheduler(rules, j)", "j += 1"),
    )
    outer_loop = ("for i in 0..iterations", "extract(egraph')", "egraph_from(expr)")
    return (
        style_policies(custom, compose=outer_loop, highlight=True),
        style_policies(library, compose=outer_loop, highlight=True),
        style_policies(
            foresight,
            compose=("thenRebase(extract)", "withIterationLimit"),
            highlight=True,
        ),
    )


def comparisons():
    # Reserve the same three code columns across the entire comparison.
    programs = {
        "vanilla": _vanilla(),
        "backoff": _timed(rebase=False),
        "rebase": _timed(rebase=True),
    }

    def listing(index, selected):
        return Variants(
            {key: group[index] for key, group in programs.items()},
            selection=selected,
            alignment=RelativePoint.top_left,
        ).fit_font()

    for key, title in (
        ("vanilla", "Vanilla"),
        ("backoff", "Timeout + backoff"),
        ("rebase", "Rebase + timeout + backoff"),
    ):
        panels = comparison(
            ("Custom implementation", listing(0, key), GRAY),
            ("Traditional library", listing(1, key), GRAY),
            ("Foresight", listing(2, key), INK),
            gap=22,
        )
        yield Page(
            "Saturation strategies / " + title,
            FontSizeGroup(panels, sizes=LISTING_SIZES).key("comparison-listings"),
        ).key(key)
