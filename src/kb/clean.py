"""Cleaning: normalize text, then drop duplicates and expired records.

Every change and every dropped item is returned as a `LogEntry`, so the ingestion report can
say what happened and why. Nothing is removed silently.

Order: normalize -> exact duplicate documents -> near duplicate documents -> duplicate rows
-> expired rows/documents.
"""

import hashlib
import html
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

from kb.config import (
    BOILERPLATE_MIN_PAGES,
    HEADING_MAX_CHARS,
    NEAR_DUP_SHINGLE_WORDS,
    NEAR_DUP_THRESHOLD,
)
from kb.models import Document, DocumentPart, LogAction, LogEntry, LogReason, SourceMetadata

SENTENCE_END = (".", ":", ";", "!", "?")
# A wrapped line may end with ':' mid-sentence ("Tingkat risiko:" / "tinggi."), so joining
# only stops at these. Bullets after "sebagai berikut:" are protected by the bullet rule.
LINE_END = (".", ";", "!", "?")


@dataclass(frozen=True)
class StepResult:
    documents: list[Document]
    log: list[LogEntry]


def file_kind(doc: Document) -> str:
    """File extension without the dot, e.g. 'pdf'."""
    return PurePosixPath(doc.source.file_path).suffix.lower().lstrip(".")


def _entry(
    action: LogAction,
    reason: LogReason,
    doc: Document,
    location: str,
    detail: str,
    duplicate_of: tuple[str, str] | None = None,
) -> LogEntry:
    return LogEntry(
        action=action,
        reason=reason,
        source_id=doc.source.source_id,
        file_path=doc.source.file_path,
        location=location,
        access=doc.source.access,
        detail=detail,
        duplicate_of_source=duplicate_of[0] if duplicate_of else None,
        duplicate_of_location=duplicate_of[1] if duplicate_of else None,
    )


# ---------- text normalization ----------


def normalize_whitespace(text: str) -> str:
    """Unicode NFC, non-breaking spaces to spaces, single spaces, at most one blank line."""
    text = unicodedata.normalize("NFC", text).replace(" ", " ").replace("​", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


_PERCENT_COMMA = re.compile(r"(\d+),(\d+)\s*%")
_PERCENT_SPACE = re.compile(r"(\d+(?:\.\d+)?)\s+%")
_PERCENT_ANY = re.compile(r"\d+(?:[.,]\d+)?\s*%")


def normalize_percentages(text: str) -> str:
    """Write percentages one way: '1,5 %' and '1,5%' become '1.5%'. Rupiah amounts are untouched."""
    return _PERCENT_SPACE.sub(r"\1%", _PERCENT_COMMA.sub(r"\1.\2%", text))


def join_wrapped_lines(text: str) -> str:
    """Rejoin PDF lines that were wrapped at the page width.

    A line longer than a heading that does not end a sentence continues on the next line.
    Bullets ('- ...') always start a new line.
    """
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        previous = out[-1] if out else ""
        if (
            stripped
            and previous
            and len(previous) > HEADING_MAX_CHARS
            and not previous.endswith(LINE_END)
            and not stripped.startswith("- ")
        ):
            out[-1] = f"{previous} {stripped}"
        else:
            out.append(stripped)
    return "\n".join(out)


_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_ALT_BULLET = re.compile(r"^(\s*)[*+]\s+", re.MULTILINE)


_ENTITY = re.compile(r"&#?\w+;")


def clean_markdown(text: str) -> tuple[str, list[tuple[LogReason, str]]]:
    """Remove HTML tags and entities, drop unclosed bold markers, use '-' for every bullet.

    Returns the cleaned text and (reason, detail) pairs describing what was changed.
    """
    fixes: list[tuple[LogReason, str]] = []
    removed = sorted(set(_BR.findall(text) + _TAG.findall(text) + _ENTITY.findall(text)))
    without_html = html.unescape(_TAG.sub("", _BR.sub("\n", text)))
    if removed:
        fixes.append((LogReason.HTML_REMOVED, f"removed HTML: {removed}"))

    markdown_fixes = []
    fixed_lines = []
    for line in without_html.splitlines():
        if line.count("**") % 2 == 1:  # unclosed bold: drop the markers on this line
            line = line.replace("**", "")
            markdown_fixes.append("unclosed '**' removed")
        fixed_lines.append(line)
    joined = "\n".join(fixed_lines)
    fixed = _ALT_BULLET.sub(r"\1- ", joined)
    if fixed != joined:
        markdown_fixes.append("'*' and '+' bullets changed to '-'")
    if markdown_fixes:
        fixes.append((LogReason.MARKDOWN_FIXED, "; ".join(markdown_fixes)))
    return fixed, fixes


def _boilerplate_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip())


def find_boilerplate(pages: list[str]) -> set[str]:
    """Lines (compared with digits masked) that appear on every page."""
    if len(pages) < BOILERPLATE_MIN_PAGES:
        return set()
    counts = Counter(
        key for page in pages for key in {_boilerplate_key(line) for line in page.splitlines()}
    )
    return {key for key, count in counts.items() if key and count == len(pages)}


def _page_range(doc: Document) -> str:
    return f"{doc.parts[0].location} to {doc.parts[-1].location}"


def normalize_document(doc: Document) -> tuple[Document, list[LogEntry]]:
    """Apply the cleaning rules that fit the document's file type."""
    log: list[LogEntry] = []
    texts = [part.text for part in doc.parts]

    if file_kind(doc) == "pdf":
        boilerplate = find_boilerplate(texts)
        if boilerplate:
            texts = [
                "\n".join(
                    line for line in text.splitlines() if _boilerplate_key(line) not in boilerplate
                )
                for text in texts
            ]
            detail = f"removed lines repeated on every page: {sorted(boilerplate)}"
            log.append(
                _entry(
                    LogAction.FIXED, LogReason.BOILERPLATE_REMOVED, doc, _page_range(doc), detail
                )
            )
        texts = [join_wrapped_lines(text) for text in texts]

    parts: list[DocumentPart] = []
    for part, text in zip(doc.parts, texts, strict=True):
        if file_kind(doc) == "md":
            text, fixes = clean_markdown(text)
            for reason, detail in fixes:
                log.append(_entry(LogAction.FIXED, reason, doc, part.location, detail))

        cleaned = normalize_percentages(normalize_whitespace(text))
        if normalize_percentages(text) != text:
            before = sorted(
                {
                    m.group(0)
                    for m in _PERCENT_ANY.finditer(text)
                    if normalize_percentages(m.group(0)) != m.group(0)
                }
            )
            log.append(
                _entry(
                    LogAction.FIXED,
                    LogReason.NUMBER_FORMAT_FIXED,
                    doc,
                    part.location,
                    f"percentages normalized: {before}",
                )
            )
        fields = {key: normalize_percentages(value) for key, value in part.fields.items()}
        parts.append(DocumentPart(location=part.location, text=cleaned, fields=fields))

    parts = [part for part in parts if part.text]
    return doc.model_copy(update={"parts": parts}), log


def normalize_documents(documents: list[Document]) -> StepResult:
    """Normalize every document; drops parts that became empty."""
    cleaned: list[Document] = []
    log: list[LogEntry] = []
    for doc in documents:
        new_doc, entries = normalize_document(doc)
        log += entries
        if new_doc.parts:
            cleaned.append(new_doc)
    return StepResult(cleaned, log)


# ---------- duplicates ----------


def keep_priority(meta: SourceMetadata) -> tuple[int, date, str]:
    """Which copy to keep: most trusted, then the earliest published, then by id.

    The earliest copy is treated as the original; later copies are derivatives.
    """
    return (int(meta.trust), meta.last_updated, meta.source_id)


def content_hash(doc: Document) -> str:
    """SHA-256 of the cleaned text, so re-saved files with the same content still match."""
    return hashlib.sha256(doc.text.encode("utf-8")).hexdigest()


def shingles(text: str, size: int = NEAR_DUP_SHINGLE_WORDS) -> set[tuple[str, ...]]:
    """Set of overlapping word n-grams (lowercased)."""
    words = re.findall(r"\w+", text.lower())
    if len(words) < size:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def jaccard(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> float:
    """Overlap of two shingle sets: |A and B| / |A or B|. 1.0 means identical."""
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def drop_duplicate_documents(
    documents: list[Document], threshold: float = NEAR_DUP_THRESHOLD
) -> StepResult:
    """Drop exact and near duplicate documents across different doc families.

    Versions of the same family are never deduplicated: they are kept on purpose for
    history and `--as-of` queries, even when their text is almost identical.
    """
    ordered = sorted(documents, key=lambda d: keep_priority(d.source))
    kept: list[tuple[Document, str, set[tuple[str, ...]]]] = []
    log: list[LogEntry] = []
    for doc in ordered:
        doc_hash, doc_shingles = content_hash(doc), shingles(doc.text)
        match = None
        for other, other_hash, other_shingles in kept:
            if other.source.doc_family == doc.source.doc_family:
                continue
            if other_hash == doc_hash:
                match = (other, LogReason.EXACT_DUPLICATE, "identical content")
                break
            score = jaccard(doc_shingles, other_shingles)
            if score >= threshold:
                match = (other, LogReason.NEAR_DUPLICATE, f"similarity {score:.2f}")
                break
        if match is None:
            kept.append((doc, doc_hash, doc_shingles))
            continue
        other, reason, detail = match
        log.append(
            _entry(
                LogAction.DROPPED,
                reason,
                doc,
                "whole file",
                detail,
                duplicate_of=(other.source.source_id, "whole file"),
            )
        )

    kept_docs = {id(doc) for doc, _, _ in kept}
    return StepResult([doc for doc in documents if id(doc) in kept_docs], log)


def drop_duplicate_rows(documents: list[Document]) -> StepResult:
    """Within a table, drop rows whose values are identical to an earlier row."""
    result: list[Document] = []
    log: list[LogEntry] = []
    for doc in documents:
        if file_kind(doc) not in ("xlsx", "csv"):
            result.append(doc)
            continue
        first_seen: dict[tuple[tuple[str, str], ...], str] = {}
        parts = []
        for part in doc.parts:
            key = tuple(sorted(part.fields.items()))
            if key in first_seen:
                log.append(
                    _entry(
                        LogAction.DROPPED,
                        LogReason.DUPLICATE_ROW,
                        doc,
                        part.location,
                        "row identical to an earlier row",
                        duplicate_of=(doc.source.source_id, first_seen[key]),
                    )
                )
                continue
            first_seen[key] = part.location
            parts.append(part)
        result.append(doc.model_copy(update={"parts": parts}))
    return StepResult(result, log)


# ---------- expiry ----------


def drop_expired(documents: list[Document], reference_date: date) -> StepResult:
    """Drop documents and rows whose `valid_until` is before `reference_date`.

    A record that ends on the reference date is still valid that day.
    """
    result: list[Document] = []
    log: list[LogEntry] = []
    for doc in documents:
        if doc.source.valid_until is not None and doc.source.valid_until < reference_date:
            detail = f"valid_until {doc.source.valid_until} < {reference_date}"
            log.append(_entry(LogAction.DROPPED, LogReason.EXPIRED, doc, "whole file", detail))
            continue
        parts = []
        for part in doc.parts:
            raw = part.fields.get("valid_until")
            if raw:
                until = date.fromisoformat(raw)  # malformed dates fail loudly
                if until < reference_date:
                    detail = f"valid_until {until} < {reference_date}"
                    log.append(
                        _entry(LogAction.DROPPED, LogReason.EXPIRED, doc, part.location, detail)
                    )
                    continue
            parts.append(part)
        if parts:
            result.append(doc.model_copy(update={"parts": parts}))
    return StepResult(result, log)
