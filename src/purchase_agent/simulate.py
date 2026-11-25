"""Play an invented trader conversation through the live path, on the fake Meta (milestone B2's "done when":
offer → ask → answer → counter (approved) → revision → Winning).

    uv run python -m purchase_agent.simulate [--no-sheet] [--pushes | --documents | --asks | --alerts]

Everything runs in this process: the fake's API through FastAPI's test client (nothing leaves the machine), a
fresh store (data/processed/simulate.db), the invented demand rows (eval/synthetic/to_purchase.csv) and a clock
moved forward so each quiet window has passed. The kill switch is on for this process only (AGENT_SENDING_ENABLED,
and the Control tab's switch stood in for), and the invented trader is the only allowed recipient, entered as an
enabled pilot trader (the Traders tab stood in for). With the sheet, drafts go to the test sheet's Pending
Replies and the approval is ticked there, as a buyer would; with --no-sheet the tick is simulated. The LLM
reads the invented messages (a few cents). Every name, number and price here is invented, except the targets,
which come from NJT's pricing sheet: printed prices are masked (Hard rule 5).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta

import httpx
from fastapi.testclient import TestClient

from purchase_agent.config import ROOT, get_secrets, get_settings
from purchase_agent.core.channel import fake_meta
from purchase_agent.core.channel.meta_cloud import MetaCloud
from purchase_agent.core.llm import LLM
from purchase_agent.core.store import Store
from purchase_agent.jobs import IST, Jobs, output_sheet, read_sheet, sync_sheet
from purchase_agent.njt import sources
from purchase_agent.njt.decide import PENDING_REPLIES
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.pricing import PriceTemplate
from purchase_agent.njt.replies import shorthand
from purchase_agent.pipeline import Pipeline

TRADER = fake_meta.TRADER
BUYER = "+919833333333"  # an invented NJT buyer who gets alerts (DEC-049)
DB = ROOT / "data" / "processed" / "simulate.db"
OFFER = ("Dell Latitude 5490 laptop i5 8th 8/256 14 inch non touch, all working, no graphics card, "
         "10 pcs, 30k per pc +gst")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Play an invented conversation through the live path on the fake.")
    ap.add_argument("--no-sheet", action="store_true", help="simulate the buyer's approval instead of using the test sheet")
    ap.add_argument("--pushes", action="store_true", help="B3: push, follow-up, a reply linked to the push, LIST, STOP")
    ap.add_argument("--documents", action="store_true", help="B4: a 2-page PDF list, a PDF with no offers, an Excel list")
    ap.add_argument("--asks", action="store_true", help="DEC-046: an automatic counter and the trader's questions")
    ap.add_argument("--alerts", action="store_true", help="DEC-049: digests and the daily summary to an invented buyer")
    args = ap.parse_args()
    os.environ["AGENT_SENDING_ENABLED"] = "true"  # this process only
    get_secrets.cache_clear()
    base = get_settings()
    if base.channel["provider"] != "fake":
        raise SystemExit("the simulator runs on the fake only (channel.provider: fake)")
    s = base.model_copy(update={"channel": {**base.channel, "allowed_test_recipients": [f"+{TRADER}"]},
                                "pushes": {**base.pushes, "enabled": True, "max_requirements_per_push": 2,
                                           "every_days": 0, "max_follow_ups": 1},
                                "media": {**base.media, "store": "local"}})  # the scenario sends by hand; its invented files stay off NJT's Drive
    if args.alerts:  # this process only: alerts on, to an invented buyer who is allowlisted like the invented trader
        s = s.model_copy(update={"alerts": {**s.alerts, "enabled": True, "recipients": [BUYER]},
                                 "channel": {**s.channel, "allowed_test_recipients": [f"+{TRADER}", BUYER]}})
    if args.asks:  # this process only, invented offers: pricing rules taken as confirmed, so a counter may go on its own
        s = s.model_copy(update={"pricing": s.pricing.model_copy(update={"rules_confirmed": True})})
    DB.unlink(missing_ok=True)
    store = Store(DB)
    fake = TestClient(fake_meta.app, base_url=s.channel["fake_base_url"])  # the fake's API in this process

    def through_fake(request: httpx.Request) -> httpx.Response:
        r = fake.request(request.method, str(request.url), headers=dict(request.headers), content=request.content)
        return httpx.Response(r.status_code, headers=r.headers, content=r.content)

    channel = MetaCloud(s.channel["fake_base_url"], s.channel["meta"]["api_version"], fake_meta.PHONE_NUMBER_ID, "fake",
                        IST, transport=httpx.MockTransport(through_fake))
    key = get_secrets().openai_api_key
    if not key:
        raise SystemExit("OPENAI_API_KEY isn't set")
    pipe = Pipeline(s, PriceTemplate.load(s.pricing, *sources.pricing_paths(s)), LLM(s.llm, key.get_secret_value()),
                    Demand.load(ROOT / "eval" / "synthetic" / "to_purchase.csv", s.demand), check_specs=True)
    jobs = Jobs(s, store, channel, pipe)
    sheet = None if args.no_sheet else output_sheet(s)
    clock = datetime.now(IST) - timedelta(hours=2)
    if args.alerts:  # daytime, whenever it runs: alerts keep quiet hours
        clock = clock.replace(hour=11, minute=0, second=0, microsecond=0)
    quiet = timedelta(seconds=s.conversation["quiet_window_seconds"] + 15)

    def trader(text: str) -> None:
        nonlocal clock
        clock += timedelta(seconds=30)
        store.add_event("meta", "inbound", json.dumps(fake_meta.inbound_body(text, at=clock)))
        print(f"\n  trader  {mask(text)}")

    def advance(hours: float) -> None:
        nonlocal clock
        clock += timedelta(hours=hours)

    def run(approve: str | None = None) -> None:
        nonlocal clock
        clock += quiet
        approvals = []
        if sheet:
            time.sleep(20)  # real time between passes: Google Sheets allows 60 reads a minute
            if approve:
                tick(sheet, approve)
            approvals = read_sheet(sheet, jobs.talk)
        elif approve:
            approvals = [{"reply_id": approve, "approve": "TRUE"}]
        jobs.talk.sending_enabled = True  # stands in for the Control tab's tick
        jobs.talk.traders, jobs.talk.sheet_read = traders, True  # the Traders tab, read
        jobs.run(now=clock, approvals=approvals)
        if sheet:
            sync_sheet(s, store, sheet, "")
        for row in store.outgoing(("sent", "waiting", "blocked", "suggested", "failed")):
            if row["reply_id"] not in shown:
                shown.add(row["reply_id"])
                print(f"  agent   [{row['action']}, {row['mode']}, {row['status']}] {mask(row['edited_text'] or row['text'])}"
                      + (f"  ({row['detail']})" if row["detail"] else ""))
        for o in store.offers(None, ("open", "winning_pending_confirmation", "lost", "escalated", "human_handling")):
            print(f"          offer {o['thread_id'][-12:]}: {o['status']}, outcome {o['record']['outcome']}, "
                  f"waits on {o['state']['waiting']}")

    shown: set[str] = set()
    traders = {TRADER: {"phone": f"+{TRADER}", "name": "Invented Trader", "opted_in": "TRUE", "agent_enabled": "TRUE",
                        "pilot": "TRUE"}}
    if args.pushes:
        return pushes_scenario(store, jobs, traders, trader, run, lambda: clock, advance)
    if args.alerts:
        def photo() -> None:
            nonlocal clock
            clock += timedelta(seconds=30)
            store.add_event("meta", "inbound", json.dumps(fake_meta.inbound_body("", kind="image", at=clock)))
            print("\n  trader  [a photo]")

        return alerts_scenario(store, trader, photo, run, advance, lambda: clock)
    if args.asks:
        traders[TRADER]["auto_counter"] = "TRUE"  # NJT ticks the traders whose counters may go on their own
        return asks_scenario(s, store, jobs, trader, run)
    if args.documents:
        def send_file(name: str, caption: str = "") -> str:
            nonlocal clock
            clock += timedelta(seconds=30)
            body = fake_meta.inbound_body(caption, kind="document", at=clock, file=name)
            store.add_event("meta", "inbound", json.dumps(body))
            print(f"\n  trader  [{name}] {caption}")
            return body["entry"][0]["changes"][0]["value"]["messages"][0]["id"]

        return documents_scenario(store, send_file, run)

    trader(OFFER)
    run()                                    # → asks Grade A or As Is (auto)
    trader("A grade")
    run()                                    # → counter at target, a draft for a buyer (approve)
    draft = next(r for r in store.outgoing(("waiting",)) if r["action"] == "counter_at_target")
    run(approve=draft["reply_id"])           # → the buyer ticks approve: the counter goes
    sent = next(r for r in store.outgoing(("sent",)) if r["action"] == "counter_at_target")
    counter = next(o for o in store.offers(None, ("open",)))["state"]["last_counter"]
    trader(f"{shorthand(counter)} final, +gst")
    run()                                    # → Winning, then the first Grade A check
    won = store.offers(None, ("winning_pending_confirmation",))
    trader("No paint scratches, body clean")
    run()                                    # → still Winning (the answer only adds the detail), next check
    still = store.offers(None, ("winning_pending_confirmation",))
    counters = [r for r in store.outgoing(("sent", "waiting")) if r["action"] == "counter_at_target"]
    print(f"\nWinning offers: {len(won)}, after the check answer: {len(still)}; counters: {len(counters)}; "
          f"sends recorded by the fake: {fake_meta.SENT}")
    ok = won and still and len(counters) == 1
    print("B2 loop: " + ("PASS" if ok else "FAIL: no offer reached Winning, or it didn't stay there"))


def pushes_scenario(store, jobs, traders, trader, run, clock, advance) -> None:
    """B3's "done when", on the fake: the dry run; a push and a follow-up delivered; the reply links to the
    requirement. Also: LIST as the first reply sends the list once; STOP twice confirms once."""
    jobs.talk.traders, jobs.talk.sending_enabled, jobs.talk.sheet_read = traders, True, True
    demand = jobs.pipe.demand
    dry = jobs.pushes.push(demand, clock(), dry_run=True)
    stored_after_dry_run = len(store.pushes())
    rows = jobs.pushes.push(demand, clock(), dry_run=False)
    print()
    print(f"  push    to {len(rows)} trader(s) ({len(dry)} in the dry run): {rows[0]['summary'] if rows else '-'}")
    jobs.pushes.p.update(every_days=3, default_hour=clock().astimezone(IST).hour, quiet_hours=None)  # DEC-163: due now
    jobs.pushes.scheduled(demand, clock())   # → the list went just now: not due for 3 days, nothing sent
    jobs.pushes.scheduled(demand, clock())   # → this hour has run: not again
    jobs.pushes.p["every_days"] = 0
    midday = (len(store.pushes()), store.db.execute("SELECT COUNT(*) FROM push_runs WHERE slot LIKE 'lists %:00'").fetchone()[0])
    advance(25)
    run()                                    # → the follow-up (the trader hasn't written)
    trader("LIST")
    run()                                    # → the push counts as replied; the full list goes, once
    trader("HP EliteBook 840 G6 laptop i5 8th 8/256 14 inch non touch, all working, no graphics card, A grade, "
           "30 pcs, 40k per pc +gst")
    run()                                    # → linked to the push and its requirement
    trader("STOP")
    run()                                    # → opted out, one confirmation
    trader("stop")
    run()                                    # → no second confirmation
    again = jobs.pushes.push(demand, clock(), dry_run=False)
    push = store.pushes()[0]
    linked = [json.loads(r[0]) for r in store.db.execute("SELECT body FROM records")
              if json.loads(r[0]).get("push_id") == push["push_id"]]
    sent = [r["action"] for r in store.outgoing(("sent",))]
    checks = {
        "dry run: one trader, nothing stored": len(dry) == 1 and stored_after_dry_run == 0,
        "push sent": push["status"] == "sent",
        "follow-up sent": push["follow_up"] == "sent",
        "scheduled (DEC-163): the hour runs once; the list just went, so nothing sent": midday == (1, 1),
        "LIST as the first reply: the list sent once": sent.count("requirement_list") == 1,
        "reply linked to the push": bool(push["replied_at"]) and bool(linked),
        "matched to the pushed requirement": any("matched_pushed_requirement" in (r.get("flags") or "") for r in linked),
        "STOP twice: opted out, confirmed once": sent.count("opt_out_confirmation") == 1 and TRADER in store.opted_out(),
        "no push after STOP": not again,
    }
    print()
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    print(f"counts: {jobs.counts}")
    print("B3 loop: " + ("PASS" if all(checks.values()) else "FAIL"))


def alerts_scenario(store, trader, photo, run, advance, clock) -> None:
    """DEC-049 on the fake: a digest of what needs a person, none again within 30 minutes, the next one naming only
    what's new, nothing in quiet hours (the next morning's digest catches up), and the day's summary once."""
    def sent(kind: str) -> list[str]:
        return [r[0] for r in store.db.execute("SELECT text FROM alerts WHERE kind = ? AND status = 'sent' ORDER BY created_at",
                                               (kind,))]

    photo()                                  # → an escalation
    trader("payment kab karoge?")            # → Trader Questions
    trader(OFFER)                            # → priced, a counter for a buyer to approve (rules not confirmed)
    run()
    first = sent("digest")
    run()                                    # nothing new, and within 30 minutes
    again = sent("digest")
    advance(0.6)
    photo()
    run()                                    # → a digest naming only the new escalation
    second = sent("digest")
    advance(22 - clock().hour - clock().minute / 60)
    photo()
    run()                                    # 22:00: quiet hours
    night = sent("digest")
    advance(24 - clock().hour + 9 + 5 / 60)  # the next day, 09:05
    run()                                    # → the night's escalation, and the summary of the day before
    morning, summary = sent("digest"), sent("summary")
    run()
    for t in sent("digest") + sent("summary"):
        print(f"  alert   {t}")
    checks = {
        "a digest names the escalation and the question": len(first) == 1 and all(
            w in first[0] for w in ("1 escalation", "1 trader question")),
        "nothing again within 30 minutes": again == first,
        "the next digest names only what's new": len(second) == 2 and "escalation" in second[1]
                                                 and "question" not in second[1],
        "nothing in quiet hours": night == second,
        "the morning digest catches up": len(morning) == 3 and morning[2].startswith("1 escalation"),
        "the day's summary, once (none for an empty day)": len(summary) == 1 and len(sent("summary")) == 1
                                                           and "1 offer item" in summary[0],
    }
    print()
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    print("alerts loop: " + ("PASS" if all(checks.values()) else "FAIL"))


def asks_scenario(s, store, jobs, trader, run) -> None:
    """DEC-046 on the fake: a clean counter goes on its own; "thoda badhao" gets a request for their best price; a
    payment question gets the holding reply and a Trader Questions row, a second one no second hold; a plain question an
    LLM draft for approval (or a person); "koi requirement?" the requirement list. The trader's price is set from
    NJT's target (15% above it) so the counter's gates hold; it is never printed (Hard rule 5)."""
    from purchase_agent.njt.pricing import PriceQuery, target_for

    q = PriceQuery(device_type="laptop", brand="Dell", model="Latitude 5490", cpu_vendor="intel", cpu_tier="i5", cpu_gen=8,
                   ram_gb=8, storage_gb=256, storage_type="ssd", screen_in=14, touch=False, working=True, gpu_gb=0)
    _, target, _ = target_for(jobs.pipe.sheet.price(q), "grade_a", s.pricing)
    price = round(target * 1.15 / 100) * 100
    trader(f"Dell Latitude 5490 laptop i5 8th 8/256 ssd 14 inch non touch, all working, no graphics card, A grade, "
           f"10 pcs, {price / 1000:g}k per pc cash")  # as "17.3k", so mask() hides it
    run()                                    # → a counter, on its own
    trader("thoda badhao bhai")
    run()                                    # → please share your best price
    trader("payment kab karoge?")
    run()                                    # → the holding reply, and Trader Questions
    trader("aur advance milega kya?")
    run()                                    # → Trader Questions, no second hold
    trader("ye NewJaisa ka purchase number hai na?")
    run()                                    # → an LLM draft for approval, or a person
    trader("koi requirement hai abhi?")
    run()                                    # → the requirement list
    rows = store.outgoing(("sent", "waiting", "suggested", "blocked", "failed", "unconfirmed"))
    by = {}
    for r in rows:
        by.setdefault(r["action"], []).append(r)
    asks = store.asks(None, ("open", "replying", "answered", "needs_reply", "buyer_replied"))
    kinds = {a["kind"]: a["status"] for a in asks}
    counter = (by.get("counter_at_target") or [{}])[0]
    checks = {
        "a clean counter went on its own": counter.get("mode") == "auto" and counter.get("status") == "sent",
        "'thoda badhao': asked for their best price": [r["status"] for r in by.get("ask_best_price", [])] == ["sent"],
        "payment and advance: Trader Questions": [a["status"] for a in asks if a["kind"] == "payment_pickup_po"] == ["needs_reply"] * 2,
        "one holding reply, not two": [r["status"] for r in by.get("escalation_hold", [])] == ["sent"],
        "a plain question: a draft for approval, or a person": bool(by.get("llm_reply")) and by["llm_reply"][0]["mode"] == "approve"
                                                               and kinds.get("other") == "replying" or kinds.get("other") == "needs_reply",
        "no question left open or lost": all(a["status"] in ("answered", "replying", "needs_reply") for a in asks),
        "'koi requirement?': the requirement list": any(r["status"] == "sent" for r in by.get("requirement_list", [])),
    }
    print(f"\n  asks: {[(a['kind'], a['status'], a['action']) for a in asks]}")
    print(f"  split: {store.autonomy_counts('2000')}")
    print()
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    print("asks loop: " + ("PASS" if all(checks.values()) else "FAIL"))


def documents_scenario(store, send_file, run) -> None:
    """B4's "done when", on the fake: a 2-page invented list becomes priced rows; a PDF with no offers
    escalates. Also an invented Excel list, and the agent's part: no counter for a list (DEC-026), and any
    question only a suggestion for a buyer (autonomy.document_items)."""
    pdf = send_file("stock_list_2_pages.pdf")
    run()
    profile = send_file("company_profile.pdf", "our company details")
    run()
    sheet = send_file("stock_list.xlsx", "latest stock")
    run()
    register = send_file("inspection_register.xlsx", "Lot 9001 full lot")  # DEC-091: 1,200 units, one row each
    run()
    by = {m: store.records_for(m) for m in (pdf, profile, sheet, register)}
    items = {m: [r for r in rs if r.get("item_index") is not None] for m, rs in by.items()}
    own = {m: next((r for r in rs if r["record_id"].endswith("-att")), {}) for m, rs in by.items()}
    for m, name in ((pdf, "PDF list"), (profile, "company profile"), (sheet, "Excel list"), (register, "register")):
        outcomes = dict(Counter(r["outcome"] for r in items[m]))
        print(f"  {name}: file record {own[m].get('status')} / {own[m].get('outcome')} ({own[m].get('tab')}); "
              f"{len(items[m])} items {outcomes}")
    pdf_items, sheet_items = items[pdf], items[sheet]
    sent = [r for r in store.outgoing(("sent", "sending", "unconfirmed"))]
    drafts = store.outgoing(("waiting", "suggested", "blocked", "failed", "sent", "sending", "unconfirmed", "cancelled"))
    checks = {
        "2-page PDF: rows read from both pages": {r.get("page") for r in pdf_items} >= {1, 2},
        "2-page PDF: rows priced": sum(r.get("quote_as_is_inr") is not None for r in pdf_items) >= len(pdf_items) // 2 > 0,
        "every item has an outcome and a tab": all(r["outcome"] and r["tab"] for rs in items.values() for r in rs),
        "PDF with no offers: escalated as pdf_no_items": own[profile].get("status") == "pdf_no_items"
                                                         and own[profile].get("tab") == "Escalations",
        "Excel list: rows read, with their row numbers": bool(sheet_items) and all(r.get("row") for r in sheet_items),
        "no counter for a list (DEC-026)": not any(d["action"] == "counter_at_target" for d in drafts),
        "each list is one lot, on the Lots tab (DEC-091)": all(own[m].get("status") == "lot_quoted" and own[m].get("tab") == "Lots"
                                                               for m in (pdf, sheet, register)),
        "register: every unit in the quotation, grouped by config": (own[register].get("lot") or {}).get("units") == 1200
            and (own[register].get("lot") or {}).get("units_match_file") and len(items[register]) < 120,
        "register: quotation written": bool((own[register].get("lot") or {}).get("quotation")),
        "a list's replies are suggestions; only its holding reply (and the day's greeting, DEC-067) goes":
            all(d["action"] in ("list_hold", "greeting") for d in sent)
            and all(d["mode"] == "suggest" for d in drafts if d["action"] not in ("list_hold", "greeting")),
    }
    print()
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    print("B4 loop: " + ("PASS" if all(checks.values()) else "FAIL"))


def mask(text: str) -> str:
    """The text with its amounts hidden (17.5k, Rs 17,500): targets come from NJT's pricing sheet (Hard rule 5)."""
    return re.sub(r"(?:rs\.?\s*|₹\s*)?\b\d[\d,]*(?:\.\d+)?\s*k\b|(?:rs\.?|₹)\s*\d[\d,]*", "[price]", text, flags=re.I)


def tick(sheet, reply_id: str) -> None:
    """Tick approve on a draft in the test sheet's Approve Replies, as a buyer would."""
    ws = sheet.book.worksheet(PENDING_REPLIES.name)
    values = ws.get_all_values()
    col = values[sheet.h - 1].index("approve") + 1
    row = next(n for n, v in enumerate(values, start=1) if v and v[0] == reply_id)
    ws.update_cell(row, col, True)


if __name__ == "__main__":
    main()
