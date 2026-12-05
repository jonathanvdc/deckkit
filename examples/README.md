# Run the DeckKit examples

Run these commands from the checkout after [installing DeckKit with PowerPoint
support](../README.md#make-a-slide). The showcase is a presentation about
DeckKit built with the same views covered in the guides.

```sh
python -m examples.render
```

Open `output/deckkit.pptx` in PowerPoint to play its click-through build.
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
