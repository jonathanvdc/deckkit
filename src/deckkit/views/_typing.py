"""Schedule a reveal against a slot's fully laid-out text."""

from __future__ import annotations

from ..animation import (
    AfterPrevious,
    Endpoint,
    LocalStep,
    SetSlot,
    Typing,
    WithPrevious,
    _TextPrefix,
)
from ..measurement import TextFlow, grapheme_ends


def typing_steps(
    slot: str,
    text: str,
    typing: Typing,
    *,
    flow: TextFlow,
    leading: str | None = None,
) -> tuple[LocalStep, ...]:
    prefix = leading or ""
    source = prefix + text
    ends = grapheme_ends(text)
    stride = typing.characters_per_step
    offsets = ends[stride - 1 :: stride]
    if ends and (not offsets or offsets[-1] != len(text)):
        offsets.append(len(text))
    steps = []
    if leading is not None:
        prompt = _TextPrefix(source, len(prefix), flow) if offsets else Endpoint.AFTER
        steps.append(LocalStep((SetSlot(slot, prompt),), AfterPrevious()))
    for offset in offsets:
        content = (
            Endpoint.AFTER
            if offset == len(text)
            else _TextPrefix(source, len(prefix) + offset, flow)
        )
        steps.append(
            LocalStep((SetSlot(slot, content),), WithPrevious(typing.interval))
        )
    return tuple(steps)
