"""Resolve code selections to legal source boundaries before measuring."""

from __future__ import annotations

from bisect import bisect_right

from .._line_breaks import BreakPoint
from ..selection import Selection, SourceIndex
from .code_document import indent_end


def resolve_breaks(
    source: SourceIndex,
    before: tuple[Selection, ...],
    indent: int | None,
    align_after: Selection | None,
    grouped: bool,
) -> tuple[BreakPoint, ...]:
    if not before:
        raise ValueError("Specify at least one soft break")
    if not isinstance(grouped, bool):
        raise TypeError("grouped must be a boolean")
    if indent is not None and align_after is not None:
        raise ValueError("Choose indent or align_after")
    if indent is not None and (type(indent) is not int or indent < 0):
        raise ValueError("Indent must be a nonnegative number of spaces")
    positions = [r.start for s in before for r in source.resolve(s).ranges]
    if not positions:
        raise ValueError("A break must precede code within a line")
    ends = (
        [r.end for r in source.resolve(align_after).ranges]
        if align_after is not None
        else []
    )
    group = min(positions) if grouped else None
    result = []
    for position in positions:
        row = bisect_right(source.starts, position) - 1
        start = source.starts[row]
        prefix = source.text[start:position]
        if not prefix.strip() or source.text[position] in "\r\n":
            raise ValueError("A break must precede code within a line")
        if align_after is None:
            align = start + indent_end(prefix)
            columns = 4 if indent is None else indent
        else:
            index = bisect_right(ends, position) - 1
            if index < 0 or ends[index] <= start:
                raise ValueError("Alignment must precede the break on the same line")
            align, columns = ends[index], 0
        result.append(BreakPoint(position, align, columns, group))
    return tuple(result)
