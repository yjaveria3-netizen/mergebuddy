"""Tests for mergebuddy.cli."""

from __future__ import annotations

import subprocess
from pathlib import Path

from typer.testing import CliRunner

from mergebuddy import git_utils
from mergebuddy.cli import app, resolve_conflicts
from mergebuddy.models import Conflict

runner = CliRunner()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        text=True,
        capture_output=True,
    )


def _init_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")


def _create_single_conflict_repo(repo: Path) -> Path:
    """Create a git repo with a merge conflict in greeting.txt."""
    _init_repo(repo)
    target = repo / "greeting.txt"
    target.write_text("header\nhello world\nfooter\n", encoding="utf-8", newline="")
    _git(repo, "add", "greeting.txt")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feature")
    target.write_text("header\nhello from feature\nfooter\n", encoding="utf-8", newline="")
    _git(repo, "add", "greeting.txt")
    _git(repo, "commit", "-m", "feature change")

    _git(repo, "checkout", "main")
    target.write_text("header\nhello from main\nfooter\n", encoding="utf-8", newline="")
    _git(repo, "add", "greeting.txt")
    _git(repo, "commit", "-m", "main change")

    merge_proc = subprocess.run(
        ["git", "merge", "feature"],
        cwd=str(repo),
        check=False,
        text=True,
        capture_output=True,
    )
    assert merge_proc.returncode != 0
    return target


def test_status_outside_git_repo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 1
    assert "Not inside a git repository" in result.output


def test_status_clean_repo(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "readme.txt").write_text("clean\n", encoding="utf-8", newline="")
    _git(repo, "add", "readme.txt")
    _git(repo, "commit", "-m", "init")

    monkeypatch.chdir(repo)
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "Nothing to resolve." in result.output


def test_status_reports_conflicted_files_and_counts(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    f = repo / "multi.txt"
    f.write_text("1\na\n2\n3\n4\n5\n6\nb\n7\n", encoding="utf-8", newline="")
    _git(repo, "add", "multi.txt")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "side")
    f.write_text("1\nside-a\n2\n3\n4\n5\n6\nside-b\n7\n", encoding="utf-8", newline="")
    _git(repo, "add", "multi.txt")
    _git(repo, "commit", "-m", "side")

    _git(repo, "checkout", "main")
    f.write_text("1\nmain-a\n2\n3\n4\n5\n6\nmain-b\n7\n", encoding="utf-8", newline="")
    _git(repo, "add", "multi.txt")
    _git(repo, "commit", "-m", "main")

    subprocess.run(["git", "merge", "side"], cwd=str(repo), check=False, capture_output=True)

    monkeypatch.chdir(repo)
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "multi.txt: 2 conflicts" in result.output


def test_default_command_resolves_real_git_conflict(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = _create_single_conflict_repo(repo)

    monkeypatch.chdir(repo)
    result = runner.invoke(app, [], input="o\ny\n")

    assert result.exit_code == 0
    assert "greeting.txt - Conflict 1 of 1 (line 2)" in result.output
    assert "HEAD" in result.output
    assert "feature" in result.output
    assert "[o] keep ours  [t] keep theirs  [b] keep both  [s] skip  [q] quit" in result.output
    assert "Stage this file with git add? [y/N]" in result.output
    assert "Summary: 1 resolved, 0 skipped." in result.output
    assert target.read_text(encoding="utf-8") == "header\nhello from main\nfooter\n"
    assert git_utils.conflicted_files(cwd=str(repo)) == []


def test_resolve_single_file_keeps_theirs_without_staging(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    a = repo / "a.txt"
    b = repo / "b.txt"
    a.write_text("base a\n", encoding="utf-8", newline="")
    b.write_text("base b\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "side")
    a.write_text("side a\n", encoding="utf-8", newline="")
    b.write_text("side b\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "side")

    _git(repo, "checkout", "main")
    a.write_text("main a\n", encoding="utf-8", newline="")
    b.write_text("main b\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main")

    subprocess.run(["git", "merge", "side"], cwd=str(repo), check=False, capture_output=True)

    monkeypatch.chdir(repo)
    result = runner.invoke(app, ["resolve", "a.txt"], input="t\nn\n")

    assert result.exit_code == 0
    assert a.read_text(encoding="utf-8") == "side a\n"
    assert "<<<<<<<" in b.read_text(encoding="utf-8")
    assert "a.txt" in git_utils.conflicted_files(cwd=str(repo))
    assert "Summary: 1 resolved, 0 skipped." in result.output


def test_resolve_conflicts_with_fake_chooser_both_skip_and_quit(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    initial = (
        "top\n"
        "<<<<<<< HEAD\n"
        "ours 1\n"
        "=======\n"
        "theirs 1\n"
        ">>>>>>> side\n"
        "mid\n"
        "<<<<<<< HEAD\n"
        "ours 2\n"
        "=======\n"
        "theirs 2\n"
        ">>>>>>> side\n"
        "end\n"
    )
    target.write_text(initial, encoding="utf-8", newline="")

    seen: list[tuple[str, int, int, int]] = []
    choices = iter(["b", "s"])
    staged_calls: list[str] = []

    def fake_chooser(path: str, conflict: Conflict, idx: int, total: int) -> str:
        seen.append((path, conflict.start_line, idx, total))
        return next(choices)

    def fake_stage(path: str) -> bool:
        staged_calls.append(path)
        return True

    summary = resolve_conflicts(
        targets=[("file.txt", str(target))],
        git_root=str(tmp_path),
        chooser=fake_chooser,
        stage_confirm=fake_stage,
    )

    assert summary.resolved == 1
    assert summary.skipped == 1
    assert summary.quit_early is False
    assert staged_calls == []
    assert seen == [("file.txt", 2, 1, 2), ("file.txt", 8, 2, 2)]

    updated = target.read_text(encoding="utf-8")
    assert updated == (
        "top\n"
        "ours 1\n"
        "theirs 1\n"
        "mid\n"
        "<<<<<<< HEAD\n"
        "ours 2\n"
        "=======\n"
        "theirs 2\n"
        ">>>>>>> side\n"
        "end\n"
    )

    # Choosing 'q' leaves the file untouched.
    quit_summary = resolve_conflicts(
        targets=[("file.txt", str(target))],
        git_root=str(tmp_path),
        chooser=lambda *_: "q",
        stage_confirm=fake_stage,
    )
    assert quit_summary.quit_early is True
    assert quit_summary.resolved == 0
    assert target.read_text(encoding="utf-8") == updated


def test_skips_binary_and_malformed_files_and_continues(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)

    bad = repo / "a_malformed.txt"
    binary = repo / "b_binary.bin"
    good = repo / "c_good.txt"

    bad.write_text("base\n", encoding="utf-8", newline="")
    binary.write_bytes(b"abc\x00def")
    good.write_text("base\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "side")
    bad.write_text("side\n", encoding="utf-8", newline="")
    binary.write_bytes(b"side\x00bin")
    good.write_text("side\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "side")

    _git(repo, "checkout", "main")
    bad.write_text("main\n", encoding="utf-8", newline="")
    binary.write_bytes(b"main\x00bin")
    good.write_text("main\n", encoding="utf-8", newline="")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main")

    subprocess.run(["git", "merge", "side"], cwd=str(repo), check=False, capture_output=True)

    # Force a_malformed.txt to have broken markers and b_binary.bin to remain binary on disk.
    bad.write_text("<<<<<<< HEAD\nunclosed\n", encoding="utf-8", newline="")
    binary.write_bytes(b"<<<<<<< HEAD\x00\n=======\n>>>>>>> side\n")

    monkeypatch.chdir(repo)
    result = runner.invoke(app, ["resolve"], input="o\ny\n")

    assert result.exit_code == 0
    assert "Skipping a_malformed.txt: malformed conflict markers" in result.output
    assert "Skipping b_binary.bin: binary file." in result.output
    assert good.read_text(encoding="utf-8") == "main\n"
    assert "Summary: 1 resolved, 0 skipped." in result.output
