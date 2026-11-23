"""The daily tables built from the data capture (logging design 5.5): what the records mean for NJT's trade.

Two foundations every table uses:
- `config_key`: one key per configuration, however the model is written ("5420", "Latitude 5420" and "Dell 5420"
  are one), from the same normalisation pricing uses;
- `comparable_price`: cash per piece, with the GST divisors the engine compares prices with;
and `field_sources`: where each value came from (stated, assumed, picture, looked_up, agent). Only stated and
picture values ever count in price statistics.

`shape_day(day, files)` builds the 13 tables for one India-time day from every record in the files, so a late record
(a read receipt, a buyer's edit, a thread's later versions) lands on the row it belongs to; `nightly` re-shapes the
last `capture.reshape_days` days at `capture.shape_at` and `write_shaped` writes
`<capture.dir>/shaped/v1/<table>/date=YYYY-MM-DD/part-0.jsonl.gz`, which the shipper uploads (derived, rewritable).

    uv run python -m purchase_agent.njt.shaping --date 2026-11-20 [--days 1]
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from purchase_agent.config import ROOT, get_settings
from purchase_agent.njt.extract import ExtractedItem
from purchase_agent.njt.normalise import normalise
from purchase_agent.njt.vocabulary import (MODEL_FAMILIES, brand_from_lot_model, brand_from_model, brand_from_number,
                                           canonical_brand, clean, _part_number)

# Lines whose bare numbers name them, as the agent already reads them: a Dell laptop number is a Latitude (DEC-080),
# a ThinkPad number a ThinkPad (DEC-138), an HP number with its generation an EliteBook (8xx, 10xx) or ProBook (4xx, 6xx)
_DELL_NUMBER = re.compile(r"e?(\d[2-9]\d\d)")
_THINKPAD = re.compile(r"(?:[txl]\d{2,3}[a-z]?|e(?:1[4-6]|4[01]|[45]\d0)[a-z]?|p(?:1[4-7]|[57][1-3])[a-z]?"
                       r"|x1(?:carbon|yoga|nano|extreme)?)(?:gen\d+)?")
_HP_NUMBER = re.compile(r"(?:x360)?(\d{3,4})r?g\d{1,2}")
_ALIASES = {"lati": "latitude", "elite": "elitebook", "pro": "probook"}
_FAMILY_WORDS = sorted(MODEL_FAMILIES, key=len, reverse=True)

# flags → (field, source)
FLAG_SOURCES = {
    "condition_assumed_as_is": ("condition", "assumed"), "gst_terms_assumed_cash": ("gst_terms", "assumed"),
    "ram_assumed": ("ram_gb", "assumed"), "ram_assumed_none": ("ram_gb", "assumed"),
    "storage_assumed": ("storage_gb", "assumed"), "storage_assumed_none": ("storage_gb", "assumed"),
    "screen_assumed": ("screen_in", "assumed"), "screen_not_stated": ("screen_in", "assumed"),
    "screen_from_model": ("screen_in", "looked_up"), "touch_assumed": ("touch", "assumed"),
    "gpu_assumed": ("gpu", "assumed"), "working_assumed": ("working", "assumed"),
    "device_type_assumed": ("device_type", "assumed"), "device_from_model": ("device_type", "looked_up"),
    "device_from_model_words": ("device_type", "looked_up"), "storage_type_assumed": ("storage_type", "assumed"),
    "ram_type_assumed": ("ram_type", "assumed"), "brand_from_model": ("brand", "looked_up"),
    "cpu_guessed_from_model": ("cpu_tier", "assumed"), "cpu_from_model_table": ("cpu_tier", "looked_up"),
    "lot_price_assumed_from_target": ("price", "assumed"), "per_piece_assumed_in_band": ("price", "assumed"),
}
FIELDS = ("device_type", "brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "ram_type", "storage_gb", "storage_type",
          "screen_in", "touch", "gpu", "working", "condition", "gst_terms", "qty", "price")


def configuration(record: dict) -> dict | None:
    """The configuration's parts (brand, family and whether it was written, model, processor, RAM, storage, grade);
    None when neither brand nor model is known."""
    ext = record.get("extracted")
    if not isinstance(ext, dict):
        return None
    try:
        n = normalise(ExtractedItem(**ext), get_settings().pricing)
    except Exception:
        return None
    q = n.query
    model_text = clean(q.model or ext.get("model_raw") or "")
    brand = (canonical_brand(q.brand) or brand_from_model(model_text) or _brand_in_text(model_text)
             or brand_from_number(model_text) or (brand_from_lot_model(model_text) if record.get("lot_id") else None))
    brand, family, written, number = _family_and_number(brand, model_text)
    if not brand and not number:
        return None
    return {"brand": (brand or "").lower(), "family": family, "family_written": written, "model": number,
            "cpu_tier": q.cpu_tier or "", "cpu_gen": q.cpu_gen, "ram_gb": q.ram_gb, "storage_gb": q.storage_gb,
            "condition": record.get("condition") or n.condition or "unknown"}


def config_key(record: dict) -> str | None:
    """`brand|family|model|cpu_tier|cpu_gen|ram_gb|storage_gb|condition`, lower case; None when brand and model are
    both unknown."""
    c = configuration(record)
    if c is None:
        return None
    return "|".join(_part(c[k]) for k in ("brand", "family", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb",
                                          "condition"))


def comparable_price(record: dict) -> float | None:
    """Cash per piece: the trader's per-piece price over the GST divisor for their terms, as the engine compares it.
    None for a lot's price (one price for the batch) or no price."""
    price = record.get("their_price_inr")
    if not price or record.get("lot_id") or record.get("status") == "document_lot_price":
        return None
    divisors = get_settings().pricing.gst_compare_divisors
    return price / divisors.get(record.get("gst_terms") or "unknown", 1.0)


def field_sources(record: dict, state: dict | None = None) -> dict[str, str]:
    """Where each value came from: stated (the trader wrote it), picture (read off a picture of a list), assumed (the
    agent filled it in), looked_up (from the model's name, a table or the web), agent (NJT's own price, repeated or
    accepted: price-first, or our counter). Only fields with a value."""
    ext = record.get("extracted") if isinstance(record.get("extracted"), dict) else {}
    values = {**{k: ext.get(k) for k in FIELDS}, "model": ext.get("model_raw"), "condition": record.get("condition"),
              "gst_terms": record.get("gst_terms"), "qty": record.get("qty"), "price": record.get("their_price_inr")}
    base = "picture" if record.get("attachment_kind") == "photo" else "stated"
    out = {k: base for k, v in values.items() if v not in (None, "", "unknown")}
    for flag in (f.strip() for f in str(record.get("flags") or "").split(",") if f.strip()):
        if flag in FLAG_SOURCES:
            name, source = FLAG_SOURCES[flag]
            if name in out or source != "assumed" or values.get(name) is None:
                out[name] = source
            if name == "cpu_tier" and "cpu_gen" in out:
                out["cpu_gen"] = source
    st = state or {}
    ours = {p for p in [st.get("last_counter"), *(st.get("offered") or [])] if p}
    if values["price"] and any(abs(values["price"] - p) < 1 for p in ours):
        out["price"] = "agent"  # the trader repeated or accepted NJT's price
    return out


def _brand_in_text(text: str) -> str | None:
    """A maker named at the start of the model ("Dell 5420")."""
    first = text.split()[0] if text.split() else ""
    brand = canonical_brand(first)
    return brand if brand and brand != first else None


def _family_and_number(brand: str | None, text: str) -> tuple[str | None, str, bool, str]:
    """The brand (from the line when only the line is written: "Lati 5420"), the product line (written, or as the
    agent reads a bare number) and the model number without brand and line."""
    words = [_ALIASES.get(w, w) for w in re.findall(r"[a-z0-9]+", text) if not _part_number(w)]
    brand = brand or next((MODEL_FAMILIES[w] for w in words if w in MODEL_FAMILIES), None)
    maker = (brand or "").lower()
    words = [w for w in words if canonical_brand(w) in (None, w) or canonical_brand(w).lower() != maker]
    family = next((w for w in words if w in MODEL_FAMILIES), "")
    number = "".join(w for w in words if w not in MODEL_FAMILIES and w != maker)
    if maker == "dell" and (m := _DELL_NUMBER.fullmatch(number)):
        number = m[1]  # "E5470" is the 5470
    if family:
        return brand, family, True, number
    if maker == "dell" and _DELL_NUMBER.fullmatch(number):
        return brand, "latitude", False, number
    if maker == "lenovo" and _THINKPAD.fullmatch(number):
        return brand, "thinkpad", False, number
    if maker == "hp" and (m := _HP_NUMBER.fullmatch(number)):
        line = m[1][0] if len(m[1]) == 3 else m[1][:2]
        return brand, {"8": "elitebook", "10": "elitebook", "4": "probook", "6": "probook"}.get(line, ""), False, number
    return brand, "", False, number


def _part(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).lower()



# --- the daily tables ------------------------------------------------------------------------------------------------

IST = timezone(timedelta(hours=5, minutes=30))
TABLES = ("messages", "offers", "price_observations", "negotiations", "requirements", "requirement_fill", "pushes",
          "traders_daily", "conversations", "human_actions", "llm_usage", "agent_timings", "daily_metrics")
TRUSTED = {"stated", "picture"}  # the only sources price statistics use
PRICE_FIELDS = ("brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb", "condition", "gst_terms", "price")
ENDED = {"winning_pending_confirmation", "lost", "escalated", "human_handling", "closed"}
HINGLISH = {"hai", "hain", "bhai", "kya", "nahi", "nhi", "kitna", "kitne", "chahiye", "chaiye", "haan", "ha", "ji", "karo",
            "kar", "milega", "wala", "wale", "aur", "bhi", "abhi", "kal", "kaun", "kaha", "kahan", "mera", "tera", "apna"}


def load(files) -> list[dict]:
    """Every record in the files (plain or gzipped JSON lines), once each by event_id, oldest first."""
    seen, rows = set(), []
    for f in files:
        opener = gzip.open if str(f).endswith(".gz") else open
        with opener(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a crash
                if r.get("event_id") in seen:
                    continue
                seen.add(r.get("event_id"))
                rows.append(r)
    rows.sort(key=lambda r: r.get("at") or "")
    return rows


def shape_day(day: date, files: list[Path], sources_root: Path | None = None) -> dict[str, list[dict]]:
    """The 13 tables for one India-time day. `files`: every capture file that may hold records about the day (later
    days' too, for late statuses and edits); `sources_root`: the capture folder, whose files/ hold NJT's To Purchase
    versions (the requirements tables)."""
    return _Shaper(load(files), sources_root).day(day)


class _Shaper:
    def __init__(self, rows: list[dict], sources_root: Path | None) -> None:
        self.rows, self.sources_root = rows, sources_root
        self.messages: dict[str, dict] = {}
        self.statuses: dict[str, dict[str, str]] = defaultdict(dict)
        self.versions: list[dict] = []  # offer versions: at, offer_id, thread_id, chat_id, status, record, state
        self.records: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        self.replies: dict[str, dict] = {}
        self.pushes: dict[str, dict] = {}
        self.by_type: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            kind, p, at = r.get("type"), r.get("payload") or {}, r.get("at")
            self.by_type[kind].append(r)
            if kind in ("message_in", "message_out", "echo") and (p.get("new", True) or r.get("backfilled")):
                self.messages.setdefault(p.get("message_id") or r.get("message_id"), {**p, "_type": kind})
            elif kind == "status":
                pid = r.get("provider_message_id") or p.get("provider_message_id")
                self.statuses[pid].setdefault(p.get("status"), _iso(p.get("at")) or at)
            elif kind == "offer_version":
                rec = p.get("record") if isinstance(p.get("record"), dict) else p.get("body") or {}
                state = p.get("state") if isinstance(p.get("state"), dict) else {}
                oid = r.get("offer_id") or p.get("offer_id") or rec.get("record_id")
                self.versions.append({"at": at, "offer_id": oid, "chat_id": r.get("chat_id") or p.get("chat_id") or rec.get("chat_id"),
                                      "thread_id": r.get("thread_id") or p.get("thread_id") or rec.get("thread_id") or oid,
                                      "status": p.get("status"), "record": rec, "state": state})
            elif kind == "record_version":
                self.records[p.get("record_id") or r.get("record_id")].append((at, p))
            elif kind in ("reply_drafted", "reply_updated"):
                rid = r.get("reply_id") or p.get("reply_id")
                row = self.replies.setdefault(rid, {"reply_id": rid, "history": []})
                row.update({k: v for k, v in p.items() if v is not None})
                row["history"].append((at, p.get("status")))
                row.setdefault("drafted_at", at)
                if r.get("chat_id"):
                    row["chat_id"] = r["chat_id"]
            elif kind in ("push_planned", "push_updated"):
                pid = r.get("push_id") or p.get("push_id")
                self.pushes.setdefault(pid, {"push_id": pid, "planned_at": at}).update({k: v for k, v in p.items() if v is not None})
        self.threads: dict[str, list[dict]] = defaultdict(list)
        for v in self.versions:
            self.threads[v["thread_id"]].append(v)
        self.chat_of_offer = {v["offer_id"]: v["chat_id"] for v in self.versions}
        self.outbound_by_chat: dict[str, list[str]] = defaultdict(list)
        for m in self.messages.values():
            if m.get("direction") == "outbound" and m.get("sent_at"):
                self.outbound_by_chat[m.get("chat_id")].append(_iso(m["sent_at"]))
        for times in self.outbound_by_chat.values():
            times.sort()

    def day(self, day: date) -> dict[str, list[dict]]:
        on = lambda at: _ist_day(at) == day  # noqa: E731
        t = {"messages": self._messages(on), "offers": self._offers(on), "price_observations": self._observations(day),
             "negotiations": self._negotiations(day), "llm_usage": self._llm(on), "agent_timings": self._timings(on),
             "pushes": self._pushes(on), "human_actions": self._human(on)}
        t["requirements"] = self._requirements(day)
        t["requirement_fill"] = self._fill(day, t["requirements"], on)
        t["traders_daily"] = self._traders(day, on, t)
        t["conversations"] = self._conversations(day, on, t)
        t["daily_metrics"] = [self._metrics(day, t)]
        return {name: t[name] for name in TABLES}

    def _first_reply(self, chat: str, after: str | None) -> float | None:
        """Seconds from a trader's message to the next message the agent sent in the chat."""
        if not after:
            return None
        nxt = next((x for x in self.outbound_by_chat.get(chat, []) if x > after), None)
        return _seconds(after, nxt) if nxt else None

    def _messages(self, on) -> list[dict]:
        out = []
        for mid, m in self.messages.items():
            if not on(m.get("sent_at")):
                continue
            text, sent = m.get("text") or "", _iso(m.get("sent_at"))
            st = self.statuses.get(mid, {})
            local = _local(sent)
            out.append({"message_id": mid, "chat_id": m.get("chat_id"), "type": m["_type"], "direction": m.get("direction"),
                        "sender_role": m.get("sender_role"), "msg_type": m.get("msg_type"),
                        "format": m.get("attachment_kind") or ("text" if text else m.get("msg_type")),
                        "language": _language(text), "length": len(text), "words": len(text.split()),
                        "sent_at": sent, "hour": local.hour if local else None,
                        "weekday": local.strftime("%a") if local else None,
                        "forwarded": m.get("forwarded"), "reply_to": m.get("reply_to"),
                        "delivered_at": st.get("delivered"), "read_at": st.get("read") or st.get("seen"),
                        "failed": "failed" in st or "undelivered" in st,
                        "agent_reply_seconds": self._first_reply(m.get("chat_id"), sent)
                        if m.get("direction") == "inbound" else None})
        return out

    def _offers(self, on) -> list[dict]:
        out = []
        for v in self.versions:
            if not on(v["at"]):
                continue
            rec, st = v["record"], v["state"]
            c = configuration(rec) or {}
            out.append({"offer_id": v["offer_id"], "thread_id": v["thread_id"], "chat_id": v["chat_id"], "at": v["at"],
                        "record_id": rec.get("record_id"), "message_id": rec.get("message_id"), "status": v["status"],
                        "outcome": rec.get("outcome"), "tab": rec.get("tab"), "key": config_key(rec), **c,
                        "sources": field_sources(rec, st), "their_price_inr": rec.get("their_price_inr"),
                        "comparable_price_inr": comparable_price(rec), "qty": rec.get("qty"),
                        "gst_terms": rec.get("gst_terms"), "location": (rec.get("extracted") or {}).get("location"),
                        "target_inr": rec.get("target_inr"), "ratio": rec.get("ratio"),
                        "counters": st.get("counters"), "last_counter_inr": st.get("last_counter"),
                        "price_first": bool(st.get("price_first")), "requirement_ids": rec.get("requirement_ids"),
                        "lot": bool(rec.get("lot_id")), "attachment_kind": rec.get("attachment_kind"),
                        "received_at": _iso(rec.get("sent_at")), "flags": rec.get("flags")})
        return out

    def _observations(self, day: date) -> list[dict]:
        """A price a trader stated, once per thread, price and terms, on the day it was first seen. Nothing assumed
        or NJT's own: every price field stated (or read off a picture), nothing in the key assumed."""
        out, seen = [], set()
        for v in sorted(self.versions, key=lambda v: v["at"] or ""):
            rec, st = v["record"], v["state"]
            price = comparable_price(rec)
            if price is None:
                continue
            src = field_sources(rec, st)
            if any(src.get(f) in ("assumed", "agent") for f in PRICE_FIELDS) or not all(
                    src.get(f) in TRUSTED for f in ("price", "condition", "gst_terms")):
                continue
            ident = (v["thread_id"], round(price), rec.get("gst_terms"))
            if ident in seen:
                continue
            seen.add(ident)
            if _ist_day(v["at"]) != day:
                continue
            out.append({"key": config_key(rec), "comparable_price_inr": round(price, 2),
                        "their_price_inr": rec.get("their_price_inr"), "gst_terms": rec.get("gst_terms"),
                        "condition": rec.get("condition"), "qty": rec.get("qty"), "trader": v["chat_id"], "at": v["at"],
                        "source_kind": rec.get("attachment_kind") or "text", "our_counter_inr": st.get("last_counter"),
                        "target_inr": rec.get("target_inr"), "record_id": rec.get("record_id"),
                        "thread_id": v["thread_id"]})
        return out

    def _negotiations(self, day: date) -> list[dict]:
        """One row per thread, on the day it began, with everything known about it since."""
        out = []
        for tid, vs in self.threads.items():
            vs = sorted(vs, key=lambda v: v["at"] or "")
            if _ist_day(vs[0]["at"]) != day:
                continue
            offers = {v["offer_id"] for v in vs}
            replies = [r for r in self.replies.values() if offers & set(_list(r.get("offer_ids")))]
            prices = [v["record"].get("their_price_inr") for v in vs if v["record"].get("their_price_inr")]
            counters = sorted({v["state"].get("last_counter") for v in vs if v["state"].get("last_counter")}, reverse=True)
            ended = next((v for v in vs if v["status"] in ENDED), None)
            last = vs[-1]
            out.append({"thread_id": tid, "chat_id": last["chat_id"], "key": config_key(last["record"]),
                        "first_price_inr": prices[0] if prices else None, "final_price_inr": prices[-1] if prices else None,
                        "trader_prices": len(set(prices)), "our_counters_inr": counters,
                        "counters": max((v["state"].get("counters") or 0) for v in vs),
                        "asks": sum(r.get("action") == "ask_missing" for r in replies),
                        "best_price_requests": sum(r.get("action") == "ask_best_price" for r in replies),
                        "price_first": any(v["state"].get("price_first") for v in vs),
                        "target_inr": last["record"].get("target_inr"), "started_at": vs[0]["at"],
                        "ended_at": ended["at"] if ended else None,
                        "hours": round(_seconds(vs[0]["at"], ended["at"]) / 3600, 2) if ended else None,
                        "status": last["status"], "outcome": last["record"].get("outcome"),
                        "lost_reason": last["record"].get("lost_reason"), "versions": len(vs)})
        return out

    def _requirements(self, day: date) -> list[dict]:
        """The To Purchase version in use that day, row by row."""
        if self.sources_root is None:
            return []
        end = datetime.combine(day + timedelta(days=1), time(0), IST).astimezone(timezone.utc).isoformat()
        versions = [r for r in self.by_type.get("source_version", [])
                    if (r.get("payload") or {}).get("kind") == "demand" and (r.get("at") or "") < end.replace("+00:00", "Z")]
        if not versions:
            return []
        p = versions[-1]["payload"]
        folder = self.sources_root / "files" / "sources" / "demand" / str(p.get("version"))
        files = sorted(folder.glob("*")) if folder.exists() else []
        if not files:
            return []
        try:
            from purchase_agent.njt.demand import Demand
            demand = Demand.load(files[0], get_settings().demand)
        except Exception:
            return []
        return [{"date": day.isoformat(), "req_id": r.req_id, "type": r.type, "device": r.device, "item_group": r.group,
                 "brands": sorted(r.brands), "models": sorted(r.models), "processors": [str(c) for c in r.processors],
                 "qty": r.qty, "price_band": r.price_band, "priority": r.priority, "created_at": r.created_at,
                 "version": p.get("version")} for r in demand.requirements]

    def _fill(self, day: date, requirements: list[dict], on) -> list[dict]:
        latest = {rid: max(vs, key=lambda x: x[0] or "")[1] for rid, vs in self.records.items() if vs}
        first_seen = {rid: min(a or "" for a, _ in vs) for rid, vs in self.records.items() if vs}
        by_req: dict[str, list[dict]] = defaultdict(list)
        for rid, rec in latest.items():
            for req in _list(rec.get("requirement_ids")):
                by_req[str(req)].append({**rec, "_first": first_seen[rid]})
        ids = [r["req_id"] for r in requirements] or sorted(by_req)
        out = []
        for req in ids:
            recs = [r for r in by_req.get(str(req), []) if r.get("item_index") is not None]
            today = [r for r in recs if on(r["_first"])]
            ratios = [r["ratio"] for r in today if r.get("ratio")]
            out.append({"date": day.isoformat(), "req_id": req, "offers": len(today),
                        "units": sum(r.get("qty") or 0 for r in today),
                        "best_ratio": round(min(ratios), 4) if ratios else None,
                        "best_price_inr": min((comparable_price(r) for r in today if comparable_price(r)), default=None),
                        "first_offer_at": min((r["_first"] for r in recs), default=None),
                        "winning_units": sum(r.get("qty") or 0 for r in recs if r.get("tab") == "Winning")})
        return out

    def _pushes(self, on) -> list[dict]:
        out = []
        for p in self.pushes.values():
            if not on(p.get("created_at") or p.get("planned_at")):
                continue
            st = self.statuses.get(p.get("provider_message_id") or p.get("push_id"), {})
            sent = _iso(p.get("sent_at"))
            after = [rec for vs in self.records.values() for a, rec in vs[:1]
                     if rec.get("chat_id") == p.get("chat_id") and rec.get("item_index") is not None and sent
                     and sent < (_iso(rec.get("sent_at")) or "") <= _plus(sent, hours=24)]
            out.append({"push_id": p.get("push_id"), "chat_id": p.get("chat_id"), "template": p.get("template"),
                        "category": p.get("category"), "lines": len(_list(p.get("lines")) or _list(p.get("req_ids"))),
                        "status": p.get("status"), "sent_at": sent, "delivered_at": st.get("delivered"),
                        "read_at": st.get("read") or st.get("seen"), "replied_at": _iso(p.get("replied_at")),
                        "offers_within_24h": len(after), "cost_inr": p.get("cost_inr")})
        return out

    def _human(self, on) -> list[dict]:
        out = []
        for r in self.by_type.get("buyer_edit", []):
            if not on(r.get("at")):
                continue
            p = r.get("payload") or {}
            reply = self.replies.get(p.get("row")) if p.get("tab") == "Approve Replies" else None
            chat = (reply or {}).get("chat_id") or self.chat_of_offer.get(p.get("row"))
            kind = {"approve": "approval", "edited_text": "edit"}.get(p.get("column"), "note" if p.get("column") == "notes"
                                                                       else "status" if p.get("column") else "row")
            out.append({"at": r.get("at"), "kind": kind, "tab": p.get("tab"), "row_key": p.get("row"),
                        "column_name": p.get("column"), "chat_id": chat,
                        "who": p.get("new") if p.get("column") in ("buyer", "assigned_buyer") else None,
                        "seconds_after_draft": _seconds(reply.get("drafted_at"), r.get("at")) if reply else None})
        for r in self.by_type.get("takeover", []):
            if on(r.get("at")):
                out.append({"at": r.get("at"), "kind": "takeover", "chat_id": r.get("chat_id")})
        for m in self.messages.values():
            if m["_type"] == "echo" and on(m.get("sent_at")):
                out.append({"at": _iso(m.get("sent_at")), "kind": "buyer_message", "chat_id": m.get("chat_id")})
        return out

    def _llm(self, on) -> list[dict]:
        out = []
        for r in self.by_type.get("llm_call", []):
            if not on(r.get("at")):
                continue
            p, m = r.get("payload") or {}, r.get("metrics") or {}
            req = p.get("request") or {}
            out.append({"at": r.get("at"), "chat_id": r.get("chat_id"), "message_id": r.get("message_id"),
                        "purpose": req.get("purpose") or re.sub(r"_v\d+.*$", "", req.get("prompt_version") or ""),
                        "model": req.get("model"), "prompt_version": req.get("prompt_version"), "status": p.get("status"),
                        **{k: m.get(k) for k in ("input_tokens", "cached_input_tokens", "cache_write_tokens",
                                                  "output_tokens", "reasoning_tokens", "cost_usd", "seconds", "cache_hit")},
                        "backfilled": bool(r.get("backfilled"))})
        return out

    def _timings(self, on) -> list[dict]:
        llm = Counter()
        for r in self.by_type.get("llm_call", []):
            llm[r.get("message_id")] += (r.get("metrics") or {}).get("seconds") or 0
        out = []
        for r in self.by_type.get("message_handled", []):
            if not on(r.get("at")):
                continue
            mid, m = r.get("message_id"), self.messages.get(r.get("message_id")) or {}
            out.append({"message_id": mid, "chat_id": r.get("chat_id"), "at": r.get("at"),
                        "handled_seconds": (r.get("metrics") or {}).get("seconds"), "llm_seconds": round(llm[mid], 2),
                        "first_reply_seconds": self._first_reply(r.get("chat_id"), _iso(m.get("sent_at")))})
        return out

    def _traders(self, day: date, on, t: dict) -> list[dict]:
        chats = defaultdict(lambda: Counter())
        replies = defaultdict(list)
        for m in t["messages"]:
            chats[m["chat_id"]][m["direction"] or "other"] += 1
            if m["agent_reply_seconds"] is not None:
                replies[m["chat_id"]].append(m["agent_reply_seconds"])
        offers = defaultdict(list)
        for rid, vs in self.records.items():
            first_at, rec = min(vs, key=lambda x: x[0] or "")
            if rec.get("item_index") is not None and on(first_at):
                offers[rec.get("chat_id")].append(max(vs, key=lambda x: x[0] or "")[1])
        touches = Counter(h["chat_id"] for h in t["human_actions"] if h.get("chat_id"))
        out = []
        for chat in sorted(set(chats) | set(offers), key=str):
            c, recs = chats[chat], offers.get(chat, [])
            out.append({"date": day.isoformat(), "chat_id": chat, "messages_in": c["inbound"], "messages_out": c["outbound"],
                        "buyer_messages": c["echo"], "median_reply_seconds": _median(replies.get(chat)),
                        "offers": len(recs), "units": sum(r.get("qty") or 0 for r in recs),
                        "outcomes": dict(Counter(r.get("outcome") for r in recs)), "person_touches": touches[chat]})
        return out

    def _conversations(self, day: date, on, t: dict) -> list[dict]:
        asked_before: dict[str, set] = defaultdict(set)
        stats = defaultdict(Counter)
        for r in sorted(self.replies.values(), key=lambda r: r.get("drafted_at") or ""):
            chat = r.get("chat_id")
            if r.get("action") == "ask_missing":
                text = (r.get("edited_text") or r.get("text") or "").strip().lower()
                if on(r.get("drafted_at")):
                    stats[chat]["question_rounds"] += 1
                    stats[chat]["re_asks"] += text in asked_before[chat]
                asked_before[chat].add(text)
            if on(r.get("drafted_at")) and r.get("mode") in ("approve", "suggest"):
                stats[chat]["for_a_buyer"] += 1
        for rid, vs in self.records.items():
            for at, rec in vs:
                if on(at) and rec.get("tab") == "Escalations":
                    stats[rec.get("chat_id")]["escalations"] += 1
                    break
        touched = {h["chat_id"] for h in t["human_actions"] if h.get("chat_id")}
        takeovers = Counter(h["chat_id"] for h in t["human_actions"] if h["kind"] == "takeover")
        chats = {m["chat_id"] for m in t["messages"]} | set(stats)
        return [{"date": day.isoformat(), "chat_id": chat, "agent_only": chat not in touched and not stats[chat]["for_a_buyer"],
                 "question_rounds": stats[chat]["question_rounds"], "re_asks": stats[chat]["re_asks"],
                 "escalations": stats[chat]["escalations"], "takeovers": takeovers[chat],
                 "drafts_for_a_buyer": stats[chat]["for_a_buyer"]} for chat in sorted(chats, key=str) if chat]

    def _metrics(self, day: date, t: dict) -> dict:
        inbound = [m for m in t["messages"] if m["direction"] == "inbound" and m["sender_role"] in (None, "trader", "unknown")]
        covered = {rec.get("message_id") for vs in self.records.values() for _, rec in vs}
        convs = t["conversations"]
        ended = Counter(n["status"] for n in t["negotiations"])
        return {"date": day.isoformat(), "messages_in": len(inbound),
                "messages_out": sum(m["direction"] == "outbound" for m in t["messages"]),
                "traders_active": len({m["chat_id"] for m in inbound}),
                "coverage": round(sum(m["message_id"] in covered for m in inbound) / len(inbound), 4) if inbound else None,
                "offers_new": len(t["negotiations"]), "offer_versions": len(t["offers"]),
                "offers_priced": sum(o["target_inr"] is not None for o in t["offers"]),
                "winning": ended["winning_pending_confirmation"], "lost": ended["lost"],
                "escalated": ended["escalated"] + ended["human_handling"],
                "price_observations": len(t["price_observations"]),
                "agent_only_share": round(sum(c["agent_only"] for c in convs) / len(convs), 4) if convs else None,
                "approvals": sum(h["kind"] == "approval" for h in t["human_actions"]),
                "edits": sum(h["kind"] == "edit" for h in t["human_actions"]),
                "takeovers": sum(h["kind"] == "takeover" for h in t["human_actions"]),
                "llm_calls": len(t["llm_usage"]),
                "llm_cost_usd": round(sum(u["cost_usd"] or 0 for u in t["llm_usage"]), 4),
                "pushes_sent": sum(p["status"] == "sent" for p in t["pushes"]),
                "median_first_reply_seconds": _median([m["agent_reply_seconds"] for m in inbound
                                                       if m["agent_reply_seconds"] is not None])}


def write_shaped(tables: dict[str, list[dict]], day: date, out: Path) -> list[Path]:
    """Each table's rows for the day, replacing that day's earlier shaping: shaped/v1/<table>/date=D/part-0.jsonl.gz."""
    paths = []
    for name, rows in tables.items():
        path = out / "shaped" / "v1" / name / f"date={day.isoformat()}" / "part-0.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "".join(json.dumps({k: v for k, v in r.items() if k != "date"}, ensure_ascii=False, default=str) + "\n"
                       for r in rows).encode("utf-8")  # the date is the partition's
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(body, mtime=0))
        tmp.replace(path)
        paths.append(path)
    return paths


# Every table's columns and types, for Athena (Hive types) and DuckDB: one list, both definitions printed from it
_S, _D, _I, _B = "string", "double", "int", "boolean"
SCHEMA = {
    "messages": {"message_id": _S, "chat_id": _S, "type": _S, "direction": _S, "sender_role": _S, "msg_type": _S,
                 "format": _S, "language": _S, "length": _I, "words": _I, "sent_at": _S, "hour": _I, "weekday": _S,
                 "forwarded": _B, "reply_to": _S, "delivered_at": _S, "read_at": _S, "failed": _B,
                 "agent_reply_seconds": _D},
    "offers": {"offer_id": _S, "thread_id": _S, "chat_id": _S, "at": _S, "record_id": _S, "message_id": _S, "status": _S,
               "outcome": _S, "tab": _S, "key": _S, "brand": _S, "family": _S, "family_written": _B, "model": _S,
               "cpu_tier": _S, "cpu_gen": _I, "ram_gb": _D, "storage_gb": _D, "condition": _S,
               "sources": "map<string,string>", "their_price_inr": _D, "comparable_price_inr": _D, "qty": _I,
               "gst_terms": _S, "location": _S, "target_inr": _D, "ratio": _D, "counters": _I, "last_counter_inr": _D,
               "price_first": _B, "requirement_ids": _S, "lot": _B, "attachment_kind": _S, "received_at": _S, "flags": _S},
    "price_observations": {"key": _S, "comparable_price_inr": _D, "their_price_inr": _D, "gst_terms": _S, "condition": _S,
                           "qty": _I, "trader": _S, "at": _S, "source_kind": _S, "our_counter_inr": _D, "target_inr": _D,
                           "record_id": _S, "thread_id": _S},
    "negotiations": {"thread_id": _S, "chat_id": _S, "key": _S, "first_price_inr": _D, "final_price_inr": _D,
                     "trader_prices": _I, "our_counters_inr": "array<double>", "counters": _I, "asks": _I,
                     "best_price_requests": _I, "price_first": _B, "target_inr": _D, "started_at": _S, "ended_at": _S,
                     "hours": _D, "status": _S, "outcome": _S, "lost_reason": _S, "versions": _I},
    "requirements": {"req_id": _S, "type": _S, "device": _S, "item_group": _S, "brands": "array<string>",
                     "models": "array<string>", "processors": "array<string>", "qty": _D, "price_band": _S,
                     "priority": _B, "created_at": _S, "version": _S},
    "requirement_fill": {"req_id": _S, "offers": _I, "units": _I, "best_ratio": _D, "best_price_inr": _D,
                         "first_offer_at": _S, "winning_units": _I},
    "pushes": {"push_id": _S, "chat_id": _S, "template": _S, "category": _S, "lines": _I, "status": _S, "sent_at": _S,
               "delivered_at": _S, "read_at": _S, "replied_at": _S, "offers_within_24h": _I, "cost_inr": _D},
    "traders_daily": {"chat_id": _S, "messages_in": _I, "messages_out": _I, "buyer_messages": _I,
                      "median_reply_seconds": _D, "offers": _I, "units": _I, "outcomes": "map<string,int>",
                      "person_touches": _I},
    "conversations": {"chat_id": _S, "agent_only": _B, "question_rounds": _I, "re_asks": _I, "escalations": _I,
                      "takeovers": _I, "drafts_for_a_buyer": _I},
    "human_actions": {"at": _S, "kind": _S, "tab": _S, "row_key": _S, "column_name": _S, "chat_id": _S, "who": _S,
                      "seconds_after_draft": _D},
    "llm_usage": {"at": _S, "chat_id": _S, "message_id": _S, "purpose": _S, "model": _S, "prompt_version": _S,
                  "status": _S, "input_tokens": _I, "cached_input_tokens": _I, "cache_write_tokens": _I,
                  "output_tokens": _I, "reasoning_tokens": _I, "cost_usd": _D, "seconds": _D, "cache_hit": _B,
                  "backfilled": _B},
    "agent_timings": {"message_id": _S, "chat_id": _S, "at": _S, "handled_seconds": _D, "llm_seconds": _D,
                      "first_reply_seconds": _D},
    "daily_metrics": {"messages_in": _I, "messages_out": _I, "traders_active": _I, "coverage": _D, "offers_new": _I,
                      "offer_versions": _I, "offers_priced": _I, "winning": _I, "lost": _I, "escalated": _I,
                      "price_observations": _I, "agent_only_share": _D, "approvals": _I, "edits": _I, "takeovers": _I,
                      "llm_calls": _I, "llm_cost_usd": _D, "pushes_sent": _I, "median_first_reply_seconds": _D},
}
_DUCK = {"string": "VARCHAR", "double": "DOUBLE", "int": "BIGINT", "boolean": "BOOLEAN", "array<string>": "VARCHAR[]",
         "array<double>": "DOUBLE[]", "map<string,string>": "MAP(VARCHAR, VARCHAR)", "map<string,int>": "MAP(VARCHAR, BIGINT)"}


def athena_sql(bucket: str = "BUCKET", start: str = "2026-11-12") -> str:
    """CREATE EXTERNAL TABLE for each table: JSON lines, partitioned by date, partition projection (no crawler)."""
    out = ["-- The daily tables in Athena (generated: python -m purchase_agent.njt.shaping --sql athena).",
           "-- Replace BUCKET with the capture bucket's name. Partition projection: no crawler, no MSCK REPAIR.", ""]
    for name, cols in SCHEMA.items():
        where = f"s3://{bucket}/shaped/v1/{name}/"
        out += [f"CREATE EXTERNAL TABLE IF NOT EXISTS {name} (",
                ",\n".join(f"  `{c}` {t}" for c, t in cols.items()),
                ")", "PARTITIONED BY (`date` string)", "ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'",
                f"LOCATION '{where}'", "TBLPROPERTIES (", "  'projection.enabled' = 'true',",
                "  'projection.date.type' = 'date',", "  'projection.date.format' = 'yyyy-MM-dd',",
                f"  'projection.date.range' = '{start},NOW',", "  'projection.date.interval' = '1',",
                "  'projection.date.interval.unit' = 'DAYS',",
                f"  'storage.location.template' = '{where}date=${{date}}/'", ");", ""]
    return "\n".join(out)


def duckdb_sql(folder: str = "shaped/v1") -> str:
    """The same tables as DuckDB views over the files (a downloaded copy of shaped/), with Athena's function names."""
    out = ["-- The daily tables in DuckDB (generated: python -m purchase_agent.njt.shaping --sql duckdb).",
           "-- Run from the folder that holds shaped/ (a copy of the bucket's shaped/, or the capture folder).", "",
           "CREATE OR REPLACE MACRO approx_percentile(x, p) AS approx_quantile(x, p);  -- Athena's name", ""]
    for name, cols in SCHEMA.items():
        spec = ", ".join(f"'{c}': '{_DUCK[t]}'" for c, t in cols.items())
        out += [f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_json('{folder}/{name}/*/*.jsonl.gz',",
                "  format = 'newline_delimited', hive_partitioning = true, hive_types = {'date': 'VARCHAR'},",
                f"  columns = {{{spec}}});", ""]
    return "\n".join(out)


def capture_files(root: Path, since: date) -> list[Path]:
    """The hourly files from the day before `since` on (UTC folders; India days start 5:30 h earlier) and every
    finished backfill run."""
    first = (since - timedelta(days=1)).isoformat()
    hourly = [f for f in sorted(root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/*.jsonl"))
              if "-".join(f.parts[-4:-1]) >= first]
    return hourly + sorted(root.glob("backfill/[0-9]*/*.jsonl"))


def shape(days: list[date], root: Path) -> dict[date, dict[str, int]]:
    """Shape and write each day; the rows per table."""
    shaper = _Shaper(load(capture_files(root, min(days))), root)
    done = {}
    for d in days:
        tables = shaper.day(d)
        write_shaped(tables, d, root)
        done[d] = {k: len(v) for k, v in tables.items()}
    return done


def nightly(settings, now: datetime | None = None, root: Path | None = None) -> list[date]:
    """Once a day at capture.shape_at (India time): the last capture.reshape_days days, up to yesterday, re-shaped.
    A marker file keeps it to once a day. Never raises."""
    try:
        cfg = settings.capture or {}
        root = root or ROOT / str(cfg.get("dir") or "data/capture")
        local = (now or datetime.now(timezone.utc)).astimezone(IST)
        hh, mm = (int(x) for x in str(cfg.get("shape_at") or "02:00").split(":"))
        marker = root / "shaped" / ".last_run"
        if local.time() < time(hh, mm) or (marker.exists() and marker.read_text().strip() == local.date().isoformat()):
            return []
        days = [local.date() - timedelta(days=n) for n in range(int(cfg.get("reshape_days") or 7), 0, -1)]
        shape(days, root)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(local.date().isoformat())
        print(f"shaping: {days[0]} to {days[-1]} written", flush=True)
        return days
    except Exception as e:
        print(f"shaping: failed ({type(e).__name__}: {str(e)[:200]}); tried again at the next run", flush=True)
        return []


def _iso(at) -> str | None:
    """A time in UTC, ISO with Z, from any ISO form (offset, Z, or none: UTC)."""
    if not at:
        return None
    try:
        t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _local(at: str | None) -> datetime | None:
    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(IST) if at else None


def _ist_day(at) -> date | None:
    t = _local(_iso(at))
    return t.date() if t else None


def _seconds(a, b) -> float | None:
    a, b = _iso(a), _iso(b)
    if not a or not b:
        return None
    return (datetime.fromisoformat(b.replace("Z", "+00:00")) - datetime.fromisoformat(a.replace("Z", "+00:00"))).total_seconds()


def _plus(at: str, hours: float) -> str:
    t = datetime.fromisoformat(at.replace("Z", "+00:00")) + timedelta(hours=hours)
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            return json.loads(value)
        except ValueError:
            return []
    return [v.strip() for v in value.split(",") if v.strip()] if isinstance(value, str) else []


def _median(values) -> float | None:
    values = [v for v in values or [] if v is not None]
    return round(statistics.median(values), 1) if values else None


def _language(text: str) -> str | None:
    """A rough label: hindi (Devanagari), hinglish (common Hindi words in Latin letters), english; None for no text."""
    if not text.strip():
        return None
    if re.search(r"[ऀ-ॿ]", text):
        return "hindi"
    return "hinglish" if set(re.findall(r"[a-z]+", text.lower())) & HINGLISH else "english"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Shape the data capture into the daily tables for a day (India time).")
    p.add_argument("--date", help="YYYY-MM-DD: the last day to shape")
    p.add_argument("--days", type=int, default=1, help="how many days, ending at --date")
    p.add_argument("--sql", choices=("athena", "duckdb"), help="print the tables' definitions instead")
    args = p.parse_args()
    if args.sql:
        print(athena_sql() if args.sql == "athena" else duckdb_sql())
        return
    if not args.date:
        p.error("--date is required")
    s = get_settings()
    root = ROOT / str((s.capture or {}).get("dir") or "data/capture")
    last = date.fromisoformat(args.date)
    days = [last - timedelta(days=n) for n in range(args.days - 1, -1, -1)]
    for d, counts in shape(days, root).items():
        print(f"{d}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
