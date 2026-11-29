"""A lot's quotation workbook (DEC-091, DEC-123): NJT's own quotation template ("NJ Quotation Template - ROCE", the
file NJT's lot-quotation skill fills) with the lot's lines, so buyers read and check it as they do theirs.

- Summary A-P is the quote, the part a seller may see (qty and price per config); Q is blank; R onward is the
  working: the template's own formulas over the Assumptions sheet's named ranges. A buyer may change a line's
  processor, RAM, storage, touch, working or grade from its drop-downs, or a value on Assumptions, and the line
  recalculates. Beside each line, the engine's own quotes and a Check column (0: the formulas agree with the agent).
- Assumptions is the template's, with the numbers the agent priced with in place of the template's: the master's
  selling prices, RAM and storage rates, K, C and GST (DEC-033).
- Then Details (a row per unit), the pricing basis and the seller's original sheets.

Without the template (tests, a pricing sheet that isn't loaded) the same layout with the engine's quotes as values.
"""

from __future__ import annotations

import re
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.workbook.properties import CalcProperties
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
# The template's Summary columns A-AG (its header row); Q, the separator, has no name
TEMPLATE_HEADERS = [
    "Ref Sheet", "Type", "Brand-Model", "Processor", "Gen", "Ram", "Storage", "Disp Size", "Touch/No-Touch", "Series",
    "Working/Not Working", "GPU (GB)", "Qty", "Quote Price", "Total", "Grade", "", "SP Config", "Base SP @ Std", "K", "C",
    "Base CP @ Std (K x SP - C)", "CP Adj (series, screen, touch, GPU)", "CP @ Std Config", "SP ((CP + C) / K)",
    "Std RAM Value", "Std SSD Value", "Processor Value", "RAM Value", "Storage Value", "Landed CP", "Expected EBITDA",
    "ROE at Quote"]
# The agent's columns after them (AH onward)
AGENT_HEADERS = ["Agent Quote As Is", "Agent Quote Grade A", "Check", "Seller Grade", "Their Price", "Fits To Purchase",
                 "Assumed", "Note", "Price Source", "Spec Check", "As Listed"]  # Price Source: DEC-197
COL = {name: get_column_letter(i) for i, name in enumerate([*TEMPLATE_HEADERS, *AGENT_HEADERS], start=1) if name}
WORKING = ["N", "O", *[get_column_letter(c) for c in range(18, 34)]]  # the template's formula columns: N, O, R..AG
FIRST = 2  # the first line's row, as in the template
TABLES = {  # the named ranges the agent fills with its own numbers: (type, kind) → name, as in pricing.TABLES
    ("Laptop", "processor"): "Laptop_Processor_SP", ("Laptop", "ram"): "Laptop_RAM_Price",
    ("Laptop", "storage"): "Laptop_SSD_Price", ("Desktop", "processor"): "Desktop_Processor_SP",
    ("Desktop", "ram"): "Desktop_RAM_Price", ("Desktop", "storage"): "Desktop_SSD_Price",
}
FACTOR = '*IF($B{r}="Mac",Mac_Factor,IF($B{r}="Chromebook",Chromebook_Factor,1))'  # the template's Mac factor, on SP
INTERNAL = ("Columns from R onward are NJT's internal working; so are the Assumptions, Details and Pricing basis "
            "sheets. Hide or delete them before sharing the quote outside NewJaisa.")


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
        cell = ws.cell(row, col, name or None)
        if name:
            cell.font, cell.fill = HEADER_FONT, HEADER_FILL


@dataclass
class _Template:
    """What the quotation takes from NJT's template: its Summary header and row formulas, and its workbook."""
    header: list[str]
    formulas: dict[str, dict[str, str]]  # Laptop / Desktop → column → formula, as written in the template's row
    rows: dict[str, int]  # the template row each kind's formulas come from
    wb: openpyxl.Workbook

    def row(self, type_: str, r: int) -> dict[str, str]:
        """The template's formulas for a line of this type in row r. A Mac or Chromebook takes its factor on the
        base CP, NJT's interim rule the engine applies (DEC-033), instead of the template's factor on SP."""
        kind = "Desktop" if type_ == "Desktop" else "Laptop"
        src = self.rows[kind]
        out = {col: re.sub(rf"(\$[A-Z]{{1,3}}){src}(?![0-9])", rf"\g<1>{r}", f) for col, f in self.formulas[kind].items()}
        if type_ in ("Mac", "Chromebook") and FACTOR.format(r=r) in out.get("S", "") and \
                out.get("V") == f'=IF($S{r}="","",$T{r}*$S{r}-$U{r})':
            out["S"] = out["S"].replace(FACTOR.format(r=r), "")
            out["V"] = f'=IF($S{r}="","",($T{r}*$S{r}-$U{r}){FACTOR.format(r=r)})'
        return out


def _template(engine) -> _Template | None:
    """NJT's template, as the engine read it; None without one (a test sheet, or no engine)."""
    path = getattr(engine, "path", None)
    if not (path and getattr(engine, "tables", None) and Path(path).exists()):
        return None
    wb = openpyxl.load_workbook(path)
    ts = wb["Summary"]
    header = [str(ts.cell(1, c).value or "") for c in range(1, len(TEMPLATE_HEADERS) + 1)]
    rows = {kind: next((r for r in range(2, ts.max_row + 1) if ts[f"B{r}"].value == kind), None)
            for kind in ("Laptop", "Desktop")}
    if rows["Laptop"] is None:
        return None
    from purchase_agent.njt.pricing import _formula_text

    formulas = {kind: {col: _formula_text(ts[f"{col}{r}"].value) or "" for col in WORKING}
                for kind, r in rows.items() if r}
    if rows["Desktop"] is None:  # no desktop row: the laptop formulas with the desktop tables, as the engine reads them
        rows["Desktop"] = rows["Laptop"]
        formulas["Desktop"] = {col: f.replace("Laptop", "Desktop") for col, f in formulas["Laptop"].items()}
    return _Template(header, formulas, rows, wb)


def _assumptions(wb: Workbook, engine, tpl: _Template) -> dict[str, str]:
    """The template's Assumptions sheet, with the agent's numbers where the engine reads the master's: every rate
    table, K and C for each grade, and GST. Returns where each named range now is."""
    from purchase_agent.njt.vocabulary import clean

    src = tpl.wb["Assumptions"]
    a = wb.create_sheet("Assumptions", 1)
    for row in src.iter_rows():
        for c in row:
            if c.value is None and not c.has_style:
                continue
            n = a.cell(c.row, c.column, c.value)
            if c.has_style:
                n.font, n.fill, n.border = copy(c.font), copy(c.fill), copy(c.border)
                n.alignment, n.number_format = copy(c.alignment), c.number_format
    for key, dim in src.column_dimensions.items():
        a.column_dimensions[key].width = dim.width
    names = {name: d.attr_text for name, d in tpl.wb.defined_names.items()}

    def bounds(name: str) -> tuple[int, int, int, int]:
        return range_boundaries(names[name].split("!")[1].replace("$", ""))

    for (type_, kind), name in TABLES.items():  # the engine's tables, the master's numbers merged in (VLOOKUP order)
        rows = engine.tables[type_, kind]
        c1, r1, c2, r2 = bounds(name)
        for r in range(r1, max(r2, r1 + len(rows) - 1) + 1):
            for c in range(c1, c2 + 1):
                a.cell(r, c).value = None
        for i, values in enumerate(rows):
            for j in range(c2 - c1 + 1):
                a.cell(r1 + i, c1 + j, values[j] if j < len(values) else None)
        end = r1 + max(len(rows), 1) - 1
        names[name] = f"Assumptions!${get_column_letter(c1)}${r1}:${get_column_letter(c2)}${end}"
    c1, r1, c2, _ = bounds("Grade_Keys")
    keys = [clean(a.cell(r1, c).value or "") for c in range(c1, c2 + 1)]
    for name, values in (("K_by_Grade", engine.k), ("C_by_Grade", engine.c)):  # the master's K and C (DEC-033)
        k1, kr, _, _ = bounds(name)
        for i, key in enumerate(keys):
            if key in values:
                a.cell(kr, k1 + i).value = values[key]
    g1, gr, _, _ = bounds("GST_Pct")
    a.cell(gr, g1).value = engine.gst
    for name, ref in names.items():
        wb.defined_names[name] = DefinedName(name, attr_text=ref)
    return names


def _key_column(ref: str) -> str:
    """'Assumptions!$A$38:$D$85' → '=Assumptions!$A$38:$A$85': a table's labels, for a drop-down."""
    sheet, cells = ref.split("!")
    c1, r1, _, r2 = range_boundaries(cells.replace("$", ""))
    col = get_column_letter(c1)
    return f"={sheet}!${col}${r1}:${col}${r2}"


def write(path: Path, *, title: str, lines: list[QuoteLine], totals: dict, cash_factor: float,
          raw: dict[str, list[Line]], layout: FileLayout | None, basis: list[tuple[str, str]],
          details_from: dict[str, list[Line]] | None = None, engine=None) -> Path:
    tpl = _template(engine)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    taken = {"Summary", "Assumptions", "Details", "Pricing basis"}
    _header(ws, 1, [*(tpl.header if tpl else TEMPLATE_HEADERS), *AGENT_HEADERS])
    ws["Q1"].comment = Comment(INTERNAL, "NJT purchase agent")
    names = _assumptions(wb, engine, tpl) if tpl else {}

    def dropdown(formula: str, title_: str) -> DataValidation:
        dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True, errorTitle="Not allowed",
                            error=f"Pick a {title_} from the list: it must be in the Assumptions tables.")
        ws.add_data_validation(dv)
        return dv

    grade = dropdown('"As Is,Grade A"', "grade")
    fixed = {"touch": dropdown('"Touch,No-Touch"', "touch"), "working": dropdown('"Working,Not Working"', "working")}
    by_type: dict[tuple[str, str], DataValidation] = {}
    c = COL
    for n, q in enumerate(lines):
        r = FIRST + n
        lab = q.labels or {}
        type_ = lab.get("type", "")
        gen = engine.generation("Desktop" if type_ == "Desktop" else "Laptop", lab["processor"]) \
            if tpl and lab.get("processor") else None
        values = {
            "Ref Sheet": ", ".join(dict.fromkeys(s for s, _ in q.units if s)), "Type": type_,
            "Brand-Model": " ".join(filter(None, [q.brand, q.model])), "Processor": lab.get("processor", ""),
            "Gen": f"{int(gen)}TH" if gen else "", "Ram": lab.get("ram", ""), "Storage": lab.get("storage", ""),
            "Disp Size": lab.get("display"), "Touch/No-Touch": lab.get("touch", ""), "Series": lab.get("series", ""),
            "Working/Not Working": lab.get("working", ""), "GPU (GB)": lab.get("gpu_gb"), "Qty": q.qty, "Grade": "As Is",
            "Agent Quote As Is": q.quote_as_is, "Agent Quote Grade A": q.quote_grade_a, "Seller Grade": q.seller_grade,
            "Their Price": q.their_price, "Fits To Purchase": q.fits or None, "Assumed": q.assumed, "Note": q.note,
            "Price Source": q.source,
            "Spec Check": specs_words(q.spec), "As Listed": q.as_listed,
        }
        for name, value in values.items():
            ws[f"{c[name]}{r}"] = value
        if q.priced:
            engine_line = not q.source or q.source.startswith("engine")  # DEC-220 (E1): the ERP's price, or a fixed
            if tpl and engine_line:  # value, stands as it is: the template's formulas would work out the engine's
                for col, formula in tpl.row(type_, r).items():
                    ws[f"{col}{r}"] = formula or None
                table = "Desktop" if type_ == "Desktop" else "Laptop"
                for col, kind in (("D", "processor"), ("F", "ram"), ("G", "storage")):
                    if (table, kind) not in by_type:
                        by_type[table, kind] = dropdown(_key_column(names[TABLES[table, kind]]), kind)
                    by_type[table, kind].add(f"{col}{r}")
                fixed["touch"].add(f"I{r}")
                fixed["working"].add(f"K{r}")
            else:  # no template, or the ERP's or a fixed price: the agent's quotes, the grade choosing between them
                ws[f"N{r}"] = f'=IF($P{r}="Grade A",{c["Agent Quote Grade A"]}{r},{c["Agent Quote As Is"]}{r})'
                ws[f"O{r}"] = f'=IF($N{r}="","",$N{r}*$M{r})'
            agent = f'IF($P{r}="Grade A",{c["Agent Quote Grade A"]}{r},{c["Agent Quote As Is"]}{r})'
            ws[f"{c['Check']}{r}"] = f'=IF($N{r}="","",$N{r}-{agent})'
        ws[f"P{r}"].fill = EDITABLE_FILL
        grade.add(f"P{r}")
    last = FIRST + len(lines) - 1
    t = last + 1
    ws[f"C{t}"] = "TOTAL"
    ws[f"M{t}"] = f"=SUM(M{FIRST}:M{last})"
    ws[f"O{t}"] = f"=SUM(O{FIRST}:O{last})"
    ws[f"N{t}"] = f'=IFERROR(O{t}/SUMIF(N{FIRST}:N{last},">0",M{FIRST}:M{last}),"")'
    if tpl:  # the lot's expected EBITDA: per unit × qty, as the skill's TOTAL row
        ws[f"AF{t}"] = f"=SUMPRODUCT(AF{FIRST}:AF{last},M{FIRST}:M{last})"
    ws[f"C{t + 1}"] = f"Cash equivalent (total / {cash_factor:g})"
    ws[f"O{t + 1}"] = f"=O{t}/{cash_factor:g}"
    ws[f"C{t + 2}"] = "Units not priced (a person prices them)"
    ws[f"M{t + 2}"] = totals["units_not_priced"]
    pct = {"T": "0.0000", "AG": "0%"}
    money = {"N", "O", "S", *[get_column_letter(i) for i in range(21, 33)], c["Agent Quote As Is"],
             c["Agent Quote Grade A"], c["Check"]}
    for row in ws.iter_rows(min_row=FIRST, max_row=t + 2):
        for cell in row:
            cell.font = BOLD if cell.row >= t else FONT
            col = cell.column_letter
            if col in pct:
                cell.number_format = pct[col]
            elif col in money:
                cell.number_format = MONEY
    widths = [12, 9, 26, 13, 6, 12, 10, 7, 10, 8, 12, 8, 6, 10, 11, 8, 3, 8, 9, 7, 8, 10, 10, 10, 10, 9, 9, 10, 9, 9, 10,
              10, 8, 10, 10, 8, 14, 12, 10, 26, 30, 30, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "D2"

    details = wb.create_sheet("Details")
    _details(details, lines, details_from or raw, layout)  # DEC-114: with each unit's inspection, when joined
    basis_ws = wb.create_sheet("Pricing basis")
    for n, (label, value) in enumerate([*basis, ("Sharing", INTERNAL)], start=1):
        basis_ws.cell(n, 1, label).font = BOLD
        basis_ws.cell(n, 2, value).font = FONT
    basis_ws.cell(n + 2, 1, title).font = NOTE_FONT
    for name, rows in raw.items():  # the seller's sheets, values only, at their own row numbers
        src = wb.create_sheet(_sheet_title(f"SRC - {name}", taken))
        for line in rows:
            for col, value in enumerate(line.cells, start=1):
                if value:
                    src.cell(line.row, col, value)
    wb.calculation = CalcProperties(fullCalcOnLoad=True)  # no cached results: Excel and Sheets work every formula out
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
    for n, q in enumerate(lines, start=FIRST):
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
