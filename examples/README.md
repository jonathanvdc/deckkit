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

Run `python -m examples.mathematics` to build
[Think in squares](mathematics.py). The eight slides connect a tiled square
to a sum, a quadratic equation, a shear and an integral. Advance slide 4
twice to watch the terms move as two strips combine.

- Open `output/mathematics.pptx` for the animated presentation and speaker notes.
- Use `output/mathematics-handout.pptx` for one page per build.
- Look in `output/mathematics-states/` for the 14 SVG previews.

See [Typeset mathematics](../docs/mathematics.md) for examples of inline
notation, aligned derivations and labels attached to measured terms.

## Regenerate the README and guide images

The README banner renders the showcase cover on a wider 5:2 canvas.
The quickstart and feature visuals also come from the showcase.
The two-column variation uses the same quickstart slide with `grid=True`.
The metric groups, animated Canvas, scatter chart, and labeled bar chart
come from the component gallery. The quadratic formula preview comes
from the mathematics showcase.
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
and terminal replay. CI runs
`python -m examples.render_readme --check` to compare the rendered pixels
and GIF timing against the checked-in files without replacing them.

## Check the documentation examples

With the [development dependencies](../docs/design.md#run-the-project-checks)
installed, run `python -m pytest tests/test_docs.py`. The tests run the
Python blocks on each page in order in a temporary directory. They also
compare both quickstart layouts with their previews at two different widths.
Install `rsvg-convert` to include the PNG and GIF export examples.
