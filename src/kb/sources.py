"""Read `data/sources.yaml` and check it against the files in `data/raw/`."""

import hashlib
from pathlib import Path

import yaml
from pydantic import ValidationError

from kb.models import SourceMetadata


class SourceCatalogError(ValueError):
    """`sources.yaml` is invalid or does not match the files on disk."""


def load_sources(sources_yaml: Path) -> dict[str, SourceMetadata]:
    """Parse `sources.yaml` into metadata keyed by source id.

    The YAML uses the spec's short keys `id` and `path`; the model uses `source_id` and
    `file_path`, the names that also appear in chunk lineage.
    """
    content = yaml.safe_load(sources_yaml.read_text(encoding="utf-8"))
    if not isinstance(content, dict) or not isinstance(content.get("sources"), list):
        raise SourceCatalogError(f"{sources_yaml}: expected a top-level 'sources' list")

    catalog: dict[str, SourceMetadata] = {}
    seen_paths: set[str] = set()
    for index, entry in enumerate(content["sources"]):
        fields = dict(entry)
        fields["source_id"] = fields.pop("id", None)
        fields["file_path"] = fields.pop("path", None)
        try:
            meta = SourceMetadata(**fields)
        except ValidationError as error:
            raise SourceCatalogError(
                f"{sources_yaml}: entry #{index} is invalid:\n{error}"
            ) from error
        if meta.source_id in catalog:
            raise SourceCatalogError(f"duplicate source id {meta.source_id!r}")
        if meta.file_path in seen_paths:
            raise SourceCatalogError(f"duplicate source path {meta.file_path!r}")
        catalog[meta.source_id] = meta
        seen_paths.add(meta.file_path)

    for meta in catalog.values():
        for link in (meta.supersedes, meta.superseded_by):
            if link is not None and link not in catalog:
                raise SourceCatalogError(f"{meta.source_id}: links to unknown source {link!r}")
    return catalog


def check_catalog_matches_files(catalog: dict[str, SourceMetadata], raw_dir: Path) -> None:
    """Fail loudly if a file is not in the catalog, or a catalog entry has no file."""
    on_disk = {
        str(path.relative_to(raw_dir))
        for path in raw_dir.rglob("*")
        if path.is_file() and not path.name.startswith(".")
    }
    declared = {meta.file_path for meta in catalog.values()}

    problems = []
    if unregistered := sorted(on_disk - declared):
        problems.append(f"files not in sources.yaml: {unregistered}")
    if missing := sorted(declared - on_disk):
        problems.append(f"sources.yaml entries without a file: {missing}")
    if problems:
        raise SourceCatalogError("; ".join(problems))


def dataset_hash(data_dir: Path) -> str:
    """SHA-256 over every file in `data_dir` (path + content), ignoring hidden files.

    Stored with each ingestion run and each eval result, so a result can be tied to the
    exact data it was measured on.
    """
    digest = hashlib.sha256()
    for path in sorted(data_dir.rglob("*")):
        relative = path.relative_to(data_dir)
        if path.is_file() and not any(part.startswith(".") for part in relative.parts):
            digest.update(str(relative).encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def source_fingerprint(raw_dir: Path, meta: SourceMetadata) -> tuple[str, str]:
    """(SHA-256 of the file, SHA-256 of its catalog entry). A change in either means the
    source must be re-indexed: new content, or new metadata such as a status change."""
    file_hash = hashlib.sha256((raw_dir / meta.file_path).read_bytes()).hexdigest()
    metadata_hash = hashlib.sha256(meta.model_dump_json().encode("utf-8")).hexdigest()
    return file_hash, metadata_hash
