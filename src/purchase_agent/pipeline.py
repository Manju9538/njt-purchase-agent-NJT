"""Offline run over exported chats: parse → extract (LLM) → normalise → price.

    uv run python -m purchase_agent.pipeline --chat eval/synthetic/chats --staff "Ravi (NJT Purchase)"

Every trader message gets at least one record (coverage); the run stops if one doesn't. Outcome
rules, tabs and the output sheet come in A4, so `status` and `ratio` here are preliminary.
Nothing is sent anywhere. Records go to a CSV (default data/out/records.csv).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from pydantic import BaseModel

from purchase_agent.config import ROOT, Settings, get_secrets, get_settings
from purchase_agent.core.llm import LLM
from purchase_agent.core.message import Message
from purchase_agent.core.whatsapp_export import chat_files, parse_file
from purchase_agent.njt.extract import ITEM_INTENTS, PROMPT_VERSION, ExtractedItem, extract
from purchase_agent.njt.normalise import normalise
from purchase_agent.njt.pricing import PriceTemplate, target_for

INBOUND_ROLES = {"trader", "unknown"}


class Record(BaseModel):
    record_id: str
    message_id: str
    chat: str
    line_no: int | None
    sent_at: str
    intent: str | None = None
    item_index: int | None = None
    item: str = ""
    condition: str | None = None
    gst_terms: str | None = None
    qty: int | None = None
    their_price_inr: float | None = None
    status: str
    target_basis: str | None = None
    target_inr: float | None = None  # cash target: the comparison basis
    quote_inr: float | None = None  # the template's quote for that grade (GST-inclusive, P17)
    ratio: float | None = None
    missing: str = ""
    reason: str = ""
    flags: str = ""
    media_ref: str | None = None
    sheet_labels: str = ""
    model: str | None = None
    prompt_version: str | None = None
    pipeline_version: str
    config_hash: str
    sheet_hash: str


def _summary(i: ExtractedItem) -> str:
    cpu = f"{i.cpu_tier or '?'}" + (f"-{i.cpu_gen}" if i.cpu_gen else "")
    ram = f"{i.ram_gb:g}" if i.ram_gb else "?"
    storage = (f"{i.storage_gb:g}" if i.storage_gb else "?") + (f" {i.storage_type}" if i.storage_type else "")
    parts = [p for p in (i.brand, i.model_raw) if p] + [cpu, f"{ram}/{storage}"]
    if i.screen_in:
        parts.append(f'{i.screen_in:g}"')
    if i.touch:
        parts.append("touch")
    if i.gpu:
        parts.append(f"gpu {i.gpu}")
    if i.working == "not_working":
        parts.append("dead")
    return " ".join(parts)


class Pipeline:
    def __init__(self, settings: Settings, sheet: PriceTemplate, llm: LLM) -> None:
        self.s = settings
        self.sheet = sheet
        self.llm = llm
        self.calls: list[dict] = []  # one entry per extraction call: counts only, no text

    def _base(self, m: Message, suffix: str = "") -> dict:
        return dict(
            record_id=m.message_id[:16] + suffix, message_id=m.message_id, chat=m.chat_name,
            line_no=m.line_no, sent_at=m.sent_at.isoformat(), pipeline_version=self.s.pipeline_version,
            config_hash=self.s.config_hash, sheet_hash=self.sheet.sheet_hash, media_ref=m.media_ref,
        )

    def _failed(self, m: Message, suffix: str, what: str, e: Exception, **extra) -> Record:
        return Record(**self._base(m, suffix), model=self.s.llm.model, prompt_version=PROMPT_VERSION,
                      status="needs_human", reason=f"{what} failed: {type(e).__name__}: {e}"[:300], **extra)

    def process(self, m: Message, context: list[Message]) -> list[Record]:
        """At least one record per inbound message, whatever fails (coverage invariant)."""
        if m.deleted:
            return [Record(**self._base(m), status="deleted")]
        records = []
        if m.attachment_kind:  # stored and linked, never read here (PDF reading arrives in B4)
            records.append(Record(**self._base(m, "-att"), status="attachment_linked", reason=m.attachment_kind))
            if not m.text:
                return records
        try:
            result = extract(self.llm, m, context)
        except Exception as e:  # API error, refusal, truncated output
            self.calls.append({"line": m.line_no, "source": "error"})
            return records + [self._failed(m, "", "extraction", e)]

        u = result.usage
        self.calls.append({"line": m.line_no, "source": "local cache" if result.from_cache else "api",
                           **({} if result.from_cache else u.__dict__)})
        ex = result.parsed
        versions = dict(model=result.model, prompt_version=result.prompt_version, intent=ex.intent)
        if not ex.items:
            status = "needs_human" if ex.intent in ITEM_INTENTS else "not_an_offer"
            reason = f"{ex.intent} but no items extracted" if status == "needs_human" else ""
            return records + [Record(**self._base(m), **versions, status=status, reason=reason)]
        return records + [self._item(m, item, versions) for item in ex.items]

    def _item(self, m: Message, item: ExtractedItem, versions: dict) -> Record:
        try:
            return self._price_item(m, item, versions)
        except Exception as e:
            return self._failed(m, f"-{item.item_index}", "pricing", e, intent=versions["intent"],
                                item_index=item.item_index, item=_summary(item))

    def _price_item(self, m: Message, item: ExtractedItem, versions: dict) -> Record:
        cfg = self.s.pricing
        n = normalise(item, cfg)
        if n.condition == "grade_b":  # never priced: a buyer handles it (DEC-023)
            return Record(**self._base(m, f"-{item.item_index}"), **versions, item_index=item.item_index,
                          item=_summary(item), condition=n.condition, gst_terms=n.gst_terms, qty=n.qty,
                          their_price_inr=n.unit_price_inr, status="grade_b", reason="Grade B is not priced (DEC-023)",
                          flags=", ".join(dict.fromkeys(n.flags)))
        priced = self.sheet.price(n.query)
        flags = n.flags + priced.flags
        missing = list(dict.fromkeys(priced.missing_fields + n.missing))
        basis = target = quote = ratio = None
        if priced.status == "priced":
            basis, target, tflags = target_for(priced, n.condition, cfg)
            flags += tflags
            quote = priced.targets[basis].quote_inr if basis else None
            if target and target > 0 and n.unit_price_inr:
                if n.gst_terms == "unknown":
                    flags.append("gst_terms_assumed_cash")  # DEC-020
                ratio = round(n.unit_price_inr / cfg.gst_compare_divisors.get(n.gst_terms, 1.0) / target, 3)

        # Preliminary routing, in the order of spec §9 rules 3-7.
        if "llm_low_confidence" in flags or "price_out_of_range" in flags:
            status = "needs_human"
        elif priced.status in ("ask_njt", "impossible_config"):
            status = priced.status
        elif missing:
            status = "incomplete"
        else:
            status = "priced"
        labels = priced.labels.model_dump(exclude_none=True) if priced.labels else {}
        return Record(
            **self._base(m, f"-{item.item_index}"), **versions, item_index=item.item_index,
            item=_summary(item), condition=n.condition, gst_terms=n.gst_terms, qty=n.qty,
            their_price_inr=n.unit_price_inr, status=status, target_basis=basis,
            target_inr=round(target, 2) if target is not None else None, quote_inr=quote, ratio=ratio,
            missing=", ".join(missing), reason=priced.reason or "",
            flags=", ".join(dict.fromkeys(flags)), sheet_labels=" | ".join(str(x) for x in labels.values()),
        )


def _print(records: list[Record], show: int) -> None:
    """At most `show` rows: real chats are confidential (Hard rule 5). The CSV has everything."""
    def money(x: float | None) -> str:
        return f"{x:,.0f}" if x is not None else "-"

    head = f"{'line':>4}  {'intent':<15} {'item':<40} {'qty':>4} {'price':>8} {'target':>8} {'basis':<8} {'ratio':>5}  {'status':<17} notes"
    print(head + "\n" + "-" * len(head))
    if len(records) > show:
        print(f"(first {show} of {len(records)} records; --show N for more)")
    for r in records[:show]:
        target = money(r.target_inr)
        notes = f"missing: {r.missing}" if r.missing else r.reason
        print(f"{r.line_no or 0:>4}  {(r.intent or '-'):<15} {r.item[:40]:<40} {r.qty or '-':>4} "
              f"{money(r.their_price_inr):>8} {target:>8} {(r.target_basis or '-'):<8} "
              f"{(f'{r.ratio:.2f}' if r.ratio is not None else '-'):>5}  {r.status:<17} {notes[:70]}")


def _print_calls(calls: list[dict], llm_cfg) -> None:
    """Per-call token use. 'cached' = read from OpenAI's prompt cache, 'written' = written to it."""
    keys = ("input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens")
    print(f"\nLLM calls ({llm_cfg.model}, effort {llm_cfg.reasoning_effort}, prompt cache {llm_cfg.prompt_cache})")
    print(f"{'line':>4}  {'source':<11} {'input':>6} {'cached':>6} {'written':>7} {'output':>6} {'reason':>6} {'cost $':>8}")
    for c in calls:
        nums = " ".join(f"{c.get(k, 0):>{w}}" for k, w in zip(keys, (6, 6, 7, 6, 6))) if c["source"] == "api" else ""
        cost = f"{c['cost_usd']:>8.5f}" if c.get("cost_usd") is not None else ""
        print(f"{c['line'] or 0:>4}  {c['source']:<11} {nums} {cost}")
    api = [c for c in calls if c["source"] == "api"]
    total = {k: sum(c[k] for c in api) for k in keys}
    cost = sum(c["cost_usd"] or 0 for c in api)
    share = total["cached_input_tokens"] / total["input_tokens"] if total["input_tokens"] else 0
    print(f"total {len(calls)} calls ({len(api)} to the API): {total['input_tokens']} in, "
          f"{total['cached_input_tokens']} cached ({share:.0%} of input), {total['cache_write_tokens']} written, "
          f"{total['output_tokens']} out ({total['reasoning_tokens']} reasoning) ≈ ${cost:.4f}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Parse exported chats, extract offers, price them.")
    ap.add_argument("--chat", action="append", required=True, type=Path, help="export file or folder; repeatable")
    ap.add_argument("--staff", action="append", default=[], help="NJT staff sender name as in the export; repeatable")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "out" / "records.csv")
    ap.add_argument("--sheet", type=Path, help="pricing template .xlsx (default: pricing.template_path)")
    ap.add_argument("--parse-only", action="store_true", help="parse and count; no LLM calls")
    ap.add_argument("--show", type=int, default=10, help="records to print (default 10; the CSV has all)")
    args = ap.parse_args()

    settings = get_settings()
    staff = set(settings.senders.get("njt_senders") or []) | set(args.staff)
    files = chat_files(args.chat)
    parsed = [(f, parse_file(f, staff or None)) for f in files]
    for i, (f, p) in enumerate(parsed, start=1):  # file names carry trader names: print an index
        roles = Counter(m.sender_role for m in p.messages)
        print(f"chat{i}: {len(p.messages)} messages {dict(roles)}, unparsed lines: {len(p.unparsed)}")
        for _, line_no in p.unparsed:
            print(f"  UNPARSED chat{i} line {line_no}")
    if args.parse_only:
        return

    sheet = PriceTemplate(args.sheet, settings.pricing) if args.sheet else PriceTemplate.load(settings.pricing)
    key = get_secrets().openai_api_key
    pipe = Pipeline(settings, sheet, LLM(settings.llm, key.get_secret_value() if key else None))
    window = settings.extraction.previous_messages_context
    records: list[Record] = []
    inbound: set[str] = set()
    for _, p in parsed:
        usable = [m for m in p.messages if m.msg_type != "system" and not m.deleted]
        for m in p.messages:
            if m.sender_role not in INBOUND_ROLES:
                continue
            inbound.add(m.message_id)
            earlier = [x for x in usable if x.line_no < m.line_no]
            try:
                records += pipe.process(m, earlier[-window:])
            except Exception as e:  # last-resort guard: the message still gets a record
                records.append(pipe._failed(m, "", "processing", e))
            print(f"  processed line {m.line_no}", end="\r", flush=True)

    uncovered = inbound - {r.message_id for r in records}
    if uncovered:
        raise SystemExit(f"COVERAGE FAILURE: {len(uncovered)} trader messages have no record")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(Record.model_fields))
        writer.writeheader()
        writer.writerows(r.model_dump() for r in records)

    print()
    _print(records, args.show)
    _print_calls(pipe.calls, settings.llm)
    print(f"\nCoverage: {len(inbound)}/{len(inbound)} trader messages have a record ({len(records)} records)")
    print(f"Status: {dict(Counter(r.status for r in records))}")
    print(f"CSV: {args.out}")


if __name__ == "__main__":
    main()
