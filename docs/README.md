# DeckKit guides

Start with [your first PowerPoint slide](../README.md#build-your-first-deck)
or explore the [showcase and component gallery](../examples/README.md).
The examples use Python 3.9 or later. The default Clarity theme includes
the fonts it needs.

Upgrading an existing deck? The [0.6.0 release notes](https://github.com/jonathanvdc/deckkit/releases/tag/v0.6.0)
cover changes since 0.5. For older decks, start with the
[0.5.0 release notes](https://github.com/jonathanvdc/deckkit/releases/tag/v0.5.0).

## Preview a view

Many examples build a single view, such as a chart or table. To preview
one in a browser, you only need the base package. If you’ve already
[installed DeckKit with PowerPoint support](../README.md#install-deckkit),
skip this step.

```sh
python -m pip install deckkit
```

Replace `content` with the view you want to try and run this script.

```python
from deckkit import Deck
from deckkit.views.slides import TitledSlide

content = "Compile time fell from 282 ms to 210 ms."
slide = TitledSlide("Results", content)
deck = Deck([slide])
deck.write_svg("preview.svg", embed_fonts=True)
```

Open `preview.svg` in your browser. If the example already defines a
`Slide` subclass, pass an instance directly to `Deck`, as in
`Deck([ResultsSlide()])`.

## Find a recipe

| Goal | Start here |
| --- | --- |
| Lay out a slide | [Choose a slide layout](authoring.md#compose-views) · [Subclass a slide](authoring.md#customize-a-slide) · [Size and align views](authoring.md#size-and-arrange-content) · [Share column widths](authoring.md#align-views-in-a-grid) |
| Present a result | [Metrics](authoring.md#compare-metrics-in-a-group) · [Lists](authoring.md#present-a-list-of-items) · [Tables](authoring.md#present-exact-values-in-a-table) · [Bar charts](charts-and-diagrams.md#map-data-to-marks) · [Trends and sparklines](charts-and-diagrams.md#show-a-trend-over-time) · [Chart annotations](chart-annotations.md) |
| Explain a process | [Milestones](charts-and-diagrams.md#show-a-sequence-of-milestones) · [Canvas and annotations](charts-and-diagrams.md#draw-at-the-allocated-size) · [Position views](positions.md) · [Connect views](connectors.md) · [Graphs](graphs.md) |
| Reveal content | [First click](builds-and-export.md#add-a-build-to-a-slide) · [Timed steps](builds-and-export.md#use-named-states-and-timed-steps) · [Speaker notes](authoring.md#add-speaker-notes) |
| Typeset mathematics | [Compose formulas](mathematics.md) · [Align equations](mathematics.md#align-a-derivation) · [Follow terms through a rewrite](mathematics.md#track-terms-across-builds) |
| Walk through code | [Highlight a listing](presenting-code.md#format-a-code-listing) · [Animate edits](presenting-code.md#show-code-changes-across-builds) · [Replay a terminal](presenting-code.md#replay-a-terminal-session) · [Compare snippets](presenting-code.md#compare-source-snippets) |
| Keep references current | [Citations](variables.md#cite-a-source-on-its-first-use-slide) · [Figures](variables.md#number-figures-and-refer-to-them-from-other-slides) · [Slide and section numbers](authoring.md#number-slides-and-sections) |
| Style a deck | [Theme overrides](themes-and-fonts.md#customize-clarity) · [Style precedence](themes-and-fonts.md#choose-which-style-wins) · [Typography](themes-and-fonts.md#style-text-and-code) · [Font embedding](themes-and-fonts.md#make-fonts-available-to-readers) |
| Debug a layout | [Query placements](inspection.md) · [Explain fitting](inspection.md#explain-fitting-decisions) · [Compare builds](inspection.md#compare-builds) · [Check stability](inspection.md#check-stability) · [Read diagnostics](inspection.md#read-diagnostics) · [Draw SVG overlays](inspection.md#choose-overlay-layers) |
| Share the result | [Choose an export format](builds-and-export.md#choose-an-export-format) · [Editable groups](authoring.md#add-shadows-and-preserve-groups) · [Native tables](builds-and-export.md#export-tables-to-powerpoint) · [Editable chart data](builds-and-export.md#export-charts-with-editable-data) |

For a failed render, [locate the slide and build](builds-and-export.md#find-the-slide-behind-an-error)
and [troubleshoot common problems](builds-and-export.md#troubleshoot-common-export-problems).
To contribute to DeckKit, see the [architecture and project checks](design.md).
