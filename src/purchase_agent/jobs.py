"""Timer jobs for the live path (spec §10, §11; milestones B1, B2): the timer runs this every minute.

    uv run python -m purchase_agent.jobs --once [--no-sheet]

Each run:
1. new webhook events, item by item: keep the messages, download inbound files, run each trader message
   through the same pipeline as exports, and file its offers in their threads (njt/conversation.py); an echo
   hands its chat to the buyer. Each event's records are saved before it counts as done;
2. any inbound message still without a record gets one, and failed file downloads are tried again; with
   media.store gdrive, stored files are copied to the media folder and the records link the copies (S9);
3. the sheet's Control tab (kill switch), Traders tab and Pending Replies (approvals) are read; approved drafts
   go out, blocked automatic sends are tried again, and each chat past its quiet window gets its next message;
4. every record and draft not yet in the sheet is written, and the Control row says when this ran and
   whether a new NJT file was refused (DEC-038).

Coverage (Hard rule 7): a trader message gets at least one record whatever fails, and so does a webhook item
that can't be read (needs_human, Escalations), an unreadable echo included while the echo's format is
unknown (DEC-039). Messages from njt_staff_numbers are offers forwarded from groups, tagged forwarded_by
(spec §11). Without the sheet (--no-sheet), nothing is sent: the Control tab's switch can't be read.
Prints counts, never message text (Hard rule 5).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from purchase_agent.config import ROOT, Settings, get_secrets, get_settings
from purchase_agent.core import documents, media
from purchase_agent.core.channel.base import Channel, Skipped, Status, Unreadable
from purchase_agent.core.channel.infobip import Infobip
from purchase_agent.core.google_files import DriveFolder
from purchase_agent.core.llm import LLM
from purchase_agent.core.message import Message
from purchase_agent.core.sinks import GoogleSheet
from purchase_agent.core.store import Event, Store
from purchase_agent.njt import sources
from purchase_agent.njt.alerts import Alerts
from purchase_agent.njt.conversation import Conversation
from purchase_agent.njt.decide import AUTONOMY, CONTROL, NEEDS_REPLY, PENDING_REPLIES, PUSHES, TABS, TRADERS, route
from purchase_agent.njt.extract import draft_reply
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.pricing import PriceTemplate
from purchase_agent.njt.pushes import Pushes
from purchase_agent.pipeline import Pipeline, Record

IST = timezone(timedelta(hours=5, minutes=30))  # config timezone Asia/Kolkata: no daylight saving, no tz database needed
FAKE_IDS = "wamid.fake-"
ASK_STATUS = {"needs_reply": "needs a reply", "buyer_replied": "a buyer replied"}  # the asks the Needs Reply tab shows  # message ids the fake makes up: the only ones the test sheet may hold in fake mode
KIND_BY_TYPE = {"application/pdf": "pdf", "text/csv": "spreadsheet", "application/vnd.ms-excel": "spreadsheet",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "spreadsheet"}
MIME_BY_EXTENSION = {ext: mime for mime, ext in media.EXTENSIONS.items()}
SNIFFED = {"pdf": "pdf", "xlsx": "spreadsheet", "xls": "spreadsheet", "csv": "spreadsheet"}  # a file sent without a usable type


def channel(s: Settings) -> Channel:
    """The provider's adapter. "fake" speaks Infobip's API from the local stand-in (Phase I)."""
    c = s.channel
    if c["provider"] not in ("fake", "infobip"):
        raise SystemExit(f"channel.provider {c['provider']!r} isn't built (fake or infobip)")
    if c["provider"] == "fake":  # never NJT's address or key: a test run can't reach the real account
        return Infobip(c["fake_base_url"], "fake", c["infobip"]["sender"], IST)
    key = get_secrets().infobip_api_key
    if not key:
        raise SystemExit("channel.provider is infobip but INFOBIP_API_KEY isn't set in .env")
    return Infobip(c["infobip"]["base_url"], key.get_secret_value(), c["infobip"]["sender"], IST)


def _digits(number: str | None) -> str:
    return "".join(c for c in number or "" if c.isdigit())


def _with_flag(flags: str, flag: str) -> str:
    return ", ".join(dict.fromkeys([*filter(None, (f.strip() for f in flags.split(","))), flag]))


def _without_flag(flags: str, flag: str) -> str:
    return ", ".join(f for f in (x.strip() for x in flags.split(",")) if f and f != flag)


def _unreadable(event: Event, index: int) -> Message:
    """A stand-in message for a webhook item the adapter couldn't read, so it still gets a record."""
    return Message(message_id=f"event-{event.id}-{index}", source="live", chat_id="unknown", chat_name="unknown",
                   sender=None, sender_role="unknown", direction="inbound", sent_at=datetime.now(IST),
                   text="", msg_type="other")


class Jobs:
    def __init__(self, s: Settings, store: Store, ch: Channel, pipe: Pipeline | Callable[[], Pipeline],
                 drive: DriveFolder | None = None) -> None:
        self.s, self.store, self.ch, self._pipe = s, store, ch, pipe
        self.drive = drive  # media.store gdrive: stored files are copied to the media folder, and the sheet links those (S9)
        self.talk = Conversation(s, store, ch)
        self.talk.drafter = lambda m, context: draft_reply(self.pipe.llm, m, context)  # plain questions (DEC-046)
        self.pushes = Pushes(s, store, ch, self.talk)
        self.alerts = Alerts(s, store, ch)
        self.now = datetime.now(IST)
        self.window = s.extraction.previous_messages_context
        self.staff = {_digits(n) for n in s.channel.get("njt_staff_numbers") or []}
        self.counts: Counter = Counter()

    @property
    def pipe(self) -> Pipeline:
        """Built on first use: loading the pricing sheets is only worth it when there are messages."""
        if not isinstance(self._pipe, Pipeline):
            self._pipe = self._pipe()
        return self._pipe

    def run(self, now: datetime | None = None, approvals: list[dict] | None = None) -> list[Record]:
        """One pass. `now` is the clock the conversation uses (the simulator moves it)."""
        now = self.now = now or datetime.now(IST)
        records = self.process_events(now)
        for m in self.store.uncovered_inbound():  # coverage: a message kept by a run that died half-way
            self.counts["recovered without a record"] += 1
            records += self._save(self._inbound(m))
        records += self.retry_media()
        records += self.upload_media()
        self.talk.drafts(approvals or [], now)
        self.talk.step(now)
        if self.talk.sheet_read:  # without the Traders tab and kill switch a follow-up would only be blocked, and used up
            self.pushes.follow_ups(now)
        records += self._save([Record(**r) for r in self.talk.changed.values()])
        self.talk.changed.clear()
        if self.talk.sheet_read:  # after everything this run escalated or drafted (DEC-049)
            self.alerts.tick(now, self.talk.sending_enabled)
        for counts in (self.talk.counts, self.pushes.counts, self.alerts.counts):
            self.counts.update(counts)
            counts.clear()
        return records

    def process_events(self, now: datetime) -> list[Record]:
        records: list[Record] = []
        for event in self.store.pending_events():
            try:
                items = self.ch.parse(event.kind, json.loads(event.body))
            except Exception as e:  # not JSON, or an unknown kind: the whole body is one unreadable item
                items = [Unreadable(0, f"{type(e).__name__}: {e}"[:300])]
            made: list[Record] = []
            for item in items:
                if isinstance(item, Status):
                    self.store.add_status(item.provider_message_id, item.status, item.at, item.error)
                    self.talk.on_status(item.provider_message_id, item.status, item.error, now)
                    self.pushes.on_status(item.provider_message_id, item.status, now)
                    self.counts[f"status {item.status}"] += 1
                elif isinstance(item, Skipped):
                    self.counts[f"skipped: {item.reason}"] += 1
                elif isinstance(item, Unreadable):
                    self.counts["unreadable items"] += 1
                    if event.kind in ("inbound", "echo"):
                        e = ValueError(item.error)
                        made.append(self.pipe.decided(self.pipe._failed(_unreadable(event, item.index), "",
                                                                        f"reading the {event.kind} webhook", e)))
                else:
                    made += self._message(item, now)
            made = self._save(made)  # before the event counts as done: a crash in between repeats the event, no loss
            self.store.event_done(event.id)
            records += made
        return records

    def _message(self, m: Message, now: datetime) -> list[Record]:
        new = self.store.add_message(m)
        if self.alerts.sender != _digits(self.s.channel["infobip"]["sender"]) and self.alerts.sender in (
                _digits(m.sender_phone), m.chat_id):  # an alert from the second number, or a buyer's reply to one
            self.counts["alert messages (not traders)"] += 1
            return []
        if m.direction == "echo":
            if new:
                self.counts["echoes" if m.chat_id else "echoes with no chat"] += 1
                self.talk.on_echo(m, now)
            return []
        if self.store.has_records(m.message_id):
            self.counts["duplicates"] += 1
            return []
        return self._inbound(self.store.get_message(m.message_id) or m)

    def _save(self, records: list[Record]) -> list[Record]:
        if self.drive:
            records = [self._linked(r) for r in records]
        self.store.save_records([r.model_dump() for r in records])
        return records

    def _linked(self, r: Record) -> Record:
        """With the media folder, a record links the file's copy there, never a path on this server (S9)."""
        if link := self.store.upload_link(r.message_id):
            return r.model_copy(update={"media_ref": link, "flags": _without_flag(r.flags, "media_upload_pending")})
        if r.media_ref and not r.media_ref.startswith("http"):  # not copied yet: upload_media tries every run
            return r.model_copy(update={"media_ref": None, "flags": _with_flag(r.flags, "media_upload_pending")})
        return r

    def upload_media(self) -> list[Record]:
        """Copy stored files to the media folder (media.store gdrive) and link the copies on their records."""
        if not self.drive:
            return []
        updated = []
        for m in self.store.media_to_upload():
            if self.s.channel["provider"] == "fake" and not m.message_id.startswith(FAKE_IDS):
                continue  # not the fake's: never into the test folder (Hard rule 5)
            path = Path(m.media_ref) if Path(m.media_ref).is_absolute() else ROOT / m.media_ref
            try:
                link = self.drive.upload(f"{m.sent_at:%Y-%m-%d} {path.name}", path.read_bytes(),
                                         MIME_BY_EXTENSION.get(path.suffix.lower(), "application/octet-stream"))
            except Exception:  # tried again next run; the records say media_upload_pending meanwhile
                self.counts["file uploads failed"] += 1
                continue
            self.store.add_upload(m.message_id, link)
            self.counts["files copied to the media folder"] += 1
            updated += [Record(**r) for r in self.store.records_for(m.message_id)]
        return self._save(updated)

    def _inbound(self, m: Message) -> list[Record]:
        self.counts["inbound messages"] += 1
        if _digits(m.sender_phone) in self.staff:  # an offer forwarded from a group by NJT staff (spec §11)
            m = m.model_copy(update={"sender": f"forwarded_by:{m.sender or m.sender_phone}"})
        m, fetched = self._fetch(m)
        try:
            records = self.pipe.process(m, self.store.chat_messages(m.chat_id, m.sent_at, self.window))
        except Exception as e:  # last-resort guard, as in pipeline.py: the message still gets a record
            records = [self.pipe.decided(self.pipe._failed(m, "", "processing", e))]
        if not fetched:  # never link the provider's copy: it needs the API key, and expires (spec §11)
            records = [r.model_copy(update={"media_ref": None, "flags": _with_flag(r.flags, "media_download_failed")})
                       for r in records]
        if self.s.channel["provider"] == "fake" and not m.message_id.startswith(FAKE_IDS):
            return records  # not the fake's: recorded, but the agent never talks to it (Hard rules 1, 5)
        try:
            dicts = self.pushes.on_message(m, [r.model_dump() for r in records], self.pipe.demand, self.now)
            return [Record(**r) for r in self.talk.take(m, dicts)]
        except Exception as e:  # the conversation layer failed: the records stand, a human looks
            self.counts["conversation failed"] += 1
            return [r.model_copy(update={"flags": _with_flag(r.flags, f"conversation_failed: {type(e).__name__}")})
                    for r in records]

    def _fetch(self, m: Message) -> tuple[Message, bool]:
        """Download and store the message's file. (message, False) when it is still only at the provider."""
        if not (m.media_ref and m.media_ref.startswith("http")):
            return m, True
        try:
            content, content_type = self.ch.fetch_media(m.media_ref)
            path = media.store(ROOT / self.s.media["local_dir"], m.message_id, m.sent_at, content, content_type)
        except Exception:
            self.counts["file downloads failed"] += 1
            return m, False
        kind = KIND_BY_TYPE.get((content_type or "").split(";")[0].strip().lower()) or SNIFFED.get(documents.sniff(path))
        try:
            ref = path.relative_to(ROOT).as_posix()
        except ValueError:  # media.local_dir outside the project
            ref = path.as_posix()
        m = m.model_copy(update={"media_ref": ref, **({"attachment_kind": kind} if kind else {})})
        self.store.update_message(m)
        self.counts["files stored"] += 1
        return m, True

    def retry_media(self) -> list[Record]:
        """Files whose download failed before: fetch them now and link them on the message's records."""
        updated = []
        for m in self.store.media_to_fetch():
            m, fetched = self._fetch(m)
            if not fetched:
                continue
            for r in self.store.records_for(m.message_id):
                flags = ", ".join(f for f in (x.strip() for x in r["flags"].split(",")) if f and f != "media_download_failed")
                updated.append(Record(**{**r, "media_ref": m.media_ref, "flags": flags}))
            updated += self._late_list(m)  # after the relinked records: its file record replaces theirs
        return self._save(updated)

    def _late_list(self, m: Message) -> list[Record]:
        """A stock list whose download failed at first: read now, as on receipt (spec §13). Its caption was read then."""
        try:
            listed = self.pipe.document(m, self.store.chat_messages(m.chat_id, m.sent_at, self.window))
        except Exception:  # the list stays linked for a buyer (Escalations)
            self.counts["late lists not read"] += 1
            return []
        if not listed:
            return []
        self.counts["lists read after a late download"] += 1
        records = [self.pipe.decided(r) for r in listed]
        if self.s.channel["provider"] == "fake" and not m.message_id.startswith(FAKE_IDS):
            return records
        try:
            return [Record(**r) for r in self.talk.take(m, [r.model_dump() for r in records])]
        except Exception as e:
            self.counts["conversation failed"] += 1
            return [r.model_copy(update={"flags": _with_flag(r.flags, f"conversation_failed: {type(e).__name__}")})
                    for r in records]


# --- the sheet -----------------------------------------------------------------------------------------

def output_sheet(s: Settings) -> GoogleSheet | None:
    out = s.outputs
    if not out.get("google_sheet_id"):
        return None
    if s.channel["provider"] != "fake" and out["google_sheet_id"] != out.get("real_data_sheet_id"):
        raise SystemExit("live messages go only to outputs.real_data_sheet_id, NJT's own sheet (Hard rule 5); "
                         "set it, or run with --no-sheet")
    key = get_secrets().google_sa_json
    if not key:
        raise SystemExit("GOOGLE_SA_JSON isn't set in .env (or run with --no-sheet)")
    return GoogleSheet(out["google_sheet_id"], Path(key) if Path(key).is_absolute() else ROOT / key)


def media_folder(s: Settings) -> DriveFolder | None:
    """The Google Drive folder for stored files when media.store is gdrive (S9). Live files go only to NJT's own
    folder, media.real_data_folder_id; on the fake, only the fake's invented files are copied (Hard rule 5)."""
    m = s.media
    if m.get("store") != "gdrive":
        return None
    if not m.get("gdrive_folder_id"):
        raise SystemExit("media.store is gdrive but media.gdrive_folder_id isn't set")
    if s.channel["provider"] != "fake" and m["gdrive_folder_id"] != m.get("real_data_folder_id"):
        raise SystemExit("live files go only to media.real_data_folder_id, NJT's own folder (Hard rule 5); "
                         "set it, or use media.store: local")
    key = get_secrets().google_sa_json
    if not key:
        raise SystemExit("media.store is gdrive but GOOGLE_SA_JSON isn't set in .env")
    return DriveFolder(Path(key) if Path(key).is_absolute() else ROOT / key, m["gdrive_folder_id"])


def read_sheet(sheet: GoogleSheet, talk: Conversation) -> list[dict]:
    """The buyers' side: the kill switch, the Traders tab and the Pending Replies approvals."""
    talk.sending_enabled = talk.sheet_read = False  # on only once every read below has worked
    sheet.ensure("Traders", TRADERS)
    talk.traders = {_digits(r.get("phone")): r for r in sheet.rows("Traders") if _digits(r.get("phone"))}
    control = sheet.rows(CONTROL.name)
    approvals = sheet.rows(PENDING_REPLIES.name)
    talk.sending_enabled = bool(control) and str(control[0].get("sending_enabled", "")).upper() == "TRUE"
    talk.sheet_read = True
    return approvals


def sync_sheet(s: Settings, store: Store, sheet: GoogleSheet, warning: str) -> None:
    """Write every record and draft not yet in the sheet (a failed write is retried next run), then the
    Control row. In fake mode the test sheet takes only the fake's invented messages (Hard rule 5)."""
    pending = store.unsynced_records()
    folded = [r["record_id"] for r in pending if r.get("offer_status") == "superseded"]
    store.mark_synced(folded)  # an older version of an offer: its row now shows the newer one (spec §14)
    latest: dict[str, dict] = {}  # one row per offer: the latest version of each in this write
    for r in pending:
        if r.get("offer_status") != "superseded":
            key = r.get("thread_id") or r["record_id"]
            if key not in latest or r["sent_at"] >= latest[key]["sent_at"]:
                latest[key] = r
    store.mark_synced([r["record_id"] for r in pending if r.get("offer_status") != "superseded"
                       and latest[r.get("thread_id") or r["record_id"]] is not r])
    pending = list(latest.values())
    if s.channel["provider"] == "fake":
        held = [r for r in pending if not r["message_id"].startswith(FAKE_IDS)]
        pending = [r for r in pending if r["message_id"].startswith(FAKE_IDS)]
        if held:
            print(f"sheet: {len(held)} records held back: not the fake's messages, so not for the test sheet")
    if pending:
        rows = route(pending)
        for t in TABS:
            if rows[t.name]:  # each write reads the tab first: skip the empty ones (Sheets' read quota)
                res = sheet.upsert(t.name, rows[t.name], t.columns, t.buyer_columns)
                print(f"sheet tab {t.name}: {res.added} added, {res.updated} updated")
        store.mark_synced([r["record_id"] for r in pending])
    drafts = store.unsynced_outgoing()
    if drafts:
        rows = [{"reply_id": d["reply_id"], "created": d["created_at"][:16].replace("T", " "), "trader_phone": d["phone"],
                 "action": d["action"], "mode": d["mode"], "draft_text": d["text"], "status": d["status"],
                 "detail": d["detail"] or "", "offers": ", ".join(d["offer_ids"]), "approve": False,
                 "edited_text": ""} for d in drafts]
        res = sheet.upsert(PENDING_REPLIES.name, rows, PENDING_REPLIES.columns, PENDING_REPLIES.buyer_columns)
        if res.added and not res.existing:
            sheet.checkbox(PENDING_REPLIES.name, "approve")
        print(f"sheet tab {PENDING_REPLIES.name}: {res.added} added, {res.updated} updated")
        store.mark_outgoing_synced([d["reply_id"] for d in drafts])
    pushes = store.unsynced_pushes()
    if pushes:
        rows = [{"push_id": p["push_id"], "date": (p["sent_at"] or p["created_at"])[:16].replace("T", " "),
                 "trader": p["trader"], "trader_phone": f"+{p['chat_id']}", "requirements": p["summary"],
                 "template": p["template"], "category": p["category"] or "", "status": p["status"], "delivery": p["delivery"] or "",
                 "detail": p["detail"] or "", "follow_up": p["follow_up"] or "",
                 "replied": (p["replied_at"] or "")[:16].replace("T", " "),
                 "cost_inr": sum(c for c in (p["cost_inr"], p["follow_up_cost_inr"]) if c) or ""} for p in pushes]
        res = sheet.upsert(PUSHES.name, rows, PUSHES.columns)
        print(f"sheet tab {PUSHES.name}: {res.added} added, {res.updated} updated")
        store.mark_pushes_synced([p["push_id"] for p in pushes])
    for o in store.unsynced_opt_outs():  # STOP: untick opted_in on the trader's row (spec §12); the note is added to
        note = f"sent STOP {o['at'][:10]}"
        if not sheet.set_where("Traders", "phone", lambda v, phone=o["phone"]: _digits(v) == phone,
                               {"opted_in": False, "notes": lambda old: f"{old}; {note}" if old else note}):
            sheet.append("Traders", {"phone": f"+{o['phone']}", "opted_in": False, "notes": note})  # so NJT sees it
        print(f"sheet tab Traders: …{o['phone'][-4:]} opted out")
        store.mark_opt_outs_synced([o["phone"]])
    asks = store.unsynced_asks()  # DEC-046: questions only a person can answer
    shown = [a for a in asks if a["status"] in ASK_STATUS
             and (s.channel["provider"] != "fake" or a["message_id"].startswith(FAKE_IDS))]
    if shown:
        rows = []
        for a in shown:
            m = store.get_message(a["message_id"])
            rows.append({"ask_id": a["ask_id"], "date": a["created_at"][:16].replace("T", " "),
                         "trader": (m.sender or m.chat_name) if m else "", "trader_phone": f"+{a['chat_id']}",
                         "asked": a["kind"].replace("_", " "), "summary": a["summary"] or "",
                         "status": ASK_STATUS[a["status"]], "agent_did": a["action"] or "", "handled": False, "notes": ""})
        res = sheet.upsert(NEEDS_REPLY.name, rows, NEEDS_REPLY.columns, NEEDS_REPLY.buyer_columns)
        if res.added and not res.existing:
            sheet.checkbox(NEEDS_REPLY.name, "handled")
        print(f"sheet tab {NEEDS_REPLY.name}: {res.added} added, {res.updated} updated")
    store.mark_asks_synced([a["ask_id"] for a in asks])
    now = datetime.now(IST)
    windows = {"today": now.replace(hour=0, minute=0, second=0, microsecond=0), "last 7 days": now - timedelta(days=7)}
    rows = []
    for name, since in windows.items():  # DEC-046's 80/20, each day and over the week
        c = store.autonomy_counts(since.isoformat())
        total = c["agent"] + c["person"]
        rows.append({"window": name, "agent_share": f"{c['agent'] / total:.0%}" if total else "", "by_the_agent": c["agent"],
                     "for_a_person": c["person"], "counters_approved": c["counters_approved"],
                     "counters_approved_unchanged": c["counters_unchanged"], "llm_replies_approved": c["llm_replies_approved"],
                     "llm_replies_approved_unchanged": c["llm_replies_unchanged"], "updated": now.isoformat(timespec="minutes")})
    if any(r["by_the_agent"] or r["for_a_person"] for r in rows):
        sheet.upsert(AUTONOMY.name, rows, AUTONOMY.columns)
    res = sheet.upsert(CONTROL.name, [{"control": "agent", "last_job_run": datetime.now(IST).isoformat(timespec="seconds"),
                                       "pipeline_version": s.pipeline_version, "sources_warning": warning,
                                       "sending_enabled": False}], CONTROL.columns, CONTROL.buyer_columns)
    if res.added and not res.existing:  # a new Control tab: sending starts off, as a checkbox
        sheet.checkbox(CONTROL.name, "sending_enabled")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Process the webhook events the endpoint kept; talk to traders.")
    ap.add_argument("--once", action="store_true", help="one pass (the timer runs this every minute)")
    ap.add_argument("--no-sheet", action="store_true", help="records to the store only; nothing is sent")
    args = ap.parse_args()
    if not args.once:
        raise SystemExit("run with --once; the timer (systemd, DEC-040) repeats it")
    s = get_settings()
    store = Store(ROOT / s.channel["webhook_db"])
    sheet = None if args.no_sheet else output_sheet(s)
    for note in sources.refresh(s):  # NJT's files, at most every sources.check_every_minutes
        print(note)
    warning = sources.warnings(s)  # kept until a later check finds it fixed (DEC-038)
    key = get_secrets().openai_api_key
    if not key and (store.count_pending() or store.uncovered_inbound()):  # processing now would make every offer needs_human
        raise SystemExit("OPENAI_API_KEY isn't set: events left pending")

    def pipeline() -> Pipeline:
        demand_file = sources.demand_path(s)
        return Pipeline(s, PriceTemplate.load(s.pricing, *sources.pricing_paths(s)), LLM(s.llm, key.get_secret_value()),
                        Demand.load(demand_file, s.demand) if demand_file.exists() else None)

    jobs = Jobs(s, store, channel(s), pipeline, media_folder(s))
    approvals = []
    if sheet:
        try:
            approvals = read_sheet(sheet, jobs.talk)
        except Exception as e:  # sending stays off this run (fail safe); the conversation still moves on
            print(f"sheet: couldn't read it ({type(e).__name__}); nothing is sent this run")
    records = jobs.run(approvals=approvals)
    print(f"run: {dict(jobs.counts)}; records: {len(records)} {dict(Counter(r.outcome for r in records))}")
    if sheet:
        try:
            sync_sheet(s, store, sheet, warning)
        except Exception as e:  # records and drafts stay unsynced: the next run writes them
            print(f"sheet: couldn't write it ({type(e).__name__}); the next run tries again")


if __name__ == "__main__":
    main()
