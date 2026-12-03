"""Deterministic pricing engine for NJT's Target-ROCE quotation (DEC-019, DEC-031, DEC-033).

For an offer it computes what one Summary row of "NJ Quotation Template - ROCE" computes:
  R   SP config        16/512 when the processor row's generation >= Gen_16_512, else 8/256
  S   base SP          the processor's selling price at that config
  T U K and C          for the type and grade (As Is when the grade has no column)
  V   base CP          K × SP − C
  W   CP additions     series (Premium, Entry), screen (< 14", >= 15"), touch, and
                       (GPU GB ÷ 2, rounded down) × the GPU amount, all in rupees
  X   CP               V + W
  Z AA std RAM and SSD values of the standard config's RAM and SSD
  AB  processor value  X − Z − AA
  AC AD                values of the offered RAM and storage
  N   quote            ROUND(MAX(floor, MAX(0, AB) × not-working % + AC + AD − std deduction), 0)

Numbers come from the master quotation sheet, NJT's main sheet (DEC-033): selling prices, K and C,
RAM and storage rates, and the GST rate. What the master lacks comes from the template: processor
generations, RAM rates by DDR type and the quote settings (named ranges). Where both hold a value,
the master's wins; `differences` lists where the template disagrees or fills a gap. Loaded without a
master (test copies), every number comes from the template.

The template's Summary formulas are checked against the ones mirrored here; if NJT changes them,
loading fails (SheetChanged) rather than pricing with stale logic. The quote includes GST (answered): cash target = quote ÷ (1 + the master's GST %). The old Proposal Form's RAM check still
rejects impossible CPU/RAM combinations. NJT's interim Mac and Chromebook rule lives in
pricing_extras.py. See handover/pricing_logic.md.
"""

from __future__ import annotations

import hashlib
import math
import re
import warnings
from pathlib import Path
from typing import Any, Literal

import openpyxl
from openpyxl.worksheet.formula import ArrayFormula
from pydantic import BaseModel

from purchase_agent.config import ROOT, PricingConfig
from purchase_agent.njt import pricing_extras
from purchase_agent.njt.pricing_legacy import ram_check, sheet_generation, sheets_round
from purchase_agent.njt.vocabulary import INTEL_TIERS, CpuTier, Pick, RoceVocabulary, clean, device_kind

SUMMARY = "Summary"
FIRST_ROW = 2
TYPES = {"laptop": "Laptop", "desktop": "Desktop"}
ROW_TYPES = ("Laptop", "Desktop", "Mac", "Chromebook")  # Summary column B; Mac and Chromebook use the laptop tables
GRADES = {"grade_a": "Grade A", "as_is": "As Is"}  # Grade B is never priced (DEC-023)
SERIES = {"premium": "Premium", "mid": "Mid", "entry": "Entry"}
VARIABLES = (
    "Gen_16_512", "NotWorking_Pct", "Std_Deduction", "Premium_Adj", "Entry_Adj", "Disp_LT14_Adj",
    "Disp_GE15_Adj", "Touch_Adj", "GPU_Adj_per_2GB", "Quote_Floor", "Mac_Factor", "Chromebook_Factor",
)
TABLES = {  # (type, kind): (named range, columns read)
    ("Laptop", "processor"): ("Laptop_Processor_SP", 4), ("Laptop", "ram"): ("Laptop_RAM_Price", 2),
    ("Laptop", "storage"): ("Laptop_SSD_Price", 2),
    ("Desktop", "processor"): ("Desktop_Processor_SP", 4), ("Desktop", "ram"): ("Desktop_RAM_Price", 2),
    ("Desktop", "storage"): ("Desktop_SSD_Price", 2),
}
# The master's rate tabs, located by their header labels (the master has no named ranges).
MASTER_RATES = {"Laptop": "laptop Rate", "Desktop": "Desktop Rate"}
MASTER_ROCE = "ROCE"

# The Summary formulas mirrored below, as they stand in a laptop row (written for row 2). Desktop
# rows are identical with "Laptop" → "Desktop". They hold no prices.
_CONTRACT = {
    "N": '=IF($AB2="","",ROUND(MAX(Quote_Floor,MAX(0,$AB2)*IF($K2="Not Working",NotWorking_Pct,1)'
         '+$AC2+$AD2-Std_Deduction),0))',
    "R": '=IF($D2="","",IF(IFERROR(VLOOKUP($D2,Laptop_Processor_SP,4,FALSE),0)>=Gen_16_512,"16/512","8/256"))',
    "S": '=IF($R2="","",IFERROR(VLOOKUP($D2,Laptop_Processor_SP,IF($R2="16/512",3,2),FALSE)'
         '*IF($B2="Mac",Mac_Factor,IF($B2="Chromebook",Chromebook_Factor,1)),""))',
    "T": '=INDEX(K_by_Grade,IFERROR(MATCH("Laptop "&$P2,Grade_Keys,0),MATCH("Laptop As Is",Grade_Keys,0)))',
    "U": '=INDEX(C_by_Grade,IFERROR(MATCH("Laptop "&$P2,Grade_Keys,0),MATCH("Laptop As Is",Grade_Keys,0)))',
    "V": '=IF($S2="","",$T2*$S2-$U2)',
    "W": '=IF($J2="Premium",Premium_Adj,0)+IF($J2="Entry",Entry_Adj,0)+IF(AND(ISNUMBER($H2),$H2<14),Disp_LT14_Adj,0)'
         '+IF(AND(ISNUMBER($H2),$H2>=15),Disp_GE15_Adj,0)+IF($I2="Touch",Touch_Adj,0)+INT(N($L2)/2)*GPU_Adj_per_2GB',
    "X": '=IF($V2="","",$V2+$W2)',
    "Z": '=IFERROR(VLOOKUP(IF($R2="16/512","16GB DDR4","8GB "&IF(IFERROR(VLOOKUP($D2,Laptop_Processor_SP,4,FALSE),0)'
         '>=7,"DDR4","DDR3")),Laptop_RAM_Price,2,FALSE),0)',
    "AA": '=IFERROR(VLOOKUP(IF($R2="16/512","512SSD","256SSD"),Laptop_SSD_Price,2,FALSE),0)',
    "AB": '=IF($X2="","",$X2-$Z2-$AA2)',
    "AC": '=IFERROR(VLOOKUP($F2,Laptop_RAM_Price,2,FALSE),0)',
    "AD": '=IFERROR(VLOOKUP($G2,Laptop_SSD_Price,2,FALSE),0)',
}
# Cached Summary columns and the Target field each one holds.
COLUMNS = {
    "S": "base_sp", "T": "k", "U": "c", "V": "base_cp", "W": "cp_adj", "X": "cp", "Z": "std_ram",
    "AA": "std_ssd", "AB": "processor_value", "AC": "ram_value", "AD": "storage_value", "N": "quote_inr",
}


class SheetChanged(RuntimeError):
    """NJT's template or master no longer matches what this engine reads. A human must review it."""


class RowLabels(BaseModel):
    """One Summary row's inputs as template labels (columns B, D, F, G, H, I, J, K, L)."""

    type: Literal["Laptop", "Desktop", "Mac", "Chromebook"]
    processor: str
    ram: str | None = None
    storage: str | None = None
    display: float | None = None
    touch: str | None = None  # "Touch" adds the touch amount
    series: str | None = None  # Premium | Mid | Entry; anything else adds nothing
    working: str | None = None  # "Not Working" applies the not-working %
    gpu_gb: float | None = None


class Target(BaseModel):
    """What one Summary row computes for one grade (columns R–AD, N), plus the cash target."""

    grade: str  # the K/C column used, e.g. "Laptop Grade A"
    sp_config: Literal["16/512", "8/256", "erp"]  # "erp": the ERP's own price (njt/erp_pricing.py, DEC-195)
    base_sp: float
    k: float
    c: float
    base_cp: float
    cp_adj: float
    cp: float
    std_ram: float
    std_ssd: float
    processor_value: float
    ram_value: float
    storage_value: float
    quote_inr: float  # column N: includes GST while pricing.target_includes_gst
    cash_target_inr: float
    at_floor: bool


class PriceQuery(BaseModel):
    """The structured offer fields pricing needs. Null means the trader didn't state it."""

    device_type: Literal["laptop", "desktop", "aio", "unknown"] | None = None
    brand: str | None = None
    model: str | None = None
    cpu_vendor: Literal["intel", "amd", "apple", "other"] | None = None
    cpu_tier: CpuTier | None = None
    cpu_gen: int | None = None
    ram_gb: float | None = None
    ram_type: Literal["ddr3", "ddr4", "ddr5"] | None = None
    storage_gb: float | None = None  # 0: "no SSD/HDD" written (DEC-051)
    storage_type: Literal["ssd", "nvme", "hdd"] | None = None
    storage2_gb: float | None = None  # a second drive, when two are written (DEC-051)
    storage2_type: Literal["ssd", "nvme", "hdd"] | None = None
    screen_in: float | None = None
    touch: bool | None = None
    series: Literal["premium", "mid", "entry"] | None = None
    working: bool | None = None
    gpu_gb: int | None = None
    screen_blank: bool = False  # a missing screen priced with no adjustment (the template's blank), whatever missing_screen says
    lot_rules: bool = False  # DEC-093, a lot's row priced as NJT's lot-quotation skill does: an SSD of 240-270 GB counts as
    # 256; a storage size the template lacks adds nothing (flagged) instead of going to Ask NJT


class PriceResult(BaseModel):
    status: Literal["priced", "incomplete", "ask_njt", "impossible_config"]
    labels: RowLabels | None = None
    targets: dict[str, Target] = {}  # grade_a and as_is
    missing_fields: list[str] = []
    reason: str | None = None
    flags: list[str] = []
    sheet_hash: str | None = None  # which files priced it (master + template)


def _formula_text(value: Any) -> str | None:
    """A formula as text, spelled the way Google Sheets writes it (LibreOffice writes FALSE())."""
    text = value.text if isinstance(value, ArrayFormula) else value
    if not isinstance(text, str):
        return None
    return text.replace("FALSE()", "FALSE").replace("TRUE()", "TRUE")


def _as_row2(formula: str | None, row: int) -> str | None:
    return None if formula is None else re.sub(rf"\b([A-Z]{{1,2}}){row}\b", r"\g<1>2", formula)


def _number(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _key(label: Any) -> str:
    """Labels match across the two sheets ignoring case and spaces ("16 GB DDR4" = "16GB DDR4")."""
    return clean(label).replace(" ", "")


def sheet_hash(template: Path, master: Path | None) -> str:
    """The pricing files' version, as records carry it."""
    digest = hashlib.sha256(template.read_bytes())
    if master:
        digest.update(master.read_bytes())
    return digest.hexdigest()[:12]


def _master_columns(ws) -> tuple[int, int, int, dict[str, int]]:
    """(label, 8/256 SP, 16/512 SP, {grade: buy column}) in a master rate tab, by header."""
    def col(row, text):
        return next(c.column for c in ws[row] if isinstance(c.value, str) and clean(c.value) == clean(text))
    buys = {clean(c.value): c.column for c in ws[1] if isinstance(c.value, str)
            and clean(c.value) in ("as is", "grade a", "grade b")
            and clean(ws.cell(2, c.column).value or "") != "no ram/ no hdd"}
    return col(1, "Generation"), col(3, "8/256 Selling"), col(3, "16/512 Selling"), buys


def _open(path: Path, formulas: bool):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # Google's data-validation extension
        return openpyxl.load_workbook(path, data_only=not formulas)


class PriceTemplate:
    def __init__(self, path: Path, cfg: PricingConfig, master: Path | None = None) -> None:
        self.path, self.master_path, self.cfg = path, master, cfg
        self.sheet_hash = sheet_hash(path, master)
        self._wf, self._wv = _open(path, True), _open(path, False)
        self.variables = {name: self._variable(name) for name in VARIABLES}
        keys = [clean(k) for k in self._cells("Grade_Keys")]
        self.tables = {key: self._table(name, width) for key, (name, width) in TABLES.items()}
        self.differences: list[str] = []  # where the template disagrees with or fills in for the master
        self._from_template: set[tuple[str, str, str]] = set()  # processor/storage labels priced on a template value
        if master:
            self._use_master(master, keys)
        else:
            self.k = dict(zip(keys, self._numbers("K_by_Grade")))
            self.c = dict(zip(keys, self._numbers("C_by_Grade")))
            self.gst = self._variable("GST_Pct")
        self._check_formulas()
        self.vocab = RoceVocabulary({
            (device, kind): [(row[0], row[1:]) for row in self.tables[TYPES[device], kind]]
            for device in TYPES for kind in ("processor", "ram", "storage")
        })

    @classmethod
    def load(cls, cfg: PricingConfig, template: Path | None = None, master: Path | None = None) -> PriceTemplate:
        """The production engine: the master's numbers, the template's formula and settings. Without paths,
        the files at pricing.template_path and master_path (njt/sources.py gives the current versions)."""
        paths = (template or ROOT / cfg.template_path, master or ROOT / cfg.master_path)
        for p in paths:
            if not p.exists():
                raise FileNotFoundError(f"pricing sheet not found: {p}")
        return cls(paths[0], cfg, master=paths[1])

    def master_grid(self) -> tuple[dict[tuple[str, str, str], float], list[str]]:
        """The master's own buy-price grid, {(tab, processor, grade): price}, and where this engine doesn't
        reproduce it. The master is the main sheet (DEC-033): for every processor it lists, the engine's
        8/256 and 16/512 selling prices must be the master's, and with the master's K and C they must give
        its buy prices, MAX(0, ROUND(K × 8/256 SP − C)). A processor only in the master is skipped here: the
        template has no generation for it, so it isn't priced, and `differences` lists it. Problems name
        tabs, processors and grades, never prices (Hard rule 5)."""
        if self.master_path is None:
            return {}, ["no master loaded"]
        wb = _open(self.master_path, formulas=False)
        grid: dict[tuple[str, str, str], float] = {}
        problems: list[str] = []
        for type_, title in MASTER_RATES.items():
            if title not in wb.sheetnames:
                problems.append(f"master tab {title} is missing")
                continue
            ws = wb[title]
            try:
                label_col, sp8_col, sp16_col, buys = _master_columns(ws)
            except StopIteration:
                problems.append(f"{title}: the Generation / 8/256 Selling / 16/512 Selling headers moved")
                continue
            procs = self.tables[type_, "processor"]
            known = {row[0].lower() for row in procs if isinstance(row[0], str)}
            for r in range(4, ws.max_row + 1):
                label, sp8, sp16 = (ws.cell(r, c).value for c in (label_col, sp8_col, sp16_col))
                if not (isinstance(label, str) and _number(sp8) is not None) or label.lower() not in known:
                    continue
                if self._lookup(procs, label, 2) != sp8 or (
                        _number(sp16) is not None and self._lookup(procs, label, 3) != sp16):
                    problems.append(f"{title} {label}: engine's selling price is not the master's")
                for grade, col in buys.items():
                    if _number(cached := ws.cell(r, col).value) is None:
                        continue
                    key = clean(f"{type_} {grade}")
                    grid[title, label, grade] = cached
                    if max(0, sheets_round(self.k[key] * sp8 - self.c[key], 0)) != cached:
                        problems.append(f"{title} {label} {grade}: buy price differs")
        if not grid:
            problems.append("no master buy prices found")
        return grid, problems

    # --- reading the template -------------------------------------------------------------

    def _range(self, name: str):
        if name not in self._wv.defined_names:
            raise SheetChanged(f"named range {name} is missing")
        sheet, ref = self._wv.defined_names[name].attr_text.split("!")
        cells = self._wv[sheet.strip("'")][ref.replace("$", "")]
        return cells if isinstance(cells, tuple) else ((cells,),)

    def _cells(self, name: str) -> list[Any]:
        return [cell.value for row in self._range(name) for cell in row]

    def _numbers(self, name: str) -> list[float]:
        values = [_number(v) for v in self._cells(name)]
        if None in values:
            raise SheetChanged(f"{name} holds a value that is not a number")
        return values

    def _variable(self, name: str) -> float:
        values = self._numbers(name)
        if len(values) != 1:
            raise SheetChanged(f"{name} is not a single cell")
        return values[0]

    def _table(self, name: str, width: int) -> list[tuple[Any, ...]]:
        rows = []
        for row in self._range(name):
            values = tuple(cell.value for cell in row[:width])
            if values[0] in (None, ""):
                continue
            if any(v not in (None, "") and _number(v) is None for v in values[1:]):
                raise SheetChanged(f"{name} has a non-numeric value for {values[0]!r}")
            rows.append(values)
        return rows

    # --- the master, NJT's main sheet (DEC-033) -------------------------------------------

    def _use_master(self, path: Path, keys: list[str]) -> None:
        wb = _open(path, False)
        roce = wb[MASTER_ROCE] if MASTER_ROCE in wb.sheetnames else None
        if roce is None:
            raise SheetChanged(f"master has no {MASTER_ROCE} tab")
        row_of = {clean(v): r for r in range(1, roce.max_row + 1) if isinstance(v := roce.cell(r, 1).value, str)}
        find = lambda prefix: next((r for text, r in row_of.items() if text.startswith(prefix)), None)  # noqa: E731
        k_row, c_row, gst_row = find("k ="), find("c ="), find("gst %")
        if None in (k_row, c_row, gst_row):
            raise SheetChanged(f"master {MASTER_ROCE}: the K, C or GST % row is missing")
        k, c, current = {}, {}, None
        for col in range(1, roce.max_column + 1):
            if (top := roce.cell(1, col).value) not in (None, ""):
                current = clean(top)
            grade = roce.cell(2, col).value
            if current in ("laptops", "desktops") and isinstance(grade, str):
                key = clean(f"{current[:-1]} {grade}")
                k[key], c[key] = _number(roce.cell(k_row, col).value), _number(roce.cell(c_row, col).value)
        if any(k.get(key) is None or c.get(key) is None for key in keys):
            raise SheetChanged(f"master {MASTER_ROCE}: K or C missing for one of {keys}")
        self.k, self.c = {key: k[key] for key in keys}, {key: c[key] for key in keys}
        if (gst := _number(roce.cell(gst_row, 2).value)) is None or not 0 < gst < 1:
            raise SheetChanged(f"master {MASTER_ROCE}: GST % is not a fraction between 0 and 1")
        self.gst = gst

        for type_, title in MASTER_RATES.items():
            if title not in wb.sheetnames:
                raise SheetChanged(f"master has no {title!r} tab")
            procs, rams, storages = self._master_rates(wb[title])
            self._merge(type_, "processor", procs)
            self._merge(type_, "ram", rams)
            self._merge(type_, "storage", storages)

    @staticmethod
    def _master_rates(ws) -> tuple[dict, dict, dict]:
        """{label key: (label, values...)} for processors (8/256 and 16/512 SP), RAM and storage."""
        def column(row: int, text: str) -> int:
            col = next((c.column for c in ws[row] if isinstance(c.value, str) and clean(c.value) == clean(text)), None)
            if col is None:
                raise SheetChanged(f"master {ws.title!r}: no {text!r} header in row {row}")
            return col

        label, sp8, sp16 = column(1, "Generation"), column(3, "8/256 Selling"), column(3, "16/512 Selling")
        ram, storage = column(2, "RAM"), column(2, "HDD")
        procs, rams, storages = {}, {}, {}
        for r in range(3, ws.max_row + 1):
            p = ws.cell(r, label).value
            a, b = ws.cell(r, sp8).value, ws.cell(r, sp16).value
            if r > 3 and isinstance(p, str) and p.strip() and (a not in (None, "") or b not in (None, "")):
                procs.setdefault(_key(p), (p, _number(a), _number(b)))
            for table, col in ((rams, ram), (storages, storage)):
                if isinstance(name := ws.cell(r, col).value, str) and name.strip():
                    table.setdefault(_key(name), (name, _number(ws.cell(r, col + 1).value)))
        return procs, rams, storages

    def _merge(self, type_: str, kind: str, master: dict[str, tuple]) -> None:
        """Replace the template's values with the master's for every label the master has. Template
        labels the master lacks keep the template's values; master RAM and storage labels the
        template lacks are added after the template's (VLOOKUP order).

        Noted in `differences` and flagged rate_from_template on priced offers: a processor or
        storage value taken from the template. RAM rates by DDR type are expected to come from the
        template (DEC-033) and are not flagged."""
        width = 3 if kind == "processor" else 2  # label + the values the master holds
        merged, seen = [], set()
        for row in self.tables[type_, kind]:
            key = _key(row[0])
            seen.add(key)
            m = master.get(key)
            if m is None:
                if kind != "ram":
                    self.differences.append(f"{type_} {kind} {row[0]!r}: not in the master, template used")
                    self._from_template.add((type_, kind, key))
                merged.append(row)
                continue
            values = list(row[1:width])
            for i, value in enumerate(m[1:width]):
                if value is None:
                    self.differences.append(f"{type_} {kind} {row[0]!r}: master cell {i + 1} is not a number, template used")
                    self._from_template.add((type_, kind, key))
                elif value != values[i]:
                    if values[i] is not None:
                        self.differences.append(f"{type_} {kind} {row[0]!r}: template differs from the master")
                    values[i] = value
            merged.append((row[0], *values, *row[width:]))
        for key, m in master.items():
            if key in seen:
                continue
            if kind == "processor":  # no generation for it: not priced
                self.differences.append(f"{type_} {kind} {m[0]!r}: only in the master, not priced (no generation)")
            elif m[1] is not None:
                merged.append(m)
        self.tables[type_, kind] = merged

    # --- the template's Summary rows ------------------------------------------------------

    def filled_rows(self) -> list[tuple[int, RowLabels, str | None, dict[str, Any]]]:
        """Summary rows with a type and a processor: (row, labels, grade, cached columns)."""
        ws = self._wv[SUMMARY]
        rows = []
        for r in range(FIRST_ROW, ws.max_row + 1):
            g = lambda col: ws[f"{col}{r}"].value  # noqa: E731
            if g("B") not in ROW_TYPES or g("D") in (None, ""):
                continue
            labels = RowLabels(
                type=g("B"), processor=str(g("D")), ram=g("F"), storage=g("G"), display=_number(g("H")),
                touch=g("I"), series=g("J"), working=g("K"), gpu_gb=_number(g("L")),
            )
            grade = g("P") if isinstance(g("P"), str) else None
            rows.append((r, labels, grade, {col: g(col) for col in COLUMNS}))
        return rows

    def formula_mismatches(self, row: int) -> list[str]:
        """Columns whose formula in this row differs from the contract for the row's type."""
        ws = self._wf[SUMMARY]
        desktop = ws[f"B{row}"].value == "Desktop"
        mismatches = []
        for col, expected in _CONTRACT.items():
            if desktop:
                expected = expected.replace("Laptop", "Desktop")
            if _as_row2(_formula_text(ws[f"{col}{row}"].value), row) != expected:
                mismatches.append(col)
        return mismatches

    def _check_formulas(self) -> None:
        """The first laptop row and the first desktop row must hold the formulas this engine mirrors."""
        firsts = {}
        for r, labels, _, _ in self.filled_rows():
            firsts.setdefault("Desktop" if labels.type == "Desktop" else "Laptop", r)
        if not firsts:
            raise SheetChanged(f"{SUMMARY} has no filled rows to check the formulas against")
        for r in firsts.values():
            if bad := self.formula_mismatches(r):
                raise SheetChanged(f"{SUMMARY} row {r}: formulas changed in columns {bad}")

    # --- the Summary row ------------------------------------------------------------------

    @staticmethod
    def _lookup(rows: list[tuple[Any, ...]], label: str | None, col: int) -> float | None:
        """VLOOKUP(label, table, col, FALSE): first case-insensitive exact match. Not found or blank → None."""
        if not label:
            return None
        key = label.lower()
        for row in rows:
            if isinstance(row[0], str) and row[0].lower() == key:
                return _number(row[col - 1])
        return None

    def generation(self, type_: str, processor: str) -> float:
        """The template's generation for a processor row (column 4); blank or missing is 0."""
        return self._lookup(self.tables[type_, "processor"], processor, 4) or 0

    def quote_row(
        self, labels: RowLabels, grade: str | None, sp_factor: float = 1.0, cp_factor: float = 1.0
    ) -> Target | None:
        """Exactly what the template computes for a Summary row with these inputs and grade.
        None where the template leaves the quote blank (processor not in the table).

        sp_factor is the template's own Mac/Chromebook factor on SP (column S), used to reproduce its
        rows; cp_factor is NJT's interim rule from pricing_extras, applied to the base CP instead."""
        v = self.variables
        t = "Desktop" if labels.type == "Desktop" else "Laptop"
        gen = self.generation(t, labels.processor)
        sp_config = "16/512" if gen >= v["Gen_16_512"] else "8/256"
        base_sp = self._lookup(self.tables[t, "processor"], labels.processor, 3 if sp_config == "16/512" else 2)
        if base_sp is None:
            return None
        if sp_factor != 1.0:
            base_sp = base_sp * sp_factor
        key = clean(f"{t} {grade or ''}")
        if key not in self.k:
            key = clean(f"{t} As Is")
        k, c = self.k[key], self.c[key]
        base_cp = k * base_sp - c
        if cp_factor != 1.0:
            base_cp = base_cp * cp_factor

        series, d = clean(labels.series or ""), labels.display
        cp_adj = (
            (v["Premium_Adj"] if series == "premium" else 0) + (v["Entry_Adj"] if series == "entry" else 0)
            + (v["Disp_LT14_Adj"] if d is not None and d < 14 else 0)
            + (v["Disp_GE15_Adj"] if d is not None and d >= 15 else 0)
            + (v["Touch_Adj"] if clean(labels.touch or "") == "touch" else 0)
            + math.floor((labels.gpu_gb or 0) / 2) * v["GPU_Adj_per_2GB"]
        )
        cp = base_cp + cp_adj

        rams, storages = self.tables[t, "ram"], self.tables[t, "storage"]
        std_ram_label = "16GB DDR4" if sp_config == "16/512" else "8GB " + ("DDR4" if gen >= 7 else "DDR3")
        std_ram = self._lookup(rams, std_ram_label, 2) or 0
        std_ssd = self._lookup(storages, "512SSD" if sp_config == "16/512" else "256SSD", 2) or 0
        processor_value = cp - std_ram - std_ssd
        ram_value = self._lookup(rams, labels.ram, 2) or 0
        storage_value = self._lookup(storages, labels.storage, 2) or 0

        not_working = clean(labels.working or "") == "not working"
        raw = max(0, processor_value) * (v["NotWorking_Pct"] if not_working else 1) + ram_value + storage_value
        raw = raw - v["Std_Deduction"]
        quote = sheets_round(max(v["Quote_Floor"], raw), 0)
        cash = quote / self.cfg.cash_gst_factor if self.cfg.target_includes_gst else quote  # DEC-054, not the master's GST %
        return Target(
            grade=key, sp_config=sp_config, base_sp=base_sp, k=k, c=c, base_cp=base_cp, cp_adj=cp_adj, cp=cp,
            std_ram=std_ram, std_ssd=std_ssd, processor_value=processor_value, ram_value=ram_value,
            storage_value=storage_value, quote_inr=quote, cash_target_inr=cash, at_floor=raw <= v["Quote_Floor"],
        )

    # --- offers ---------------------------------------------------------------------------

    def price(self, q: PriceQuery) -> PriceResult:
        """Price an offer's structured config: resolve each field to a template label, then price."""
        result = self._price(q)
        result.sheet_hash = self.sheet_hash
        return result

    def _brand(self, brand: str | None, kind: str | None, lot: bool = False) -> Pick:
        if kind == "mac":
            return Pick()  # Apple is priced only through the Mac rule
        if not brand:  # the template has no brand term: a lot's row is priced without one, as NJT's skill does (DEC-110)
            return Pick(flags=("brand_not_stated",)) if lot else Pick(missing="brand")
        if self.cfg.priced_brands == "all" or clean(brand) in {clean(b) for b in self.cfg.priced_brands}:  # DEC-214
            return Pick(label=brand)
        return Pick(reason=f"brand {brand!r} is not priced by the template")

    def _price(self, q: PriceQuery) -> PriceResult:
        cfg = self.cfg
        flags: list[str] = []
        kind = device_kind(q.brand, q.model)
        device_unknown = False
        if kind:
            device = "laptop"  # the template prices Macs and Chromebooks on the laptop tables, K and C
        elif q.device_type in ("laptop", "desktop"):
            device = q.device_type
        elif q.device_type == "aio":
            return PriceResult(status="ask_njt", reason="all-in-ones are not in the template")
        elif cfg.unknown_device_type == "laptop":
            device, flags = "laptop", ["device_type_assumed"]
        else:  # ask (DEC-032). Meanwhile collect what a laptop would also need, so every question is known
            device, device_unknown = "laptop", True

        extras = pricing_extras.adjust(kind, q.cpu_vendor, self.variables, cfg.extras)
        if extras.reason:
            return PriceResult(status="ask_njt", reason=extras.reason, flags=flags)
        if kind and extras.kind != kind:  # never price a Mac or Chromebook as a plain laptop
            return PriceResult(status="ask_njt", reason=f"{kind} offers are priced only by pricing_extras")

        v, type_ = self.vocab, TYPES[device]
        proc = v.processor(device, q.cpu_tier, q.cpu_gen, cfg)
        # DEC-021 and DEC-022 apply to a generation the trader wrote. A processor without one (Ryzen,
        # Core M) gets asked instead of borrowing the template's generation (DEC-032).
        rule_gen = q.cpu_gen if q.cpu_tier in INTEL_TIERS else None
        ram_type, ram = None, Pick()
        if q.ram_gb is None:
            ram = Pick(missing="ram_gb")
        elif q.ram_gb == 0:  # "no RAM": the template's NO RAM row, so the standard RAM comes off (DEC-019, DEC-051)
            ram = v.no_ram(device)
        elif proc.label:  # the RAM check needs the processor
            ram_type, ram_flags = v.ram_type(q.ram_type, rule_gen, cfg)
            ram = v.ram(device, q.ram_gb, ram_type, ram_flags) if ram_type else Pick(missing="ram_type")
        if q.storage2_gb is not None:  # two drives: the template's combined row (DEC-051)
            storage = v.two_drives(device, (q.storage_gb, q.storage_type), (q.storage2_gb, q.storage2_type))
        else:
            gb = q.storage_gb
            if q.lot_rules and q.storage_type in ("ssd", "nvme") and gb is not None and 240 <= gb <= 270 and gb != 256:
                gb = 256.0  # the skill's bucket (DEC-093)
            storage = v.storage(device, gb, q.storage_type, rule_gen, cfg)
            if gb != q.storage_gb and storage.label:
                storage = Pick(label=storage.label, flags=(*storage.flags, "storage_as_256_ssd"))
        if q.lot_rules and storage.missing == "storage_type" and q.storage_gb:  # the skill reads an untyped size as HDD
            storage = v.storage(device, q.storage_gb, "hdd", rule_gen, cfg)
            storage = Pick(label=storage.label, reason=storage.reason, flags=(*storage.flags, "storage_type_assumed"))
        if q.lot_rules and storage.reason:  # the skill: a size its rate table lacks adds nothing (DEC-093)
            storage = Pick(flags=(*storage.flags, "storage_not_in_template"))
        screen = touch = Pick()
        if device == "laptop":  # desktops have no screen in the template: screen and touch don't apply
            if q.screen_in is None:
                ask = cfg.missing_screen == "ask" and not q.screen_blank
                screen = Pick(missing="screen_in") if ask else Pick(flags=("screen_not_stated",))
            if q.touch is None:
                touch = Pick(missing="touch")  # ask the trader (DEC-033)
        working = Pick(missing="working") if q.working is None else Pick()
        gpu = Pick(missing="gpu_gb") if q.gpu_gb is None else Pick()  # 0 = stated: no dedicated GPU
        series = Pick(flags=("series_not_stated",)) if q.series is None else Pick(label=SERIES[q.series])
        brand = self._brand(q.brand, kind, q.lot_rules)
        picks = [brand, proc, ram, storage, screen, touch, working, gpu, series]
        flags += [f for p in picks for f in p.flags] + list(extras.flags)
        flags = list(dict.fromkeys(flags))

        if brand.reason:
            return PriceResult(status="ask_njt", reason=brand.reason, flags=flags)
        # The old Proposal Form's RAM check (DEC-031): no price for an impossible CPU/RAM combination.
        if proc.label and ram_type and (warning := ram_check(proc.label, f"{q.ram_gb:g}GB {ram_type.upper()}"))                 and not (sheet_generation(proc.label) in cfg.ddr4_and_ddr5_gens and ram_type in ("ddr4", "ddr5")):
            # DEC-168: 12th and 13th gen take DDR4 or DDR5 (the old form allowed one each)
            return PriceResult(status="impossible_config", reason=warning, flags=flags)
        if device_unknown:  # other lookups wait for the answer: laptop and desktop tables differ
            missing = ["device_type"] + [p.missing for p in picks if p.missing]
            return PriceResult(status="incomplete", missing_fields=missing, flags=flags)
        if reasons := [p.reason for p in picks if p.reason]:
            return PriceResult(status="ask_njt", reason="; ".join(reasons), flags=flags)
        if missing := [p.missing for p in picks if p.missing]:
            return PriceResult(status="incomplete", missing_fields=missing, flags=flags)

        laptop = device == "laptop"
        labels = RowLabels(
            type={"mac": "Mac", "chromebook": "Chromebook"}.get(kind, type_), processor=proc.label,
            ram=ram.label, storage=storage.label, display=q.screen_in if laptop else None,
            touch=("Touch" if q.touch else "No-Touch") if laptop else None, series=series.label,
            working="Working" if q.working else "Not Working", gpu_gb=q.gpu_gb,
        )
        targets = {g: self.quote_row(labels, grade, cp_factor=extras.cp_factor) for g, grade in GRADES.items()}
        if any(t is None for t in targets.values()):
            return PriceResult(status="ask_njt", labels=labels, flags=flags,
                               reason=f"the template gives no quote for {proc.label}")
        if any((type_, kind_, _key(label)) in self._from_template
               for kind_, label in (("processor", proc.label), ("storage", storage.label))):
            flags.append("rate_from_template")  # the master lacks this value (DEC-033)
        if not cfg.rules_confirmed:
            flags.append("pricing_rules_unconfirmed")
        return PriceResult(status="priced", labels=labels, targets=targets, flags=flags)


def target_for(
    result: PriceResult, condition: str | None, cfg: PricingConfig
) -> tuple[str | None, float | None, list[str]]:
    """(price_basis, cash target, flags) for a stated condition. Any other condition → no target:
    unknown and a written "Import" are asked (DEC-023), Grade B is escalated."""
    if condition not in GRADES or condition not in result.targets:  # an ERP-only price has no Grade A (DEC-198)
        return None, None, []
    basis, flags = condition, []
    target = result.targets[basis]
    if target.at_floor:
        flags.append("target_at_floor")
    return basis, target.cash_target_inr, flags
