"""Data models for parsed conflicts and resolutions."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Conflict:
    """A single git merge conflict block with original line endings preserved."""

    ours: list[str]
    theirs: list[str]
    base: list[str] | None
    ours_label: str
    theirs_label: str
    start_line: int
    base_label: str = field(default="", compare=False)
    end_newline: bool = field(default=True, compare=False)


@dataclass
class Text:
    """A contiguous block of non-conflicted lines with line endings preserved."""

    lines: list[str]


@dataclass
class ParsedFile:
    """Result of parsing a file for git merge conflict markers."""

    path: str
    parts: list[Text | Conflict]
    newline: str
