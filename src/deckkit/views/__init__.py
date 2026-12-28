"""Author-facing views; implementations live in individual modules."""

from .._font_fitting import FontSizeRange, FontSizeSet
from ..context import (
    Context,
    Environment,
    State,
)
from ..layout import Axes, AxisSet, SharedWidthGroup, VerticalAlignment
from ..layout.policies.tracks import ColumnWidth
from ..layout.specifications import (
    Edge,
    EdgeInsets,
    EdgeSet,
    FrameSpec,
    unbounded,
)
from ..math.selection import MathSelection
from ..selection import CodeSelection, Selection, TextRange, TextSelection
from ..theme import Strikethrough, Underline
from ..units import fr
from ._code_edits import CodeEditUnit
from ._ranges import SelectableText
from .aligned_math import AlignedMath
from .build_animation import BuildAnimatedView, BuildSlot
from .canvas import Canvas
from .code import (
    Code,
    CodeMarkRegion,
    CodeMarkRegionStyle,
    CodeMarkRun,
    CodeMarks,
    CodeMarkView,
)
from .code_comparison import (
    CodeChangeKind,
    CodeChangeSide,
    CodeComparison,
    LineChange,
    LineReference,
)
from .code_document import CodeDocument, CodeHighlighter, CodeLine, CodeMark, CodeSpan
from .code_evolution import CodeEvolution
from .code_format import CodeFormat
from .constraint_layout import ConstraintLayout
from .decorations import Highlight, LineBand, Outline
from .divider import Divider
from .ellipse import Ellipse
from .grid import Grid, GridCell, GridRow
from .hstack import HStack
from .image import Image
from .inline import Inline, InlineContent
from .layout_view import LayoutView
from .line import Line
from .math import Math
from .math_evolution import MathEvolution
from .modifier_views import FontSizeGroup
from .path import Path
from .rectangle import Rectangle
from .section_number import SectionNumber
from .slide import Slide
from .slide_number import SlideNumber
from .spacer import Spacer
from .stack import Stack
from .text import InlineField, Text, TextBoundary, TextLine, TextSpan
from .variants import Variants, ViewThatFits
from .view import Modifier, View
from .vstack import VStack
from .zstack import ZStack

__all__ = [
    "AlignedMath",
    "Axes",
    "AxisSet",
    "BuildAnimatedView",
    "BuildSlot",
    "Canvas",
    "CodeChangeKind",
    "CodeChangeSide",
    "CodeComparison",
    "CodeEditUnit",
    "CodeFormat",
    "CodeSelection",
    "ColumnWidth",
    "ConstraintLayout",
    "Context",
    "Divider",
    "Edge",
    "EdgeInsets",
    "EdgeSet",
    "Ellipse",
    "Environment",
    "FontSizeGroup",
    "FontSizeRange",
    "FontSizeSet",
    "FrameSpec",
    "Grid",
    "GridCell",
    "GridRow",
    "HStack",
    "Highlight",
    "Image",
    "Inline",
    "InlineContent",
    "InlineField",
    "LayoutView",
    "Line",
    "LineBand",
    "LineChange",
    "LineReference",
    "Math",
    "MathEvolution",
    "MathSelection",
    "Modifier",
    "Outline",
    "Path",
    "Rectangle",
    "SectionNumber",
    "SelectableText",
    "Selection",
    "SharedWidthGroup",
    "Slide",
    "SlideNumber",
    "Spacer",
    "Stack",
    "State",
    "Strikethrough",
    "Text",
    "TextBoundary",
    "TextLine",
    "TextRange",
    "TextSelection",
    "TextSpan",
    "Underline",
    "VStack",
    "Variants",
    "VerticalAlignment",
    "View",
    "ViewThatFits",
    "ZStack",
    "fr",
    "unbounded",
]

from .composite_view import CompositeView
from .primitive_view import PrimitiveView
from .pygments_highlighter import PygmentsHighlighter

__all__ += [
    "Code",
    "CodeDocument",
    "CodeEvolution",
    "CodeHighlighter",
    "CodeLine",
    "CodeMark",
    "CodeMarkRegion",
    "CodeMarkRegionStyle",
    "CodeMarkRun",
    "CodeMarkView",
    "CodeMarks",
    "CodeSpan",
    "CompositeView",
    "PrimitiveView",
    "PygmentsHighlighter",
]
