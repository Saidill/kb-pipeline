"""Core data models shared by every pipeline step.

Flow: loaders produce `Document`s, the pipeline turns them into `Chunk`s, and
search returns `SearchResult`s. Metadata fields have no defaults on purpose:
a missing value must fail loudly instead of being filled in silently.
"""

from datetime import date, datetime
from enum import IntEnum, StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SHA256_HEX = r"^[0-9a-f]{64}$"


class Access(StrEnum):
    """Access label of a source. Each source has exactly one."""

    INTERNAL = "internal"
    CS = "cs"
    RISK = "risk"
    HR = "hr"
    CONFIDENTIAL = "confidential"


class Role(StrEnum):
    """Role of the user running a search. Unknown roles fail validation."""

    STAFF = "staff"
    CS = "cs"
    RISK = "risk"
    HR = "hr"
    AUDIT = "audit"


class Status(StrEnum):
    """Lifecycle status of one version of a document."""

    DRAFT = "draft"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


class Trust(IntEnum):
    """Source trust tier. Lower number means more authoritative."""

    OFFICIAL_POLICY = 1
    OFFICIAL_DATA = 2
    WIKI = 3
    CHAT = 4


class StrictModel(BaseModel):
    """Base model: immutable, and unknown fields are rejected (catches typos in sources.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SourceMetadata(StrictModel):
    """Ownership and versioning metadata for one source, as declared in `data/sources.yaml`."""

    # Identity
    source_id: str = Field(min_length=1)
    file_path: str = Field(min_length=1)

    # Ownership
    owner: str = Field(min_length=1)
    team: str = Field(min_length=1)
    access: Access
    trust: Trust

    # Versioning. Nullable fields are still required: write `null` explicitly.
    doc_family: str = Field(min_length=1)
    version: str = Field(min_length=1)
    status: Status
    effective_from: date
    effective_to: date | None
    supersedes: str | None
    superseded_by: str | None
    last_updated: date
    review_by: date
    valid_until: date | None

    @model_validator(mode="after")
    def _check_dates(self) -> Self:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        if self.status in (Status.SUPERSEDED, Status.ARCHIVED) and self.effective_to is None:
            # Without an end date a retired version would look "in force" forever.
            raise ValueError(f"status {self.status} requires effective_to")
        return self

    def is_in_force(self, on: date) -> bool:
        """Return True if this version applied on date `on`.

        Works for past dates too: a version that is superseded today was still in force
        during its effective period, which is what `--as-of` needs. Drafts were never in force.
        """
        if self.status is Status.DRAFT:
            return False
        if on < self.effective_from:
            return False
        return self.effective_to is None or on <= self.effective_to


class DocumentPart(StrictModel):
    """One addressable piece of a source: a PDF page, a sheet row range, a chat message, ..."""

    location: str = Field(min_length=1, description="e.g. 'page 2', 'sheet Rates rows 2-9'")
    text: str
    # Structured values for tabular parts (a CSV/Excel row, a chat thread), so later steps
    # such as expiry filtering read `valid_until` directly instead of re-parsing `text`.
    fields: dict[str, str] = Field(default_factory=dict)


class Document(StrictModel):
    """A loaded source: its metadata plus its content split into located parts."""

    source: SourceMetadata
    source_hash: str = Field(pattern=SHA256_HEX, description="SHA-256 of the raw source file")
    parts: list[DocumentPart] = Field(min_length=1)

    @property
    def text(self) -> str:
        """Full text of the document, parts joined by blank lines."""
        return "\n\n".join(part.text for part in self.parts)


class Lineage(StrictModel):
    """Where a chunk came from and which ingestion run produced it."""

    chunk_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    file_path: str = Field(min_length=1)
    location: str = Field(min_length=1)
    source_hash: str = Field(pattern=SHA256_HEX)
    ingested_at: datetime
    ingestion_run_id: str = Field(min_length=1)
    pipeline_version: str = Field(min_length=1)


class Chunk(StrictModel):
    """The unit that is embedded, indexed, and returned by search."""

    text: str = Field(min_length=1, description="Original text, used for display and citation")
    normalized_text: str = Field(
        min_length=1, description="Text with glossary aliases resolved, used for indexing"
    )
    source: SourceMetadata
    lineage: Lineage

    @model_validator(mode="after")
    def _check_lineage_matches_source(self) -> Self:
        if self.lineage.source_id != self.source.source_id:
            raise ValueError("lineage.source_id does not match source.source_id")
        if self.lineage.file_path != self.source.file_path:
            raise ValueError("lineage.file_path does not match source.file_path")
        return self

    @property
    def chunk_id(self) -> str:
        """Shortcut for `lineage.chunk_id`."""
        return self.lineage.chunk_id


class ScoreBreakdown(StrictModel):
    """Score components shown by `--explain`. A component is None when its stage is disabled."""

    vector: float | None
    keyword: float | None
    recency: float | None
    trust: float | None
    final: float


class SearchResult(StrictModel):
    """One ranked search hit."""

    rank: int = Field(ge=1)
    chunk: Chunk
    scores: ScoreBreakdown


class LogAction(StrEnum):
    DROPPED = "dropped"
    FIXED = "fixed"


class LogReason(StrEnum):
    """Why an item was dropped or changed during ingestion."""

    EXACT_DUPLICATE = "exact_duplicate"
    NEAR_DUPLICATE = "near_duplicate"
    DUPLICATE_ROW = "duplicate_row"
    EXPIRED = "expired"
    BOILERPLATE_REMOVED = "boilerplate_removed"
    HTML_REMOVED = "html_removed"
    MARKDOWN_FIXED = "markdown_fixed"
    NUMBER_FORMAT_FIXED = "number_format_fixed"


class LogEntry(StrictModel):
    """One dropped or fixed item, with enough lineage to find it in the source file."""

    action: LogAction
    reason: LogReason
    source_id: str = Field(min_length=1)
    file_path: str = Field(min_length=1)
    location: str = Field(min_length=1)
    access: Access
    detail: str
    duplicate_of_source: str | None = None
    duplicate_of_location: str | None = None
