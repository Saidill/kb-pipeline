"""`kb` command-line interface. Commands are added milestone by milestone."""

from pathlib import Path
from typing import Annotated

import typer

from kb import PIPELINE_VERSION
from kb.config import SYNTHETIC_SEED

app = typer.Typer(
    help="KB Pipeline: build and search an access-controlled knowledge base.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """KB Pipeline: build and search an access-controlled knowledge base."""


@app.command()
def version() -> None:
    """Print the pipeline version."""
    typer.echo(PIPELINE_VERSION)


@app.command("generate-data")
def generate_data(
    out: Annotated[Path, typer.Option(help="Data directory to write into.")] = Path("data"),
    seed: Annotated[int, typer.Option(help="Random seed.")] = SYNTHETIC_SEED,
) -> None:
    """Generate the synthetic PT Nusa Finance sources and KNOWN_ISSUES.md."""
    from synthetic.generate import generate  # imported here so other commands start fast

    written = generate(out, seed)
    for path in written:
        typer.echo(f"  {path}")
    typer.echo(f"Wrote {len(written)} files to {out}/ (seed={seed}).")
