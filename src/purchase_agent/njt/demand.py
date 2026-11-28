"""Demand matching (spec §8): NJT's To Purchase rows as requirements, and the rows an offer item fits.

- Rows are alternative pools: an item records every row it fits, and quantities are never added up.
- Device, brand and processor must fit. So must the model, on rows whose Source is in
  demand.model_must_match_sources and that name models (B2B orders). RAM and storage may differ: the
  engine prices what is offered.
- A field the offer doesn't state never rules a row out. The match is partial and the agent asks.
  The same holds where the row can't be read (a processor spelling the mapping doesn't know).
  Only an item that every row rules out is not in demand (spec §9 rule 6).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, NamedTuple

import openpyxl

from purchase_agent.njt.vocabulary import Cpu, all_of, clean, demand_cpu, device_kind, model_key, offer_cpu

DEVICES = {"laptops": "laptop", "desktops": "desktop", "laptop": "laptop", "desktop": "desktop", "macs": "laptop",
           "mac": "laptop", "macbooks": "laptop", "chromebooks": "laptop", "chromebook": "laptop", "aio": "desktop",
           "all in one": "desktop", "all-in-one": "desktop"}  # "Item_group"; other groups (monitors) never match
# DEC-096: NJT renamed columns on 7 Nov ("Model" to "e.g Model", "Price Range" to "Purchase Price Range"): read either;
# a Priority column, once NJT adds one, marks the requirements to send first (and in the midday messages)
ALIASES = {"e.g model": "Model", "e.g. model": "Model", "eg model": "Model", "purchase price range": "Price Range",
           "high priority": "Priority", "high_priority": "Priority", "priority": "Priority",
           "priority ranking": "Rank", "priority rank": "Rank", "ranking": "Rank"}
PRIORITY_YES = {"high", "yes", "y", "urgent", "true", "1", "high priority", "p1"}
RANK = re.compile(r"^\s*p?\s*(\d+)\s*$", re.IGNORECASE)  # DEC-173: "Priority Ranking" (25 Nov): P1, P2, ...


@dataclass(frozen=True)
class Requirement:
    req_id: str  # the sheet row number
    type: Literal["b2b", "replenishment"]
    device: str | None
    brands: frozenset[str]
    processors: tuple[Cpu, ...]
    models: frozenset[str] = frozenset()  # model keys; on replenishment rows listed but not checked (an open question for NJT)
    unmapped: tuple[str, ...] = ()  # processor spellings the mapping doesn't know: can't tell if they fit
    order_source: str = ""  # the row's Source: B2B, B2C, B2B/B2C
    price_band: str | None = None  # "Price Range": kept, not matched
    qty: float | None = None
    created_at: str | None = None
    text: str = ""  # the row as written, for records: row numbers shift when NJT edits the tab
    model_text: str = ""  # the Model cell as NJT wrote it, for push summaries
    group: str = ""  # DEC-096: laptop, desktop, mac, chromebook or aio: which traders its requirement message goes to
    priority: bool = False  # DEC-096: marked High Priority in To Purchase
    rank: int | None = None  # DEC-173: the Priority Ranking column's P1, P2...; blank: after every ranked row


class DemandMatch(NamedTuple):
    result: Literal["match", "partial", "none", "no_demand_data"]
    req_ids: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()


def _text(cell) -> str:
    """A cell as text; Excel turns a model like 5410 into 5410.0."""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return "" if cell is None else str(cell)


def _split(cell) -> list[str]:
    return [p.strip() for p in _text(cell).split(",") if p.strip()]


ANY_BRAND = frozenset({"any", "all", "any brand", "all brands"})  # DEC-074: To Purchase's "Any" in Brand is any brand
SHOWN = ("Item_group", "Brand", "Model", "Processor", "qty", "Source", "Price Range")  # a row as records show it


def _qty(cell) -> float | None:
    """The row's quantity. Anything else ("50+", "TBD") stays in the row's text: it is never added up anyway."""
    try:
        return float(_text(cell).replace(",", "")) if _text(cell).strip() else None
    except ValueError:
        return None


def requirement(n: int, row: dict, model_sources: Iterable[str]) -> Requirement:
    cpus = [(p, demand_cpu(p)) for p in _split(row.get("Processor"))]
    models = frozenset(k for p in _split(row.get("Model")) if (k := model_key(p)))
    source = _text(row.get("Source")).strip()
    added = row.get("Date Added")
    return Requirement(
        req_id=str(n), type="b2b" if source in model_sources and models else "replenishment",
        device=DEVICES.get(clean(_text(row.get("Item_group")))), brands=frozenset(map(clean, _split(row.get("Brand")))),
        processors=tuple(c for _, c in cpus if c), models=models, unmapped=tuple(p for p, c in cpus if not c),
        order_source=source, price_band=_text(row.get("Price Range")) or None,
        qty=_qty(row.get("qty")),
        created_at=added.isoformat() if isinstance(added, datetime) else (_text(added) or None),
        text="; ".join(f"{c}: {v}" for c in SHOWN if (v := _text(row.get(c)).strip())),
        model_text=_text(row.get("Model")).strip(),
        group=_group(DEVICES.get(clean(_text(row.get("Item_group")))), row),
        priority=clean(_text(row.get("Priority"))) in PRIORITY_YES,
        rank=int(m[1]) if (m := RANK.match(_text(row.get("Rank")))) else None,
    )


def _group(device: str | None, row: dict) -> str:
    """DEC-096: the item group a requirement's message goes to: a Chromebook, a Mac (Apple, MacBook, iMac) or an
    all-in-one by its words, else its Item_group's laptop or desktop."""
    words = " ".join(_text(row.get(c)) for c in ("Item_group", "Brand", "Model", "Processor")).lower()
    if "chromebook" in words:
        return "chromebook"
    if re.search(r"\b(apple|macbook|imac|mac mini)\b", words):
        return "mac"
    if re.search(r"\b(aio|all[ -]in[ -]one)\b", words):
        return "aio"
    return device or ""


def _any_fits(r: Requirement, cpu: Cpu | None) -> bool | None:
    """A row's processors are alternatives: one that fits is enough."""
    if cpu is None:
        return None
    fits = [w.fits(cpu) for w in r.processors]
    return True if True in fits else None if None in fits or r.unmapped else False


def _xlsx_rows(path: Path, tab: str, seen: dict) -> Iterable[tuple[int, dict]]:
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True)[tab]
    return _grid_rows(ws.iter_rows(values_only=True), seen)


def _snapshot_rows(path: Path, seen: dict) -> Iterable[tuple[int, dict]]:
    """A snapshot of the live tab (njt/sources.py): the grid from A1, so row numbers are the sheet's."""
    return _grid_rows(json.loads(path.read_text(encoding="utf-8"))["rows"], seen)


def _grid_rows(grid: Iterable[Sequence], seen: dict) -> Iterable[tuple[int, dict]]:
    """Rows under the header row (the tab starts with a banner line). The first of two same-named columns
    wins. seen["header"] says whether a header row was found."""
    header = None
    for n, values in enumerate(grid, start=1):
        if header is None:
            names = [_text(v).strip() for v in values]
            if "Brand" in names and "Processor" in names:
                header = {}
                seen["header"] = True
                for i, name in enumerate(names):
                    header.setdefault(ALIASES.get(name.lower(), name), i)
            continue
        row = {name: values[i] if i < len(values) else None for name, i in header.items()}
        if row.get("Brand") or row.get("Processor"):
            yield n, row


def _csv_rows(path: Path) -> Iterable[tuple[int, dict]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row = {ALIASES.get((k or "").strip().lower(), k): v for k, v in row.items()}
            if row.get("Brand") or row.get("Processor"):
                yield reader.line_num, row


class Demand:
    def __init__(self, requirements: list[Requirement], desktops_enabled: bool, tab: str) -> None:
        self.requirements = requirements
        self.tab = tab
        self.source_hash = ""  # which file the rows came from; records carry it as demand_hash
        self.header_found = True
        self.desktops_enabled = desktops_enabled
        devices = {"laptop", "desktop"} if desktops_enabled else {"laptop"}
        self.active = [r for r in requirements if r.device in devices]
        self._by_id = {r.req_id: r for r in self.active}

    @classmethod
    def from_rows(cls, rows: Iterable[tuple[int, dict]], cfg: dict) -> Demand:
        if (cfg["source"], cfg["overlapping_rows"]) != ("to_purchase", "alternative_pools"):
            raise ValueError("demand: only source to_purchase (DEC-030) with alternative_pools is built")
        reqs = [requirement(n, row, cfg["model_must_match_sources"]) for n, row in rows]
        return cls(reqs, cfg["desktops_enabled"], cfg["to_purchase_tab"])

    @classmethod
    def load(cls, path: Path, cfg: dict) -> Demand:
        """NJT's To Purchase tab from a snapshot of the live sheet (.json) or an .xlsx copy, or invented rows
        in a .csv with the same columns."""
        suffix = path.suffix.lower()
        seen = {"header": suffix not in (".json", ".xlsx", ".xlsm")}  # a .csv's header is its first line
        rows = (_snapshot_rows(path, seen) if suffix == ".json" else
                _xlsx_rows(path, cfg["to_purchase_tab"], seen) if suffix in (".xlsx", ".xlsm") else _csv_rows(path))
        demand = cls.from_rows(rows, cfg)
        demand.header_found = seen["header"]
        demand.source_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        return demand

    def summary(self) -> str:
        """Counts only, and the processor spellings the mapping doesn't know (hardware names, no NJT data)."""
        b2b = sum(r.type == "b2b" for r in self.active)
        unmapped = sorted({p for r in self.active for p in r.unmapped})
        return (f"demand: {len(self.active)} of {len(self.requirements)} {self.tab} rows used ({b2b} B2B rows "
                f"naming models); the rest are desktops (demand.desktops_enabled off) or other item groups"
                + (f"; processor spellings not mapped (their rows never rule an item out on processor): "
                   f"{unmapped[:10]}" if unmapped else ""))

    def describe(self, req_ids: Iterable[str]) -> str:
        """The rows as written in this version (records keep it: the row numbers alone shift when NJT edits)."""
        return " | ".join(f"row {i}: {self._by_id[i].text}" for i in req_ids if i in self._by_id)

    def ref(self, req_ids: Iterable[str]) -> str:
        ids = list(req_ids)
        return f"{self.tab} row{'s' if len(ids) > 1 else ''} {', '.join(ids)}" if ids else ""

    def match(self, device_type: str | None, brand: str | None, model: str | None,
              cpu_tier: str | None, cpu_gen: int | None) -> DemandMatch:
        if not self.active:
            return DemandMatch("no_demand_data")
        if device_type in ("laptop", "desktop"):
            device = device_type
        else:  # a Mac or Chromebook not stated as a desktop is a laptop, as in pricing
            device = "laptop" if device_kind(brand, model) else None
        brand_key = clean(brand) if brand else None
        cpu = offer_cpu(cpu_tier, cpu_gen)
        model_k = model_key(model)
        fits, model_only = {}, False
        for r in self.active:
            checks = [
                None if device is None else device == r.device,
                True if r.brands & ANY_BRAND else None if brand_key is None else brand_key in r.brands,
                _any_fits(r, cpu),
            ]
            if r.type == "b2b":
                model_fit = None if model_k is None else model_k in r.models
                model_only = model_only or (model_fit is False and all_of(checks) is not False)
                checks.append(model_fit)
            fits[r.req_id] = all_of(checks)
        # Flags let a buyer find what rule 6 set aside: desktops while they are off, near misses on B2B models
        flags = ("desktop_demand_off",) if device == "desktop" and not self.desktops_enabled else ()
        for wanted, result in ((True, "match"), (None, "partial")):
            if ids := tuple(i for i, f in fits.items() if f is wanted):
                return DemandMatch(result, ids, flags + self._unchecked_models(ids, model_k))
        return DemandMatch("none", (), flags + (("b2b_model_differs",) if model_only else ()))

    def _unchecked_models(self, ids: tuple[str, ...], model_k: str | None) -> tuple[str, ...]:
        """A replenishment row's model list isn't checked. Flag the item when only that lets it in."""
        rows = [self._by_id[i] for i in ids]
        if all(r.type == "replenishment" and r.models and model_k not in r.models for r in rows):
            return ("requirement_models_not_checked",)
        return ()
