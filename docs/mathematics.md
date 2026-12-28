# Typeset mathematics

Use `Math` for a formula on its own or put it straight into a paragraph.
DeckKit measures the expression with the bundled STIX Two Math face.
You can work in Python without installing TeX.

```python
from deckkit import Deck
from deckkit.units import pt
from deckkit.views import Math, Slide, Text, VStack

area = Math(r"A=\pi r^2").font(size=pt(40))
caption = Text.compose("Double ", Math("r"), " and the area grows fourfold.")
deck = Deck([Slide(VStack(area, caption, spacing=pt(18)))])
deck.write_pptx("circles.pptx", embed_fonts=True)
```

Run `python -m examples.mathematics` from the repository for the
[eight-slide showcase](../examples/mathematics.py). It writes an animated
presentation, a handout with a page per build and SVG previews under `output/`.

![The quadratic formula with a callout anchored to the discriminant and plots showing two, one and zero real roots.](assets/quadratic.png)

## Choose the right size and baseline

A formula uses display style by default. Inside `Text.compose`, it switches
to compact fractions and side limits, aligns with the surrounding baseline
and wraps as a single unit. Use `as_inline(key=...)` to name that slot in
the paragraph. This also preserves the slot across insertions. An explicit
view key takes precedence for animation. Wrap a display formula in `Inline` to keep its full height.
For units and simple indices, use an ordinary [text span](authoring.md#compose-a-paragraph).

```python
from deckkit.views import Inline, TextSelection, TextSpan

units = Text.compose("Measured in cm", TextSpan.superscript("2"), ".")
total = Math(r"\sum_{k=1}^n k")
sentence = Text.compose("Let ", total.as_inline(key="sum"), " be the total.")
focused = sentence.highlight(TextSelection.span("sum"))
large = Text.compose("Total  ", Inline(total))
```

A long expression needs an explicit line break between cells or rows.
Use `AlignedMath` for a derivation or [fit the type](authoring.md#share-a-font-size-across-a-layout)
to a fixed space. A custom `MathFont` must have an OpenType MATH table.

## Write notation or compose expressions

Use raw Python strings for backslashes. Omit dollar signs and use braces
around multi-atom operands. The following examples cover the main parts
of the supported LaTeX subset.

| Form | Example |
| --- | --- |
| Indices and powers | `x_{i+1}^2` |
| Fractions and roots | `\frac{1}{\sqrt[3]{x}}` |
| Large operators | `\sum_{k=1}^n k`, `\int_0^1 x^2\,dx` |
| Greek letters, relations and arrows | `\alpha\le\beta\Rightarrow x\in S` |
| Scalable delimiters | `\left(\frac{a}{b}\right)^2` |
| Functions and literal labels | `\sin x`, `\operatorname{cost}(x)`, `\text{if }x>0` |
| Rectangular arrays | `\begin{bmatrix}a&b\\c&d\end{bmatrix}` |
| Cases | `\begin{cases}x&x\ge0\\-x&x<0\end{cases}` |

Ordinary whitespace separates commands and disappears in math. Use
`\,` or `\quad` to insert space. Commands such as `\text` and `\mathrm`
take literal text. The parser does not run macros or load packages.
A `MathSyntaxError` carries the source and a zero-based `offset`.

Contiguous digits and an optional decimal point form one selectable
number. Use `x^{12}` to raise `x` to the twelfth power. Without braces
the superscript consumes just the first digit.

Build formulas from data with the same immutable expressions returned by
`parse_math`. Here the exponent is a parameter and the denominator is
written in notation.

```python
from deckkit.math import Fraction, Script, Symbol, parse_math


def moment(power: int) -> Math:
    numerator = Script(Symbol("x"), upper=parse_math(str(power)))
    return Math(Fraction(numerator, parse_math("n+1")))


second = moment(2)
```

## Align a derivation

Put `&` immediately before the relation to align. Every pair of columns
has a right-aligned cell followed by a left-aligned one. Start a continuation
with `&` to leave the first column blank. Ampersands inside a matrix belong
to that matrix. Pass a tuple for a row that includes a styled view.

```python
from deckkit.themes import Color
from deckkit.views import AlignedMath

teal = Color("#00776B")
steps = AlignedMath(
    r"S_n &= \sum_{k=1}^n (2k-1)",
    r"&= \sum_{k=1}^n \left(k^2-(k-1)^2\right)",
    (None, Math("=n^2").style("n^2", foreground=teal)),
)
```

`AlignedMath` uses a `Grid` with `vertical_alignment="first_baseline"`.
Use that same grid option to align formulas, code and prose in a row.

## Select terms and attach labels

Select an expression by its structure, including a consecutive run of
atoms inside a row. A string must match exactly once. Use
`MathSelection.expression("x", occurrence=2)` for the second occurrence
in tree order or `occurrence="all"` to highlight every occurrence.

```python
from deckkit.views import MathSelection

formula = (
    Math(r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}")
    .style("b^2-4ac", foreground=teal, key="discriminant")
    .key("formula")
)
squares = Math("x^2+y^2=z^2").highlight(
    MathSelection.expression("2", occurrence="all"), padding=pt(2)
)
```

The formula's view key identifies the equation. The style key names a
local anchor for `Anchor("formula", exported="discriminant")`.
Use `.anchor("discriminant", "b^2-4ac")` to export the same region
without recoloring it. A selection with several matches exports their
combined bounds and paints each highlight separately. Padding extends
the highlight while the anchor stays on the term.

Use `decorate` for the same padded fills, outlines and custom views used
by text and code. Each match receives its own decoration. The measured
bounds of the equation stay fixed.

```python
from deckkit.views import Highlight, Outline

marked = Math("a+b").decorate("a", Highlight(padding=pt(2)))
marked = marked.decorate("b", Outline(color=teal, padding=pt(2)))
```

## Track terms across builds

On slide 4 of [Think in squares](../examples/README.md#present-mathematics),
the area of the two strips changes form while the corner keeps its value.
The name `strips` follows the sum through both simplifications. The name
`corner` lets DeckKit move the 9 as the width of the sum changes.

![The two strip terms 3x and 3x are factored into (3 + 3)x and simplified to 6x.](assets/square-expansion.gif)

Use `\term{name}{...}` or `expression.key("name")` to give a subexpression
a stable name. This also exports an anchor. Keep names unique within each
formula. Name an entire outer term to make it move as a unit.

```python
from enum import auto
from deckkit.animation import StepEnum
from deckkit.views import MathEvolution


class Collect(StepEnum):
    START = auto()
    GROUP = auto()
    FINISH = auto()


versions = MathEvolution(
    {
        Collect.START: r"x^2+\term{strips}{3x+3x}+\term{corner}{9}",
        Collect.GROUP: r"x^2+\term{strips}{(3+3)x}+\term{corner}{9}",
        Collect.FINISH: r"x^2+\term{strips}{6x}+\term{corner}{9}",
    }
)


class CollectTerms(Slide):
    def timeline(self):
        return Collect.timeline()

    def body(self, context):
        step = Collect.current(context.state)
        return versions.at(
            step,
            reserve="both",
            vertical_alignment="first_baseline",
            focus=MathSelection.term("strips"),
        ).font(size=pt(38))


Deck([CollectTerms()]).write_pptx("collect.pptx")
```

`MathEvolution` compares adjacent versions in declaration order. Equal
outer atoms match automatically when unambiguous. Name repeated terms
to control which one moves. A name inside a fraction can target its
numerator for emphasis while the fraction moves as a single object.
`versions.compare(step).changes` reports additions, removals, moves and edits.
To skip intermediate versions, use `versions.compare(step, since=earlier)`.

`reserve="both"` reserves the space needed by every version. With
`vertical_alignment="first_baseline"`, DeckKit reserves room above and
below one shared baseline. Inline formulas use this alignment automatically
when reserving height. By default, `at(step)` measures just the selected version.
Styles applied to `at(step)` set defaults for the whole sequence. A font
size or color specified on an individual version takes precedence either way.

## Export and inspect

PowerPoint receives an editable Office Math equation per `Math` view,
or one per independently animated term in `MathEvolution`. An inline
formula and the surrounding text runs are separate editable shapes.
PowerPoint can reflow equations according to its fonts and spacing rules.
Readers without Office Math support can use the included vector outlines.
SVG uses the measured outlines and supplies a text label for each formula.

For a reader that cannot play builds, export the expanded states. Inspect
the resolved font with the same checks you use for prose and code.

```python
from deckkit.backends import pptx
from deckkit.inspection import require_font

report = Deck([CollectTerms(), Slide(steps)]).inspect()
assert not report.diagnostics
assert not report.check(require_font(text_role="math", family="STIX Two Math"))
pptx.render(report.compiled.expanding_steps(), "handout.pptx", embed_fonts=True)
```

For an entire formula, query its authored placement. The returned
`baseline` is the left endpoint in slide coordinates. `terms` maps
intrinsic names to measured terms. Use `select` for an unnamed expression.
The drawing query still returns the individual exported shapes.

```python
opening = report.slide(1).state().layout.math()
assert opening.term("corner").text == "9"
assert opening.term("strips").visible
assert len(opening.select(MathSelection.expression("3x", occurrence="all"))) == 2
final = report.slide(1).states[-1].layout.math()
assert final.term("strips").text == "6x"
assert final.baseline.y == opening.baseline.y
```
