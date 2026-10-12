"""Deterministic pricing engine reproducing NJT's Price Finder from its downloaded .xlsx.

It mirrors the Proposal Form row formulas exactly:
  K  RAM check     a warning means no price
  M  base value    VLOOKUPs into the Lists tables, + brand adjustment + GPU adjustment
  I  As Is cash    (MAX(0, ROUND(M × ASM ÷ DIV, -1)) − deduction) ÷ divisor
  J  Grade A cash  MAX(0, ROUND(M × GAM ÷ DIV, -1)) ÷ divisor

Every number comes from the sheet at load time: table values and constants from Lists, and the
deduction and divisor literals parsed out of the I and J formulas. If NJT changes any of these
formulas, loading fails (SheetChanged) rather than pricing with stale logic.
The pipeline now uses the ROCE engine (pricing.py, described in docs/pricing_logic.md); this module is kept as legacy (DEC-019).
"""

from __future__ import annotations

import hashlib
import math
import re
import warnings
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

import openpyxl
from pydantic import BaseModel

from purchase_agent.config import ROOT, PricingConfig
from purchase_agent.njt.vocabulary import CpuTier, Pick, Vocabulary

FORM = "Proposal Form"
FIRST_ROW = 5
TABLES = ("BT", "CT", "GT", "LP", "LR", "LS", "DP", "DR", "DS")
CONSTANTS = ("ASM", "GAM", "DIV", "GPR")

# Row-5 formulas as they stand in NJT's sheet. K and M hold no prices; the numeric literals in
# I and J are captured at load time, never stored here.
_FORMULA_K = (
    '=IF(OR(D5="",E5=""),"",IF(NOT(ISNUMBER(--LEFT(E5,1))),"",'
    'IF(IFERROR(VALUE(MID(D5,FIND("-",D5)+1,LEN(D5)-FIND("-",D5)-2)),0)>=13,'
    'IF(ISNUMBER(SEARCH("DDR5",E5)),"","⚠ 13th gen+ needs DDR5 RAM"),'
    'IF(IFERROR(VALUE(MID(D5,FIND("-",D5)+1,LEN(D5)-FIND("-",D5)-2)),0)>=8,'
    'IF(ISNUMBER(SEARCH("DDR4",E5)),"","⚠ 8th–12th gen needs DDR4 RAM"),'
    'IF(AND(IFERROR(VALUE(MID(D5,FIND("-",D5)+1,LEN(D5)-FIND("-",D5)-2)),0)>=1,'
    'ISNUMBER(SEARCH("DDR5",E5))),"⚠ DDR5 not valid below 13th gen","")))))'
)
_FORMULA_M = (
    '=IF(COUNTA(B5:F5)<5,"",IF(K5<>"",K5,IFERROR(IF(C5="Desktop",'
    "VLOOKUP(D5,DP,2,0)+VLOOKUP(E5,DR,2,0)+VLOOKUP(F5,DS,2,0),"
    "VLOOKUP(D5,LP,2,0)+VLOOKUP(E5,LR,2,0)+VLOOKUP(F5,LS,2,0)+IF(G5=\"\",0,VLOOKUP(G5,CT,2,0)))"
    '+VLOOKUP(B5,BT,2,0)+IF(H5="",0,FLOOR(VLOOKUP(H5,GT,2,0)/2,1)*GPR),"Ask NJT")))'
)
_NUM = r"(\d+(?:\.\d+)?)"
_FORMULA_I = re.compile(
    rf"=IF\(ISNUMBER\(M5\),\(MAX\(0,ROUND\(M5\*ASM/DIV,-1\)\)-{_NUM}\)/{_NUM},M5\)"
)
_FORMULA_J = re.compile(rf"=IF\(ISNUMBER\(M5\),MAX\(0,ROUND\(M5\*GAM/DIV,-1\)\)/{_NUM},M5\)")


class SheetChanged(RuntimeError):
    """NJT's sheet no longer matches the logic this engine mirrors. A human must review it."""


class SheetRow(BaseModel):
    """One Proposal Form row's inputs (columns B–H), as sheet labels."""

    brand: str | None = None
    type: str | None = None
    processor: str | None = None
    ram: str | None = None
    storage: str | None = None
    screen: str | None = None
    gpu: str | None = None


class SheetPrice(BaseModel):
    """What the sheet shows for one row (columns K, M, I, J)."""

    status: Literal["priced", "ask_njt", "impossible_config", "blank"]
    base: float | None = None
    as_is_inr: float | None = None
    grade_a_inr: float | None = None
    ram_warning: str | None = None  # rule code when the RAM check warns
    failed_lookups: list[str] = []


class PriceQuery(BaseModel):
    """The structured offer fields pricing needs. Null means the trader didn't state it."""

    device_type: Literal["laptop", "desktop", "aio", "unknown"] | None = None
    brand: str | None = None
    cpu_tier: CpuTier | None = None
    cpu_gen: int | None = None
    ram_gb: float | None = None
    ram_type: Literal["ddr3", "ddr4", "ddr5"] | None = None
    storage_gb: float | None = None
    storage_type: Literal["ssd", "nvme", "hdd"] | None = None
    screen_in: float | None = None
    gpu_gb: int | None = None


class Variant(BaseModel):
    sheet_row: SheetRow
    price: SheetPrice


class PriceResult(BaseModel):
    status: Literal["priced", "incomplete", "ask_njt", "impossible_config"]
    variants: list[Variant] = []  # primary first; a second only when the RAM type is open
    missing_fields: list[str] = []
    reason: str | None = None
    flags: list[str] = []
    sheet_hash: str | None = None  # which .xlsx priced it


def sheets_round(x: float, digits: int) -> float:
    """Spreadsheet ROUND: half away from zero, applied to the value at 15 significant digits.

    Python's round() rounds halves to even, which would put some prices ₹10 off.
    """
    d = Decimal(f"{x:.15g}")
    return float(d.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def sheet_generation(processor: str) -> float:
    """Generation as the RAM check reads it: the text after the first "-", minus its last two
    characters ("I5-10TH" → 10). Anything unparsable is 0, which the sheet doesn't check."""
    i = processor.find("-")
    n = len(processor) - i - 3
    if i < 0 or n < 0:
        return 0
    text = processor[i + 1 : i + 1 + n]
    return float(text) if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", text) else 0


def ram_check(processor: str | None, ram: str | None) -> str | None:
    """Column K. Returns a rule code when the sheet would warn, else None."""
    if not processor or not ram or ram[0] not in "0123456789":
        return None  # blank cells and the "No RAM" options are not checked
    gen = sheet_generation(processor)
    upper = ram.upper()
    if gen >= 13:
        return None if "DDR5" in upper else "needs_ddr5"
    if gen >= 8:
        return None if "DDR4" in upper else "needs_ddr4"
    if gen >= 1 and "DDR5" in upper:
        return "ddr5_below_13th"
    return None


def _row5(formula: Any, row: int) -> str | None:
    """A row's formula rewritten as if it were in row 5, for comparison with the contract."""
    if not isinstance(formula, str):
        return None
    return re.sub(rf"\b([A-Z]{{1,2}}){row}\b", r"\g<1>5", formula)


class PriceSheet:
    def __init__(self, path: Path, cfg: PricingConfig) -> None:
        self.path = path
        self.cfg = cfg
        self.sheet_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # Google's data-validation extension
            self._wf = openpyxl.load_workbook(path, data_only=False)
            self._wv = openpyxl.load_workbook(path, data_only=True)
        self.tables = {name: self._range(name) for name in TABLES}
        self.constants = {name: self._constant(name) for name in CONSTANTS}
        self.as_is_deduction, self.as_is_divisor, self.grade_a_divisor = self._read_formulas()
        self.vocab = Vocabulary(self.tables)

    @classmethod
    def load(cls, cfg: PricingConfig) -> PriceSheet:
        """NJT's copy: the one .xlsx directly in sheet_dir. Private test copies go in sheet_dir/oracles/."""
        folder = ROOT / cfg.sheet_dir
        files = sorted(folder.glob("*.xlsx"))
        if len(files) != 1:
            raise FileNotFoundError(
                f"expected exactly one .xlsx (NJT's copy) in {folder}, found {len(files)}. "
                f"Keep private test copies in {folder / 'oracles'}."
            )
        return cls(files[0], cfg)

    # --- reading the workbook -------------------------------------------------------------

    def _target(self, name: str) -> tuple[str, str]:
        if name not in self._wf.defined_names:
            raise SheetChanged(f"named range {name} is missing")
        sheet, ref = self._wf.defined_names[name].attr_text.split("!")
        return sheet.strip("'"), ref.replace("$", "")

    def _range(self, name: str) -> list[tuple[Any, Any]]:
        sheet, ref = self._target(name)
        return [(row[0].value, row[1].value) for row in self._wv[sheet][ref]]

    def _constant(self, name: str) -> float:
        sheet, ref = self._target(name)
        value = self._wv[sheet][ref].value
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise SheetChanged(f"constant {name} is not a number")
        return value

    def _formula(self, col: str, row: int) -> Any:
        return self._wf[FORM][f"{col}{row}"].value

    def _read_formulas(self) -> tuple[float, float, float]:
        for col, expected in (("K", _FORMULA_K), ("M", _FORMULA_M)):
            if self._formula(col, FIRST_ROW) != expected:
                raise SheetChanged(f"{FORM}!{col}{FIRST_ROW} changed: {self._formula(col, FIRST_ROW)!r}")
        i = _FORMULA_I.fullmatch(str(self._formula("I", FIRST_ROW)))
        j = _FORMULA_J.fullmatch(str(self._formula("J", FIRST_ROW)))
        if not i or not j:
            raise SheetChanged(f"{FORM}!I{FIRST_ROW} or J{FIRST_ROW} changed")
        return float(i[1]), float(i[2]), float(j[1])

    def formula_mismatches(self, row: int) -> list[str]:
        """Columns whose formula in this row differs from row 5 (which load() checked)."""
        return [
            col for col in "IJKM"
            if _row5(self._formula(col, row), row) != self._formula(col, FIRST_ROW)
        ]

    def filled_rows(self) -> list[tuple[int, SheetRow, dict[str, Any]]]:
        """Proposal Form rows with any input, with the sheet's cached I/J/K/M values."""
        ws = self._wv[FORM]
        rows = []
        for r in range(FIRST_ROW, ws.max_row + 1):
            inputs = [ws.cell(r, c).value for c in range(2, 9)]  # B..H
            if all(v in (None, "") for v in inputs):
                continue
            labels = [None if v in (None, "") else str(v) for v in inputs]
            row = SheetRow(**dict(zip(SheetRow.model_fields, labels)))
            rows.append((r, row, {col: ws[f"{col}{r}"].value for col in "IJKM"}))
        return rows

    # --- the row formulas -----------------------------------------------------------------

    def _vlookup(self, table: str, label: str) -> float | None:
        """VLOOKUP(label, table, 2, FALSE): first case-insensitive exact match; a blank value is 0."""
        key = label.lower()
        for k, v in self.tables[table]:
            if isinstance(k, str) and k.lower() == key:
                if v is None:
                    return 0
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return v
                return None
        return None

    def price_labels(self, row: SheetRow) -> SheetPrice:
        """Exactly what the sheet computes for a Proposal Form row with these inputs."""
        warning = ram_check(row.processor, row.ram)
        if sum(1 for x in (row.brand, row.type, row.processor, row.ram, row.storage) if x) < 5:
            return SheetPrice(status="blank")
        if warning:
            return SheetPrice(status="impossible_config", ram_warning=warning)

        failed: list[str] = []

        def lookup(table: str, label: str) -> float:
            value = self._vlookup(table, label)
            if value is None:
                failed.append(f"{table}:{label}")
                return 0
            return value

        # Same evaluation order as the sheet, so float sums match to the last bit.
        if (row.type or "").lower() == "desktop":
            base = lookup("DP", row.processor) + lookup("DR", row.ram) + lookup("DS", row.storage)
        else:
            base = lookup("LP", row.processor) + lookup("LR", row.ram) + lookup("LS", row.storage)
            base = base + (lookup("CT", row.screen) if row.screen else 0)
        base = base + lookup("BT", row.brand)
        base = base + (math.floor(lookup("GT", row.gpu) / 2) * self.constants["GPR"] if row.gpu else 0)
        if failed:
            return SheetPrice(status="ask_njt", failed_lookups=failed)

        c = self.constants
        as_is = (max(0, sheets_round(base * c["ASM"] / c["DIV"], -1)) - self.as_is_deduction) / self.as_is_divisor
        grade_a = max(0, sheets_round(base * c["GAM"] / c["DIV"], -1)) / self.grade_a_divisor
        return SheetPrice(status="priced", base=base, as_is_inr=as_is, grade_a_inr=grade_a)

    # --- offers ---------------------------------------------------------------------------

    def price(self, q: PriceQuery) -> PriceResult:
        """Price an offer's structured config: resolve each field to a sheet label, then price."""
        result = self._price(q)
        result.sheet_hash = self.sheet_hash
        return result

    def _price(self, q: PriceQuery) -> PriceResult:
        cfg = self.cfg
        flags: list[str] = []
        if q.device_type in ("laptop", "desktop"):
            device = q.device_type
        elif q.device_type == "aio":
            return PriceResult(status="ask_njt", reason="all-in-ones are not in the sheet")
        elif cfg.unknown_device_type == "laptop":
            device, flags = "laptop", ["device_type_assumed"]
        else:
            return PriceResult(status="incomplete", missing_fields=["device_type"])

        v = self.vocab
        proc = v.processor(device, q.cpu_tier, q.cpu_gen, cfg)
        if proc.label:
            rams = v.ram(device, q.ram_gb, q.ram_type, sheet_generation(proc.label), cfg)
        else:  # the RAM rule depends on the generation; only report RAM size if it's missing
            rams = [Pick(missing="ram_gb")] if q.ram_gb is None else []
        brand = v.brand(q.brand)
        storage = v.storage(device, q.storage_gb, q.storage_type, cfg)
        screen = v.screen(q.screen_in, cfg) if device == "laptop" else Pick()  # desktops ignore it
        gpu = v.gpu(q.gpu_gb)
        picks = [brand, proc, *rams, storage, screen, gpu]
        flags += [f for p in picks for f in p.flags]
        flags = list(dict.fromkeys(flags))

        if reasons := [p.reason for p in picks if p.reason]:
            return PriceResult(status="ask_njt", reason="; ".join(reasons), flags=flags)
        if missing := [p.missing for p in picks if p.missing]:
            return PriceResult(status="incomplete", missing_fields=missing, flags=flags)

        variants = []
        for ram in rams:
            row = SheetRow(
                brand=brand.label, type="Desktop" if device == "desktop" else "Laptop",
                processor=proc.label, ram=ram.label, storage=storage.label,
                screen=screen.label, gpu=gpu.label,
            )
            variants.append(Variant(sheet_row=row, price=self.price_labels(row)))

        statuses = [x.price.status for x in variants]
        if "impossible_config" in statuses:
            warning = next(x.price.ram_warning for x in variants if x.price.ram_warning)
            return PriceResult(status="impossible_config", variants=variants, reason=warning, flags=flags)
        if "ask_njt" in statuses:
            failed = [f for x in variants for f in x.price.failed_lookups]
            return PriceResult(status="ask_njt", variants=variants, reason=", ".join(failed), flags=flags)
        if not cfg.rules_confirmed:
            flags.append("pricing_rules_unconfirmed")
        if any(min(x.price.as_is_inr, x.price.grade_a_inr) <= 0 for x in variants):
            flags.append("target_not_positive")
        return PriceResult(status="priced", variants=variants, flags=flags)


def target_for(
    price: SheetPrice, condition: str | None, cfg: PricingConfig
) -> tuple[str | None, float | None, list[str]]:
    """(price_basis, target, flags) for a stated condition. Unknown condition → no target."""
    if condition == "grade_a":
        return "grade_a", price.grade_a_inr, []
    if condition == "as_is":
        return "as_is", price.as_is_inr, []
    if condition == "import":  # which target applies is open (questions.md P3)
        basis = cfg.import_condition_basis
        return basis, getattr(price, f"{basis}_inr"), ["import_basis_assumed"]
    return None, None, []
