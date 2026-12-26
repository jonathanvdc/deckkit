"""Expand author views into an identity-preserving hierarchy ready for layout."""

from __future__ import annotations

from dataclasses import fields, is_dataclass, replace
from math import prod
from typing import TYPE_CHECKING, Any

from .effects import resolve_shadow
from .expanded_views import (
    ExpandedComponent,
    ExpandedLayout,
    ExpandedMetadata,
    ExpandedTable,
    ExpandedView,
)
from .identity import KeyScope, ScopedKey, ViewIdentity
from .layouts import PassthroughLayout
from .layouts.table import TableLayout
from .views import (
    CompositeView,
    Context,
    LayoutView,
    PrimitiveView,
    View,
    ViewThatFits,
)
from .views.build_animation import BuildAnimatedView, BuildSlot
from .views.modifier_views import Layered, ReservedSize
from .views.semantic.semantic_view import SemanticView

if TYPE_CHECKING:
    from .variables import Occurrence


def _layer_count(value: View | None) -> int:
    count = 0
    while isinstance(value, Layered) and not any(
        modifier[0] == "key" for modifier in value._modifiers
    ):
        count += 1
        value = value.children[0]
    return count


def expand_view(
    view: View,
    context: Context,
    *,
    occurrences: list[Occurrence[Any]] | None = None,
    root: ViewIdentity | None = None,
) -> ExpandedView:
    """Expand composite bodies, select theme styles and attach layout policies."""
    keys: dict[ScopedKey, ViewIdentity] = {}

    def record_occurrences(value: View) -> None:
        if occurrences is not None:
            occurrences.extend(
                modifier[1]
                for modifier in value._modifiers
                if modifier[0] == "variable_occurrence"
            )

    def record_authored_subtree(value: View) -> None:
        record_occurrences(value)
        if isinstance(value, LayoutView) and not isinstance(value, ViewThatFits):
            for child in value.children:
                if child is not None:
                    record_authored_subtree(child)
        elif isinstance(value, SemanticView) and is_dataclass(value):
            for item in fields(value):
                child = getattr(value, item.name)
                if isinstance(child, View):
                    record_authored_subtree(child)

    def visit(
        value: View,
        parent: ViewIdentity,
        slot: str | int,
        context: Context,
        key_scope: KeyScope,
        depth: int = 0,
        *,
        measuring: bool = False,
        scope_contents: bool = False,
        decoration_slot: tuple[ViewIdentity, str | int, int] | None = None,
    ) -> ExpandedView:
        if depth > 100:
            raise ValueError("Composite body recursion exceeds 100 levels")
        if isinstance(value, PrimitiveView):
            value = value._presentation()
        if not measuring:
            record_occurrences(value)
        modifiers = tuple(
            modifier
            for modifier in value._modifiers
            if modifier[0] != "variable_occurrence"
        )
        mods: dict[str, Any] = dict(modifiers)
        view_type = type(value)
        typename = view_type.__module__ + "." + view_type.__qualname__
        key: str | None = None
        content_slot = None
        if "key" in mods:
            key = mods["key"]
            reference = ScopedKey(key_scope, key)
            if reference in keys:
                raise ValueError(f"Duplicate key {key!r} in scope {key_scope.owner}")
            identity = key_scope.owner.keyed(key, view_type)
            keys[reference] = identity
        else:
            structural_parent, structural_slot, layers = decoration_slot or (
                parent,
                slot,
                0,
            )
            identity = structural_parent.child(structural_slot, view_type)
            if isinstance(value, Layered):
                # Number layers from the content outward so adding an outer
                # decoration preserves the content and existing inner layers.
                inner_layers = layers - 1 if layers else _layer_count(value.children[0])
                if inner_layers:
                    identity = identity.child(f"layer:{inner_layers}", view_type)
                content_slot = (structural_parent, structural_slot, inner_layers)
        environment = context.environment
        for modifier in modifiers:
            if modifier[0] == "tokens":
                environment = environment.with_tokens(modifier[1])
        local_context = replace(context, environment=environment)
        animation = mods.get("animation")
        transition = mods.get("transition")
        boundary = mods.get("boundary", False)
        metadata = ExpandedMetadata(
            identity,
            key,
            key_scope,
            modifiers,
            animation,
            transition,
            boundary,
            value._layout_flex,
            hidden=mods.get("hidden", False),
            flex_minimum=value._layout_flex_minimum,
            stretches_cross_axis=value._layout_stretches_cross_axis,
            opacity=prod(m[1] for m in value._modifiers if m[0] == "opacity"),
            shadow=resolve_shadow(mods.get("shadow"), environment),
            grouped=mods.get("grouped", False),
        )
        expanded: ExpandedView
        if isinstance(value, PrimitiveView):
            expanded = value.expand(local_context, metadata)
        elif isinstance(value, LayoutView):
            child_scope = (
                KeyScope(identity)
                if scope_contents or value._scope_children
                else key_scope
            )
            # Selection happens only once space is known, after variable
            # evaluation. Alternatives can read values but never advance them.
            choosing = isinstance(value, ViewThatFits)
            children = tuple(
                visit(
                    c,
                    identity,
                    i,
                    local_context,
                    KeyScope(identity.child(f"alternative:{i}", view_type))
                    if choosing
                    else child_scope,
                    depth + 1,
                    measuring=measuring or choosing,
                    scope_contents=value._scope_child_contents,
                    decoration_slot=content_slot if i == 0 else None,
                )
                for i, c in enumerate(value.children)
                if c is not None
            )

            def resolve_key(key: str) -> ViewIdentity:
                try:
                    return keys[ScopedKey(child_scope, key)]
                except KeyError:
                    raise ValueError(
                        f"Unknown key {key!r} in annotation scope {child_scope.owner}"
                    ) from None

            layout = value.resolve_layout(resolve_key)
            if isinstance(layout, TableLayout):
                expanded = ExpandedTable(metadata, layout, children)
            else:
                references: tuple[ExpandedView, ...] = ()
                if isinstance(value, ReservedSize):
                    # References may repeat the active keys. Give each a private
                    # scope and suppress variable updates throughout its subtree.
                    references = tuple(
                        visit(
                            reference,
                            identity,
                            f"reference:{i}",
                            local_context,
                            KeyScope(identity.child(f"reference:{i}", type(value))),
                            depth + 1,
                            measuring=True,
                        )
                        for i, reference in enumerate(value.spec.references)
                    )
                expanded = ExpandedLayout(
                    metadata, layout, children, value._expanded_spacing, references
                )
        elif isinstance(value, CompositeView):
            semantic: tuple[tuple[str, Any], ...] = ()
            if is_dataclass(value):
                semantic = tuple(
                    (f.name, getattr(value, f.name)) for f in fields(value)
                )

            def record_authored_slots() -> None:
                # Recipes may rearrange or omit directly authored view slots.
                for _, child in semantic:
                    if isinstance(child, View):
                        record_authored_subtree(child)

            if (
                not measuring
                and occurrences is not None
                and isinstance(value, SemanticView)
            ):
                body = value._resolve_body(
                    local_context, on_theme_override=record_authored_slots
                )
            else:
                body = value._resolve_body(local_context)
            if not isinstance(body, View):
                raise TypeError(f"{typename}.body() must return a View")
            animated = value if isinstance(value, BuildAnimatedView) else None
            expanded = ExpandedComponent(
                metadata,
                PassthroughLayout(),
                (
                    visit(
                        body,
                        identity,
                        "body",
                        local_context,
                        KeyScope(identity),
                        depth + 1,
                        measuring=measuring,
                    ),
                ),
                typename,
                semantic,
                animated.build_state(local_context) if animated is not None else None,
                animated.animate_build if animated is not None else None,
                local_context
                if animated is not None or isinstance(value, BuildSlot)
                else None,
            )
        else:
            raise TypeError(
                f"Unsupported view type: {typename}; inherit CompositeView for body-based composition or LayoutView for custom layout"
            )
        return expanded

    parent = ViewIdentity.root("slide") if root is None else root
    return visit(view, parent, 0, context, KeyScope(parent))
