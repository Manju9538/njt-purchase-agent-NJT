"""NJT's quotation-skill rules that the ROCE template lists as variables but no formula applies
(questions.md P19, pending NJT). Each rule has its own switch under pricing.extras:

  Mac         base SP × Mac_Factor, then the template's formula on the laptop tables, K and C
  Chromebook  base SP × Chromebook_Factor, likewise
  GPU         quote + (GPU GB ÷ 2, rounded down) × GPU_Adj_per_2GB, added before the floor and the
              rounding, where the skill adds it (the template's label calls it an SP uplift: P19)

The factors and the GPU amount are the template's own named ranges, read at load time. The engine
calls adjust() once per offer. With a switch off, Mac and Chromebook offers go to Ask NJT and a GPU
is ignored, as the template does. Removing this module means replacing that call in pricing.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from purchase_agent.config import PricingExtrasConfig


@dataclass(frozen=True)
class Extras:
    kind: str | None = None  # the device kind these rules priced: mac or chromebook
    sp_factor: float = 1.0
    quote_add: float = 0.0
    flags: tuple[str, ...] = ()
    reason: str | None = None  # set → Ask NJT


def adjust(
    kind: str | None, cpu_vendor: str | None, gpu_gb: int | None,
    variables: dict[str, float], cfg: PricingExtrasConfig,
) -> Extras:
    flags: list[str] = []
    sp_factor = 1.0
    if kind == "mac":
        if not cfg.mac:
            return Extras(reason="Mac pricing is switched off (pricing.extras.mac)")
        if cpu_vendor == "apple":
            return Extras(reason="Apple-silicon Mac: the template has no processor row (questions.md P19)")
        sp_factor = variables["Mac_Factor"]
        flags.append("mac_sp_factor")
    elif kind == "chromebook":
        if not cfg.chromebook:
            return Extras(reason="Chromebook pricing is switched off (pricing.extras.chromebook)")
        sp_factor = variables["Chromebook_Factor"]
        flags.append("chromebook_sp_factor")

    quote_add = 0.0
    if gpu_gb and (units := int(gpu_gb) // 2):
        if cfg.gpu:
            quote_add = units * variables["GPU_Adj_per_2GB"]
            flags.append("gpu_uplift")
        else:
            flags.append("gpu_ignored")
    if any(f != "gpu_ignored" for f in flags):
        flags.append("skill_rule_unconfirmed")
    return Extras(kind, sp_factor, quote_add, tuple(flags))
