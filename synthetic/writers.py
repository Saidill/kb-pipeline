"""File writers that produce byte-identical output on every run.

PDF, DOCX, and XLSX files normally embed "now" (creation dates, zip entry times) and
compress with zlib, whose output can differ between platforms. Each writer pins the
timestamp and disables compression so the same input always gives the same bytes.
"""

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
from fpdf import FPDF, XPos, YPos
from openpyxl import Workbook

from kb.config import SYNTHETIC_FILE_TIMESTAMP

ZIP_ENTRY_TIME = (1980, 1, 1, 0, 0, 0)  # earliest time the zip format supports
# Office libraries expect naive datetimes; the value is UTC and is pinned again in core.xml.
_OFFICE_TIMESTAMP = SYNTHETIC_FILE_TIMESTAMP.replace(tzinfo=None)
_CORE_XML_DATE = re.compile(r"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)")


@dataclass(frozen=True)
class Section:
    """A heading with its paragraphs. Lines starting with '- ' are rendered as bullets."""

    heading: str
    paragraphs: list[str]
    page_break_after: bool = False


@dataclass(frozen=True)
class PdfSpec:
    title: str
    author: str
    sections: list[Section]
    header_text: str | None = None
    footer_text: str | None = None


@dataclass(frozen=True)
class SheetSpec:
    name: str
    header: list[str]
    rows: list[list[object]] = field(default_factory=list)


class _PolicyPdf(FPDF):
    def __init__(self, header_text: str | None, footer_text: str | None) -> None:
        super().__init__(format="A4")
        self._header_text = header_text
        self._footer_text = footer_text

    def header(self) -> None:
        if self._header_text:
            self.set_font("Helvetica", "I", 8)
            self.cell(0, 8, self._header_text, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.ln(2)

    def footer(self) -> None:
        if self._footer_text:
            self.set_y(-15)
            self.set_font("Helvetica", "I", 8)
            self.cell(0, 10, f"{self._footer_text} | Halaman {self.page_no()}", align="C")


def write_pdf(path: Path, spec: PdfSpec) -> None:
    """Write a simple multi-section PDF with optional repeated header and footer."""
    pdf = _PolicyPdf(spec.header_text, spec.footer_text)
    pdf.set_compression(False)
    pdf.set_creation_date(SYNTHETIC_FILE_TIMESTAMP)
    pdf.set_producer("kb-pipeline synthetic generator")
    pdf.set_title(spec.title)
    pdf.set_author(spec.author)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 14)
    pdf.multi_cell(0, 8, spec.title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    for section in spec.sections:
        pdf.set_font("Helvetica", "B", 11)
        pdf.multi_cell(0, 7, section.heading, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 10)
        for paragraph in section.paragraphs:
            pdf.multi_cell(0, 5.5, paragraph, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(1.5)
        pdf.ln(2)
        if section.page_break_after:
            pdf.add_page()
    pdf.output(str(path))


def write_docx(path: Path, title: str, author: str, sections: list[Section]) -> None:
    """Write a Word document with a title, Heading 1 sections, and bullet lists."""
    document = docx.Document()
    props = document.core_properties
    props.title = title
    props.author = author
    props.last_modified_by = author
    props.created = _OFFICE_TIMESTAMP
    props.modified = _OFFICE_TIMESTAMP
    props.revision = 1

    document.add_heading(title, level=0)
    for section in sections:
        document.add_heading(section.heading, level=1)
        for paragraph in section.paragraphs:
            if paragraph.startswith("- "):
                document.add_paragraph(paragraph[2:], style="List Bullet")
            else:
                document.add_paragraph(paragraph)
    document.save(str(path))
    _normalize_zip(path)


def write_xlsx(path: Path, author: str, sheets: list[SheetSpec]) -> None:
    """Write an Excel workbook with one header row per sheet."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.creator = author
    workbook.properties.lastModifiedBy = author
    workbook.properties.created = _OFFICE_TIMESTAMP
    workbook.properties.modified = _OFFICE_TIMESTAMP
    for sheet in sheets:
        worksheet = workbook.create_sheet(sheet.name)
        worksheet.append(sheet.header)
        for row in sheet.rows:
            worksheet.append(row)
    workbook.save(str(path))
    _normalize_zip(path)


def _normalize_zip(path: Path) -> None:
    """Rewrite an Office zip with fixed entry times, no compression, and pinned core dates."""
    with zipfile.ZipFile(path) as source:
        entries = [(info.filename, source.read(info.filename)) for info in source.infolist()]

    fixed_iso = SYNTHETIC_FILE_TIMESTAMP.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as target:
        for name, data in entries:
            if name == "docProps/core.xml":
                text = _CORE_XML_DATE.sub(rf"\g<1>{fixed_iso}\g<3>", data.decode("utf-8"))
                data = text.encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=ZIP_ENTRY_TIME)
            info.create_system = 3  # fixed "Unix" so output does not depend on the OS
            info.external_attr = 0o644 << 16
            target.writestr(info, data, compress_type=zipfile.ZIP_STORED)
