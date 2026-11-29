"""NJT vocabulary: the Price Finder's own labels, parsed into structured keys, and the rules that
resolve an offer's structured fields to one of those labels. Also the demand sheet's processor and
model spellings (spec §8's mapping table).

Labels are read from the sheet at runtime; this module knows only their formats. Where two labels
mean the same thing but carry different prices, the key is ambiguous and never resolved silently.
"""

from __future__ import annotations

import re
import unicodedata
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


_MARKS = str.maketrans("", "", "™®©️")  # "RTX™️ 2050", "NVIDIA®": marks traders paste (DEC-051)


def clean(label: Any) -> str:
    """Lowercase, whitespace collapsed (the sheet mixes spaces and non-breaking spaces), trademark marks
    dropped, and styled letters made plain by NFKC ("𝗗𝗘𝗟𝗟" → "dell")."""
    return " ".join(unicodedata.normalize("NFKC", str(label).translate(_MARKS)).split()).lower()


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


def _processor_pick(idx: _Index, tier: str | None, gen: int | None, cfg: PricingConfig, device: str | None = None) -> Pick:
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
        mapped = (cfg.ryzen_as_intel.get(device or "") or {}).get(tier)
        if mapped and key not in idx.label and key not in idx.ambiguous:  # DEC-122: no Ryzen row, the skill's Intel tier
            key, flags = ("intel", mapped[0], mapped[1]), ("cpu_mapped_from_ryzen",)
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


# Product families that name their maker (public product lines). A model number alone never does.
MODEL_FAMILIES = {
    "latitude": "Dell", "precision": "Dell", "inspiron": "Dell", "vostro": "Dell", "optiplex": "Dell", "xps": "Dell",
    "elitebook": "HP", "probook": "HP", "zbook": "HP", "elitedesk": "HP", "prodesk": "HP",
    "thinkpad": "Lenovo", "thinkcentre": "Lenovo", "thinkbook": "Lenovo", "ideapad": "Lenovo", "yoga": "Lenovo",
    "macbook": "Apple", "imac": "Apple", "vivobook": "Asus", "zenbook": "Asus", "expertbook": "Asus",
    "travelmate": "Acer", "aspire": "Acer", "surface": "Microsoft",
}
_FAMILY = re.compile(r"(?<![a-z])(" + "|".join(sorted(map(re.escape, MODEL_FAMILIES), key=len, reverse=True)) + r")")


# Makers' names as asset lists and invoices write them ("Dell Inc.", "Hewlett-Packard", "LENOVO"): the same brands
_BRAND_SPELLINGS = {"dell": "Dell", "dell technologies": "Dell", "hp": "HP", "hewlett packard": "HP",
                    "hewlett-packard": "HP", "hewlett packard enterprise": "HP", "lenovo": "Lenovo", "apple": "Apple",
                    "asus": "Asus", "asustek computer": "Asus", "asustek": "Asus", "acer": "Acer"}
_COMPANY = re.compile(r"[.,]|\b(inc|ltd|limited|corp|corporation|co|company|pvt|private)\b")


def canonical_brand(brand: str | None) -> str | None:
    """A known maker under its usual name ("Dell Inc." → Dell); any other brand as written."""
    if not brand:
        return brand
    key = " ".join(_COMPANY.sub(" ", clean(brand)).split())
    return _BRAND_SPELLINGS.get(key, brand)


def brand_from_model(model: str | None) -> str | None:
    """The maker a model's family names ("Latitude 5490" → Dell, "EliteBook 840 G5" → HP); None otherwise."""
    m = _FAMILY.search(clean(model or ""))
    return MODEL_FAMILIES[m[1]] if m else None


# DEC-080: product lines that are only ever laptops (public product lines), and laptop model numbers as traders write
# them without the line ("dell 5420" is a Latitude). NJT's buyers never ask (28 Oct: no device question after 15,956
# offers in their chats that don't say). Lines with desktops too (Vostro, Precision, XPS, Yoga, Legion, LOQ) stay a
# question; so do numbers Dell also gave desktops or all-in-ones, seen in NJT's chats or known, and Inspiron 54xx.
_LAPTOP_LINES = re.compile(r"(?<![a-z])(?:latitude|lati|elitebook|probook|zbook|thinkpad|thinkbook|ideapad|vivobook|zenbook"
                           r"|expertbook|travelmate|chromebook|macbook)")
_DESKTOP_WORDS = re.compile(r"desk|tower|sff|tiny|mini|optiplex|thinkcentre|eliteone|all ?in ?one|\baio\b|\b(?:22|23|24|27)\b")
_DELL_LAPTOP = re.compile(r"(?:insp(?:iron)?(?:1[3-7])?)?e?(\d[2-5]\d\d)")  # Latitude, Inspiron: the second digit is the screen class
_DELL_SHARED = {"3420", "3430", "3431", "3440", "3450", "3460", "3470", "3471",  # Precision, Vostro, Inspiron desktops too
                "3280", "5400", "5410", "5490", "7400", "7410"}  # all-in-ones too, written as desktops in NJT's chats
_HP_LAPTOP = re.compile(r"(?:x360)?(\d{3,4})r?g\d{1,2}")  # "445R G6": the R is the Ryzen ProBook (DEC-138)
_HP_LAPTOP_NUMBERS = {"820", "830", "840", "850", "860", "1030", "1040", "1050", "430", "440", "445", "450", "455", "460", "470",
                      "630", "640", "645", "650", "655", "240", "245", "250", "255", "340", "348"}  # not 400/600/800 (desktops)
_LENOVO_LAPTOP = re.compile(r"(?:[txl]\d{2,3}[a-z]?|e(?:1[4-6]|4[01]|[45]\d0)[a-z]?|p(?:1[4-7]|[57][1-3])[a-z]?"  # ThinkPad
                            r"|x1(?:carbon|yoga|nano|extreme)?)(?:gen\d+)?"  # not M (ThinkCentre), P330-P920 (ThinkStation), E73
                            r"|v1[457](?:g\d)?|slim[357]")  # V14/V15/V17 (not V50s, V530), IdeaPad Slim


# DEC-220 (F1): an Intel processor number, as written: "i5-8350U", "Core i5 10310U", "i7-1165G7", "i5-6500".
# With a dash any number; without one, only with the maker's letter after it ("i5 1000 pcs" is no processor)
_PROCESSOR_NUMBER = re.compile(r"(?<![a-z0-9])i([3579])(?:\s*-\s*(\d{4,5})(?:[a-z]{1,2}\d?)?|\s*(\d{4,5})[a-z]{1,2}\d?)(?![a-z0-9])",
                               re.IGNORECASE)


def gen_from_processor_number(text: str | None, tier: str | None = None) -> tuple[str, int] | None:
    """(tier, generation) a processor number written in the text gives: the 4- or 5-digit number's first digit, or its
    first two when it begins with 1 (10th to 14th gen: "10310", "1135", "1235"). Only the tier given, when one is;
    None when there is none, or two that differ (DEC-220: reading what is written, not a guess)."""
    found = set()
    for m in _PROCESSOR_NUMBER.finditer(text or ""):
        number = m[2] or m[3]
        gen = int(number[:2]) if number.startswith("1") else int(number[0])
        if 2 <= gen <= 14:
            found.add((f"i{m[1]}", gen))
    if tier:
        found = {f for f in found if f[0] == tier}
    return found.pop() if len(found) == 1 else None


def device_from_model(brand: str | None, model: str | None) -> str | None:
    """"laptop" for a model of a laptop-only line, written with its line or as traders write it without ("Latitude
    5490", "5420" from Dell, "840 G7" from HP, "T480" from Lenovo); None when it can't be told (asked)."""
    text = clean(model or "")
    if not text or _DESKTOP_WORDS.search(text):
        return None
    if _LAPTOP_LINES.search(text):
        return "laptop"
    shape = "".join(w for w in re.findall(r"[a-z0-9]+", text) if not _part_number(w))  # "V14 (82YTA00TIN)" is "v14"
    maker = clean(canonical_brand(brand) or "")
    m = _DELL_LAPTOP.fullmatch(shape)
    if maker == "dell" and m and m[1] not in _DELL_SHARED and not (shape.startswith("insp") and m[1][1] == "4"):
        return "laptop"  # not Inspiron 24 54xx: all-in-ones
    if maker == "hp" and (m := _HP_LAPTOP.fullmatch(shape)) and m[1] in _HP_LAPTOP_NUMBERS:
        return "laptop"
    if maker == "lenovo" and _LENOVO_LAPTOP.fullmatch(shape):
        return "laptop"
    return None


_THINKCENTRE = re.compile(r"m\d{2,3}[a-z]{0,2}")  # ThinkCentre M710, M720q, M93p, M910s
_THINKPAD = re.compile(r"(?:[txl]\d{2,3}[a-z]?|e(?:1[4-6]|4[01]|[45]\d0)[a-z]?|p(?:1[4-7]|[57][1-3])[a-z]?"
                       r"|x1(?:carbon|yoga|nano|extreme)?)(?:gen\d+)?")  # as _LENOVO_LAPTOP, its ThinkPads only


def brand_from_number(model: str | None) -> str | None:
    """DEC-138: the maker of a laptop number written without its line: a ThinkPad's ("T14 Gen 2", "T480", "E14", "L14",
    "X1 Carbon") is Lenovo's; an HP laptop number with its generation ("840 G5", "445R G6") is HP's. None otherwise
    ("5490" alone could be anyone's; an x360 is HP's, never a ThinkPad X)."""
    shape = "".join(w for w in re.findall(r"[a-z0-9]+", clean(model or "")) if not _part_number(w))
    if not shape or shape.startswith("x360") and not _HP_LAPTOP.fullmatch(shape):
        return None
    if (m := _HP_LAPTOP.fullmatch(shape)) and m[1] in _HP_LAPTOP_NUMBERS:
        return "HP"
    return "Lenovo" if _THINKPAD.fullmatch(shape) else None


def brand_from_lot_model(model: str | None) -> str | None:
    """DEC-110 (a stock list's row only, as NJT's lot-quotation skill derives the make from the model): a family's
    name (brand_from_model), else Lenovo for a ThinkPad or ThinkCentre number written alone (L470, L14, T480, M710).
    A text offer's brand still needs a family's name or is asked (DEC-045)."""
    if brand := brand_from_model(model):
        return brand
    shape = "".join(w for w in re.findall(r"[a-z0-9]+", clean(model or "")) if not _part_number(w))
    if shape and (_LENOVO_LAPTOP.fullmatch(shape) or _THINKCENTRE.fullmatch(shape)):
        return "Lenovo"
    return None


# --- Demand rows (To Purchase) ----------------------------------------------------------------------
# NJT's demand sheet spells processors its own way ("I5 - 8TH", "CORE I5 - 8TH GEN", "AMDRYZEN7-3000SERIES",
# "AMDRYZEN7PRO"); offers arrive as extraction's tiers. Both become a Cpu so they can be compared.

_DEMAND_INTEL = re.compile(r"(?:intel)?(?:core)?i([3579])(?:-?(\d{1,2})(?:st|nd|rd|th)(?:gen)?)?")
_DEMAND_RYZEN = re.compile(r"(?:amd)?ryzen([3579])(pro)?(?:-?(\d)000series)?")
_DEMAND_CORE_M = re.compile(r"(?:intel)?(?:core)?m([57])")
_DEMAND_AMD_A = re.compile(r"amd(a\d{1,2})")
_SERIES_WORDS = {"elitebook", "probook", "pb", "latitude", "thinkpad", "ideapad"}  # written or left out at will
_SERIES_PREFIX = re.compile(r"^(?:elitebook|probook|latitude|thinkpad|ideapad)(?=\w)")  # "Latitude5410"


def all_of(checks: list[bool | None]) -> bool | None:
    """False if any check fails, else None if any can't be told, else True."""
    if False in checks:
        return False
    return None if None in checks else True


@dataclass(frozen=True)
class Cpu:
    family: str  # intel, core_m, ryzen, pentium, celeron, amd_a
    tier: str  # i5; m5; "7" for Ryzen 7; a6
    gen: int | None = None  # Intel generation; for Ryzen, the series' first digit (3000 series → 3)
    pro: bool | None = None  # Ryzen Pro; None when an offer doesn't say

    def fits(self, offered: Cpu) -> bool | None:
        """Does an offered CPU fit this wanted one? None when the offer doesn't say enough to tell."""
        if (offered.family, offered.tier) != (self.family, self.tier):
            return False
        checks: list[bool | None] = []
        if self.gen is not None:
            checks.append(None if offered.gen is None else offered.gen == self.gen)
        if self.pro is not None:  # extraction writes Pro only when the trader does, so unwritten fits a plain row.
            checks.append(True if bool(offered.pro) == self.pro else None)  # Otherwise can't tell: never ruled out
        return all_of(checks)


def demand_cpu(token: str) -> Cpu | None:
    """One processor of a demand row; None for a spelling this mapping doesn't know ("UNKNOWN PROCESSOR")."""
    s = re.sub(r"\s", "", str(token).replace("\xa0", " ")).lower()  # "I5 - 8TH" and "I5-8TH" alike
    if m := _DEMAND_INTEL.fullmatch(s):
        return Cpu("intel", f"i{m[1]}", int(m[2]) if m[2] else None)
    if m := _DEMAND_RYZEN.fullmatch(s):
        return Cpu("ryzen", m[1], int(m[3]) if m[3] else None, bool(m[2]))
    if m := _DEMAND_CORE_M.fullmatch(s):
        return Cpu("core_m", f"m{m[1]}")
    if m := _DEMAND_AMD_A.fullmatch(s):
        return Cpu("amd_a", m[1])
    if s.removeprefix("intel") in ("pentium", "celeron"):
        return Cpu(s.removeprefix("intel"), "")
    return None


def offer_cpu(tier: str | None, gen: int | None) -> Cpu | None:
    """An offer's extracted tier as a Cpu; None when the tier is unknown or "other" (nothing to compare)."""
    if tier in INTEL_TIERS:
        return Cpu("intel", tier, gen)
    if tier in CORE_M_TIERS:
        return Cpu("core_m", tier)
    if tier in RYZEN_TIERS:
        n, pro = RYZEN_TIERS[tier]
        return Cpu("ryzen", str(n), gen, True if pro else None)
    if tier in ("pentium", "celeron"):
        return Cpu(tier, "")
    return None


_NO_RAM = (0.0, None)  # the ROCE template's "NO RAM" row
_NO_DRIVE = (0.0, False)  # its "no hdd", "No HDD" and "NoHDD" rows


def roce_ram_key(label: str) -> tuple | None:
    return _NO_RAM if clean(label) == "no ram" else ram_key(label)


def roce_storage_key(label: str) -> tuple | None:
    """storage_key, plus the no-drive rows and the combined rows ("256 GB SSD - 1TB", "500 GB-128 GB SSD"),
    a combined row keyed by its two drives in either order."""
    s = clean(label)
    if s.replace(" ", "") == "nohdd":
        return _NO_DRIVE
    parts = [storage_key(p.strip()) for p in s.split("-")]
    if len(parts) == 2 and all(parts):
        return ("two_drives", *sorted(parts))
    return storage_key(label)


# Written around a model, not part of it: labels, form factors (NJT doesn't track them), "touch", the brand
_MODEL_NOISE = {"mtm", "workstation", "laptop", "notebook", "touch", "model", "sff", "usff", "mt", "tiny", "micro",
                "tower", "dell", "hp", "lenovo", "apple", "asus", "acer",
                "retina", "4k", "5k"}  # display words are specs (guide rule 1): "iMac Retina 5K" is the iMac
# a year, bracketed or not: "MacBook Pro 2141 (2019)", "iMac 5K, 2019" (holdout v2, 24 Oct)
_MODEL_YEAR = re.compile(r"[(\[]\s*20[0-3]\d\s*[)\]]|(?<![\w.])(?:200[89]|201\d|202[0-6])(?![\w.])")
_SPLIT_SERIES = re.compile(r"\b(pro|elite|think|idea)[\s-]+(book|pad|centre)\b")  # "PRO-BOOK 440 G8"


def _part_number(word: str) -> bool:
    """A maker's product or part number ("D560860WIN9BE", "83LK009VIN", "6X4B2PA", HP's "BK2F0PT"): 7+ letters and
    digits, at least 2 of each, interleaved, so a model written as one word ("Vivobook15", "X1Carbon") isn't one."""
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    switches = sum(a.isdigit() != b.isdigit() for a, b in zip(w, w[1:]))
    return len(w) >= 7 and sum(c.isdigit() for c in w) >= 2 and sum(c.isalpha() for c in w) >= 2 and switches >= 2


def model_key(model: str | None) -> str | None:
    """"ELITEBOOK 840 G5", "Elitebook840G5", "840G5" and "840 g5" alike; brackets, dashes, "°", "|", ":", commas, a
    year, words like "MTM", "SFF" or "Retina", a word written twice, and a part number before or after the model don't
    count (DEC-051), so "Inspiron 3511 D560860WIN9BE" and "82K2022YIN Gaming 3" are "Inspiron 3511" and "Gaming 3",
    while "T14 Gen 2" stays apart from "T14"."""
    if not model:
        return None
    s = re.sub(r"[()\[\]{}_–—°|:,]", " ", _MODEL_YEAR.sub(" ", clean(model))).replace("thinkcenter", "thinkcentre")
    s = _SPLIT_SERIES.sub(r"\1\2", s)
    words = [_SERIES_PREFIX.sub("", w) for w in re.split(r"[\s-]+", s)
             if w and w not in _SERIES_WORDS | _MODEL_NOISE]
    words = [w for n, w in enumerate(words) if not n or w != words[n - 1]]  # "G15 5530 5530"
    while len(words) > 1 and _part_number(words[-1]):
        words.pop()
    while len(words) > 1 and _part_number(words[0]):
        words.pop(0)
    return "".join(words) or None


class RoceVocabulary:
    """Offer fields → labels of NJT's ROCE quotation template.

    tables[(device, kind)] holds (label, value) rows, kind being processor, ram or storage. RAM type
    follows DEC-021 and storage type DEC-022 when the trader doesn't state them.
    """

    _KEYS = {"processor": processor_key, "ram": roce_ram_key, "storage": roce_storage_key}

    def __init__(self, tables: dict[tuple[Device, str], list[tuple[Any, Any]]]) -> None:
        self._idx = {(device, kind): _Index(rows, self._KEYS[kind]) for (device, kind), rows in tables.items()}

    def processor(self, device: Device, tier: str | None, gen: int | None, cfg: PricingConfig) -> Pick:
        if tier == "pentium":  # "Pentium/C2D-" or "Intel Pentium": open with NJT
            return Pick(reason="a bare Pentium could be either template row")
        return _processor_pick(self._idx[device, "processor"], tier, gen, cfg, device)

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

    def no_ram(self, device: Device) -> Pick:
        """"No RAM" written: the template's NO RAM row (DEC-051)."""
        return self._idx[device, "ram"].pick(_NO_RAM, "no RAM") or Pick(reason="no template entry for no RAM")

    def two_drives(self, device: Device, first: tuple[float | None, str | None],
                   second: tuple[float | None, str | None]) -> Pick:
        """Two drives written ("1TB HDD + 256GB SSD"): the template's combined row, never their sum (DEC-051)."""
        drives = []
        for gb, kind in (first, second):
            if gb is None:
                return Pick(missing="storage_gb")
            if kind is None:  # which one is the SSD decides the row: ask (DEC-032)
                return Pick(missing="storage_type")
            drives.append((float(gb), kind in ("ssd", "nvme")))
        what = " + ".join(f"{g:g} GB {'SSD' if ssd else 'HDD'}" for g, ssd in drives)
        key = ("two_drives", *sorted(drives))
        found = self._idx[device, "storage"].pick(key, what, ("two_drives",))
        return found or Pick(reason=f"no template entry for {what}", flags=("two_drives",))

    def storage(
        self, device: Device, gb: float | None, storage_type: str | None, gen: float | None, cfg: PricingConfig
    ) -> Pick:
        if gb is None:
            return Pick(missing="storage_gb")
        idx = self._idx[device, "storage"]
        g = float(gb)
        if g == 0:  # "no SSD/HDD" written: the template's no-HDD row, so the standard drive comes off (DEC-051)
            return idx.pick(_NO_DRIVE, "no storage") or Pick(reason="no template entry for no storage")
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
            # "Any" is a vendor-form option, not a brand; mapping offers to it is open with NJT.
            if clean(label) == clean(brand) and clean(label) != "any":
                return Pick(label=label)
        return Pick(reason=f"brand {brand!r} not in sheet")

    def processor(self, device: Device, tier: str | None, gen: int | None, cfg: PricingConfig) -> Pick:
        return _processor_pick(self._idx["DP" if device == "desktop" else "LP"], tier, gen, cfg, device)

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
        if gen == 0:  # no generation (Ryzen, Core M…): the sheet doesn't check; the default
            flags = ("ram_type_untyped_entry",)
            return [first(((g, None),), what, flags) or Pick(reason=f"no sheet entry for {what}", flags=flags)]

        # Below 8th gen: DDR3 and DDR4 both valid, priced differently (TBC with NJT).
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
            # Two entries for one size (512 and 1 TB today), type not stated (TBC with NJT).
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
