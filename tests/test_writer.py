"""Tests for mergebuddy.writer."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from mergebuddy.models import Conflict
from mergebuddy.parser import parse_file, parse_text
from mergebuddy.writer import keep_both, keep_ours, keep_theirs, render, write_atomic

FIXTURES_DIR = Path(__file__).parent / "fixtures"

VALID_FIXTURES = [
    "simple.txt",
    "multiple.txt",
    "diff3.txt",
    "crlf.txt",
    "no_conflict.txt",
    "marker_in_text.txt",
]


@pytest.mark.parametrize("fixture_name", VALID_FIXTURES)
def test_round_trip_unresolved_matches_original_bytes(fixture_name: str) -> None:
    path = FIXTURES_DIR / fixture_name
    original_bytes = path.read_bytes()
    original_text = original_bytes.decode("utf-8")

    parsed = parse_file(str(path))
    rendered = render(parsed, {})

    assert rendered == original_text
    assert rendered.encode("utf-8") == original_bytes


def test_resolve_with_ours_theirs_and_both() -> None:
    parsed = parse_file(str(FIXTURES_DIR / "simple.txt"))
    conflict = next(p for p in parsed.parts if isinstance(p, Conflict))

    assert render(parsed, {0: keep_ours(conflict)}) == (
        "line 1\nour change\nline 2\n"
    )
    assert render(parsed, {0: keep_theirs(conflict)}) == (
        "line 1\ntheir change\nline 2\n"
    )
    assert render(parsed, {0: keep_both(conflict)}) == (
        "line 1\nour change\ntheir change\nline 2\n"
    )


def test_keep_both_adds_newline_when_first_block_lacks_line_ending() -> None:
    lf_conflict = Conflict(
        ours=["first"],
        theirs=["second\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="feat",
        start_line=1,
    )
    assert keep_both(lf_conflict) == ["first\n", "second\n"]

    crlf_conflict = Conflict(
        ours=["first"],
        theirs=["second\r\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="feat",
        start_line=1,
    )
    assert keep_both(crlf_conflict) == ["first\r\n", "second\r\n"]
    assert keep_both(lf_conflict, "\r\n") == ["first\r\n", "second\n"]


def test_mixed_resolutions_keep_unresolved_markers() -> None:
    parsed = parse_file(str(FIXTURES_DIR / "multiple.txt"))
    conflicts = [p for p in parsed.parts if isinstance(p, Conflict)]

    rendered = render(
        parsed,
        {
            0: keep_ours(conflicts[0]),
            2: keep_both(conflicts[2]),
        },
    )

    expected = (
        "header line\n"
        "ours 1\n"
        "middle text 1\n"
        "middle text 2\n"
        "<<<<<<< HEAD\n"
        "ours 2a\n"
        "ours 2b\n"
        "=======\n"
        "theirs 2\n"
        ">>>>>>> branch-b\n"
        "between 2 and 3\n"
        "ours 3\n"
        "theirs 3a\n"
        "theirs 3b\n"
        "footer line\n"
    )
    assert rendered == expected


def test_crlf_resolution_preserves_crlf() -> None:
    parsed = parse_file(str(FIXTURES_DIR / "crlf.txt"))
    conflict = next(p for p in parsed.parts if isinstance(p, Conflict))

    rendered = render(parsed, {0: keep_both(conflict)})
    assert rendered == "alpha\r\nours crlf\r\ntheirs crlf\r\nomega\r\n"


def test_write_atomic_writes_exact_bytes_and_preserves_mode(tmp_path: Path) -> None:
    target = tmp_path / "sample.txt"
    target.write_bytes(b"old\r\n")
    original_mode = stat.S_IMODE(os.stat(target).st_mode)

    new_content = "new line 1\r\nnew line 2\r\n"
    write_atomic(str(target), new_content)

    assert target.read_bytes() == new_content.encode("utf-8")
    assert stat.S_IMODE(os.stat(target).st_mode) == original_mode
    assert [p.name for p in tmp_path.iterdir()] == ["sample.txt"]


def test_write_atomic_creates_new_file_and_cleans_up_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "fresh.txt"
    write_atomic(str(target), "hello\n")
    assert target.read_bytes() == b"hello\n"

    def fail_replace(src: str, dst: str) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        write_atomic(str(target), "should not land\n")

    assert target.read_bytes() == b"hello\n"
    assert [p.name for p in tmp_path.iterdir()] == ["fresh.txt"]


def test_render_empty_parsed_file() -> None:
    parsed = parse_text("")
    assert render(parsed, {}) == ""


def test_round_trip_conflict_at_eof_without_trailing_newline() -> None:
    original = "<<<<<<< a\nx\n=======\ny\n>>>>>>> b"
    parsed = parse_text(original)
    assert render(parsed, {}) == original


def test_resolve_diff3_and_empty_resolution() -> None:
    parsed = parse_file(str(FIXTURES_DIR / "diff3.txt"))
    conflict = next(p for p in parsed.parts if isinstance(p, Conflict))

    assert render(parsed, {0: keep_ours(conflict)}) == "before\nour version\nafter\n"
    assert render(parsed, {0: []}) == "before\nafter\n"


def test_crlf_diff3_round_trip_and_resolution() -> None:
    original = (
        "top\r\n"
        "<<<<<<< HEAD\r\n"
        "ours\r\n"
        "||||||| base\r\n"
        "orig\r\n"
        "=======\r\n"
        "theirs\r\n"
        ">>>>>>> feat\r\n"
        "bottom\r\n"
    )
    parsed = parse_text(original)
    assert render(parsed, {}) == original
    conflict = next(p for p in parsed.parts if isinstance(p, Conflict))
    assert render(parsed, {0: keep_both(conflict)}) == (
        "top\r\nours\r\ntheirs\r\nbottom\r\n"
    )


def test_keep_helpers_do_not_mutate_conflict() -> None:
    conflict = Conflict(
        ours=["a\n"],
        theirs=["b\n"],
        base=None,
        ours_label="HEAD",
        theirs_label="feat",
        start_line=1,
    )
    ours_copy = keep_ours(conflict)
    theirs_copy = keep_theirs(conflict)
    both_copy = keep_both(conflict)
    ours_copy.append("mutated\n")
    theirs_copy.append("mutated\n")
    both_copy.clear()

    assert conflict.ours == ["a\n"]
    assert conflict.theirs == ["b\n"]


def test_write_atomic_rejects_empty_path_and_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        write_atomic("", "data\n")

    with pytest.raises(IsADirectoryError):
        write_atomic(str(tmp_path), "data\n")


def test_write_atomic_windows_path_with_spaces_and_unicode(tmp_path: Path) -> None:
    sub = tmp_path / "dir with spaces"
    sub.mkdir()
    win_target = f"{sub}\\output.txt"
    content = "caf\u00e9 \U0001f680\r\n"

    write_atomic(win_target, content)
    assert (sub / "output.txt").read_bytes() == content.encode("utf-8")
