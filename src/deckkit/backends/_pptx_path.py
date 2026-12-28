"""Write DrawingML paths in shape-local EMUs."""

from __future__ import annotations

from typing import Any

from ._pptx_drawing import xml_element


def path_command(path: Any, tag: str, *points: tuple[int, int]) -> None:
    command = xml_element("a:" + tag)
    for x, y in points:
        command.append(xml_element("a:pt", x=x, y=y))
    path.append(command)
