"""Message profile of exported chats: aggregates only (spec §5.2). Chats appear as chat0, chat1…,
never by name, and no message text is printed or written.

    uv run python -m purchase_agent.profile --chat data/raw/whatsapp --out docs/reports/profile.md

Reads the exports directly until the store exists (A4). Sender roles come from senders.njt_senders
in config plus --staff; everyone else is counted as "other" (traders, or NJT staff not listed yet).
"Looks like an offer" is a rough text pattern (a config word and a price), not extraction.
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from purchase_agent.config import ROOT, get_settings
from purchase_agent.core.message import Message
from purchase_agent.core.whatsapp_export import chat_files, parse_file

_CONFIG = re.compile(r"\b(i[3579]|ryzen|core\s*m|\d+\s*(gb|tb)|\d{1,2}\s*/\s*\d{3,4}|ssd|hdd|\d{1,2}(st|nd|rd|th)\s*gen)\b", re.I)
_PRICE = re.compile(r"\b(\d{1,3}(\.\d)?\s*k|\d{4,6}|\d+(\.\d+)?\s*(lakh|lac|l))\b|₹|\brs\b", re.I)


def _offer_like(text: str) -> bool:
    return bool(_CONFIG.search(text) and _PRICE.search(text))


def _multi_item(text: str) -> bool:
    return sum(1 for line in text.splitlines() if _CONFIG.search(line)) >= 2


def _pct(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "-"


def _quantiles(values: list[int]) -> str:
    if len(values) < 2:
        return "-"
    q = statistics.quantiles(values, n=10)
    return f"median {statistics.median(values):.0f}, 90th pct {q[8]:.0f}, max {max(values)}"


def profile(chats: list[list[Message]], skipped: int, unparsed: int) -> str:
    rows, out = [], []
    every = [m for c in chats for m in c]
    for i, ms in enumerate(chats):
        senders = {m.sender for m in ms if m.sender}
        roles = Counter(m.sender_role for m in ms)
        other = [m for m in ms if m.sender_role in ("trader", "unknown")]
        days = Counter(m.sent_at.date() for m in ms)
        rows.append(
            f"| chat{i} | {'group' if len(senders) > 2 else 'one-to-one'} ({len(senders)} senders) | {len(ms)} "
            f"| {roles['staff']} | {len(other)} | {roles['system']} "
            f"| {min(days):%d %b} – {max(days):%d %b} | {len(days)} | {max(days.values())} "
            f"| {sum(_offer_like(m.text) for m in other)} |"
        )
    other = [m for m in every if m.sender_role in ("trader", "unknown")]
    text_other = [m for m in other if m.msg_type == "text"]
    att = Counter(m.attachment_kind for m in every if m.attachment_kind)
    att_other = Counter(m.attachment_kind for m in other if m.attachment_kind)
    types = Counter("system" if m.msg_type == "system" else "attachment" if m.attachment_kind else
                    "deleted" if m.deleted else "text" for m in every)
    offers = [m for m in other if _offer_like(m.text)]
    multi_line = sum("\n" in m.text for m in text_other)
    out += [
        "# Message profile",
        "",
        f"Generated {date.today():%d %b %Y} by `purchase_agent.profile` from {len(chats)} exported chats. "
        "Aggregates only; chats are numbered, never named.",
        "",
        "Sender roles: \"staff\" = NJT's senders in `senders.njt_senders` and `senders.njt_senders_file`; \"other\" = everyone else "
        "(traders, or NJT staff not listed yet). \"Looks like an offer\" is a rough text pattern "
        "(a config word such as i5/8gb/256 plus a price), not the LLM extraction.",
        "",
        "## Per chat",
        "",
        "| Chat | Type | Messages | Staff | Other | System | Dates | Active days | Max per day | Other: looks like an offer |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *rows,
        "",
        "## All chats",
        "",
        f"- **Messages:** {len(every)}; parser: {unparsed} unparsed lines, {skipped} encryption notices skipped.",
        f"- **Kinds:** text {_pct(types['text'], len(every))}, attachment {_pct(types['attachment'], len(every))}, "
        f"system {_pct(types['system'], len(every))}, deleted {_pct(types['deleted'], len(every))}.",
        f"- **Attachments:** {dict(att.most_common())}. From \"other\" senders: {dict(att_other.most_common())}. "
        "\"other\" is an export without its media (\"<Media omitted>\", \"document omitted\"): its type is unknown. "
        "Exports with media name each file, so PDFs and spreadsheets are told apart.",
        f"- **With a caption:** {sum(1 for m in every if m.attachment_kind and m.text)} of {sum(att.values())} attachments.",
        f"- **Forwarded:** {sum(bool(m.forwarded) for m in every)} messages ({_pct(sum(bool(m.forwarded) for m in every), len(every))}).",
        f"- **Text length, \"other\" senders (characters):** {_quantiles([len(m.text) for m in text_other])}.",
        f"- **Multi-line:** {_pct(multi_line, len(text_other))} of their text messages.",
        f"- **Looks like an offer:** {len(offers)} of {len(other)} \"other\" messages ({_pct(len(offers), len(other))}); "
        f"{sum(_multi_item(m.text) for m in offers)} of those list several configs.",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Profile exported chats (aggregates only).")
    ap.add_argument("--chat", action="append", required=True, type=Path, help="export file or folder; repeatable")
    ap.add_argument("--staff", action="append", default=[], help="NJT staff sender name as in the export; repeatable")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "reports" / "profile.md")
    args = ap.parse_args()
    staff = get_settings().staff_senders() | set(args.staff)
    results = [parse_file(f, staff or None) for f in chat_files(args.chat)]
    report = profile([r.messages for r in results], sum(len(r.skipped) for r in results),
                     sum(len(r.unparsed) for r in results))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
