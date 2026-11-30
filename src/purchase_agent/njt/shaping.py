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
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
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
    "brand_from_erp_model": ("brand", "looked_up"),
    "cpu_guessed_from_model": ("cpu_tier", "assumed"), "cpu_from_model_table": ("cpu_tier", "looked_up"),
    "lot_price_assumed_from_target": ("price", "assumed"), "per_piece_assumed_in_band": ("price", "assumed"),
    "per_piece_from_price_size": ("price", "assumed"), "lot_price_from_price_size": ("price", "assumed"),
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
        elif flag.startswith("condition_assumed"):  # condition_assumed_<value> (DEC-117)
            out["condition"] = "assumed"
        elif "assumed" in flag or "guessed" in flag:  # an assumption this list doesn't know yet: never a stated value
            out["unknown_assumption"] = "assumed"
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
          "traders_daily", "conversations", "human_actions", "llm_usage", "agent_timings", "reply_timings",
          "daily_metrics")
TRUSTED = {"stated", "picture"}  # the only sources price statistics use
PRICE_FIELDS = ("brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb", "condition", "gst_terms", "price",
                "unknown_assumption")
ENDED = {"winning_pending_confirmation", "lost", "escalated", "human_handling", "closed"}
HINGLISH = {"hai", "hain", "bhai", "kya", "nahi", "nhi", "kitna", "kitne", "chahiye", "chaiye", "haan", "ha", "ji", "karo",
            "kar", "milega", "wala", "wale", "aur", "bhi", "abhi", "kal", "kaun", "kaha", "kahan", "mera", "tera", "apna"}
# The record types the tables read; the rest (webhook bodies, outside calls, prompts, price build-ups …) stay in raw
KEEP = {"message_in", "message_out", "echo", "status", "offer_version", "record_version", "reply_drafted",
        "reply_updated", "push_planned", "push_updated", "buyer_edit", "takeover", "release", "llm_call",
        "message_handled", "source_version", "question_created", "quiet_over", "reply_timing"}
_TYPE = re.compile(r'"type": "([a-z_]+)"')
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4})[\s-]?(\d{5})(?!\d)")


def load(files) -> list[dict]:
    """The records the tables read (KEEP), once each by event_id, oldest first. An AI call is kept without its request
    and response text: its IDs, purpose, status and numbers are what the tables use."""
    seen, rows = set(), []
    for f in files:
        opener = gzip.open if str(f).endswith(".gz") else open
        with opener(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                m = _TYPE.search(line[:300])
                if not m or m.group(1) not in KEEP:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a crash
                if r.get("event_id") in seen:
                    continue
                seen.add(r.get("event_id"))
                if r.get("type") == "llm_call":
                    p = r.get("payload") or {}
                    req = p.get("request") or {}
                    r["payload"] = {"status": p.get("status"),
                                    "request": {k: req.get(k) for k in ("purpose", "model", "prompt_version")}}
                rows.append(r)
    rows.sort(key=lambda r: r.get("at") or "")
    return rows


def shape_day(day: date, files: list[Path], sources_root: Path | None = None,
              state: dict | None = None) -> dict[str, list[dict]]:
    """The 13 tables for one India-time day. `files`: every capture file that may hold records about the day (later
    days' too, for late statuses and edits); `sources_root`: the capture folder, whose files/ hold NJT's To Purchase
    versions; `state`: what earlier runs learnt (each thread's first day, each price's, the To Purchase versions,
    numbers linked to a trader), so a run that reads only the last week still puts each row on its own day."""
    return _Shaper(load(files), sources_root, state).day(day)


class _Shaper:
    def __init__(self, rows: list[dict], sources_root: Path | None, state: dict | None = None) -> None:
        self.rows, self.sources_root = rows, sources_root
        self.state = state if state is not None else {}
        self.messages: dict[str, dict] = {}
        self.statuses: dict[str, dict[str, str]] = defaultdict(dict)
        self.versions: list[dict] = []  # offer versions: at, offer_id, thread_id, chat_id, status, record, state
        self.records: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        self.replies: dict[str, dict] = {}
        self.pushes: dict[str, dict] = {}
        self.by_type: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            kind, p, at = r.get("type"), r.get("payload") or {}, r.get("at")
            if r.get("backfilled") and isinstance(p.get("body"), dict) and kind in (
                    "message_in", "message_out", "echo", "record_version"):
                p = {**p["body"], "new": True}  # a database row: what it holds is its body
                r = {**r, "payload": p}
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
        # Meta files a receipt under our own id for a message (the reply's or push's): Meta's id -> ours
        self.client_of: dict[str, str] = {}
        self.push_messages: set[str] = set()
        for rid, row in self.replies.items():
            if row.get("provider_message_id"):
                self.client_of[row["provider_message_id"]] = rid
        for pid, row in self.pushes.items():
            if row.get("provider_message_id"):
                self.client_of[row["provider_message_id"]] = pid
                self.push_messages.add(row["provider_message_id"])
        self.threads: dict[str, list[dict]] = defaultdict(list)
        for v in self.versions:
            self.threads[v["thread_id"]].append(v)
        self.chat_of_offer = {v["offer_id"]: v["chat_id"] for v in self.versions}
        self.thread_of = {**{v["offer_id"]: v["thread_id"] for v in self.versions},
                          **{v["record"].get("record_id"): v["thread_id"] for v in self.versions if v["record"].get("record_id")}}
        self.state_of_record = {v["record"].get("record_id"): v["state"] for v in sorted(self.versions, key=lambda v: v["at"] or "")}
        self.outbound_by_chat: dict[str, list[str]] = defaultdict(list)
        for mid, m in self.messages.items():  # the agent's answers (a requirement message is not one)
            if m.get("direction") == "outbound" and m.get("sent_at") and mid not in self.push_messages:
                self.outbound_by_chat[m.get("chat_id")].append(_iso(m["sent_at"]))
        for times in self.outbound_by_chat.values():
            times.sort()
        self.buyer_status: dict[str, tuple[str, str]] = {}  # thread -> (Winning status a buyer set, when)
        for r in self.by_type.get("buyer_edit", []):
            p = r.get("payload") or {}
            if p.get("tab") == "Winning" and p.get("column") == "status" and (tid := self.thread_of.get(p.get("row"))):
                self.buyer_status[tid] = (p.get("new"), r.get("at"))
        self._learn()

    def _learn(self) -> None:
        """What this run's records add to the state: each thread's first day, each trusted price's first day, the
        To Purchase versions, numbers a trader gave as theirs too (a referral)."""
        threads = self.state.setdefault("threads", {})
        for tid, vs in self.threads.items():
            days = [d for v in vs for d in (_ist_day(v["record"].get("sent_at")), _ist_day(v["at"])) if d]
            if days:
                first = min(days).isoformat()
                threads[tid] = min(threads.get(tid, first), first)
        firsts = self.state.setdefault("observations", {})
        for v in self.versions:
            if self._trusted(v["record"], v["state"]):
                ident = self._ident(v)
                d = (_ist_day(v["record"].get("sent_at")) or _ist_day(v["at"]))
                if d:
                    firsts[ident] = min(firsts.get(ident, d.isoformat()), d.isoformat())
        demand = self.state.setdefault("demand", {})
        for r in self.by_type.get("source_version", []):
            p = r.get("payload") or {}
            if p.get("kind") == "demand" and p.get("version"):
                at = r.get("at") or ""
                demand[str(p["version"])] = min(demand.get(str(p["version"]), at), at)
        aliases = self.state.setdefault("aliases", {})
        for r in self.by_type.get("question_created", []):
            p = r.get("payload") or {}
            if p.get("kind") != "referral":
                continue
            chat = _digits(r.get("chat_id") or p.get("chat_id"))
            text = " ".join(str(x) for x in ((self.messages.get(p.get("message_id")) or {}).get("text"), p.get("summary")) if x)
            for a, b in _PHONE.findall(text):
                number = "91" + a + b
                if chat and number != chat and number not in aliases:
                    aliases[number] = self._root(chat)

    def _root(self, number: str) -> str:
        aliases, seen = self.state.get("aliases", {}), set()
        while number in aliases and number not in seen:
            seen.add(number)
            number = aliases[number]
        return number

    def trader_id(self, chat: str | None) -> str | None:
        """A stable ID for a trader: the same across a number they gave as theirs too (spec 5.1)."""
        if not chat:
            return None
        digits = _digits(chat)
        root = self._root(digits) if digits and not str(chat).startswith("group:") else str(chat)
        return "t" + hashlib.sha256(root.encode()).hexdigest()[:10]

    @staticmethod
    def _ident(v: dict) -> str:
        return f"{v['thread_id']}|{round(comparable_price(v['record']))}|{v['record'].get('gst_terms')}"

    @staticmethod
    def _trusted(rec: dict, state: dict | None) -> bool:
        """A trader's own price, like for like: price, grade and GST terms stated (or read off a picture), nothing in
        the configuration assumed, not NJT's own price. The one rule for every price statistic."""
        if comparable_price(rec) is None:
            return False
        src = field_sources(rec, state)
        return (not any(src.get(f) in ("assumed", "agent") for f in PRICE_FIELDS)
                and all(src.get(f) in TRUSTED for f in ("price", "condition", "gst_terms")))

    def _statuses_for(self, mid: str | None) -> dict[str, str]:
        return {**self.statuses.get(self.client_of.get(mid) or "", {}), **self.statuses.get(mid or "", {})}

    def day(self, day: date) -> dict[str, list[dict]]:
        on = lambda at: _ist_day(at) == day  # noqa: E731
        t = {"messages": self._messages(on), "offers": self._offers(on), "price_observations": self._observations(day),
             "negotiations": self._negotiations(day), "llm_usage": self._llm(on), "agent_timings": self._timings(on),
             "reply_timings": self._reply_timings(on),
             "pushes": self._pushes(on), "human_actions": self._human(on)}
        t["requirements"] = self._requirements(day)
        t["requirement_fill"] = self._fill(day, t["requirements"], on)
        t["traders_daily"] = self._traders(day, on, t)
        t["conversations"] = self._conversations(day, on, t)
        t["daily_metrics"] = [self._metrics(day, on, t)]
        for rows in t.values():
            for row in rows:
                if "chat_id" in row or "trader" in row:
                    row["trader_id"] = self.trader_id(row.get("chat_id") or row.get("trader"))
        return {name: t[name] for name in TABLES}

    def _first_reply(self, chat: str, after: str | None) -> float | None:
        """Seconds from a trader's message to the agent's next answer in the chat (a requirement message isn't one)."""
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
            st = self._statuses_for(mid)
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
        """A price a trader stated (the trust rule), once per thread, price and terms, on the day it was first stated
        (kept in the state, so a later week's run doesn't count it again)."""
        out, seen, firsts = [], set(), self.state.get("observations", {})
        for v in sorted(self.versions, key=lambda v: v["at"] or ""):
            rec, st = v["record"], v["state"]
            if not self._trusted(rec, st):
                continue
            ident = self._ident(v)
            if ident in seen or firsts.get(ident) != day.isoformat():
                continue
            seen.add(ident)
            price = comparable_price(rec)
            out.append({"key": config_key(rec), "comparable_price_inr": round(price, 2),
                        "their_price_inr": rec.get("their_price_inr"), "gst_terms": rec.get("gst_terms"),
                        "condition": rec.get("condition"), "qty": rec.get("qty"), "trader": v["chat_id"], "at": v["at"],
                        "source_kind": rec.get("attachment_kind") or "text", "our_counter_inr": st.get("last_counter"),
                        "target_inr": rec.get("target_inr"), "record_id": rec.get("record_id"),
                        "thread_id": v["thread_id"]})
        return out

    def _negotiations(self, day: date) -> list[dict]:
        """One row per thread, on the day it began (kept in the state), with everything known about it since. Prices
        under the trust rule; NJT's own price that the trader took is the agreed price."""
        out, starts = [], self.state.get("threads", {})
        for tid, vs in self.threads.items():
            if starts.get(tid) != day.isoformat():
                continue
            vs = sorted(vs, key=lambda v: v["at"] or "")
            offers = {v["offer_id"] for v in vs}
            replies = [r for r in self.replies.values() if offers & set(_list(r.get("offer_ids")))]
            prices = [v["record"].get("their_price_inr") for v in vs if self._trusted(v["record"], v["state"])]
            agreed = [v["record"].get("their_price_inr") for v in vs
                      if field_sources(v["record"], v["state"]).get("price") == "agent"]
            counters = sorted({v["state"].get("last_counter") for v in vs if v["state"].get("last_counter")}, reverse=True)
            ended = next((v for v in vs if v["status"] in ENDED), None)
            last = vs[-1]
            bought = self.buyer_status.get(tid)
            out.append({"thread_id": tid, "chat_id": last["chat_id"], "key": config_key(last["record"]),
                        "first_price_inr": prices[0] if prices else None, "final_price_inr": prices[-1] if prices else None,
                        "agreed_price_inr": agreed[-1] if agreed else None,
                        "trader_prices": len(set(prices)), "our_counters_inr": counters,
                        "counters": max((v["state"].get("counters") or 0) for v in vs),
                        "asks": sum(r.get("action") == "ask_missing" for r in replies),
                        "best_price_requests": sum(r.get("action") == "ask_best_price" for r in replies),
                        "price_first": any(v["state"].get("price_first") for v in vs),
                        "target_inr": last["record"].get("target_inr"), "started_at": vs[0]["at"],
                        "ended_at": ended["at"] if ended else None,
                        "hours": round(_seconds(vs[0]["at"], ended["at"]) / 3600, 2) if ended else None,
                        "status": last["status"], "outcome": last["record"].get("outcome"),
                        "lost_reason": last["record"].get("lost_reason"), "versions": len(vs),
                        "buyer_status": bought[0] if bought else None, "buyer_status_at": bought[1] if bought else None})
        return out

    def _requirements(self, day: date) -> list[dict]:
        """The To Purchase version in use that day, row by row."""
        if self.sources_root is None:
            return []
        end = datetime.combine(day + timedelta(days=1), time(0), IST).astimezone(timezone.utc).isoformat()
        end = end.replace("+00:00", "Z")
        versions = sorted((at, v) for v, at in self.state.get("demand", {}).items() if at and at < end)
        if not versions:
            return []
        version = versions[-1][1]
        folder = self.sources_root / "files" / "sources" / "demand" / version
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
                 "version": version} for r in demand.requirements]

    def _offered_at(self, rid: str, vs: list[tuple[str, dict]]) -> str | None:
        """When an offer item was made: its message's time (not when a run first read it)."""
        times = [_iso(rec.get("sent_at")) for _, rec in vs if rec.get("sent_at")] or [a for a, _ in vs if a]
        return min(times) if times else None

    def _fill(self, day: date, requirements: list[dict], on) -> list[dict]:
        latest = {rid: max(vs, key=lambda x: x[0] or "")[1] for rid, vs in self.records.items() if vs}
        by_req: dict[str, list[dict]] = defaultdict(list)
        for rid, rec in latest.items():
            for req in _list(rec.get("requirement_ids")):
                by_req[str(req)].append({**rec, "_first": self._offered_at(rid, self.records[rid])})
        ids = [r["req_id"] for r in requirements] or sorted(by_req)
        out = []
        for req in ids:
            recs = [r for r in by_req.get(str(req), []) if r.get("item_index") is not None]
            today = [r for r in recs if on(r["_first"])]
            priced = [r for r in today if self._trusted(r, self.state_of_record.get(r.get("record_id")))]
            ratios = [r["ratio"] for r in priced if r.get("ratio")]
            out.append({"date": day.isoformat(), "req_id": req, "offers": len(today),
                        "units": sum(r.get("qty") or 0 for r in today),
                        "best_ratio": round(min(ratios), 4) if ratios else None,
                        "best_price_inr": min((comparable_price(r) for r in priced), default=None),
                        "first_offer_at": min((r["_first"] for r in recs if r["_first"]), default=None),
                        "winning_units": sum(r.get("qty") or 0 for r in recs if r.get("tab") == "Winning")})
        return out

    def _pushes(self, on) -> list[dict]:
        out = []
        for p in self.pushes.values():
            if not on(p.get("created_at") or p.get("planned_at")):
                continue
            st = {**self.statuses.get(p.get("push_id") or "", {}), **self.statuses.get(p.get("provider_message_id") or "", {})}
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
        out, seen = [], set()
        for r in self.by_type.get("buyer_edit", []):
            if not on(r.get("at")):
                continue
            p = r.get("payload") or {}
            same = (p.get("tab"), p.get("row"), p.get("column"), json.dumps(p.get("new"), default=str))
            if same in seen:  # two processes saw the same edit
                continue
            seen.add(same)
            reply = self.replies.get(p.get("row")) if p.get("tab") == "Approve Replies" else None
            chat = (reply or {}).get("chat_id") or self.chat_of_offer.get(p.get("row"))
            kind = {"approve": "approval", "edited_text": "edit"}.get(p.get("column"), "note" if p.get("column") == "notes"
                                                                       else "status" if p.get("column") else "row")
            out.append({"at": r.get("at"), "kind": kind, "tab": p.get("tab"), "row_key": p.get("row"),
                        "column_name": p.get("column"), "chat_id": chat,
                        "who": p.get("new") if p.get("column") in ("buyer", "assigned_buyer") else None,
                        "seconds_after_draft": _seconds(reply.get("drafted_at"), r.get("at")) if reply else None})
        for kind in ("takeover", "release"):
            for r in self.by_type.get(kind, []):
                if on(r.get("at")):
                    out.append({"at": r.get("at"), "kind": kind, "chat_id": r.get("chat_id")})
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
        quiet = {(r.get("chat_id"), _iso((r.get("payload") or {}).get("last_inbound_at"))):
                 (r.get("metrics") or {}).get("waited_seconds") for r in self.by_type.get("quiet_over", [])}
        out = []
        for r in self.by_type.get("message_handled", []):
            if not on(r.get("at")):
                continue
            mid, m = r.get("message_id"), self.messages.get(r.get("message_id")) or {}
            sent = _iso(m.get("sent_at"))
            out.append({"message_id": mid, "chat_id": r.get("chat_id"), "at": r.get("at"),
                        "handled_seconds": (r.get("metrics") or {}).get("seconds"), "llm_seconds": round(llm[mid], 2),
                        "quiet_waited_seconds": quiet.get((r.get("chat_id"), sent)),
                        "first_reply_seconds": self._first_reply(r.get("chat_id"), sent)})
        return out

    def _reply_timings(self, on) -> list[dict]:
        """DEC-222 (4): each message the agent sent, from the trader's message it answers to its send, and why it
        waited (the agent's reply_timing records, from 30 Nov)."""
        out = []
        for r in self.by_type.get("reply_timing", []):
            if not on(r.get("at")):
                continue
            p, m = r.get("payload") or {}, r.get("metrics") or {}
            out.append({"reply_id": r.get("reply_id"), "chat_id": r.get("chat_id"), "at": r.get("at"),
                        "action": p.get("action"), "mode": p.get("mode"), "trader_at": _iso(p.get("trader_at")),
                        "made_at": _iso(p.get("made_at")), "waited_for": p.get("waited_for"), "held": p.get("held") or [],
                        "reply_seconds": m.get("reply_seconds"), "made_seconds": m.get("made_seconds"),
                        "sent_after_made_seconds": m.get("sent_after_made_seconds"), "attempts": m.get("attempts")})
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
            rec = max(vs, key=lambda x: x[0] or "")[1]
            if rec.get("item_index") is not None and on(self._offered_at(rid, vs)):
                offers[rec.get("chat_id")].append(rec)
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
        touched = {h["chat_id"] for h in t["human_actions"] if h.get("chat_id") and h["kind"] != "release"}
        takeovers = Counter(h["chat_id"] for h in t["human_actions"] if h["kind"] == "takeover")
        chats = {m["chat_id"] for m in t["messages"]} | set(stats)
        return [{"date": day.isoformat(), "chat_id": chat, "agent_only": chat not in touched and not stats[chat]["for_a_buyer"],
                 "question_rounds": stats[chat]["question_rounds"], "re_asks": stats[chat]["re_asks"],
                 "escalations": stats[chat]["escalations"], "takeovers": takeovers[chat],
                 "drafts_for_a_buyer": stats[chat]["for_a_buyer"]} for chat in sorted(chats, key=str) if chat]

    def _metrics(self, day: date, on, t: dict) -> dict:
        inbound = [m for m in t["messages"] if m["direction"] == "inbound" and m["sender_role"] in (None, "trader", "unknown")]
        covered = {rec.get("message_id") for vs in self.records.values() for _, rec in vs}
        convs = t["conversations"]
        ended = Counter(n["status"] for n in t["negotiations"])
        bought = {(r.get("payload") or {}).get("row") for r in self.by_type.get("buyer_edit", [])
                  if on(r.get("at")) and (r.get("payload") or {}).get("tab") == "Winning"
                  and (r.get("payload") or {}).get("column") == "status"
                  and str((r.get("payload") or {}).get("new") or "").strip().lower() == "bought"}
        return {"date": day.isoformat(), "messages_in": len(inbound),
                "messages_out": sum(m["direction"] == "outbound" for m in t["messages"]),
                "traders_active": len({m["chat_id"] for m in inbound}),
                "coverage": round(sum(m["message_id"] in covered for m in inbound) / len(inbound), 4) if inbound else None,
                "offers_new": len(t["negotiations"]), "offer_versions": len(t["offers"]),
                "offers_priced": sum(o["target_inr"] is not None for o in t["offers"]),
                "winning": ended["winning_pending_confirmation"], "lost": ended["lost"],
                "escalated": ended["escalated"] + ended["human_handling"], "bought": len(bought),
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
                     "hours": _D, "status": _S, "outcome": _S, "lost_reason": _S, "versions": _I,
                     "agreed_price_inr": _D, "buyer_status": _S, "buyer_status_at": _S},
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
                      "first_reply_seconds": _D, "quiet_waited_seconds": _D},
    "reply_timings": {"reply_id": _S, "chat_id": _S, "at": _S, "action": _S, "mode": _S, "trader_at": _S,
                      "made_at": _S, "waited_for": _S, "held": "array<string>", "reply_seconds": _D,
                      "made_seconds": _D, "sent_after_made_seconds": _D, "attempts": _I},
    "daily_metrics": {"messages_in": _I, "messages_out": _I, "traders_active": _I, "coverage": _D, "offers_new": _I,
                      "offer_versions": _I, "offers_priced": _I, "winning": _I, "lost": _I, "escalated": _I, "bought": _I,
                      "price_observations": _I, "agent_only_share": _D, "approvals": _I, "edits": _I, "takeovers": _I,
                      "llm_calls": _I, "llm_cost_usd": _D, "pushes_sent": _I, "median_first_reply_seconds": _D},
}
for _cols in SCHEMA.values():  # a stable trader ID beside every chat (spec 5.1)
    if "chat_id" in _cols or "trader" in _cols:
        _cols["trader_id"] = _S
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
    """Shape and write each day; the rows per table. What the run learns (threads' and prices' first days, To Purchase
    versions, linked numbers) is kept in shaped/state.json for the next run."""
    state_path = root / "shaped" / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    except ValueError:
        state = {}  # rebuilt from what this run reads
    shaper = _Shaper(load(capture_files(root, min(days))), root, state)
    done = {}
    for d in days:
        tables = shaper.day(d)
        write_shaped(tables, d, root)
        done[d] = {k: len(v) for k, v in tables.items()}
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temp = state_path.with_name(f"state.{os.getpid()}.tmp")
    temp.write_text(json.dumps(shaper.state, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, state_path)
    return done


def nightly_days(settings, now: datetime | None = None) -> list[date]:
    """The days a nightly run re-shapes: the last capture.reshape_days, up to yesterday (India time)."""
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    return [local.date() - timedelta(days=n) for n in range(int((settings.capture or {}).get("reshape_days") or 7), 0, -1)]


def nightly(settings, now: datetime | None = None, root: Path | None = None) -> bool:
    """From serve's capture thread: at capture.shape_at (India time), the night's shaping in a process of its own (low
    priority on Linux), so its reading never weighs on the agent. Once a day; a failed run is tried again an hour
    later, at most three times that day. True when a run started. Never raises."""
    try:
        cfg = settings.capture or {}
        root = root or ROOT / str(cfg.get("dir") or "data/capture")
        now = now or datetime.now(timezone.utc)
        local = now.astimezone(IST)
        hh, mm = (int(x) for x in str(cfg.get("shape_at") or "02:00").split(":"))
        if local.time() < time(hh, mm):
            return False
        marker = root / "shaped" / ".last_run.json"
        try:
            last = json.loads(marker.read_text(encoding="utf-8")) if marker.exists() else {}
        except ValueError:
            last = {}
        today = local.date().isoformat()
        if last.get("date") == today and (last.get("ok") or last.get("attempts", 0) >= 3
                                          or now - datetime.fromisoformat(last["at"]) < timedelta(hours=1)):
            return False
        attempts = last.get("attempts", 0) + 1 if last.get("date") == today else 1
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"date": today, "attempts": attempts, "at": now.isoformat(), "ok": False}),
                          encoding="utf-8")
        cmd = [sys.executable, "-m", "purchase_agent.njt.shaping", "--nightly", "--root", str(root)]
        if os.name == "posix" and shutil.which("nice"):
            cmd = ["nice", "-n", "10", *cmd]
        try:
            ok = subprocess.run(cmd, cwd=str(ROOT), timeout=3 * 3600).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        marker.write_text(json.dumps({"date": today, "attempts": attempts, "at": now.isoformat(), "ok": ok}),
                          encoding="utf-8")
        print(f"shaping: the night's tables {'written' if ok else f'failed (attempt {attempts} of 3)'}", flush=True)
        if not ok:
            from purchase_agent.core import capture
            capture.record("error", payload={"where": "shaping", "error": f"the night's run failed (attempt {attempts})"})
        return True
    except Exception as e:
        print(f"shaping: couldn't start ({type(e).__name__}: {str(e)[:200]}); tried again at the next run", flush=True)
        return False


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


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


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
    p.add_argument("--nightly", action="store_true", help="the night's run: the last capture.reshape_days days")
    p.add_argument("--root", type=Path, help="the capture folder (default: capture.dir)")
    p.add_argument("--sql", choices=("athena", "duckdb"), help="print the tables' definitions instead")
    args = p.parse_args()
    if args.sql:
        print(athena_sql() if args.sql == "athena" else duckdb_sql())
        return
    s = get_settings()
    root = args.root or ROOT / str((s.capture or {}).get("dir") or "data/capture")
    if args.nightly:
        days = nightly_days(s)
    elif args.date:
        last = date.fromisoformat(args.date)
        days = [last - timedelta(days=n) for n in range(args.days - 1, -1, -1)]
    else:
        p.error("--date or --nightly is required")
    for d, counts in shape(days, root).items():
        print(f"{d}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
