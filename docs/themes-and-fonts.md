# Themes and fonts

A deck's theme supplies the colors, typography, spacing, and component styles
used by its views. Each `Deck` creates a fresh `ClarityTheme` by default.
Pass `Deck(slides, theme=theme)` to use your own theme.
Then choose how fonts are resolved on the build machine and made available
to readers.

## Customize Clarity

Clarity pairs Source Sans 3 and Source Code Pro with dark green ink, teal
accents, and cool neutral surfaces. Slide titles and metric values anchor the
type scale, with chart labels and quiet gridlines styled separately. Changing
the base font or accent updates the values derived from those choices. Pass
`code_font=` to set a separate face for code and terminal text.

```python
from deckkit.fonts import Font
from deckkit.themes import ClarityTheme

theme = ClarityTheme(font=Font("Inter"), accent="#C026D3")
```

Clarity previously defaulted to Aptos and Aptos Mono. To preserve those font
metrics when rebuilding an existing deck, make both faces available and use
`ClarityTheme(font=Font("Aptos"), code_font=Font("Aptos Mono"))`.

Theme values are typed design tokens. Pass a mapping to the theme for
deck-wide changes. Use `.with_token(...)` or `.with_tokens(...)` to change
values for just one subtree. Here both metrics use the same type scale.
The second gets a different accent.

```python
from deckkit.themes import AccentColor, BaseFontSize, ClarityTheme, Color
from deckkit.units import pt
from deckkit.views import HStack
from deckkit.views.semantic import Metric

theme = ClarityTheme({BaseFontSize: pt(24), AccentColor: Color("#087F8C")})
results = HStack(
    Metric("210 ms", "Compile time"),
    Metric("72 ms", "Saved").with_token(AccentColor, Color("#97520B")),
)
```

Pass `theme=theme` to your deck to use these settings. A direct value
such as `pt(24)` is shorthand for `BaseFontSize.set(pt(24))`. Computed
assignments stay live in the active scope. Use `.alias(other_token)`
to follow another token, `.derive(fn)` to adjust an inherited value, or
`.transform(fn)` to compute a value from several tokens. The same rules
apply to custom `DesignToken` values.

## Choose which style wins

Each property follows the most specific choice. The theme supplies the
starting values. A container can style its subtree, then a component
supplies defaults for each slot. The component's `.style(...)` adjusts
those defaults. A modifier on the supplied content takes precedence,
and an inline `TextSpan` can override the text around it.

```python
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import Text
from deckkit.views.semantic import Metric

score = Text("42%").font(size=pt(72))
metric = Metric(score, "Conversion rate").style(value_color=Color("#087F8C"))
```

The value is 72 pt and teal. If you pass
`score.foreground_style(Color("#97520B"))` instead, it becomes brown and
keeps its size. This applies to slide titles, pills, cards, and pipeline
stages too. A plain string inherits all the defaults for its slot.

When writing a component or a theme recipe, use `.defaults(...)` on
content someone else supplies. The following helper gives unstyled text
the caption font and muted color. A caller can still choose a size.

```python
from deckkit.themes import CaptionTextStyle, MutedColor
from deckkit.units import pt
from deckkit.views import Text, View


def caption(content: View) -> View:
    return content.defaults(font=CaptionTextStyle, foreground=MutedColor)


source = caption(Text("Internal benchmark").font(size=pt(16)))
```

Use `.with_defaults({AccentColor: Color("#087F8C")})` for arbitrary
tokens. Each call supplies an outer scope, so existing defaults closer
to the content win. Ordinary overrides on the same view apply in call
order. Both operations return a copy and leave the original view intact.

## Customize a component

Use `.style(...)` to change the nested style of a single semantic component.
For example, a `Card` can take a different padding or an outline `Stroke`.
Use a component's `style_token` for the same adjustment across a theme or
subtree. A card's optional `surface` factory receives a `Card.SurfaceStyle`
with the background color, corner radius, stroke, and shadow. The factory
returns a view that draws behind the padded content using its measured size.
The factory decides how to draw the outline and shadow. The
[banded surface example](../examples/card_surfaces.py) draws edge bands
inside a rounded outline, and the [list recipe](authoring.md#present-a-list-of-items)
shows how to apply card styling to every row.

If you need to change the component's structure, register a method
with `@semantic_renderer(ComponentType)` on a theme subclass and compose the
views supplied in the component's slots. The
[editorial theme](../examples/themes.py) shows how to replace a recipe.
The [showcase](../examples/showcase.py) demonstrates token scope by rendering
the same metric and chart twice. Both copies start with Clarity. The right
copy uses `.with_tokens(EditorialTheme().token_overrides())`, so its views
resolve typography, color, and spacing in the Editorial scope.

## Style text and code

Use `.font(...)` to change selected fields of the inherited typography.
You can also start with a role such as `TitleTextStyle` or a complete
`Typography` value. Later calls change only the fields you supply.

```python
from deckkit.themes import TitleTextStyle
from deckkit.units import pt
from deckkit.views import Text

emphasis = Text("Important").font(weight="bold")
heading = Text("Findings").font(TitleTextStyle, size=pt(36))
note = Text("Updated daily").font(italic=True).font(size=pt(16))
```

Use `face=CodeFont` to select the theme’s complete code face, including
its weight and italic setting. Use `family="Source Code Pro"` to keep the
current weight and italic setting. In one call, explicit weight and italic
override the face. Chained calls apply in order, so
`.font(weight="bold").font(face=CodeFont)` uses the weight of `CodeFont`.
Use `.font(face=CodeFont, weight="bold")` for a bold code face.

These modifiers target the view's `default_font_role`. For ordinary views
and containers the default is `TextStyle`. `Code`, `CodeBlock`, `Terminal`
and `Diff` target `CodeTextStyle`, so `Code("return x").font(size=pt(16))`
keeps the theme's code face and changes the listing size. A component
style with its own explicit typography can override the inherited role.
To adjust a specific role throughout a subtree, pass `for_role`. The changes apply
until a descendant replaces that role. This lets a listing
keep its theme font while changing its size. It also leaves ordinary
text alone.

```python
from deckkit.themes import BodyTextStyle, CodeTextStyle
from deckkit.units import pt
from deckkit.views import Code, Text, VStack

example = VStack(Text("Example"), Code("x = 1")).font(
    for_role=CodeTextStyle, size=pt(16)
)
bold_listing = example.font(BodyTextStyle, for_role=CodeTextStyle, weight="bold")
```

The first argument to `font` supplies the starting style. Here,
`bold_listing` uses bold body typography for listings. The starting role is a live
alias. Pass `TextStyle` as the starting role to borrow the enclosing
prose style. This also selects its face, so use `face=CodeFont` in the
same modifier if you want to keep the listing monospaced. Avoid pointing
two live aliases at each other, which creates a dependency cycle.

Place `.font(size=...)` directly on a listing, before `.padding()` or
`.frame()`. Those wrappers are ordinary containers. If you apply the font
to the wrapper, pass `for_role=CodeTextStyle`. When supplying component
defaults, `.defaults(font=...)` sets `TextStyle`. Use
`.with_defaults({CodeTextStyle: typography})` for a code slot.

Other available fields are `size`, `line_spacing`, `line_height`, and
`fallback_fonts`. When you change the size, DeckKit
recomputes line spacing from the font metrics and the line-spacing multiplier.
An explicit line height stays fixed, even when inherited. For example,
`Text("Output").font(size=pt(11), line_height=pt(15))` fixes the line pitch
at 15 points. The largest requested line height applies when
spans on the same line use different heights. DeckKit places half the space
added by the line height above the font's natural line box and half below
it. On a line with mixed fonts, the spans share one baseline.

For code, a theme maps token scopes to `SpanStyle` values. Rules cascade
from broad to specific, such as `keyword`, `keyword.declaration`, and
`python.keyword.declaration`. An explicit style on a `CodeSpan` takes
precedence. `Code.from_source()` uses Pygments to produce these scopes, and the
active DeckKit theme supplies their visual styles.
See [Present source code and terminal output](presenting-code.md#format-a-code-listing)
for listing examples and themed line marks.

## Resolve fonts on the build machine

DeckKit measures text using a specific font face before export. The default
resolver uses bundled files for the regular, bold, italic, and bold italic
faces of Source Sans 3 and Source Code Pro. It looks up other family, weight,
and style requests in standard font directories. An unresolved request raises
`FontNotFoundError`. To pin custom faces for reproducible builds, map them
directly to files using `FileFontResolver`. Replace the example path with the
location of your own font file.

```python
from deckkit.fonts import FileFontResolver, Font, FontFile
from deckkit.themes import ClarityTheme

body = Font("Aptos")
theme = ClarityTheme(font=body)
resolver = FileFontResolver({body: FontFile("/fonts/Aptos.ttf")})
```

Pass the resolver as `font_resolver=` to `deck.compile()`, `deck.write_pptx()`,
`deck.write_svg()`, or `deck.write_svgs()`. A path is accepted in place of a
`FontFile`. To select a face from a font collection, set the `FontFile` index.
Map each weight and style your deck uses when pinning fonts.

Set `Typography.fallback_fonts` when the primary face lacks characters your
deck needs. For example, this label uses Poppins for its letters and can use
Arial for the arrow.

```python
from deckkit.fonts import Font
from deckkit.themes import Typography
from deckkit.units import pt
from deckkit.views import Text

body = Typography(Font("Poppins"), pt(16), fallback_fonts=(Font("Arial"),))
label = Text("Input → Output").font(body)
```

DeckKit tries the listed faces in order for each unsupported cluster, so a
base character and its combining marks can move to the same fallback face.
The selected face supplies the width used for wrapping and the metrics used
for alignment. Make each listed face available to the build machine or map
it in your `FileFontResolver`. If none of the faces can shape a cluster, the
default measurer warns and keeps the primary face for that text.

Use `StandInFontResolver` when the build machine must measure with one face
but PowerPoint should request another. For example, mapping `Font("Consolas")`
to a DejaVu Sans Mono file preserves the Consolas request in PowerPoint while
using DejaVu for measurement and SVG. Line breaks and geometry follow the
face used during measurement. Use `FontFile(..., pptx_typeface=...)` with a
`PptxTypeface` when you need to set the PowerPoint name or style explicitly.

## Make fonts available to readers

SVG uses the resolved face's typographic family and weight and leaves font
embedding off by default. To include the measured faces in the file, pass
`embed_fonts=True` to `deck.write_svg()` or
`deck.write_svgs()`. The same option works with `svg.render()` when you
need a string. DeckKit adds a WOFF payload per face, including selected
faces from collections and stand-ins. The text remains selectable.
The embedded CSS name follows the font data so different slides on
the same web page can refer to different faces. Viewers that ignore
webfonts can still use a locally installed copy. When a font declares
fixed pitch, DeckKit also includes the CSS `monospace` fallback. Its
character width can differ from the face used during layout.

PowerPoint uses a style-linked typeface name with bold and italic flags.
DeckKit embeds the bundled faces used in any slide state, including faces
introduced during a build. Pass `embed_fonts=True` to also embed the resolved
custom and fallback faces used in the deck. This works with system fonts or
with a resolver you supply. Each embedded face includes its full character
set so readers can edit the text when the font permits it.

To try this with a bundled face, [install DeckKit with PowerPoint support](../README.md#install-deckkit)
and run the following example. To embed a local family instead, change
`Font("Source Sans 3")` to a family installed on your build machine.

```python
from deckkit import Deck
from deckkit.fonts import Font
from deckkit.themes import ClarityTheme
from deckkit.views import Slide

theme = ClarityTheme(font=Font("Source Sans 3"))
deck = Deck([Slide("Benchmark complete")], theme=theme)
deck.write_pptx("report.pptx", embed_fonts=True)
```

Supply `embedded_fonts` when a PowerPoint typeface needs a different file
from the one used for measurement. For example, if a resolver measures
Consolas text with a stand-in, supply the actual Consolas files for export.
An explicit entry takes precedence for the entire typeface. Give each
`EmbeddedFont` the name used in PowerPoint and supply its regular, bold,
italic, or bold-italic files as needed. When PowerPoint treats a weight such
as Poppins SemiBold as a separate family, use that entry's regular slot.

This helper takes two local file paths. For example, call
`write_listing("/fonts/DejaVuSansMono.ttf", "/fonts/consola.ttf")` with
your own paths. The stand-in controls layout, so check the result in
PowerPoint for differences in character widths.

```python
from deckkit import Deck
from deckkit.fonts import EmbeddedFont, Font, StandInFontResolver
from deckkit.themes import Typography
from deckkit.units import pt
from deckkit.views import Slide, Text


def write_listing(measure_path, consolas_path):
    face = Font("Consolas")
    resolver = StandInFontResolver({face: measure_path})
    listing = Text("workers = 4").font(Typography(face, pt(18)))
    deck = Deck([Slide(listing)])
    deck.write_pptx(
        "listing.pptx",
        font_resolver=resolver,
        embedded_fonts=[EmbeddedFont("Consolas", regular=consolas_path)],
    )
```

Use files whose license allows the intended distribution. DeckKit raises
`FontEmbeddingError` if a selected face cannot be packaged. For example,
PowerPoint embedding requires a static face and can only carry one face per
typeface and style. Preview & Print permissions can limit editing in
PowerPoint. SVG embedding requires permission to include the full outlines
and rejects Preview & Print-only faces.
