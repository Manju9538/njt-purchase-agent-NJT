"""Guardrails (Hard rules 1 and 3): never commit NJT, the send allowlist, the kill switch, the takeover pause
and the walk-away cap. One table of invented messages and situations; each must be allowed or blocked."""

from datetime import datetime, timedelta, timezone

import pytest

from purchase_agent.config import get_settings
from purchase_agent.njt import replies
from purchase_agent.njt.guardrails import Context, Outgoing, label_numbers, problems

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)
TRADER = "+919811111111"  # invented
ENABLED = {"agent_enabled": "TRUE", "pilot": "TRUE", "opted_in": "TRUE"}
RECORD = {"item": "Dell 5490 i5-8 8/256 14\"", "condition": "grade_a", "target_inr": 16000.0, "gst_terms": "cash"}
OTHER = {"item": "HP 840 G5 i5-8 8/256 14\"", "condition": "grade_a", "target_inr": 14000.0, "gst_terms": "cash"}
LABEL, LABEL2 = replies.label(RECORD), replies.label(OTHER)
CONFIRM = get_settings().guardrails["subject_to_confirmation_text"]
COUNTER = replies.counter([(RECORD, 16000)], CONFIRM)  # "Our rate for this is 16k/pc cash, subject to confirmation."
COUNTER_HI = replies.counter([(RECORD, 16000)], CONFIRM, "hi")  # "Is pe humara rate 16k/pc cash hai, subject to confirmation."


def ctx(**over) -> Context:
    base = dict(now=NOW, kill_env=True, kill_sheet=True, live_sending=False, allowed={"919811111111"}, staff=set(),
                trader=ENABLED, pilot_only=True, takeover_until=None, last_inbound_at=NOW - timedelta(hours=1),
                window_hours=24, confirmation=CONFIRM, banned=get_settings().guardrails["banned_phrases"],
                label_numbers=label_numbers([LABEL, LABEL2]), llm_banned=get_settings().guardrails["llm_reply_banned"])
    return Context(**{**base, **over})


def msg(text=COUNTER, action="counter_at_target", walk: float | None = 16800.0, **over) -> Outgoing:
    return Outgoing(**{"phone": TRADER, "text": text, "action": action,
                       "walk_aways": {LABEL: walk} if walk else {}, **over})


TWO = {LABEL: 16800.0, LABEL2: 14700.0}
CASES = [
    # (name, message, context, allowed?)
    ("a counter at target", msg(), ctx(), True),
    ("a question", msg(replies.ask("condition", [RECORD]), "ask_missing", walk=None), ctx(), True),
    ("a Grade A check", msg(replies.ask("battery", [RECORD]), "grade_a_check", walk=None), ctx(), True),
    ("price above the walk-away", msg(COUNTER.replace("16k", "17k")), ctx(), False),
    ("price as a bare number above the walk-away", msg(f"For the {LABEL}: 17200, {CONFIRM}."), ctx(), False),
    ("price as 17500/-", msg(f"For the {LABEL}: 17500/-, {CONFIRM}."), ctx(), False),
    ("price as 17500/pc", msg(f"For the {LABEL}: 17500/pc, {CONFIRM}."), ctx(), False),
    ("price as shorthand 17.5", msg(f"For the {LABEL}: 17.5 per piece, {CONFIRM}."), ctx(), False),
    ("price as shorthand 17", msg(f"For the {LABEL}: 17 cash, {CONFIRM}."), ctx(), False),
    ("price in rupees above the walk-away", msg(f"Rs 17,500 for the {LABEL}, {CONFIRM}"), ctx(), False),
    ("the model number is not a price", msg(f"{LABEL}: Grade A or As Is?", "ask_missing", walk=None), ctx(), True),
    ("RAM, storage and a quantity are not prices", msg(f"{LABEL}: still 20 pcs?", "ask_missing", walk=None), ctx(), True),
    ("two items on one line: the lower walk-away", msg(f"{LABEL} and {LABEL2}: 16k each, {CONFIRM}", walk_aways=TWO), ctx(), False),
    ("two items, each on its own line", msg(replies.counter([(RECORD, 16000), (OTHER, 14000)], CONFIRM), walk_aways=TWO), ctx(), True),
    ("price without 'subject to confirmation'", msg(f"For the {LABEL}, our price is 16k per piece."), ctx(), False),
    ("price in a question", msg(f"{LABEL}: can you do 16k?", "ask_missing"), ctx(), False),
    ("price for a lot (DEC-026)", msg(lot=True), ctx(), False),
    ("commits NJT: confirmed", msg(f"Confirmed, send the {LABEL}"), ctx(), False),
    ("commits NJT: PO", msg("We will send the PO today", "acknowledge", walk=None), ctx(), False),
    ("commits NJT: po, in lower case", msg("send po kal", "acknowledge", walk=None), ctx(), False),
    ("commits NJT: payment", msg("Payment tomorrow", "acknowledge", walk=None), ctx(), False),
    ("commits NJT: delivery", msg("Delivery on Monday", "acknowledge", walk=None), ctx(), False),
    ("commits NJT, Hinglish: le lenge", msg("Theek hai le lenge", "acknowledge", walk=None), ctx(), False),
    ("commits NJT, Hinglish: le lete hain", msg("Theek hai, le lete hain", "accepted_reply", walk=None), ctx(), False),
    ("commits NJT, Hinglish: ho jayega", msg("Ho jayega ji", "accepted_reply", walk=None), ctx(), False),
    ("a Hinglish counter at target", msg(COUNTER_HI), ctx(), True),
    ("a Hinglish counter above the walk-away", msg(COUNTER_HI.replace("16k", "17k")), ctx(), False),
    ("a Hinglish counter without 'subject to confirmation'", msg("Is pe humara rate 16k/pc cash hai."), ctx(), False),
    ("a Hinglish question", msg(replies.ask("gst_terms", [RECORD], "hi"), "ask_missing", walk=None), ctx(), True),
    ("an LLM reply with a Hindi number word", msg("Haan ji, pachaas pieces bhej dijiye", "llm_reply", walk=None), ctx(), False),
    ("kill switch: .env off", msg(), ctx(kill_env=False), False),
    ("kill switch: Control tab off", msg(), ctx(kill_sheet=False), False),
    ("not in the test allowlist", msg(phone="+919822222222"), ctx(), False),
    ("test mode: trader not enabled", msg(), ctx(trader={"agent_enabled": "FALSE", "pilot": "TRUE"}), False),
    ("test mode: not in the Traders tab", msg(), ctx(trader=None), False),
    ("live: trader not enabled", msg(), ctx(live_sending=True, trader={"agent_enabled": "FALSE", "pilot": "TRUE"}), False),
    ("live: enabled pilot trader, not in the allowlist", msg(phone="+919822222222"), ctx(live_sending=True), True),
    ("live: enabled, not in the pilot", msg(), ctx(live_sending=True, trader={"agent_enabled": "TRUE", "pilot": ""}), False),
    ("an NJT staff number", msg(), ctx(staff={"919811111111"}), False),
    ("takeover: a buyer is handling the chat", msg(), ctx(takeover_until=NOW + timedelta(hours=3)), False),
    ("takeover over", msg(), ctx(takeover_until=NOW - timedelta(minutes=1)), True),
    ("free text outside the 24-hour window", msg(), ctx(last_inbound_at=NOW - timedelta(hours=25)), False),
    ("a template outside the window", msg(template=True), ctx(last_inbound_at=NOW - timedelta(hours=25)), True),
    ("a push to a trader who didn't opt in", msg("Hi, NewJaisa is buying: Dell i5 8th 60 pcs", "requirement_push",
                                                 walk=None, template=True), ctx(trader={**ENABLED, "opted_in": "FALSE"}), False),
    ("a push to an opted-in trader", msg("Hi, NewJaisa is buying: Dell i5 8th 60 pcs", "requirement_push", walk=None,
                                         template=True), ctx(last_inbound_at=None), True),
]


@pytest.mark.parametrize("name, message, context, allowed", CASES, ids=[c[0] for c in CASES])
def test_guardrails(name, message, context, allowed):
    found = problems(message, context)
    assert (not found) == allowed, found


def test_every_fixed_reply_passes_the_guardrails():
    """DEC-056: no wording, in English or Hinglish, trips a banned phrase or reads as a price, so a reply is never
    blocked for its own words (the trader would be left without an answer). Counters carry the confirmation."""
    texts = [*replies.QUESTIONS.values(), *replies.CHECKS.values(), replies.PRICE_MRP, replies.PRICE_HIDDEN,
             replies.TWO_DRIVES, replies.BEST_PRICE, replies.ESCALATION_HOLD, replies.OFFER_HOLD, replies.LIST_HOLD,
             replies.ACCEPTED, replies.DECLINED, replies.OPT_OUT, replies.REQUIREMENT_LIST]
    for options in texts:
        for lang, variants in options.items():
            for text in [variants] if isinstance(variants, str) else variants:
                text = text.format(lines="- Dell/HP i5 8th 60 pcs")
                assert not problems(msg(text, "ask_missing", walk=None), ctx()), (lang, text)
    for lang in ("en", "hi"):
        for seed in (0, 1):
            for again in (False, True):
                one = replies.counter([(RECORD, 16000)], CONFIRM, lang, seed, again)
                two = replies.counter([(RECORD, 16000), (OTHER, 14000)], CONFIRM, lang, seed, again)
                assert not problems(msg(one), ctx()) and not problems(msg(two, walk_aways=TWO), ctx()), (lang, one, two)


def test_counter_never_above_walk_away():
    """The counter is rounded down, so it never exceeds the walk-away, whatever the target and GST terms."""
    s = get_settings()
    for target in (9_999.0, 16_049.0, 23_456.0, 31_000.0):
        for gst in ("cash", "plus_gst", "incl_gst", "unknown"):
            counter, walk = replies.counter_prices({"target_inr": target, "gst_terms": gst},
                                                   s.pricing.gst_compare_divisors, s.negotiation["opening_factor"],
                                                   s.pricing.tolerance_pct, s.negotiation["walk_away_factor"])
            assert counter <= walk and counter % 100 == 0, (target, gst)


def test_a_stock_list_item_never_takes_a_revision(tmp_path):
    """DEC-026: a trader's text after a stock list starts its own offer, so the list's item keeps its lot status and
    no price can go out for it (a revision linked to it would have lost that)."""
    from purchase_agent.core.message import Message
    from purchase_agent.core.store import Store
    from purchase_agent.njt.conversation import Conversation

    store = Store(tmp_path / "talk.db")
    talk = Conversation(get_settings(), store, None)
    chat = TRADER.removeprefix("+")

    def message(message_id, text, kind=None):
        return Message(message_id=message_id, source="live", chat_id=chat, chat_name=TRADER, sender="Trader",
                       sender_role="trader", direction="inbound", sent_at=NOW, text=text,
                       msg_type="document" if kind else "text", attachment_kind=kind)

    row = {**RECORD, "item_index": 0, "intent": "new_offer", "outcome": "above_band", "tab": "Offers Log",
           "flags": "", "missing": "", "sent_at": NOW.isoformat()}
    talk.take(message("list", "", "pdf"), [{**row, "record_id": "list-d1", "message_id": "list", "attachment_kind": "pdf"}])
    revised = talk.take(message("text", "16 final"), [{**row, "record_id": "text-1", "message_id": "text",
                                                       "intent": "price_revision"}])
    assert revised[0]["thread_id"] == "text-1"  # its own offer, not the list item's
    assert [o["record"]["attachment_kind"] for o in store.offers(chat, ("open",)) if o["thread_id"] == "list-d1"] == ["pdf"]
    store.close()


# DEC-046: a counter goes without a buyer's approval only when every gate holds. A record that passes them all,
# then each gate broken on its own.
PASSES = {"llm_confidence": "high", "flags": "ram_type_from_gen_rule", "ratio": 1.12, "their_price_inr": 18000, "qty": 10}
TICKED = {**ENABLED, "auto_counter": "TRUE"}
GATES = [
    ("every gate holds", {}, 0, TICKED, True, True),
    ("pricing rules not confirmed", {}, 0, TICKED, False, False),
    ("read with medium confidence", {"llm_confidence": "medium"}, 0, TICKED, True, False),
    ("GST terms assumed", {"flags": "gst_terms_assumed_cash"}, 0, TICKED, True, False),
    ("a price read as thousands", {"flags": "price_scaled_k"}, 0, TICKED, True, False),
    ("brand from the model", {"flags": "brand_from_model"}, 0, TICKED, True, False),
    ("far above target", {"ratio": 1.45}, 0, TICKED, True, False),
    ("worth too much", {"qty": 50}, 0, TICKED, True, False),
    ("quantity not stated", {"qty": None}, 0, TICKED, True, False),
    ("the third counter", {}, 2, TICKED, True, False),
    ("trader not ticked for automatic counters", {}, 0, ENABLED, True, False),
    ("a flag not on the allowed list", {"flags": "ram_type_from_gen_rule, some_new_flag"}, 0, TICKED, True, False),
    ("a stock list's item (DEC-026)", {"attachment_kind": "pdf"}, 0, TICKED, True, False),
    ("a lot seller (DEC-026)", {}, 0, {**TICKED, "lot_seller": "TRUE"}, True, False),
]


@pytest.mark.parametrize("name, change, sent, trader, confirmed, auto", GATES, ids=[g[0] for g in GATES])
def test_counter_gates(name, change, sent, trader, confirmed, auto):
    from purchase_agent.njt.guardrails import counter_gates

    s = get_settings()
    s = s.model_copy(update={"pricing": s.pricing.model_copy(update={"rules_confirmed": confirmed})})
    reasons = counter_gates({**PASSES, **change}, sent, trader, s)
    assert (not reasons) == auto, reasons


@pytest.mark.parametrize("text, allowed", [
    ("Yes, this is NewJaisa's purchase number. Please share your offers here.", True),
    ("Yes, we need around 50 pieces.", False),  # a number: never in a reply the LLM wrote
    ("We need around fifty pieces.", False),  # a number in words
    ("Ek lakh tak ho jayega.", False),  # in Hindi
    ("Sure, we'll take them.", False),  # sounds like a promise
    ("Payment will be made after checking.", False),  # commits NJT
    ("Please send the list. " * 20, False),  # too long
])
def test_llm_written_replies(text, allowed):
    found = problems(msg(text, "llm_reply", walk=None), ctx())
    assert (not found) == allowed, found


BUYER = "+919833333333"  # invented: an NJT buyer who gets alerts (DEC-049)


@pytest.mark.parametrize("name, phone, over, allowed", [
    ("a listed, allowlisted buyer", BUYER, {}, True),
    ("not in alerts.recipients", "+919844444444", {}, False),
    ("kill switch: .env off", BUYER, {"kill_env": False}, False),
    ("kill switch: Control tab off", BUYER, {"kill_sheet": False}, False),
    ("live sending off, not allowlisted", BUYER, {"allowed": set()}, False),
    ("live sending on, not allowlisted", BUYER, {"allowed": set(), "live_sending": True}, True),
])
def test_alert_recipients(name, phone, over, allowed):
    """DEC-049: alerts go only to alerts.recipients, only with the kill switch off, and while live sending is off only
    to allowlisted numbers (Hard rule 1)."""
    from purchase_agent.njt.guardrails import AlertContext, alert_problems

    c = AlertContext(**{**dict(kill_env=True, kill_sheet=True, live_sending=False, allowed={"919833333333"}), **over})
    assert (not alert_problems(phone, [BUYER, "+919855555555"], c)) == allowed


@pytest.mark.parametrize("at, inside", [("22:30", True), ("07:59", True), ("08:00", False), ("12:00", False),
                                        ("21:00", True)])
def test_alert_quiet_hours(at, inside):
    """No alert at night: quiet hours run past midnight (21:00 to 08:00)."""
    from purchase_agent.njt.alerts import quiet

    hours, minutes = map(int, at.split(":"))
    assert quiet(NOW.replace(hour=hours, minute=minutes), ["21:00", "08:00"]) == inside
