"""Tests for mergebuddy.cli."""

from __future__ import annotations

from typer.testing import CliRunner

from mergebuddy.cli import app


def test_default_command_prints_status() -> None:
    """Running mergebuddy with no args prints the placeholder message."""
    runner = CliRunner()
    result = runner.invoke(app, [])
    assert result.exit_code == 0
    assert "mergebuddy works" in result.stdout
