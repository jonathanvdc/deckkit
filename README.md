# deckkit

Experimental declarative Python presentation framework. Author composed views, compile
constrained layout into a scene, then export that scene to SVG or PowerPoint.

```python
from deckkit import Deck
from deckkit.fonts import Font
from deckkit.themes import ClarityTheme
from examples.api_sketch import MetricsSlide

deck = Deck(
    [MetricsSlide()],
    theme=ClarityTheme(),
)
deck.write_pptx("metrics.pptx")
```

## Run the prototype

Python 3.9+ and a TrueType/OpenType font file are required. HarfBuzz shapes text and Pillow supplies FreeType metrics. Fonts are not bundled.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[pptx,dev]'
python -m examples.render
pytest
mypy
```

On macOS, `/System/Library/Fonts/Helvetica.ttc` is an example font path. Tests also
recognize DejaVu Sans on Linux and Arial on Windows; override with `DECKKIT_FONT`.

The example deck demonstrates composition, changing emphasis, insertion and
layout-driven resizing. It writes `output/prototype.pptx`.
PPTX uses native text, rectangles and images. Explicit state sequences compile
to native PowerPoint build timing; static SVG continues to represent one selected state.

Start with [API examples](examples/api_sketch.py) and [design decisions](docs/design.md).
The public API is provisional. State snapshots accept independent named inputs. Modifiers
copy values; order matters. Explicit keys are slide-global and must be unique.

Current limits: whitespace wrapping, named fonts per typography role, explicit font stand-ins,
no automatic text shrinking, no Grid/media runtime, a deliberately small native animation
subset, and no PowerPoint grouping yet. Geometry is shared by both backends, but font rendering
and baseline placement still require validation in PowerPoint. Text is prewrapped.
Image payloads are stored in the resolved scene.

PyPI packaging is scaffolded, but nothing has been published. The distribution name,
license and compatibility policy remain decisions for the project owner.


## Type annotations

The package ships a `py.typed` marker. `mypy` checks the library in strict mode and
runs static public-API contract checks in `tests/typing`. Fluent modifiers preserve
the concrete view type, including custom subclasses. Layout policies and text
measurers use protocols; compiled trees, scenes, changes and traversal are typed.

Application state and extensible property mappings intentionally accept arbitrary
values. Built-in modifier payloads use a tagged union. HarfBuzz and fontTools use
module-specific typing overrides. The untyped python-pptx color factory has a local
exception.


## Presentation builds

Animation uses typed values and explicit state boundaries stored on each slide. Steps
default to presenter advance; timed steps use `AfterPrevious` or `WithPrevious`.

```python
from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.views import Slide


class PipelineSlide(Slide):
    def timeline(self):
        return SlideTimeline.steps(3)

    def body(self, context):
        return pipeline_for(context.state["step"])


compiled = compiler.compile_deck(
    Deck([PipelineSlide()], theme=compiler.environment.theme)
)
pptx.render(compiled, "animated.pptx")
```

`SlideTimeline.steps(3)` creates `State(step=0)` through `State(step=2)`, advancing
on each presenter click. `SlideTimeline.advance_through(...)` accepts arbitrary state snapshots.
For custom timing or per-step animation, construct `SlideTimeline(initial, subsequent)` with
explicit `TimelineStep` values. Static slides inherit the default one-state timeline.

Views opt into layout animation and insertion/removal transitions with typed modifiers:

```python
VStack(
    Text("Optional").key("optional").transition(Transition.fade())
    if context.state.get("show", True)
    else None,
    Text("Persistent").key("persistent"),
).animation(Animation.smooth())
```

To reveal content without moving its neighbors, keep it in the view tree and use
`.hidden(when=not context.state.get("show", True))`. Hidden views retain their measured
space and annotation anchors. Their content appears when the condition becomes
false. Calling `.hidden()` keeps a view hidden unconditionally.

The shared animation program retains identities, endpoint geometry, triggers, effects,
and shape lifetimes without depending on PresentationML. PPTX currently lowers appear,
disappear, fade, positional reflow, presenter advance, and timed builds. Unsupported
content changes fail by default. Authors can explicitly request a crossfade or discrete
fallback. Rasterization is not a fallback.


## Physical units

Distances require immutable `Length` values; bare floats are no longer accepted.

```python
from deckkit import Deck
from deckkit.fonts import Font
from deckkit.themes import ClarityTheme
from deckkit.units import cm, inch, pt
from deckkit.views import Rectangle, Text

heading = Text("Compiler performance").padding(pt(16))
box = Rectangle().frame(width=inch(3), height=cm(2))
deck = Deck(
    [],
    theme=ClarityTheme(),
    width=inch(13 + 1 / 3),
    height=inch(7.5),
)
```

`pt(72)`, `inch(1)` and `cm(2.54)` describe the same length. Lengths support addition,
subtraction, comparisons and scalar multiplication/division. Dividing two lengths
returns a dimensionless ratio. There is no implicit conversion to float; `.points`
is the explicit conversion for measurement/export integrations. Nonfinite lengths
are rejected; flexible allocation remains a separate layout concept.

Concrete proposals, placement plans, scene bounds, font sizes and measured text
metrics all retain `Length`. Flex weights and line-spacing multipliers remain floats.
Custom layout policies receive `ProposedSize`; either dimension can be `None` to ask
for the child's ideal size. Proposals are advisory: layouts may return a different size
and may place children outside their own bounds, including at negative offsets. Drawing
is not implicitly clipped.

## Layout

Layout modifiers wrap the view they modify. Apply them in the order you want
the resulting views to nest.

```python
from deckkit.geometry import RelativePoint
from deckkit.views import EdgeSet, Text, unbounded

title = (
    Text("Compiler performance")
    .frame(
        min_width=pt(240),
        ideal_width=pt(480),
        max_width=unbounded,
        alignment=RelativePoint.left,
    )
    .padding(pt(16), edges=EdgeSet.horizontal)
)
```

Exact `width` and `height` values create fixed frames. Flexible frames accept minimum,
ideal and maximum dimensions; `unbounded` consumes a concrete size proposed by the
parent and falls back to the ideal child size for an unspecified proposal. Because
frame and padding return wrapper views, their result type is `View`, and reversing
their order changes which wrapper is outermost. Like SwiftUI, a frame does not clip
or reject an oversized child; it aligns that child relative to the reported frame.

For different amounts on each side, pass `EdgeInsets` to `padding()`. Omitted
insets default to zero, so `padding(EdgeInsets(top=pt(8), leading=pt(16)))`
adds space above and to the leading side in one call.

### Stack alignment and spacing

`HStack` aligns children vertically using `"top"` (the default), `"center"`, or
`"bottom"`. `VStack` aligns children horizontally using `"leading"` (the default),
`"center"`, or `"trailing"`. For example, `HStack(figure, caption, alignment="bottom")`
lines up the bottom edges of views of different heights.

Use `Spacer()` to distribute spare space along a stack's main axis. A spacer
with `min_length=pt(12)` keeps at least 12 points on that axis, while `Spacer(pt(12))`
reserves exactly 12 points. Outside a horizontal or vertical stack a spacer
uses both axes. Spacers participate in the stack's usual spacing between children.

```python
from deckkit.views import HStack, Spacer, Text

row = HStack(Text("Status"), Spacer(), Text("Ready"))
```

Use `Divider()` to separate items without enlarging the stack along the
divider's length. In an `HStack` it draws vertically to match the row height,
and in a `VStack` it draws horizontally to match the column width. It takes up
only its stroke width along the stacking axis. Outside a stack it defaults to
horizontal and uses the offered width. Set `orientation="vertical"` to override
the direction, and pass a `Stroke` to customize the rule.

```python
from deckkit.canvas import Stroke
from deckkit.units import pt
from deckkit.views import Divider, HStack, Text

row = HStack(Text("Status"), Divider(Stroke(dash=(pt(3), pt(2)))), Text("Ready"))
```

### Backgrounds and overlays

Use `.background(view)` or `.overlay(view)` when a decoration should follow
the measured size of another view. Padding added before the background contributes
to its size. In this example the padded text determines the badge's dimensions.

```python
badge = Text("Ready").padding(pt(6)).background(Rectangle(corner_radius=pt(4)))
```

Both modifiers center the decoration by default and accept an alignment such
as `alignment=RelativePoint.top_right`. A decoration can extend outside the reported bounds.
`ZStack` sizes its composition using all of its layers.

### Opacity and gradient fills

Use `view.opacity(0.5)` to fade text, images, fills, and strokes while keeping their
layout. Nested opacity values multiply. Opacity is applied to each paint operation,
so overlapping shapes in a faded stack can still show through one another in both
SVG and PowerPoint.

Set `fill=LinearGradient(...)` on `Rectangle` or `Text` to use a gradient.
Each stop can use a color or a design token and has its own opacity. The angle
runs clockwise from the positive x-axis, so 90 degrees runs from top to bottom.

```python
from deckkit.paint import GradientStop, LinearGradient
from deckkit.themes import AccentColor, Color

wash = LinearGradient(
    (GradientStop(AccentColor, 0, opacity=0.6), GradientStop(Color("#FFFFFF"), 1)),
    angle=90,
)
heading = Text("Results", fill=wash)
```

### Offset and coordinate placement

Use `.offset(x=pt(4), y=pt(-2))` to shift the content of a view while preserving
the space it occupies in its layout. For placement in a fixed region, use
`.position(x=pt(120), y=pt(40))`. It places the view's center at those coordinates
from the top-left of the region. Pass `anchor=RelativePoint.top_left` to place
its top-left corner instead.

Positions inside a fixed frame or a `ZStack` with an explicit size share that
container's coordinates. An axis with no size proposal uses the child's measured
size. Apply `.key()` before positioning when an annotation should follow the
moved view's bounds.

### Shapes in layout

Use `Ellipse`, `Line`, and `Path` from `deckkit.views` alongside text and other
views in stacks, frames, backgrounds, and overlays. An ellipse fills the
space offered by layout, so give it a frame when you want a specific size.
Lines and paths measure themselves from their endpoints and control points,
with each dimension at least as large as the stroke width. A frame positions
their geometry within its bounds while preserving the original dimensions in
points. SVG and PowerPoint both export the shapes as native vectors.

```python
from deckkit.canvas import LineTo, MoveTo, QuadraticTo, Stroke
from deckkit.geometry import Point
from deckkit.theme import AccentColor
from deckkit.units import pt
from deckkit.views import Ellipse, HStack, Line, Path

stroke = Stroke(AccentColor, pt(2))
shapes = HStack(
    Ellipse(fill=AccentColor).frame(width=pt(24), height=pt(16)),
    Line(Point(pt(0), pt(0)), Point(pt(28), pt(0)), stroke),
    Path(
        (
            MoveTo(Point(pt(0), pt(0))),
            QuadraticTo(Point(pt(14), pt(24)), Point(pt(28), pt(0))),
            LineTo(Point(pt(35), pt(0))),
        ),
        stroke=stroke,
    ),
    spacing=pt(12),
)
```

### Images and drawing

Images use 96 DPI for intrinsic physical size by default. `Image(path, dpi=192)`
explicitly changes that conversion; embedded DPI metadata is ignored to keep layout
predictable. Pixel dimensions remain integers. Explicit frames and contain/cover
still determine the rendered image fit.

Size-dependent vector drawing uses a `Canvas` view. Its renderer receives the
resolved local size and returns immutable elements; coordinates translate with the
canvas but do not implicitly rescale. Elements export as native SVG and PowerPoint
shapes.

```python
from deckkit.canvas import CanvasScene, Line, Rect, Stroke
from deckkit.drawables import Bounds
from deckkit.geometry import Point
from deckkit.theme import AccentColor, MutedColor
from deckkit.units import pt
from deckkit.views import Canvas

drawing = Canvas(
    lambda context, size: CanvasScene(
        Rect(
            Bounds(pt(0), pt(0), size.width / 2, size.height),
            fill=AccentColor,
            key="bar",
        ),
        Line(
            Point(pt(0), size.height),
            Point(size.width, pt(0)),
            Stroke(MutedColor, pt(2)),
        ),
    )
).frame(width=pt(320), height=pt(180))
```

Keyed Canvas elements also export named layout anchors. An enclosing `Annotated`
view can target that geometry without turning each element into a View:

```python
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.geometry import RelativePoint
from deckkit.views import Text

annotated = Annotated(
    drawing.key("plot"),
    Label(
        Anchor.descendant("plot", "bar", RelativePoint.top),
        Text("Peak"),
        alignment=RelativePoint.bottom,
    ),
)
```

SVG declares physical dimensions in `pt` and uses numerical points in its `viewBox`.
PPTX converts points into EMUs only during export. Change JSON represents lengths as
objects with a `points` field.


## Semantic content and theme recipes

Semantic content slots accept views, including nested composites:

```python
from deckkit.views import HStack, Text, VStack
from deckkit.views.semantic import (
    BeforeAfter,
    Card,
    Metric,
    Pill,
    Pipeline,
    PipelineStage,
)

pipeline = Pipeline(
    PipelineStage(Text("Parse")),
    PipelineStage(Text("Lower")),
    PipelineStage(Text("Optimize")),
)

status = Pill(Text("READY"))
summary = Card(VStack(Text("Heading"), Text("Supporting content")))

comparison = BeforeAfter(
    before=PipelineStage(HStack(Text("Parse"), Text("Lower"))),
    after=PipelineStage(Text("Parse")),
)
```

All semantic components inherit `SemanticView`. Themes register type-specific
rendering methods with `@semantic_renderer(ComponentType)`; an unregistered component
uses its authored `body(context)`. Recipes remain ordinary view composition, without
an `isinstance` dispatch chain.
`Metric.value`, `Metric.label`, `Pill.content`, `Card.content`, `PipelineStage.label`, and every
`BeforeAfter` content slot requires views; wrap strings in `Text(...)`. A `Pill` can
therefore contain text or richer composed content.
Component formatting lives in each component's nested `Style`; scoped `.style(...)`
updates override inherited recipe styles.

`Pipeline` lays out its stages horizontally and connects each adjacent pair. Additional
`Label` or `Connector` values remain ordinary annotations passed through its
`annotations` argument.

View implementations live in `views/`, one file per view, with semantic components
under `views/semantic/`. Import authoring types from `deckkit.views`, semantic
components from `deckkit.views.semantic`, and theme contracts and implementations
from `deckkit.themes`. The package root is reserved for deck compilation entry points.

### Terminal transcripts

Use `Terminal` for command transcripts and preformatted output. Pass a multiline
string for plain output, or mix `TerminalCommand` and `TerminalOutput` entries to
style prompts and distinguish ordinary, muted, warning, error, and success output.
Entries preserve indentation and blank lines. The panel fits its content by
default. Set `width=` for matching panels and allow enough space for the longest
line, since terminal text retains its original line breaks.

```python
from deckkit.units import pt
from deckkit.views.semantic import Terminal, TerminalCommand, TerminalOutput

transcript = Terminal(
    TerminalCommand("inventory validate"),
    TerminalOutput(
        "loaded 8 records\n1 missing location", role="warning", highlight_lines=(2,)
    ),
    title="Inventory",
    width=pt(380),
).style(chrome="title")
```

Line highlights use one-based indices within each output entry, including blank
lines. Pass `TextLine` and `TextSpan` values to set specific foregrounds,
backgrounds, or font styles. Themes can override `Terminal.style_token`, and
`.style(...)` can customize an individual panel. Use `chrome="dots"` for the
three-dot header or `chrome="none"` to omit the header. An entry's `key=`
preserves its identity when its position changes across slide builds.

## View categories

`View` supplies modifiers and identity without a `body` method. Use
`CompositeView` for application-defined compositions and implement its abstract
`body(context) -> View`. `Slide` and `SemanticView` are composite views; semantic
components implement `body`; semantic theme dispatch occurs during expansion.

`Text`, `Image` and `Rectangle` inherit `PrimitiveView`. `LayoutView` is the abstract
category for views that arrange children with a layout policy; stacks and custom
layout views inherit that contract. Neither category has a body.
New primitive subclasses require explicit compiler/backend support. Unsupported
view types produce a diagnostic instead of implicitly invoking a body method.


## Typography and example themes

Core `Theme` has no editorial flag or built-in structural recipe. The example
`examples.themes.EditorialTheme` subclasses it and registers semantic renderers.

`ClarityTheme()` is a complete theme with an Aptos-based title/body/caption/metric
scale. Its foundational values feed a graph of computed design tokens. Changing the
base font or accent therefore updates every derived token unless that particular
token is explicitly overridden:

```python
from deckkit.fonts import Font
from deckkit.themes import AccentColor, ClarityTheme, TitleTextStyle

theme = ClarityTheme(font=Font("Inter"), accent="#C026D3")
```

`.font(TitleTextStyle)` selects a strongly typed typography token; descendant
overrides still win. Missing tokens produce an actionable error.

Set `line_height` on `Typography` to use a fixed line pitch in points.
For example, `Typography(Font("Aptos Mono"), pt(11), line_height=pt(15))`
advances 15 points per line and uses that same height for line highlights.
When spans on the same line request different heights, the largest wins.
Omitting `line_height` uses the font metrics and `line_spacing` multiplier.

Text can also contain styled spans and logical lines. The compiler resolves theme
roles, measures runs, and wraps them within the proposed width; author code never
supplies text geometry. Span backgrounds cover the measured run, while a line
background covers every visual line produced by wrapping:

```python
from deckkit.themes import AccentColor, Color, SurfaceColor
from deckkit.views import Text, TextLine, TextSpan

source = Text(
    TextLine(
        TextSpan("def", foreground_style=AccentColor),
        TextSpan(" greet", background_style=Color("#FFF2A8")),
        TextSpan("(name):"),
        background_style=SurfaceColor,
    ),
    TextLine(TextSpan('    return f"Hello, {name}"')),
    flow="verbatim",
)
```

Use `flow="wrapped"` for ordinary wrapping across span boundaries and
`flow="verbatim"` to preserve spaces and logical lines without wrapping.

Use `Code` when spans represent language tokens rather than literal presentation.
Token scopes are open, hierarchical strings, so each language can use its own
vocabulary without extending a shared enum. Wrap it in the semantic `CodeBlock`
when it should appear on a padded surface:

```python
from deckkit.views import Code, CodeLine, CodeSpan
from deckkit.views.semantic import CodeBlock

source = CodeBlock(
    Code(
        CodeLine(
            CodeSpan("def", token="keyword.declaration"),
            CodeSpan(" greet", token="name.function"),
            CodeSpan("(name):", token="punctuation"),
        ),
        CodeLine('    return f"Hello, {name}"'),
        language="python",
    )
)
```

Themes map scopes to presentation roles with `CodeTokenStyle`. Styles cascade
from broad to specific—for example `keyword`, `keyword.declaration`,
`python.keyword`, then `python.keyword.declaration`. Manual span overrides take
precedence. `Code` preserves whitespace and lowers to the same rich-text model as
`Text`, which also provides a target representation for future automatic lexers.

Install the `highlight` extra to generate the same semantic model with Pygments:

```bash
pip install "deckkit[highlight]"
```

```python
source = CodeBlock(
    Code.highlight(
        'def greet(name):\n    return f"Hello, {name}"',
        language="python",
    )
)
```

Automatic highlighting only performs lexing. Pygments token types such as
`Token.Name.Function` become Deckkit scopes such as `name.function`; the active
Deckkit theme still controls their appearance. A custom `CodeHighlighter` can
produce `CodeLine` values for languages or parsers outside Pygments.


## Font resolution

Typography selects a family, a weight, and an optional italic or oblique face.
`Font("Poppins", weight=600)` requests the static SemiBold face. Weights range from
1 to 1000, with `"regular"` and `"bold"` as aliases for 400 and 700. The default
`SystemFontResolver` searches standard macOS, Windows, and Linux font directories
and matches the weight recorded in the font's OpenType metadata. Missing faces raise
`FontNotFoundError`. Weight selection uses existing faces, with variable-axis
instancing outside the current scope.

Pin font files with `FileFontResolver` to make measurement independent of the fonts
installed on the build machine.

```python
from deckkit import Compiler
from deckkit.fonts import FileFontResolver, Font, FontFile
from deckkit.themes import ClarityTheme

body = Font("Aptos")
resolver = FileFontResolver({body: FontFile("/fonts/Aptos.ttf", index=0)})
compiler = Compiler(ClarityTheme(), font_resolver=resolver)
```

A string file path is also accepted as a mapping value. `FontFile` adds an explicit
face index for collections. Mapping keys can be aliases. By default, SVG uses the
loaded face's typographic family and numeric weight, while PowerPoint uses its
style-linked family and bold or italic flags. This lets the same static face appear
as Poppins at weight 600 in SVG and as Poppins SemiBold in PowerPoint when the
font supplies that style-linked name.

Use `StandInFontResolver({Font("Consolas"): "/fonts/DejaVuSansMono.ttf"})` when
the build machine needs a substitute but PowerPoint should still request Consolas.
DeckKit measures and previews with DejaVu Sans Mono, so line breaks and slide geometry
still depend on its metrics. Unmapped requests go to the system resolver by default.
For an explicit PowerPoint name or style, pass a `PptxTypeface` in
`FontFile(..., pptx_typeface=...)`.


### Self-contained SVG previews

To preview a compiled slide without installing its fonts in the browser, render
the selected state with `embed_fonts=True`.

```python
from deckkit.backends import svg

markup = svg.render(compiled.slides[0].initial.drawable, embed_fonts=True)
```

DeckKit includes one WOFF payload per measured face in the SVG, including faces
selected from font collections and stand-ins used for measurement. This keeps
text editable and increases the size of each SVG. Use font files you have permission
to distribute in web content. Fonts whose embedding flags prohibit full outlines
or allow only Preview & Print embedding raise `FontEmbeddingError`.


### Embedding fonts in PowerPoint

Pass `embedded_fonts` to `deck.write_pptx()` or `pptx.render()` to package the
faces a recipient needs. Each `EmbeddedFont` uses the typeface name written to
PowerPoint and can supply any of its regular, bold, italic, and bold-italic slots.
For a named weight such as Poppins SemiBold, use the face's style-linked name as
the typeface and supply the file in its regular slot.

```python
from deckkit.fonts import EmbeddedFont, FileFontResolver, Font

regular = "/fonts/Poppins-Regular.ttf"
semibold = "/fonts/Poppins-SemiBold.ttf"
resolver = FileFontResolver({Font("Poppins"): regular, Font("Poppins", 600): semibold})

deck.write_pptx(
    "portable.pptx",
    font_resolver=resolver,
    embedded_fonts=[
        EmbeddedFont("Poppins", regular=regular),
        EmbeddedFont("Poppins SemiBold", regular=semibold),
    ],
)
```

The resolver controls layout and the embedding list controls which files travel with
the deck. When measuring with a stand-in, supply the intended PowerPoint face in
the embedding list. DeckKit packages whole static OpenType faces, including a
selected face from a collection, and checks their names and OpenType embedding
permissions. Fonts with Preview & Print permissions can restrict editing in
PowerPoint.


## Design tokens, themes, and Clarity

Themes establish the root values of an open-ended, typed design-token graph. A token
is self-describing: it has an identity, a value type, and optionally a computed default
that resolves other tokens. Token identity is object-based, so applications and
extension packages can add tokens without modifying `Theme` or a shared enum:

```python
from deckkit.themes import AccentColor, Color, DesignToken, PrimaryColor

CalloutBorder = DesignToken(
    "acme.callout-border",
    lambda values: values[AccentColor],
)
```

`Environment` is the active token-resolution scope during view expansion. A view can
override tokens for its subtree, and every downstream computed token is recomputed
against that scope:

```python
muted = content.with_tokens(
    {
        AccentColor: AccentColor.set(Color("#77808A")),
        PrimaryColor: PrimaryColor.set(Color("#4B5563")),
    }
)
```

Assignments may contain explicit values, aliases, or transformations of the inherited
value:

```python
from dataclasses import replace

from deckkit.units import pt
from deckkit.views.semantic import Card

compact = card.style(padding=pt(12))
```

Foundational tokens include the base fonts, base font size, type scale, spacing unit,
radius scale, and semantic colors. Typography and built-in component styles are
computed from those foundations. `Card`, `Pill`, `Metric`, `Pipeline`,
`PipelineStage`, `BeforeAfter`, `SlideMargins`, and `TitleAndContent` retain their
canonical compositions while reading their visual parameters from component-style
tokens. Themes can override one component style without enumerating every component.

Colors use normalized RGB channels rather than storing presentation-format strings.
Hex conversion remains convenient, and colors can participate in computed defaults:

```python
dark = Color.from_hex("#183153")
light = Color("#FFFFFF")
surface = dark.mix(light, 0.9)
assert surface.to_hex().startswith("#")
```

`Card`, `Pill`, and `PipelineStage` accept an optional `Stroke` in their style
tokens. Set it in a theme or for a single component. The stroke follows the
surface's shape and keeps the component's measured size.

```python
from deckkit.canvas import Stroke
from deckkit.themes import AccentColor

outlined = Card(Text("Review")).style(stroke=Stroke(AccentColor, width=pt(2)))
```

The bundled `ClarityTheme` supplies the blue/teal palette and Aptos-based defaults.
Its semantic renderer registry remains the structural escape hatch: decorated methods
can replace a component's canonical composition when token and component-style
changes are insufficient. The editorial example demonstrates such an override.

Themes provide strongly typed overrides directly through their constructor or
`token_overrides()`. There is no parallel string-role API; foundational changes keep
computed defaults live, while any individual semantic or component token can still
be replaced explicitly.


## Decks

`Deck` is an immutable sequence of `Slide` instances, constructed from an iterable.
It supports iteration, indexing and slicing (which returns another deck).
Common semantic slide structures live in `deckkit.views.slides`. For example,
`TitleAndContentSlide` asks subclasses for a `title` view and state-dependent
`content(context)`. It composes separate `SlideMargins` and `TitleAndContent`
semantic views so themes can override margins and title layout independently.

```python
from deckkit import Deck

deck = Deck(
    [MetricsSlide(), ComparisonSlide()],
    theme=compiler.environment.theme,
)
compiled = compiler.compile_deck(deck)
pptx.render(compiled, "presentation.pptx")
```

`CompiledDeck.slides` contains one `CompiledSlide` per authored slide. Each compiled slide
retains its initial scene, step endpoint scenes, and backend-neutral animation program.
`compile_deck(deck, state=...)` overlays slide timeline state on a shared snapshot.
Keys remain scoped per slide. Empty decks compile to an empty result. PPTX export
requires at least one slide.

There is only one deck compilation and PPTX export path. To materialize builds as ordinary
static slides for a backend without animation support, call `compiled.expanding_steps()`
before export. SVG renders a selected endpoint such as `slide.initial.drawable` directly.

The example runner exports a five-slide deck to `output/prototype.pptx`. It does
not remove older files from an existing output directory.

### Slide numbers

Place `SlideNumber()` anywhere you can place text, including in a theme footer.
It inherits text styling and accepts the same view modifiers, such as `.font()`
and `.foreground_style()`.

```python
from deckkit.geometry import RelativePoint
from deckkit.theme import MutedColor
from deckkit.units import pt
from deckkit.views import SlideNumber

footer = (
    SlideNumber()
    .foreground_style(MutedColor)
    .position(x=pt(936), y=pt(516), anchor=RelativePoint.bottom_right)
)
```

SVG and layout use the one-based logical slide number exposed as
`context.slide_number`. All build states of a slide share that number. When
compiling a view or slide on its own, the number defaults to 1 and can be set
with the `slide_number=` keyword.

PPTX exports the number as a native slide-number field. PowerPoint uses the
slide's position in the presentation, so the field follows edits to slide order.
If you export with `expanding_steps()`, each build endpoint is a separate
PowerPoint slide and receives its own number.


## Compiled results

`Compiler.compile_view(view, state=None)` returns `CompiledView`, pairing
`expanded_tree` (logical reconciliation) with `layout` (geometry and export) from
one evaluation under the compiler's environment and canvas. It works for both
slides and ordinary views. It represents one selected state, not an animation or
backend document, and does not store the source state/environment.

`Compiler.compile_slide(slide, state=None)` returns `CompiledSlide`, containing an initial
`CompiledView`, one additional state per `TimelineStep`, and the resolved animation program.
`Compiler.compile_deck(deck, state=None)` returns an ordered `CompiledDeck` of those logical
slides. Static slides use the same representation with no steps. These names replace the
earlier separate sequence/static compilation paths.


The view-expansion stage is named explicitly: `view_expansion.expand_view()`
returns an `ExpandedView` hierarchy. This is the pre-layout representation, with
composite bodies evaluated, style/font requests resolved, stable identities and
layout policies attached. `CompiledView.expanded_tree` retains it for logical
reconciliation; `CompiledView.drawable` holds concrete geometry for export. The
former `resolve.py`, `resolve()`, `Node` and `resolved_tree` names are replaced.
Font resolution remains a separate, specifically named service.


The final rendering representation is a hierarchy of `Drawable` objects with no
outer wrapper. `CompiledView.drawable` is a canvas-sized root group at `(0, 0)`;
its first child retains the compiled content's own bounds and identity. Exporters
use the root bounds as canvas dimensions and traverse its children for drawing.
`CompiledSlide.states` provides those roots at each step boundary. The synthetic root's
reserved `canvas` identity is distinct from source-view identities and preserves
canvas geometry for comparisons without stretching the content to fill it.


Drawable implementations live one per module under `deckkit.drawables`:
`DrawableGroup`, `DrawableText`, `DrawableRectangle` and `DrawableImage`.
Their shared `Drawable` base carries identity, allocated bounds and typed
`DrawableMetadata` (animation, transition and animation boundary). Only groups
store children; leaves expose an empty child sequence for traversal.

Primitives expose explicit fields instead of `kind`/`props`. Their `content_bounds`
record the actual painting rectangle separately from padded/framed allocation.
Text includes measured lines and resolved font information; images include bytes,
MIME type, intrinsic pixel dimensions and fit. Exporters consume these types directly.
The expanded hierarchy and layout plans still use internal property mappings;
conversion to typed drawing primitives happens at placement.
