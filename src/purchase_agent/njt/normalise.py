"""The code half of extraction: turn what the LLM read into numbers and a pricing query.

Prices are parsed here from the text the trader wrote, never taken as numbers from the LLM:
"17.5k" → 17500, "3.6 lakh" → 360000, and a bare price below price_shorthand_k_threshold is read
as thousands ("17" → 17000) and flagged price_scaled_k. Spec §9 notes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from purchase_agent.config import PricingConfig
from purchase_agent.njt.extract import ExtractedItem
from purchase_agent.njt.pricing import PriceQuery

_NUMBER = r"(\d+(?:\.\d+)?)"
_LAKH = re.compile(rf"{_NUMBER}\s*(?:lakhs?|lacs?|l)\b")
_THOUSAND = re.compile(rf"{_NUMBER}\s*k\b")
_PLAIN = re.compile(_NUMBER)
_GPU_GB = re.compile(r"(\d+)\s*gb")
_NO_GPU = re.compile(r"\b(integrated|no|without|nahi)\b")  # "integrated", "no graphics": no dedicated GPU


@dataclass
class NormalisedItem:
    query: PriceQuery
    unit_price_inr: float | None
    lot_price_inr: float | None
    qty: int | None
    condition: str
    gst_terms: str
    missing: list[str] = field(default_factory=list)  # what to ask the trader for
    flags: list[str] = field(default_factory=list)


def parse_price(text: str, k_threshold: int) -> tuple[float | None, list[str]]:
    """Rupees from a price as written. Ambiguous text (several numbers) gives None."""
    s = text.lower().replace(",", "").replace("₹", " ").replace("rs.", " ").replace("/-", " ")
    for pattern, scale in ((_LAKH, 100_000), (_THOUSAND, 1_000)):
        if len(found := pattern.findall(s)) == 1:
            return float(found[0]) * scale, []
    numbers = _PLAIN.findall(s)
    if len(numbers) != 1:
        return None, ["price_unparsed"]
    value = float(numbers[0])
    if value < k_threshold:
        return value * 1_000, ["price_scaled_k"]
    return value, []


def normalise(item: ExtractedItem, cfg: PricingConfig) -> NormalisedItem:
    flags: list[str] = []
    missing: list[str] = []

    price = None
    if item.price_text:
        price, price_flags = parse_price(item.price_text, cfg.price_shorthand_k_threshold)
        flags += price_flags
    unit = lot = None
    if item.price_kind == "lot":
        lot = price
        if lot is not None and item.qty:
            unit = lot / item.qty
            flags.append("unit_from_lot")
    elif item.price_kind == "per_unit" or item.qty == 1:  # one piece: per piece and lot are the same
        unit = price
    elif price is not None:  # per piece or for the lot? Ask, don't assume (DEC-032)
        missing.append("price_kind")
    if price is None:
        missing.append("price")
    elif unit is not None:
        low, high = cfg.plausible_unit_price_inr
        if not low <= unit <= high:
            flags.append("price_out_of_range")

    if item.condition_norm == "unknown":
        missing.append("condition")
    if item.gst_terms == "unknown" and cfg.ask_gst_terms:
        missing.append("gst_terms")

    # Null stays null: pricing asks for anything it needs that the trader didn't write (DEC-032).
    gpu_gb = None
    if item.gpu:
        if _NO_GPU.search(item.gpu.lower()):
            gpu_gb = 0
        elif m := _GPU_GB.search(item.gpu.lower()):
            gpu_gb = int(m[1])
    working = {"working": True, "not_working": False}.get(item.working)
    if item.references_previous:
        flags.append("references_previous")
    if item.llm_confidence == "low":
        flags.append("llm_low_confidence")

    query = PriceQuery(
        device_type=item.device_type, brand=item.brand, model=item.model_raw, cpu_vendor=item.cpu_vendor,
        cpu_tier=item.cpu_tier, cpu_gen=item.cpu_gen, ram_gb=item.ram_gb, ram_type=item.ram_type,
        storage_gb=item.storage_gb, storage_type=item.storage_type, screen_in=item.screen_in, working=working,
        gpu_gb=gpu_gb,
    )
    return NormalisedItem(query, unit, lot, item.qty, item.condition_norm, item.gst_terms, missing, flags)
