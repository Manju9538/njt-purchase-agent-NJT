"""The daily tables built from the data capture (logging design 5.5): what the records mean for NJT's trade.

Two foundations every table uses:
- `config_key`: one key per configuration, however the model is written ("5420", "Latitude 5420" and "Dell 5420"
  are one), from the same normalisation pricing uses;
- `comparable_price`: cash per piece, with the GST divisors the engine compares prices with;
and `field_sources`: where each value came from (stated, assumed, picture, looked_up, agent). Only stated and
picture values ever count in price statistics.
"""

from __future__ import annotations

import re

from purchase_agent.config import get_settings
from purchase_agent.njt.extract import ExtractedItem
from purchase_agent.njt.normalise import normalise
from purchase_agent.njt.vocabulary import (MODEL_FAMILIES, brand_from_lot_model, brand_from_model, brand_from_number,
                                           canonical_brand, clean, _part_number)

# Lines whose bare numbers name them, as the agent already reads them: a Dell laptop number is a Latitude (DEC-080),
# a ThinkPad number a ThinkPad (DEC-138), an HP number with its generation an EliteBook (8xx, 10xx) or ProBook (4xx, 6xx)
_DELL_NUMBER = re.compile(r"e?(\d[2-9]\d\d)")
_THINKPAD = re.compile(r"(?:[txl]\d{2,3}[a-z]?|e(?:1[4-6]|4[01]|[45]\d0)[a-z]?|p(?:1[4-7]|[57][1-3])[a-z]?"
                       r"|x1(?:carbon|yoga|nano|extreme)?)(?:gen\d+)?")
_HP_NUMBER = re.compile(r"(?:x360)?(\d{3,4})r?g\d{1,2}")
_ALIASES = {"lati": "latitude", "elite": "elitebook", "pro": "probook"}
_FAMILY_WORDS = sorted(MODEL_FAMILIES, key=len, reverse=True)

# flags → (field, source)
FLAG_SOURCES = {
    "condition_assumed_as_is": ("condition", "assumed"), "gst_terms_assumed_cash": ("gst_terms", "assumed"),
    "ram_assumed": ("ram_gb", "assumed"), "ram_assumed_none": ("ram_gb", "assumed"),
    "storage_assumed": ("storage_gb", "assumed"), "storage_assumed_none": ("storage_gb", "assumed"),
    "screen_assumed": ("screen_in", "assumed"), "screen_not_stated": ("screen_in", "assumed"),
    "screen_from_model": ("screen_in", "looked_up"), "touch_assumed": ("touch", "assumed"),
    "gpu_assumed": ("gpu", "assumed"), "working_assumed": ("working", "assumed"),
    "device_type_assumed": ("device_type", "assumed"), "device_from_model": ("device_type", "looked_up"),
    "device_from_model_words": ("device_type", "looked_up"), "storage_type_assumed": ("storage_type", "assumed"),
    "ram_type_assumed": ("ram_type", "assumed"), "brand_from_model": ("brand", "looked_up"),
    "cpu_guessed_from_model": ("cpu_tier", "assumed"), "cpu_from_model_table": ("cpu_tier", "looked_up"),
    "lot_price_assumed_from_target": ("price", "assumed"), "per_piece_assumed_in_band": ("price", "assumed"),
}
FIELDS = ("device_type", "brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "ram_type", "storage_gb", "storage_type",
          "screen_in", "touch", "gpu", "working", "condition", "gst_terms", "qty", "price")


def configuration(record: dict) -> dict | None:
    """The configuration's parts (brand, family and whether it was written, model, processor, RAM, storage, grade);
    None when neither brand nor model is known."""
    ext = record.get("extracted")
    if not isinstance(ext, dict):
        return None
    try:
        n = normalise(ExtractedItem(**ext), get_settings().pricing)
    except Exception:
        return None
    q = n.query
    model_text = clean(q.model or ext.get("model_raw") or "")
    brand = (canonical_brand(q.brand) or brand_from_model(model_text) or _brand_in_text(model_text)
             or brand_from_number(model_text) or (brand_from_lot_model(model_text) if record.get("lot_id") else None))
    brand, family, written, number = _family_and_number(brand, model_text)
    if not brand and not number:
        return None
    return {"brand": (brand or "").lower(), "family": family, "family_written": written, "model": number,
            "cpu_tier": q.cpu_tier or "", "cpu_gen": q.cpu_gen, "ram_gb": q.ram_gb, "storage_gb": q.storage_gb,
            "condition": record.get("condition") or n.condition or "unknown"}


def config_key(record: dict) -> str | None:
    """`brand|family|model|cpu_tier|cpu_gen|ram_gb|storage_gb|condition`, lower case; None when brand and model are
    both unknown."""
    c = configuration(record)
    if c is None:
        return None
    return "|".join(_part(c[k]) for k in ("brand", "family", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb",
                                          "condition"))


def comparable_price(record: dict) -> float | None:
    """Cash per piece: the trader's per-piece price over the GST divisor for their terms, as the engine compares it.
    None for a lot's price (one price for the batch) or no price."""
    price = record.get("their_price_inr")
    if not price or record.get("lot_id") or record.get("status") == "document_lot_price":
        return None
    divisors = get_settings().pricing.gst_compare_divisors
    return price / divisors.get(record.get("gst_terms") or "unknown", 1.0)


def field_sources(record: dict, state: dict | None = None) -> dict[str, str]:
    """Where each value came from: stated (the trader wrote it), picture (read off a picture of a list), assumed (the
    agent filled it in), looked_up (from the model's name, a table or the web), agent (NJT's own price, repeated or
    accepted: price-first, or our counter). Only fields with a value."""
    ext = record.get("extracted") if isinstance(record.get("extracted"), dict) else {}
    values = {**{k: ext.get(k) for k in FIELDS}, "model": ext.get("model_raw"), "condition": record.get("condition"),
              "gst_terms": record.get("gst_terms"), "qty": record.get("qty"), "price": record.get("their_price_inr")}
    base = "picture" if record.get("attachment_kind") == "photo" else "stated"
    out = {k: base for k, v in values.items() if v not in (None, "", "unknown")}
    for flag in (f.strip() for f in str(record.get("flags") or "").split(",") if f.strip()):
        if flag in FLAG_SOURCES:
            name, source = FLAG_SOURCES[flag]
            if name in out or source != "assumed" or values.get(name) is None:
                out[name] = source
            if name == "cpu_tier" and "cpu_gen" in out:
                out["cpu_gen"] = source
    st = state or {}
    ours = {p for p in [st.get("last_counter"), *(st.get("offered") or [])] if p}
    if values["price"] and any(abs(values["price"] - p) < 1 for p in ours):
        out["price"] = "agent"  # the trader repeated or accepted NJT's price
    return out


def _brand_in_text(text: str) -> str | None:
    """A maker named at the start of the model ("Dell 5420")."""
    first = text.split()[0] if text.split() else ""
    brand = canonical_brand(first)
    return brand if brand and brand != first else None


def _family_and_number(brand: str | None, text: str) -> tuple[str | None, str, bool, str]:
    """The brand (from the line when only the line is written: "Lati 5420"), the product line (written, or as the
    agent reads a bare number) and the model number without brand and line."""
    words = [_ALIASES.get(w, w) for w in re.findall(r"[a-z0-9]+", text) if not _part_number(w)]
    brand = brand or next((MODEL_FAMILIES[w] for w in words if w in MODEL_FAMILIES), None)
    maker = (brand or "").lower()
    words = [w for w in words if canonical_brand(w) in (None, w) or canonical_brand(w).lower() != maker]
    family = next((w for w in words if w in MODEL_FAMILIES), "")
    number = "".join(w for w in words if w not in MODEL_FAMILIES and w != maker)
    if maker == "dell" and (m := _DELL_NUMBER.fullmatch(number)):
        number = m[1]  # "E5470" is the 5470
    if family:
        return brand, family, True, number
    if maker == "dell" and _DELL_NUMBER.fullmatch(number):
        return brand, "latitude", False, number
    if maker == "lenovo" and _THINKPAD.fullmatch(number):
        return brand, "thinkpad", False, number
    if maker == "hp" and (m := _HP_NUMBER.fullmatch(number)):
        line = m[1][0] if len(m[1]) == 3 else m[1][:2]
        return brand, {"8": "elitebook", "10": "elitebook", "4": "probook", "6": "probook"}.get(line, ""), False, number
    return brand, "", False, number


def _part(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).lower()
