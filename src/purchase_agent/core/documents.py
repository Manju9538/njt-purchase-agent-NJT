"""Files people send as lists (spec §13): what a file is, and its content cut into pieces a model can read in one
call. Client-agnostic: nothing here knows what the rows mean.

- PDF: the pages, `pages_per_call` at a time, each piece a PDF of its own (pypdf), sent as a file input (the model
  reads the text and an image of each page). The model numbers pages within its piece; the caller adds the
  piece's first page. Pieces after the first carry the top of the file's first page as text, for the column
  names.
- Excel (.xlsx, .xlsm) and CSV: the cells as text, one line per row with its row number in the sheet (formulas as
  Excel last calculated them), `rows_per_call` rows at a time; pieces after the first repeat the top of the sheet.
  A list with one row per device is sent as one line per distinct device with its count (merge_repeats), so an
  800-row list costs a few calls. A workbook with a sheet whose name holds `source_sheet` is read from those only.
- Old Excel (.xls): openpyxl can't read it, so the file goes as it is: OpenAI's file input takes .xls and reads up
  to 1,000 rows per sheet as text (file-inputs guide, checked 18 Oct 2026). Its rows carry no numbers from us.

A file over `max_mb`, `max_pages` or `max_rows` raises TooLarge; one that can't be opened raises Unreadable.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

TOP_LINES = 12  # lines of page 1 (or rows of a sheet's top) repeated for later pieces
TOP_ROWS = 6  # title and address rows can come before the column names
MIME = {"pdf": "application/pdf", "xls": "application/vnd.ms-excel"}


class TooLarge(ValueError):
    pass


class Unreadable(ValueError):
    pass


@dataclass
class Chunk:
    label: str  # "pages 3-4", "sheet Stock rows 52-101": what a failed piece covered
    text: str  # what the model reads with it: a table as text, or notes on the file sent with it
    file: tuple[str, bytes, str] | None = None  # (file name, content, MIME type)
    first_page: int = 1  # a PDF piece's first page in the whole file
    pages: int = 0  # a PDF piece's page count
    counts: dict[int, int] = field(default_factory=dict)  # a sheet's row number → the identical rows merged into it
    sheet: str = ""  # a spreadsheet piece's sheet: two sheets can share row numbers


@dataclass
class Document:
    kind: str  # pdf, xlsx, csv or xls
    size: int  # pages, or rows with something in them; 0 when unknown (xls)
    chunks: list[Chunk] = field(default_factory=list)
    lines: int = 0  # a sheet's rows as sent, after repeats were merged


def sniff(path: Path) -> str | None:
    """pdf, xlsx, xls or csv from the file's first bytes (and its name, for CSV and old Excel); None otherwise."""
    with path.open("rb") as f:
        head = f.read(8)
    suffix = path.suffix.lower()
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as z:
                return "xlsx" if "xl/workbook.xml" in z.namelist() else None
        except zipfile.BadZipFile:
            return None
    if head.startswith(b"\xd0\xcf\x11\xe0"):  # an old Office file: Excel only by its name (it could be a .doc)
        return "xls" if suffix == ".xls" else None
    return "csv" if suffix == ".csv" else None


def read(path: Path, *, pages_per_call: int, rows_per_call: int, max_pages: int, max_rows: int,
         max_mb: float, source_sheet: str | None = None, merge: bool = True) -> Document:
    kind = sniff(path)
    if kind is None:
        raise Unreadable("not a PDF, Excel or CSV file")
    size_mb = path.stat().st_size / 1_000_000
    if size_mb > max_mb:
        raise TooLarge(f"{size_mb:.0f} MB, above {max_mb:g} MB")
    if kind == "pdf":
        return _pdf(path, pages_per_call, max_pages)
    if kind == "xls":
        return Document("xls", 0, [Chunk("the whole file", f"FILE: {path.name}", (path.name, path.read_bytes(), MIME["xls"]))])
    sheets = _xlsx(path, source_sheet) if kind == "xlsx" else {path.stem: _csv(path)}
    rows = sum(len(lines) for lines in sheets.values())
    if merge:
        sheets = {name: merge_repeats(lines) for name, lines in sheets.items()}
    sent = sum(len(lines) for lines in sheets.values())
    if sent > max_rows:
        raise TooLarge(f"{sent} rows" + (f" ({rows} before repeats were merged)" if sent < rows else "") + f", above {max_rows}")
    chunks = []
    for name, lines in sheets.items():
        top = "\n".join(line.text for line in lines[:TOP_ROWS])
        for start in range(0, len(lines), rows_per_call):
            part = lines[start:start + rows_per_call]
            head = f'FILE: {path.name}, sheet "{name}"'
            if start:
                head += f"\nTOP OF THE SHEET (for the column names; extract nothing from these lines):\n{top}"
            chunks.append(Chunk(f"sheet {name} rows {part[0].row}-{part[-1].row}",
                                head + "\nROWS:\n" + "\n".join(line.text for line in part),
                                counts={line.row: line.count for line in part if line.count > 1}, sheet=name))
    return Document(kind, rows, chunks, lines=sent)


def _pdf(path: Path, per_call: int, max_pages: int) -> Document:
    from pypdf import PdfReader, PdfWriter

    data = path.read_bytes()
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("password-protected PDF")
        pages = len(reader.pages)
    except Unreadable:
        raise
    except Exception as e:
        raise Unreadable(f"damaged PDF: {type(e).__name__}") from e
    if pages > max_pages:
        raise TooLarge(f"{pages} pages, above {max_pages}")
    top = ""
    if pages > per_call:
        try:
            top = "\n".join((reader.pages[0].extract_text() or "").splitlines()[:TOP_LINES])
        except Exception:  # a scanned page has no text: later pieces go without it
            top = ""
    chunks = []
    parts = -(-pages // per_call)
    for start in range(0, pages, per_call):
        end = min(start + per_call, pages)
        if pages <= per_call:
            content = data
        else:
            writer = PdfWriter()
            for page in reader.pages[start:end]:
                writer.add_page(page)
            buf = io.BytesIO()
            writer.write(buf)
            content = buf.getvalue()
        # no page numbers of the whole file here: the model counts pages within its piece
        text = f"FILE: {path.name}" + (f", part {start // per_call + 1} of {parts}" if parts > 1 else "") + f" ({end - start} pages)"
        if start and top:
            text += f"\nTOP OF THE FILE'S FIRST PAGE (for the column names; extract nothing from these lines):\n{top}"
        chunks.append(Chunk(f"pages {start + 1}-{end}", text, (f"{path.stem}_p{start + 1}-{end}.pdf", content, MIME["pdf"]),
                            first_page=start + 1, pages=end - start))
    return Document("pdf", pages, chunks)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(sep=" ", timespec="minutes")
    if isinstance(v, date):
        return v.isoformat()
    return " ".join(str(v).split())[:120]  # one line per row: no line breaks inside a cell


@dataclass
class Line:
    row: int  # the row number in the sheet (the first one, for merged rows)
    cells: list[str]
    count: int = 1  # identical rows this line stands for

    @property
    def text(self) -> str:
        return f"row {self.row}" + (f" ({self.count} identical rows)" if self.count > 1 else "") + ": " + " | ".join(self.cells)


def _lines(rows) -> list[Line]:
    """Every row with something in it."""
    out = []
    for n, row in enumerate(rows, start=1):
        cells = [_cell(v) for v in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            out.append(Line(n, cells))
    return out


# Column names that mark a header row, and the columns that tell otherwise identical devices apart
HEADER_WORDS = {"model", "models", "processor", "cpu", "ram", "memory", "ssd", "hdd", "storage", "brand", "make",
                "serial", "gen", "generation", "screen", "display", "qty", "quantity", "price", "rate", "condition",
                "grade", "config", "configuration", "description", "item", "product"}
ID_HEADER = re.compile(r"(s|sr|sl)\.?\s*no\.?|no\.?|#|.*serial.*|asset.*|imei.*|service\s*tag.*|barcode.*")
QTY_HEADER = re.compile(r"(qty|quantity|nos|pcs|pieces|units?)\b.*")


def _is_id(header: str, values: list[str]) -> bool:
    """A serial-number or running-number column: by its name, or by values all different that count up (1, 2,
    3...) or look like serial numbers (one upper-case word of 7+ letters and digits)."""
    if ID_HEADER.fullmatch(header.strip().lower()):
        return True
    filled = [v for v in values if v]
    if len(filled) < 5 or len(set(filled)) < len(filled):
        return False
    if all(v.isdigit() for v in filled):
        return [int(v) for v in filled] == list(range(int(filled[0]), int(filled[0]) + len(filled)))
    return all(re.fullmatch(r"[A-Z0-9-]{7,}", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v) for v in filled)


def merge_repeats(lines: list[Line]) -> list[Line]:
    """A list with one row per device, as one line per distinct device with its count. From the header row on,
    serial-number and running-number columns are left out, so identical devices compare equal. A sheet with no
    recognisable header, with a quantity column (its rows already count), or with nothing repeated stays as it is."""
    head = next((i for i, line in enumerate(lines[:15])
                 if sum(bool(set(re.findall(r"[a-z]+", c.lower())) & HEADER_WORDS) for c in line.cells) >= 2), None)
    if head is None or any(QTY_HEADER.fullmatch(c.strip().lower()) for c in lines[head].cells):
        return lines
    header, data = lines[head].cells, lines[head + 1:]
    width = max(len(line.cells) for line in lines[head:])
    ids = {j for j in range(width) if _is_id(header[j] if j < len(header) else "",
                                             [line.cells[j] if j < len(line.cells) else "" for line in data])}

    def kept(cells: list[str]) -> list[str]:
        out = [c for j, c in enumerate(cells) if j not in ids]
        while out and not out[-1]:
            out.pop()
        return out

    merged: dict[tuple, Line] = {}
    for line in data:
        cells = kept(line.cells)
        if not any(cells):
            continue  # nothing but a serial number
        key = tuple(c.lower() for c in cells)
        if key in merged:
            merged[key].count += 1
        else:
            merged[key] = Line(line.row, cells)
    if all(m.count == 1 for m in merged.values()):
        return lines
    return [*lines[:head], Line(lines[head].row, kept(header)), *merged.values()]


def _xlsx(path: Path, source_sheet: str | None) -> dict[str, list[Line]]:
    """The sheets with something in them; only those whose name holds `source_sheet`, when any does."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(path.read_bytes()), data_only=True)  # formulas as Excel last calculated them; any file name
    except Exception as e:
        raise Unreadable(f"damaged Excel file: {type(e).__name__}") from e
    try:
        marked = [ws for ws in wb.worksheets if source_sheet and source_sheet.lower() in ws.title.lower()]
        return {ws.title: lines for ws in marked or wb.worksheets if (lines := _lines(ws.iter_rows(values_only=True)))}
    finally:
        wb.close()


def _csv(path: Path) -> list[Line]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise Unreadable("CSV in an unknown text encoding")
    return _lines(csv.reader(io.StringIO(text)))
