"""Assign concise labels for editing independently of animation addresses."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from .._characters import grapheme_ends
from .._xml import xml_label
from ..drawables import Drawable, DrawableGroup, DrawableRichText, DrawableText
from ..identity import KeySegment
from ._pptx_drawing import walk_shapes
from ._pptx_native import NativeGraphic

ShapeNameMode = Literal["readable", "identity"]


def _caption(text: str) -> str:
    text = " ".join(xml_label(text).split())
    if len(text) > 64:
        ends = grapheme_ends(text)
        if len(ends) > 64:
            return text[: ends[62]] + "…"
    return text


def _description(node: Drawable, shape: Any) -> str:
    if isinstance(node, DrawableText) and node.is_slide_number:
        return "Slide number"
    # Each emitted row can have a more specific label than the parent.
    if shape.has_text_frame and (caption := _caption(shape.text)):
        return caption
    if node.accessible_text and (caption := _caption(node.accessible_text)):
        return caption
    source = node.source if isinstance(node, NativeGraphic) else node
    kind = type(source).__name__.removeprefix("Drawable")
    owner = node.metadata.owner
    if owner is not None:
        for part in reversed(owner.segments):
            if isinstance(part, KeySegment) and (key := _caption(part.key)):
                return key if isinstance(node, DrawableGroup) else f"{kind} · {key}"
    return kind


class ShapeNames:
    """A slide-local namespace for native groups, parts and build versions."""

    def __init__(self, mode: ShapeNameMode) -> None:
        self.mode = mode
        self._used: set[str] = set()
        self._next: dict[str, int] = {}

    def _unique(self, label: str) -> str:
        key = label.casefold()
        n = self._next.get(key, 1)
        while True:
            candidate = label if n == 1 else f"{label} ({n})"
            n += 1
            if candidate.casefold() not in self._used:
                self._used.add(candidate.casefold())
                self._next[key] = n
                return candidate

    def assign(
        self, shapes: Iterable[Any], node: Drawable, name: str | None, step: int
    ) -> None:
        if self.mode == "identity":
            return
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        roots = tuple(shapes)
        for shape in walk_shapes(roots):
            explicit = name if any(shape is root for root in roots) else None
            if (
                isinstance(node, DrawableRichText)
                and shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
            ):
                role = {"underline": "Underline", "strike": "Strikethrough"}.get(
                    shape.name.rpartition(":")[2], "Highlight"
                )
                label = f"{explicit} · {role}" if explicit else role
            else:
                label = explicit or _description(node, shape)
            if step:
                label += f" · Build {step}"
            shape.name = self._unique(label)
