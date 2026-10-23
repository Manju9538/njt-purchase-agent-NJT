"""NJT's interim Mac and Chromebook rule (DEC-033), kept apart because NJT will replace it with
logic from their ERP. Each kind has its own switch under pricing.extras:

  Mac         base CP (K × SP − C) × Mac_Factor, on the laptop tables, K and C
  Chromebook  base CP × Chromebook_Factor, likewise

NJT's message (13 Oct) puts the factor on the calculated CP; the 13 Oct template puts it on SP. We
follow the message (Vishal, 13 Oct), at the base CP before the series, screen, touch and GPU
additions. The factors are the template's own named ranges, read at load time. Apple-silicon Macs
have no processor row and go to Ask NJT. With a switch off, that kind goes to Ask NJT. Removing this
module means replacing the adjust() call in pricing.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from purchase_agent.config import PricingExtrasConfig


@dataclass(frozen=True)
class Extras:
    kind: str | None = None  # the device kind these rules priced: mac or chromebook
    cp_factor: float = 1.0
    flags: tuple[str, ...] = ()
    reason: str | None = None  # set → Ask NJT


def adjust(kind: str | None, cpu_vendor: str | None, variables: dict[str, float], cfg: PricingExtrasConfig) -> Extras:
    if kind == "mac":
        if not cfg.mac:
            return Extras(reason="Mac pricing is switched off (pricing.extras.mac)")
        if cpu_vendor == "apple":
            return Extras(reason="Apple-silicon Mac: the template has no processor row (questions.md P19)")
        return Extras("mac", variables["Mac_Factor"], ("mac_cp_factor", "interim_rule"))
    if kind == "chromebook":
        if not cfg.chromebook:
            return Extras(reason="Chromebook pricing is switched off (pricing.extras.chromebook)")
        return Extras("chromebook", variables["Chromebook_Factor"], ("chromebook_cp_factor", "interim_rule"))
    return Extras()
