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


@app.command("load")
def load(
    data: Annotated[Path, typer.Option(help="Data directory with sources.yaml and raw/.")] = Path(
        "data"
    ),
) -> None:
    """Load every source into Documents and print a summary (debugging aid for loaders)."""
    import psycopg

    from kb.config import database_url
    from kb.loaders import load_all

    with psycopg.connect(database_url()) as conn:
        documents = load_all(data, conn)
    for doc in documents:
        first = doc.parts[0].location
        typer.echo(f"{doc.source.source_id:<28} {len(doc.parts):>3} parts  first: {first}")
    typer.echo(f"Loaded {len(documents)} documents from {data}/.")
