"""Traders' WhatsApp groups on Meta's Cloud API (DEC-125): making them, and who gets in.

    uv run python -m purchase_agent.njt.groups --create   # ask Meta for a group for each Trader Groups row without one
    uv run python -m purchase_agent.njt.groups --apply    # act on Meta's group events now (serve does it every pass)

A group is made with join approval on. Meta answers with a group_create event, which puts the group's id and invite
link on its row; NJT shares the link from their phones. A join request from a number on the row (trader_numbers,
njt_members) is approved; anyone else's goes to Escalations once and waits: a person who adds their number to the
row lets them in on the next pass. Groups are invite-only, so the agent never adds anyone itself.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from purchase_agent.njt.decide import ESCALATIONS, TABS, TRADER_GROUPS_TAB
from purchase_agent.core import capture

IST = timezone(timedelta(hours=5, minutes=30))
ASKED = "group asked of Meta"
_ESCALATIONS = next(t for t in TABS if t.name == ESCALATIONS)


def _digits(value: str | None) -> str:
    return "".join(c for c in value or "" if c.isdigit())


def member(entry: str) -> str:
    """A person as written on the Trader Groups tab: Meta's business-scoped id as it is, a number by its digits."""
    entry = entry.strip()
    return entry if re.fullmatch(r"[A-Z]{2}\.[A-Za-z0-9]+", entry) else _digits(entry)


def members(row: dict, *columns: str) -> set[str]:
    return {m for c in columns for m in map(member, str(row.get(c) or "").split(",")) if m}


def _id(row: dict) -> str:
    return str(row.get("group_id") or "").strip()


def _stamp(now: datetime) -> str:
    return now.astimezone(IST).strftime("%d %b %H:%M")


def _noted(text: str):
    """A notes cell with a line added, not replaced."""
    return lambda old: f"{old}\n{text}" if str(old or "").strip() else text


def create_missing(sheet, channel, now: datetime) -> list[str]:
    """Asks Meta for a group (join approval on) for each row with a name, no group id and no request yet. The id and
    invite link come later, in Meta's group_create event (apply_events). Delete the row's note to ask again."""
    done, asked = [], set()
    for row in sheet.rows(TRADER_GROUPS_TAB):
        name = str(row.get("group_name") or "").strip()
        if not name or _id(row) or ASKED in str(row.get("notes") or "") or name in asked:
            continue
        channel.create_group(name[:128], approval=True)  # Meta's limit on a group's name
        asked.add(name)
        sheet.set_where(TRADER_GROUPS_TAB, "group_name", lambda v, n=name: str(v or "").strip() == n,
                        {"notes": _noted(f"{_stamp(now)}: {ASKED}; its id and invite link come with Meta's answer "
                                         "(delete this line to ask again)")})
        done.append(f"asked Meta for the group {name!r}")
    return done


def _participants(details: dict) -> int:
    """How many people a participants event names (added_participants, or the list a removal carries)."""
    return sum(len(v) for k, v in details.items() if k.endswith("participants") and isinstance(v, list))


def _waiting(sheet, row: dict, details: dict, now: datetime) -> None:
    who = details.get("wa_id") and f"+{_digits(details['wa_id'])}" or "a member who shares no number"
    sheet.upsert(ESCALATIONS, [{
        "offer_id": f"join:{details.get('join_request_id')}", "date": _stamp(now), "trader": row.get("trader") or "",
        "reason": "join request from someone not on the group's row",
        "summary": f"{row.get('group_name') or 'a group'}: {who} asked to join", "media_link": "",
        "suggested_next_step": "If they belong in the group, add their number to the group's row on Trader Groups "
                               "(trader_numbers or njt_members): the agent then lets them in. Otherwise leave it."}],
        _ESCALATIONS.columns, _ESCALATIONS.buyer_columns)


def apply_events(sheet, channel, store, now: datetime, rows: list[dict] | None = None,
                 approve_listed: bool = True) -> Counter:
    """Meta's group events, kept by the webhook: a new group's id and invite link onto its row; join requests from
    people on the row approved, others to Escalations (once) to wait for a person; members joining or leaving counted.
    rows: the Trader Groups tab as this pass read it (else it is read here)."""
    counts: Counter = Counter()
    events = store.group_events(unhandled=True)
    if not events:
        return counts
    rows = sheet.rows(TRADER_GROUPS_TAB) if rows is None else [dict(r) for r in rows]
    by_id = {_id(r): r for r in rows if _id(r)}
    revoked = {e["details"].get("join_request_id") for e in events if e["type"] == "group_join_request_revoked"}
    for event in events:
        gid, kind, details = event["group_id"], event["type"], event["details"]
        row = by_id.get(gid)
        if kind == "group_create":
            name = str(details.get("subject") or "").strip()
            row = next((r for r in rows if str(r.get("group_name") or "").strip() == name and not _id(r)), None)
            if row:
                link = details.get("invite_link") or ""
                sheet.set_where(TRADER_GROUPS_TAB, "group_name", lambda v, n=name: str(v or "").strip() == n,
                                {"group_id": lambda old, g=gid: old if str(old or "").strip() else g,  # a row named
                                 "invite_link": lambda old, l=link: old if str(old or "").strip() else l,  # the same keeps its own
                                 "notes": _noted(f"{_stamp(now)}: group made; share the invite link")})
                row.update(group_id=gid, invite_link=link)
                by_id[gid] = row
            counts["groups made" if row else "groups made, not on the sheet"] += 1
        elif kind == "group_join_request_created" and row and details.get("join_request_id") not in revoked:
            asking = {k for k in (_digits(details.get("wa_id")), details.get("user_id")) if k}
            if approve_listed and asking & members(row, "trader_numbers", "njt_members"):
                channel.answer_join_requests(gid, [details["join_request_id"]], approve=True)
                counts["joins approved"] += 1
            else:
                if not details.get("escalated"):
                    _waiting(sheet, row, details, now)
                    store.update_group_event(event["id"], {**details, "escalated": now.isoformat()})
                    counts["join requests for a person"] += 1
                continue  # stays open: listing them on the row lets them in
        elif kind in ("group_participants_add", "group_participants_remove") and row:
            change = _participants(details) * (1 if kind.endswith("add") else -1)
            sheet.set_where(TRADER_GROUPS_TAB, "group_id", lambda v, g=gid: str(v or "").strip() == g,
                            {"members_joined": lambda old, c=change: str(max(0, int(_digits(str(old)) or 0) + c))})
        elif kind in ("group_delete", "group_suspend") and row:
            what = "deleted" if kind == "group_delete" else "suspended by WhatsApp"
            sheet.set_where(TRADER_GROUPS_TAB, "group_id", lambda v, g=gid: str(v or "").strip() == g,
                            {"notes": _noted(f"{_stamp(now)}: group {what}")})
            counts[f"groups {what}"] += 1
        store.group_event_done(event["id"])
    return counts


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Traders' WhatsApp groups: make them; act on Meta's group events.")
    ap.add_argument("--create", action="store_true", help="ask Meta for a group for each Trader Groups row without one")
    ap.add_argument("--apply", action="store_true", help="act on the group events the webhook kept, now")
    args = ap.parse_args()
    from purchase_agent import jobs  # here: jobs uses this module
    from purchase_agent.config import ROOT, get_settings
    from purchase_agent.core.store import Store

    s = get_settings()
    capture.start(s)  # what this command does goes into the data capture too (capture.enabled)
    if not (s.groups or {}).get("enabled"):
        raise SystemExit("groups.enabled is off in config/njt.yaml")
    ch, sheet = jobs.channel(s), jobs.output_sheet(s)
    if not hasattr(ch, "create_group") or sheet is None:
        raise SystemExit("groups need the Meta channel (channel.provider: meta) and the output sheet")
    now = datetime.now(timezone.utc)
    if args.create:
        print("\n".join(create_missing(sheet, ch, now)) or "every row has its group, or one was asked for")
    if args.apply or not args.create:
        store = Store(ROOT / s.channel["webhook_db"])
        print(dict(apply_events(sheet, ch, store, now, approve_listed=s.groups.get("approve_listed_joins", True))))
        store.close()


if __name__ == "__main__":
    main()
