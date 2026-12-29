"""From matches to a parallel update on slides 25–27 and 34."""

from __future__ import annotations

import re
from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    BesidePath,
    Connector,
    Label,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.geometry import RelativePoint
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeSelection,
    EdgeInsets,
    EdgeSet,
    Highlight,
    Spacer,
    Text,
    TextSelection,
)

from . import diagrams, listings
from .diagrams import DOUBLE, POWER, Rewrite, egraph
from .style import (
    BLUE,
    INK,
    MINT,
    RED,
    ROSE,
    TEAL,
    block,
    code,
    column,
    identifier,
    panel,
    reveal,
    row,
    symbol,
    text,
)

_PANEL_WIDTH = 284


class Matching(StepEnum):
    INITIAL = auto()
    MATCH_POW = auto()
    MATCH_MUL = auto()
    APPLY = auto()
    EXPAND_POW = auto()
    ADD_TIMES = auto()
    EXPAND_MUL = auto()
    ADD_PLUS = auto()


def _matches(step: Matching):
    def substitution(rule, match, expand):
        return reveal(
            column(
                symbol(rule.site, 20, BLUE),
                code(rule.before, 21),
                reveal(symbol("⇒ " + rule.after, 20, TEAL), step >= expand),
                gap=6,
            ),
            step >= match,
        )

    return column(
        substitution(POWER, Matching.MATCH_POW, Matching.EXPAND_POW),
        substitution(DOUBLE, Matching.MATCH_MUL, Matching.EXPAND_MUL),
        gap=72,
    )


def _rewrite_columns(
    graph, result, *annotations, matches=None, focus=None, show_rules=True
):
    # Keep both ends in place while matches give way to annotations.
    examples = row(
        graph.key("before"),
        Spacer(),
        _matches(matches) if matches is not None else None,
        Spacer(),
        result.key("after"),
        gap=0,
    ).frame(width=pt(836))
    return diagrams.rewrite_example(
        Annotated(examples, *annotations).padding(EdgeInsets(bottom=pt(26))),
        focus=focus,
        show_rules=show_rules,
    )


def _application(*, reverse=False, visible=None):
    graph = Anchor("before", RelativePoint.right)
    result = Anchor("after", RelativePoint.left)
    return Connector(
        result if reverse else graph,
        graph if reverse else result,
        gap=pt(37),
        stroke=Stroke(INK, pt(3)),
        visible=visible,
        key="apply",
    )


def matching(step: Matching):
    # Keep the matched side of the rule and its operator in the same color.
    focus, operators = step.latest(
        {
            Matching.INITIAL: (None, ()),
            Matching.MATCH_POW: (POWER.pattern, (POWER.subject,)),
            Matching.MATCH_MUL: (DOUBLE.pattern, (DOUBLE.subject,)),
            Matching.APPLY: (None, ()),
            Matching.EXPAND_POW: (POWER.replacement, (POWER.subject,)),
            Matching.ADD_TIMES: (POWER.replacement, (("c", "times"),)),
            Matching.EXPAND_MUL: (DOUBLE.replacement, (DOUBLE.subject,)),
            Matching.ADD_PLUS: (DOUBLE.replacement, (("a", "plus"),)),
        }
    )

    # The left graph stays frozen. Apply both matches to its copy on the
    # right so the new members can be compared with the original e-classes.
    phase = step.latest(
        {
            Matching.INITIAL: Rewrite.ORIGINAL,
            Matching.ADD_TIMES: Rewrite.PRODUCT,
            Matching.ADD_PLUS: Rewrite.SUM,
        }
    )
    applying = step >= Matching.APPLY
    return _rewrite_columns(
        egraph(width=_PANEL_WIDTH, focus=() if applying else operators),
        reveal(
            egraph(phase, width=_PANEL_WIDTH, focus=operators if applying else ()),
            applying,
        ),
        _application(),
        matches=step,
        focus=focus,
    )


class ParallelRewrite(StepEnum):
    MATCHES = auto()
    COMMANDS = auto()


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


def outline_operands(listing: Code) -> Code:
    """Only the single-letter operands refer to existing e-classes."""
    outline = diagrams.class_outline(0.55).padding(pt(2), edges=EdgeSet.vertical)
    for match in re.finditer(r"\b[a-d]\b", listing.text):
        listing = listing.decorate(TextSelection.range(*match.span()), outline)
    return listing


def instruction_list(version):
    source = listings.COMMAND_VERSIONS.at(version, reserve="both", show_changes=False)
    return code(source, 19, leading=1.2).key("commands")


def _ssa(listing):
    return panel("SSA instructions", outline_operands(listing), _PANEL_WIDTH)


def parallel_rewrite(step: ParallelRewrite):
    return _rewrite_columns(
        egraph(width=_PANEL_WIDTH),
        reveal(_ssa(instruction_list("initial")), step >= ParallelRewrite.COMMANDS),
        _application(),
        matches=Matching.ADD_PLUS,
    )


def commands(step: Commands):
    listing = instruction_list(step.version)
    explanation = step.latest(
        {
            Commands.INITIAL: None,
            Commands.REDUNDANT: (
                listings.REMOVED_ADD,
                Text.compose(identifier("2"), " is already in class ", identifier("b")),
            ),
            Commands.SIMPLIFY: (
                CodeSelection.within("%1", "(pow d, b)"),
                Text.compose("Reuse class ", identifier("b")),
            ),
            Commands.BATCH: (listings.INDEPENDENT_ADDS, "Batch independent adds"),
            Commands.APPLY: None,
        }
    )
    color, fill = (
        (RED, ROSE) if Commands.REDUNDANT <= step < Commands.SIMPLIFY else (TEAL, MINT)
    )
    notes = ()
    if explanation is not None:
        focus, note = explanation
        if listing.source.resolve(focus).lines is None:
            # Lead to the start of this line, clear of the assignment.
            listing = (
                listing.decorate(focus, Highlight(fill))
                .style(focus, SpanStyle(foreground=color))
                .anchor("target-line", TextSelection.covering_lines(focus))
            )
        else:
            listing = listing.highlight(
                focus, key="target-line", foreground=color, background=fill
            )
        notes = (
            Label(
                Anchor.descendant(
                    "commands", "target-line", RelativePoint.left, offset_x=pt(-8)
                ),
                text(note, 20, color, True).padding(EdgeInsets(trailing=pt(8))),
                placement=Beside("left", alternatives=(), gap=pt(28)),
                leader=Stroke(color, pt(1.6)),
                key="explanation",
            ),
        )
    operators = step.latest(
        {
            Commands.INITIAL: (),
            Commands.REDUNDANT: (("b", "two"),),
            Commands.BATCH: (),
            Commands.APPLY: diagrams.ADDED_OPERATORS,
        }
    )
    return _rewrite_columns(
        egraph(
            Rewrite.SUM if step >= Commands.APPLY else Rewrite.ORIGINAL,
            focus=operators,
            accent=color,
            width=_PANEL_WIDTH,
        ),
        _ssa(listing),
        _application(reverse=True, visible=step >= Commands.APPLY),
        *notes,
        show_rules=False,
    )


class ParallelMatch(StepEnum):
    MATCHES = auto()
    PARALLEL = auto()


def parallel_matching(step: ParallelMatch):
    parallel = step is ParallelMatch.PARALLEL
    matches = column(
        *(
            row(
                symbol(rule.site, 20, BLUE),
                code(rule.before, 20),
                gap=24,
                align="first_baseline",
            )
            for rule in (POWER, DOUBLE)
        ),
        gap=14,
    ).frame(width=pt(_PANEL_WIDTH), alignment=RelativePoint.left)

    def worker(key, y):
        return Connector(
            Anchor("before", RelativePoint.right, offset_y=pt(y)),
            Anchor("after", RelativePoint.left, offset_y=pt(y)),
            stroke=Stroke(INK, pt(3)),
            gap=pt(37),
            key=key,
            visible=parallel or y == 0,
        )

    return _rewrite_columns(
        egraph(width=_PANEL_WIDTH),
        matches,
        worker("above", -18),
        worker("search", 0),
        worker("below", 18),
        Label(
            PathAnchor("search"),
            text("Find matches", 22, INK, True),
            placement=BesidePath(side="above", gap=pt(42)),
        ),
        Label(
            PathAnchor("below"),
            block("Thread-safe e-graph", 234, 52, TEAL, 21),
            placement=BesidePath(side="below", gap=pt(24)),
        ),
    )
