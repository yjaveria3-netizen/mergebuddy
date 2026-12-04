"""Tests for mergebuddy.parser and mergebuddy.models."""

from __future__ import annotations

from pathlib import Path

import pytest

from mergebuddy.models import Conflict, ParsedFile, Text
from mergebuddy.parser import (
    BinaryFileError,
    FileDecodeError,
    MalformedConflictError,
    has_conflicts,
    parse_file,
    parse_text,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _fixture_path(name: str) -> str:
    return str(FIXTURES_DIR / name)


def _join_text_parts(parsed: ParsedFile) -> str:
    parts: list[str] = []
    for part in parsed.parts:
        assert isinstance(part, Text)
        parts.extend(part.lines)
    return "".join(parts)


def test_simple_fixture() -> None:
    parsed = parse_file(_fixture_path("simple.txt"))
    assert parsed.newline == "\n"
    assert has_conflicts(parsed) is True
    assert len(parsed.parts) == 3

    before, conflict, after = parsed.parts
    assert before == Text(lines=["line 1\n"])
    assert conflict == Conflict(
        ours=["our change\n"],
        theirs=["their change\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="feature",
        start_line=2,
    )
    assert after == Text(lines=["line 2\n"])


def test_multiple_fixture() -> None:
    parsed = parse_file(_fixture_path("multiple.txt"))
    assert parsed.newline == "\n"
    assert has_conflicts(parsed) is True

    conflicts = [p for p in parsed.parts if isinstance(p, Conflict)]
    texts = [p for p in parsed.parts if isinstance(p, Text)]

    assert len(conflicts) == 3
    assert len(texts) == 4

    assert texts[0] == Text(lines=["header line\n"])
    assert texts[1] == Text(lines=["middle text 1\n", "middle text 2\n"])
    assert texts[2] == Text(lines=["between 2 and 3\n"])
    assert texts[3] == Text(lines=["footer line\n"])

    assert conflicts[0] == Conflict(
        ours=["ours 1\n"],
        theirs=["theirs 1\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="branch-a",
        start_line=2,
    )
    assert conflicts[1] == Conflict(
        ours=["ours 2a\n", "ours 2b\n"],
        theirs=["theirs 2\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="branch-b",
        start_line=9,
    )
    assert conflicts[2] == Conflict(
        ours=["ours 3\n"],
        theirs=["theirs 3a\n", "theirs 3b\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="branch-c",
        start_line=16,
    )


def test_diff3_fixture() -> None:
    parsed = parse_file(_fixture_path("diff3.txt"))
    assert parsed.newline == "\n"
    assert has_conflicts(parsed) is True
    assert len(parsed.parts) == 3

    before, conflict, after = parsed.parts
    assert before == Text(lines=["before\n"])
    assert conflict == Conflict(
        ours=["our version\n"],
        theirs=["their version\n"],
        base=["base version\n"],
        ours_label="HEAD",
        theirs_label="incoming",
        start_line=2,
    )
    assert after == Text(lines=["after\n"])


def test_crlf_fixture_preserves_windows_line_endings() -> None:
    path = _fixture_path("crlf.txt")
    with open(path, newline="", encoding="utf-8") as f:
        raw = f.read()
    assert "\r\n" in raw

    parsed = parse_file(path)
    assert parsed.newline == "\r\n"
    assert has_conflicts(parsed) is True
    assert len(parsed.parts) == 3

    before, conflict, after = parsed.parts
    assert before == Text(lines=["alpha\r\n"])
    assert conflict == Conflict(
        ours=["ours crlf\r\n"],
        theirs=["theirs crlf\r\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="feature/win",
        start_line=2,
    )
    assert after == Text(lines=["omega\r\n"])


def test_malformed_fixture_raises_with_line_number() -> None:
    with pytest.raises(MalformedConflictError) as exc_info:
        parse_file(_fixture_path("malformed.txt"))
    assert exc_info.value.line_number == 2
    assert "2" in str(exc_info.value)


def test_no_conflict_fixture_round_trip() -> None:
    path = _fixture_path("no_conflict.txt")
    with open(path, newline="", encoding="utf-8") as f:
        original = f.read()

    parsed = parse_file(path)
    assert parsed.path == path
    assert parsed.newline == "\n"
    assert has_conflicts(parsed) is False
    assert len(parsed.parts) == 1
    assert _join_text_parts(parsed) == original


def test_marker_in_text_fixture_round_trip() -> None:
    path = _fixture_path("marker_in_text.txt")
    with open(path, newline="", encoding="utf-8") as f:
        original = f.read()

    parsed = parse_file(path)
    assert has_conflicts(parsed) is False
    assert len(parsed.parts) == 1
    assert _join_text_parts(parsed) == original


def test_empty_input() -> None:
    parsed = parse_text("", path="empty.txt")
    assert parsed == ParsedFile(path="empty.txt", parts=[], newline="\n")
    assert has_conflicts(parsed) is False
    assert _join_text_parts(parsed) == ""


def test_round_trip_crlf_without_conflicts_and_no_final_newline() -> None:
    original = "first\r\nsecond\x0cstill_second\r\nlast_without_newline"
    parsed = parse_text(original)
    assert parsed.newline == "\r\n"
    assert has_conflicts(parsed) is False
    assert len(parsed.parts) == 1
    assert _join_text_parts(parsed) == original


def test_adjacent_conflicts_without_text_between() -> None:
    text = (
        "<<<<<<< a\n1\n=======\n2\n>>>>>>> b\n"
        "<<<<<<< c\n3\n=======\n4\n>>>>>>> d"
    )
    parsed = parse_text(text)
    assert len(parsed.parts) == 2
    assert all(isinstance(p, Conflict) for p in parsed.parts)
    assert parsed.parts[0] == Conflict(
        ours=["1\n"],
        theirs=["2\n"],
        base=None,
        ours_label="a",
        theirs_label="b",
        start_line=1,
    )
    assert parsed.parts[1] == Conflict(
        ours=["3\n"],
        theirs=["4\n"],
        base=None,
        ours_label="c",
        theirs_label="d",
        start_line=6,
    )


def test_bare_markers_and_empty_sections() -> None:
    text = "<<<<<<<\n|||||||\n=======\n>>>>>>>\n"
    parsed = parse_text(text)
    assert parsed.parts == [
        Conflict(
            ours=[],
            theirs=[],
            base=[],
            ours_label="",
            theirs_label="",
            start_line=1,
        )
    ]


@pytest.mark.parametrize(
    ("bad_text", "expected_line"),
    [
        ("=======\n", 1),
        (">>>>>>> branch\n", 1),
        ("||||||| base\n", 1),
        ("<<<<<<< a\n<<<<<<< b\n=======\n>>>>>>> c\n", 2),
        ("<<<<<<< a\n=======\n||||||| base\n>>>>>>> b\n", 3),
        ("<<<<<<< a\n=======\n=======\n>>>>>>> b\n", 3),
        ("<<<<<<< a\n>>>>>>> b\n", 2),
        ("<<<<<<< a\n||||||| b\n>>>>>>> c\n", 3),
    ],
)
def test_malformed_marker_ordering_raises(bad_text: str, expected_line: int) -> None:
    with pytest.raises(MalformedConflictError) as exc_info:
        parse_text(bad_text)
    assert exc_info.value.line_number == expected_line
    assert str(expected_line) in str(exc_info.value)


def test_parse_file_rejects_binary_null_bytes(tmp_path: Path) -> None:
    binary_file = tmp_path / "binary.bin"
    binary_file.write_bytes(b"hello\x00world\n")

    with pytest.raises(BinaryFileError):
        parse_file(str(binary_file))


def test_parse_file_rejects_invalid_utf8(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "latin1.txt"
    bad_utf8.write_bytes(b"caf\xe9\n")

    with pytest.raises(FileDecodeError):
        parse_file(str(bad_utf8))


def test_parse_file_empty_file(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.txt"
    empty_file.write_bytes(b"")

    parsed = parse_file(str(empty_file))
    assert parsed == ParsedFile(path=str(empty_file), parts=[], newline="\n")
    assert has_conflicts(parsed) is False


def test_parse_file_binary_with_invalid_utf8_raises_binary_error(tmp_path: Path) -> None:
    png_like = tmp_path / "image.png"
    png_like.write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\x00\x00IHDR")

    with pytest.raises(BinaryFileError):
        parse_file(str(png_like))


def test_parse_file_huge_file_and_crlf_across_chunk_boundary(tmp_path: Path) -> None:
    huge = tmp_path / "huge.txt"
    # Craft prefix so a '\r\n' straddles the 65536-byte read chunk boundary.
    line_payload = "x" * 62 + "\r\n"  # 64 bytes per line
    prefix = (line_payload * 1023) + ("y" * 63) + "\r\n"
    assert prefix.encode("utf-8")[65535:65537] == b"\r\n"

    extra_lines = "z\r\n" * 50000
    conflict_block = "<<<<<<< HEAD\r\nours\r\n=======\r\ntheirs\r\n>>>>>>> side\r\n"
    full_text = prefix + extra_lines + conflict_block
    huge.write_bytes(full_text.encode("utf-8"))

    parsed = parse_file(str(huge))
    assert parsed.newline == "\r\n"
    assert has_conflicts(parsed) is True
    assert len(parsed.parts) == 2
    assert isinstance(parsed.parts[0], Text)
    assert len(parsed.parts[0].lines) == 1024 + 50000
    assert parsed.parts[0].lines[1023] == ("y" * 63) + "\r\n"
    assert parsed.parts[1] == Conflict(
        ours=["ours\r\n"],
        theirs=["theirs\r\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="side",
        start_line=1024 + 50000 + 1,
    )


def test_parse_file_windows_path_with_spaces(tmp_path: Path) -> None:
    sub = tmp_path / "folder with spaces"
    sub.mkdir()
    target = sub / "my file.txt"
    target.write_bytes(b"<<<<<<< a\n1\n=======\n2\n>>>>>>> b\n")

    win_path = f"{sub}\\my file.txt"
    parsed = parse_file(win_path)
    assert parsed.path == win_path
    assert has_conflicts(parsed) is True
