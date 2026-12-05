# Authoring slides

A `Deck` holds an ordered sequence of slides, a theme, and a canvas size. A
slide describes its content as a tree of views. DeckKit measures and places
that tree before exporting it. The [first-slide example](../README.md#make-a-slide)
shows the entire workflow.

## Compose views

Use `TitleAndContentSlide.of("Results", chart)` to place a view in a slide with
a themed title and margins. The title can be a string or a view, so you can
use a styled `Text` or a richer composition in the same slot.

If you already have a complete layout, use `Slide.from_view(layout)` from
`deckkit.views`. To inset the layout by the theme's slide margins, wrap it
with `Slide.from_view(SlideMargins(layout))` using `SlideMargins` from
`deckkit.views.slides`.

Subclass `TitleAndContentSlide` when you need to compute the content from
slide state or theme values. Supply a `title` property and a
`content(context)` method that each return a view. For a custom slide that
needs context, implement `Slide.body(context)`. Implement
`CompositeView.body(context)` to package a reusable part of a slide.

Stacks and primitives live in `deckkit.views`. Components such as `Card`,
`Pill`, `Metric`, `BeforeAfter`, and `Pipeline` live in
`deckkit.views.semantic`. They accept views in their content slots, so you can
use a stack as a card's content or a styled `Text` as a metric's value.

```python
from deckkit.units import pt
from deckkit.views import HStack, Spacer, Text
from deckkit.views.semantic import Pill

status = HStack(
    Text("Release build"),
    Spacer(min_length=pt(12)),
    Pill(Text("Ready")),
    alignment="center",
)
```

Use `SlideNumber()` wherever you would place text, including in a shared
footer. It measures using the one-based logical slide number and exports as
a live number field in PowerPoint. All build states of a logical slide share
that number. If you [expand builds into static slides](builds-and-export.md#export-powerpoint),
each resulting PowerPoint slide receives its own number.

Insert `SectionSlide("Performance", subtitle="What we measured")` from
`deckkit.views.slides` to start a section. The title and subtitle each accept
a string or a view. The default theme displays the section number above the
title. Set `.style(show_number=False)` to hide that label while still
starting the section. Use `SectionNumber()`
from `deckkit.views` to show the active section on subsequent slides. It
displays nothing before the first opener. See [Number and reference content](variables.md)
for figures, build-by-build counters, and citations.

## Size and arrange content

Use `HStack` for rows, `VStack` for columns, and `ZStack` for layered views.
Set stack spacing and other physical dimensions with `pt(...)`, `inch(...)`,
or `cm(...)`. For example, `pt(72)` and `inch(1)` describe the same length.
The default deck is 960 × 540 points. Pass `width` and `height` to `Deck` for
a different canvas.

Stacks align children across their main axis. `HStack` accepts `"top"`,
`"center"`, and `"bottom"`. `VStack` accepts `"leading"`, `"center"`, and
`"trailing"`. Use `Spacer()` to take up spare room along the stack axis,
`Spacer(pt(12))` for a fixed gap, or `Divider()` for a rule perpendicular to
the stack axis. The stack applies its normal spacing around spacers and
dividers.

Use `HStack(alignment="first_baseline")` to align the first lines of
mixed-size text, or `"last_baseline"` to align the last lines of multiline
labels. A view without text aligns by its bottom edge. For a swatch or icon
beside a label, use `"cap_center"` to align the shape's center with the
middle of the capitals on the first text line. When cap height is unavailable,
DeckKit uses the center of that line's measured box. Guides follow the
positions of text through nested stacks, padding, and frames.
PowerPoint still determines where text sits inside each editable textbox.

To change a particular child's guide, use `.alignment_guide()` with a
function that returns an offset from the top of its measured box. For
example, `icon.alignment_guide("first_baseline", lambda box: box.height / 2)`
places the icon's center on the baseline. You can also create a
`VerticalAlignment` with a fallback function and pass it both to
`HStack` and to `.alignment_guide()`. A custom guide averages the positions
reported by nested children unless you supply a different combining function.

Layout modifiers wrap views in call order. In the following badge, the
background follows the size of the text including its padding. Moving the
padding call after the background call puts that space outside the badge.

```python
from deckkit.themes import SurfaceColor
from deckkit.units import pt
from deckkit.views import Rectangle, Text

badge = (
    Text("Ready")
    .padding(pt(6))
    .background(Rectangle(fill=SurfaceColor, corner_radius=pt(4)))
)
```

Use `frame(width=..., height=...)` for a fixed allocation. To negotiate size
with the parent, use minimum, ideal, and maximum dimensions. For example,
`frame(min_width=pt(120), max_width=unbounded)` takes the offered width when
it is large enough and uses the child's ideal size when the parent leaves
the width unspecified. Import `unbounded` from `deckkit.views`. Frames can
align an oversized child, and their contents can extend past their edges.

Use `background()` and `overlay()` for decoration by reference to a single
view's measured size. Use `ZStack` when the layers should contribute to the
size of the composition. For different padding on each edge, pass an
`EdgeInsets` value to `padding()`. Omitted edges default to zero.

`offset(x=..., y=...)` shifts the drawing while
preserving its layout space. `position(x=..., y=...)` places the view's center
at coordinates measured from the top left of its container. Pass an
`anchor` such as `RelativePoint.top_left` to place another point on the view.
Apply `.key()` before positioning a view when annotations should follow its
moved bounds.

An `Image` uses 96 DPI for its intrinsic size unless you provide a `dpi`
value. A frame and the image's contain or cover fit determine how it is
drawn. For vector graphics inside a layout, use `Rectangle`, `Ellipse`,
`Line`, or `Path` from `deckkit.views`. For size-dependent drawing, see
[Charts and diagrams](charts-and-diagrams.md).

Pass a `LinearGradient` as the fill for text or a rectangle when you need
more than one color. Use `.opacity(0.5)` to make a view translucent without
changing its layout. Nested opacity values multiply and apply to individual
paint operations, so overlapping shapes remain visible through one another.

## Align views in a grid

Use `Grid` when views in different rows need to share column widths. Each
`GridRow` places its views in successive columns, and each row is as tall
as its tallest cell after text wraps. The example gives two panels flexible
columns, with a divider above a note that spans both.

```python
from deckkit.units import pt
from deckkit.views import ColumnWidth, Divider, Grid, GridCell, GridRow, Text

overview = Grid(
    GridRow(Text("Pilot"), Text("Full rollout")),
    GridRow(Text("One support team"), Text("All support teams")),
    Divider(),
    GridRow(
        GridCell(Text("Both plans use the same training material."), column_span=2)
    ),
    columns=(ColumnWidth(weight=1), ColumnWidth(weight=1)),
    horizontal_spacing=pt(24),
    vertical_spacing=pt(8),
).frame(width=pt(460))
```

Pass a length to fix a column's width, or use `ColumnWidth` for width limits
and a share of any extra space. Other columns size to their content. Use
`None` inside a row to leave a column empty before the next cell. A view
placed directly in the grid, like the divider, spans the whole grid.

The grid aligns content to the top left of each cell by default. Use a
`RelativePoint` on the grid, a row, or a cell to change that alignment.
Set `contributes_width=False` on a `GridCell` when the view should take the
width assigned to it without influencing the width of the columns.

## Present a list of items

Use `ItemList` to present related points or a sequence. It accepts strings
and views, keeps them in the order you supply them, and uses bullets by
default. Pass `ordered=True` when the sequence matters and you want numbered
markers. Both marker styles inherit the text color. Clarity leaves 10 pt
after the marker column and 12 pt between rows.

```python
from deckkit.views.semantic import ItemList

requirements = ItemList(
    "Support Python 3.9 and later.",
    "Keep PowerPoint export optional.",
)
```

Rows take the width offered by the parent and grow with their content. Use
`.frame(width=...)` to wrap longer labels to a specific width. With no width
proposal, rows use their natural widths. DeckKit sizes the shared marker
column to the widest marker and aligns markers with the first line of text,
so wrapped lines start at the same inset as the first line.

A custom `marker` factory receives the one-based ordinal for numbered lists
or `None` for bullet lists. A `row` factory receives the assembled marker and
content. This example wraps the assembly in a `Card` with a stripe along its
leading edge.
The [banded surface example](../examples/card_surfaces.py) supports bands on
any `Edge` and draws overlapping bands in the order supplied.

```python
from __future__ import annotations

from deckkit.canvas import Stroke
from deckkit.themes import AccentColor, CaptionTextStyle, MutedColor, OnAccentColor
from deckkit.units import pt
from deckkit.views import Edge, EdgeInsets, EdgeSet, Ellipse, Text, View
from deckkit.views.semantic import Card, ItemList, ListItem

from examples.card_surfaces import BandedSurface, EdgeBand


def list_marker(ordinal: int | None) -> View:
    if ordinal is None:
        return Ellipse(fill=AccentColor).frame(width=pt(5), height=pt(5))
    return (
        Text(str(ordinal), flow="verbatim")
        .font(CaptionTextStyle)
        .foreground_style(OnAccentColor)
        .padding(pt(4), edges=EdgeSet.horizontal)
        .frame(min_width=pt(28), min_height=pt(28))
        .background(Ellipse(fill=AccentColor))
    )


def striped_surface(style: Card.SurfaceStyle) -> View:
    return BandedSurface(
        fill=style.background,
        corner_radius=style.corner_radius,
        stroke=style.stroke,
        shadow_style=style.shadow,
        bands=(EdgeBand(Edge.leading, color=AccentColor, width=pt(4)),),
    )


def striped_row(content: View) -> View:
    return Card(content).style(
        surface=striped_surface,
        corner_radius=pt(6),
        padding=EdgeInsets(top=pt(12), leading=pt(16), bottom=pt(12), trailing=pt(12)),
        stroke=Stroke(MutedColor, pt(0.75), opacity=0.35),
    )


procedure = ItemList(
    "Read through your old agent chats",
    "Find the places where you corrected the agent",
    ListItem(Text("Turn recurring corrections into rules or skills")).key("rules"),
    ordered=True,
).style(marker=list_marker, row=striped_row, spacing=pt(8), marker_gap=pt(12))
```

The surface receives the measured size of the row, including its padding.
The 16 pt leading inset leaves 12 pt of space between the 4 pt band and the
content, and the stripe grows as the label wraps.

Set `ItemList.style_token` in a theme to share the factories and spacing
across a deck. A list's `.style(...)` can override individual fields.
Use consistent leading padding across rows to keep their content aligned.
Wrap content in `ListItem` and give it a distinct `.key(...)` when you want
the whole row to keep its identity as it moves across builds.
For a different arrangement, register a
[semantic renderer](themes-and-fonts.md#customize-clarity) for `ItemList`.

## Present exact values in a table

Use `Table` when readers need to compare or look up values. A `TableColumn`
gives a header and selects a value from each row. Numeric columns align to
the trailing edge, including when a formatter adds a unit or percent sign.
Headers follow their column's alignment by default.

```python
from dataclasses import dataclass

from deckkit.themes import SurfaceColor
from deckkit.units import pt
from deckkit.views.semantic import ColumnWidth, RowStyle, Table, TableColumn


@dataclass(frozen=True)
class Timing:
    name: str
    before_ms: int
    after_ms: int


timings = [
    Timing("Parse", 40, 38),
    Timing("Optimize", 160, 112),
    Timing("Emit", 60, 54),
]
comparison = (
    Table(
        timings,
        row_key=lambda row: row.name,
        columns=(
            TableColumn(
                "Compiler pass", lambda row: row.name, width=ColumnWidth(weight=1)
            ),
            TableColumn("Before (ms)", lambda row: row.before_ms),
            TableColumn("After (ms)", lambda row: row.after_ms),
            TableColumn(
                "Change",
                lambda row: row.after_ms / row.before_ms - 1,
                format=lambda change: f"{change:+.0%}",
            ),
        ),
    )
    .style(alternate_row=RowStyle(background=SurfaceColor))
    .frame(width=pt(550))
)
```

A length sets a fixed column width. `ColumnWidth` can set a minimum, ideal,
and maximum. With a finite width proposal, a positive `weight` lets the
column share extra room. At narrower widths, labels wrap within their
columns and the tallest cell determines the row height. If the content and
width limits cannot fit the proposal, DeckKit reports a layout overflow.

Use `cell=` to turn the selected value into a view. The
[timings example](../examples/tables.py) returns a `Sparkline` on a shared
scale for each row and reserves a fixed width for its column. Its `style_cell`
callback tints selected values while keeping their ordinary text formatting.
`TableColumn.style` and `header_style` can set a cell's background,
foreground, font, padding, and alignment. A header can also be a view.

Use `Table.style_token` for a theme's header, body, alternate rows,
cell defaults, and row separators. Fields set on `alternate_row` augment
the body style. A table's `row_style` callback can adjust the result for
each body row, such as adding a rule above a total. From there, column
overrides and `style_cell` refine each cell. A cell fill sits over the row
fill, and the rules draw over both. Use `separator=` on a column for a rule
at its trailing edge. At a shared row boundary, the following row's
`rule_above` takes precedence over the preceding row's `rule_below`.

Use distinct row and column keys if they can move across builds. The
[PowerPoint export guide](builds-and-export.md#export-tables-to-powerpoint)
covers native tables and the default shape export.

## Add shadows and preserve groups

Attach `.shadow()` to the view that should cast the shadow. In this example
the rounded background casts the shadow and the text sits above it. Moving
`.shadow(lift)` after `.background(surface)` uses the assembled view's
combined silhouette. Shadows can extend beyond a view's layout bounds,
while its measured size and annotation anchors stay in place.

```python
from deckkit.effects import Shadow
from deckkit.themes import Color, SurfaceColor
from deckkit.units import pt
from deckkit.views import Rectangle, Text
from deckkit.views.semantic import Card

lift = Shadow.drop(color=Color("#142033"), opacity=0.18, radius=pt(8), y=pt(3))
surface = Rectangle(fill=SurfaceColor, corner_radius=pt(10))
badge = Text("Ready").padding(pt(8)).background(surface.shadow(lift))
card = Card(Text("Release complete")).style(shadow=lift)
```

`Card` applies its `shadow` style field to the default recipe's surface. Set
that field through `Card.style_token` for a shared theme treatment.
`.shadow()` also accepts a `DesignToken[Shadow]`, and `Shadow.color` accepts
a color token. Canvas elements such as `Rect` and `CanvasText` accept the
same shadow values via their `shadow` argument.

Use `.grouped().key("results")` on a composite when its contents should
stay together in the exported file. PowerPoint recipients can select it
as a group and edit its children. Keyed children can still be revealed or
moved in builds. PowerPoint also creates an editable group when a native
shadow spans multiple shapes.
See [Builds and export](builds-and-export.md#export-shadows-to-powerpoint)
for PowerPoint shadow support.

## Set text, code, and terminal output

`Text` accepts plain strings or structured `TextLine` and `TextSpan` values.
Use spans to style parts of a line, and a line background when the highlight
should follow every wrapped line. The default wrapped flow uses whitespace
breaks. Choose `flow="verbatim"` to preserve spaces and line breaks. If text
is too long for the available width, adjust the text, layout, or typography
explicitly.

Use `Code` for language tokens that should take their styling from the theme.
With the `highlight` extra installed, `Code.highlight()` can tokenize source
with Pygments. Wrap it in `CodeBlock` for a padded panel. For hand-authored
highlighting, use `CodeLine` and `CodeSpan` with scopes such as
`keyword.declaration`. See [Themes and fonts](themes-and-fonts.md#style-text-and-code)
for typography and token styling.

```python
from deckkit.views import Code
from deckkit.views.semantic import CodeBlock

source = CodeBlock(
    Code.highlight(
        'def greet(name):\n    return f"Hello, {name}"',
        language="python",
    )
)
```

Set `mark="highlight"` on a `CodeLine` to draw a band behind it. Adjacent
lines with the same role form one band, and `CodeBlock` extends the band
through its padding to the panel edges. To give a role its own appearance,
set the `CodeMarks` token to a mapping from role names to functions that
receive a `CodeMarkRun` and return a view. For a custom container, set
`CodeMarkRegionStyle` with a `CodeMarkRegion` to control the band width and
how far it extends into the padding.

In PowerPoint, a listing with marks and a text block with line backgrounds
each get an editable textbox per line. DeckKit places each box at its
measured row and vertically centers its text. A mark that appears later in
a build uses the same textboxes throughout the slide. Ordinary paragraphs
stay in a single textbox.

For a listing that changes during builds, pass `animate_lines=True` to
`Code` or `Code.highlight()`. Each line becomes its own editable PowerPoint
textbox and follows the listing's animation and transition settings.
DeckKit matches unchanged source lines across builds, and a change to
ordinary leading indentation can move the text horizontally. Use a
`CodeLine(key=...)` to preserve a line's identity through edits or to
distinguish repeated lines. Give a band a stable `mark_key` if you insert,
remove, or reorder other bands of the same role. Use the same `mark_key`
on each line in a band that spans several lines.

```python
from deckkit.animation import Animation, FallbackPolicy, Transition
from deckkit.views import Code, CodeLine
from deckkit.views.semantic import CodeBlock

source = CodeBlock(
    Code(
        CodeLine("value = load()", key="load", mark="highlight", mark_key="focus"),
        CodeLine("process(value)", key="process"),
        animate_lines=True,
    )
    .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
    .transition(Transition.fade())
)
```

### Show code changes across builds

Use `CodeEvolution` when you have complete versions of a snippet to reveal
during a slide. Prepare the named versions once, then call `.at()` in the
slide body to select the current version. Set the version and optional
one-based `focus_line` in the [slide timeline](builds-and-export.md#use-named-states-and-timed-steps).
Several builds can select the same version while the focus moves.

```python
from deckkit.views import CodeEvolution
from deckkit.views.semantic import CodeBlock

evolution = CodeEvolution.from_text(
    ("initial", "data = load()\nsave(data)"),
    ("guarded", "data = load()\nif data:\n    save(data)"),
    language="python",
)

# In a slide's body:
listing = CodeBlock(
    evolution.at(context.state["version"], focus_line=context.state["focus"])
)
```

The guarded version shades the new line and slides `save(data)` into its
indented position. Each version shows changes from the preceding declared
version. To clear the edit fills, keep the current version and set
`show_changes=False` on a later build. The focus and edit bands can overlap
because each has its own identity.

For a rewrite that automatic matching cannot identify, construct
`CodeEvolution` with named sequences of `CodeLine` values and give the
corresponding lines the same `key`. To layer bands in a hand-authored
`Code` listing, pass `marks=(CodeMark(role, key), ...)` to `CodeLine`.
Reuse a role and key on the destination line to make the band slide. The
`CodeMarks` token controls the `"added"`, `"edited"`, and `"focus"` roles.

The [two-slide example](../examples/code_evolution.py) shows both an edit
sequence and a walkthrough of unchanged code. Export it as an editable
PowerPoint with `python -m examples.code_evolution output/code-evolution.pptx`.

### Present terminal output

Use `Terminal` for transcripts. It accepts a plain multiline string or
entries made from `TerminalCommand`, `TerminalOutput`, and `Code`. Output roles
distinguish ordinary, muted, warning, error, and success text. Line
highlights are one-based within each output entry, counting blank lines.

Use a `Code` entry when a command prints source, or when you want to animate
individual lines of output. The listing uses the terminal's typography and
supports syntax styles, line keys, and custom mark views. Marks fill the
terminal panel, including its side padding.

```python
from deckkit.animation import Animation, FallbackPolicy, Transition
from deckkit.views import Code, CodeLine
from deckkit.views.semantic import Terminal, TerminalCommand

transcript = Terminal(
    TerminalCommand("cat config.py"),
    Code(
        CodeLine("workers = 4", key="workers", mark="highlight", mark_key="focus"),
        CodeLine("timeout = 30", key="timeout"),
        animate_lines=True,
    )
    .key("config")
    .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
    .transition(Transition.fade()),
)
```

The panel sizes to its transcript by default. Set `width` or `height` to a
length for a fixed panel size, or pass `unbounded` on either axis to fill
the space offered by the parent on that axis. The transcript stays at the
top left and preserves line breaks and indentation, so allow enough room
for the longest line.

## Compare source snippets

Use a diff when the audience needs to see which lines changed. The default
unified layout puts deletions and additions in one listing. Set
`layout="split"` for side-by-side columns. The split layout aligns matching
context lines and pairs deletions with additions in order within each block
of changes. When one side runs out of lines, its remaining cells are blank.

`Diff.from_text()` keeps three lines of context around each change by default.
Pass `context_lines=0` to show only changes, or `context_lines=None` to show
all surrounding lines. It normalizes line endings and treats a final line
terminator as optional. Interior blank lines and indentation are preserved.
With the `highlight` extra installed, passing a `language` highlights each
complete snippet before selecting the visible lines.

```python
from deckkit.theme import Color
from deckkit.views import unbounded
from deckkit.views.semantic import Diff

changes = Diff.from_text(
    "limit = 10\nreturn fetch(limit)\n",
    "limit = 25\nreturn fetch(limit)\n",
    language="python",
    context_lines=2,
    width=unbounded,
).style(
    show_line_numbers=False,
    show_hunk_headers=False,
    added=Diff.LineStyle(marker="+", accent=Color("#157A50")),
    removed=Diff.LineStyle(marker="−", accent=Color("#B34040")),
)
```

The listing sizes to its content by default. Set `width` to a length for a
fixed panel, or use `unbounded` to fill the offered width. Add `.flex()` when
the diff should take a share of the remaining space in an `HStack`. Source
lines stay on one row, so leave enough room for the longest line and its
gutters. In split layout, both columns have the same width.

Use `.style(...)` to set typography, spacing, the divider, or the appearance
of each role for one diff. A `Diff.LineStyle` can set a marker, a text color,
a full-width background, and a leading rule independently of syntax colors.
Set `Diff.style_token` in a theme to share those choices across slides.
For a different composition, register a
[semantic renderer](themes-and-fonts.md#customize-clarity) for `Diff` and
read the component's `hunks`.

When the presentation calls for a curated excerpt, pass one or more
`DiffHunk` values directly to `Diff`. Each hunk takes `DiffLine` values with
the role `"context"`, `"removed"`, or `"added"` and a string or `CodeLine`.
Supply old and new line numbers where relevant, a hunk header if useful, and
stable keys for lines or hunks that persist across builds.
