"""CLI entry point for mergebuddy."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import typer

from mergebuddy.git_utils import conflicted_files, repo_root, stage_file
from mergebuddy.models import Conflict, ParsedFile
from mergebuddy.parser import (
    BinaryFileError,
    FileDecodeError,
    MalformedConflictError,
    parse_file,
)
from mergebuddy.writer import keep_both, keep_ours, keep_theirs, render, write_atomic

app = typer.Typer(help="Resolve git merge conflicts safely in plain English.")

Chooser = Callable[[str, Conflict, int, int], str]
StageConfirm = Callable[[str], bool]

_VALID_CHOICES = {"o", "t", "b", "s", "q"}


@dataclass
class ResolveSummary:
    """Counts from a conflict resolution run."""

    resolved: int = 0
    skipped: int = 0
    files_skipped: int = 0
    quit_early: bool = False


def _count_conflicts(parsed: ParsedFile) -> int:
    """Return the number of conflict blocks in a parsed file."""
    return sum(1 for part in parsed.parts if isinstance(part, Conflict))


def _format_lines(lines: list[str]) -> list[str]:
    """Strip trailing line endings for clean terminal display."""
    if not lines:
        return ["(empty)"]
    return [line.rstrip("\r\n") for line in lines]


def _display_conflict(
    display_path: str,
    conflict: Conflict,
    index: int,
    total: int,
) -> None:
    """Print a single conflict block with labels and action prompt."""
    ours_label = conflict.ours_label or "ours"
    theirs_label = conflict.theirs_label or "theirs"

    typer.echo("")
    typer.echo(
        f"{display_path} - Conflict {index} of {total} (line {conflict.start_line})"
    )
    typer.echo(f"--- {ours_label} ---")
    for line in _format_lines(conflict.ours):
        typer.echo(f"  {line}")
    typer.echo(f"--- {theirs_label} ---")
    for line in _format_lines(conflict.theirs):
        typer.echo(f"  {line}")
    typer.echo("[o] keep ours  [t] keep theirs  [b] keep both  [s] skip  [q] quit")


def _default_chooser(
    display_path: str,
    conflict: Conflict,
    index: int,
    total: int,
) -> str:
    """Prompt the user via Typer for a conflict resolution choice."""
    while True:
        try:
            raw = typer.prompt("Choice [o/t/b/s/q]", show_default=False)
        except typer.Abort:
            return "q"
        choice = raw.strip().lower()
        if choice in _VALID_CHOICES:
            return choice
        typer.echo("Invalid choice. Please enter o, t, b, s, or q.")


def _default_stage_confirm(display_path: str) -> bool:
    """Ask the user whether to stage a resolved file with git add."""
    try:
        return typer.confirm("Stage this file with git add?", default=False)
    except typer.Abort:
        return False


def _try_parse_file(display_path: str, disk_path: str) -> ParsedFile | None:
    """Parse a file, echoing a friendly skip message on binary or malformed input."""
    if not os.path.isfile(disk_path):
        typer.echo(f"Skipping {display_path}: file not found on disk.")
        return None
    try:
        return parse_file(disk_path)
    except BinaryFileError:
        typer.echo(f"Skipping {display_path}: binary file.")
    except FileDecodeError:
        typer.echo(f"Skipping {display_path}: not valid UTF-8 text.")
    except MalformedConflictError as exc:
        typer.echo(f"Skipping {display_path}: malformed conflict markers ({exc}).")
    except OSError as exc:
        typer.echo(f"Skipping {display_path}: {exc}")
    return None


def _resolve_single_file(
    display_path: str,
    disk_path: str,
    git_root: str | None,
    chooser: Chooser,
    stage_confirm: StageConfirm,
) -> tuple[int, int, bool, bool]:
    """Resolve all conflicts in one file.

    Returns (resolved_count, skipped_count, file_skipped, quit_early).
    """
    parsed = _try_parse_file(display_path, disk_path)
    if parsed is None:
        return 0, 0, True, False

    conflicts = [part for part in parsed.parts if isinstance(part, Conflict)]
    total = len(conflicts)
    if total == 0:
        typer.echo(f"No conflicts found in {display_path}.")
        return 0, 0, False, False

    resolutions: dict[int, list[str]] = {}
    file_resolved = 0
    file_skipped = 0

    for idx, conflict in enumerate(conflicts):
        _display_conflict(display_path, conflict, idx + 1, total)
        choice = chooser(display_path, conflict, idx + 1, total).strip().lower()

        if choice == "q":
            typer.echo("Quit requested. Leaving remaining changes in this file untouched.")
            return 0, 0, False, True
        if choice == "o":
            resolutions[idx] = keep_ours(conflict)
            file_resolved += 1
        elif choice == "t":
            resolutions[idx] = keep_theirs(conflict)
            file_resolved += 1
        elif choice == "b":
            resolutions[idx] = keep_both(conflict, newline=parsed.newline)
            file_resolved += 1
        elif choice == "s":
            file_skipped += 1
        else:
            raise ValueError(f"Unsupported choice '{choice}' from chooser")

    if file_resolved > 0:
        write_atomic(disk_path, render(parsed, resolutions))
        typer.echo(f"Updated {display_path}.")

    if file_skipped == 0 and git_root is not None:
        if stage_confirm(display_path):
            if stage_file(disk_path, cwd=git_root):
                typer.echo(f"Staged {display_path}.")
            else:
                typer.echo(f"Warning: could not stage {display_path}.")

    return file_resolved, file_skipped, False, False


def resolve_conflicts(
    targets: list[tuple[str, str]],
    git_root: str | None,
    chooser: Chooser = _default_chooser,
    stage_confirm: StageConfirm = _default_stage_confirm,
) -> ResolveSummary:
    """Interactively resolve conflicts across target (display_path, disk_path) pairs."""
    summary = ResolveSummary()

    for display_path, disk_path in targets:
        resolved, skipped, file_skipped, quit_early = _resolve_single_file(
            display_path=display_path,
            disk_path=disk_path,
            git_root=git_root,
            chooser=chooser,
            stage_confirm=stage_confirm,
        )
        summary.resolved += resolved
        summary.skipped += skipped
        if file_skipped:
            summary.files_skipped += 1
        if quit_early:
            summary.quit_early = True
            break

    typer.echo("")
    typer.echo(f"Summary: {summary.resolved} resolved, {summary.skipped} skipped.")
    return summary


def _resolve_target_paths(
    file: Path | None,
) -> tuple[list[tuple[str, str]], str | None]:
    """Determine (display_path, disk_path) targets and git root for resolve."""
    root = repo_root()

    if file is None:
        if root is None:
            typer.echo("Error: Not inside a git repository.")
            raise typer.Exit(code=1)
        rel_files = conflicted_files(cwd=root)
        return [(rel, os.path.join(root, rel)) for rel in rel_files], root

    candidate = str(file)
    if os.path.isfile(candidate):
        disk_path = os.path.abspath(candidate)
    elif root is not None and os.path.isfile(os.path.join(root, candidate)):
        disk_path = os.path.abspath(os.path.join(root, candidate))
    else:
        typer.echo(f"Error: File not found: {file}")
        raise typer.Exit(code=1)

    display_path = candidate
    if root is not None:
        rel = os.path.relpath(disk_path, root)
        if not rel.startswith(".."):
            display_path = rel.replace("\\", "/")

    return [(display_path, disk_path)], root


def _run_resolve(file: Path | None) -> None:
    """Run conflict resolution for all conflicted files or one specified file."""
    targets, root = _resolve_target_paths(file)
    if not targets:
        typer.echo("Nothing to resolve.")
        raise typer.Exit(code=0)

    resolve_conflicts(targets=targets, git_root=root)


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Resolve conflicted files when invoked without a subcommand."""
    if ctx.invoked_subcommand is None:
        _run_resolve(None)


@app.command()
def status() -> None:
    """Show conflicted files and the number of conflicts in each."""
    root = repo_root()
    if root is None:
        typer.echo("Error: Not inside a git repository.")
        raise typer.Exit(code=1)

    files = conflicted_files(cwd=root)
    if not files:
        typer.echo("Nothing to resolve.")
        raise typer.Exit(code=0)

    typer.echo("Conflicted files:")
    for rel_path in files:
        disk_path = os.path.join(root, rel_path)
        parsed = _try_parse_file(rel_path, disk_path)
        if parsed is None:
            continue
        count = _count_conflicts(parsed)
        noun = "conflict" if count == 1 else "conflicts"
        typer.echo(f"  {rel_path}: {count} {noun}")


@app.command()
def resolve(
    file: Optional[Path] = typer.Argument(
        None,
        help="Optional path to a specific conflicted file.",
    ),
) -> None:
    """Interactively resolve all conflicted files or a single FILE."""
    _run_resolve(file)
