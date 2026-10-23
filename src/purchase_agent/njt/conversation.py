"""The conversation layer (spec §10, §9's after-counter rules; milestone B2): what the agent says, when, and what
the trader's answer does to the offer.

Offers. Each offer item is an offer; its versions form a thread, one sheet row per offer updated in place
(spec §14; records carry thread_id). A trader's answer or revision is extracted as the whole item again
(prompt extract_v4), so it becomes the thread's new version. It links through WhatsApp's reply context, else
to the chat's one open offer unless it names another model, else to the open offer whose model it names; items
of one message never link to each other. When that can't be told it escalates (spec §6.2). A Winning offer
stays Winning: a later answer only adds its details (DEC-041). A version of an offer a person handles stays
theirs.

When. Nothing goes out in a chat until the trader has been silent for conversation.quiet_window_seconds
(DEC-018). An open ask, Grade A check or draft holds the chat (one question at a time); a counter waiting for
an answer doesn't hold new offers back. A draft holds until it is sent, cancelled (the trader wrote again, or a
person took over) or expires when the 24-hour window closes (an open offer then escalates). Nothing is drafted
for someone the guardrails would never let it reach. An echo hands the chat to the buyer for
guardrails.takeover_pause_hours: drafts cancelled, open offers human_handling.

What, in order (DEC-034, DEC-025, DEC-026, DEC-027):
1. ask a missing detail: one question per message (screen size and touch together when both are missing),
   deal-breakers first (decide.ask_order), one question covering every offer that lacks it, each asked once;
2. counter an above-band offer at target, never above the walk-away, at most negotiation.max_agent_messages
   counters (asks don't count; then it escalates, DEC-025), never for a lot;
3. for Grade A offers, DEC-027's three checks, one per message.
Before the counter, "how many pcs?" for an offer without a quantity (decide.ask_quantity, DEC-056): any reply
settles it, as a check's does, so it never holds the offer back. An offer missing something the agent can't ask escalates. An ask the reply doesn't answer, or no reply in
decide.ask_timeout_hours → unclear_after_ask (Escalations). After a counter: an acceptance or decline tied to
it (reply context, or the one counter message waiting) → Winning at our counter, or Lost (trader_declined); one
that can't be tied escalates; a revision → its own outcome; no reply in decide.lost_after_hours → Lost
(no_reply). A message that wasn't delivered escalates its open offers.

How it reads (DEC-056): in the trader's language (English, or Hinglish when their newest message is; the Traders
tab's language column or conversation.reply_language can fix it), quoting the trader's own message when it is about
one of their messages. An offer, list or photo that goes to a person, an acceptance of our counter and a decline get
a short holding or closing reply (never a price, nothing that commits NJT); holding replies go at most once a day per
chat, with a question's.

How a message goes: config autonomy per action: auto (sent now), approve (a draft in Pending Replies, sent when
a buyer ticks approve; edits allowed and checked), suggest (a draft the buyer sends from the app), off. A stock
list's items (B4) are suggest only, asked after the chat's other offers, and never take an answer or revision: a
buyer handles the list (DEC-026). Every send passes njt/guardrails.py and is claimed in the outbox first, under our own
message id: one run sends it, once. A send Infobip refuses is tried again (conversation.send_retries); one
whose answer never came is left "unconfirmed" for a person, never resent blindly.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta

import httpx

from purchase_agent.config import Settings, get_secrets
from purchase_agent.core.channel.base import Channel
from purchase_agent.core.message import Message
from purchase_agent.core.store import Store
from purchase_agent.njt import guardrails, replies
from purchase_agent.njt.decide import ESCALATIONS, LOST, OFFERS_LOG, WINNING

OPEN, WINNING_PENDING, LOST_STATUS, ESCALATED, HUMAN, SUPERSEDED, CLOSED = (
    "open", "winning_pending_confirmation", "lost", "escalated", "human_handling", "superseded", "closed")
ACTIVE = (OPEN, WINNING_PENDING)
LINKABLE = (*ACTIVE, HUMAN)
EVERY = (OPEN, WINNING_PENDING, LOST_STATUS, ESCALATED, HUMAN, SUPERSEDED, CLOSED)
EVERY_SEND = ("waiting", "failed", "blocked", "suggested", "sending", "sent", "unconfirmed", "undelivered")
UNSENT = ("waiting", "failed", "blocked", "suggested")  # not sent yet: approved, retried, or waiting for a person
STUCK = ("sending", "unconfirmed")  # a send whose result isn't known: never resent automatically
UNDELIVERED = {"undeliverable", "rejected", "expired"}  # Infobip's delivery groups for a message that didn't arrive
LINKED_INTENTS = {"details_answer", "price_revision"}
DOCUMENTS = {"pdf", "spreadsheet"}
NOT_BUILT = ("acknowledge", "not_needed")  # spec §10's optional replies: off by default, not built
LIST_ASKS = {"requirements", "quantity_needed"}  # answered with the requirement list (njt/pushes.py sends it)
PERSON_ASKS = {"payment_pickup_po", "photos_inspection"}  # only a person answers: a holding reply, and Needs Reply
HOLDS = ("escalation_hold", "offer_hold")  # holding replies: at most one per chat in conversation.hold_every_hours
LANGUAGES = {"english": "en", "hinglish": "hi"}


def _missing(record: dict) -> set[str]:
    return {f.strip() for f in (record.get("missing") or "").split(",") if f.strip()}


def _keep(row: dict, new: str) -> str:
    """A draft's new detail, keeping why it needed a buyer (approval needed: …) or what it answers (answers: …)."""
    old = row.get("detail") or ""
    kept = old.split(" | ")[0] if old.startswith(("approval needed", "answers:")) else ""
    return " | ".join(filter(None, [kept, new]))


def _listed(o: dict) -> bool:
    """An item read from a stock list (a PDF or spreadsheet, B4)."""
    return o["record"].get("attachment_kind") in DOCUMENTS


def _with_flag(flags: str | None, flag: str) -> str:
    return ", ".join(dict.fromkeys([*filter(None, (f.strip() for f in (flags or "").split(","))), flag]))


def _tokens(record: dict) -> set[str]:
    """The words of an item's name that tell items apart: model numbers (5490, 840, g5, t480), not the processor
    (i5, 8th), RAM or storage (8, 256)."""
    return {w for w in re.findall(r"[a-z0-9]+", replies.label(record).lower()) if any(c.isdigit() for c in w)
            and not re.fullmatch(r"i\d|\d{1,3}|\d+(st|nd|rd|th)|\d+(gb|tb)", w)}


def mode(s: Settings, action: str) -> str:
    """An action's autonomy mode. YAML reads a bare `off` as false, so false and missing both mean off;
    Grade A checks follow ask_missing unless set themselves."""
    value = s.autonomy.get(action, s.autonomy.get("ask_missing") if action == "grade_a_check" else None)
    return "off" if value in (None, False, "off") else str(value)


def status_for(record: dict) -> str:
    if record.get("tab") == WINNING:
        return WINNING_PENDING
    if record.get("tab") == ESCALATIONS:
        return ESCALATED
    return OPEN if record.get("outcome") in ("incomplete", "above_band") else CLOSED


def new_state() -> dict:
    return {"asked": [], "waiting": None, "field": None, "since": None, "reply_id": None, "pending": None,
            "counters": 0, "last_counter": None, "walk_away": None}


class Conversation:
    def __init__(self, s: Settings, store: Store, channel: Channel) -> None:
        on = [a for a in NOT_BUILT if mode(s, a) != "off"] + (["not_in_demand_reply"]
                                                                             if s.decide.get("not_in_demand_reply") else [])
        if on:
            raise SystemExit(f"{', '.join(on)}: switched on in config, but not built yet (spec §10's optional replies)")
        self.s, self.store, self.ch = s, store, channel
        self.traders: dict[str, dict] = {}  # the Traders tab by phone digits (the job sets it each run)
        self.sending_enabled = False  # the Control tab's sending_enabled; False without a sheet (fail safe)
        self.sheet_read = False  # the job read the Control and Traders tabs this run
        self.changed: dict[str, dict] = {}  # records to save and write to the sheet, by record id
        self.drafter = None  # (message, context) → a DraftReply, or None: set by the jobs (an LLM call, DEC-046)
        self.counts: dict[str, int] = {}
        ask_order = s.decide["ask_order"]
        self.pairs = {f: "+".join(group) for group in s.decide.get("ask_together") or [] for f in group}
        self.asks = [f for f in ask_order if f in replies.QUESTIONS]
        self.checks = [f.removesuffix("_raw") for f in ask_order if f.removesuffix("_raw") in replies.CHECKS]

    def _count(self, what: str) -> None:
        self.counts[what] = self.counts.get(what, 0) + 1

    def _record(self, offer: dict, **changes) -> dict:
        offer["record"] = {**offer["record"], **changes}
        self.changed[offer["record"]["record_id"]] = offer["record"]
        return offer["record"]

    def _save(self, offer: dict, status: str | None = None, **state) -> None:
        offer["state"] = {**offer["state"], **state}
        if status:
            offer["status"] = status
            self._record(offer, offer_status=status)
        self.store.save_offer(offer["offer_id"], offer["chat_id"], offer["thread_id"], offer["status"],
                              offer["record"], offer["state"])

    def _context(self, chat: str, now: datetime) -> guardrails.Context:
        g, c = self.s.guardrails, self.s.channel
        last, until = self.store.last_inbound_at(chat), self.store.takeover_until(chat)
        return guardrails.Context(
            now=now, kill_env=get_secrets().agent_sending_enabled, kill_sheet=self.sending_enabled,
            live_sending=bool(c["live_sending"]), allowed={guardrails._digits(n) for n in c.get("allowed_test_recipients") or []},
            staff={guardrails._digits(n) for n in c.get("njt_staff_numbers") or []}, trader=self.traders.get(chat),
            pilot_only=bool(c.get("pilot_traders_only")), takeover_until=datetime.fromisoformat(until) if until else None,
            last_inbound_at=datetime.fromisoformat(last) if last else None, window_hours=self.s.conversation["window_hours"],
            confirmation=g["subject_to_confirmation_text"], banned=g["banned_phrases"],
            llm_banned=g.get("llm_reply_banned") or [])

    # --- inbound ---------------------------------------------------------------------------------------

    def take(self, m: Message, records: list[dict]) -> list[dict]:
        """A trader message's records, each offer item filed in its thread. Returns the records as saved."""
        self._cancel(m.chat_id, "the trader wrote again")
        # A stock list's items never take an answer or revision: a buyer handles the list (DEC-026, DEC-043)
        pool = [o for o in self.store.offers(m.chat_id, LINKABLE) if o["record"]["message_id"] != m.message_id
                and not _listed(o)]
        out = []
        for r in records:
            if r.get("item_index") is None:
                out.append(r)
                continue
            prev = self._link(r, m, pool) if pool and r.get("intent") in LINKED_INTENTS else None
            if prev == "ambiguous":
                r = {**r, "outcome": "needs_human", "tab": ESCALATIONS, "flags": _with_flag(r.get("flags"), "link_ambiguous"),
                     "reason": "an answer or revision that could belong to more than one open offer"}
                prev = None
            if prev:
                pool.remove(prev)  # this message's other items can't link to it again
            if prev and prev["status"] == WINNING_PENDING:  # Winning stays Winning: the answer only adds details
                self._record(prev, **{k: r[k] for k in replies.CHECKS if r.get(k)})
                self._save(prev)
                out.append({**r, "outcome": "details_added", "tab": OFFERS_LOG, "offer_status": "added_to_winning_offer",
                             "reason": f"details for a Winning offer ({prev['thread_id']})"})
                continue
            if prev:
                self._save(prev, SUPERSEDED)
            status = HUMAN if prev and prev["status"] == HUMAN else status_for(r)
            thread = prev["thread_id"] if prev else r["record_id"]
            offer = {"offer_id": r["record_id"], "chat_id": m.chat_id, "thread_id": thread, "status": "",
                     "record": {**r, "thread_id": thread}, "state": dict(prev["state"]) if prev else new_state()}
            self._save(offer, status, **({} if status in ACTIVE else {"waiting": None}))  # an ended thread waits on nothing
            out.append(offer["record"])
        asks = next((r["asks"] for r in records if r.get("asks")), [])  # questions for NJT: answered after the quiet window
        until = self.store.takeover_until(m.chat_id) or self.store.takeover_until("*")
        if not (until and datetime.fromisoformat(until) > m.sent_at) and (
                m.attachment_kind in DOCUMENTS or any(r.get("tab") == ESCALATIONS for r in out)):
            self.store.set_hold_for(m.chat_id, m.message_id)  # "noted, will check": after the quiet window (step)
        for a in asks:
            if until and datetime.fromisoformat(until) > m.sent_at:  # a person is in the chat: theirs to answer
                self.store.add_ask(m.message_id, m.chat_id, a["kind"], a.get("summary") or "", m.sent_at.isoformat(),
                                   status="needs_reply", action="a person is handling this chat")
            else:
                self.store.add_ask(m.message_id, m.chat_id, a["kind"], a.get("summary") or "", m.sent_at.isoformat())
        return out

    def _link(self, r: dict, m: Message, pool: list[dict]) -> dict | str | None:
        if m.reply_to:  # quoting our ask or counter, or one of the trader's own offer messages
            quoted = {t for row in self.store.outgoing(("sent",), m.chat_id) if row["provider_message_id"] == m.reply_to
                      for t in row["offer_ids"]}
            quoted |= {o["thread_id"] for o in self.store.offers(m.chat_id, EVERY) if o["record"]["message_id"] == m.reply_to}
            if quoted:
                hit = [o for o in pool if o["thread_id"] in quoted]
                if not hit:
                    return None  # it quotes an offer that has ended: a new offer
                if len(hit) == 1:
                    return hit[0]
                pool = hit
        words = _tokens(r)
        if len(pool) == 1:
            theirs = _tokens(pool[0]["record"])
            return None if words and theirs and not words & theirs else pool[0]  # another model: a new offer
        scored = sorted(((len(words & _tokens(o["record"])), o) for o in pool), key=lambda x: -x[0])
        if scored[0][0] and scored[0][0] > scored[1][0]:
            return scored[0][1]
        return "ambiguous"

    def on_echo(self, m: Message, now: datetime) -> None:
        """A buyer wrote from the Business app: the chat is theirs for a while (spec §10, takeover)."""
        chat = m.chat_id or ("*" if self.s.conversation["unknown_echo"] == "pause_all" else "")
        if not chat:
            return
        self.store.set_takeover(chat, (now + timedelta(hours=self.s.guardrails["takeover_pause_hours"])).isoformat())
        for c in [chat] if chat != "*" else list(self.store.holds_due()):
            self.store.set_hold_for(c, None)  # the buyer answers instead
        self._cancel(None if chat == "*" else chat, "a person took over the chat", everything=True)
        for offer in self.store.offers(None if chat == "*" else chat, ACTIVE):
            self._save(offer, HUMAN)
        for a in self.store.asks(None if chat == "*" else chat, ("open", "replying", "needs_reply")):
            if chat == "*":  # an echo whose chat can't be told: no chat is known to be answered
                self.store.update_ask(a["ask_id"], status="needs_reply", action="every chat paused: a buyer wrote somewhere")
            else:
                self.store.update_ask(a["ask_id"], status="buyer_replied", action="a buyer replied")
        self._count("takeovers")

    def on_status(self, message_id: str, status: str, error: str | None, now: datetime) -> None:
        """A delivery report on a message we sent (by Infobip's id, or our own client id)."""
        row = self.store.outgoing_by_id(message_id)
        if not row:
            return
        if row["status"] == "unconfirmed" and status not in UNDELIVERED:  # it did go: finish what the send started
            self._sent(row, row["edited_text"] or row["text"], message_id, now)
        elif status in UNDELIVERED and row["status"] == "sent":
            self.store.update_outgoing(row["reply_id"], status="undelivered", detail=f"not delivered: {error or status}")
            for o in self.store.offers(row["chat_id"], ACTIVE):
                if o["state"]["reply_id"] == row["reply_id"] and o["status"] == OPEN:
                    self._escalate(o, "needs_human", f"the agent's {row['action']} wasn't delivered ({error or status})")

    def _cancel(self, chat_id: str | None, why: str, everything: bool = False) -> None:
        """Cancel unsent drafts about offers: what they said may be out of date. Replies about no offer (the
        requirement list, an opt-out confirmation) still go, unless a person took over: then nothing does."""
        for row in self.store.outgoing(UNSENT, chat_id):
            if not row["offer_ids"] and not everything:
                continue
            self.store.update_outgoing(row["reply_id"], status="cancelled", detail=why)
            self._release(row)

    def _release(self, row: dict) -> list[dict]:
        """The offers a reply held, freed: nothing of it reached the trader."""
        held = [o for o in self.store.offers(row["chat_id"], ACTIVE) if o["state"]["reply_id"] == row["reply_id"]
                and o["state"]["waiting"] == "draft"]
        for o in held:
            self._save(o, waiting=None, reply_id=None, pending=None)
        return held

    # --- each run --------------------------------------------------------------------------------------

    def step(self, now: datetime) -> None:
        """For each chat past its quiet window: answer what the trader asked, settle what its offers waited on, then
        send the next message."""
        quiet = timedelta(seconds=self.s.conversation["quiet_window_seconds"])
        self._replies_in_flight(now)
        open_asks = {a["chat_id"] for a in self.store.asks(None, ("open",))}
        holds = self.store.holds_due()
        for chat in sorted(set(self.store.chats_with_offers(ACTIVE)) | open_asks | set(holds)):
            until = self.store.takeover_until(chat)
            if until and datetime.fromisoformat(until) > now:
                continue
            last = self.store.last_inbound_at(chat)
            if last and now - datetime.fromisoformat(last) < quiet:
                continue
            if chat in holds:  # an offer, list or photo went to a person: "noted, will check"
                held = self.store.get_message(holds[chat])
                if held and held.attachment_kind in DOCUMENTS:  # a list's replies are suggestions (spec §10)
                    self._hold(chat, now, holds[chat], "offer_hold", replies.LIST_HOLD, mode(self.s, "document_items"))
                else:
                    self._hold(chat, now, holds[chat], "offer_hold", replies.OFFER_HOLD)
                self.store.set_hold_for(chat, None)
            if chat in open_asks and self._asks(chat, now):
                continue  # the agent asked for their best price: that answer comes first
            self._answers_to_counters(chat, now)
            holding = False
            for o in self.store.offers(chat, ACTIVE):
                if self._settle(o, now) and o["state"]["waiting"] in ("ask", "check", "draft"):
                    holding = True  # one question at a time; a counter doesn't hold new offers back
            if not holding:
                self._next(chat, [o for o in self.store.offers(chat, ACTIVE) if not o["state"]["waiting"]], now)

    def _answers_to_counters(self, chat: str, now: datetime) -> None:
        """Acceptances and declines, tied to the counter they answer (spec §6.2)."""
        for msg in self.store.inbound_since(chat, min((o["state"]["since"] for o in self.store.offers(chat, ACTIVE)
                                                       if o["state"]["waiting"] == "counter"), default="9999")):
            intents = {r.get("intent") for r in self.store.records_for(msg.message_id)}
            kind = "acceptance" if "acceptance" in intents else "decline" if "decline" in intents else None
            waiting = [o for o in self.store.offers(chat, (OPEN,)) if o["state"]["waiting"] == "counter"
                       and o["state"]["since"] < msg.sent_at.isoformat()]
            if not kind or not waiting:
                continue
            quoted = self.store.outgoing_by_id(msg.reply_to) if msg.reply_to else None
            targets = [o for o in waiting if quoted and o["state"]["reply_id"] == quoted["reply_id"]]
            if not targets and len({o["state"]["reply_id"] for o in waiting}) == 1:
                targets = waiting  # the one counter message waiting (it may cover several items)
            if not targets:
                for o in waiting:
                    self._escalate(o, "needs_human", f"an {kind} that could answer more than one of the agent's counters")
                continue
            for o in targets:
                self._accept(o) if kind == "acceptance" else self._lose(o, "trader_declined")
            action, texts = ("accepted_reply", replies.ACCEPTED) if kind == "acceptance" else ("declined_reply", replies.DECLINED)
            self._out(chat, [], action, None, replies.pick(texts, self.lang(chat, now), self._seed(chat)), now,
                      reply_to=msg.message_id)

    def _settle(self, o: dict, now: datetime) -> bool:
        """Resolve what an offer waited on. True while it still waits."""
        st, d = o["state"], self.s.decide
        if not st["waiting"]:
            return False
        if st["waiting"] == "draft":
            return True
        since = datetime.fromisoformat(st["since"])
        newer = datetime.fromisoformat(o["record"]["sent_at"]) > since  # a version that arrived after our message
        answered = newer or bool(self.store.inbound_since(o["chat_id"], st["since"]))
        hours = (now - since).total_seconds() / 3600
        if st["waiting"] == "ask":
            if newer and not set(st["field"].split("+")) & _missing(o["record"]):
                self._save(o, waiting=None)
                return False
            if answered or hours > d["ask_timeout_hours"]:
                self._escalate(o, "unclear_after_ask", f"asked for {st['field'].replace('+', ' and ')}: "
                                                       + ("the reply didn't answer it" if answered else "no reply"))
                return False
            return True
        if st["waiting"] == "check":  # any reply settles a Grade A check; the answer is in the Offers Log
            if answered or hours > d["ask_timeout_hours"]:
                self._save(o, waiting=None)
                return False
            return True
        if newer:  # a revised version after our counter: its own outcome decides (_next)
            self._save(o, waiting=None)
            return False
        if hours > d["lost_after_hours"]:
            self._lose(o, "no_reply")
            return False
        return True

    def _escalate(self, o: dict, outcome: str, reason: str) -> None:
        self._record(o, outcome=outcome, tab=ESCALATIONS, reason=reason)
        self._save(o, ESCALATED, waiting=None)
        self._count(outcome)

    def _accept(self, o: dict) -> None:
        price, r = o["state"]["last_counter"], o["record"]
        divisor = self.s.pricing.gst_compare_divisors.get(r.get("gst_terms") or "unknown", 1.0)
        ratio = price / divisor / r["target_inr"] if price and r.get("target_inr") else r.get("ratio")
        self._record(o, outcome="accepted_counter", tab=WINNING, their_price_inr=price, ratio=ratio,
                     flags=_with_flag(r.get("flags"), "accepted_our_counter"))
        self._save(o, WINNING_PENDING, waiting=None)
        self._count("accepted our counter")

    def _lose(self, o: dict, reason: str) -> None:
        self._record(o, outcome="lost", tab=LOST, lost_reason=reason, last_counter_inr=o["state"]["last_counter"])
        self._save(o, LOST_STATUS, waiting=None)
        self._count(f"lost: {reason}")

    def _next(self, chat: str, free: list[dict], now: datetime) -> None:
        """The next message for offers not waiting on anything: an ask, else counters, else a Grade A check."""
        open_ = [o for o in free if o["status"] == OPEN]
        unasked = set()
        for field in self.asks:  # 1. a missing detail, deal-breakers first
            groups: dict[tuple[str, bool], list[dict]] = {}
            for o in open_:
                key = self._ask_key(field, _missing(o["record"]))
                if key and key not in o["state"]["asked"]:
                    groups.setdefault((key, _listed(o)), []).append(o)
            # a stock list's items get their own question, after the chat's other offers: theirs is only a suggestion
            for (key, _), lacking in sorted(groups.items(), key=lambda g: g[0][1]):
                unasked.update(o["offer_id"] for o in lacking)
                if self._out(chat, lacking, "ask_missing", ("ask", key, None),
                             replies.ask(key, [o["record"] for o in lacking], self.lang(chat, now), self._seed(chat)), now):
                    return
            if groups:
                break  # this ask couldn't go: don't skip to later questions
        asks_off = mode(self.s, "ask_missing") == "off"
        for o in [o for o in open_ if o["record"].get("outcome") == "incomplete" and (asks_off or o["offer_id"] not in unasked)]:
            why = "the agent doesn't ask (autonomy.ask_missing off)" if asks_off else "the agent has no question left for it"
            self._escalate(o, "needs_human", f"missing {o['record'].get('missing')}: {why}")
        if self.s.decide.get("ask_quantity"):  # DEC-056: before a counter; any reply settles it (a check, not an ask)
            for listed in (False, True):
                lacking = [o for o in free if o["status"] in ACTIVE and not o["record"].get("qty")
                           and "qty" not in o["state"]["asked"] and _listed(o) == listed]
                if lacking and self._out(chat, lacking, "ask_missing", ("check", "qty", None),
                                         replies.ask("qty", [o["record"] for o in lacking], self.lang(chat, now),
                                                     self._seed(chat)), now):
                    return
        cap = self.s.negotiation["max_agent_messages"]  # 2. counters at target
        above = [o for o in open_ if o["record"].get("outcome") == "above_band" and o["status"] == OPEN and not self._lot(o)]
        for o in [o for o in above if o["state"]["counters"] >= cap]:
            self._escalate(o, "needs_human", f"{cap} counters and still above the band (DEC-025)")
        lines = [(o, p) for o in above if o["state"]["counters"] < cap and (p := self._prices(o))]
        how, why = mode(self.s, "counter_at_target"), None
        if lines and how in ("approve", "auto"):  # DEC-046: on its own only when every gate holds, whatever the mode
            gates = list(dict.fromkeys(w for o, _ in lines for w in guardrails.counter_gates(
                o["record"], o["state"]["counters"], self.traders.get(chat), self.s)))
            how, why = ("approve", "approval needed: " + "; ".join(gates)) if gates else ("auto", None)
        if lines and self._out(chat, [o for o, _ in lines], "counter_at_target", None,
                               replies.counter([(o["record"], p[0]) for o, p in lines], self.s.guardrails["subject_to_confirmation_text"],
                                               self.lang(chat, now), self._seed(chat), again=any(o["state"]["counters"] for o, _ in lines)),
                               now, pending={o["offer_id"]: ("counter", None, p) for o, p in lines}, how=how, detail=why):
            return
        for field in self.checks:  # 3. DEC-027's checks for Grade A offers, one per message (lists' items last)
            for listed in (False, True):
                lacking = [o for o in free if o["status"] in ACTIVE and o["record"].get("condition") == "grade_a"
                           and not o["record"].get(field) and field not in o["state"]["asked"] and _listed(o) == listed]
                if lacking and self._out(chat, lacking, "grade_a_check", ("check", field, None),
                                         replies.ask(field, [o["record"] for o in lacking], self.lang(chat, now),
                                                     self._seed(chat)), now):
                    return

    # --- what the trader asked (DEC-046) -----------------------------------------------------------------

    def _asks(self, chat: str, now: datetime) -> bool:
        """Answer the chat's open questions, oldest first: the requirement list, a request for their best price, or
        an LLM-drafted reply to a plain question; anything else goes to a person (Needs Reply) with a holding reply.
        A question counts as answered only once its reply went (_replies_in_flight): never silently. True when the
        agent asked for their best price: that holds the chat."""
        window = timedelta(hours=self.s.conversation["window_hours"])
        for a in self.store.asks(chat, ("open",)):
            kind = a["kind"]
            if now - datetime.fromisoformat(a["created_at"]) > window:
                self._needs_reply(a, "too late for the agent to answer (the 24-hour window closed)", now, hold=False)
            elif kind in LIST_ASKS:  # njt/pushes.py made the list when the message came in, unless one went today
                lists = [r for r in self.store.outgoing(EVERY_SEND, chat)
                         if r["action"] == "requirement_list" and r["created_at"] >= a["created_at"]]
                if lists:
                    self._replying(a, lists[-1]["reply_id"], "the requirement list")
                else:
                    self._needs_reply(a, "no requirement list could go (none to send, it went earlier today, or the "
                                         "agent can't message this trader)", now)
            elif kind == "best_price":
                if rid := self._best_price(chat, now, a["message_id"]):
                    self._replying(a, rid, "asked for their best price")
                    return True
                self._needs_reply(a, "no counter of ours waiting for it, or already asked once", now)
            elif kind == "our_price":
                cap = self.s.negotiation["max_agent_messages"]
                if any(o["record"].get("outcome") == "above_band" and not self._lot(o) and o["state"]["counters"] < cap
                       and not o["state"]["waiting"] for o in self.store.offers(chat, (OPEN,))):
                    self.store.update_ask(a["ask_id"], status="answered", action="the agent's counter answers it")
                else:
                    self._needs_reply(a, "no offer of theirs the agent will counter", now)
            elif kind == "other" and self.drafter and mode(self.s, "llm_reply") != "off":
                self._llm_reply(chat, a, now)
            else:
                self._needs_reply(a, "only a person can answer this", now)
        return False

    def _replying(self, a: dict, reply_id: str, what: str) -> None:
        self.store.update_ask(a["ask_id"], status="replying", reply_id=reply_id, action=what)

    def _replies_in_flight(self, now: datetime) -> None:
        """A question's reply went: answered. It was cancelled, expired, failed for good, wasn't delivered or its
        send can't be confirmed: the question goes to a person. A draft still waiting for a buyer stays as it is."""
        for a in self.store.asks(None, ("replying",)):
            row = self.store.outgoing_by_id(a["reply_id"]) if a["reply_id"] else None
            status = row["status"] if row else "missing"
            dead = status in ("cancelled", "expired", "undelivered", "unconfirmed", "missing") or (
                status == "failed" and row["attempts"] >= self.s.conversation["send_retries"])
            if status == "sent":
                self.store.update_ask(a["ask_id"], status="answered", action=f"{a['action']}: sent")
            elif dead:
                self._needs_reply(a, f"{a['action']}: {status}", now)

    def _best_price(self, chat: str, now: datetime, reply_to: str | None = None) -> str | None:
        """After our counter, "thoda badhao": ask once for their best price, quoting their request (never a price)."""
        waiting = [o for o in self.store.offers(chat, (OPEN,)) if o["state"]["waiting"] == "counter"]
        if not waiting:
            return None
        since = min(o["state"]["since"] for o in waiting)
        if any(r["action"] == "ask_best_price" and r["created_at"] >= since for r in self.store.outgoing(EVERY_SEND, chat)):
            return None
        records = [o["record"] for o in waiting]
        return self._out(chat, [], "ask_best_price", None, replies.best_price(records, self.lang(chat, now), self._seed(chat)),
                         now, label_models=[replies.label(r) for r in records], reply_to=reply_to)

    def _llm_reply(self, chat: str, a: dict, now: datetime) -> None:
        if blocked := guardrails.recipient_problems(f"+{chat}", self._context(chat, now)):
            self._needs_reply(a, f"the agent can't message this trader ({blocked[0]})", now)
            return
        m = self.store.get_message(a["message_id"])
        try:
            draft = self.drafter(m, self.store.chat_messages(chat, m.sent_at, self.s.extraction.previous_messages_context)).parsed
        except Exception as e:
            self._needs_reply(a, f"the reply draft failed ({type(e).__name__})", now)
            return
        if not (draft.can_answer and draft.text):
            self._needs_reply(a, "it needs facts the agent doesn't have", now)
        elif rid := self._out(chat, [], "llm_reply", None, draft.text.strip(), now, detail=f"answers: {a['summary']}"[:200]):
            self._replying(a, rid, f"an LLM-drafted reply ({mode(self.s, 'llm_reply')})")
        else:
            self._needs_reply(a, "the reply couldn't be drafted (autonomy.llm_reply off)", now)

    def _needs_reply(self, a: dict, why: str, now: datetime, hold: bool = True) -> None:
        """A question only a person can answer: the Needs Reply tab, and a holding reply at most once a day per chat."""
        held = hold and self._hold(a["chat_id"], now, a["message_id"])
        self.store.update_ask(a["ask_id"], status="needs_reply", action=("holding reply sent; " if held else "") + why)
        self._count("questions for a person")

    def _hold(self, chat: str, now: datetime, reply_to: str | None, action: str = "escalation_hold",
              texts: dict | None = None, how: str | None = None) -> bool:
        """A holding reply quoting the trader's message: at most one per chat in conversation.hold_every_hours."""
        every = timedelta(hours=self.s.conversation.get("hold_every_hours", 24))
        if any(r["action"] in HOLDS and now - datetime.fromisoformat(r["created_at"]) < every
               for r in self.store.outgoing(EVERY_SEND, chat)):
            return False
        text = replies.pick(texts or replies.ESCALATION_HOLD, self.lang(chat, now), self._seed(chat))
        return bool(self._out(chat, [], action, None, text, now, reply_to=reply_to,
                              how=None if how is None or mode(self.s, action) == "off" else how))

    def lang(self, chat: str, now: datetime) -> str:
        """The language the agent writes in for this chat (DEC-056): the Traders tab's language column, else
        conversation.reply_language, else (auto) the trader's own newest messages."""
        fixed = LANGUAGES.get(str((self.traders.get(chat) or {}).get("language") or "").strip().lower()) or LANGUAGES.get(
            str(self.s.conversation.get("reply_language") or "auto").lower())
        if fixed:
            return fixed
        return replies.language([m.text or "" for m in self.store.chat_messages(chat, now, 10) if m.direction == "inbound"])

    def _seed(self, chat: str) -> int:
        """Which phrasing comes next: the chat's messages so far, so two in a row differ."""
        return len(self.store.outgoing(EVERY_SEND, chat))

    def _ask_key(self, field: str, missing: set[str]) -> str | None:
        """The question that covers this field: its pair when every part is missing, else the field alone."""
        if field not in missing:
            return None
        pair = self.pairs.get(field)
        return pair if pair and set(pair.split("+")) <= missing else field

    def _lot(self, o: dict) -> bool:
        trader = self.traders.get(o["chat_id"]) or {}
        return _listed(o) or guardrails._yes(trader.get("lot_seller"))

    def _prices(self, o: dict) -> tuple[float, float] | None:
        n, p = self.s.negotiation, self.s.pricing
        return replies.counter_prices(o["record"], p.gst_compare_divisors, n["opening_factor"], p.tolerance_pct,
                                      n["walk_away_factor"])

    # --- outgoing --------------------------------------------------------------------------------------

    def _out(self, chat: str, offers: list[dict], action: str, wait: tuple | None, text: str, now: datetime,
             pending: dict | None = None, label_models: list[str] | None = None, defer: bool = False,
             how: str | None = None, detail: str | None = None, reply_to: str | None = None) -> str | None:
        """A message for these offers: recorded, then sent (auto) or left for a buyer (approve, suggest).
        defer: an automatic message waits for the chat's quiet window (sent by drafts()). how: the mode, when the
        caller decided it (a counter that passed every gate). detail: why a buyer sees it. The new row's reply id;
        None when nothing was made (autonomy off, or the recipient could never get it). reply_to: the trader's message
        it quotes; for offers that all came in one message, that message."""
        how = how or mode(self.s, action)
        if how != "off" and any(_listed(o) for o in offers):  # a stock list's items: suggest only (§10), whatever the config says
            how = "off" if mode(self.s, "document_items") == "off" else "suggest"
        if how == "off":
            return None
        if blocked := guardrails.recipient_problems(f"+{chat}", self._context(chat, now)):
            self._count(f"not drafted: {blocked[0]}")
            return None
        row = {"reply_id": f"{chat}-{now:%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}", "chat_id": chat, "phone": f"+{chat}",
               "offer_ids": [o["thread_id"] for o in offers], "action": action, "mode": how, "text": text,
               "status": {"auto": "waiting", "approve": "waiting"}.get(how, "suggested"), "detail": detail,
               "created_at": now.isoformat(), "label_numbers": sorted(guardrails.label_numbers(label_models or [])),
               "reply_to": reply_to or (sent[0] if len(sent := [*{o["record"]["message_id"] for o in offers}]) == 1 else None)}
        self.store.add_outgoing(row)
        for o in offers:
            self._save(o, waiting="draft", reply_id=row["reply_id"], pending=(pending or {}).get(o["offer_id"]) or wait)
        self._count(f"{action} ({how})")
        if how == "auto" and not defer:
            self.send(row, text, now)
        return row["reply_id"]

    def _quiet(self, chat: str, now: datetime) -> bool:
        last = self.store.last_inbound_at(chat)
        return not last or now - datetime.fromisoformat(last) >= timedelta(seconds=self.s.conversation["quiet_window_seconds"])

    def send(self, row: dict, text: str, now: datetime) -> bool:
        """Through the guardrails, then the channel, under our own message id (the reply id). A refused or
        blocked send keeps holding its offers and is tried again; a send with no answer is left unconfirmed."""
        offers = [o for o in self.store.offers(row["chat_id"], ACTIVE) if o["state"]["reply_id"] == row["reply_id"]]
        walk: dict[str, float] = {}
        for o in offers:
            if p := self._prices(o):
                name = replies.label(o["record"])
                walk[name] = min(p[1], walk.get(name, p[1]))  # two items with one name: the lower walk-away
        context = self._context(row["chat_id"], now)
        context.label_numbers = guardrails.label_numbers([replies.label(o["record"]) for o in offers]) | set(
            json.loads(row.get("label_numbers") or "[]") if isinstance(row.get("label_numbers"), str) else row.get("label_numbers") or [])
        problems = guardrails.problems(guardrails.Outgoing(row["phone"], text, row["action"], walk,
                                                           lot=any(self._lot(o) for o in offers)), context)
        if problems:
            self.store.update_outgoing(row["reply_id"], status="blocked", detail=_keep(row, "blocked: " + "; ".join(problems))[:500])
            self._count("blocked by the guardrails")
            return False
        if not self.store.claim(row["reply_id"], UNSENT):
            return False  # another run has it, or it already went
        try:
            provider_id = self.ch.send_text(row["phone"], text, client_id=row["reply_id"], reply_to=row.get("reply_to"))
        except httpx.HTTPStatusError as e:  # Infobip answered no: it didn't go
            self.store.update_outgoing(row["reply_id"], status="failed", detail=f"refused: {e.response.status_code}")
            self._count("send refused")
            return False
        except Exception as e:  # no answer: it may or may not have gone; a person checks before it is resent
            self.store.update_outgoing(row["reply_id"], status="unconfirmed",
                                       detail=f"no answer from the provider ({type(e).__name__}): check before resending")
            self._count("send unconfirmed")
            return False
        self._sent(row, text, provider_id, now)
        return True

    def _sent(self, row: dict, text: str, provider_id: str, now: datetime) -> None:
        """What a sent message starts: the offers now wait on the trader's answer."""
        self.store.update_outgoing(row["reply_id"], status="sent", provider_message_id=provider_id, sent_at=now.isoformat(),
                                   detail=_keep(row, "") or None, edited_text=text if text != row["text"] else None)
        self.store.add_message(Message(message_id=provider_id, source="live", chat_id=row["chat_id"],
                                       chat_name=row["phone"], sender="NJT agent", sender_role="agent",
                                       direction="outbound", sent_at=now, text=text, msg_type="text"))
        for o in self.store.offers(row["chat_id"], ACTIVE):
            if o["state"]["reply_id"] != row["reply_id"]:
                continue
            wait, field, prices = o["state"]["pending"] or (None, None, None)
            st = {"waiting": wait, "field": field, "since": now.isoformat(), "pending": None,
                  "asked": o["state"]["asked"] + ([field] if field else [])}
            if wait == "counter":
                st.update(counters=o["state"]["counters"] + 1, last_counter=prices[0], walk_away=prices[1])
                self._record(o, last_counter_inr=prices[0], offer_status="countered")
            elif wait == "ask":
                self._record(o, offer_status="awaiting_trader")
            self._save(o, **st)
        self._count("sent")

    def drafts(self, rows: list[dict], now: datetime) -> None:
        """Unsent replies, each run: send what a buyer approved in Pending Replies (their edit, if any), retry
        automatic sends, mark a send a crashed run left half-done as unconfirmed, and expire anything still
        unsent when the 24-hour window closes."""
        ticked = {r.get("reply_id"): r for r in rows if guardrails._yes(r.get("approve"))}
        window = timedelta(hours=self.s.conversation["window_hours"])
        for row in self.store.outgoing(UNSENT + STUCK):
            last = self.store.last_inbound_at(row["chat_id"])
            closes = (datetime.fromisoformat(last) if last else datetime.fromisoformat(row["created_at"])) + window
            if now > closes:
                self.store.update_outgoing(row["reply_id"], status="expired", detail="not sent before the 24-hour window closed")
                for o in self._release(row):
                    if o["status"] == OPEN:  # a Winning offer stays Winning without its check
                        self._escalate(o, "needs_human", f"the agent's {row['action']} couldn't go out in time")
            elif row["status"] == "sending":  # a run stopped mid-send: don't guess, a person checks
                self.store.update_outgoing(row["reply_id"], status="unconfirmed",
                                           detail="a run stopped while sending: check before resending")
            elif row["mode"] == "auto" and (row["status"] == "blocked" or (row["status"] == "waiting" and self._quiet(row["chat_id"], now))
                                            or (row["status"] == "failed" and row["attempts"] < self.s.conversation["send_retries"])):
                self.send(row, row["text"], now)
            elif row["mode"] == "approve" and row["status"] in ("waiting", "blocked", "failed") and row["reply_id"] in ticked:
                edited = (ticked[row["reply_id"]].get("edited_text") or "").strip()
                self.send(row, edited or row["text"], now)
