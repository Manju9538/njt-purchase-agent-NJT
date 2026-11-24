"""Per-trader memory (design 24 Nov 2026): what a trader told us that matters later, each fact dated and tied to the
message it came from. Read before the agent answers (the card); updated after a chat goes quiet (one small AI call,
`extract.read_memory`, whose every proposed change is checked here before it is kept).

- `trader_key`: who a chat's trader is: the number of their own chat; their group (a Trader Groups row naming one
  trader) and a number they gave as theirs too share it.
- `prepare` / `apply_changes`: the writer's input; the checks (the cited message is the trader's and holds the quoted
  words; the kind, subject and value are allowed; no money anywhere); a new value ends the old one; stock and promises
  expire.
- `card`: what the reader and the drafted replies see: the valid facts with their dates, what the records already say
  (the last offer), and what waits on NJT.

The store keeps the facts (`memory_facts`); every change is also a capture record (S3: the permanent record).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import datetime, time, timedelta, timezone

from purchase_agent.core.whatsapp_export import Message
from purchase_agent.njt import guardrails
from purchase_agent.njt.groups import members

IST = timezone(timedelta(hours=5, minutes=30))
SUBJECTS = {"profile": {"language", "city", "prefers_calls", "other_number", "best_time"},
            "terms": {"gst_terms", "grade", "sells_as"}}
VALUES = {("profile", "language"): {"english", "hinglish", "hindi"}, ("profile", "prefers_calls"): {"yes", "no"},
          ("terms", "gst_terms"): {"plus_gst", "incl_gst", "cash"}, ("terms", "grade"): {"grade_a", "as_is"},
          ("terms", "sells_as"): {"single", "lots", "both"}, ("deals", "left_business"): {"yes"}}
KIND_VALUES = {"deals": {"deals_in", "not_in", "only"}, "stock": {"has", "none", "arriving"}, "promise": {""}}
_MONEY = re.compile(r"(₹|\brs\.?\s*\d|\binr\b|\d+(?:\.\d+)?\s*k\b|\b\d{1,3},\d{3}\b|\b\d{5,}\b|\blakh|\blacs?\b)", re.I)
NAMES = {"gst_terms": "GST terms", "grade": "grade", "sells_as": "sells", "prefers_calls": "prefers calls",
         "other_number": "other number", "best_time": "best time to reach", "left_business": "left the business"}
WORDS = {"plus_gst": "GST bill on top", "incl_gst": "price includes GST", "cash": "cash, no bill",
         "grade_a": "Grade A", "as_is": "As Is", "deals_in": "deals in it", "not_in": "doesn't deal in it",
         "only": "deals only in this", "none": "none now", "has": "has it", "arriving": "coming"}


def trader_key(chat_id: str, group_rows: list[dict] | None = None, store=None) -> str:
    """Who a chat's trader is (see the module's note). A group naming no trader or several keeps a key of its own."""
    key = chat_id
    if chat_id.startswith(guardrails.GROUP):
        gid = chat_id[len(guardrails.GROUP):]
        row = next((r for r in group_rows or [] if str(r.get("group_id") or "").strip() == gid), None)
        numbers = members(row, "trader_numbers") if row else set()
        if len(numbers) != 1:
            return chat_id
        key = next(iter(numbers))
    digits = _digits(key)
    if store is not None and digits:
        owners = [k for k in store.memory_keys_for("profile", "other_number", digits) if k != digits]
        if owners:  # a number the trader gave as theirs too
            return owners[0]
    return digits or chat_id


def from_trader(m: Message) -> bool:
    return (m.direction == "inbound" and m.sender_role in ("trader", "unknown", None)
            and not (m.sender or "").startswith("forwarded_by:"))


def prepare(store, chat_id: str, key: str, now: datetime, cfg: dict) -> tuple[list[Message], str | None]:
    """The chat's messages memory hasn't read (at most memory.max_input_messages), and the writer's input; None
    when none of them is the trader's own text (nothing to read: the run just moves on)."""
    run = store.memory_run(chat_id) or {}
    covered = _dt(run.get("covered_until"))
    recent = store.chat_messages(chat_id, now + timedelta(seconds=1), int(cfg.get("max_input_messages", 40)))
    new = [m for m in recent if covered is None or _aware(m.sent_at) > covered]
    if not any(from_trader(m) and (m.text or "").strip() for m in new):
        return new, None
    return new, render_input(new, store.memory_facts(key, now.isoformat()), now)


def render_input(messages: list[Message], facts: list[dict], now: datetime) -> str:
    local = now.astimezone(IST)
    known = "\n".join(f"- [{f['kind']}/{f['subject']}] {f['value'] or ''}{', ' + f['scope'] if f['scope'] else ''}"
                      f"{', due ' + f['due_at'][:16] if f['due_at'] else ''} (said {_day(f['said_at'])})"
                      for f in facts if f["origin"] == "trader") or "(nothing yet)"
    lines = []
    for m in messages:
        who = "TRADER" if from_trader(m) else "NJT"
        text = (m.text or "").strip() or f"({m.attachment_kind or m.msg_type})"
        lines.append(f"[{m.message_id}] {_aware(m.sent_at).astimezone(IST):%d %b %H:%M} {who}: {_flat(text)}")
    return (f"TODAY: {local:%a %d %b %Y, %H:%M} (India time)\n\nKNOWN ABOUT THIS TRADER:\n{known}\n\n"
            "NEW MESSAGES (oldest first):\n" + "\n".join(lines))


def check(change, by_id: dict[str, Message]) -> str | None:
    """Why a proposed change can't be kept; None when it can."""
    m = by_id.get(change.source_message_id)
    if m is None:
        return "cites a message it wasn't given"
    if not from_trader(m):
        return "not the trader's own message"
    quote = _norm(change.quote)
    if len(quote) < 2 or quote not in _norm(_flat(m.text or "")):
        return "quote not in the message"
    subject, value = _norm(change.subject), _norm(change.value or "")
    if not subject:
        return "no subject"
    if change.kind in SUBJECTS and subject not in SUBJECTS[change.kind]:
        return "subject not allowed"
    if change.action in ("add", "replace"):
        allowed = VALUES.get((change.kind, subject)) or KIND_VALUES.get(change.kind)
        if allowed is not None and value not in allowed:
            return "value not allowed"
        if (change.kind, subject) == ("profile", "other_number") and not 10 <= len(_digits(value)) <= 12:
            return "not a phone number"
    if (change.kind, subject) != ("profile", "other_number") and (_MONEY.search(change.value or "")
                                                                  or _MONEY.search(change.subject or "")):
        return "money in a fact"
    if change.due and _due(change.due) is None:
        return "due time unreadable"
    return None


def apply_changes(store, key: str, chat_id: str, changes, messages: list[Message], now: datetime, cfg: dict) -> Counter:
    """Keep the changes that pass `check`. A new value for a kind and subject ends the one before; expire and done
    end it. What was dropped, and why, is counted."""
    by_id = {m.message_id: m for m in messages}
    counts: Counter = Counter()
    now_iso = now.isoformat()
    for c in changes:
        reason = check(c, by_id)
        if reason:
            counts[f"memory change dropped: {reason}"] += 1
            continue
        m = by_id[c.source_message_id]
        subject = _norm(c.subject)
        value = _phone(c.value) if (c.kind, subject) == ("profile", "other_number") else (_norm(c.value or "") or None)
        scope = c.scope if c.kind == "terms" else None
        current = [f for f in store.memory_facts(key, now_iso) if f["kind"] == c.kind and _norm(f["subject"]) == subject]
        if c.action == "add" and any((f["value"] or None) == value and f["scope"] == scope for f in current):
            counts["memory: already known"] += 1
            continue
        for f in current:  # replace, expire, done; and an add with a new value replaces the old
            store.end_memory_fact(f["fact_id"], now_iso, f"{c.action}:{m.message_id}", chat_id)
            counts["memory: ended"] += 1
        if c.action in ("add", "replace"):
            said, due = _aware(m.sent_at), _due(c.due)
            store.add_memory_fact({
                "fact_id": hashlib.sha1(f"{key}|{c.kind}|{subject}|{value}|{m.message_id}".encode()).hexdigest()[:20],
                "trader_key": key, "kind": c.kind, "subject": subject, "value": value, "scope": scope,
                "said_at": said.isoformat(), "source_message_id": m.message_id, "quote": c.quote[:200], "origin": "trader",
                "due_at": due.isoformat() if due else None, "expires_at": _expires(c.kind, said, due, cfg),
                "created_at": now_iso}, chat_id)
            counts["memory: added"] += 1
    return counts


def card(store, key: str, chat_id: str, now: datetime, cfg: dict) -> str:
    """The trader's memory as the reader sees it: valid facts newest first, each with its date; the last offer;
    what waits on NJT. At most memory.card_max_chars."""
    lines = [f"- {_fact_line(f)}" for f in sorted(store.memory_facts(key, now.isoformat()), key=lambda f: f["said_at"],
                                                  reverse=True)]
    last, recent = store.offer_activity(chat_id, (now - timedelta(days=30)).isoformat())
    if last:
        lines.append(f"- Last offer: {_day(last)}; offers in the last 30 days: {recent}")
    for a in store.waiting_on_us(chat_id):
        lines.append(f"- Waiting on NJT since {_day(a['created_at'])}: {_flat(a.get('summary') or a['kind'])}")
    text, limit = "", int(cfg.get("card_max_chars", 1600))
    for line in lines:
        if len(text) + len(line) + 1 > limit:
            break
        text += line + "\n"
    return text.rstrip()


def standing_terms(store, key: str, now: datetime) -> dict:
    """The trader's terms said for all their stock (GST terms, grade): {"gst_terms": ..., "grade": ...}."""
    return {f["subject"]: f["value"] for f in store.memory_facts(key, now.isoformat())
            if f["kind"] == "terms" and f["scope"] == "all_stock" and f["subject"] in ("gst_terms", "grade") and f["value"]}


def reminders_due(store, now: datetime, window_hours: float, quiet_hours: list[str] | None,
                  cfg: dict | None = None) -> list[dict]:
    """The promises whose next reminder has come (Vishal, 24 Nov): the first memory.reminder_after_days after the
    promised time (or after it was said, when it had none), the next as long after, at most memory.reminders_max;
    as long after the last, the promise expires (dropped). Each: {fact, chat_id, inside, number} (inside: the
    trader's 24 hours are open, so plain text can go). Nothing in quiet hours (India time) or on a Sunday."""
    cfg = cfg or {}
    local = now.astimezone(IST)
    if local.weekday() == 6 or _in_quiet(local, quiet_hours):
        return []
    gap, most = _reminder_gap(cfg), int(cfg.get("reminders_max", 2))
    out = []
    for f in store.open_promises(now.isoformat()):
        done = f.get("reminders") or 0
        if done >= most or now < _promise_base(f) + gap * (done + 1):
            continue
        m = store.get_message(f["source_message_id"]) if f["source_message_id"] else None
        if m is None:
            continue
        last = store.last_inbound_at(m.chat_id)
        inside = bool(last) and now - _aware(datetime.fromisoformat(last)) < timedelta(hours=window_hours)
        out.append({"fact": f, "chat_id": m.chat_id, "inside": inside, "number": done + 1})
    return out


def _reminder_gap(cfg: dict) -> timedelta:
    return timedelta(days=float(cfg.get("reminder_after_days", 2)))


def _promise_base(f: dict) -> datetime:
    """When a promise's reminders count from: its time, or when it was said."""
    return _dt(f.get("due_at")) or _dt(f["said_at"])


def _in_quiet(local: datetime, quiet_hours: list[str] | None) -> bool:
    if not quiet_hours or len(quiet_hours) != 2:
        return False
    start, end = (time.fromisoformat(t) for t in quiet_hours)
    now = local.time()
    return now >= start or now < end if start > end else start <= now < end


def summary(store, key: str, now: datetime, limit: int = 500) -> str:
    """The Traders tab's memory cell: what the trader told us that still holds, newest first, one line each (buyers'
    own notes are in their column)."""
    text = ""
    for f in sorted(store.memory_facts(key, now.isoformat()), key=lambda f: f["said_at"], reverse=True):
        if f["kind"] == "buyer_note":
            continue
        line = _fact_line(f)
        if len(text) + len(line) + 1 > limit:
            break
        text += line + "\n"
    return text.rstrip()


def sync_buyer_notes(store, rows: list[dict], now: datetime) -> Counter:
    """The Traders tab's memory_notes column: a buyer's note is the trader's buyer_note fact; a changed cell replaces
    it, an emptied one ends it. No AI."""
    counts: Counter = Counter()
    now_iso = now.isoformat()
    for row in rows:
        key = _phone(row.get("phone"))
        if not key:
            continue
        note = " ".join(str(row.get("memory_notes") or "").split())[:1000]
        current = [f for f in store.memory_facts(key, now_iso) if f["kind"] == "buyer_note"]
        if [f["value"] for f in current] == ([note] if note else []):
            continue
        for f in current:
            store.end_memory_fact(f["fact_id"], now_iso, "buyer")
            counts["memory: buyer note ended"] += 1
        if note:
            store.add_memory_fact({"fact_id": hashlib.sha1(f"{key}|buyer_note|{note}|{now_iso}".encode()).hexdigest()[:20],
                                   "trader_key": key, "kind": "buyer_note", "subject": "note", "value": note, "scope": None,
                                   "said_at": now_iso, "source_message_id": None, "quote": None, "origin": "buyer_note",
                                   "due_at": None, "expires_at": None, "created_at": now_iso})
            counts["memory: buyer note"] += 1
    return counts


def open_offers(offers: list[dict]) -> str:
    """The chat's open offers as the reader sees them: the item as recorded, where it stands, what is still asked."""
    lines = []
    for o in offers:
        r, st = o.get("record") or {}, o.get("state") or {}
        asked = ", ".join(k for k in st.get("asked") or [] if k)
        lines.append(f"- {_flat(r.get('item') or 'an item')} ({o.get('status')}"
                     + (f", waiting on the trader's answer: {asked}" if asked and st.get("waiting") == "ask" else "")
                     + (", NJT's counter sent" if st.get("counters") else "") + ")")
    return "\n".join(lines)


def _fact_line(f: dict) -> str:
    when = f"said {_day(f['said_at'])}" if f["origin"] == "trader" else f"noted {_day(f['said_at'])}"
    subject, value = f["subject"], f["value"] or ""
    if f["kind"] == "buyer_note":
        return f"Buyer's note: {value} ({when})"
    if f["kind"] == "promise":
        return f"They said they'd send or do: {subject}" + (f", by {_day(f['due_at'], hour=True)}" if f["due_at"] else "") \
            + f" ({when})"
    if f["kind"] == "stock":
        return f"Stock, {subject}: {WORDS.get(value, value)}" + (f" (expected {_day(f['due_at'])})" if f["due_at"] else "") \
            + f" ({when})"
    scope = {"all_stock": " on all their stock", "some": " on some stock"}.get(f["scope"] or "", "")
    if f["kind"] == "deals" and subject != "left_business":
        return f"Deals, {subject}: {WORDS.get(value, value)} ({when})"
    name = NAMES.get(subject, subject)
    return f"{name[:1].upper()}{name[1:]}: {WORDS.get(value, value) or 'yes'}{scope} ({when})"


def _expires(kind: str, said: datetime, due: datetime | None, cfg: dict) -> str | None:
    if kind == "stock":
        return (max(said, due or said) + timedelta(days=int(cfg.get("stock_days", 7)))).isoformat()
    if kind == "promise":  # its reminders, then as long again: dropped (Vishal, 24 Nov)
        return ((due or said) + _reminder_gap(cfg) * (int(cfg.get("reminders_max", 2)) + 1)).isoformat()
    return None


def _due(text: str | None) -> datetime | None:
    """A date (the end of that working day, 18:00 India time) or a date and time, India time."""
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    if len(text.strip()) <= 10:
        t = datetime.combine(t.date(), time(18, 0))
    return t if t.tzinfo else t.replace(tzinfo=IST)


def _dt(text: str | None) -> datetime | None:
    return _aware(datetime.fromisoformat(text)) if text else None


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=IST)


def _day(text: str | None, hour: bool = False) -> str:
    if not text:
        return "?"
    t = _aware(datetime.fromisoformat(text)).astimezone(IST)
    return f"{t:%d %b %H:%M}" if hour and (t.hour, t.minute) != (18, 0) else f"{t:%d %b}"


def _flat(text: str) -> str:
    return " / ".join(part.strip() for part in str(text).splitlines() if part.strip())


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _digits(text: str | None) -> str:
    return "".join(ch for ch in str(text or "") if ch.isdigit())


def _phone(text: str | None) -> str:
    digits = _digits(text)
    return "91" + digits if len(digits) == 10 else digits
