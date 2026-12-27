"""Validate authored metadata shared by SVG and DrawingML."""

import re

# XML 1.0 Char, excluding tabs, line feeds and carriage returns from the controls.
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def xml_label(value: str) -> str:
    """Remove non-XML characters from generated labels such as arbitrary keys."""
    return _INVALID.sub(" ", value)


def require_xml_text(value: str, label: str) -> None:
    if _INVALID.search(value):
        raise ValueError(f"{label} contains an invalid XML character")
