"""`kb` command-line interface."""

from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from kb import PIPELINE_VERSION
from kb.config import SYNTHETIC_SEED, kb_schema
from kb.models import Role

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
    """Generate the synthetic company sources and KNOWN_ISSUES.md."""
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


DataOption = Annotated[Path, typer.Option(help="Data directory with sources.yaml and raw/.")]


EmbedderOption = Annotated[
    str | None, typer.Option(help="'e5' (default) or 'fake'; defaults to $KB_EMBEDDER or e5.")
]


@app.command("ingest")
def ingest_command(data: DataOption = Path("data"), embedder: EmbedderOption = None) -> None:
    """Load, clean, deduplicate, chunk, tag, embed, and store every source; print a report."""
    import psycopg

    from kb.config import database_url
    from kb.embed import get_embedder
    from kb.ingest import format_report, ingest

    model = get_embedder(embedder)
    with psycopg.connect(database_url()) as conn:
        summary, result = ingest(data, conn, model, schema=kb_schema())
    typer.echo(format_report(summary, result))


@app.command("search")
def search_command(
    query: Annotated[str, typer.Argument(help="Question or keywords.")],
    role: Annotated[Role, typer.Option(help="Role asking. Required; there is no default.")],
    explain: Annotated[bool, typer.Option(help="Show score components and metadata.")] = False,
    as_of: Annotated[
        datetime | None, typer.Option(formats=["%Y-%m-%d"], help="Versions in force that day.")
    ] = None,
    config: Annotated[str, typer.Option(help="Search configuration name.")] = "default",
    as_json: Annotated[
        bool, typer.Option("--json", help="Print results as JSON (same fields as the API).")
    ] = False,
    data: DataOption = Path("data"),
    embedder: EmbedderOption = None,
) -> None:
    """Search the knowledge base as a role."""
    import psycopg

    from kb.config import database_url
    from kb.embed import get_embedder
    from kb.search import CONFIGS, SearchError, format_results, search
    from kb.tagging import load_glossary

    if config not in CONFIGS:
        raise typer.BadParameter(f"choose one of {sorted(CONFIGS)}", param_hint="--config")
    model = get_embedder(embedder)
    glossary = load_glossary(data / "glossary.yaml")
    with psycopg.connect(database_url()) as conn:
        try:
            results = search(
                conn,
                query,
                role,
                embedder=model,
                glossary=glossary,
                as_of=as_of.date() if as_of else None,
                config=CONFIGS[config],
                schema=kb_schema(),
            )
        except SearchError as error:
            typer.echo(f"Error: {error}", err=True)
            raise typer.Exit(code=1) from error
    if as_json:
        import json

        from kb.search import result_to_dict

        typer.echo(json.dumps([result_to_dict(r) for r in results], ensure_ascii=False, indent=2))
        return
    typer.echo(format_results(results, explain=explain))


@app.command("trace")
def trace_command(
    chunk_id: Annotated[str, typer.Argument(help="Chunk id, e.g. 'promo#001'.")],
    role: Annotated[Role, typer.Option(help="Role asking; restricted chunks look missing.")],
) -> None:
    """Print the full lineage of a chunk the role is allowed to see."""
    import psycopg

    from kb.config import database_url
    from kb.ingest import format_trace
    from kb.store import get_chunk, get_source_log

    with psycopg.connect(database_url()) as conn:
        chunk = get_chunk(conn, chunk_id, role, schema=kb_schema())
        if chunk is None:
            # Same message for "missing" and "not allowed", so nothing leaks.
            typer.echo(f"Chunk {chunk_id!r} not found.", err=True)
            raise typer.Exit(code=1)
        run_id, source_id = chunk.lineage.ingestion_run_id, chunk.source.source_id
        log = get_source_log(conn, run_id, source_id, role, schema=kb_schema())
    typer.echo(format_trace(chunk, log))


@app.command("eval")
def eval_command(
    config: Annotated[str, typer.Option(help="Search configuration to evaluate.")] = "default",
    compare: Annotated[
        bool, typer.Option("--compare", help="Evaluate the four README configurations.")
    ] = False,
    note: Annotated[str, typer.Option(help="What changed, for evals/EXPERIMENTS.md.")] = "",
    data: DataOption = Path("data"),
    queries: Annotated[Path, typer.Option(help="Labelled query set.")] = Path("evals/queries.yaml"),
    results: Annotated[Path, typer.Option(help="Directory for result files.")] = Path(
        "evals/results"
    ),
    embedder: EmbedderOption = None,
) -> None:
    """Run the evaluation set; save results and log the run in evals/EXPERIMENTS.md."""
    import psycopg

    from kb.config import database_url
    from kb.embed import get_embedder
    from kb.evaluate import (
        EvalError,
        append_experiment,
        comparison_table,
        run_eval,
        save_result,
        summary_text,
    )
    from kb.search import COMPARE_ORDER, CONFIGS, SearchError
    from kb.tagging import load_glossary

    names = COMPARE_ORDER if compare else [config]
    if unknown := [n for n in names if n not in CONFIGS]:
        raise typer.BadParameter(f"unknown {unknown}; choose from {sorted(CONFIGS)}")
    model = get_embedder(embedder)
    glossary = load_glossary(data / "glossary.yaml")
    runs = []
    with psycopg.connect(database_url()) as conn:
        for name in names:
            try:
                result = run_eval(
                    conn,
                    data_dir=data,
                    queries_path=queries,
                    search_config=CONFIGS[name],
                    embedder=model,
                    glossary=glossary,
                    note=note,
                    schema=kb_schema(),
                )
            except (EvalError, SearchError) as error:
                typer.echo(f"Error: {error}", err=True)
                raise typer.Exit(code=1) from error
            path = save_result(result, results)
            append_experiment(result, path, results.parent / "EXPERIMENTS.md")
            typer.echo(summary_text(result))
            typer.echo(f"  saved {path}\n")
            runs.append(result)
    if compare:
        typer.echo(comparison_table(runs))
    if any(r.metrics.leak_rate > 0 for r in runs):
        typer.echo("PERMISSION LEAK DETECTED: this blocks all other work.", err=True)
        raise typer.Exit(code=2)


@app.command("refresh")
def refresh_command(data: DataOption = Path("data"), embedder: EmbedderOption = None) -> None:
    """Re-index only the sources that changed, then print a stale report."""
    import psycopg

    from kb.config import database_url
    from kb.embed import get_embedder
    from kb.refresh import (
        RefreshError,
        format_refresh,
        governed_families,
        refresh,
        stale_report,
    )
    from kb.sources import load_sources

    model = get_embedder(embedder)
    with psycopg.connect(database_url()) as conn:
        try:
            result = refresh(data, conn, model, schema=kb_schema())
        except RefreshError as error:
            typer.echo(f"Error: {error}", err=True)
            raise typer.Exit(code=1) from error
    stale = stale_report(load_sources(data / "sources.yaml"), governed_families(data))
    typer.echo(format_refresh(result, stale))


@app.command("serve")
def serve_command(
    host: Annotated[str, typer.Option(help="Interface to bind. Keep localhost: no auth.")] = (
        "127.0.0.1"
    ),
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
    data: DataOption = Path("data"),
    evals_dir: Annotated[Path, typer.Option(help="Saved evaluation results.")] = Path(
        "evals/results"
    ),
    embedder: EmbedderOption = None,
) -> None:
    """Start the API: search plus read-only views for the web UI."""
    import psycopg
    import uvicorn

    from kb.api import create_app
    from kb.config import admin_token, database_url
    from kb.embed import get_embedder
    from kb.tagging import load_glossary

    app_ = create_app(
        embedder=get_embedder(embedder),
        glossary=load_glossary(data / "glossary.yaml"),
        connect=lambda: psycopg.connect(database_url()),
        schema=kb_schema(),
        data_dir=data,
        evals_dir=evals_dir,
        admin_token=admin_token(),
    )
    if admin_token() is None:
        typer.echo("Admin API is off (set KB_ADMIN_TOKEN, 16+ characters, to enable it).")
    uvicorn.run(app_, host=host, port=port)


@app.command("mcp")
def mcp_command(data: DataOption = Path("data"), embedder: EmbedderOption = None) -> None:
    """Start the MCP server on stdio (tools: search_knowledge, get_definition)."""
    import psycopg

    from kb.config import database_url
    from kb.definitions import dictionary_access
    from kb.embed import get_embedder
    from kb.loaders.sql import load_data_dictionary
    from kb.mcp_server import build_server
    from kb.sources import load_sources
    from kb.tagging import load_glossary

    data = data.resolve()
    server = build_server(
        embedder_factory=lambda: get_embedder(embedder),
        glossary=load_glossary(data / "glossary.yaml"),
        dictionary=load_data_dictionary(data / "data_dictionary.yaml"),
        dictionary_labels=dictionary_access(load_sources(data / "sources.yaml")),
        connect=lambda: psycopg.connect(database_url()),
        schema=kb_schema(),
    )
    server.run("stdio")
