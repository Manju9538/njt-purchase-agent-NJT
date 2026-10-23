"""Outcome rules and tab routing (spec §9, §14): what processing found in, the outcome and tab out.

Every record appears in the Offers Log; `tab` says where else it appears. Rule 8 (unclear_after_ask) and
the Lost tab come from the conversation layer (njt/conversation.py), which sets a record's outcome, tab and
offer_status as the negotiation moves.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

OFFERS_LOG, WINNING, LOST, ESCALATIONS = "Offers Log", "Winning", "Lost", "Escalations"
DOCUMENTS = {"pdf", "spreadsheet"}  # stock lists: one the agent didn't read (switched off, file missing) goes to a buyer
VALIDATION = {"llm_low_confidence", "price_out_of_range"}  # rule 3: flags that send an item to a human
# A stock list that couldn't be read into items (spec §13): a buyer opens the file
DOCUMENT_PROBLEMS = {"pdf_no_items", "spreadsheet_no_items", "document_too_large", "document_unreadable"}


@dataclass(frozen=True)
class Rules:
    tolerance_pct: float
    large_lot_qty: int
    large_lot_value_inr: float

    @classmethod
    def from_settings(cls, s) -> Rules:
        return cls(s.pricing.tolerance_pct, s.decide["large_lot_qty"], s.decide["large_lot_value_inr"])


class Decision(NamedTuple):
    outcome: str
    tab: str  # the tab besides the Offers Log; OFFERS_LOG when it appears there only


def decide(status: str, *, rules: Rules, flags=(), missing=(), ratio: float | None = None,
           qty: int | None = None, unit_price_inr: float | None = None, attachment_kind: str | None = None,
           usable_text: bool = False, demand_match: str | None = None) -> Decision:
    """Spec §9, first match wins. `status` is what processing found: attachment_linked, document_read,
    document_lot_price, document_not_offer, one of DOCUMENT_PROBLEMS, not_an_offer, deleted, needs_human, grade_b, or pricing's priced / incomplete / ask_njt /
    impossible_config.
    `demand_match` is njt/demand.py's result. An unknown status escalates: a record is never dropped."""
    if status == "attachment_linked":  # rule 1. If the caption held an offer, its records carry the outcome
        escalate = not usable_text or attachment_kind in DOCUMENTS
        return Decision("attachment_linked", ESCALATIONS if escalate else OFFERS_LOG)
    if status == "document_read":  # rule 1 for a stock list read into items: its rows carry the outcomes (§13)
        return Decision("attachment_linked", OFFERS_LOG)
    if status == "document_not_offer":  # paperwork (an invoice, e-way bill, ledger…), no offers: recorded only (DEC-048)
        return Decision("not_an_offer", OFFERS_LOG)
    if status == "document_lot_price":  # read, with one price for the whole list: a buyer compares it (DEC-026)
        return Decision("attachment_linked", ESCALATIONS)
    if status in DOCUMENT_PROBLEMS:  # §13: no items, too long or unreadable
        return Decision("needs_human", ESCALATIONS)
    if status in ("not_an_offer", "deleted"):  # rule 2: a deleted message has nothing to act on
        return Decision("not_an_offer", OFFERS_LOG)
    if status in ("needs_human", "grade_b") or VALIDATION & set(flags):  # rule 3; Grade B (DEC-023)
        return Decision("needs_human", ESCALATIONS)
    if status == "ask_njt":  # rule 4
        return Decision("ask_njt", ESCALATIONS)
    if status == "impossible_config":  # rule 5, flagged impossible_config
        return Decision("needs_human", ESCALATIONS)
    if demand_match == "none":  # rule 6: every requirement row rules it out; no reply (D4)
        return Decision("not_in_demand", OFFERS_LOG)
    if status == "incomplete" or missing:  # rule 7: the agent asks (B2)
        return Decision("incomplete", OFFERS_LOG)
    if status == "reference_priced":  # a list row priced only by assuming what it left out: shown, never compared
        return Decision("reference_target", OFFERS_LOG)
    if status != "priced" or ratio is None:  # nothing to compare a price with
        return Decision("needs_human", ESCALATIONS)
    if qty and (qty > rules.large_lot_qty or (unit_price_inr or 0) * qty > rules.large_lot_value_inr):
        return Decision("large_lot", ESCALATIONS)  # rule 9: still priced, for the buyer
    if ratio <= 1:
        return Decision("at_or_below_target", WINNING)  # rule 10
    if ratio <= 1 + rules.tolerance_pct / 100:
        return Decision("near_target", WINNING)  # rule 11
    return Decision("above_band", OFFERS_LOG)  # rule 12: the agent counters at target (B2)


# --- Tabs (spec §14) --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tab:
    name: str
    columns: tuple[str, ...]  # written by the agent on every run; the first is the hidden row key
    buyer_columns: tuple[str, ...] = ()  # written once, when the row is added; buyers edit them after


TABS = (
    Tab(OFFERS_LOG, ("offer_id", "received_at", "trader", "trader_phone", "source", "item", "config", "condition",
                     "gst_terms", "qty", "their_price", "target_price", "ratio", "requirement_ref", "outcome",
                     "status", "missing", "flags", "media_link", "message_ref", "target_grade_a", "target_as_is",
                     "our_counter")),
    Tab(WINNING, ("offer_id", "date", "trader", "trader_phone", "config", "condition", "qty", "their_price",
                  "our_target", "ratio", "requirement_ref"), ("status", "buyer", "notes")),
    Tab(LOST, ("offer_id", "date", "trader", "trader_phone", "config", "qty", "their_last_price",
               "our_last_counter", "target", "reason_lost", "requirement_ref")),
    Tab(ESCALATIONS, ("offer_id", "date", "trader", "reason", "summary", "media_link", "suggested_next_step"),
        ("assigned_buyer", "resolved")),
)

# Tabs the conversation layer keeps (spec §14), besides the records' tabs above
PENDING_REPLIES = Tab("Pending Replies", ("reply_id", "created", "trader_phone", "action", "mode", "draft_text",
                                          "status", "detail", "offers"), ("approve", "edited_text"))
CONTROL = Tab("Control", ("control", "last_job_run", "pipeline_version", "sources_warning"), ("sending_enabled",))
# DEC-046's 80/20: messages that went out on their own vs work for a person, over the last 7 days
AUTONOMY = Tab("Autonomy", ("window", "agent_share", "by_the_agent", "for_a_person", "counters_approved",
                            "counters_approved_unchanged", "updated", "llm_replies_approved",
                            "llm_replies_approved_unchanged"))  # new columns go last (sheets extend)
# DEC-046: what traders asked that only a person can answer (and what the agent did about each question)
NEEDS_REPLY = Tab("Needs Reply", ("ask_id", "date", "trader", "trader_phone", "asked", "summary", "status",
                                  "agent_did"), ("handled", "notes"))
TRADERS = ("name", "phone", "opted_in", "opted_in_at", "pilot", "agent_enabled", "lot_seller", "notes",
           "auto_counter")  # people keep it; auto_counter: this trader's counters may go on their own (DEC-046)
PUSHES = Tab("Pushes", ("push_id", "date", "trader", "trader_phone", "requirements", "template", "category", "status",
                        "detail", "follow_up", "replied", "delivery", "cost_inr"))  # new columns go last (sheets extend)

_NEXT_STEP = {
    "attachment_linked": "Open the attachment; price it by hand",
    "needs_human": "Check the message and what was read from it",
    "llm_low_confidence": "Check what was read from the message",
    "price_out_of_range": "Check the price: it is outside the plausible range",
    "impossible_config": "CPU and RAM don't go together: confirm with the trader",
    "ask_njt": "Not in the pricing sheet: price it by hand",
    "grade_b": "Grade B is not priced: a buyer decides (DEC-023)",
    "large_lot": "Large lot: a buyer handles it (priced for reference)",
    "unclear_after_ask": "The trader didn't answer the agent's question: follow up yourself",
    "link_ambiguous": "An answer or revision fits more than one open offer: say which",
    "document_lot_price": "One price for the whole list: compare it with the rows' targets by hand (DEC-026)",
    "pdf_no_items": "No offer rows were read from the PDF: open it",
    "spreadsheet_no_items": "No offer rows were read from the spreadsheet: open it",
    "document_too_large": "Too long to read automatically: open the file",
    "document_unreadable": "The file couldn't be opened (damaged, password-protected or another format): open it",
}


def _lifecycle(r: dict) -> str:
    """The offer status of spec §6.4: the conversation layer's when it has one, else as far as an offline run gets."""
    if r.get("offer_status"):
        return r["offer_status"]
    if r["tab"] == WINNING:
        return "winning_pending_confirmation"
    if r["tab"] == ESCALATIONS:
        return "escalated"
    return "priced" if r["outcome"] == "above_band" else "new"


def _row(r: dict) -> dict:
    """One record's values under every tab's column names."""
    when = r["sent_at"]
    flags = r["flags"].split(", ") if r["flags"] else []
    # The most specific reason: impossible_config or a validation flag over the plain outcome
    label = next((x for x in (r["status"], *flags) if x in _NEXT_STEP and x != "needs_human"), r["outcome"])
    return {
        "offer_id": r.get("thread_id") or r["record_id"], "received_at": when, "date": when[:10], "trader": r.get("sender") or r["chat"],
        "trader_phone": r.get("sender_phone"), "source": r.get("attachment_kind") or "text", "item": r["item"],
        "summary": r["item"] or r.get("attachment_kind") or "", "config": r["sheet_labels"],
        "condition": r["condition"], "gst_terms": r["gst_terms"], "qty": r["qty"],
        "their_price": r["their_price_inr"], "target_price": r["target_inr"], "our_target": r["target_inr"],
        "their_last_price": r["their_price_inr"], "our_last_counter": r.get("last_counter_inr"),
        "target": r["target_inr"], "reason_lost": r.get("lost_reason") or "",
        "target_grade_a": r.get("target_grade_a_inr"), "target_as_is": r.get("target_as_is_inr"),
        "our_counter": r.get("last_counter_inr"),
        "ratio": round(r["ratio"], 3) if r["ratio"] is not None else None,
        "requirement_ref": r.get("requirement_ref") or "",
        "outcome": r["outcome"], "status": _lifecycle(r),
        "missing": r["missing"], "flags": r["flags"], "media_link": r["media_ref"],
        "message_ref": (f"{r['chat']} line {r['line_no']}" if r["line_no"] else r["message_id"])
                       + (f", page {r['page']}" if r.get("page") else "") + (f", sheet {r['sheet']}" if r.get("sheet") else "")
                       + (f", row {r['row']}" if r.get("row") else ""),
        "reason": f"{label}: {r['reason']}" if r["reason"] else label,
        "suggested_next_step": _NEXT_STEP.get(label, ""),
    }


def route(records: list[dict]) -> dict[str, list[dict]]:
    """Rows per tab. Every record goes to the Offers Log, and to its own tab when it has one."""
    tabs: dict[str, list[dict]] = {t.name: [] for t in TABS}
    for r in records:
        row = _row(r)
        tabs[OFFERS_LOG].append(row)
        if r["tab"] != OFFERS_LOG:
            tabs[r["tab"]].append({**row, "status": "pending NJT confirmation"} if r["tab"] == WINNING else row)
    return tabs
