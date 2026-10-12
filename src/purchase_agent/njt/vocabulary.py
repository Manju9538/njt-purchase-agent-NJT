"""NJT vocabulary: the Price Finder's own labels, parsed into structured keys, and the rules that
resolve an offer's structured fields to one of those labels.

Labels are read from the sheet at runtime; this module knows only their formats. Where two labels
mean the same thing but carry different prices, the key is ambiguous and never resolved silently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from purchase_agent.config import PricingConfig

CpuTier = Literal[
    "i3", "i5", "i7", "i9", "m5", "m7", "pentium", "celeron",
    "ryzen_3", "ryzen_5", "ryzen_7", "ryzen_7_pro", "other",
]
Device = Literal["laptop", "desktop"]

INTEL_TIERS = {"i3", "i5", "i7", "i9"}
CORE_M_TIERS = {"m5", "m7"}
RYZEN_TIERS = {"ryzen_3": (3, False), "ryzen_5": (5, False), "ryzen_7": (7, False), "ryzen_7_pro": (7, True)}

_INTEL = re.compile(r"i([3579])(?:-(\d{1,2})(?:st|nd|rd|th))?")
_CORE_M = re.compile(r"intel core (m[57])")
_RYZEN = re.compile(r"amd ryzen (\d)( pro)?")
_RAM = re.compile(r"(\d+(?:\.\d+)?) ?gb(?: ?(ddr\d))?")
_STORAGE = re.compile(r"(\d+(?:\.\d+)?) ?(gb|tb)?(?: ?(ssd))?")
_SCREEN = re.compile(r'(\d+(?:\.\d+)?)"')
_GPU = re.compile(r"(\d+) ?gb")


def clean(label: Any) -> str:
    """Lowercase, non-breaking spaces to spaces, whitespace collapsed (the sheet mixes all three)."""
    return " ".join(str(label).replace("\xa0", " ").split()).lower()


def processor_key(label: str) -> tuple | None:
    s = clean(label)
    if m := _INTEL.fullmatch(s):
        return ("intel", f"i{m[1]}", int(m[2]) if m[2] else None)
    if m := _CORE_M.fullmatch(s):
        return ("core_m", m[1])
    if m := _RYZEN.fullmatch(s):
        return ("ryzen", int(m[1]), bool(m[2]))
    if "pentium" in s:
        return ("pentium",)
    return None


def ram_key(label: str) -> tuple | None:
    m = _RAM.fullmatch(clean(label))
    return (float(m[1]), m[2]) if m else None


def storage_key(label: str) -> tuple | None:
    """(size in GB, is_ssd). Labels without "SSD" are the plain entries. 1 TB = 1000 GB."""
    m = _STORAGE.fullmatch(clean(label))
    if not m:
        return None
    return (float(m[1]) * (1000 if m[2] == "tb" else 1), bool(m[3]))


def screen_key(label: str) -> float | None:
    m = _SCREEN.fullmatch(clean(label))
    return float(m[1]) if m else None


def gpu_key(label: str) -> int | None:
    s = clean(label)
    if s == "none":
        return 0
    m = _GPU.fullmatch(s)
    return int(m[1]) if m else None


KEY_FUNCS = {
    "LP": processor_key, "DP": processor_key,
    "LR": ram_key, "DR": ram_key,
    "LS": storage_key, "DS": storage_key,
    "CT": screen_key, "GT": gpu_key,
}


@dataclass(frozen=True)
class Pick:
    """One field resolved to a sheet label. label=None with no missing/reason means "leave blank"."""

    label: str | None = None
    missing: str | None = None  # the trader must state this field
    reason: str | None = None  # the sheet has no usable entry → Ask NJT
    flags: tuple[str, ...] = ()


class _Index:
    """Structured key → first sheet label with that key (VLOOKUP order).

    A key is ambiguous when two of its labels carry different prices.
    """

    def __init__(self, rows: list[tuple[Any, Any]], keyfn) -> None:
        self.label: dict[Any, str] = {}
        self.ambiguous: set[Any] = set()
        first_value: dict[Any, Any] = {}
        for label, value in rows:
            if not isinstance(label, str) or (key := keyfn(label)) is None:
                continue
            if key in self.label:
                if value != first_value[key]:
                    self.ambiguous.add(key)
                continue
            self.label[key] = label
            first_value[key] = value

    def pick(self, key: Any, what: str, flags: tuple[str, ...] = ()) -> Pick | None:
        if key in self.ambiguous:
            return Pick(reason=f"several sheet entries for {what} with different prices", flags=flags)
        if key in self.label:
            return Pick(label=self.label[key], flags=flags)
        return None


def _processor_pick(idx: _Index, tier: str | None, gen: int | None, cfg: PricingConfig) -> Pick:
    if tier is None:
        return Pick(missing="cpu_tier")
    flags: tuple[str, ...] = ()
    if tier in INTEL_TIERS:
        if gen is None:
            if cfg.missing_cpu_gen == "ask":
                return Pick(missing="cpu_gen")
            key, flags = ("intel", tier, None), ("cpu_generic_row",)
        else:
            key = ("intel", tier, gen)
    elif tier in CORE_M_TIERS:
        key = ("core_m", tier)
    elif tier in RYZEN_TIERS:
        key = ("ryzen", *RYZEN_TIERS[tier])
    elif tier == "pentium":
        key = ("pentium",)
    else:
        return Pick(reason=f"no sheet entry for cpu {tier!r}")
    if gen is not None and tier not in INTEL_TIERS:
        flags += ("cpu_gen_ignored",)
    what = f"cpu {tier}" + (f" gen {gen}" if tier in INTEL_TIERS and gen else "")
    return idx.pick(key, what, flags) or Pick(reason=f"no sheet entry for {what}")


def device_kind(brand: str | None, model: str | None) -> Literal["mac", "chromebook"] | None:
    """Mac or Chromebook, from the brand and model the trader wrote (the quotation skill's keywords)."""
    text = f" {clean(brand or '')} {clean(model or '')} "
    if "chromebook" in text:
        return "chromebook"
    if clean(brand or "") == "apple" or any(k in text for k in ("macbook", "imac", " mac ", "mac mini", "mac pro")):
        return "mac"
    return None


class RoceVocabulary:
    """Offer fields → labels of NJT's ROCE quotation template.

    tables[(device, kind)] holds (label, value) rows, kind being processor, ram or storage. RAM type
    follows DEC-021 and storage type DEC-022 when the trader doesn't state them.
    """

    _KEYS = {"processor": processor_key, "ram": ram_key, "storage": storage_key}

    def __init__(self, tables: dict[tuple[Device, str], list[tuple[Any, Any]]]) -> None:
        self._idx = {(device, kind): _Index(rows, self._KEYS[kind]) for (device, kind), rows in tables.items()}

    def processor(self, device: Device, tier: str | None, gen: int | None, cfg: PricingConfig) -> Pick:
        if tier == "pentium":  # "Pentium/C2D-" or "Intel Pentium": open (questions.md P16)
            return Pick(reason="a bare Pentium could be either template row (questions.md P16)")
        return _processor_pick(self._idx[device, "processor"], tier, gen, cfg)

    @staticmethod
    def ram_type(stated: str | None, gen: float | None, cfg: PricingConfig) -> tuple[str | None, tuple[str, ...]]:
        """DEC-021. A stated type wins. None when there is no generation to apply the rule to."""
        if stated:
            return stated, ()
        if not gen:
            return None, ()
        if gen >= cfg.ram_ddr5_from_gen:
            return "ddr5", ("ram_type_from_gen_rule",)
        return ("ddr4" if gen >= cfg.ram_ddr4_from_gen else "ddr3"), ("ram_type_from_gen_rule",)

    def ram(self, device: Device, gb: float, ram_type: str, flags: tuple[str, ...] = ()) -> Pick:
        what = f"{float(gb):g} GB {ram_type.upper()} RAM"
        found = self._idx[device, "ram"].pick((float(gb), ram_type), what, flags)
        return found or Pick(reason=f"no template entry for {what}", flags=flags)

    def storage(
        self, device: Device, gb: float | None, storage_type: str | None, gen: float | None, cfg: PricingConfig
    ) -> Pick:
        if gb is None:
            return Pick(missing="storage_gb")
        idx = self._idx[device, "storage"]
        g = float(gb)
        flags: tuple[str, ...] = ()
        if storage_type in ("ssd", "nvme"):
            ssd = True
        elif storage_type == "hdd":
            ssd = False
        else:  # DEC-022
            flags = ("storage_type_assumed",)
            if g == 250:
                if not gen:
                    return Pick(missing="storage_type")
                ssd = gen >= cfg.storage_250_ssd_from_gen
                if ssd:  # DEC-022: 250 GB from 10th gen is the template's 256 SSD entry
                    g, flags = 256.0, flags + ("storage_250_as_256_ssd",)
            elif g in cfg.storage_ssd_sizes_gb:
                ssd = True
            elif g in cfg.storage_hdd_sizes_gb:
                ssd = False
            elif any(k in idx.label for k in ((g, True), (g, False))):  # a size DEC-022 doesn't list: ask (DEC-032)
                return Pick(missing="storage_type")
            else:
                return Pick(reason=f"no template entry for {g:g} GB storage")
        what = f"{g:g} GB {'SSD' if ssd else 'HDD'}"
        return idx.pick((g, ssd), what, flags) or Pick(reason=f"no template entry for {what}", flags=flags)


class Vocabulary:
    def __init__(self, tables: dict[str, list[tuple[Any, Any]]]) -> None:
        self._idx = {name: _Index(tables[name], fn) for name, fn in KEY_FUNCS.items()}
        self._brands = [label for label, _ in tables["BT"] if isinstance(label, str)]

    def index(self, table: str) -> _Index:
        return self._idx[table]

    def brand(self, brand: str | None) -> Pick:
        if not brand:
            return Pick(missing="brand")
        for label in self._brands:
            # "Any" is a vendor-form option, not a brand; mapping offers to it is open (questions.md P10).
            if clean(label) == clean(brand) and clean(label) != "any":
                return Pick(label=label)
        return Pick(reason=f"brand {brand!r} not in sheet")

    def processor(self, device: Device, tier: str | None, gen: int | None, cfg: PricingConfig) -> Pick:
        return _processor_pick(self._idx["DP" if device == "desktop" else "LP"], tier, gen, cfg)

    def ram(
        self, device: Device, gb: float | None, ram_type: str | None, gen: float, cfg: PricingConfig
    ) -> list[Pick]:
        """Candidate RAM labels, primary first. Two candidates only when the DDR type is open.

        gen is the generation as the sheet's own RAM check reads it from the processor label.
        """
        if gb is None:
            return [Pick(missing="ram_gb")]
        idx = self._idx["DR" if device == "desktop" else "LR"]
        g = float(gb)

        def first(keys: tuple, what: str, flags: tuple[str, ...] = ()) -> Pick | None:
            for key in keys:
                if found := idx.pick(key, what, flags):
                    return found
            return None

        untyped_first = ((g, None), (g, "ddr3"))  # the sheet treats RAM without "DDR4" as DDR3
        if ram_type:
            keys = ((g, "ddr3"), (g, None)) if ram_type == "ddr3" else ((g, ram_type),)
            what = f"{g:g} GB {ram_type.upper()} RAM"
            return [first(keys, what) or Pick(reason=f"no sheet entry for {what}")]

        forced = "ddr5" if gen >= 13 else "ddr4" if gen >= 8 else None
        if forced:  # the sheet's RAM check allows only this type for the generation
            what = f"{g:g} GB {forced.upper()} RAM"
            flags = ("ram_type_from_gen_rule",)
            return [first(((g, forced),), what, flags) or Pick(reason=f"no sheet entry for {what}", flags=flags)]

        what = f"{g:g} GB RAM"
        if gen == 0:  # no generation (Ryzen, Core M…): the sheet doesn't check; PRICING_NOTES §5 default
            flags = ("ram_type_untyped_entry",)
            return [first(((g, None),), what, flags) or Pick(reason=f"no sheet entry for {what}", flags=flags)]

        # Below 8th gen: DDR3 and DDR4 both valid, priced differently (questions.md P5).
        policy = cfg.below_8th_untyped_ram
        if policy == "always_ask":
            return [Pick(missing="ram_type")]
        if policy == "assume_ddr3":
            picks = [first(untyped_first, what, ("ram_type_assumed",))]
        elif policy == "assume_ddr4":
            picks = [first(((g, "ddr4"),), what, ("ram_type_assumed",))]
        else:  # price_both_then_ask
            flags = ("ram_type_ambiguous",)
            picks = [first(untyped_first, what, flags), first(((g, "ddr4"),), what, flags)]
        found = [p for p in picks if p is not None]
        return [p for p in found if p.label] or found[:1] or [Pick(reason=f"no sheet entry for {what}")]

    def storage(
        self, device: Device, gb: float | None, storage_type: str | None, cfg: PricingConfig
    ) -> Pick:
        if gb is None:
            return Pick(missing="storage_gb")
        idx = self._idx["DS" if device == "desktop" else "LS"]
        g = float(gb)
        ssd, plain = (g, True), (g, False)
        flags: tuple[str, ...] = ()
        if storage_type in ("ssd", "nvme"):
            keys = (ssd,)
        elif storage_type == "hdd":
            keys = (plain,)
        elif ssd in idx.label and plain in idx.label:
            # Two entries for one size (512 and 1 TB today), type not stated (questions.md P7).
            keys = (ssd,) if cfg.storage_512_label == "ssd_when_ssd_or_unknown" else (plain,)
            flags = ("storage_label_ambiguous",)
        else:
            keys = (ssd, plain)
        what = f"{g:g} GB {storage_type or ''} storage".replace("  ", " ")
        for key in keys:
            if found := idx.pick(key, what, flags):
                return found
        return Pick(reason=f"no sheet entry for {what}")

    def screen(self, screen_in: float | None, cfg: PricingConfig) -> Pick:
        if screen_in is None:
            if cfg.missing_screen == "ask":
                return Pick(missing="screen_in")
            return Pick(flags=("screen_not_stated",))  # the sheet adds nothing for a blank screen
        what = f'{float(screen_in):g}" screen'
        return self._idx["CT"].pick(float(screen_in), what) or Pick(reason=f"no sheet entry for {what}")

    def gpu(self, gpu_gb: int | None) -> Pick:
        if gpu_gb is None:
            return Pick()
        what = f"{gpu_gb} GB GPU"
        return self._idx["GT"].pick(int(gpu_gb), what) or Pick(reason=f"no sheet entry for {what}")
