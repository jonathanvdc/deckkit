"""Author-facing views; implementations live in individual modules."""

from ..context import (
    Context,
    Environment,
    State,
)
from ..layout import VerticalAlignment
from .canvas import Canvas
from .code import (
    Code,
    CodeHighlighter,
    CodeLine,
    CodeMarkRegion,
    CodeMarkRegionStyle,
    CodeMarkRun,
    CodeMarks,
    CodeMarkView,
    CodeSpan,
)
from .divider import Divider
from .ellipse import Ellipse
from .hstack import HStack
from .image import Image
from .layout_view import LayoutView
from .line import Line
from .modifier_views import Edge, EdgeInsets, EdgeSet, FrameSpec, unbounded
from .path import Path
from .rectangle import Rectangle
from .slide import Slide
from .slide_number import SlideNumber
from .spacer import Spacer
from .stack import Stack
from .text import Text, TextLine, TextSpan
from .view import Modifier, View
from .vstack import VStack
from .zstack import ZStack

__all__ = [
    "Canvas",
    "Context",
    "Divider",
    "Edge",
    "EdgeInsets",
    "EdgeSet",
    "Ellipse",
    "Environment",
    "FrameSpec",
    "HStack",
    "Image",
    "LayoutView",
    "Line",
    "Modifier",
    "Path",
    "Rectangle",
    "Slide",
    "SlideNumber",
    "Spacer",
    "Stack",
    "State",
    "Text",
    "TextLine",
    "TextSpan",
    "VStack",
    "VerticalAlignment",
    "View",
    "ZStack",
    "unbounded",
]

from .composite_view import CompositeView
from .primitive_view import PrimitiveView
from .pygments_highlighter import PygmentsHighlighter

__all__ += [
    "Code",
    "CodeHighlighter",
    "CodeLine",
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
