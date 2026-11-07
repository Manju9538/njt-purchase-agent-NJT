"""What a trader says about their own business, applied to the Traders tab (DEC-098).

NJT's supplier list is old: a trader who says they don't deal in desktops has that group unticked, and one who
has left the business has agent_enabled unticked, so requirement messages and replies stop. Every change carries
a dated note on the trader's row. The LLM reads the message (njt/extract.read_profile); this code decides what
changes, from the row as it is."""

from __future__ import annotations

from datetime import datetime

from purchase_agent.njt.decide import ITEM_GROUPS
from purchase_agent.njt.guardrails import _yes

WORDS = {"laptop": "laptops", "desktop": "desktops", "mac": "Macs", "chromebook": "Chromebooks", "aio": "all-in-ones"}
INTENTS = {"decline", "other", "question"}  # the messages read for it: no offer in them


def _words(groups) -> str:
    names = [WORDS[g] for g in ITEM_GROUPS if g in set(groups)]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def changes_for(row: dict | None, changes, when: datetime) -> tuple[dict, str]:
    """(the Traders cells to set, the dated note) for what the trader said; ({}, "") when nothing changes. A trader
    with no group ticked gets every group (pushes.untagged_get_all), so their groups start as all of them. A change
    that would leave no group ticked is noted for a person, not applied: no group ticked would mean every group."""
    ticked = {g for g in ITEM_GROUPS if _yes((row or {}).get(g))}
    groups, fields, said = set(ticked or ITEM_GROUPS), {}, []
    for c in changes:
        named = {g for g in c.groups if g in ITEM_GROUPS}
        if c.kind == "out_of_business":
            fields["agent_enabled"] = False
            said.append("said they have left this business, so the agent is turned off for them")
        elif c.kind == "not_dealing" and named:
            groups -= named
            said.append(f"said they don't deal in {_words(named)}")
        elif c.kind == "only_deals_in" and named:
            groups = set(named)
            said.append(f"said they deal only in {_words(named)}")
        elif c.kind == "also_deals_in" and named:
            if ticked:  # with none ticked they already get every group
                groups |= named
            said.append(f"said they also deal in {_words(named)}")
    if not said:
        return {}, ""
    if not groups:
        said.append("that leaves no item group, so the ticks are left for you to check")
    elif groups != set(ticked or ITEM_GROUPS):
        fields |= {g: g in groups for g in ITEM_GROUPS}
    return fields, f"{when:%d %b}: {'; '.join(said)} (the agent, from their message)"
