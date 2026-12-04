"""Pure parser for git conflict markers."""

from __future__ import annotations

from enum import Enum, auto

from mergebuddy.models import Conflict, ParsedFile, Text


class ParseError(Exception):
    """Base error for mergebuddy parser failures."""


class BinaryFileError(ParseError):
    """Raised when a file appears to be binary (contains null bytes)."""


class FileDecodeError(ParseError):
    """Raised when a file cannot be decoded as UTF-8 text."""


class MalformedConflictError(ParseError):
    """Raised when conflict markers are malformed, unclosed, or out of order."""

    def __init__(self, message: str, line_number: int) -> None:
        super().__init__(f"Line {line_number}: {message}")
        self.line_number = line_number


class _State(Enum):
    NORMAL = auto()
    IN_OURS = auto()
    IN_BASE = auto()
    IN_THEIRS = auto()


def _split_lines_keepends(text: str) -> list[str]:
    """Split text on '\\n' only, preserving exact line endings ('\\n' or '\\r\\n')."""
    if not text:
        return []
    lines: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        idx = text.find("\n", start)
        if idx == -1:
            lines.append(text[start:])
            break
        lines.append(text[start : idx + 1])
        start = idx + 1
    return lines


def _strip_line_ending(line: str) -> str:
    """Strip a trailing '\\r\\n' or '\\n' without altering other whitespace or '\\r'."""
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith("\n"):
        return line[:-1]
    return line


def _match_labeled_marker(content: str, marker: str) -> str | None:
    """Match a 7-char marker followed by a space or end-of-line, returning its label."""
    if content == marker:
        return ""
    if content.startswith(marker + " "):
        return content[len(marker) + 1 :]
    return None


def parse_text(text: str, path: str = "") -> ParsedFile:
    """Parse git merge conflict markers from a string into a ParsedFile."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = _split_lines_keepends(text)

    state = _State.NORMAL
    parts: list[Text | Conflict] = []
    normal_lines: list[str] = []
    ours: list[str] = []
    base: list[str] | None = None
    theirs: list[str] = []
    ours_label = ""
    start_line = 0

    for line_num, line in enumerate(lines, start=1):
        content = _strip_line_ending(line)

        ours_match = _match_labeled_marker(content, "<<<<<<<")
        if ours_match is not None:
            if state is not _State.NORMAL:
                raise MalformedConflictError(
                    f"Unexpected '<<<<<<<' marker inside conflict started at line {start_line}",
                    line_num,
                )
            if normal_lines:
                parts.append(Text(lines=normal_lines))
                normal_lines = []
            state = _State.IN_OURS
            ours = []
            base = None
            theirs = []
            ours_label = ours_match
            start_line = line_num
            continue

        base_match = _match_labeled_marker(content, "|||||||")
        if base_match is not None:
            if state is not _State.IN_OURS:
                raise MalformedConflictError(
                    "Unexpected '|||||||' base marker outside 'ours' section",
                    line_num,
                )
            state = _State.IN_BASE
            base = []
            continue

        if content == "=======":
            if state not in (_State.IN_OURS, _State.IN_BASE):
                raise MalformedConflictError(
                    "Unexpected '=======' separator outside conflict",
                    line_num,
                )
            state = _State.IN_THEIRS
            continue

        theirs_match = _match_labeled_marker(content, ">>>>>>>")
        if theirs_match is not None:
            if state is not _State.IN_THEIRS:
                raise MalformedConflictError(
                    "Unexpected '>>>>>>>' end marker before '=======' separator",
                    line_num,
                )
            parts.append(
                Conflict(
                    ours=ours,
                    theirs=theirs,
                    base=base,
                    ours_label=ours_label,
                    theirs_label=theirs_match,
                    start_line=start_line,
                )
            )
            state = _State.NORMAL
            ours = []
            base = None
            theirs = []
            ours_label = ""
            start_line = 0
            continue

        if state is _State.NORMAL:
            normal_lines.append(line)
        elif state is _State.IN_OURS:
            ours.append(line)
        elif state is _State.IN_BASE:
            assert base is not None
            base.append(line)
        elif state is _State.IN_THEIRS:
            theirs.append(line)

    if state is not _State.NORMAL:
        raise MalformedConflictError(
            f"Unclosed conflict starting at line {start_line}: missing '>>>>>>>' marker",
            start_line,
        )

    if normal_lines:
        parts.append(Text(lines=normal_lines))

    return ParsedFile(path=path, parts=parts, newline=newline)


def parse_file(path: str) -> ParsedFile:
    """Read a UTF-8 text file with exact line endings and parse conflict markers."""
    path_str = str(path)
    try:
        with open(path_str, newline="", encoding="utf-8") as f:
            text = f.read()
    except UnicodeDecodeError as exc:
        raise FileDecodeError(
            f"Cannot decode '{path_str}' as UTF-8 text: {exc}"
        ) from exc

    if "\x00" in text:
        raise BinaryFileError(
            f"Cannot parse binary file '{path_str}': null byte detected"
        )

    return parse_text(text, path=path_str)


def has_conflicts(parsed: ParsedFile) -> bool:
    """Return True if the parsed file contains at least one Conflict."""
    return any(isinstance(part, Conflict) for part in parsed.parts)
