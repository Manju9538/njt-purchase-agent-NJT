"""Deterministic pricing engine reproducing NJT's Target-ROCE quotation template (DEC-019, DEC-031).

For an offer it computes what one Summary row of "NJ Quotation Template - ROCE" computes:
  R   SP config        16/512 when the processor row's generation >= Gen_16_512, else 8/256
  S   base SP          the processor's selling price at that config
  T   SP adjustment    series (Premium, Entry) and screen (< 14", >= 15") uplifts
  U   SP               S + T
  V W K and C          for the type and grade (As Is when the grade has no column)
  X   buy at std       K × SP − C
  Y Z std RAM and SSD  values of the standard config's RAM and SSD
  AA  processor value  X − Y − Z
  AB AC                values of the offered RAM and storage
  N   quote            ROUND(MAX(floor, MAX(0, AA) × not-working % + AB + AC − std deduction), 0)

Every number comes from the template at load time, by named range: rate tables, K and C, and the
variables. The Summary formulas are checked against the ones mirrored here; if NJT changes them,
loading fails (SheetChanged) rather than pricing with stale logic.

The quote is GST-inclusive (questions.md P17, pending NJT): cash target = quote ÷ (1 + GST) while
pricing.target_includes_gst is true. The old Proposal Form's RAM check still rejects impossible
CPU/RAM combinations, which the template doesn't check. Mac, Chromebook and GPU rules from NJT's
quotation skill live in pricing_extras.py. See docs/pricing_logic.md.
"""

from __future__ import annotations

import hashlib
import re
import warnings
from pathlib import Path
from typing import Any, Literal

import openpyxl
from openpyxl.worksheet.formula import ArrayFormula
from pydantic import BaseModel

from purchase_agent.config import ROOT, PricingConfig
from purchase_agent.njt import pricing_extras
from purchase_agent.njt.pricing_legacy import ram_check, sheets_round
from purchase_agent.njt.vocabulary import INTEL_TIERS, CpuTier, Pick, RoceVocabulary, clean, device_kind

SUMMARY = "Summary"
FIRST_ROW = 2
TYPES = {"laptop": "Laptop", "desktop": "Desktop"}
GRADES = {"grade_a": "Grade A", "as_is": "As Is"}  # Grade B is never priced (DEC-023)
SERIES = {"premium": "Premium", "mid": "Mid", "entry": "Entry"}
VARIABLES = (
    "Gen_16_512", "NotWorking_Pct", "Std_Deduction", "Premium_Adj", "Entry_Adj", "Disp_LT14_Adj",
    "Disp_GE15_Adj", "Quote_Floor", "Mac_Factor", "Chromebook_Factor", "GPU_Adj_per_2GB",
)
TABLES = {  # (type, kind): (named range, columns read)
    ("Laptop", "processor"): ("Laptop_Processor_SP", 4), ("Laptop", "ram"): ("Laptop_RAM_Price", 2),
    ("Laptop", "storage"): ("Laptop_SSD_Price", 2),
    ("Desktop", "processor"): ("Desktop_Processor_SP", 4), ("Desktop", "ram"): ("Desktop_RAM_Price", 2),
    ("Desktop", "storage"): ("Desktop_SSD_Price", 2),
}

# The Summary formulas mirrored below, as they stand in a laptop row (written for row 2). Desktop
# rows are identical with "Laptop" → "Desktop". They hold no prices.
_CONTRACT = {
    "N": '=IF($AA2="","",ROUND(MAX(Quote_Floor,MAX(0,$AA2)*IF($K2="Not Working",NotWorking_Pct,1)'
         '+$AB2+$AC2-Std_Deduction),0))',
    "R": '=IF($D2="","",IF(IFERROR(VLOOKUP($D2,Laptop_Processor_SP,4,FALSE),0)>=Gen_16_512,"16/512","8/256"))',
    "S": '=IF($R2="","",IFERROR(VLOOKUP($D2,Laptop_Processor_SP,IF($R2="16/512",3,2),FALSE),""))',
    "T": '=IF($J2="Premium",Premium_Adj,0)+IF($J2="Entry",Entry_Adj,0)+IF(AND($H2<>"",$H2<14),Disp_LT14_Adj,0)'
         '+IF(AND($H2<>"",$H2>=15),Disp_GE15_Adj,0)',
    "U": '=IF($S2="","",$S2+$T2)',
    "V": '=INDEX(K_by_Grade,IFERROR(MATCH("Laptop "&$P2,Grade_Keys,0),MATCH("Laptop As Is",Grade_Keys,0)))',
    "W": '=INDEX(C_by_Grade,IFERROR(MATCH("Laptop "&$P2,Grade_Keys,0),MATCH("Laptop As Is",Grade_Keys,0)))',
    "X": '=IF($U2="","",$V2*$U2-$W2)',
    "Y": '=IFERROR(VLOOKUP(IF($R2="16/512","16GB DDR4","8GB "&IF(IFERROR(VLOOKUP($D2,Laptop_Processor_SP,4,FALSE),0)'
         '>=7,"DDR4","DDR3")),Laptop_RAM_Price,2,FALSE),0)',
    "Z": '=IFERROR(VLOOKUP(IF($R2="16/512","512SSD","256SSD"),Laptop_SSD_Price,2,FALSE),0)',
    "AA": '=IF($X2="","",$X2-$Y2-$Z2)',
    "AB": '=IFERROR(VLOOKUP($F2,Laptop_RAM_Price,2,FALSE),0)',
    "AC": '=IFERROR(VLOOKUP($G2,Laptop_SSD_Price,2,FALSE),0)',
}
# Cached Summary columns and the Target field each one holds.
COLUMNS = {
    "S": "base_sp", "T": "sp_adj", "U": "sp", "V": "k", "W": "c", "X": "buy", "Y": "std_ram",
    "Z": "std_ssd", "AA": "processor_value", "AB": "ram_value", "AC": "storage_value", "N": "quote_inr",
}


class SheetChanged(RuntimeError):
    """NJT's template no longer matches the logic this engine mirrors. A human must review it."""


class RowLabels(BaseModel):
    """One Summary row's inputs as template labels (columns B, D, F, G, H, J, K)."""

    type: Literal["Laptop", "Desktop"]
    processor: str
    ram: str | None = None
    storage: str | None = None
    display: float | None = None
    series: str | None = None  # Premium | Mid | Entry; anything else adds nothing
    working: str | None = None  # "Not Working" applies the not-working %


class Target(BaseModel):
    """What one Summary row computes for one grade (columns R–AC, N), plus the cash target."""

    grade: str  # the K/C column used, e.g. "Laptop Grade A"
    sp_config: Literal["16/512", "8/256"]
    base_sp: float
    sp_adj: float
    sp: float
    k: float
    c: float
    buy: float
    std_ram: float
    std_ssd: float
    processor_value: float
    ram_value: float
    storage_value: float
    quote_inr: float  # column N: GST-inclusive while pricing.target_includes_gst (P17)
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
    storage_gb: float | None = None
    storage_type: Literal["ssd", "nvme", "hdd"] | None = None
    screen_in: float | None = None
    series: Literal["premium", "mid", "entry"] | None = None
    working: bool | None = None
    gpu_gb: int | None = None


class PriceResult(BaseModel):
    status: Literal["priced", "incomplete", "ask_njt", "impossible_config"]
    labels: RowLabels | None = None
    targets: dict[str, Target] = {}  # grade_a and as_is
    missing_fields: list[str] = []
    reason: str | None = None
    flags: list[str] = []
    sheet_hash: str | None = None  # which .xlsx priced it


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


class PriceTemplate:
    def __init__(self, path: Path, cfg: PricingConfig) -> None:
        self.path = path
        self.cfg = cfg
        self.sheet_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # Google's data-validation extension
            self._wf = openpyxl.load_workbook(path, data_only=False)
            self._wv = openpyxl.load_workbook(path, data_only=True)
        self.variables = {name: self._variable(name) for name in VARIABLES}
        keys = [clean(k) for k in self._cells("Grade_Keys")]
        self.k = dict(zip(keys, self._numbers("K_by_Grade")))
        self.c = dict(zip(keys, self._numbers("C_by_Grade")))
        self.tables = {key: self._table(name, width) for key, (name, width) in TABLES.items()}
        self._check_formulas()
        self.vocab = RoceVocabulary({
            (device, kind): [(row[0], row[1:]) for row in self.tables[TYPES[device], kind]]
            for device in TYPES for kind in ("processor", "ram", "storage")
        })

    @classmethod
    def load(cls, cfg: PricingConfig) -> PriceTemplate:
        path = ROOT / cfg.template_path
        if not path.exists():
            raise FileNotFoundError(f"pricing template not found: {path}")
        return cls(path, cfg)

    # --- reading the workbook -------------------------------------------------------------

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

    def filled_rows(self) -> list[tuple[int, RowLabels, str | None, dict[str, Any]]]:
        """Summary rows with a type and a processor: (row, labels, grade, cached S–AC and N)."""
        ws = self._wv[SUMMARY]
        rows = []
        for r in range(FIRST_ROW, ws.max_row + 1):
            g = lambda col: ws[f"{col}{r}"].value  # noqa: E731
            if g("B") not in TYPES.values() or g("D") in (None, ""):
                continue
            labels = RowLabels(
                type=g("B"), processor=str(g("D")), ram=g("F"), storage=g("G"), display=_number(g("H")),
                series=g("J"), working=g("K"),
            )
            grade = g("P") if isinstance(g("P"), str) else None
            rows.append((r, labels, grade, {col: g(col) for col in COLUMNS}))
        return rows

    def formula_mismatches(self, row: int) -> list[str]:
        """Columns whose formula in this row differs from the contract for the row's type."""
        ws = self._wf[SUMMARY]
        type_ = ws[f"B{row}"].value
        mismatches = []
        for col, expected in _CONTRACT.items():
            if type_ == "Desktop":
                expected = expected.replace("Laptop", "Desktop")
            if _as_row2(_formula_text(ws[f"{col}{row}"].value), row) != expected:
                mismatches.append(col)
        return mismatches

    def _check_formulas(self) -> None:
        """The first row of each type present must hold the formulas this engine mirrors."""
        firsts = {}
        for r, labels, _, _ in self.filled_rows():
            firsts.setdefault(labels.type, r)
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
        self, labels: RowLabels, grade: str | None, sp_factor: float = 1.0, quote_add: float = 0.0
    ) -> Target | None:
        """Exactly what the template computes for a Summary row with these inputs and grade.
        None where the template leaves the quote blank (processor not in the table).

        sp_factor and quote_add are pricing_extras' Mac/Chromebook factor and GPU amount; with
        their defaults the arithmetic is the template's, operation for operation."""
        v = self.variables
        t = labels.type
        procs = self.tables[t, "processor"]
        gen = self.generation(t, labels.processor)
        sp_config = "16/512" if gen >= v["Gen_16_512"] else "8/256"
        base_sp = self._lookup(procs, labels.processor, 3 if sp_config == "16/512" else 2)
        if base_sp is None:
            return None
        if sp_factor != 1.0:
            base_sp = base_sp * sp_factor

        series, d = clean(labels.series or ""), labels.display
        sp_adj = (
            (v["Premium_Adj"] if series == "premium" else 0) + (v["Entry_Adj"] if series == "entry" else 0)
            + (v["Disp_LT14_Adj"] if d is not None and d < 14 else 0)
            + (v["Disp_GE15_Adj"] if d is not None and d >= 15 else 0)
        )
        sp = base_sp + sp_adj
        key = clean(f"{t} {grade or ''}")
        if key not in self.k:
            key = clean(f"{t} As Is")
        k, c = self.k[key], self.c[key]
        buy = k * sp - c

        rams, storages = self.tables[t, "ram"], self.tables[t, "storage"]
        std_ram_label = "16GB DDR4" if sp_config == "16/512" else "8GB " + ("DDR4" if gen >= 7 else "DDR3")
        std_ram = self._lookup(rams, std_ram_label, 2) or 0
        std_ssd = self._lookup(storages, "512SSD" if sp_config == "16/512" else "256SSD", 2) or 0
        processor_value = buy - std_ram - std_ssd
        ram_value = self._lookup(rams, labels.ram, 2) or 0
        storage_value = self._lookup(storages, labels.storage, 2) or 0

        not_working = clean(labels.working or "") == "not working"
        raw = max(0, processor_value) * (v["NotWorking_Pct"] if not_working else 1) + ram_value + storage_value
        raw = raw - v["Std_Deduction"]
        if quote_add:
            raw = raw + quote_add
        quote = sheets_round(max(v["Quote_Floor"], raw), 0)
        cash = quote / (1 + self.cfg.njt_gst_rate) if self.cfg.target_includes_gst else quote
        return Target(
            grade=key, sp_config=sp_config, base_sp=base_sp, sp_adj=sp_adj, sp=sp, k=k, c=c, buy=buy,
            std_ram=std_ram, std_ssd=std_ssd, processor_value=processor_value, ram_value=ram_value,
            storage_value=storage_value, quote_inr=quote, cash_target_inr=cash, at_floor=raw <= v["Quote_Floor"],
        )

    # --- offers ---------------------------------------------------------------------------

    def price(self, q: PriceQuery) -> PriceResult:
        """Price an offer's structured config: resolve each field to a template label, then price."""
        result = self._price(q)
        result.sheet_hash = self.sheet_hash
        return result

    def _brand(self, brand: str | None, kind: str | None) -> Pick:
        if kind == "mac":
            return Pick()  # Apple is priced only through the Mac rule
        if not brand:
            return Pick(missing="brand")
        if clean(brand) in {clean(b) for b in self.cfg.priced_brands}:
            return Pick(label=brand)
        return Pick(reason=f"brand {brand!r} is not priced by the template (questions.md P10)")

    def _price(self, q: PriceQuery) -> PriceResult:
        cfg = self.cfg
        flags: list[str] = []
        kind = device_kind(q.brand, q.model)
        device_unknown = False
        if kind:
            device = "laptop"  # the skill prices Macs and Chromebooks on the laptop tables, K and C
        elif q.device_type in ("laptop", "desktop"):
            device = q.device_type
        elif q.device_type == "aio":
            return PriceResult(status="ask_njt", reason="all-in-ones are not in the template")
        elif cfg.unknown_device_type == "laptop":
            device, flags = "laptop", ["device_type_assumed"]
        else:  # ask (DEC-032). Meanwhile collect what a laptop would also need, so one ask covers it all
            device, device_unknown = "laptop", True

        extras = pricing_extras.adjust(kind, q.cpu_vendor, q.gpu_gb, self.variables, cfg.extras)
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
        elif proc.label:  # the RAM check needs the processor
            ram_type, ram_flags = v.ram_type(q.ram_type, rule_gen, cfg)
            ram = v.ram(device, q.ram_gb, ram_type, ram_flags) if ram_type else Pick(missing="ram_type")
        storage = v.storage(device, q.storage_gb, q.storage_type, rule_gen, cfg)
        screen = Pick()
        if device == "laptop" and q.screen_in is None:  # desktops ignore the screen
            screen = Pick(missing="screen_in") if cfg.missing_screen == "ask" else Pick(flags=("screen_not_stated",))
        working = Pick(missing="working") if q.working is None else Pick()
        gpu = Pick(missing="gpu_gb") if q.gpu_gb is None else Pick()  # 0 = stated: no dedicated GPU
        series = Pick(flags=("series_not_stated",)) if q.series is None else Pick(label=SERIES[q.series])
        brand = self._brand(q.brand, kind)
        picks = [brand, proc, ram, storage, screen, working, gpu, series]
        flags += [f for p in picks for f in p.flags] + list(extras.flags)
        flags = list(dict.fromkeys(flags))

        if brand.reason:
            return PriceResult(status="ask_njt", reason=brand.reason, flags=flags)
        # The old Proposal Form's RAM check (DEC-031): no price for an impossible CPU/RAM combination.
        if proc.label and ram_type and (warning := ram_check(proc.label, f"{q.ram_gb:g}GB {ram_type.upper()}")):
            return PriceResult(status="impossible_config", reason=warning, flags=flags)
        if device_unknown:  # other lookups wait for the answer: laptop and desktop tables differ
            missing = ["device_type"] + [p.missing for p in picks if p.missing]
            return PriceResult(status="incomplete", missing_fields=missing, flags=flags)
        if reasons := [p.reason for p in picks if p.reason]:
            return PriceResult(status="ask_njt", reason="; ".join(reasons), flags=flags)
        if missing := [p.missing for p in picks if p.missing]:
            return PriceResult(status="incomplete", missing_fields=missing, flags=flags)

        labels = RowLabels(
            type=type_, processor=proc.label, ram=ram.label, storage=storage.label,
            display=q.screen_in if device == "laptop" else None, series=series.label,
            working="Working" if q.working else "Not Working",
        )
        targets = {g: self.quote_row(labels, grade, extras.sp_factor, extras.quote_add) for g, grade in GRADES.items()}
        if any(t is None for t in targets.values()):
            return PriceResult(status="ask_njt", labels=labels, flags=flags,
                               reason=f"the template gives no quote for {proc.label}")
        if not cfg.rules_confirmed:
            flags.append("pricing_rules_unconfirmed")
        return PriceResult(status="priced", labels=labels, targets=targets, flags=flags)


def target_for(
    result: PriceResult, condition: str | None, cfg: PricingConfig
) -> tuple[str | None, float | None, list[str]]:
    """(price_basis, cash target, flags) for a stated condition. Unknown condition → no target."""
    if condition in GRADES:
        basis, flags = condition, []
    elif condition == "import":  # which target applies is open (questions.md P3)
        basis, flags = cfg.import_condition_basis, ["import_basis_assumed"]
    else:
        return None, None, []
    target = result.targets[basis]
    if target.at_floor:
        flags.append("target_at_floor")
    return basis, target.cash_target_inr, flags
