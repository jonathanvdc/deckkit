"""Write the PowerPoint section extension after assigning slide IDs.

MS-PPTX 3.3, https://learn.microsoft.com/openspecs/office_standards/ms-pptx/5bd8a237-8753-4d05-b757-c5e84e5d1ba6
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, uuid5

from ..structure import DeckOutline, section_runs

if TYPE_CHECKING:
    from pptx.presentation import Presentation

_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
_EXTENSION = "{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"


def write_sections(prs: Presentation, outline: DeckOutline) -> None:
    """PowerPoint requires contiguous groups covering the whole presentation."""
    if not outline.sections:
        return
    from lxml.etree import SubElement
    from pptx.oxml.ns import qn

    root = prs._element
    extensions = root.find(qn("p:extLst"))
    if extensions is None:
        extensions = SubElement(root, qn("p:extLst"))
    extension = SubElement(extensions, qn("p:ext"), uri=_EXTENSION)
    sections = SubElement(extension, f"{{{_P14}}}sectionLst", nsmap={"p14": _P14})
    ids = tuple(slide.slide_id for slide in prs.slides)
    for index, (section, locations) in enumerate(section_runs(outline.locations), 1):
        title = section.title if section else "Unsectioned"
        identity = f"key/{section.key}" if section and section.key else f"index/{index}"
        guid = uuid5(NAMESPACE_URL, "urn:deckkit:section:" + identity)
        with locations[0].context():
            element = SubElement(
                sections,
                f"{{{_P14}}}section",
                name=title,
                id="{" + str(guid).upper() + "}",
            )
            slides = SubElement(element, f"{{{_P14}}}sldIdLst")
            for location in locations:
                SubElement(slides, f"{{{_P14}}}sldId", id=str(ids[location.number - 1]))
