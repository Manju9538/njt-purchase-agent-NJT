"""Karnataka's bank holidays, from RBI's published list for its Bengaluru regional office (Vishal, 25 Nov 2026): no
promise reminders and no requirement messages (DEC-158) on these days, nor on Sundays.

The agent checks at most every holiday_check.every_days (14) and fetches only what is missing: the current year's list,
and from 1 December next year's (RBI publishes it around the year's end). A year's list is kept once it checks out
(RBI's page names that year, 10 to 40 dates, all in it), in data/holidays/<year>.json; the holidays in config stay as
a fallback. Only holidays under the Negotiable Instruments Act; never the banks' own closing of accounts (1 April),
which traders work through.

    uv run python -m purchase_agent.njt.holidays [--year 2027] [--save]
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from purchase_agent.config import ROOT, get_settings
from purchase_agent.core import capture

URL = "https://rbi.org.in/scripts/HolidayMatrixDisplay.aspx"
FOLDER = ROOT / "data" / "holidays"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
BANKS_ONLY = re.compile(r"close (their )?yearly accounts|closing of accounts", re.I)


def parse(page: str, year: int, office: str = "Bengaluru") -> dict[str, str]:
    """RBI's holiday list page → {YYYY-MM-DD: name}; empty when it has no list for that office and year."""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " | ", page)))
    head = f"{office} regional office holiday list for the year {year}"
    if head not in text:
        return {}
    found: dict[str, str] = {}
    month = day = None
    for token in (t.strip() for t in text[text.index(head) + len(head):].split("|")):
        if not token or token in ("•", "■") or "Negotiable Instruments" in token or "Closing of Accounts" in token:
            continue
        if token in MONTHS:
            month, day = MONTHS.index(token) + 1, None
        elif month and token.isdigit() and 1 <= int(token) <= 31:
            day = int(token)
        elif month and day:
            try:
                when = date(year, month, day)
            except ValueError:
                when = None
            if when and not BANKS_ONLY.search(token):
                found.setdefault(when.isoformat(), token)
            day = None
    return found


def fetch(year: int, office: str = "Bengaluru") -> dict[str, str]:
    """RBI's list for one year and regional office, as its page gives it (the page's own form, all months)."""
    with httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (holiday list check)"}) as c:
        page = c.get(URL).text
        hidden = dict(re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', page))
        select = re.search(r'<select[^>]*name="drRegionalOffice"[^>]*>(.*?)</select>', page, re.S)
        offices = dict((label.strip(), value) for value, label in
                       re.findall(r'<option[^>]*value="([^"]*)"[^>]*>([^<]*)</option>', select.group(1) if select else ""))
        if office not in offices:
            raise ValueError(f"RBI's page lists no regional office {office!r}")
        years = re.search(r'<select[^>]*name="drYear"[^>]*>(.*?)</select>', page, re.S)
        if str(year) not in re.findall(r'<option[^>]*value="(\d{4})"', years.group(1) if years else ""):
            return {}  # RBI hasn't published that year's list yet
        r = c.post(URL, data={**hidden, "drYear": str(year), "drMonth": "0", "drRegionalOffice": offices[office],
                              "btnGo": "GO"})
        r.raise_for_status()
        return parse(r.text, year, office)


def checks_out(found: dict[str, str], year: int) -> bool:
    return 10 <= len(found) <= 40 and all(d.startswith(f"{year}-") for d in found)


def all_holidays(settings, folder: Path | None = None) -> dict[str, str]:
    """The days the agent treats as holidays: config's list, and every year's list fetched from RBI."""
    days = {str(k): str(v) for k, v in (getattr(settings, "holidays", None) or {}).items()}
    for f in sorted((folder or FOLDER).glob("[0-9][0-9][0-9][0-9].json")):
        try:
            days.update(json.loads(f.read_text(encoding="utf-8")).get("holidays") or {})
        except (OSError, ValueError):
            continue
    return days


def off_day(settings, day: date, folder: Path | None = None) -> str | None:
    """Why traders don't work this day ("Sunday", or the holiday's name); None on a working day."""
    return "Sunday" if day.weekday() == 6 else all_holidays(settings, folder).get(day.isoformat())


_RUNNING = threading.Lock()  # one check at a time (serve runs passes every few seconds)


def refresh_soon(settings, now: datetime) -> None:
    """refresh() in a background thread, so a slow RBI never holds a pass (and its replies) up; nothing when one is
    already running."""
    if not _RUNNING.acquire(blocking=False):
        return

    def work():
        try:
            if note := refresh(settings, now):
                print(note)
                capture.record("holidays", payload={"note": note})
        finally:
            _RUNNING.release()

    threading.Thread(target=work, name="holidays", daemon=True).start()


def refresh(settings, now: datetime, folder: Path | None = None, fetcher=fetch) -> str | None:
    """At most every holiday_check.every_days: the current year's list if missing, and from 1 December next year's.
    A note for the log; None when nothing was due. Never raises. The check is marked done once it has run (a check
    cut short is tried again on the next pass)."""
    c = getattr(settings, "holiday_check", None) or {}
    folder = folder or FOLDER
    every = timedelta(days=float(c.get("every_days", 14)))
    marker, today = folder / ".checked", now.date()
    try:
        if marker.exists() and today - date.fromisoformat(marker.read_text().strip()) < every:
            return None
        folder.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError):
        return None
    years = [y for y in (today.year, today.year + 1 if today.month == 12 else None)
             if y and not (folder / f"{y}.json").exists()]
    notes = []
    for year in years:
        try:
            found = fetcher(year, c.get("office", "Bengaluru"))
        except Exception as e:
            notes.append(f"holidays {year}: couldn't reach RBI ({type(e).__name__}); tried again in {every.days} days")
            continue
        if not checks_out(found, year):
            notes.append(f"holidays {year}: not published by RBI yet" if not found
                         else f"holidays {year}: RBI's list didn't check out ({len(found)} dates), not kept")
            continue
        try:
            (folder / f"{year}.json").write_text(json.dumps({"year": year, "office": c.get("office", "Bengaluru"),
                                                             "source": URL, "fetched_at": now.isoformat(),
                                                             "holidays": found}, indent=1, ensure_ascii=False),
                                                 encoding="utf-8")
        except OSError as e:
            notes.append(f"holidays {year}: couldn't be saved ({type(e).__name__})")
            continue
        notes.append(f"holidays {year}: {len(found)} bank holidays from RBI kept")
    try:
        marker.write_text(today.isoformat())
    except OSError:
        pass
    return "; ".join(notes) or None


def warning(settings, now: datetime, folder: Path | None = None) -> str:
    """For the Control tab: no holiday list for the current year (reminders and requirement messages would go on
    holidays)."""
    year = now.year
    if any(d.startswith(f"{year}-") for d in all_holidays(settings, folder)):
        return ""
    return f"no bank holiday list for {year} yet (RBI): reminders and requirement messages may go on holidays"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Karnataka's bank holidays from RBI (Bengaluru regional office).")
    p.add_argument("--year", type=int, default=date.today().year)
    p.add_argument("--save", action="store_true", help="keep the list in data/holidays/ when it checks out")
    args = p.parse_args()
    office = (getattr(get_settings(), "holiday_check", None) or {}).get("office", "Bengaluru")
    found = fetch(args.year, office)
    for d, name in sorted(found.items()):
        print(f"{d} {date.fromisoformat(d):%a}  {name}")
    ok = checks_out(found, args.year)
    print(f"{len(found)} bank holidays for {args.year}" + ("" if ok else " (doesn't check out: not published, or the page changed)"))
    if args.save and ok:
        FOLDER.mkdir(parents=True, exist_ok=True)
        (FOLDER / f"{args.year}.json").write_text(json.dumps({"year": args.year, "office": office, "source": URL,
                                                              "fetched_at": datetime.now().isoformat(),
                                                              "holidays": found}, indent=1, ensure_ascii=False),
                                                  encoding="utf-8")
        print(f"kept in {FOLDER / f'{args.year}.json'}")


if __name__ == "__main__":
    main()
