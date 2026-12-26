"""Independent changes to a matched placement."""

from enum import Enum


class ChangeKind(str, Enum):
    POSITION = "position"
    SIZE = "size"
    ROTATION = "rotation"
    PARENT = "parent"
    VISIBILITY = "visibility"
    BOUNDS = "bounds"
    VISIBLE_BOUNDS = "visible-bounds"
    FITTING_BOUNDS = "fitting-bounds"
    ROUTE = "route"
    ATTACHMENT = "attachment"
    TARGET = "target"
    ANCHOR = "anchor"
    VARIANT = "variant"
    ALTERNATIVES = "alternatives"
    FONT_SIZE = "font-size"
    FITTED_FONT_SIZE = "fitted-font-size"
    LOCAL_POSITION = "local-position"
    INHERITED_POSITION = "inherited-position"
