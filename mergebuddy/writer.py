"""Pure writer for applying conflict resolutions while preserving line endings."""

from __future__ import annotations

import os
import stat
import tempfile

from mergebuddy.models import Conflict, ParsedFile, Text

Resolution = list[str]


def _format_marker(prefix: str, label: str, newline: str) -> str:
    """Format a conflict marker line with optional label and file newline."""
    if label:
        return f"{prefix} {label}{newline}"
    return f"{prefix}{newline}"


def _render_conflict(conflict: Conflict, newline: str) -> list[str]:
    """Rebuild an unresolved conflict block with its original markers."""
    lines: list[str] = [
        _format_marker("<<<<<<<", conflict.ours_label, newline),
        *conflict.ours,
    ]
    if conflict.base is not None:
        lines.append(_format_marker("|||||||", conflict.base_label, newline))
        lines.extend(conflict.base)
    lines.append(f"======={newline}")
    lines.extend(conflict.theirs)
    end_nl = newline if conflict.end_newline else ""
    lines.append(_format_marker(">>>>>>>", conflict.theirs_label, end_nl))
    return lines


def _infer_newline(conflict: Conflict) -> str:
    """Infer the line-ending style from lines inside a conflict."""
    for line in (*conflict.ours, *conflict.theirs, *(conflict.base or ())):
        if line.endswith("\r\n"):
            return "\r\n"
    return "\n"


def render(parsed: ParsedFile, resolutions: dict[int, Resolution]) -> str:
    """Render a ParsedFile back to text, keeping unresolved conflicts intact."""
    chunks: list[str] = []
    conflict_index = 0

    for part in parsed.parts:
        if isinstance(part, Text):
            chunks.extend(part.lines)
            continue

        if conflict_index in resolutions:
            chunks.extend(resolutions[conflict_index])
        else:
            chunks.extend(_render_conflict(part, parsed.newline))
        conflict_index += 1

    return "".join(chunks)


def keep_ours(conflict: Conflict) -> Resolution:
    """Return a copy of the 'ours' lines for a conflict."""
    return list(conflict.ours)


def keep_theirs(conflict: Conflict) -> Resolution:
    """Return a copy of the 'theirs' lines for a conflict."""
    return list(conflict.theirs)


def keep_both(conflict: Conflict, newline: str | None = None) -> Resolution:
    """Return 'ours' followed by 'theirs', ensuring a newline between blocks."""
    result = list(conflict.ours)
    if result and conflict.theirs and not result[-1].endswith(("\n", "\r\n")):
        nl = newline if newline is not None else _infer_newline(conflict)
        result[-1] = result[-1] + nl
    result.extend(conflict.theirs)
    return result


def write_atomic(path: str, content: str) -> None:
    """Atomically write UTF-8 content to path while preserving its file mode."""
    path_str = os.fspath(path)
    if not path_str:
        raise ValueError("Target path must not be empty")
    abs_path = os.path.abspath(path_str)
    if os.path.isdir(abs_path):
        raise IsADirectoryError(f"Cannot overwrite directory '{abs_path}'")
    target_dir = os.path.dirname(abs_path)

    try:
        file_mode: int | None = stat.S_IMODE(os.stat(abs_path).st_mode)
    except FileNotFoundError:
        file_mode = None

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=target_dir,
            prefix=".mergebuddy-",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())

        if file_mode is not None:
            os.chmod(tmp_path, file_mode)

        os.replace(tmp_path, abs_path)
    except BaseException:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
