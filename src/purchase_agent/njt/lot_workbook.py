"""A lot's quotation workbook (DEC-091), laid out like NJT's own lot quotations (Summary, Details, the pricing basis,
the seller's original sheets) so buyers read it as they read theirs. Values come from the agent's pricing (the
same Target-ROCE template); the one live part is the Grade: As Is by default, switchable to Grade A per line, and
the line's Quote Price and Total follow.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from purchase_agent.core.documents import Line
from purchase_agent.njt.extract import FileLayout
from purchase_agent.njt.lots import QuoteLine, detail_columns
from purchase_agent.njt.specs import words as specs_words

HEADER_FILL = PatternFill("solid", fgColor="0D77B6")  # NJT's quotations: Denim Blue headers, white text
EDITABLE_FILL = PatternFill("solid", fgColor="FFF3E0")  # and light orange for cells a person changes
FONT, BOLD = Font(name="Urbanist", size=9), Font(name="Urbanist", size=9, bold=True)
HEADER_FONT = Font(name="Urbanist", size=9, bold=True, color="FFFFFF")
NOTE_FONT = Font(name="Urbanist", size=9, italic=True, color="808080")
MONEY = "#,##0"
SUMMARY = ["Ref Sheet", "Type", "Brand-Model", "Processor", "Ram", "Storage", "Disp Size", "Touch/No-Touch", "Series",
           "Working/Not Working", "GPU (GB)", "Seller Grade", "Qty", "Quote As Is", "Quote Grade A", "Grade",
           "Quote Price", "Total", "Their Price", "Fits To Purchase", "Assumed", "Note", "Spec Check", "As Listed"]
COL = {name: chr(ord("A") + i) for i, name in enumerate(SUMMARY)}
HEADER_ROW = 3  # row 1 says what the quotation is; the column names on row 3


def file_name(trader: str, units: int, when: datetime) -> str:
    """NJT's naming: <Supplier>-<units>-dd-Mon-yyyy.xlsx."""
    supplier = re.sub(r'[\\/:*?"<>|]+', "", trader).strip() or "Trader"
    return f"{supplier}-{units}-{when:%d-%b-%Y}.xlsx"


def _sheet_title(name: str, taken: set[str]) -> str:
    title = re.sub(r"[\[\]:*?/\\]", "", name)[:31] or "Sheet"
    n = 2
    while title in taken:
        title = f"{title[:28]}~{n}"
        n += 1
    taken.add(title)
    return title


def _header(ws, row: int, names: list[str]) -> None:
    for col, name in enumerate(names, start=1):
        cell = ws.cell(row, col, name)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL


def write(path: Path, *, title: str, lines: list[QuoteLine], totals: dict, cash_factor: float,
          raw: dict[str, list[Line]], layout: FileLayout | None, basis: list[tuple[str, str]],
          details_from: dict[str, list[Line]] | None = None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    taken = {"Summary", "Details", "Pricing basis"}
    ws.cell(1, 1, title).font = NOTE_FONT
    _header(ws, HEADER_ROW, SUMMARY)
    grade = DataValidation(type="list", formula1='"As Is,Grade A"', allow_blank=False)
    ws.add_data_validation(grade)
    first = HEADER_ROW + 1
    for n, q in enumerate(lines):
        r = first + n
        lab = q.labels
        values = {
            "Ref Sheet": ", ".join(dict.fromkeys(s for s, _ in q.units if s)), "Type": lab.get("type", ""),
            "Brand-Model": " ".join(filter(None, [q.brand, q.model])), "Processor": lab.get("processor", ""),
            "Ram": lab.get("ram", ""), "Storage": lab.get("storage", ""), "Disp Size": lab.get("display"),
            "Touch/No-Touch": lab.get("touch", ""), "Series": lab.get("series", ""),
            "Working/Not Working": lab.get("working", ""), "GPU (GB)": lab.get("gpu_gb"),
            "Seller Grade": q.seller_grade, "Qty": q.qty, "Quote As Is": q.quote_as_is,
            "Quote Grade A": q.quote_grade_a, "Grade": "As Is", "Their Price": q.their_price, "Fits To Purchase": q.fits or None,
            "Assumed": q.assumed, "Note": q.note, "Spec Check": specs_words(q.spec), "As Listed": q.as_listed,
        }
        for col, name in enumerate(SUMMARY, start=1):
            if name in values:
                ws.cell(r, col, values[name])
        c = COL
        ws[f"{c['Quote Price']}{r}"] = (f'=IF({c["Grade"]}{r}="Grade A",{c["Quote Grade A"]}{r},'
                                        f'{c["Quote As Is"]}{r})') if q.priced else None
        ws[f"{c['Total']}{r}"] = f'=IF({c["Quote Price"]}{r}="","",{c["Qty"]}{r}*{c["Quote Price"]}{r})' if q.priced else None
        ws[f"{c['Grade']}{r}"].fill = EDITABLE_FILL
        grade.add(f"{c['Grade']}{r}")
    last = first + len(lines) - 1
    t = last + 1
    c = COL
    ws[f"{c['Brand-Model']}{t}"] = "TOTAL"
    ws[f"{c['Qty']}{t}"] = f"=SUM({c['Qty']}{first}:{c['Qty']}{last})"
    ws[f"{c['Total']}{t}"] = f"=SUM({c['Total']}{first}:{c['Total']}{last})"
    ws[f"{c['Quote Price']}{t}"] = (f'=IFERROR({c["Total"]}{t}/SUMIF({c["Quote Price"]}{first}:{c["Quote Price"]}{last},'
                                    f'">0",{c["Qty"]}{first}:{c["Qty"]}{last}),"")')
    ws[f"{c['Brand-Model']}{t + 1}"] = f"Cash equivalent (total / {cash_factor:g})"
    ws[f"{c['Total']}{t + 1}"] = f"={c['Total']}{t}/{cash_factor:g}"
    ws[f"{c['Brand-Model']}{t + 2}"] = "Units not priced (a person prices them)"
    ws[f"{c['Qty']}{t + 2}"] = totals["units_not_priced"]
    for row in ws.iter_rows(min_row=first, max_row=t + 2):
        for cell in row:
            cell.font = BOLD if cell.row >= t else FONT
            if cell.column_letter in (c["Quote As Is"], c["Quote Grade A"], c["Quote Price"], c["Total"]):
                cell.number_format = MONEY
    ws.freeze_panes = f"A{first}"

    details = wb.create_sheet("Details")
    _details(details, lines, details_from or raw, layout)  # DEC-114: with each unit's inspection, when joined
    basis_ws = wb.create_sheet("Pricing basis")
    for n, (label, value) in enumerate(basis, start=1):
        basis_ws.cell(n, 1, label).font = BOLD
        basis_ws.cell(n, 2, value).font = FONT
    for name, rows in raw.items():  # the seller's sheets, values only, at their own row numbers
        src = wb.create_sheet(_sheet_title(f"SRC - {name}", taken))
        for line in rows:
            for col, value in enumerate(line.cells, start=1):
                if value:
                    src.cell(line.row, col, value)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _details(ws, lines: list[QuoteLine], raw: dict[str, list[Line]], layout: FileLayout | None) -> None:
    """One row per unit: where it is in the seller's file, its Summary line, and its own columns (serial, grade,
    working, condition notes) as the seller wrote them."""
    by_row = {name: {line.row: line for line in rows} for name, rows in raw.items()}
    headers = {name: next((line for line in rows if line.row == _header_row(layout, name)), None) for name, rows in raw.items()}
    own: list[str] = []  # the unit columns' names, across sheets
    cols = {name: detail_columns(layout, name) for name in raw}
    for name, picked in cols.items():
        head = headers.get(name)
        for j, _ in picked:
            label = (head.cells[j] if head and j < len(head.cells) else "") or f"column {j + 1}"
            if label not in own:
                own.append(label)
    _header(ws, 1, ["Ref Sheet", "Row", "Summary Line", "Brand-Model", *own])
    r = 2
    for n, q in enumerate(lines, start=HEADER_ROW + 1):
        for sheet, row in q.units:
            ws.cell(r, 1, sheet)
            ws.cell(r, 2, row)
            ws.cell(r, 3, n)
            ws.cell(r, 4, " ".join(filter(None, [q.brand, q.model])))
            line, head = by_row.get(sheet, {}).get(row), headers.get(sheet)
            for j, _ in cols.get(sheet, []):
                label = (head.cells[j] if head and j < len(head.cells) else "") or f"column {j + 1}"
                if line and j < len(line.cells) and line.cells[j]:
                    ws.cell(r, 5 + own.index(label), line.cells[j])
            r += 1
    ws.freeze_panes = "A2"


def _header_row(layout: FileLayout | None, sheet: str) -> int | None:
    found = next((s for s in (layout.sheets if layout else []) if s.sheet == sheet), None)
    return found.header_row if found else None
