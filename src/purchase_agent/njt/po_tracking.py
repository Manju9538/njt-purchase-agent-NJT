"""PO deadline tracking (DEC-028): for each To Purchase row, a PO is due within po_tracking.po_days of its Date
Added and the goods within goods_days. It is NJT's purchase lead's measure (8 Oct meeting).

    uv run python -m purchase_agent.njt.po_tracking      # counts by status (never the rows: Hard rule 5)

Read from To Purchase only (TBC with NJT), across every saved version of the tab (njt/sources.py keeps each one):
- a row is followed by what it asks for (Date Added, item group, brand, model, processor, source, customer), not its
  row number, which shifts as rows are added or deleted;
- a PO counts as raised once Po or Po Date is filled. Its date is Po Date; without one, the first saved version
  showing the Po, flagged `po_date_from_version`;
- the goods count as arrived once Status is one of po_tracking.received_statuses. The tab holds no received date,
  so it is the first saved version showing that status, flagged `received_date_from_version`;
- Date Added is written without a year ("17-Oct"): the year is that of the version it was read in, flagged
  `year_assumed` (the year before when that would put the date after the version);
- each deadline is on_time, late, overdue (passed, nothing yet) or not_yet_due; unknown without a Date Added.
A row gone from the latest version is kept with what was last known, flagged `left_to_purchase`.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from purchase_agent.config import Settings, get_settings
from purchase_agent.njt import sources
from purchase_agent.njt.decide import Tab
from purchase_agent.njt.demand import _grid_rows, _text
from purchase_agent.njt.vocabulary import clean
from purchase_agent.core import capture

IDENTITY = ("Date Added", "Item_group", "Brand", "Model", "Processor", "Source", "Customer")  # what a row asks for
SHOWN = ("Item_group", "Brand", "Model", "Processor", "qty", "Source")
PO_TRACKING = Tab("PO Tracking", ("key", "requirement", "date_added", "po_due", "po_date", "po_status", "goods_due",
                                  "received", "goods_status", "status_now", "flags"))
_MONTHS = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_date(value, seen_on: date) -> tuple[date | None, bool]:
    """(the date, whether its year was assumed). "17-Oct", "18-Oct-2026", "21/10/2026" (day first), a date."""
    if isinstance(value, datetime):
        return value.date(), False
    if isinstance(value, date):
        return value, False
    s = _text(value).strip().lower()
    if m := re.fullmatch(r"(\d{1,2})[-/ ]([a-z]{3})[a-z]*(?:[-/ ,]+(\d{2,4}))?", s):
        day, month, year = int(m[1]), _MONTHS.get(m[2]), m[3]
    elif m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", s):
        day, month, year = int(m[1]), int(m[2]), m[3]
    elif m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}).*", s):
        return date(int(m[1]), int(m[2]), int(m[3])), False
    else:
        return None, False
    if not month or not 1 <= month <= 12:
        return None, False
    try:
        if year:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day), False
        guess = date(seen_on.year, month, day)
        return (guess if guess <= seen_on + timedelta(days=1) else date(seen_on.year - 1, month, day)), True
    except ValueError:
        return None, False


def add_days(start: date, days: int, cfg: dict) -> date:
    """Calendar days, or working days (po_tracking.day_count: working) skipping po_tracking.weekend_days."""
    if cfg.get("day_count", "calendar") != "working":
        return start + timedelta(days=days)
    weekend, d = set(cfg.get("weekend_days", [6])), start
    while days > 0:
        d += timedelta(days=1)
        days -= d.weekday() not in weekend
    return d


def status(due: date | None, done: date | None, today: date) -> str:
    if due is None:
        return "unknown"
    if done is not None:
        return "on_time" if done <= due else "late"
    return "overdue" if today > due else "not_yet_due"


@dataclass
class Tracked:
    key: str
    requirement: str
    date_added: date | None = None
    po_due: date | None = None
    po_date: date | None = None
    goods_due: date | None = None
    received: date | None = None
    status_now: str = ""
    flags: list[str] = field(default_factory=list)
    po_status: str = "unknown"
    goods_status: str = "unknown"

    def row(self) -> dict:
        show = lambda d: d.isoformat() if d else ""  # noqa: E731
        return {"key": self.key, "requirement": self.requirement, "date_added": show(self.date_added),
                "po_due": show(self.po_due), "po_date": show(self.po_date), "po_status": self.po_status.replace("_", " "),
                "goods_due": show(self.goods_due), "received": show(self.received),
                "goods_status": self.goods_status.replace("_", " "), "status_now": self.status_now,
                "flags": ", ".join(self.flags)}


def _versions(s: Settings) -> list[tuple[date, list[dict]]]:
    """Every saved version of To Purchase, oldest first: (the day it was read, its rows)."""
    out = []
    for path in sorted((sources.demand_path(s).parent).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        seen: dict = {}
        rows = [row for _, row in _grid_rows(data.get("rows") or [], seen)]
        if seen.get("header"):
            out.append((datetime.fromisoformat(data["fetched_at"].replace("Z", "+00:00")).date(), rows))
    return out


def _key(row: dict) -> str:
    return hashlib.sha1("|".join(clean(_text(row.get(c))) for c in IDENTITY).encode()).hexdigest()[:12]


def track(versions: list[tuple[date, list[dict]]], cfg: dict, today: date) -> list[Tracked]:
    received_as = {clean(v) for v in cfg.get("received_statuses") or []}
    out: dict[str, Tracked] = {}
    latest = {_key(r) for r in versions[-1][1]} if versions else set()
    for seen_on, rows in versions:
        for row in rows:
            key = _key(row)
            t = out.setdefault(key, Tracked(key, "; ".join(f"{c}: {v}" for c in SHOWN if (v := _text(row.get(c)).strip()))))
            if t.date_added is None:
                t.date_added, assumed = parse_date(row.get("Date Added"), seen_on)
                if assumed:
                    t.flags.append("year_assumed")
            if t.po_date is None:
                if _text(row.get("Po Date")).strip():
                    t.po_date, _ = parse_date(row.get("Po Date"), seen_on)
                if t.po_date is None and _text(row.get("Po")).strip():
                    t.po_date = seen_on
                    t.flags.append("po_date_from_version")
            t.status_now = _text(row.get("Status")).strip()
            if t.received is None and clean(t.status_now) in received_as:
                t.received = seen_on
                t.flags.append("received_date_from_version")
    for t in out.values():
        if t.key not in latest:
            t.flags.append("left_to_purchase")
        if t.date_added:
            t.po_due = add_days(t.date_added, cfg.get("po_days", 5), cfg)
            t.goods_due = add_days(t.date_added, cfg.get("goods_days", 10), cfg)
        t.po_status, t.goods_status = status(t.po_due, t.po_date, today), status(t.goods_due, t.received, today)
    return sorted(out.values(), key=lambda t: (t.date_added or date.max, t.key))


def tracked(s: Settings, today: date | None = None) -> list[Tracked]:
    return track(_versions(s), s.po_tracking, today or date.today())


def summary(rows: list[Tracked]) -> str:
    """Counts only (Hard rule 5): for the pilot report and the command line."""
    po, goods = Counter(t.po_status for t in rows), Counter(t.goods_status for t in rows)
    return (f"{len(rows)} To Purchase rows. PO: {dict(po)}. Goods: {dict(goods)}. "
            f"Flags: {dict(Counter(f for t in rows for f in t.flags))}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    s = get_settings()
    capture.start(s)  # what this command does goes into the data capture too (capture.enabled)
    print(summary(tracked(s)))


if __name__ == "__main__":
    main()
