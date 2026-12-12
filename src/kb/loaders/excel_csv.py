"""Excel and CSV loaders: one part per data row, with the row's values in `fields`.

Rows are kept exactly as they are in the file, duplicates and odd formats included;
dedup and normalization are the cleaning step's job, and it needs to see them to log them.
"""

import csv
from pathlib import Path

import openpyxl

from kb.loaders.base import LoaderError, cell_to_str, make_document, row_text
from kb.models import Document, DocumentPart, SourceMetadata


def load_xlsx(path: Path, meta: SourceMetadata) -> Document:
    """Load every sheet. The first row of each sheet is its header."""
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    parts: list[DocumentPart] = []
    try:
        for sheet in workbook.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            if not rows:
                continue
            header = [cell_to_str(cell) for cell in rows[0]]
            _check_header(header, f"{meta.file_path} sheet {sheet.title!r}")
            # Excel row numbers start at 1 and row 1 is the header, so data starts at 2.
            for number, row in enumerate(rows[1:], start=2):
                values = [cell_to_str(cell) for cell in row]
                if not any(values):
                    continue
                parts.append(
                    DocumentPart(
                        location=f"sheet {sheet.title!r} row {number}",
                        text=row_text(header, values),
                        fields={"sheet": sheet.title, **dict(zip(header, values, strict=True))},
                    )
                )
    finally:
        workbook.close()
    return make_document(meta, path, parts)


def load_csv(path: Path, meta: SourceMetadata) -> Document:
    """Load a CSV file with a header line."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise LoaderError(f"{meta.file_path}: empty CSV")
    header = rows[0]
    _check_header(header, meta.file_path)

    parts = []
    # Line 1 is the header, so the first data row is line 2 (matches what an editor shows).
    for number, values in enumerate(rows[1:], start=2):
        if len(values) != len(header):
            raise LoaderError(f"{meta.file_path} line {number}: expected {len(header)} columns")
        parts.append(
            DocumentPart(
                location=f"row {number}",
                text=row_text(header, values),
                fields=dict(zip(header, values, strict=True)),
            )
        )
    return make_document(meta, path, parts)


def _check_header(header: list[str], where: str) -> None:
    if not all(header) or len(set(header)) != len(header):
        raise LoaderError(f"{where}: header must have unique, non-empty column names")
