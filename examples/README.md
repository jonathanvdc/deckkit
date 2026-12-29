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

### Follow the talk

- [talk.py](thesis_defence/talk.py) assembles the main talk.
  [chapters.py](thesis_defence/chapters.py) gives the title slide and the
  three chapter openers the same red field. On slides 8, 15 and 23, `Variants`
  measures the three paper titles and author lists together so that the
  publication details start on the same lines. Inside each chapter, the same red
  marks the active rule, choice or result. An illustration from the chapter
  overview appears again beside its walkthrough. The needle in a haystack
  ties the opening, equality saturation and the conclusion together.
  The programmer from slides 2 and 4 returns on slide 9 with the question
  and answer on the laptop screen.
  [illustrations.py](thesis_defence/illustrations.py) draws the artwork with
  editable canvas elements on a common 160 × 140 pt grid.
- The agenda links to six topics. The captions below the illustrations on
  slides 10, 19 and 24 jump to the examples. Clicking the drawings still
  advances the talk. Use the section name in the footer to return. On
  slides 5, 8, 15 and 23 the chapter title links back to the agenda.
  In an SVG export, open `slide-01-state-04.svg` for the complete agenda.
  Excerpts omit links to missing slides.
- [Page](thesis_defence/style.py) gives the body, emblem and figure note
  the same [step](../docs/builds-and-export.md#name-the-steps-of-a-slide).
  Each accepts fixed content or a function of the current step. Slides 2
  and 4 share the same workflow drawing with different reveal sequences.
  On slides 1, 32 and 33, `StepEnum.from_values` derives those sequences
  from the agenda or the code versions.
- Use a [stable key](../docs/authoring.md#address-slides-by-key) to find a
  slide, compare builds or attach notes. For example, try
  `--compare matching 0 1`, `--overlay analyses 3` or
  `defence_deck().with_notes({"agenda": "Welcome"})`. Open PowerPoint’s
  Selection Pane to find the titles, publication details and chart groups.

### Diagrams and graphs

- The rewrite tree on slide 6 uses `SharedWidthGroup` to align its leaves.
  An [edge clearance](../docs/graphs.md#reserve-space-for-edge-labels)
  makes room for each rule. `InlinePath` rotates the first two labels
  with their arrows. `BesidePath` puts the others above or below each
  fork. The last click traces one path all the way to the result.
- On slides 7 and 35, `Edge(constrain=False)` routes a return arrow
  without introducing a cycle into the layered layout. On slide 7,
  `GraphElements(edges=["feedback"])` delays the arrow until the repeat
  step. The caption follows the longest segment and inherits its visibility.
  Slide 32 reuses the same loop in miniature beside the library call.
- [E-graphs](thesis_defence/diagrams.py) place each operator or value in a
  rounded e-node inside a dotted `NodeGroup`. Edges leave member ports
  and reach the operand’s e-class. With `reserve_hidden=True` and
  `enclosure="visible"`, the outline grows around new alternatives while
  the other members keep their positions. The binder indices on slides
  13 and 61 use the same subscript notation in the graph and its caption.
  Both array accesses share the class for the index (1). The accumulator
  (0) feeds the sum directly.
- Slide 13 uses `RelativeLayout` to align the rewrite with the lambda chain.
  A self-loop returns from × to its own e-class. On slide 61,
  `LayeredLayout` aligns the fold and separates the two operands of the sum.
- [Circuit diagrams](thesis_defence/circuits.py) use
  [ConstraintLayout](../docs/positions.md) to distribute the FPGA blocks
  on slide 16. The red route connects the two gold pins. On slide 17,
  each operation reserves the width of its implementation. On slide 18
  the two implementations move into the pipeline in the same columns.
  Their matrix dimensions anchor two pairs of arrows. Each call sends
  operands to one circuit and gets a result back. All four wires appear
  with the shared circuit.
- Slide 20 uses `TreeLayout` for the skeletons. On slide 21, `Align`
  keeps MatVec above Flatten, Conv and cWgt. Saturation adds the padded
  alternative and its edges. The new 3 × 3 kernel matches the one
  below. Extraction emphasizes the route to the shared function. The
  padding diagram from slide 17 returns here and on slide 65.
- [rewriting.py](thesis_defence/rewriting.py) keeps the input graph in
  the same place on slides 25–27 and 34. Slide 25 applies two matches to
  a copy on the right. `GraphEvolution.revealing` adds the product
  and sum by key. The two arrows from + to class c represent c + c.
  `Distributed` separates the repeated operands at both ends. Two
  `EdgeEndpoint` labels mark the slots, which stay reserved between clicks.
- In [the background slides](thesis_defence/appendix.py), slide 42 places
  costs outside e-classes with `Beside`. Each new minimum highlights the
  e-node that produced it. `AlignedMath` aligns the rules at
  their equals signs. Slide 43 combines the square and cube evolutions
  with `square.then(product)`. `KeepPositions` preserves the old square
  and its inputs. [MathEvolution](../docs/mathematics.md) tracks the reused
  factor. The final question points to the class containing `2`.
  Slides 44 and 45 separate the bare graph from its side table before
  introducing the observer. The labels on slide 45 and its activity
  table share the same mapping. Slides 46 and 47 align the strategy
  and its metadata interface with `Variants`.
- [The last six slides](thesis_defence/additional.py) revisit LIAR and
  SkeleShare. Slide 61 swaps one icon at a time for an example. Slide 63
  anchors code samples, numbered callouts and a bracket to the stages of
  the pipeline. Slide 66 first highlights the padded rule. The
  next step pairs two nested calls with a connector between text ranges.

### Code, text and fitting

- On slides 9 and 12, [liar.py](thesis_defence/liar.py) lays out both
  versions of the programs. A shared width aligns the result arrows.
  The arrows appear with their targets.
  [Variants](../docs/authoring.md#select-a-variant) with `reserve="both"`
  keeps the headings fixed as one line becomes two. Slide 13 carries the
  selected expression’s color into the graph. Each rewrite rule occupies
  the same navy box. On the last click, the box turns red to match the
  extracted path. The `ifold` definition on
  slide 11 uses the same argument order as the examples on slides 12 and 13.
  The examples call the sum of squares the squared vector norm. The dot
  product rule on slide 13 starts at zero and multiplies the two elements.
- [listings.py](thesis_defence/listings.py) shares the SSA examples across
  slides 26, 27 and 51. On slide 27, `Commands.version` uses `latest()`
  to keep the listing still during an explanation. The result name keys
  each assignment, so `CodeSelection.within("%1", "(pow d, b)")` can
  follow an operand. A leader points to the affected line. Dotted outlines
  connect single-letter operands to the e-class notation. On slide 51, a
  [code comparison](../docs/presenting-code.md#select-the-parts-that-changed)
  identifies the instruction to cross out and the replacement to highlight.
  A full-width band groups the independent adds. Both dependency
  diagrams use the same keyed operations. The paper lists the unions
  separately, while the walkthrough on slide 27 presents them in
  reverse order as a third batch.
- On slide 32, [ViewThatFits](../docs/authoring.md#choose-a-layout-that-fits)
  chooses a row or column for the call and caption. A soft break before
  `condition` aligns the continuation with the first argument. The caption
  measures only the current description. The listing reserves every
  version and fits them together within 12–18 pt. The inset repeats
  the same operator colors as slide 7. An `InlinePath` label interrupts
  the return arrow. On slide 33, `CodeEvolution` tracks six strategies.
  Both slides use a custom `LineBand` with a dark edge to mark edits
  even when the projector washes out the background tint.
- [strategies.py](thesis_defence/strategies.py) carries the same colors
  across pseudocode, API calls and the comparisons on slides 39–41.
  Red marks stopping conditions, teal marks scheduling, and blue marks
  composition. On slide 37, [text ranges](../docs/authoring.md#anchor-a-text-range)
  link the new term in the explanation to the matching call in the listing.
  On slide 38, `.reserve_size(full, axes="width")` keeps the call aligned
  as the parallel execution argument appears.
- On slides 39–41, [FontSizeGroup](../docs/authoring.md#share-a-font-size-across-a-layout)
  fits three listings in a grid with 816 pt available after gaps.
  The 15 pt headings keep their ideal widths. Each column reserves all
  three versions, keeping the columns and the 16 pt code aligned across
  slides. Slides 50 and 51 reuse the grid. Slide 65 uses rows at full
  size and falls back to a compact comparison in a 550 × 190 pt inset.
- [The paper figures](thesis_defence/figures.py) include editable
  pseudocode and native PowerPoint tables. Figure 2 highlights the
  operations that change between listings. Figure 4 uses the paper’s
  condensed loops. Slides 37 and 39 show the reassignment at the end of
  the loop. Figure 5 preserves the original order of the counter increment
  and the strict `i < limit` test.

### Charts

- On slide 3, [chart annotations](../docs/chart-annotations.md) follow the
  CPU and AI curves, each with its own vertical axis. The caption links
  to each backup chart as its series appears. An `InlineField` looks up
  the slide number in the current outline, so the references still work
  when slides move. For slides 30 and 31,
  [history.py](thesis_defence/history.py) supplies 173 SPECint points
  and 25 training runs sampled from the original plots. `RegionMark`
  shades the single-core era. `PlotPoint` locates historical callouts.
- On slides 14, 28 and 55, [charts.py](thesis_defence/charts.py) uses a
  logarithmic scale with a reference line at 1×. Slide 14 measures
  program speedup. Slides 28 and 55 measure saturation speedup.
  The geometric mean has a reserved slot and a label on its bar. Slide 22 uses
  `BarMark(position="grouped")` and `group_domain` to hold the baseline
  still. Slide 48 introduces the three comparison engines together, then
  each Foresight mode with its own legend entry.
- Slides 49 and 56 link to each other through the monospaced `stencil2d`
  name in the title. The link is on a baseline-aligned `Inline` so the
  text keeps the title color in PowerPoint. Slide 49 opens with a key to
  seven series. One click replaces the key with lines and direct labels.
  The labels keep the same left edge as the key. Each
  related pair shares a color and differs in stroke pattern. On both
  slides and on slide 58, `LineMark(label=True)` groups by color channel,
  `PointMark` shows measurements and `label_policy="automatic"` separates
  endpoints with short leaders. Edit the data and rerun to replot.
- Figure 9 on slide 57 uses the same shaded geometric mean column as
  slides 14, 28 and 55. It uses `missing_label="×"` for three absent results
  and `clipped_label=True` for off-scale values. Ticks are a tenth of a
  decade apart. Unlabeled bars are estimates. The original Isaria bar
  for slim-2mm points below 1× despite its 3.22 label. The example keeps
  the drawn endpoint and flags the conflict.

### Inspect the builds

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
why the code uses 17.3 pt. The 860 pt frame leaves 416 pt for the listing
after the 420 pt library panel and 24 pt gap. At 17.4 pt the alternate
loop needs 417.6 pt, even while the first loop is visible. The command writes
`output/thesis-defence.fit.svg` with the limit marked on the slide.
Try `--explain 41 0 comparison-columns` for the chosen track sizes.
Use `--explain 41 0 comparison-listings` to see why a larger font would
exceed the available width, or `--explain 32 0 library-layout` to inspect the
rejected side-by-side alternative. Selecting a hidden placement, for
example `--explain 9 0 idiom-dot`, shows its reserved box in the preview.
Each explanation counts measurement requests, cache hits and the probes
used to evaluate each candidate. To see how
a compound node gets its height, use `--explain 21 0 top`. Its two
50 pt members share one row with 5 pt padding above and below.

Use `--explain 21 0 extraction-graph` to inspect the entire e-graph.
The nodes require about 493 × 373 pt. Routing the edges adds 23 pt on the
right and 11 pt above them. The SVG shows how those rectangles line up.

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
Try `--compare 21 3 4` to inspect the extraction step.
Use `--compare 66 2 3` to see the link between the two shared calls appear.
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
