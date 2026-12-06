# Run the DeckKit examples

Run these commands from the checkout. The showcase takes the README's
benchmark from its first slide through a chart, table, pipeline diagram,
live code and terminal demo, split diff, theme comparison, and citations.
Each demo has an excerpt showing the DeckKit calls that produce it.

```sh
python -m pip install -e '.[pptx]'
python -m examples.render
```

Open `output/deckkit.pptx` in PowerPoint. The chart reveal advances once.
The code and terminal slide advances twice, typing a command and showing
its output on each advance.

To try individual components, run the gallery. It includes charts, canvas
drawing, annotations, and a code example that uses syntax highlighting.

```sh
python -m pip install -e '.[pptx,highlight]'
python -m examples.render --gallery
```

The gallery writes `output/gallery.pptx`. Either command accepts
`--output slides.pptx` to choose a different file. Add `--svg-dir output/svg`
to render every slide state as SVG in that directory, with filenames such
as `slide-01-state-00.svg`.

The decks use the bundled Source Sans 3 and Source Code Pro by default.
Pass `--font /path/to/font.ttf` to use a local file for regular, display, and
code text, or use `--display-font` and `--code-font` to override those roles
individually. The example runner embeds the default fonts in its SVG previews
when you run it without font overrides. For custom font embedding in your
own decks, see [Themes and fonts](../docs/themes-and-fonts.md#make-fonts-available-to-readers).

## Regenerate the README images

The cover, quickstart, theme comparison, and code-and-terminal GIF all
come from the showcase. After changing one of those slides, run these
commands from the checkout in a Python 3.12 environment to regenerate the
four files in `docs/assets`.

```sh
python -m pip install -e . -r examples/requirements-readme.txt
python -m examples.render_readme
```

The generator uses DeckKit's PNG and GIF exporters with the pinned resvg
rasterizer. The GIF includes code motion, typed commands, and the pause
before output. CI runs
`python -m examples.render_readme --check` to compare the rendered pixels
and GIF timing against the checked-in files without replacing them.
