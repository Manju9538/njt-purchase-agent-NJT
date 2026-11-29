"""An offer's fields → the names NJT's ERP prices by (DEC-195, DEC-196, DEC-199).

Pure: the ERP's names come in as a table (`ErpNames`: the API's `pricing_values`, cached; or a snapshot), so the same
code runs live, in tests and in the replay. Each field has an ordered list of names that mean the same thing; the
first the ERP holds with a value in the item group's column is used. When none has one, the first that exists (or
the first of the list) is what NJT is asked to add (DEC-196): a different item never stands in for a missing one.

The ERP's own rules stay in the ERP (DEC-199): this only names what the trader offered.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from purchase_agent.config import PricingConfig
from purchase_agent.njt.pricing import PriceQuery
from purchase_agent.njt.vocabulary import MODEL_FAMILIES, RYZEN_TIERS, clean, device_kind, model_key

PROCESSOR, RAM, STORAGE, MODEL = "Processor Type1", "RAM Capacity", "Storage Capacity", "MODEL"
LAPTOP_GROUPS = {"Laptops", "Chromebooks", "MacBooks"}  # priced on laptop_value; every other group on desktop_value
_ORD = {1: "st", 2: "nd", 3: "rd"}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else _ORD.get(n % 10, 'th')}"


def _size(gb: float) -> str:
    """The ERP's size words: "512 GB", "1 TB" (1 TB = 1000 GB, spec §6.3)."""
    return f"{gb / 1000:g} TB" if gb >= 1000 and gb % 500 == 0 else f"{gb:g} GB"


@dataclass
class Problem:
    """A value the ERP can't price: what NJT is asked to add (one escalation per value, DEC-196)."""

    attribute: str  # Processor Type1, RAM Capacity, Storage Capacity, MODEL
    name: str  # the ERP name to add or fill, or what the trader wrote when nothing maps
    issue: str  # missing_in_erp (no such name), no_value (the name is there at 0), not_mapped (no ERP name for it)
    column: str  # laptop_value or desktop_value


@dataclass
class ErpRequest:
    item_group: str | None
    model: str | None
    attributes: dict[str, str] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # offer fields the trader hasn't given (asked as today)
    flags: list[str] = field(default_factory=list)
    engine_only: str | None = None  # priced on the agent's engine with nothing for NJT to add: "barebone"

    @property
    def column(self) -> str:
        return "laptop_value" if self.item_group in LAPTOP_GROUPS else "desktop_value"

    @property
    def priceable(self) -> bool:
        return bool(self.item_group and self.model and not self.problems and not self.missing
                    and not self.engine_only and {PROCESSOR, RAM, STORAGE} <= set(self.attributes))

    def payload(self) -> dict[str, Any]:
        """One offer as the API takes it."""
        return {"item_group": self.item_group, "model": self.model,
                "attributes": [{"attribute": a, "attribute_value": v} for a, v in self.attributes.items()]}


# ----------------------------------------------------------------------------------------------- the ERP's names
_VARIANT = [  # words the ERP writes into a model's name that make it a different row (its own value)
    ("touch", re.compile(r"\btouch\b")), ("fullset", re.compile(r"\bfull\s*set\b|\bfullset\b")),
    ("aio", re.compile(r"\baio\b|\ball[\s-]*in[\s-]*one\b")), ("chromebook", re.compile(r"\bchrome(?:book)?\b|\bcb\b")),
    ("win", re.compile(r"\bwin\b")), ("usff", re.compile(r"\busff\b")), ("sff", re.compile(r"\bsff\b")),
    ("tiny", re.compile(r"\btiny\b|\bmicro\b")), ("tower", re.compile(r"\btower\b|\bmt\b")),
    ("note", re.compile(r"\bkbd\b|\bwtb\b")),
]
_BRACKET_CPU = re.compile(r"\(\s*([ir])([3579])\s*\)")  # "PB 450 G7(I5)", "T14(R5)PRO": the row of one processor
_ABBREV = [(re.compile(r"^eb\b"), "elitebook "), (re.compile(r"^pb\b"), "probook ")]  # the ERP's short forms
_FAMILY_WORDS = sorted(MODEL_FAMILIES, key=len, reverse=True)


def model_parts(name: str | None) -> tuple[str | None, frozenset[str]]:
    """(core, variants): "T470 TOUCH" → ("t470", {touch}); "Optiplex 7010 USFF Fullset" → ("optiplex7010",
    {usff, fullset}); "EB 840 G5" → ("840g5", {}). The core is the agent's model_key of what is left."""
    if not name:
        return None, frozenset()
    s = clean(name)
    found = set()
    if m := _BRACKET_CPU.search(s):
        found.add(f"cpu_{m[1]}{m[2]}")  # cpu_i7, cpu_r7
        s = _BRACKET_CPU.sub(" ", s)
    for pat, repl in _ABBREV:
        s = pat.sub(repl, s)
    for tag, pat in _VARIANT:
        if pat.search(s):
            found.add(tag)
            s = pat.sub(" ", s)
    return model_key(s), frozenset(found)


def _family_free(core: str | None) -> str | None:
    """The core without a product family's name ("optiplex7010" → "7010"), for a second, brand-checked match."""
    if not core:
        return core
    for w in _FAMILY_WORDS:
        if core.startswith(w) and len(core) > len(w):
            return core[len(w):]
    return core


def _brand_of(text: str) -> str | None:
    t = clean(text)
    return next((b for w, b in MODEL_FAMILIES.items() if w in t.replace(" ", "")), None)


_INTEL_NAME = re.compile(r"^core\s*i([3579])\s*-\s*(\d{1,2})\s*(?:st|nd|rd|th)\s*gen$")
_RYZEN_NAME = re.compile(r"^(?:amd\s+)?ryzen\s*([3579])(\s*pro)?(?:\s*-\s*(\d)000\s*series)?$")
_CORE_M_NAME = re.compile(r"^intel\s+core\s+(m[357])$")


def processor_name_key(name: str) -> tuple | None:
    """An ERP processor name as the agent's fields: ("intel", "i5", 8); ("ryzen", 5, False, 3) for "AMD Ryzen 5 -
    3000 Series", ("ryzen", 5, True, None) for "AMD RYZEN 5 PRO"; ("core_m", "m5"); ("pentium",), ("celeron",).
    None for names the agent's fields can't tell apart (a numbered Ryzen, an A-series, Xeon, Apple chips)."""
    s = clean(name)
    if m := _INTEL_NAME.match(s):
        return ("intel", f"i{m[1]}", int(m[2]))
    if m := _RYZEN_NAME.match(s):
        return ("ryzen", int(m[1]), bool(m[2]), int(m[3]) if m[3] else None)
    if m := _CORE_M_NAME.match(s):
        return ("core_m", m[1])
    if s == "intel pentium":
        return ("pentium",)
    if s in ("intel celeron", "celeron"):
        return ("celeron",)
    return None


_PART = re.compile(r"^(\d+(?:\.\d+)?)\s*(gb|tb)\s*(.*)$")


def storage_name_key(name: str, hdd_sizes: set[float]) -> tuple | None:
    """An ERP storage name as drives: ((256.0, "ssd"),) for "256 GB SSD"; ((500.0, "hdd"), (256.0, "ssd")) for "500
    GB-256 GB SSD"; a plain size is a hard disk at the sizes hard disks come in, else an SSD. M.2 and mSATA names are
    keyed apart ("ssd_m2", "ssd_msata"): they are their own rows."""
    s = clean(name)
    if s in ("no disk", "no hdd", "no storage"):
        return ()
    drives = []
    for part in [p.strip() for p in s.split("-")]:
        m = _PART.match(part)
        if not m:
            return None
        gb = float(m[1]) * (1000 if m[2] == "tb" else 1)
        rest = m[3]
        if "m.2" in rest:
            kind = "ssd_m2"
        elif "msata" in rest:
            kind = "ssd_msata"
        elif "ssd" in rest:
            kind = "ssd"
        elif "hdd" in rest:
            kind = "hdd"
        elif not rest:
            kind = "hdd" if gb in hdd_sizes else "ssd"
        else:
            return None
        drives.append((gb, kind))
    return tuple(sorted(drives))


class ErpNames:
    """The ERP's names, each with whether it carries a value in the laptop and the desktop column.

    attributes: {attribute: {name: [laptop valued, desktop valued]}}; models: {name: {"group", "brand", "priced",
    "uses"}} (priced: the Models record's own model_price, the ERP's second source for a model's value; uses: how
    many of NJT's items carry the model, which breaks a tie between two spellings of one model).
    """

    def __init__(self, attributes: dict[str, dict[str, list[bool]]], models: dict[str, dict[str, Any]],
                 hdd_sizes: set[float] | None = None, version: str | None = None) -> None:
        self.attributes, self.models, self.version = attributes, models, version
        self.hdd_sizes = hdd_sizes or {160.0, 250.0, 320.0, 500.0, 750.0, 1000.0, 2000.0}
        self._lower = {a: {clean(n): n for n in names} for a, names in attributes.items()}
        self._cpu: dict[tuple, list[str]] = defaultdict(list)
        for n in attributes.get(PROCESSOR, {}):
            if (k := processor_name_key(n)) is not None:
                self._cpu[k].append(n)
        self._disk: dict[tuple, list[str]] = defaultdict(list)
        for n in attributes.get(STORAGE, {}):
            if (k := storage_name_key(n, self.hdd_sizes)) is not None:
                self._disk[k].append(n)
        self._model: dict[str, list[str]] = defaultdict(list)
        self._model_free: dict[str, list[str]] = defaultdict(list)
        for n in set(attributes.get(MODEL, {})) | set(models):
            core, _ = model_parts(n)
            if core:
                self._model[core].append(n)
                self._model_free[_family_free(core)].append(n)

    # -- lookups
    def exists(self, attribute: str, name: str) -> str | None:
        """The ERP's own spelling of a name, matched without case or spacing ("CORE I5 - 8TH GEN")."""
        return self._lower.get(attribute, {}).get(clean(name))

    def valued(self, attribute: str, name: str, column: str) -> bool:
        pair = self.attributes.get(attribute, {}).get(name)
        on = bool(pair and pair[0 if column == "laptop_value" else 1])
        if attribute == MODEL and not on:
            on = bool(self.models.get(name, {}).get("priced"))
        return on

    def model_brand(self, name: str) -> str | None:
        return (self.models.get(name) or {}).get("brand") or _brand_of(name)

    def rows_for(self, model: str | None) -> list[str]:
        """The ERP's model rows for what the trader wrote: the same core, else (a bare number, "5490") the rows whose
        core is that number after its family's name ("Latitude 5490")."""
        core, _ = model_parts(model)
        if not core:
            return []
        return self._model.get(core) or self._model_free.get(core, [])

    def brands_for(self, model: str | None) -> set[str]:
        """The brands NJT's items give the model the trader wrote (DEC-214): one places it; none or two don't."""
        return {b for n in self.rows_for(model) if (b := self.model_brand(n))}

    # -- loading
    @classmethod
    def from_snapshot(cls, folder: Path) -> ErpNames:
        """The phase 1 snapshot (data/erp/<date>/snapshot/): attributes.json, models.json, items_index.json."""
        attrs = json.loads((folder / "attributes.json").read_text(encoding="utf-8"))
        models = json.loads((folder / "models.json").read_text(encoding="utf-8"))
        index = json.loads((folder / "items_index.json").read_text(encoding="utf-8"))
        brands: dict[str, Counter] = defaultdict(Counter)
        for rows in index.values():
            for r in rows:
                if r.get("item_model") and r.get("brand"):
                    brands[r["item_model"]][r["brand"]] += 1
        attributes = {a: {v["attribute_value"]: [bool(v.get("laptop_value")), bool(v.get("desktop_value"))]
                          for v in vals if v.get("attribute_value")}
                      for a, vals in attrs.items() if a in (PROCESSOR, RAM, STORAGE, MODEL)}
        uses = Counter(r["item_model"] for rows in index.values() for r in rows if r.get("item_model"))
        mods = {m["name"]: {"group": m.get("item_group"), "priced": bool(m.get("model_price")),
                            "brand": brands[m["name"]].most_common(1)[0][0] if brands.get(m["name"]) else None,
                            "uses": uses.get(m["name"], 0)}
                for m in models}
        for name, c in brands.items():  # MODEL values with no Models record still get the brand items give them
            mods.setdefault(name, {"group": None, "priced": False, "brand": c.most_common(1)[0][0],
                                   "uses": uses.get(name, 0)})
        return cls(attributes, mods, version=folder.parent.name)

    @classmethod
    def from_api(cls, values: dict[str, Any]) -> ErpNames:
        """The API's pricing_values answer: {"version", "attributes", "models"} in this class's own shape."""
        return cls(values["attributes"], values["models"], version=values.get("version"))

    def dump(self) -> dict[str, Any]:
        return {"version": self.version, "attributes": self.attributes, "models": self.models}


# ----------------------------------------------------------------------------------------------- the mapping
def item_group(q: PriceQuery) -> str | None:
    """The item group from the device: its price column is all the As Is price depends on (K and C only change the
    selling price)."""
    kind = device_kind(q.brand, q.model)
    if q.device_type == "laptop":
        return {"chromebook": "Chromebooks", "mac": "MacBooks"}.get(kind or "", "Laptops")
    if q.device_type == "desktop":
        return "Desktops"
    if q.device_type == "aio":
        return "AIO"
    return None


def _pick(names: ErpNames, attribute: str, candidates: list[str], column: str, req: ErpRequest,
          wrote: str | None = None) -> str | None:
    """The first candidate the ERP holds with a value; else a Problem naming what NJT should add."""
    have = [n for c in candidates if (n := names.exists(attribute, c))]
    for n in have:
        if names.valued(attribute, n, column):
            return n
    if have:
        req.problems.append(Problem(attribute, have[0], "no_value", column))
    elif candidates:
        req.problems.append(Problem(attribute, candidates[0], "missing_in_erp", column))
    else:
        req.problems.append(Problem(attribute, wrote or "?", "not_mapped", column))
    return None


def _processor(q: PriceQuery, names: ErpNames, req: ErpRequest) -> str | None:
    tier, gen = q.cpu_tier, q.cpu_gen
    if not tier:
        req.missing.append("cpu_tier")
        return None
    if tier in ("i3", "i5", "i7", "i9"):
        if not gen:
            req.missing.append("cpu_gen")
            return None
        return _pick(names, PROCESSOR, [f"Core {tier} - {_ordinal(gen)} Gen"], req.column, req)
    if tier in ("m5", "m7"):
        return _pick(names, PROCESSOR, [f"Intel Core {tier.upper()}"], req.column, req)
    if tier in ("pentium", "celeron"):
        return _pick(names, PROCESSOR, [f"Intel {tier.title()}"], req.column, req)
    if tier in RYZEN_TIERS:
        n, pro = RYZEN_TIERS[tier]
        exact = names._cpu.get(("ryzen", n, pro, gen), []) if gen else []
        generic = names._cpu.get(("ryzen", n, pro, None), [])
        generic = sorted(generic, key=lambda x: not clean(x).startswith("amd"))  # "AMD RYZEN 5" before "RYZEN 5"
        found = _pick(names, PROCESSOR, exact + generic or [f"AMD Ryzen {n}{' PRO' if pro else ''}"
                                                            + (f" - {gen}000 Series" if gen else "")], req.column, req)
        if found and gen and found not in exact:
            req.flags.append("erp_processor_series_generic")  # "Ryzen 5 5500U" on the ERP's plain Ryzen 5 row
        return found
    req.problems.append(Problem(PROCESSOR, f"{q.cpu_vendor or ''} {tier}".strip(), "not_mapped", req.column))
    return None


def _ram(q: PriceQuery, processor: str | None, names: ErpNames, req: ErpRequest) -> str | None:
    if q.ram_gb is None:
        req.missing.append("ram_gb")
        return None
    gb = _size(q.ram_gb)
    stated = q.ram_type
    if stated == "ddr5":  # DDR5 on 12th and 13th gen at DDR4 rates for now (27 Nov; DEC-172)
        stated = "ddr4"
        req.flags.append("ram_ddr5_as_ddr4")
    gen = re.search(r"(\d+)(?:st|nd|rd|th)\s*Gen", processor or "", re.I)
    if gen and int(gen[1]) >= 5:
        # The ERP's own rule: Intel 5th gen and later are priced on the "<size> DDR4" row, whatever type was
        # written, and NJT's strict check requires that row (its ram_ddr4_adjustment). Naming it is the same price.
        return _pick(names, RAM, [f"{gb} DDR4"], req.column, req)
    if stated == "ddr4":
        return _pick(names, RAM, [f"{gb} DDR4"], req.column, req)  # sent by its type (DEC-199)
    if stated == "ddr3":
        return _pick(names, RAM, [f"{gb} DDR3", gb], req.column, req)  # the plain rows are the DDR3-era ones
    return _pick(names, RAM, [gb], req.column, req)


def _is_ssd(gb: float, kind: str | None, gen: int | None, cfg: PricingConfig, req: ErpRequest) -> bool | None:
    if kind in ("ssd", "nvme"):
        return True
    if kind == "hdd":
        return False
    if gb == 250:  # DEC-022
        if not gen:
            return None
        req.flags.append("storage_type_assumed")
        return gen >= cfg.storage_250_ssd_from_gen
    if gb in cfg.storage_ssd_sizes_gb or gb < 160:
        req.flags.append("storage_type_assumed")
        return True
    if gb in cfg.storage_hdd_sizes_gb or gb == 2000:
        req.flags.append("storage_type_assumed")
        return False
    return None


def _storage(q: PriceQuery, names: ErpNames, cfg: PricingConfig, req: ErpRequest) -> str | None:
    if q.storage_gb is None:
        req.missing.append("storage_gb")
        return None
    drives, gen = [], q.cpu_gen if q.cpu_tier in ("i3", "i5", "i7", "i9") else None
    for gb, kind in ((q.storage_gb, q.storage_type), (q.storage2_gb, q.storage2_type)):
        if not gb:
            continue
        gb = float(gb)
        ssd = _is_ssd(gb, kind, gen, cfg, req)
        if ssd is None:
            req.missing.append("storage_type")
            return None
        if gb == 250 and ssd:
            gb = 256.0  # DEC-022: 250 GB from 10th gen is a 256 GB SSD
        drives.append((gb, "ssd" if ssd else "hdd"))
        if kind == "nvme":
            req.flags.append("erp_nvme_as_ssd")  # the ERP's M.2 rows are form factors; an NVMe is priced as an SSD
    key = tuple(sorted(drives))
    found = names._disk.get(key, [])
    # the ERP's usual spelling first: "256 GB SSD" before a plain "256 GB", a plain "1 TB" before "1 TB HDD"
    found = sorted(found, key=lambda n: (("ssd" in clean(n)) != any(k == "ssd" for _, k in key) if len(key) == 1
                                         else 0, len(n)))
    words = "-".join(f"{_size(g)}{' SSD' if k == 'ssd' else ''}" for g, k in sorted(drives, key=lambda d: d[1]))
    return _pick(names, STORAGE, found or [words], req.column, req)


def _model(q: PriceQuery, names: ErpNames, req: ErpRequest) -> str | None:
    """The ERP's model row for what the trader wrote: same core, then the variant that fits (touch from the answer,
    form factors and the like from the words), else the plain row. A row only a variant has is flagged."""
    core, variants = model_parts(q.model)
    if not core:
        req.missing.append("model")
        return None
    variants = set(variants)
    if q.touch:
        variants.add("touch")
    kind = device_kind(q.brand, q.model)
    if kind == "chromebook":
        variants.add("chromebook")
    brand = (q.brand or "").lower() or None
    if not brand and len({b.lower() for b in names.brands_for(q.model)}) > 1:
        req.missing.append("brand")  # DEC-214: a bare number the ERP holds under two brands: the trader is asked
        return None
    pool = names._model.get(core, [])
    if not pool:
        pool = [n for n in names._model_free.get(_family_free(core), [])
                if brand and (names.model_brand(n) or "").lower() == brand]
        if pool:
            req.flags.append("erp_model_family_matched")
    if not pool and not brand:
        req.missing.append("brand")  # DEC-214: a bare number the ERP doesn't place: its brand is asked first
        return None
    if brand:
        pool = [n for n in pool if (names.model_brand(n) or brand).lower() == brand] or []
    if not pool:
        req.problems.append(Problem(MODEL, q.model or "?", "missing_in_erp", req.column))
        return None

    cpu = {"ryzen_3": "cpu_r3", "ryzen_5": "cpu_r5", "ryzen_7": "cpu_r7", "ryzen_7_pro": "cpu_r7"}.get(
        q.cpu_tier or "", f"cpu_{q.cpu_tier}")

    def cpu_tag(n: str) -> str | None:
        return next((t for t in model_parts(n)[1] if t.startswith("cpu_")), None)

    pool = [n for n in pool if cpu_tag(n) in (None, cpu)]  # never another processor's row
    if not pool:
        req.problems.append(Problem(MODEL, q.model or "?", "missing_in_erp", req.column))
        return None
    if q.touch is None and "touch" not in variants and len({"touch" in model_parts(n)[1] for n in pool}) == 2:
        req.missing.append("touch")  # DEC-215: the ERP holds a touch and a plain row of this model: asked
        return None

    def score(n: str) -> tuple:
        v = {t for t in model_parts(n)[1] if not t.startswith("cpu_")}
        v = v - {"win", "note"} if "win" not in variants else v - {"note"}
        uses = (names.models.get(n) or {}).get("uses", 0)
        # fewest differences, then the processor's own row, then the spelling most of NJT's items carry
        return (len(v ^ variants), cpu_tag(n) != cpu, -uses, len(n))

    pool = sorted(pool, key=score)
    best = pool
    v0 = {t for t in model_parts(best[0])[1] if not t.startswith("cpu_")}
    if (v0 - variants) or (variants - v0 - {"chromebook"}):
        req.flags.append("erp_model_variant_assumed")  # e.g. a TOUCH row for a non-touch offer, or no SFF row
    valued = [n for n in pool if names.valued(MODEL, n, req.column)]
    if best[0] in valued:
        return best[0]
    req.problems.append(Problem(MODEL, best[0], "no_value", req.column))
    return None


def map_offer(q: PriceQuery, names: ErpNames, cfg: PricingConfig) -> ErpRequest:
    """One offer → the ERP's names, or what stops it (missing offer fields: asked as today; problems: the ERP lacks a
    value, so the engine prices it and NJT is told, DEC-196)."""
    req = ErpRequest(item_group=item_group(q), model=None)
    if not req.item_group:
        req.missing.append("device_type")
        return req
    if q.ram_gb == 0 or (q.storage_gb == 0 and not q.storage2_gb):
        req.engine_only = "barebone"  # no RAM or no disk: the engine prices it (DEC-209)
        req.flags.append("erp_barebone_engine")
        return req
    req.model = _model(q, names, req)
    processor = _processor(q, names, req)
    if processor:
        req.attributes[PROCESSOR] = processor
    if (ram := _ram(q, processor, names, req)) is not None:
        req.attributes[RAM] = ram
    if (storage := _storage(q, names, cfg, req)) is not None:
        req.attributes[STORAGE] = storage
    req.flags = list(dict.fromkeys(req.flags))
    return req
