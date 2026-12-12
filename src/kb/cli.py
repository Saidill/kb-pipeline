"""`kb` command-line interface. Commands are added milestone by milestone."""

import typer

from kb import PIPELINE_VERSION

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
