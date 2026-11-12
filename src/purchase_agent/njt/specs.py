"""The web spec check (DEC-095): does an offer's configuration exist for its model?

- lookup(): one web search per model (OpenAI's web_search tool, manufacturer pages first), as structured specs:
  processors, screen sizes, touch, graphics card, RAM type and maximum, with the links read. The local LLM cache
  keeps it, so a model is searched once.
- check(): code compares the offer's stated fields with those specs: ok, a list of what doesn't match, or unknown.

The model only reads web pages; whether the offer matches is decided here, in code. Nothing here is sent to the
trader: the conversation asks them to recheck once (DEC-095) with a fixed text built from check()'s findings.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from purchase_agent.core.llm import LLM, LLMResult
from purchase_agent.njt.vocabulary import CpuTier, canonical_brand

PROMPT_VERSION = "model_specs_v2"  # DEC-105: a name without its generation marker covers every generation
INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
SCREEN_TOLERANCE_IN = 0.35  # 15.6 vs 15.0 is a different screen; 14.0 vs 14 is the same


class ProcessorOption(BaseModel):
    cpu_tier: CpuTier
    cpu_gen: int | None


class ModelSpec(BaseModel):
    found: bool
    model: str
    device_type: Literal["laptop", "desktop", "aio", "unknown"]
    processors: list[ProcessorOption]
    screen_sizes_in: list[float]
    touch: Literal["never", "optional", "always", "unknown"]
    graphics: Literal["none", "optional", "always", "unknown"]
    ram_types: list[Literal["ddr3", "ddr4", "ddr5"]]
    max_ram_gb: int | None
    sources: list[str]


def model_name(brand: str | None, model: str | None) -> str | None:
    """The name searched for, the same however the trader spelled it, so one model is searched once."""
    if not model:
        return None
    text = " ".join(f"{canonical_brand(brand) or brand or ''} {model}".split()).lower()
    return text if brand or re.search(r"[a-z]", model.lower()) else None


def lookup(llm: LLM, name: str, cfg: dict, cache_only: bool = False) -> LLMResult[ModelSpec]:
    """The model's specs from the web: one call, cached by name; cache_only: from the cache only (DEC-113)."""
    return llm.parse(instructions=INSTRUCTIONS, input=f"MODEL: {name}", schema=ModelSpec, prompt_version=PROMPT_VERSION,
                     cache_only=cache_only,
                     web_search={"allowed_domains": cfg.get("allowed_domains") or [],
                                 "search_context_size": cfg.get("search_context_size") or "medium"})


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _tier(t: str) -> str:
    return t.replace("_", " ").replace("ryzen", "Ryzen").title() if t.startswith("ryzen") else t.capitalize() if t in (
        "celeron", "pentium") else t


def _either(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} or {items[-1]}"


def _options(spec: ModelSpec) -> str:
    """What the model came with, in words, Intel and AMD apart: "i5 or i7 7th or 8th gen", "i5 11th gen, or Ryzen 5
    (4000 series)"."""
    out = []
    for amd in (False, True):
        group = [p for p in spec.processors if p.cpu_tier.startswith("ryzen") == amd]
        if not group:
            continue
        tiers = _either(sorted({_tier(p.cpu_tier) for p in group}))
        gens = sorted({p.cpu_gen for p in group if p.cpu_gen})
        if not gens:
            out.append(tiers)
        elif amd:
            out.append(f"{tiers} ({_either([f'{g}000' for g in gens])} series)")
        else:
            out.append(f"{tiers} {_either([_ordinal(g) for g in gens])} gen")
    return ", or ".join(out)


def check(spec: ModelSpec | None, offer: dict) -> dict:
    """The offer's stated fields against the model's specs. offer: device_type, cpu_tier, cpu_gen, screen_in, touch,
    gpu_gb, ram_gb, ram_type (None when not stated: nothing is checked for it). The result: status ok / mismatch /
    unknown, what doesn't match in words, the field each concerns, the model as found and the first source."""
    if spec is None or not spec.found:
        return {"status": "unknown", "mismatches": [], "fields": [], "model": "", "source": ""}
    found, fields = [], []
    name = spec.model
    device = offer.get("device_type")
    if device in ("laptop", "desktop", "aio") and spec.device_type not in ("unknown", device):
        found.append(f"the {name} is a {spec.device_type}")
        fields.append("device_type")
    tier, gen = offer.get("cpu_tier"), offer.get("cpu_gen")
    if spec.processors and (tier or gen):
        fits = [p for p in spec.processors if (not tier or p.cpu_tier == tier) and (not gen or not p.cpu_gen or p.cpu_gen == gen)]
        if not fits:
            found.append(f"the {name} came with {_options(spec)}")
            fields.append("cpu_gen" if tier and any(p.cpu_tier == tier for p in spec.processors) else "cpu_tier")
    screen = offer.get("screen_in")
    if screen and spec.screen_sizes_in and not any(abs(screen - s) <= SCREEN_TOLERANCE_IN for s in spec.screen_sizes_in):
        found.append(f"the {name} has a {' or '.join(f'{s:g}-inch' for s in sorted(set(spec.screen_sizes_in)))} screen")  # each size with its unit: never read as a price (DEC-104)
        fields.append("screen_in")
    touch = offer.get("touch")
    if touch is True and spec.touch == "never":
        found.append(f"the {name} has no touch option")
        fields.append("touch")
    elif touch is False and spec.touch == "always":
        found.append(f"the {name} always has a touch screen")
        fields.append("touch")
    gpu = offer.get("gpu_gb")
    if gpu and gpu > 0 and spec.graphics == "none":
        found.append(f"the {name} has no graphics card option")
        fields.append("gpu_gb")
    ram_type = offer.get("ram_type")
    if ram_type and spec.ram_types and ram_type not in spec.ram_types:
        found.append(f"the {name} takes {' or '.join(t.upper() for t in spec.ram_types)} RAM")
        fields.append("ram_type")
    ram = offer.get("ram_gb")
    if ram and spec.max_ram_gb and ram > spec.max_ram_gb:
        found.append(f"the {name} takes at most {spec.max_ram_gb} GB RAM")
        fields.append("ram_gb")
    return {"status": "mismatch" if found else "ok", "mismatches": found, "fields": fields, "model": name,
            "source": spec.sources[0] if spec.sources else ""}


def words(result: dict | None) -> str:
    """The check in the sheet's words."""
    if not result:
        return ""
    if result["status"] == "ok":
        return f"OK ({result['source']})" if result.get("source") else "OK"
    if result["status"] == "mismatch":
        return "doesn't match: " + "; ".join(result["mismatches"]) + (f" ({result['source']})" if result.get("source") else "")
    if result["status"] == "not_checked":  # DEC-113: a list's model beyond specs.max_models_per_lot
        return "not checked (more models in the list than are searched)"
    return "couldn't check"
