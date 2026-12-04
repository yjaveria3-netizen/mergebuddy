"""CLI entry point for mergebuddy."""

from __future__ import annotations

import typer

app = typer.Typer(help="Resolve git merge conflicts safely in plain English.")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Run the default mergebuddy command."""
    if ctx.invoked_subcommand is None:
        typer.echo("mergebuddy works")
