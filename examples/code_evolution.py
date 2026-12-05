"""Export an editable two-slide demo of code edits and a moving focus band."""

from __future__ import annotations

from argparse import ArgumentParser
from pathlib import Path

from deckkit import Deck
from deckkit.animation import AfterPrevious, SlideTimeline, TimelineStep
from deckkit.fonts import Font
from deckkit.theme import (
    CaptionTextStyle,
    MutedColor,
    PrimaryColor,
    SurfaceColor,
    TitleTextStyle,
    Typography,
)
from deckkit.themes import ClarityTheme, CodeFont
from deckkit.units import pt
from deckkit.views import CodeEvolution, Context, Slide, State, Text, View, VStack
from deckkit.views.semantic import Terminal


class Walkthrough(Slide):
    def __init__(
        self, title: str, evolution: CodeEvolution, builds: SlideTimeline, font: Font
    ) -> None:
        self.title = title
        self.evolution = evolution
        self.builds = builds
        self.font = font

    def timeline(self) -> SlideTimeline:
        return self.builds

    def body(self, context: Context) -> View:
        code = self.evolution.at(
            context.state["version"],
            focus_line=context.state["focus"],
            show_changes=context.state["changes"],
        )
        panel = Terminal(code, width=pt(636), height=pt(138)).style(
            chrome="none",
            background=SurfaceColor,
            foreground=PrimaryColor,
            typography=Typography(self.font, pt(21), line_height=pt(27)),
        )
        return VStack(
            Text(self.title).font(TitleTextStyle),
            panel,
            Text(context.state["caption"])
            .font(CaptionTextStyle)
            .foreground_style(MutedColor)
            .key("caption"),
            spacing=pt(22),
        ).padding(pt(42))


def _state(version: str, focus: int, caption: str, *, changes: bool = True) -> State:
    return State(version=version, focus=focus, caption=caption, changes=changes)


def make_deck(theme: ClarityTheme, code_font: Font) -> Deck:
    guarded = CodeEvolution.from_text(
        (
            "initial",
            "items = load()\nresult = transform(items, limit=10)\nsave(result)",
        ),
        (
            "guarded",
            "items = load()\nif items:\n    result = transform(items, limit=25)\n    save(result)",
        ),
        language="python",
    )
    guarded_builds = SlideTimeline(
        _state("initial", 1, "Load the items before transforming them."),
        (
            TimelineStep(
                _state(
                    "guarded", 3, "Add a guard, raise the limit, and indent the save."
                )
            ),
            TimelineStep(
                _state(
                    "guarded",
                    3,
                    "Add a guard, raise the limit, and indent the save.",
                    changes=False,
                ),
                trigger=AfterPrevious(delay=1.8),
            ),
            TimelineStep(
                _state("guarded", 4, "Save the result inside the guard.", changes=False)
            ),
        ),
    )
    pipeline = CodeEvolution.from_text(
        (
            "pipeline",
            "records = read_source()\nclean = normalize(records)\nreport = summarize(clean)\npublish(report)",
        ),
        language="python",
    )
    pipeline_builds = SlideTimeline(
        _state("pipeline", 1, "Read the source records."),
        (
            TimelineStep(
                _state("pipeline", 2, "Normalize the records before summarizing.")
            ),
            TimelineStep(
                _state("pipeline", 2, "Normalization keeps input formats consistent.")
            ),
            TimelineStep(_state("pipeline", 3, "Summarize the normalized records.")),
            TimelineStep(
                _state("pipeline", 4, "Publish the report."),
                trigger=AfterPrevious(delay=1.8),
            ),
        ),
    )
    return Deck(
        (
            Walkthrough("Guard the transformation", guarded, guarded_builds, code_font),
            Walkthrough(
                "Follow the reporting pipeline", pipeline, pipeline_builds, code_font
            ),
        ),
        theme=theme,
        width=pt(720),
        height=pt(350),
    )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font")
    parser.add_argument("--code-font")
    args = parser.parse_args()
    theme = ClarityTheme(
        font=Font(args.font) if args.font else None,
        code_font=Font(args.code_font) if args.code_font else None,
    )
    code_font = theme.token_resolver()[CodeFont]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    make_deck(theme, code_font).write_pptx(args.output)
