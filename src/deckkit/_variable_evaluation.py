"""Plan variable updates before resolving text and measuring layouts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from .context import Context
from .expanded_views import (
    ExpandedContainer,
    ExpandedDeferred,
    ExpandedLayout,
    ExpandedView,
)
from .identity import TypeNames
from .structure import DeckOutline, SectionInfo
from .variables import (
    _VARIABLE_VALUES,
    Occurrence,
    Variable,
    _VariableValues,
    section_count,
    slide_count,
)
from .view_expansion import expand_view
from .views.slide import Slide
from .views.view import View


@dataclass(frozen=True)
class VariableBuild:
    tree: ExpandedView
    current: Mapping[Variable[Any], Any]


class VariableEvaluation:
    """Deck-local state. The authored variable definitions hold no results."""

    def __init__(
        self, variables: tuple[Variable[Any], ...] = (), *, first_slide_number: int = 1
    ) -> None:
        self._variables = tuple(dict.fromkeys((slide_count, section_count, *variables)))
        self._current: dict[Variable[Any], Any] = {slide_count: first_slide_number - 1}
        self._section_total: int | None = None
        self._captured: dict[tuple[Variable[Any], str], Any] = {}

    def begin_slide(
        self,
        slide: Slide | None,
        section: SectionInfo | None = None,
        *,
        outline: DeckOutline | None = None,
    ) -> None:
        if slide is None:
            self._current[slide_count] += 1
            return
        for variable in self._variables:
            if variable is section_count and outline is not None and outline.sections:
                # An opener within an explicit section must not double-count it.
                self._section_total = len(outline.sections)
                self._current[variable] = section.number if section else None
                continue
            update = variable._on_slide
            if update is not None:
                previous = self._current.get(variable, variable.initial)
                self._current[variable] = update(previous, slide)

    def expand(
        self, view: View, context: Context, *, names: TypeNames | None = None
    ) -> VariableBuild:
        occurrences: list[Occurrence[Any]] = []
        tree = expand_view(view, context, occurrences=occurrences, names=names)
        for occurrence in occurrences:
            variable = occurrence.variable
            identity = variable, occurrence.key
            if identity not in self._captured:
                value = occurrence._transform(
                    self._current.get(variable, variable.initial)
                )
                self._captured[identity] = value
                self._current[variable] = value
        return VariableBuild(tree, self._current.copy())

    def resolve(
        self, build: VariableBuild, tree: ExpandedView | None = None
    ) -> ExpandedView:
        final = self._current
        if self._section_total is not None:
            final = {**final, section_count: self._section_total}
        values = _VariableValues(build.current, final, self._captured)
        assignment = _VARIABLE_VALUES.set(values)

        def resolve_node(node: ExpandedView) -> ExpandedView:
            if isinstance(node, ExpandedDeferred):
                environment = node.context.environment.with_token(
                    _VARIABLE_VALUES, assignment
                )
                return resolve_node(
                    node.resolve(replace(node.context, environment=environment))
                )
            if isinstance(node, ExpandedLayout) and node.alternatives:
                node = replace(
                    node,
                    alternatives=tuple(resolve_node(r) for r in node.alternatives),
                )
            if isinstance(node, ExpandedContainer) and node.children:
                children = tuple(resolve_node(child) for child in node.children)
                if any(old is not new for old, new in zip(node.children, children)):
                    return replace(node, _children=children)
            return node

        return resolve_node(build.tree if tree is None else tree)
