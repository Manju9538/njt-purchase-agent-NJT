"""Record writers: CSV and Google Sheets. Client-agnostic: the caller names the tabs and columns.

Google Sheets writes are idempotent. Rows are keyed by the first column (hidden), so a re-run updates
the same rows instead of adding new ones. Columns people edit (buyer_columns) come last; they are
written once, when the row is added, and never touched again.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import gspread
from gspread.utils import rowcol_to_a1


class SheetLayoutChanged(RuntimeError):
    """A tab's header row isn't the one this code writes; fix or clear the tab by hand."""


class Upserted(NamedTuple):
    updated: int
    added: int
    existing: set[str]  # the row keys the tab held before this write


def write_csv(path: Path, rows: list[dict], columns: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _cell(value):
    return "" if value is None else value


class GoogleSheet:
    def __init__(self, sheet_id: str, key_path: Path) -> None:
        self.book = gspread.service_account(filename=str(key_path)).open_by_key(sheet_id)

    def rows(self, tab: str) -> list[dict]:
        """A tab's rows as {header: value} (values as the sheet shows them); [] when the tab doesn't exist."""
        try:
            values = self.book.worksheet(tab).get_all_values()
        except gspread.WorksheetNotFound:
            return []
        if not values:
            return []
        header = values[0]
        return [dict(zip(header, row)) for row in values[1:] if any(row)]

    def ensure(self, tab: str, header: Sequence[str]) -> None:
        """A tab people maintain (no hidden key): created with its header if missing; columns it lacks are added
        at the end of its header. Nothing else in it is touched."""
        try:
            ws = self.book.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = self.book.add_worksheet(tab, rows=100, cols=len(header))
        current = [c for c in ws.row_values(1)]
        if not any(current):
            ws.update([list(header)], "A1")
        elif lacking := [c for c in header if c not in current]:
            if len(current) + len(lacking) > ws.col_count:
                ws.add_cols(len(current) + len(lacking) - ws.col_count)
            ws.update([lacking], rowcol_to_a1(1, len(current) + 1))

    def set_where(self, tab: str, column: str, match, values: dict) -> int:
        """In a tab people keep, set some cells of every row whose `column` value satisfies `match`. A value that is
        a function gets the cell's current value and returns the new one (to add to a note, not replace it).
        Returns how many rows matched."""
        ws = self.book.worksheet(tab)
        rows = ws.get_all_values()
        header = rows[0]
        at = header.index(column)
        hits = [(n, row) for n, row in enumerate(rows[1:], start=2) if len(row) > at and match(row[at])]
        updates = [{"range": rowcol_to_a1(n, header.index(k) + 1),
                    "values": [[v(row[header.index(k)] if header.index(k) < len(row) else "") if callable(v) else v]]}
                   for n, row in hits for k, v in values.items() if k in header]
        if updates:
            ws.batch_update(updates)
        return len(hits)

    def append(self, tab: str, row: dict) -> None:
        """Add a row at the bottom of a tab people keep, under its header."""
        ws = self.book.worksheet(tab)
        header = ws.row_values(1)
        ws.append_row([_cell(row.get(c)) for c in header], value_input_option="USER_ENTERED")

    def checkbox(self, tab: str, column: str) -> None:
        """Make a column (below the header) a checkbox, so buyers tick rather than type."""
        ws = self.book.worksheet(tab)
        c = ws.row_values(1).index(column)
        self.book.batch_update({"requests": [{"setDataValidation": {
            "range": {"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": c, "endColumnIndex": c + 1},
            "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}}]})

    def upsert(self, tab: str, rows: list[dict], columns: Sequence[str],
               buyer_columns: Sequence[str] = ()) -> Upserted:
        """Creates the tab and its header if missing. Two rows with one key would overwrite each other,
        so that stops the write."""
        header = [*columns, *buyer_columns]
        try:
            ws = self.book.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = self.book.add_worksheet(tab, rows=max(100, len(rows) + 1), cols=len(header))
        values = ws.get_all_values()
        if not values or not any(values[0]):
            ws.update([header], "A1")
            ws.hide_columns(0, 1)  # the row key
            values = [header]
        elif values[0][: len(header)] != header:
            current = [c for c in values[0] if c]
            if current != header[: len(current)]:
                raise SheetLayoutChanged(f"tab {tab!r}: the header row differs from the expected columns")
            if len(header) > ws.col_count:  # columns added since the tab was made: extend its header
                ws.add_cols(len(header) - ws.col_count)
            ws.update([header[len(current):]], rowcol_to_a1(1, len(current) + 1))
            values[0] = header

        at = {}
        for n, existing in enumerate(values[1:], start=2):
            if existing and existing[0]:
                at.setdefault(existing[0], n)
        keys = [str(_cell(row.get(columns[0]))) for row in rows]
        if len(set(keys)) != len(keys):
            raise ValueError(f"tab {tab!r}: duplicate row keys in one write")
        updates, new = [], []
        for row in rows:
            cells = [_cell(row.get(c)) for c in columns]
            if (n := at.get(str(cells[0]))) is not None:  # agent columns only: buyer edits survive
                updates.append({"range": f"A{n}:{rowcol_to_a1(n, len(columns))}", "values": [cells]})
            else:
                new.append(cells + [_cell(row.get(c)) for c in buyer_columns])
        if updates:
            ws.batch_update(updates)
        if new:  # written below the last row; the API's own append can overwrite the header
            start = len(values) + 1
            if (end := start + len(new) - 1) > ws.row_count:
                ws.add_rows(end - ws.row_count)
            ws.update(new, f"A{start}")
        return Upserted(len(updates), len(new), set(at))
