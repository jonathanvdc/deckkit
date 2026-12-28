# Run the DeckKit examples

The showcase builds on the [README quickstart](../README.md#build-your-first-deck).
It turns the same compiler timings into charts, tables, and animations
and pairs each example with the Python that produced it.

Install DeckKit from PyPI with PowerPoint support. The example scripts
live in the repository, so clone it and run them from the repository root.
If you already have a checkout, skip the clone and use that directory.

```sh
python -m pip install "deckkit[pptx]"
git clone https://github.com/jonathanvdc/deckkit.git
cd deckkit
python -m examples.render
```

Open `output/deckkit.pptx` in PowerPoint. The chart, table, and terminal
walkthroughs pair Python excerpts with their rendered results. Short
examples put the notes below the code, while longer listings keep them
alongside it.

On slide 5, follow the dashed arrow between the chart edges to see how
the stack responds to a wrapped label. Slide 12 compares the four passes
in an [editable table](../docs/authoring.md#present-exact-values-in-a-table).
Slide 14 pairs the percentage change with its source and a numbered figure.

The chart reveal advances once.
The code and terminal slide advances twice, typing a command and showing
its output on each advance.

To try individual components, run the gallery. It includes charts, canvas
drawing, annotations, and a code example that uses the `highlight` extra
for syntax highlighting.

```sh
python -m pip install "deckkit[pptx,highlight]"
python -m examples.render --gallery
```

The gallery writes `output/gallery.pptx`. Its [metric groups](../docs/authoring.md#compare-metrics-in-a-group)
and [labeled bar chart](../docs/charts-and-diagrams.md#map-data-to-marks)
use the same illustrative measurements as the examples in the guides.
The first slide arranges four metrics in a two-column grid. The comparison
uses fractional `Grid` widths to show how skipping Lower saves 72 ms.
Advance twice on the pipeline slide to follow `return 2 + 3` through
parsing and constant folding.

On the throughput slide, advance once to reveal two metrics in one column.
The chart keeps its width because the hidden group reserves space. To
compare that with a layout that shrinks the chart, use
`ResultsSlide(reflow=True)` in [the gallery deck](render.py).

On the [Canvas slide](../docs/charts-and-diagrams.md#draw-at-the-allocated-size),
advance once to reveal the last two runs. The peak label moves from run 2
to run 3. The first two points keep their positions.

The [scatter chart](../docs/charts-and-diagrams.md#label-selected-points)
labels the rightmost Debug and Release points in their series colors.

Either command accepts
`--output slides.pptx` to choose a different file. Add `--svg-dir output/svg`
to render every slide state as SVG in that directory, with filenames such
as `slide-01-state-00.svg`.

The decks use the bundled Source Sans 3 and Source Code Pro by default.
Pass `--font /path/to/font.ttf` to use a local file for regular, display, and
code text, or use `--display-font` and `--code-font` to override those roles
individually. The example runner embeds the default fonts in its SVG previews
when you run it without font overrides. For custom font embedding in your
own decks, see [Themes and fonts](../docs/themes-and-fonts.md#make-fonts-available-to-readers).

## Present mathematics

[Think in squares](mathematics.py) is an eight-slide talk about area.
Start by counting the tiles in a square border. End by measuring the
part of a unit square that lies under a parabola.

Run these commands from the repository root to use the checked-out version
of DeckKit with PowerPoint support.

```sh
python -m pip install -e ".[pptx]"
python -m examples.mathematics
```

Open `output/mathematics.pptx` in slide show mode. The speaker notes
include prompts and click cues. For a static copy, use
`output/mathematics-handout.pptx` or the 18 SVG previews in
`output/mathematics-states/`. Pass `--output-dir talks/squares` to put
all three outputs in a different directory.

![The square is split into four regions. The two strip areas combine into a single term, 6x.](../docs/assets/square-expansion.gif)

To adapt the [source](mathematics.py), start with `mathematics_deck()`
for the slide order. Then try one of these changes.

- **Slide 4**. Advance twice to combine the strips. `EXPANSION` names each
  term so you can change its color in `Expand` across all three steps.
- **Slide 7**. `Determinant` uses the same shear value for the grid and
  the highlighted matrix entry. Change a fraction in `Shear` to update both.
- **Slide 8**. `Integral` passes the same rectangle heights to the diagram
  and the calculation. Add `THIRTY_TWO = 32` before `LIMIT` in `Strips`.

See [Typeset mathematics](../docs/mathematics.md) for examples of inline
notation, aligned derivations and labels attached to measured terms.

## Rebuild a thesis defence

[The thesis defence](thesis_defence/__init__.py) is a self-contained example
with a 29-slide talk and 37 backup slides. With DeckKit 0.6 or later and
the `pptx` extra installed, run the example from the repository root.

```sh
python -m examples.thesis_defence
```

Open `output/thesis-defence.pptx` in PowerPoint. The example uses DeckKit’s
bundled fonts, with no external artwork or input deck. It reinterprets the
original slides using editable shapes, text, charts and tables. Run the slide show
to see the 119 advances.

- Look up any slide by its [stable key](../docs/authoring.md#address-slides-by-key).
  For example, use `--compare matching 0 1`, `--overlay analyses 3`, or
  `--explain extraction 0 extraction-graph`. The same keys select slides in
  the stability checks and in `defence_deck().with_notes({"agenda": "Welcome"})`.
- Click a topic in the opening agenda to jump to its chapter. Click a
  running section title to return to the talk. When previewing every
  build as SVG, open `slide-01-state-04.svg` for the complete agenda.
  Return links open the title slide’s initial state. Excerpts omit links
  to missing slides.
- Start in [talk.py](thesis_defence/talk.py) to see how the same chapter
  layout introduces LIAR, SkeleShare and Foresight. [Page](thesis_defence/style.py)
  accepts a view or a drawing function and its
  [StepEnum](../docs/builds-and-export.md#name-the-steps-of-a-slide).
  Each page reads the current member with `self.steps.current(context.state)`
  and gets its click count from `self.timeline().advance_count`.
- Fixed walkthroughs use `StepEnum`. Slide 25 tests
  `step >= Matching.MATCH_POW` to show the first match. On slide 27,
  `Commands.version` uses `latest()` to keep the same code visible
  during the explanation. Slide 48 uses the value of each `RelativeTime`
  member to reveal zero, three, four or five chart series.
- The cover and slides 32 and 33 derive their steps from data. For
  example, `StepEnum.from_values("Strategy", listings.STRATEGIES)` follows
  the order of the code versions in [listings.py](thesis_defence/listings.py).
  Slide 33 selects the code version with `STRATEGY_VERSIONS.at(step)`. Slides 2 and 4
  share the `workflow` drawing. Their `Traditional` and `Modern` enums each
  define when the translation arrows appear.
- Open PowerPoint’s Selection Pane to find named title, navigation and
  figure notes. The [chapter slides](thesis_defence/talk.py) group each
  publication’s title, authors, and venue. Line charts group their marks
  and labels under the axis names.
- Slides 3 and 30 use [chart annotations](../docs/chart-annotations.md).
  The captions on slide 3 follow line segments and inherit their visibility.
  The figure note uses two linked `InlineField` values for the backup charts.
  Their slide numbers follow the selected deck. A chapter export omits
  unavailable numbers and links.
  On slide 30, `RegionMark` shades the single-core era and `PlotPoint`
  positions historical callouts on the same time axis.
- Slide 6 puts the first pair of
  rule names along the arrows with `InlinePath` and `rotation="tangent"`.
  `BesidePath(side="auto", allow_sliding=True)` places the remaining names
  beside their branches. The arrows follow both endpoints, and the captions
  follow the arrows. Only the expressions need explicit reveal conditions.
  The tree leaves room for the measured rule names with
  [`Edge(label_clearance=…)`](../docs/graphs.md#reserve-space-for-edge-labels).
- [The circuit diagrams](thesis_defence/circuits.py) use
  [ConstraintLayout](../docs/positions.md) to distribute logic blocks on
  slide 16. On slides 17 and 18 the weights attach to their operations.
  Slide 18 connects the two calls to a single circuit using the dimension
  labels as starting points, keeping the wires clear of the formulas.
- Slide 42 uses `Beside` to place cost labels outside e-classes. It reserves
  unrevealed costs and checks each build for overlaps and insufficient
  clearance. On slide 27 a leader follows the selected instructions.
- Slides 7 and 35 use `Edge(..., constrain=False)` to draw the return
  arrow without introducing a cycle into the layered layout. On slide 7
  `GraphElements(edges=["feedback"])` delays the return until the repeat step.
  Its caption inherits the edge’s visibility. `PathAnchor` selects the
  longest segment and `BesidePath` places the caption below it. On slide
  16 a dashed callout points to a wire’s midpoint behind the FPGA blocks.
- Slides 27 and 51 share a [code comparison](../docs/presenting-code.md#select-the-parts-that-changed)
  to cross out a removed instruction and underline its replacement operand.
  Named SSA results keep the two independent adds in focus after batching.
- On slide 32, [ViewThatFits](../docs/authoring.md#choose-a-layout-that-fits)
  chooses between a row and a column for the call and caption. One
  `Code` view uses `.soft_breaks("condition", align_after="(")` to align
  the continuation with the first argument. The caption and listing both select a `Loop` member
  with `selection=step`. The caption uses `reserve=None` to measure only
  the current description. The listing reserves space for every version
  and applies a reusable `FontSizeRange` to fit them all at the same size.
  [The appendix](thesis_defence/appendix.py) reuses that 12–18 pt range
  for the three strategy comparisons.
- On slides 39–41, [FontSizeGroup](../docs/authoring.md#share-a-font-size-across-a-layout)
  fits the three listings in a single grid. Each candidate size gets its
  own column allocation, with a shared pool of 806 pt after gaps.
  The 15 pt headings reserve their ideal widths with `keep_together=True`.
  Only the listings participate in the font search. Breaking long calls
  between arguments leaves room for 14.9 pt code on slide 41.
  Slides 50, 51 and 65 reuse the same grid for differently sized inputs.
  The grid can redistribute width before reducing the type. The example
  tests also place slide 65’s comparison in a 550 × 190 pt inset, where
  sharing width cuts the required height from 281 to 184 pt.
- [Spot illustrations](thesis_defence/illustrations.py) use editable
  canvas elements on a common 160 × 140 pt grid. The needle in a haystack
  introduces equality saturation on slide 5 and returns on the conclusion
  slide. The illustrations on slides 10, 19 and 24 link to the corresponding
  walkthroughs.
- A `SharedWidthGroup` sizes the leaves of the rewrite tree on slide 6.
  Slides 9 and 12 use the same technique to align the result arrows.
  Hidden rows and alternative expressions reserve their space.
- [Mathematics](../docs/mathematics.md) appears alongside the code. On
  slides 13 and 61 the binder indices use native subscript runs. The graph
  and its caption share the same notation. Slides 17 and 18 show matrix
  dimensions with `Math`. The weight label on slide 17 names the inline formula
  so the build checks can track it. Slide 42 aligns each cost rule at its
  equals sign with `AlignedMath`. Slide 43 tracks the square of `v` from
  the original expression to the reused factor with `MathEvolution`.
- `Text.compose` keeps prose and monospaced identifiers in one paragraph.
  The `stencil2d` spans on slides 49 and 56 link the scaling walkthrough
  and the supporting figure. Each link is optional for chapter exports.
  On slide 37, `TextSelection.span("term")` highlights the newly introduced
  term. Its key also anchors the connector back to the source listing.
- On slide 12, [Variants](../docs/authoring.md#select-a-variant) uses
  `Programs.ORIGINAL` and `Programs.REWRITTEN` as keys. With `reserve="both"`,
  the headings stay in place when a single expression becomes two lines.
  Slides 27 and 33 use
  `CodeEvolution.at(..., reserve="both")` to size each panel from all
  versions. On slide 38, `.reserve_size(full, axes="width")` keeps the
  call aligned as the parallel execution argument appears.
- [The code walkthroughs](thesis_defence/talk.py) highlight individual
  expressions on slides 9, 13 and 25. On slide 27, a label follows the
  highlighted instruction, then the two lines in the first batch. Slides
  26, 27 and 51 reuse the same `CodeDocument` objects. The SSA result name
  identifies each assignment, so `CodeSelection.within("%1", "pow d, b")`
  targets the operand even when its instruction moves. Slide 33 uses
  `CodeEvolution` to follow six versions of a strategy. Whole-line highlights
  on slides 27, 33 and 51 span the listing, including the width reserved for
  longer versions. Selecting just an operand keeps the fill tight to its text. On slide 37, the arrows
  run from styled words in `Text` to the matching function calls in `Code`.
  See [text ranges](../docs/authoring.md#anchor-a-text-range) for how to
  attach labels and connectors to a named selection. Figure 2 on slide 50
  highlights the operations that change between the two listings. Slide 51
  strikes out the redundant instruction, underlines its replacement and
  groups the independent adds with a band.
- [The charts](thesis_defence/charts.py) use `LogScaleSpec` and `RuleMark`
  to show speedups and slowdowns around 1× on slide 14. On slide 22,
  `BarMark(position="grouped")` uses `group_domain` to reserve both
  engine slots. Each group uses the kernel name as the row key. Slide 48
  combines grouped bars with a base-2 log scale and a five-series
  `Legend(position="top")`.
- On slides 49, 56 and 58, a single `LineMark` groups each chart’s
  measurements by color. On slide 49, `visible` reveals six more lines
  after the total saturation line. The axes and two-row bottom legend
  stay fixed. Slide 56 shows the same measurements with
  `LineMark(label=True)` to name each series at its endpoint.
  `Chart(label_policy="automatic")` separates the labels and adds
  short leader lines where needed.
  Slides 28 and 55 share the same logarithmic bar chart. On slides
  49 and 56 equal vertical distances correspond to equal speedup ratios.
  Slide 58 labels the isolated and incremental curves directly. All three
  line charts use `PointMark` to show the individual measurements.
  The charts export as editable shapes. Change the data in
  [charts.py](thesis_defence/charts.py) and rerun the example to replot.
- [The e-graphs](thesis_defence/diagrams.py) draw each operator or value
  as a rounded e-node inside a dotted `NodeGroup`. Each `Edge` runs from
  a member port on the operator to a port on the operand’s e-class.
  On slide 25, the two arrows from `+` to class `c` represent `c + c`.
  Both ends use `Distributed` attachments to separate repeated operands.
  Two `EdgeEndpoint` labels mark the assigned slots with small dots.
  Each edge follows its operator and operand class. The dots follow
  their edges. Hidden edges keep their slots between clicks.
  With `reserve_hidden=True` and `enclosure="visible"`, alternatives keep
  their slots while the outline grows around the visible members.
  The red costs on slide 42 belong to whole classes.
  `GraphEvolution.revealing` describes the product and sum rewrites
  by node and member key. The references remain available for direct
  jumps to any build. On slide 43 the square and cube use separate
  references so the new cube can join the existing graph.
  `square.then(product)` prepares the combined sequence once. The tests
  compare its authored changes with the visible graph on every build.
  On slide 25, `changes_from` checks the exact additions to the visible
  graph, including two separate operands of the sum.
- Slide 13 uses `RelativeLayout` to align the rewrite with the lambda chain.
  Slide 61 uses `LayeredLayout` with a preferred alignment on the fold
  operator and a measured gap between the two operands of the addition.
  Slide 43 adds the cube to the graph on demand. `KeepPositions`
  preserves the old square and its two inputs across this change.
  On slide 13, the feedback arrow leaves × and returns to the top of its
  own class at `Side("top", at=0.78)`. DeckKit routes the loop automatically.
  The shared e-graph on slides 25 and 42 lets DeckKit order its leaves
  and find space for the long arrows between layers.
  Slide 20 uses `TreeLayout` for the skeletons. On slide 21, one `Align`
  rule in `LayeredLayout` keeps the MatVec member directly over Flatten,
  Conv and cWgt. Arrows from the padded operator route around the first operator
  and down to the shared function that invokes MatVec. See [the graph guide](../docs/graphs.md).
- The [appendix figures](thesis_defence/figures.py) include editable code
  listings and native PowerPoint tables. The listings on slides 41 and 52
  advance the loop state on each rewrite. Slide 53 uses a Python closure
  to count calls and stop before exceeding the iteration limit.
  Figure 9 on slide 57 uses
  `missing_label="×"` for three missing results and `clipped_label=True`
  for values beyond the log scale. `Axis(ticks=...)` places ticks every
  tenth of a decade. `DataLabel(color="series")` matches the label
  color to the engine. Unlabeled bars are estimates. The
  original Isaria bar for slim-2mm points below 1× despite its 3.22
  label. The example preserves the drawn endpoint and flags the conflict.

Run `python -m examples.thesis_defence --inspect` to group layout warnings
across all 185 states and run [build stability checks](thesis_defence/__init__.py).
Semantic tags select operands, rewrite items, costs and original routes
independently of placement keys. The graph checks inspect resolved
ports and edge paths. Operand edges must also clear unrelated nodes
and neighboring members by at least 5 pt.
`require_font(text_role="code", fixed_pitch=True)` checks the actual face
used for each listing, inline identifier and mathematical symbol marked
as code, including runs split by font fallback. The theme assigns
Source Code Pro to these spans and Source Sans 3 to prose.
Slide 21 uses `for_each` to track every e-class and checks the padded
operator from `Extraction.SATURATE` onward. Its connector is checked only
while visible. On slide 32 a shared selector keeps the listing and its
fitted font size fixed as the caption and program advance. Slide 33 uses
a custom measurement to check the width of the moving highlight.

Run `python -m examples.thesis_defence --explain 32 0 loop-listing` to see
why the code uses 14.8 pt. The 860 pt frame leaves 416 pt for the listing
after the 372 pt library panel and 72 pt gap. Height sets the limit.
At 14.9 pt the alternate loop needs 402.3 pt in a 400 pt frame, even while
the first loop is visible. The command writes
`output/thesis-defence.fit.svg` with the limit marked on the slide.
Try `--explain 41 0 comparison-columns` for the chosen track sizes.
Use `--explain 41 0 comparison-listings` to see why a larger font would
exceed the available height, or `--explain 32 0 library-layout` to inspect the
rejected side-by-side alternative. Selecting a hidden placement, for
example `--explain 9 0 idiom-0`, shows its reserved box in the preview.
Each explanation counts measurement
requests, cache hits and the probes behind the candidates. To see how
a compound node gets its height, use `--explain 21 0 top`. Its two
32 pt members share one row with 5 pt padding above and below.

Use `--explain 21 0 extraction-graph` to inspect the entire e-graph.
The node layout requires 492.5 × 374 pt. The allocation grows to 515.5 × 385 pt
to include the routed edges. The SVG shows how those rectangles line up.

Try `--explain 60 0 results-table` to see how the native tables on slides
59 and 60 size their columns. Each column starts at its preferred width.
Slide 59 divides the remaining space equally. Its `megabytes` formatter
keeps values like `40\u00a0MB` together with a nonbreaking space.
Slide 60 gives the solution columns more of the remaining space using
`ColumnWidth(weight=...)`. Inspect
`table.sizing.width.inputs` on the traced layout node to see each column's
width and the `extra width` term that contributed to it. On slide 60, the
`2mm`, `gemm` and `slim-2mm` rows tie for the widest LIAR solution, while the
`gemm` row sets the width of the Foresight solution column.

Run `python -m examples.thesis_defence --compare 27 0 4` to compare the
first and last SSA builds. It prints a change summary and writes
`output/thesis-defence.comparison.svg`. Dashed orange outlines show previous
geometry, teal shows new geometry and purple arrows show movement.
The overlay shows changed anchors and attachments and skips redundant
inherited movement arrows. The counts describe layout changes. A color
change alone can leave every placement unchanged.
Try `--compare 21 3 4` to see the sharing link appear with fixed endpoints.
To inspect the final extraction graph, run
`python -m examples.thesis_defence --overlay 21 4`. It writes
`output/thesis-defence.layout.svg` with fitting bounds, paths and diagnostics.
The PowerPoint export uses the same compilation and stays free of overlays.
Slide numbers start at 1 and the opening step is 0. See the
[inspection guide](../docs/inspection.md) for scoped queries and custom checks.

Pass `--svg-dir output/defence-svg` to preview all 185 states. If you
have the original 66-slide presentation, add
`--notes-from "Thesis Defence Slide Deck.pptx"` to copy the speaker notes
by slide number. The example omits the original notes by default.
Use `--output` to choose a different PowerPoint file.

## Regenerate the README and guide images

The README banner renders the showcase cover on a wider 5:2 canvas.
The quickstart and feature visuals also come from the showcase.
The two-column variation uses the same quickstart slide with `grid=True`.
The metric groups, animated Canvas, scatter chart, and labeled bar chart
come from the component gallery. The quadratic formula preview and
square expansion animation come from the mathematics example.
The build, citation, and figure previews come from the first Python block
in each illustrated guide section. Keep deck construction in that block
and export calls in the next one. After editing an example, use a Python
3.12 environment to install your checkout in editable mode and regenerate
`docs/assets` with the same dependencies as CI.

```sh
python -m pip install -e . -r examples/requirements-readme.txt
python -m examples.render_readme
```

The generator uses DeckKit's PNG and GIF exporters with the pinned resvg
rasterizer. The animations include the timed chart reveal, code edits,
terminal replay and square expansion. CI runs
`python -m examples.render_readme --check` to compare the rendered pixels
and GIF timing against the checked-in files without replacing them.

## Check the documentation examples

With the [development dependencies](../docs/design.md#run-the-project-checks)
installed, run `python -m pytest tests/test_docs.py`. The tests run the
Python blocks on each page in order in a temporary directory. They also
compare both quickstart layouts with their previews at two different widths.
Install `rsvg-convert` to include the PNG and GIF export examples.
