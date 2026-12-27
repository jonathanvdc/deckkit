from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Union

from typing_extensions import TypeAlias

from ..drawables import DrawableGroup
from ..geometry import Bounds, PathGeometry
from ..layout import LocalAnchor
from ..units import pt
from ._geometry import validate_bounds
from .clipping import clipped_runs
from .context import CanvasContext, CanvasSize
from .elements import CanvasElement, CanvasText


@dataclass(frozen=True)
class CanvasItem:
    """Retain an element and its optional local clip as one scene entry."""

    element: CanvasElement
    clip: Bounds | None = None
    obstacle: bool = True
    visible: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.visible, bool):
            raise TypeError("CanvasItem.visible must be a boolean")
        if not isinstance(self.obstacle, bool):
            raise TypeError("CanvasItem.obstacle must be a boolean")
        if not isinstance(self.element, CanvasElement):
            raise TypeError("CanvasScene elements must be CanvasElement values")
        if self.clip is not None:
            if not isinstance(self.clip, Bounds):
                raise TypeError("CanvasItem.clip must be Bounds")
            validate_bounds(self.clip)

    def clipped(self, bounds: Bounds) -> CanvasItem:
        """Restrict this item's geometry while retaining its key if fully hidden."""
        if self.clip is None:
            return replace(self, clip=bounds)
        overlap = bounds.intersection(self.clip)
        return replace(self, clip=overlap or Bounds(bounds.x, bounds.y, pt(0), pt(0)))

    def anchor_geometry(
        self, context: CanvasContext | None
    ) -> Bounds | PathGeometry | None:
        shape = self.element.anchor_geometry(context)
        if self.clip is None:
            return shape
        if not self.clip.width.points or not self.clip.height.points:
            return None
        if isinstance(shape, Bounds):
            if self.clip.contains(shape):
                return shape
            overlap = self.clip.intersection(shape)
            # Both vector backends retain editable text as a complete shape
            # whenever any of its measured text rectangle remains in view.
            if overlap is not None and isinstance(self.element, CanvasText):
                return shape
            return overlap
        if self.clip.contains(shape.bounds):
            return shape
        runs = tuple(clipped_runs(shape.points, self.clip))
        if not runs:
            return None
        if len(runs) == 1:
            return PathGeometry(runs[0])
        # A disconnected path has a bounding box but no continuous arc
        # on which to sample a PathAnchor.
        return Bounds.enclosing(tuple(p for run in runs for p in run))


@dataclass(frozen=True)
class CanvasScene:
    items: tuple[CanvasItem, ...]
    _anchors: Mapping[str, LocalAnchor]

    def __init__(
        self,
        *elements: CanvasElement | CanvasItem,
        anchors: Mapping[str, Bounds | PathGeometry | LocalAnchor | None] | None = None,
        clip: Bounds | None = None,
    ) -> None:
        if clip is not None:
            if not isinstance(clip, Bounds):
                raise TypeError("CanvasScene.clip must be Bounds")
            validate_bounds(clip)
        items = tuple(
            (entry if clip is None else entry.clipped(clip))
            if isinstance(entry, CanvasItem)
            else CanvasItem(entry, clip)
            for entry in elements
        )
        keys = [item.element.key for item in items if item.element.key is not None]
        if len(keys) != len(set(keys)):
            raise ValueError("Canvas element keys must be unique within a scene")
        exported: dict[str, LocalAnchor] = {}
        for name, value in (anchors or {}).items():
            if not isinstance(name, str):
                raise TypeError("Canvas anchor names must be strings")
            if not name:
                raise ValueError("Canvas anchor names must not be empty")
            if value is not None and not isinstance(
                value, (LocalAnchor, Bounds, PathGeometry)
            ):
                raise TypeError(
                    f"Canvas anchor {name!r} must be LocalAnchor, Bounds, PathGeometry or None"
                )
            local = value if isinstance(value, LocalAnchor) else LocalAnchor(value)
            if isinstance(local.shape, Bounds):
                validate_bounds(local.shape)
            exported[name] = local
        duplicates = set(keys) & set(exported)
        if duplicates:
            raise ValueError(
                "Canvas anchors conflict with element keys: "
                + ", ".join(sorted(duplicates))
            )
        object.__setattr__(self, "items", items)
        object.__setattr__(self, "_anchors", MappingProxyType(exported))

    def make_group(self, group: DrawableGroup, *, fragmented: bool) -> DrawableGroup:
        """Retain optional scene semantics alongside the measured vector layers.

        Specialized scenes can return a DrawableGroup subclass for consumers
        that support their content. Inline path cutouts set fragmented.
        """
        return group

    @property
    def elements(self) -> tuple[CanvasElement, ...]:
        return tuple(item.element for item in self.items)

    @property
    def anchors(self) -> Mapping[str, Bounds | PathGeometry | None]:
        return MappingProxyType(
            {name: anchor.geometry for name, anchor in self.attachments(None).items()}
        )

    def attachments(self, context: CanvasContext | None) -> Mapping[str, LocalAnchor]:
        """Export local shape and placement behavior for each named attachment."""
        return MappingProxyType(
            {
                **self._anchors,
                **{
                    item.element.key: LocalAnchor(
                        item.anchor_geometry(context),
                        visible=item.visible,
                        obstacle=item.obstacle,
                    )
                    for item in self.items
                    if item.element.key is not None
                },
            }
        )


CanvasRenderer: TypeAlias = Callable[
    [CanvasContext, CanvasSize],
    Union[CanvasScene, Iterable[Union[CanvasElement, CanvasItem]]],
]


def scene_from(
    value: CanvasScene | Iterable[CanvasElement | CanvasItem],
) -> CanvasScene:
    return value if isinstance(value, CanvasScene) else CanvasScene(*tuple(value))
