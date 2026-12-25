"""Semantic slide structures with theme-overridable compositions."""

from ..slide import Slide
from .section_slide import SectionSlide
from .slide_margins import SlideMargin, SlideMargins
from .slide_with_margins import SlideWithMargins
from .title_and_content import TitleAndContent
from .title_and_content_slide import TitleAndContentSlide

__all__ = [
    "SectionSlide",
    "Slide",
    "SlideMargin",
    "SlideMargins",
    "SlideWithMargins",
    "TitleAndContent",
    "TitleAndContentSlide",
]
