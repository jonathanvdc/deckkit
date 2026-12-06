"""Rasterize DeckKit SVG markup with the faces used for text measurement."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from shutil import copyfile, which
from subprocess import run
from tempfile import TemporaryDirectory
from typing import Literal
from xml.etree import ElementTree as ET

from typing_extensions import TypeAlias

from ..drawables import Drawable, DrawableText

Rasterizer: TypeAlias = Literal["librsvg", "resvg"]


def rsvg_convert(
    markup: str,
    *args: str,
    env: Mapping[str, str] | None = None,
    operation: str,
) -> bytes:
    converter = which("rsvg-convert")
    if converter is None:
        raise ValueError(f"{operation} requires rsvg-convert (librsvg)")
    result = run(
        [converter, *args],
        input=markup.encode(),
        capture_output=True,
        env=env,
        check=False,
    )
    if result.returncode:
        raise ValueError(
            f"{operation} failed: {result.stderr.decode(errors='replace').strip()}"
        )
    return result.stdout


@contextmanager
def rasterizer(
    artwork: Iterable[Drawable], width: int | None, engine: Rasterizer
) -> Iterator[Callable[[str], bytes]]:
    if width is not None and type(width) is not int:
        raise TypeError("Raster width must be an integer in pixels")
    if width is not None and width <= 0:
        raise ValueError("Raster width must be positive")
    fonts = sorted(
        {
            node.font.path
            for scene in artwork
            for node in scene.walk()
            if isinstance(node, DrawableText)
        }
    )
    if engine == "resvg":
        try:
            resvg = import_module("resvg_py")
        except ModuleNotFoundError as error:
            if error.name != "resvg_py":
                raise
            raise ValueError(
                "The resvg rasterizer requires the resvg-py package"
            ) from error

        def convert(markup: str) -> bytes:
            tree = ET.fromstring(markup)
            # Font families are literal names in the SVG exporter. Quote them
            # for CSS parsing, including the final numeral in Source Sans 3.
            for node in tree.iter():
                family = node.get("font-family")
                if family:
                    quoted = family.replace("\\", "\\\\").replace("'", "\\'")
                    node.set("font-family", f"'{quoted}'")
            return bytes(
                resvg.svg_to_bytes(
                    svg_string=ET.tostring(tree, encoding="unicode"),
                    width=width,
                    dpi=96.0,
                    font_files=fonts,
                    skip_system_fonts=True,
                )
            )

        yield convert
        return
    if engine != "librsvg":
        raise ValueError(f"Unknown SVG rasterizer: {engine!r}")

    with TemporaryDirectory(prefix="deckkit-fonts-") as temp:
        workspace = Path(temp)
        directory = workspace / "faces"
        directory.mkdir()
        for number, filename in enumerate(fonts):
            source = Path(filename).resolve()
            target = directory / f"{number}-{source.name}"
            try:
                target.symlink_to(source)
            except OSError:
                copyfile(source, target)
        config = ET.Element("fontconfig")
        ET.SubElement(config, "dir").text = str(directory)
        ET.SubElement(config, "cachedir").text = str(workspace / "cache")
        path = workspace / "fonts.conf"
        ET.ElementTree(config).write(path, encoding="utf-8", xml_declaration=True)
        env = {**os.environ, "FONTCONFIG_FILE": str(path), "PANGOCAIRO_BACKEND": "fc"}
        sizing = ("--width", str(width)) if width is not None else ()
        yield lambda markup: rsvg_convert(
            markup,
            "--dpi-x",
            "96",
            "--dpi-y",
            "96",
            *sizing,
            env=env,
            operation="Raster export",
        )
