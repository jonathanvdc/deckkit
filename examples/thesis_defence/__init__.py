"""Recreate the 66-slide thesis defence without external assets."""

from deckkit import Deck, Section
from deckkit.geometry import RelativePoint
from deckkit.graphs import NodeGroup
from deckkit.inspection import (
    Check,
    DeckInspection,
    Diagnostics,
    LayoutSelector,
    check_placements,
    check_positions,
    for_each,
    minimum_clearance,
    minimum_edge_clearance,
    no_crossings,
    no_overlap,
    require_font,
    stable,
    stable_anchor,
    stable_bounds,
    stable_fitted_font_size,
    stable_font_size,
    stable_path,
    stable_ports,
    stable_position,
    valid_attachments,
)
from deckkit.units import pt

from . import additional, appendix, chapters, circuits, figures, talk
from .style import THEME


def defence_deck() -> Deck:
    return Deck(
        [
            Section("Introduction", talk.introduction(), key="intro"),
            Section("LIAR", talk.recognition(), key="liar"),
            Section("SkeleShare", talk.hardware(), key="skeleshare"),
            Section("Foresight", talk.engine(), key="foresight"),
            Section("Conclusion", [chapters.conclusion()], key="conclusion"),
            Section(
                "Background",
                appendix.backup(),
                key="background",
            ),
            Section("Foresight", figures.figures(), key="figures"),
            Section(
                "LIAR & SkeleShare",
                additional.slides(),
                key="additional",
            ),
        ],
        theme=THEME,
    )


def check_builds(report: DeckInspection) -> Diagnostics:
    """Check the fixed parts of each diagram or listing as the speaker advances."""
    listing = LayoutSelector(key="loop-listing")
    costs = LayoutSelector(tag="cost")
    routes = no_crossings(LayoutSelector(where=lambda n: n.path is not None))
    rules: dict[str, list[Check]] = {
        "phase-order": [
            stable_bounds(key="phase-tree"),
            stable_bounds(key="rule-source-to-choice-0"),
            minimum_clearance(
                LayoutSelector(tag="rewrite-item"),
                None,
                pt(5),
                within="phase-tree",
                include_hidden=True,
            ),
            stable_bounds(key="source"),
            stable_bounds(key="choice-0"),
            stable_path(key="source-to-choice-0"),
        ],
        "lowering": [
            check_positions,
            stable_bounds(key="pipeline"),
            stable_bounds(key="pad"),
            stable_anchor(
                "dimensions", key="weights", from_step=circuits.Lowering.PIPELINE
            ),
        ],
        "invocation": [
            check_positions,
            stable_bounds(key="pipeline"),
            stable_bounds(key="lower"),
        ],
        "programs": [for_each(LayoutSelector(tag="idiom"), stable_bounds())],
        # Both the class and its operator have the key 'fold'.
        "fold": [stable_anchor("fold", key="fold", view_type=NodeGroup)],
        "ingredients": [check_positions],
        "attach": [stable_bounds(key="metadata-listing")],
        "approach": [check_positions, stable_bounds(key="pipeline")],
        "tiling": [
            stable_anchor("inner", key="padded", from_step=additional.Tiling.PAD),
            stable_anchor("inner", key="convolution"),
        ],
        **{
            key: [stable_bounds(key="annotated"), stable_bounds(key="bare")]
            for key in ("metadata", "metadata-active")
        },
        "incremental": [
            check_positions,
            stable_bounds(key="reuse"),
            *(
                stable_path(key=k, when="visible")
                for k in ("square-left", "square-right", "square-to-v")
            ),
            *(
                stable_bounds(key=k, view_type=NodeGroup)
                for k in ("square", "two", "v")
            ),
        ],
        "matching": [
            routes,
            stable_bounds(key="before"),
            stable_bounds(key="after"),
            stable_path(key="apply", when="visible"),
            for_each(LayoutSelector(tag="power-input"), stable_ports()),
        ],
        "extraction": [
            routes,
            for_each(LayoutSelector(view_type=NodeGroup), stable_bounds()),
            stable_anchor("matvec", key="top"),
            stable_position(
                key="pad",
                anchor=RelativePoint.center,
                from_step=circuits.Extraction.SATURATE,
            ),
            stable_anchor("pad", key="top", from_step=circuits.Extraction.SATURATE),
            stable_path(key="pad-to-f", when="visible"),
            for_each(LayoutSelector(tag="original-route"), stable_path()),
        ],
        "command-order": [stable_bounds(key="commands")],
        "loop-api": [no_crossings(LayoutSelector(tag="api-callout"))],
        "loops": [
            stable_bounds(key="library-call"),
            stable_position(key="loop-caption"),
            stable_font_size(key="loop-caption"),
            stable_bounds(listing),
            stable_fitted_font_size(listing),
        ],
        "strategies": [
            stable_bounds(key="strategy-panel"),
            # The highlight follows the edit, but always spans the whole listing.
            stable(
                key="change",
                measure=lambda n: n.bounds.width,
                name="Highlight width",
                tolerance=pt(1e-6),
            ),
        ],
        "parallelism": [stable_bounds(key="invocation")],
        "analyses": [
            routes,
            stable_bounds(key="cost-equations"),
            check_placements,
            check_positions,
            for_each(costs, stable_bounds()),
            no_overlap(costs, include_hidden=True),
            no_overlap(
                costs,
                LayoutSelector(tag="operand"),
                include_hidden=True,
            ),
            minimum_clearance(
                costs, LayoutSelector(view_type=NodeGroup), pt(5), include_hidden=True
            ),
        ],
    }
    general = report.check(
        require_font(text_role="code", fixed_pitch=True),
        require_font(text_role="math", family="STIX Two Math"),
        valid_attachments(require_boundary=True),
        minimum_edge_clearance(),
        minimum_edge_clearance(pt(5), edges=LayoutSelector(tag="operand")),
    )
    checks_by_slide = (
        report.slide(key).check(*checks) for key, checks in rules.items()
    )
    return Diagnostics(
        issue for findings in (general, *checks_by_slide) for issue in findings
    )
