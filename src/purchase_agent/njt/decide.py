"""Outcome rules and tab routing (spec §9, §14): what processing found in, the outcome and tab out.

Every record appears in the Offers Log; `tab` says where else it appears. Rule 8 (unclear_after_ask) and
the Lost tab come from the conversation layer (njt/conversation.py), which sets a record's outcome, tab and
offer_status as the negotiation moves.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import NamedTuple

from purchase_agent.njt import plain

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
PENDING_REPLIES = Tab("Approve Replies", ("reply_id", "created", "trader_phone", "action", "mode", "draft_text",
                                          "status", "detail", "offers"), ("approve", "edited_text"))
CONTROL = Tab("Control", ("control", "last_job_run", "pipeline_version", "sources_warning"), ("sending_enabled",))
# DEC-046's 80/20: messages that went out on their own vs work for a person, over the last 7 days
AUTONOMY = Tab("Autonomy", ("window", "agent_share", "by_the_agent", "for_a_person", "counters_approved",
                            "counters_approved_unchanged", "updated", "llm_replies_approved",
                            "llm_replies_approved_unchanged"))  # new columns go last (sheets extend)
# DEC-046: what traders asked that only a person can answer (and what the agent did about each question)
NEEDS_REPLY = Tab("Trader Questions", ("ask_id", "date", "trader", "trader_phone", "asked", "summary", "status",
                                       "agent_did"), ("handled", "notes"))
# DEC-090: every lot's rows as read and priced, for a buyer to quote from; never sent to the trader (DEC-026)
LOTS_QUOTE = Tab("Lots Quote", ("row_id", "date", "trader", "trader_phone", "file_link", "where", "as_listed", "config",
                                "condition", "qty", "their_price", "gst_terms", "target_grade_a", "target_as_is",
                                "total_grade_a", "total_as_is", "assumed", "status"), ("decision", "buyer_quote", "notes"))
RENAMED = {"Pending Replies": PENDING_REPLIES.name, "Needs Reply": NEEDS_REPLY.name}  # 26 Oct: names buyers can tell apart
# 26 Oct: the note on each tab's first row, above its header (outputs.header_row), saying what the tab is for
NOTES = {
    OFFERS_LOG: "Every offer the agent has read, one row per offer, updated as the conversation moves. Status says who "
                "has the offer now and what it is waiting for. Config: what NJT's quotation template priced (type, "
                "processor, RAM, storage, screen, touch, working, graphics card), then the Grade A answers as the "
                "trader wrote them. Read only.",
    WINNING: "Offers at or within 5% of NJT's target, waiting for NJT to confirm. Set status to bought or dropped, and "
             "fill in the buyer and notes.",
    LOST: "Offers that ended without a deal: the trader declined, didn't reply, or wanted more than we offered. Read only.",
    ESCALATIONS: "Offers and messages a person must handle, with the reason and a suggested next step. Assign a buyer; "
                 "tick resolved when it's done.",
    LOTS_QUOTE.name: "Every stock list a trader sent (a file, or a message listing more than 15 items), one row per "
                     "item as the agent read and priced it, then a total row per list. Targets are NJT's cash targets "
                     "per piece at Grade A and As Is; totals are target x quantity. The trader gets no price from the "
                     "agent: fill in your decision and quote, then reply to the trader yourself.",
    "Approve Replies": "Messages the agent wrote that need a buyer's OK before they go: tick approve (edit the text first "
                       "if you like). A suggestion is for you to send yourself from the WhatsApp Business app.",
    "Trader Questions": "Questions from traders that only a person can answer. The agent has told the trader you'll get "
                        "back; reply from the WhatsApp Business app, then tick handled.",
    "Traders": "NJT's traders. The agent messages only traders ticked opted_in, pilot and agent_enabled. auto_counter: "
               "counters may go without approval; lot_seller: every counter waits for approval; language: english or "
               "hinglish (blank follows the trader).",
    "Pushes": "Requirement messages sent to traders, the one follow-up, and their delivery and replies. Read only.",
    "Autonomy": "How much the agent handled on its own versus work for a person, today and over 7 days (aim: 80/20). "
                "Read only.",
    "PO Tracking": "Each To Purchase row: PO due 5 days after Date Added, goods due 10 days after; on time, late or "
                   "overdue. Read only.",
    "Control": "The agent's switch. Untick sending_enabled to stop every message at once; last_job_run shows the agent "
               "is running (updated at least every 5 minutes).",
}
TRADERS = ("name", "phone", "opted_in", "opted_in_at", "pilot", "agent_enabled", "lot_seller", "notes",
           "auto_counter", "language")  # people keep it; auto_counter: this trader's counters may go on their own
# (DEC-046); language: english or hinglish fixes the replies' language for this trader, blank follows them (DEC-056)
TRADER_TICKS = ("opted_in", "pilot", "agent_enabled", "lot_seller", "auto_counter")
PUSHES = Tab("Pushes", ("push_id", "date", "trader", "trader_phone", "requirements", "template", "category", "status",
                        "detail", "follow_up", "replied", "delivery", "cost_inr"))  # new columns go last (sheets extend)

_NEXT_STEP = {
    "attachment_linked": "Open the attachment; price it by hand",
    "needs_human": "Check the message and what was read from it",
    "llm_low_confidence": "Check what was read from the message",
    "price_out_of_range": "Check the price: it is outside the plausible range",
    "impossible_config": "CPU and RAM don't go together: confirm with the trader",
    "ask_njt": "Not in the pricing sheet: price it by hand",
    "grade_b": "Grade B is not priced: a buyer decides",
    "large_lot": "Large lot: a buyer handles it (priced for reference)",
    "unclear_after_ask": "The trader didn't answer the agent's question: follow up yourself",
    "needs_negotiation": "Negotiate with the trader yourself: their prices, our target and the most we can pay are "
                         "in the reason",
    "link_ambiguous": "An answer or revision fits more than one open offer: say which",
    "document_lot_price": "One price for the whole list: compare it with the rows' targets by hand",
    "pdf_no_items": "No offer rows were read from the PDF: open it",
    "spreadsheet_no_items": "No offer rows were read from the spreadsheet: open it",
    "document_too_large": "Too long to read automatically: open the file",
    "document_unreadable": "The file couldn't be opened (damaged, password-protected or another format): open it",
}


def _lifecycle(r: dict) -> str:
    """The offer status of spec §6.4, in words: as far as an offline run gets (the live run writes its stage)."""
    if r.get("offer_status"):
        return plain.status(r["offer_status"])
    if r["tab"] == WINNING:
        return plain.status("winning_pending_confirmation")
    if r["tab"] == ESCALATIONS:
        return plain.status("escalated")
    return plain.status("priced" if r["outcome"] == "above_band" else "new")


def _config(r: dict) -> str:
    """The template's inputs, then the Grade A answers (DEC-072: no columns of their own): what each means (DEC-073),
    or the trader's words, quoted, when no meaning was read."""
    checks = []
    for (key, (name, words)), raw in zip(plain.CHECKS.items(), ("paint", "display", "battery")):
        if meaning := words.get(r.get(key) or ""):
            checks.append(f"{name}: {meaning}")
        elif r.get(raw):
            checks.append(f'{name}: "{r[raw]}"')
    return " | ".join(filter(None, [r.get("sheet_labels") or "", *checks]))


def _row(r: dict) -> dict:
    """One record's values under every tab's column names."""
    when = r["sent_at"]
    flags = r["flags"].split(", ") if r["flags"] else []
    # The most specific reason: impossible_config or a validation flag over the plain outcome
    label = next((x for x in (r["status"], *flags) if x in _NEXT_STEP and x != "needs_human"), r["outcome"])
    return {
        "offer_id": r.get("thread_id") or r["record_id"], "received_at": when, "date": when[:10], "trader": r.get("sender") or r["chat"],
        "trader_phone": r.get("sender_phone"), "source": r.get("attachment_kind") or "text", "item": r["item"],
        "summary": r["item"] or r.get("attachment_kind") or "", "config": _config(r),
        "condition": plain.condition(r["condition"]), "gst_terms": plain.gst(r["gst_terms"]), "qty": r["qty"],
        "their_price": r["their_price_inr"], "target_price": r["target_inr"], "our_target": r["target_inr"],
        "their_last_price": r["their_price_inr"], "our_last_counter": r.get("last_counter_inr"),
        "target": r["target_inr"], "reason_lost": plain.lost(r.get("lost_reason")),
        "target_grade_a": r.get("target_grade_a_inr"), "target_as_is": r.get("target_as_is_inr"),
        "our_counter": r.get("last_counter_inr"),
        "ratio": round(r["ratio"], 3) if r["ratio"] is not None else None,
        "requirement_ref": r.get("requirement_ref") or "",
        "outcome": plain.outcome(r["outcome"]), "status": r.get("stage") or _lifecycle(r),
        "missing": plain.fields(r["missing"]), "flags": plain.flags(r["flags"]), "media_link": r["media_ref"],
        "message_ref": (f"{r['chat']} line {r['line_no']}" if r["line_no"] else r["message_id"])
                       + (f", page {r['page']}" if r.get("page") else "") + (f", sheet {r['sheet']}" if r.get("sheet") else "")
                       + (f", row {r['row']}" if r.get("row") else ""),
        "reason": f"{plain.outcome(label)}: {plain.clean(r['reason'])}" if r["reason"] else plain.outcome(label),
        "suggested_next_step": _NEXT_STEP.get(label, ""),
    }


def route(records: list[dict]) -> dict[str, list[dict]]:
    """Rows per tab. Every record goes to the Offers Log, and to its own tab when it has one."""
    tabs: dict[str, list[dict]] = {t.name: [] for t in TABS}
    for r in records:
        row = _row(r)
        if r["outcome"] == "not_an_offer" and not r.get("attachment_kind"):
            continue  # a greeting, thanks or a deleted message: in the database, not the sheet (DEC-065)
        if r["outcome"] == "details_added" or r.get("sheet_hidden"):
            continue  # an answer updates its offer's own row; a price waiting on "which offer?" shows once settled (DEC-077)
        tabs[OFFERS_LOG].append(row)
        if r["tab"] != OFFERS_LOG:
            tabs[r["tab"]].append({**row, "status": "pending NJT confirmation"} if r["tab"] == WINNING else row)
    return tabs


TEXT_LIST = "text_stock_list"  # pipeline.TEXT_LIST: an item of a stock list pasted as text (DEC-061)
# What a lot row's price rests on besides what the list says: shown to the buyer in words
ASSUMED = ("working_assumed", "touch_assumed", "gpu_assumed", "screen_not_stated", "device_type_assumed",
           "device_from_model", "brand_from_model", "ram_type_from_gen_rule", "storage_type_assumed",
           "storage_250_as_256_ssd", "gst_terms_assumed_cash")


def _flags(r: dict) -> list[str]:
    return [f.strip() for f in (r.get("flags") or "").split(",") if f.strip()]


def lot_item(r: dict) -> bool:
    """A row of a lot (DEC-061): read from a stock list file, or one of a text message's many items."""
    flags = _flags(r)
    return (r.get("item_index") is not None and "caption_with_list" not in flags
            and (r.get("attachment_kind") in DOCUMENTS or TEXT_LIST in flags))


def _grade(r: dict, grade: str) -> float | None:
    """A row's cash target at one grade: both are kept for a lot's rows; else the one its stated grade picked."""
    v = r.get(f"target_{grade}_inr")
    return v if v is not None else (r.get("target_inr") if r.get("target_basis") == grade else None)


def _where(r: dict) -> str:
    parts = [f"page {r['page']}" if r.get("page") else "", f"sheet {r['sheet']}" if r.get("sheet") else "",
             f"row {r['row']}" if r.get("row") else ""]
    return ", ".join(filter(None, parts)) or f"item {r['item_index']}"


def _lot_status(r: dict) -> str:
    if _grade(r, "grade_a") is not None or _grade(r, "as_is") is not None:
        return "priced"
    if r["status"] in ("ask_njt", "impossible_config"):
        return f"Ask NJT: {plain.clean(r['reason'])}" if r.get("reason") else "Ask NJT"
    if r.get("missing"):
        return f"missing: {plain.fields(r['missing'])}"
    return plain.outcome(r.get("outcome") or r["status"])


def _read_order(r: dict) -> int:
    """The order the rows were read in: a record id ends in the item's number ("-d12", "-3")."""
    found = re.search(r"(\d+)$", r["record_id"])
    return int(found.group(1)) if found else 0


def _money(v: float | None) -> float | None:
    return round(v, 2) if v is not None else None


def lots_quote(records: list[dict]) -> list[dict]:
    """The Lots Quote tab (DEC-090) for every lot among `records`, which hold all the records of each lot's message:
    one row per item as the agent read and priced it, then the lot's total row. For a buyer only: the trader never
    gets a price from the agent (DEC-026)."""
    by_lot: dict[str, list[dict]] = {}
    for r in records:
        by_lot.setdefault(r["message_id"], []).append(r)
    rows = []
    for message_id, recs in by_lot.items():
        items = sorted((r for r in recs if lot_item(r)), key=_read_order)
        if not items:
            continue
        first = items[0]
        link = next((r["media_ref"] for r in recs if (r.get("media_ref") or "").startswith("http")), "")
        lot = {"date": first["sent_at"][:10], "trader": first.get("sender") or first["chat"],
               "trader_phone": first.get("sender_phone"),
               "file_link": link or ("no link yet" if first.get("attachment_kind") in DOCUMENTS else "")}
        totals, pieces, priced, no_qty = {"grade_a": 0.0, "as_is": 0.0}, 0, 0, 0
        for r in items:
            per = {g: _grade(r, g) for g in totals}
            qty = r.get("qty")
            each = {g: per[g] * qty if per[g] is not None and qty else None for g in totals}
            for g in totals:
                totals[g] += each[g] or 0
            pieces += qty or 0
            if any(v is not None for v in per.values()):
                priced += 1
                no_qty += not qty
            condition = r.get("condition")
            rows.append({
                "row_id": r["record_id"], **lot, "where": _where(r),
                "as_listed": (r.get("extracted") or {}).get("raw_span") or r["item"], "config": _config(r) or r["item"],
                "condition": plain.condition(condition) if condition not in (None, "unknown") else "not stated",
                "qty": qty, "their_price": r.get("their_price_inr"),
                "gst_terms": plain.gst(r["gst_terms"]) if r.get("gst_terms") not in (None, "unknown") else "",
                "target_grade_a": _money(per["grade_a"]), "target_as_is": _money(per["as_is"]),
                "total_grade_a": _money(each["grade_a"]), "total_as_is": _money(each["as_is"]),
                "assumed": plain.flags(", ".join(f for f in _flags(r) if f in ASSUMED)), "status": _lot_status(r)})
        whole = next((m.group(1).strip() for r in recs if r.get("item_index") is None
                      for m in [re.search(r"a price for the whole list: ([^;]+)", r.get("reason") or "")] if m), "")
        status = f"{priced} of {len(items)} rows priced"
        if no_qty:
            status += f"; {no_qty} priced without a quantity, left out of the totals"
        rows.append({"row_id": f"{message_id}-total", **lot, "where": "TOTAL", "as_listed": "",
                     "config": f"{len(items)} rows", "condition": "", "qty": pieces or None, "their_price": whole,
                     "gst_terms": "", "target_grade_a": None, "target_as_is": None,
                     "total_grade_a": _money(totals["grade_a"]) if priced else None,
                     "total_as_is": _money(totals["as_is"]) if priced else None, "assumed": "", "status": status})
    return rows
