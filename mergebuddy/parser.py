"""Pure parser for git conflict markers."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from enum import Enum, auto
from typing import TextIO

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


def _iter_lines_keepends(text: str) -> Iterator[str]:
    """Yield lines split strictly on '\\n', preserving '\\r\\n' and '\\n'."""
    if not text:
        return
    start = 0
    length = len(text)
    while start < length:
        idx = text.find("\n", start)
        if idx == -1:
            yield text[start:]
            break
        yield text[start : idx + 1]
        start = idx + 1


def _iter_file_lines(file_obj: TextIO, chunk_size: int = 65536) -> Iterator[str]:
    """Stream lines from an open text file split strictly on '\\n'."""
    buf = ""
    while True:
        chunk = file_obj.read(chunk_size)
        if not chunk:
            break
        buf += chunk
        start = 0
        while True:
            idx = buf.find("\n", start)
            if idx == -1:
                buf = buf[start:]
                break
            yield buf[start : idx + 1]
            start = idx + 1
    if buf:
        yield buf


def _contains_null_byte(path_str: str, chunk_size: int = 65536) -> bool:
    """Return True if a file contains any null byte, reading in binary chunks."""
    with open(path_str, "rb") as raw_file:
        while True:
            chunk = raw_file.read(chunk_size)
            if not chunk:
                return False
            if b"\x00" in chunk:
                return True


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


def _parse_lines(lines: Iterable[str], path: str = "") -> ParsedFile:
    """Run the conflict state machine over an iterable of lines with endings."""
    has_crlf = False
    state = _State.NORMAL
    parts: list[Text | Conflict] = []
    normal_lines: list[str] = []
    ours: list[str] = []
    base: list[str] | None = None
    theirs: list[str] = []
    ours_label = ""
    base_label = ""
    start_line = 0

    for line_num, line in enumerate(lines, start=1):
        if not has_crlf and line.endswith("\r\n"):
            has_crlf = True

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
            base_label = ""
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
            base_label = base_match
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
                    base_label=base_label,
                    end_newline=line.endswith(("\n", "\r\n")),
                )
            )
            state = _State.NORMAL
            ours = []
            base = None
            theirs = []
            ours_label = ""
            base_label = ""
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

    return ParsedFile(
        path=path,
        parts=parts,
        newline="\r\n" if has_crlf else "\n",
    )


def parse_text(text: str, path: str = "") -> ParsedFile:
    """Parse git merge conflict markers from a string into a ParsedFile."""
    return _parse_lines(_iter_lines_keepends(text), path=path)


def parse_file(path: str) -> ParsedFile:
    """Read a UTF-8 text file with exact line endings and parse conflict markers."""
    path_str = str(path)
    if _contains_null_byte(path_str):
        raise BinaryFileError(
            f"Cannot parse binary file '{path_str}': null byte detected"
        )

    try:
        with open(path_str, newline="", encoding="utf-8") as f:
            return _parse_lines(_iter_file_lines(f), path=path_str)
    except UnicodeDecodeError as exc:
        raise FileDecodeError(
            f"Cannot decode '{path_str}' as UTF-8 text: {exc}"
        ) from exc


def has_conflicts(parsed: ParsedFile) -> bool:
    """Return True if the parsed file contains at least one Conflict."""
    return any(isinstance(part, Conflict) for part in parsed.parts)
