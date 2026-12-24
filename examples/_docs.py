"""Run the Python examples from the repository's Markdown guides."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def run_examples(
    path: Path, *, first_in: str | None = None, skip: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Run a guide in order, or just the first example under one heading."""
    text = path.read_text(encoding="utf-8")
    scope: dict[str, Any] = {}
    section = ""
    for match in re.finditer(
        r"^## (.+)$|^```python\n([\s\S]*?)^```$", text, re.MULTILINE
    ):
        heading, source = match.groups()
        if heading is not None:
            section = heading
            continue
        if section in skip or (first_in is not None and section != first_in):
            continue
        # Keep tracebacks aligned with the original lines in the Markdown.
        padding = "\n" * text.count("\n", 0, match.start(2))
        code = compile(padding + source, str(path), "exec", dont_inherit=True)
        exec(code, scope)  # noqa: S102 - only run this checkout's examples
        if first_in is not None:
            return scope
    if first_in is not None:
        raise ValueError(f"Missing example in {path} under {first_in!r}")
    return scope
