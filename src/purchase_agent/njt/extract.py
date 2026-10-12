"""Classify one trader message and extract its offer items (LLM). Spec §6.2–6.3.

The LLM only reads. Prices are copied as written (price_text) and turned into numbers by code
(njt/normalise.py); targets and outcomes never come from here. Senders are labelled TRADER / NJT
rather than by name or number, but message text goes to the model as written (it may contain names).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from purchase_agent.core.llm import LLM, LLMResult
from purchase_agent.core.message import Message
from purchase_agent.njt.vocabulary import CpuTier

PROMPT_VERSION = "extract_v2"
INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")

Intent = Literal["new_offer", "price_revision", "acceptance", "decline", "details_answer", "question", "other"]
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
    screen_in: float | None
    touch: bool | None
    gpu: str | None
    working: Literal["working", "not_working", "unknown"]
    condition_raw: str | None
    condition_norm: Literal["grade_a", "grade_b", "import", "as_is", "unknown"]
    battery_raw: str | None
    display_raw: str | None
    paint_raw: str | None
    qty: int | None
    price_text: str | None
    price_kind: Literal["per_unit", "lot", "unknown"]
    gst_terms: Literal["plus_gst", "incl_gst", "cash", "unknown"]
    location: str | None
    llm_confidence: Literal["low", "medium", "high"]


class MessageExtraction(BaseModel):
    intent: Intent
    items: list[ExtractedItem]


_ROLE = {"trader": "TRADER", "staff": "NJT", "agent": "NJT"}


def _line(m: Message) -> str:
    body = m.text
    if m.attachment_kind:
        body = f"[{m.attachment_kind} attached] {m.text}".strip()
    return f"[{m.sent_at:%d/%m %H:%M}] {_ROLE.get(m.sender_role, 'UNKNOWN')}: {body}"


def render(message: Message, context: list[Message]) -> str:
    ctx = "\n".join(_line(m) for m in context) or "(none)"
    return f"CONTEXT:\n{ctx}\n\nMESSAGE:\n{_line(message)}"


def extract(llm: LLM, message: Message, context: list[Message]) -> LLMResult[MessageExtraction]:
    return llm.parse(instructions=INSTRUCTIONS, input=render(message, context),
                     schema=MessageExtraction, prompt_version=PROMPT_VERSION)
