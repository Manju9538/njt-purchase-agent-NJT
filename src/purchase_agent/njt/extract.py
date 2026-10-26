"""Classify one trader message and extract its offer items (LLM). Spec §6.2–6.3. And read a stock list sent as a
file, one part at a time (spec §13): its rows become items with the same fields, plus page and row.

The LLM only reads. Prices are copied as written (price_text) and turned into numbers by code
(njt/normalise.py); targets and outcomes never come from here. Senders are labelled TRADER / NJT
rather than by name or number, but message text goes to the model as written (it may contain names).
"""

from __future__ import annotations

import re
from dataclasses import fields
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from purchase_agent.core.documents import Chunk
from purchase_agent.core.llm import LLM, LLMResult, Usage
from purchase_agent.core.message import Message
from purchase_agent.njt.vocabulary import CpuTier

PROMPT_VERSION = "extract_v13"  # v6: whole computers only, MRP, MOQ, "ok", LPDDR, no RAM/SSD, two drives; v7: options and codes, clean models, barebone, M.2, buy requests; v8: a buy request asks other (DEC-051); v9: offers sent in pieces (DEC-052); v10: a reply about working read against NJT's question (DEC-065); v11: turning down NJT's price is a push on price, not a decline (DEC-071); v12: a reference copies the item in full, the one NJT's latest message is about; the Grade A answers' meaning (DEC-073); v13: v12 without its copy-in-full rule (DEC-073)
INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
DOCUMENT_PROMPT_VERSION = "document_v5"  # v2: desktop form factors (DEC-047); v3: what the file is (DEC-048); v4, v5: as extract_v6, v7 (DEC-051)
DOCUMENT_INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{DOCUMENT_PROMPT_VERSION}.md").read_text(encoding="utf-8")

Intent = Literal["new_offer", "price_revision", "acceptance", "decline", "details_answer", "question", "other"]
# What a message asks NJT, whatever its intent (DEC-046): the agent answers some itself, a person the rest
AskKind = Literal["requirements", "quantity_needed", "our_price", "best_price", "payment_pickup_po",
                  "photos_inspection", "other"]
ITEM_INTENTS = {"new_offer", "price_revision", "details_answer"}


class ExtractedItem(BaseModel):
    # No defaults: structured outputs require every field; null means "not written".
    item_index: int
    raw_span: str
    references_previous: bool
    device_type: Literal["laptop", "desktop", "aio", "unknown"]
    brand: str | None
    model_raw: str | None
    cpu_vendor: Literal["intel", "amd", "apple", "other"] | None
    cpu_tier: CpuTier | None
    cpu_gen: int | None
    ram_gb: float | None
    ram_type: Literal["ddr3", "ddr4", "ddr5"] | None
    storage_gb: float | None
    storage_type: Literal["ssd", "nvme", "hdd"] | None
    storage2_gb: float | None  # a second drive, only when two are written ("1TB HDD + 256GB SSD"; DEC-051)
    storage2_type: Literal["ssd", "nvme", "hdd"] | None
    screen_in: float | None
    touch: bool | None
    gpu: str | None
    working: Literal["working", "not_working", "unknown"]
    condition_raw: str | None
    condition_norm: Literal["grade_a", "grade_b", "as_is", "unknown"]  # no "import" (DEC-036)
    battery_raw: str | None
    display_raw: str | None
    paint_raw: str | None
    # DEC-073: what those answers mean, against NJT's Proposal Form (Paint: Done / Need to Paint; Display: Grade A /
    # K/B Imprint / White Patches; Battery: > 70% & 2 hrs backup / Not Good); null when nothing is written
    paint_check: Literal["fine", "needs_paint"] | None
    screen_check: Literal["clean", "keyboard_imprint", "white_patches", "other_marks"] | None
    battery_check: Literal["good", "not_good"] | None
    qty: int | None
    price_text: str | None
    price_kind: Literal["per_unit", "lot", "unknown"]
    gst_terms: Literal["plus_gst", "incl_gst", "cash", "unknown"]
    location: str | None
    llm_confidence: Literal["low", "medium", "high"]


class Ask(BaseModel):
    kind: AskKind
    summary: str  # what is asked, in a few English words: the Trader Questions tab shows it


class MessageExtraction(BaseModel):
    intent: Intent
    items: list[ExtractedItem]
    asks: list[Ask]  # every question for NJT in the message; empty when none


class DocumentItem(ExtractedItem):
    page: int | None  # within the part of the PDF the model was given; the caller adds the part's first page
    row: int | None  # the sheet's row number, or a PDF row's serial number


# What a file is (DEC-048): paperwork with no offers goes to the Offers Log, not to a buyer
DocumentKind = Literal["stock_list", "invoice", "delivery_document", "account_statement", "certificate",
                       "purchase_order", "other"]
PAPERWORK = {"invoice", "delivery_document", "account_statement", "certificate", "purchase_order"}


class DocumentExtraction(BaseModel):
    document_kind: DocumentKind
    items: list[DocumentItem]
    list_price_text: str | None  # one price for the whole list: no row's price, shown to the buyer
    no_items_reason: str | None  # what the file seems to be when no row offers a device


_ROLE = {"trader": "TRADER", "staff": "NJT", "agent": "NJT"}


def _line(m: Message) -> str:
    body = m.text
    if m.attachment_kind:
        body = f"[{m.attachment_kind} attached] {m.text}".strip()
    return f"[{m.sent_at:%d/%m %H:%M}] {_ROLE.get(m.sender_role, 'UNKNOWN')}: {body}"


def render(message: Message, context: list[Message]) -> str:
    ctx = "\n".join(_line(m) for m in context) or "(none)"
    return f"CONTEXT:\n{ctx}\n\nMESSAGE:\n{_line(message)}"


# A line naming a processor: about one item each in a stock list. A message with more of them than
# extraction.item_lines_per_call is read in parts, so no one answer outgrows the output cap (DEC-053).
_ITEM_LINE = re.compile(r"\b(i[3579]|ryzen|core\s*m|celeron|pentium|xeon|ultra\s*[579]|m[1-4])\b", re.I)
_PART_NOTE = ("\n\nPART {k} OF {n}: this message is too long to read at once, so it is read in {n} parts. Return only "
              "the items written between the PART {k} markers; an item whose lines cross a marker belongs to the part "
              "that holds its processor. Read terms that cover the whole list (GST, condition, quantity, location) "
              "from anywhere in the message. Give the message's intent and asks as usual.")


def _parts(text: str, per_call: int) -> list[tuple[int, int]]:
    """Line ranges [start, end) holding equal shares of the item lines, at most per_call each. A cut goes just
    before an item line; lines above the first item go with the first part, lines below the last with the last."""
    lines = text.splitlines()
    anchors = [i for i, line in enumerate(lines) if _ITEM_LINE.search(line)]
    n = -(-len(anchors) // per_call)
    if n <= 1:
        return [(0, len(lines))]
    size = -(-len(anchors) // n)
    bounds = [0, *anchors[size::size], len(lines)]
    return list(zip(bounds, bounds[1:]))


def _merged(results: list[LLMResult[MessageExtraction]]) -> LLMResult[MessageExtraction]:
    """One result from the parts: their items in order; intent and asks from the first part (every part sees
    the whole message); usage, cost and time added up."""
    first = results[0]
    items = [i for r in results for i in r.parsed.items]
    items = [i.model_copy(update={"item_index": n}) for n, i in enumerate(items, start=1)]
    usage = Usage(**{f.name: sum(getattr(r.usage, f.name) for r in results) for f in fields(Usage) if f.name != "cost_usd"})
    costs = [r.usage.cost_usd for r in results]
    usage.cost_usd = None if None in costs else sum(costs)
    calls = [r.call_seconds for r in results]
    return LLMResult(MessageExtraction(intent=first.parsed.intent, items=items, asks=first.parsed.asks), first.model,
                     first.prompt_version, usage, all(r.from_cache for r in results), sum(r.seconds for r in results),
                     None if None in calls else sum(calls))


def extract(llm: LLM, message: Message, context: list[Message], item_lines_per_call: int) -> LLMResult[MessageExtraction]:
    parts = _parts(message.text or "", item_lines_per_call)
    if len(parts) == 1:
        return llm.parse(instructions=INSTRUCTIONS, input=render(message, context),
                         schema=MessageExtraction, prompt_version=PROMPT_VERSION)
    lines, n, results = message.text.splitlines(), len(parts), []
    for k, (start, end) in enumerate(parts, start=1):
        marked = [*lines[:start], f"<<< PART {k} OF {n} STARTS >>>", *lines[start:end],
                  f"<<< PART {k} OF {n} ENDS >>>", *lines[end:]]
        part = message.model_copy(update={"text": "\n".join(marked)})
        results.append(llm.parse(instructions=INSTRUCTIONS, input=render(part, context) + _PART_NOTE.format(k=k, n=n),
                                 schema=MessageExtraction, prompt_version=PROMPT_VERSION))
    return _merged(results)


def extract_document(llm: LLM, message: Message, chunk: Chunk, context: list[Message], model: str | None = None,
                     max_output_tokens: int | None = None) -> LLMResult[DocumentExtraction]:
    """One part of a stock list: a PDF's pages as a file, or a sheet's rows as text. The caption and the chat
    context go with it, for terms that cover the whole list."""
    ctx = "\n".join(_line(m) for m in context) or "(none)"
    text = f"CONTEXT:\n{ctx}\n\nCAPTION: {message.text or '(none)'}\n\n{chunk.text}"
    return llm.parse(instructions=DOCUMENT_INSTRUCTIONS, input=text, schema=DocumentExtraction,
                     prompt_version=DOCUMENT_PROMPT_VERSION, files=[chunk.file] if chunk.file else None,
                     model=model, max_output_tokens=max_output_tokens)


REPLY_PROMPT_VERSION = "reply_v2"  # v2: the trader's language (English or Hinglish), a person's tone (DEC-056)
REPLY_INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{REPLY_PROMPT_VERSION}.md").read_text(encoding="utf-8")


class DraftReply(BaseModel):
    can_answer: bool  # false: the question needs a fact the prompt doesn't give; a person answers
    text: str | None


def draft_reply(llm: LLM, message: Message, context: list[Message]) -> LLMResult[DraftReply]:
    """A short reply to a trader's plain question (DEC-046): a draft, checked by njt/guardrails.py (no digits, no
    banned phrases) and approved by a buyer while autonomy.llm_reply is approve. Never a price."""
    return llm.parse(instructions=REPLY_INSTRUCTIONS, input=render(message, context), schema=DraftReply,
                     prompt_version=REPLY_PROMPT_VERSION)
