"""The metrics NJT asked for (logging design, 23 Nov; DEC-221), read from the daily tables (njt/shaping.py) for a
date range: how fast the agent answers and where the time goes, what the AI costs per message and per deal, how long
an offer takes to settle, and how often a person stepped in. Aggregates only, as Markdown.

    uv run python -m purchase_agent.njt.metrics --from 2026-11-25 --to 2026-11-28 [--root <shaped folder>] [--out f.md]

The tables are read where the agent writes them (<capture.dir>/shaped/v1), or from a copy of the bucket's shaped/v1
(--root). Each day's rows are that day's: nothing is counted twice; an offer's thread is counted once, as it last
stood.
"""
from __future__ import annotations

import argparse
import gzip
import json
import statistics
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from purchase_agent.config import ROOT, get_settings

WINNING = ("winning_pending_confirmation", "bought")
TO_A_PERSON = ("escalated", "human_handling")


def rows(root: Path, table: str, start: date, end: date) -> list[dict]:
    out = []
    day = start
    while day <= end:
        f = root / table / f"date={day.isoformat()}" / "part-0.jsonl.gz"
        if f.exists():
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                out += [json.loads(line) for line in fh if line.strip()]
        day += timedelta(days=1)
    return out


def _median(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def _s(x: float | None, unit: str = "s") -> str:
    if x is None:
        return "–"
    if unit == "s":
        return (f"{x:.1f} s" if x < 10 else f"{x:.0f} s" if x < 120 else f"{x / 60:.0f} min" if x < 7200
                else f"{x / 3600:.1f} h")
    return f"{x:.1f} {unit}"


def _share(n: int, d: int) -> str:
    return f"{n} of {d} ({n / d:.0%})" if d else "–"


def _sent_speed(timings: list[dict]) -> list[str]:
    """DEC-222 (4): from the agent's own send records (30 Nov on): a trader's message to the answer sent, and why the
    slower answers waited. The agent's own messages (nudges, reminders, lists) are not answers."""
    sent = [x for x in timings if x.get("waited_for") != "agent-started" and x.get("reply_seconds") is not None]
    if not sent:
        return []
    secs = [float(x["reply_seconds"]) for x in sent]
    slow = Counter(x.get("waited_for") or "only the quiet window, the reading and the passes"
                   for x in sent if float(x["reply_seconds"]) > 60)
    return [f"- From the agent's send records: a trader's message to the answer sent: median {_s(_median(secs))}, "
            f"9 in 10 within {_s(_pct(secs, 0.9))}; within a minute: {_share(sum(1 for x in secs if x <= 60), len(secs))}",
            "- The answers over a minute, why they waited: " + ("; ".join(f"{k}: {n}" for k, n in slow.most_common())
                                                               or "none")]


def report(root: Path, start: date, end: date) -> str:
    t = {name: rows(root, name, start, end) for name in ("messages", "agent_timings", "llm_usage", "negotiations",
                                                       "conversations", "human_actions", "daily_metrics", "offers",
                                                       "reply_timings")}
    days = [d for d in t["daily_metrics"] if d.get("messages_in")]
    msgs_in = [m for m in t["messages"] if m.get("direction") == "inbound" and m.get("sender_role") == "trader"]
    replies = [float(m["agent_reply_seconds"]) for m in msgs_in if m.get("agent_reply_seconds") is not None]
    timings = t["agent_timings"]
    llm = [u for u in t["llm_usage"] if u.get("status", "ok") == "ok" and not u.get("cache_hit")]
    cost = sum(float(u.get("cost_usd") or 0) for u in llm)
    threads: dict[str, dict] = {}
    for n in sorted(t["negotiations"], key=lambda n: n.get("ended_at") or n.get("started_at") or ""):
        threads[n["thread_id"]] = n  # as it last stood
    winning = [n for n in threads.values() if n.get("status") in WINNING]
    to_person = [n for n in threads.values() if n.get("status") in TO_A_PERSON]
    convs = t["conversations"]
    out = [f"# The agent's metrics, {start:%d %b} to {end:%d %b %Y}", "",
           "From the daily tables of the data capture; aggregates only.", ""]
    out += ["## Volume", "",
            f"- Trader messages in: {len(msgs_in)}; the agent's messages out: "
            f"{sum(1 for m in t['messages'] if m.get('direction') == 'outbound' and m.get('sender_role') == 'agent')}; "
            f"buyers' messages from the app: {sum(1 for m in t['messages'] if m.get('direction') == 'echo')}",
            f"- Traders active a day (average): {statistics.mean(d.get('traders_active') or 0 for d in days):.0f}" if days else "",
            f"- Offer threads: {len(threads)}; Winning: {len(winning)}",
            f"- Coverage (every trader message recorded): lowest day {min(d.get('coverage') or 0 for d in days):.0%}" if days else "",
            ""]
    out += ["## How fast the agent answers", "",
            f"- A trader's message to the agent's reply: median {_s(_median(replies))}, 9 in 10 within {_s(_pct(replies, 0.9))} "
            f"({len(replies)} replies)",
            f"- Within a minute: {_share(sum(1 for x in replies if x <= 60), len(replies))}; within five: "
            f"{_share(sum(1 for x in replies if x <= 300), len(replies))}",
            "- Where the time goes (median per message):",
            f"  - waiting for the trader to finish (the quiet window, on purpose): "
            f"{_s(_median([float(x['quiet_waited_seconds']) for x in timings if x.get('quiet_waited_seconds') is not None]))}",
            f"  - reading it (the AI): {_s(_median([float(x['llm_seconds']) for x in timings if x.get('llm_seconds') is not None]))}",
            f"  - recording and deciding once it is read (messages are read ahead, in parallel): "
            f"{_s(_median([float(x['handled_seconds']) for x in timings if x.get('handled_seconds') is not None]))}",
            *_sent_speed(t["reply_timings"]),
            ""]
    by_purpose = Counter()
    for u in llm:
        by_purpose[u.get("purpose") or "other"] += float(u.get("cost_usd") or 0)
    out += ["## What the AI costs", "",
            f"- {len(llm)} calls (answers from the cache are free and not counted), ${cost:.2f} in all; "
            f"{sum(int(u.get('input_tokens') or 0) for u in llm):,} tokens in, "
            f"{sum(int(u.get('output_tokens') or 0) for u in llm):,} out",
            f"- Per trader message: ${cost / len(msgs_in):.3f}" if msgs_in else "- Per trader message: –",
            f"- Per offer thread: ${cost / len(threads):.3f}" if threads else "- Per offer thread: –",
            f"- Per Winning offer: ${cost / len(winning):.2f} ({len(winning)} Winning)" if winning else "- Per Winning offer: –",
            "- By use: " + ", ".join(f"{p} ${c:.2f}" for p, c in by_purpose.most_common(6)), ""]
    hours = {}
    for label, keep in (("Winning", lambda n: n.get("status") in WINNING), ("Lost", lambda n: n.get("status") == "lost"),
                        ("to a person", lambda n: n.get("status") in TO_A_PERSON),
                        ("closed, not needed", lambda n: n.get("status") == "closed")):
        hs = [float(n["hours"]) for n in threads.values() if keep(n) and n.get("hours") is not None]
        hours[label] = (len(hs), _median(hs))
    out += ["## How long an offer takes to settle (its first message to its outcome, median)", "",
            *[f"- {label}: {_s(h, 'h') if h is not None else '–'} ({n} threads)" for label, (n, h) in hours.items()], ""]
    kinds = Counter(a.get("kind") for a in t["human_actions"])
    out += ["## How often a person stepped in", "",
            f"- Chats the agent handled alone, a chat a day (requirement lists and greetings too): "
            f"{_share(sum(1 for c in convs if c.get('agent_only')), len(convs))}",
            f"- Offer threads that went to a person: {_share(len(to_person), len(threads))} "
            f"(escalated {sum(1 for n in to_person if n.get('status') == 'escalated')}, "
            f"a buyer's {sum(1 for n in to_person if n.get('status') == 'human_handling')})",
            f"- Drafts left for a buyer's tick: {sum(int(c.get('drafts_for_a_buyer') or 0) for c in convs)}; "
            f"approved {sum(int(d.get('approvals') or 0) for d in days)}, edited {sum(int(d.get('edits') or 0) for d in days)}",
            "- A person's actions: " + (", ".join(f"{k.replace('_', ' ')} {n}" for k, n in kinds.most_common()) or "none"),
            ""]
    return "\n".join(line for line in out if line is not None)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="The agent's metrics from the daily tables, for a date range.")
    p.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD, India time")
    p.add_argument("--to", dest="end", required=True, help="YYYY-MM-DD, inclusive")
    p.add_argument("--root", type=Path, help="the shaped tables' folder (default: <capture.dir>/shaped/v1)")
    p.add_argument("--out", type=Path, help="also write the report here")
    a = p.parse_args()
    root = a.root or ROOT / str((get_settings().capture or {}).get("dir", "data/capture")) / "shaped" / "v1"
    text = report(root, date.fromisoformat(a.start), date.fromisoformat(a.end))
    print(text)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
