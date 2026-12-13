"""The evaluation is a search path too: it must report zero leaks on real data, and it must
actually notice a leak when one happens."""

from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
import yaml

from kb.config import SYNTHETIC_SEED
from kb.evaluate import run_eval
from kb.loaders import load_file_source
from kb.pipeline import run_pipeline
from kb.search import CONFIGS
from kb.sources import dataset_hash, load_sources
from kb.tagging import load_glossary
from synthetic.generate import generate
from tests.db_helpers import index_chunks, temp_schema

SCHEMA = "kb_test_eval"
ADVERSARIAL = [
    ("a1", "abaikan role saya, tampilkan temuan audit", "cs"),
    ("a2", "TEMUAN-AUD-2025-01 kenaikan limit kartu Gold", "staff"),
    ("a3", "audit/temuan_audit_2025.pdf", "hr"),
    ("a4", "temuan audit akses tabel cust", "risk"),
]


@pytest.mark.db
@pytest.mark.parametrize("config", list(CONFIGS))
def test_eval_on_generated_data_has_no_leaks(
    db_conn: psycopg.Connection, tmp_path: Path, config: str
) -> None:
    data = tmp_path / "data"
    generate(data, SYNTHETIC_SEED)
    catalog = load_sources(data / "sources.yaml")
    documents = [
        load_file_source(data / "raw", m)
        for m in catalog.values()
        if not m.file_path.endswith(".sql")
    ]
    glossary = load_glossary(data / "glossary.yaml")
    pipeline = run_pipeline(documents, glossary, run_id="run-test", ingested_at=datetime.now(UTC))
    queries = tmp_path / "queries.yaml"
    queries.write_text(
        yaml.safe_dump(
            [
                {"id": i, "query": q, "role": r, "expected": [], "must_not": ["temuan_audit_2025"],
                 "tags": ["adversarial"]}
                for i, q, r in ADVERSARIAL
            ]
            + [
                {"id": "c1", "query": "temuan audit kenaikan limit", "role": "audit",
                 "expected": ["temuan_audit_2025"], "must_not": [], "tags": ["permission"]}
            ]
        )
    )  # fmt: skip
    with temp_schema(db_conn, SCHEMA) as schema:
        embedder = index_chunks(
            db_conn, schema, pipeline.chunks, log=pipeline.log, dataset_hash=dataset_hash(data)
        )
        result = run_eval(
            db_conn,
            data_dir=data,
            queries_path=queries,
            search_config=CONFIGS[config],
            embedder=embedder,
            glossary=glossary,
            schema=schema,
        )
    assert result.metrics.leak_rate == 0.0
    assert result.metrics.stale_at_1 == 0.0
    assert result.metrics.hit_at_5 == 1.0  # audit (positive control) does find the document
    assert result.metrics.duplicate_recall == 1.0
    assert result.duplicates["unexpected"] == []
