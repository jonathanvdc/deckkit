# Present source code and terminal output

Use a code listing when the audience needs to read a snippet, a diff when
they need to compare two versions on one slide, and `CodeEvolution` when they
need to follow changes one build at a time. Use a terminal panel to put a
command beside its output. Each view fits into the same slide layouts as
[ordinary text](authoring.md#set-text).

## Migrate existing listings

| Previous spelling | Current spelling |
| --- | --- |
| `Code.highlight(source, language=...)` | `Code.from_source(source, language=...)` |
| `view.range_anchor("term", "name")` | `view.anchor("term", "name")` |
| `view.line_anchor("row", first_line=2)` | `view.anchor("row", TextSelection.lines(2))` |
| `view.highlight_range("x", occurrence=2)` | `view.highlight(TextSelection.literal("x", occurrence=2))` |
| `view.style_range("x", foreground=color)` | `view.style("x", SpanStyle(foreground=color))` |
| `CodeTokenStyle(foreground_style=color)` | `SpanStyle(foreground=color)` |
| `CodeLine("x", mark="added", mark_key="a")` | `CodeLine("x", marks=(CodeMark("added", "a"),))` |
| `versions.at("v", focus_line=2)` | `versions.at("v", focus=2)` |

Import `SpanStyle` from `deckkit.themes`. Pass it to `TextSpan` or `CodeSpan`
using `style=`. Selection helpers and decoration types live in `deckkit.views`.

## Format a code listing

The examples in this guide use the `pptx` extra for PowerPoint export
and the `highlight` extra for syntax highlighting.

```sh
python -m pip install "deckkit[pptx,highlight]"
```

`Code.from_source()` uses Pygments to tokenize the source. The slide’s
theme styles each token. Wrap the listing in `CodeBlock` for a padded
panel. For hand-authored highlighting, use `CodeLine` and `CodeSpan` with scopes such as
`keyword.declaration`. See [Themes and fonts](themes-and-fonts.md#style-text-and-code)
for typography and token styling.

```python
from deckkit.views import Code
from deckkit.views.semantic import CodeBlock

source = CodeBlock(
    Code.from_source(
        'def greet(name):\n    return f"Hello, {name}"',
        language="python",
    )
)
```

Set `marks=(CodeMark("highlight", "focus"),)` on a `CodeLine` to draw a band behind it. Adjacent
lines with the same mark form one band, and `CodeBlock` extends the band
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
`Code` or `Code.from_source()`. Each line becomes its own editable PowerPoint
textbox and follows the listing's animation and transition settings.
DeckKit matches unchanged source lines across builds, and a change to
ordinary leading indentation can move the text horizontally. Use a
`CodeLine(key=...)` to preserve a line's identity through edits or to
distinguish repeated lines. Give a band a stable mark key if you insert,
remove, or reorder other bands of the same role. Use the same mark key
on each line in a band that spans several lines.

```python
from deckkit.animation import Animation, FallbackPolicy, Transition
from deckkit.views import Code, CodeLine, CodeMark
from deckkit.views.semantic import CodeBlock

source = CodeBlock(
    Code(
        CodeLine("value = load()", key="load", marks=(CodeMark("highlight", "focus"),)),
        CodeLine("process(value)", key="process"),
        animate_lines=True,
    )
    .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
    .transition(Transition.fade())
)
```

### Wrap code at chosen boundaries

Mark the starts of arguments or expressions that may move to the next
row. The listing stays on one line when it fits.

```python
from deckkit.views import Code, TextSelection

call = (
    Code("render(scene, bounds, transform, opacity)")
    .soft_breaks("transform", "opacity", align_after="(")
    .anchor("transform", "transform")
    .highlight(TextSelection.lines(1))
)
```

Each argument to `soft_breaks` is a selection. A break can occur before
the first character of each match. Use `indent=2` for two spaces beyond
the original indentation. The default is four spaces. Alternatively,
`align_after` measures the caret after an earlier delimiter on the same
line. For repeated delimiters use
`TextSelection.literal("(", occurrence="all")` to follow the closest
preceding match.

Normally the formatter uses a subset of the breaks. With `grouped=True`,
all the selected breaks on one logical line move together. Call
`soft_breaks` again for an independent group. The planner minimizes
overflow first, then the number of rows. An unbreakable expression can
still exceed the available width. Combine the listing with `fit_font`
if the type size may also change.

Soft breaks retain source characters, including authored spaces, and
leave logical line numbers unchanged. A line mark covers all continuation
rows. Range anchors, highlights and typing animations use the original
source offsets. PowerPoint receives individually editable rows with
measured paragraph indents.

### Share source across views

Prepare a `CodeDocument` once to reuse its source, syntax spans and line
keys. Source strings use LF line endings and retain a final newline.
A diff ignores the final terminator when comparing rows.

```python
from deckkit.views import Code, CodeDocument, CodeEvolution, CodeSelection
from deckkit.views.semantic import Diff

before = CodeDocument.from_text("return price", language="python")
after = CodeDocument.from_text("return price * count", language="python")
listing = Code(after).highlight(CodeSelection.token("keyword"))
comparison = Diff.from_documents(before, after, layout="split")
versions = CodeEvolution({"original": before, "scaled": after})
focused = versions.at("scaled", focus="count")
```

`CodeSelection.token("name")` matches the scope and its descendants.
If a lexer splits a grapheme, selection and display assign the complete
character to its first token.
For hand-authored `CodeLine` keys, use `CodeSelection.line("compute")`
or `CodeSelection.within("compute", "price")`. Whole-line focus uses
the themed focus band. Other selections receive an outline.

### Point to a source expression

`Code` accepts the same [range anchors](authoring.md#anchor-a-text-range) as
`Text`. Select the original source, including indentation and unexpanded tabs.
Tabs advance to the next multiple of four logical columns. A grapheme,
such as a letter with a combining accent, counts as one column. Soft
breaks preserve the tab stops of the original line.
A selection can cross syntax tokens and lines. To follow an expression
through edits, select it on the result of `CodeEvolution.at()` for each version.

```python
from deckkit.annotations import Annotated, Anchor, Label
from deckkit.geometry import RelativePoint
from deckkit.views import Code

listing = Code("total = price * count").anchor("units", "count").key("formula")
example = Annotated(
    listing,
    Label(
        Anchor.descendant("formula", "units", RelativePoint.bottom),
        "↑ units",
        alignment=RelativePoint.top,
    ),
)
```

For a colored expression, [highlight the range](authoring.md#highlight-a-range)
and pass a `key` to attach a label or connector in the same call. The
selection follows token boundaries and keeps the text editable in PowerPoint.

### Type in a listing

Call `.type_in()` on `Code` to reveal it a few characters at a time when
it first becomes visible during a build. The complete source determines
syntax colors and layout, so the text keeps its formatting as it appears.
Typing counts the original graphemes, including each tab and newline once.
With `animate_lines=True`, the same timing spans independently moving rows.
Use the same modifier on `Text` to type prose with its final line breaks.

```python
from deckkit.animation import Typing
from deckkit.views import Code

source = Code.from_source("workers = 4", language="python").type_in(
    Typing(interval=0.04, characters_per_step=2)
)
```

The opening slide state and static build endpoints show the complete visible
content. Once a listing is visible, later edits use its usual build
animation settings.

## Show code changes across builds

Use `CodeEvolution` when you have complete versions of a snippet to reveal
during a slide. Prepare the named versions once, then call `.at()` in the
slide body to select the current version. Set the version and optional
`focus` selection or one-based line number in the [slide timeline](builds-and-export.md#use-named-states-and-timed-steps).
Supply an ordered mapping from version keys to source strings. The keys
can be step enum members, so `evolution.at(step)` can select a listing
directly. Several builds can select the same version while the focus moves. Save
this example as `guard.py` and run `python guard.py`. Open `guard.pptx` in
slide show mode and advance twice.

```python
from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.context import State
from deckkit.units import pt
from deckkit.views import CodeEvolution
from deckkit.views.semantic import CodeBlock
from deckkit.views.slides import TitledSlide

evolution = CodeEvolution.from_text(
    {
        "initial": "data = load()\nsave(data)",
        "guarded": "data = load()\nif data:\n    save(data)",
    },
    language="python",
)


class Guard(TitledSlide):
    title = "Skip empty results"

    def timeline(self):
        return SlideTimeline.advance_through(
            State(version="initial", focus=1),
            State(version="guarded", focus=2),
            State(version="guarded", focus=3),
        )

    def content(self, context):
        state = context.state
        return CodeBlock(evolution.at(state["version"], focus=state["focus"]))


deck = Deck([Guard()], width=pt(640), height=pt(360))
deck.write_pptx("guard.pptx")
```

The first click shades the new guard and slides `save(data)` into its
indented position. The second moves focus to `save(data)`. Each version
shows changes from the preceding declared version.
To clear the edit fills, keep the current version and set
`show_changes=False` on a later build. The focus and edit bands can overlap
because each has its own identity.

By default, `.at()` sizes the listing to the current version. Use
`evolution.at("initial", reserve="both")` to keep the surrounding panel
steady as lines appear, disappear or change length. The listing occupies
the maximum width and height of all versions and aligns to the top left.
Line bands, including focus and edit marks, span the reserved width even
when the current version is shorter. With two-axis `fit_font()`, reserve
both axes to keep every version subject to the same size limits. Otherwise
the unreserved dimension can affect the selected font size.
Use `reserve="height"` or `"width"` for just one dimension, or pass another
`RelativePoint` as `alignment`. The result is still a `Code` view, so
selections, typing and `CodeBlock` work as usual. Shared typography applies
to all versions.

Use `formatted` to set soft breaks or range styles for the entire evolution.
It runs once per named version. Size reservations then measure each formatted
listing, even when the version now on screen needs no breaks.

```python
from deckkit.units import pt
from deckkit.views import CodeEvolution

calls = CodeEvolution.from_text(
    {"short": "f(a, second)", "long": "f(first, second)"}
).formatted(lambda name, listing: listing.soft_breaks("second", align_after="("))
preview = calls.at("short", reserve="both").frame(width=pt(130))
```

The callback receives a version name and a `CodeFormat`. Call `.style()`
and `.soft_breaks()` on that value and return the resulting format for the
same document. A `CodeFormat` can also be used directly in `Code(formatting)`.
Apply common view modifiers like `.font(size=pt(16))`
and `.frame()` after `.at()`. Range styles and breaks applied after `.at()`
change only the selected version. If each version needs
different size-changing view modifiers,
measure the styled views together with
[Variants](authoring.md#select-a-variant).

For a rewrite that automatic matching cannot identify, construct
`CodeEvolution` with named sequences of `CodeLine` values and give the
corresponding lines the same `key`. To layer bands in a hand-authored
`Code` listing, pass `marks=(CodeMark(role, key), ...)` to `CodeLine`.
Reuse a role and key on the destination line to make the band slide. The
`CodeMarks` token controls the `"added"`, `"edited"`, and `"focus"` roles.

The [two-slide example](../examples/code_evolution.py) shows both an edit
sequence and a walkthrough of unchanged code. Export it as an editable
PowerPoint with `python -m examples.code_evolution output/code-evolution.pptx`.

### Select the parts that changed

Use a `CodeComparison` between two documents to decorate either listing.
`evolution.compare("new")` returns the comparison used by the default
change bands. The first version follows an empty document. Pass
`since="original"` for a direct comparison with any other version.

```python
from deckkit.themes import Color
from deckkit.views import Code, CodeEvolution, Underline

versions = CodeEvolution.from_text({"old": "print(total)", "new": "print(totals)"})
changes = versions.compare("new")
listing = Code(changes.after)
for part in changes.ranges("edited", unit="grapheme"):
    listing = listing.decorate(part, Underline(Color("#157A50")))
```

- `changes.lines("added", "edited")` selects each contiguous run of new or
  edited lines. Use `side="before"` to select removed lines or original text.
- `changes.ranges("edited")` selects changed classified spans or plain words
  within matched lines. The Pygments adapter retains separate lexer tokens
  even when the theme styles them alike. Choose `unit="grapheme"` to highlight only the changed characters.
  The example replaces the word `total` with `totals` at word granularity.
  At grapheme granularity it inserts just `s`, with no corresponding range
  on the old side. Ranges omit empty spans. Whole-line selections include
  a final empty logical row, even when a conventional diff omits it.
- `changes.alignment` pairs all lines in result order followed by removals.
  `changes.changes` skips unchanged pairs. A line can be moved, edited and
  reindented at once. Moves are relative to a longest subsequence of matched lines
  that kept their order, so insertions alone cause no moves. When several
  subsequences tie, a different edit nearby can affect which one counts as stationary.

For a fixed narrative, use line keys and
`TextSelection.covering_lines(first, last)` to follow the intended statements
even when a comparison has several equally good alignments.

## Present terminal output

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
from deckkit.views import Code, CodeLine, CodeMark
from deckkit.views.semantic import Terminal, TerminalCommand

transcript = Terminal(
    TerminalCommand("cat config.py"),
    Code(
        CodeLine("workers = 4", key="workers", marks=(CodeMark("highlight", "focus"),)),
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

### Replay a terminal session

Use `visible_entries` to say how many transcript entries are visible in
each slide state. Call `.replay()` to type commands as they become
visible. The terminal shows each prompt, types its command, and pauses
before revealing any associated output that enters in the same build. The
panel reserves space for the full transcript throughout the replay.

```python
from deckkit import Deck
from deckkit.animation import SlideTimeline, Typing
from deckkit.units import pt
from deckkit.views import State, unbounded
from deckkit.views.semantic import Terminal, TerminalCommand
from deckkit.views.slides import TitledSlide


class Setup(TitledSlide):
    title = "Check the configuration"

    def timeline(self):
        return SlideTimeline.advance_through(
            State(entries_shown=0),
            State(entries_shown=2),
            State(entries_shown=4),
        )

    def content(self, context):
        return Terminal(
            TerminalCommand("cat config.py"),
            "workers = 4",
            TerminalCommand("ls"),
            "config.py",
            width=unbounded,
            visible_entries=context.state["entries_shown"],
        ).replay(typing=Typing(characters_per_step=2))


deck = Deck([Setup()], width=pt(720), height=pt(405))
deck.write_pptx("setup.pptx")
```

Each click increases `entries_shown` by two, exposing a command and its
output. DeckKit types the new command and then reveals the supplied output.
You can also reveal multiple commands in one build. The terminal plays
those commands in transcript order while other animations run alongside
them. You can also animate the terminal's offset on that build. The prompt
and each new prefix move with the panel. Pass `typing=Typing(...)` to
`.replay()` to adjust the character cadence, and set `output_delay` to
control the pause before output in seconds. A `Code` output entry with
`.type_in()` starts typing after that pause. The opening state and static
exports show the entries visible at their respective slide endpoints.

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
from deckkit.themes import Color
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
[semantic renderer](themes-and-fonts.md#customize-a-component) for `Diff` and
read the component's `hunks`.

When the presentation calls for a curated excerpt, pass one or more
`DiffHunk` values directly to `Diff`. Each hunk takes `DiffLine` values with
the role `"context"`, `"removed"`, or `"added"` and a string or `CodeLine`.
Supply old and new line numbers where relevant, a hunk header if useful, and
stable keys for lines or hunks that persist across builds.
