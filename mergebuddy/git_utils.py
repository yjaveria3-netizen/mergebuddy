"""Git repository helpers for finding and inspecting conflicted files."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def _run_git(
    args: list[str], cwd: str | None = None
) -> subprocess.CompletedProcess[str] | None:
    """Run a git command safely, returning None if git fails to launch or times out."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def is_git_repo(cwd: str | None = None) -> bool:
    """Return True if the target directory is inside a git working tree."""
    result = _run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd)
    return (
        result is not None
        and result.returncode == 0
        and result.stdout.strip() == "true"
    )


def repo_root(cwd: str | None = None) -> str | None:
    """Return the normalized path to the git repository root, or None."""
    result = _run_git(["rev-parse", "--show-toplevel"], cwd=cwd)
    if result is None or result.returncode != 0:
        return None
    root = result.stdout.strip()
    return os.path.normpath(root) if root else None


def conflicted_files(cwd: str | None = None) -> list[str]:
    """Return sorted conflicted file paths relative to the repository root."""
    root = repo_root(cwd=cwd)
    if root is None:
        return []
    result = _run_git(
        ["-c", "core.quotepath=false", "diff", "--name-only", "--diff-filter=U"],
        cwd=root,
    )
    if result is None or result.returncode != 0:
        return []
    return sorted(line for line in result.stdout.splitlines() if line)


def stage_file(path: str, cwd: str | None = None) -> bool:
    """Stage a file with git add, returning True on success."""
    path_str = os.fspath(path)
    if not path_str:
        return False

    target_cwd = cwd
    if target_cwd is None and not os.path.isabs(path_str) and not os.path.exists(path_str):
        root = repo_root()
        if root is not None:
            normalized_rel = path_str.replace("\\", "/")
            if os.path.exists(os.path.join(root, path_str)) or (
                normalized_rel in conflicted_files(cwd=root)
            ):
                target_cwd = root

    result = _run_git(["add", "--", path_str], cwd=target_cwd)
    return result is not None and result.returncode == 0


def current_operation(cwd: str | None = None) -> str:
    """Return active git state: 'merge', 'rebase', 'cherry-pick', or 'none'."""
    result = _run_git(["rev-parse", "--git-dir"], cwd=cwd)
    if result is None or result.returncode != 0:
        return "none"

    raw_git_dir = result.stdout.strip()
    if not raw_git_dir:
        return "none"

    git_dir = Path(raw_git_dir)
    if not git_dir.is_absolute():
        base = Path(cwd) if cwd is not None else Path.cwd()
        git_dir = base / git_dir

    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return "rebase"
    if (git_dir / "MERGE_HEAD").exists():
        return "merge"
    if (git_dir / "CHERRY_PICK_HEAD").exists():
        return "cherry-pick"
    return "none"
