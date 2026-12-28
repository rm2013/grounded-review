"""Helpers for turning a match position into a literal source span."""
from __future__ import annotations

import re

HEADING_RE = re.compile(
    r"^(?:Section\s+\d+\.\d+[^\n]*|Article\s+[IVX]+[^\n]*|Summary Table[^\n]*|"
    r"Schedule\s+\d+[^\n]*|Exhibit\s+[A-Z][^\n]*)$",
    re.MULTILINE,
)


def excerpt_line(document: str, position: int) -> str:
    start = document.rfind("\n", 0, position) + 1
    end = document.find("\n", position)
    if end == -1:
        end = len(document)
    return document[start:end].strip()


def section_for(document: str, position: int) -> str:
    line_start = document.rfind("\n", 0, position) + 1
    section = "Preamble"
    for match in HEADING_RE.finditer(document):
        if match.start() <= line_start:
            section = match.group(0).strip()
        else:
            break
    return section
