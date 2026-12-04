"""Tests for mergebuddy.git_utils."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from mergebuddy import git_utils


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        text=True,
        capture_output=True,
    )


def _create_conflicted_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    sub = repo / "sub"
    sub.mkdir()
    (sub / "b.txt").write_text("base b\n", encoding="utf-8")
    (repo / "a.txt").write_text("base a\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "side")
    (sub / "b.txt").write_text("side b\n", encoding="utf-8")
    (repo / "a.txt").write_text("side a\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "side")

    _git(repo, "checkout", "main")
    (sub / "b.txt").write_text("main b\n", encoding="utf-8")
    (repo / "a.txt").write_text("main a\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main")

    # Expect conflict (non-zero exit code)
    subprocess.run(
        ["git", "merge", "side"],
        cwd=str(repo),
        check=False,
        text=True,
        capture_output=True,
    )


def test_non_git_directory(tmp_path: Path) -> None:
    cwd = str(tmp_path)
    assert git_utils.is_git_repo(cwd=cwd) is False
    assert git_utils.repo_root(cwd=cwd) is None
    assert git_utils.conflicted_files(cwd=cwd) == []
    assert git_utils.stage_file("missing.txt", cwd=cwd) is False
    assert git_utils.current_operation(cwd=cwd) == "none"


def test_conflicted_repo_workflow_from_subdir(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _create_conflicted_repo(repo)

    subdir = str(repo / "sub")
    assert git_utils.is_git_repo(cwd=subdir) is True
    assert git_utils.repo_root(cwd=subdir) == os.path.normpath(str(repo))
    assert git_utils.current_operation(cwd=subdir) == "merge"
    assert git_utils.conflicted_files(cwd=subdir) == ["a.txt", "sub/b.txt"]

    (repo / "a.txt").write_text("resolved a\n", encoding="utf-8")
    assert git_utils.stage_file("a.txt", cwd=str(repo)) is True
    assert git_utils.conflicted_files(cwd=subdir) == ["sub/b.txt"]


def test_current_operation_rebase_and_cherry_pick(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    assert git_utils.current_operation(cwd=str(repo)) == "none"

    git_dir = repo / ".git"
    (git_dir / "CHERRY_PICK_HEAD").write_text("deadbeef\n", encoding="utf-8")
    assert git_utils.current_operation(cwd=str(repo)) == "cherry-pick"
    (git_dir / "CHERRY_PICK_HEAD").unlink()

    (git_dir / "rebase-merge").mkdir()
    assert git_utils.current_operation(cwd=str(repo)) == "rebase"
    (git_dir / "rebase-merge").rmdir()

    (git_dir / "rebase-apply").mkdir()
    assert git_utils.current_operation(cwd=str(repo)) == "rebase"


def test_git_missing_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing_git(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("git not found")

    monkeypatch.setattr(subprocess, "run", missing_git)
    assert git_utils.is_git_repo() is False
    assert git_utils.repo_root() is None
    assert git_utils.conflicted_files() == []
    assert git_utils.stage_file("file.txt") is False
    assert git_utils.current_operation() == "none"


def test_conflicted_files_with_spaces_and_unicode(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    special = repo / "dir with spaces" / "caf\u00e9 file.txt"
    special.parent.mkdir()
    special.write_text("base\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "side")
    special.write_text("side\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "side")

    _git(repo, "checkout", "main")
    special.write_text("main\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main")

    subprocess.run(["git", "merge", "side"], cwd=str(repo), check=False, capture_output=True)
    assert git_utils.conflicted_files(cwd=str(repo)) == ["dir with spaces/caf\u00e9 file.txt"]


def test_stage_file_empty_path_and_deleted_conflict_from_subdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _create_conflicted_repo(repo)

    assert git_utils.stage_file("", cwd=str(repo)) is False

    # Delete root-level conflicted file while cwd is a subdirectory.
    (repo / "a.txt").unlink()
    monkeypatch.chdir(repo / "sub")
    assert git_utils.stage_file("a.txt") is True
    assert git_utils.conflicted_files() == ["sub/b.txt"]


def test_current_operation_rebase_precedence_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    git_dir = repo / ".git"
    (git_dir / "MERGE_HEAD").write_text("deadbeef\n", encoding="utf-8")
    (git_dir / "rebase-merge").mkdir()
    assert git_utils.current_operation(cwd=str(repo)) == "rebase"

    def timeout_git(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=30)

    monkeypatch.setattr(subprocess, "run", timeout_git)
    assert git_utils.is_git_repo() is False
    assert git_utils.current_operation() == "none"
