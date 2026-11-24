"""Records for everything stored before the data capture began (logging design, 23 Nov 2026).

    uv run python -m purchase_agent.capture_backfill --db data/processed/live.db [--until 2026-11-25T04:00Z]

Run it once the live capture has started. Each stored row becomes one record of the type the live capture uses for it
(a message: message_in / message_out / echo; an offer: offer_version …), at the row's own time, marked
"backfilled": true with its source (table and key). Only a row's latest state is stored, so a backfilled offer is one
version, not its history. Also: the AI usage log (one llm_call per line: model, tokens, cost; the input was never
logged), the response cache (one llm_cache per kept answer, by its cache key) and NJT's file versions
(source_version; the files are copied under <capture.dir>/files, so the shipper sends them with the media).

Rows from --until on are left out: the live capture holds them (default: the first live capture record).
Idempotent: a record's event_id comes from its source, and a run writes only what no earlier run wrote. A run's
records go to <capture.dir>/backfill/<run>/<type>.jsonl, written under a hidden folder name and renamed when the run
ends, so the shipper never takes a half-written file. The database is opened read-only.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from purchase_agent.core import capture

NAMESPACE = uuid.UUID("5d0c4a5e-8f1b-4c56-9a39-6a3f0c1b7e21")  # event ids of backfilled records
# table, its key column(s), its time column, the record type (None: by the message's direction)
TABLES = [
    ("events", ("id",), "received_at", "webhook_received"),
    ("messages", ("message_id",), "sent_at", None),
    ("statuses", ("provider_message_id", "status"), "at", "status"),
    ("records", ("record_id",), "updated_at", "record_version"),
    ("offers", ("offer_id",), "updated_at", "offer_version"),
    ("outbox", ("reply_id",), "created_at", "reply_drafted"),
    ("pushes", ("push_id",), "created_at", "push_planned"),
    ("asks", ("ask_id",), "created_at", "question_created"),
    ("trader_updates", ("message_id",), "at", "profile_change"),
    ("opt_outs", ("phone",), "at", "opt_out"),
    ("alerts", ("alert_id",), "created_at", "alert_planned"),
    ("uploads", ("message_id",), "uploaded_at", "media_stored"),
    ("group_events", ("id",), "at", "group_event"),
]
DIRECTIONS = {"inbound": "message_in", "outbound": "message_out", "echo": "echo"}
JSON_COLUMNS = {"body", "state", "offer_ids", "req_ids", "lines", "label_numbers", "fields", "details"}
ID_COLUMNS = ("chat_id", "message_id", "record_id", "offer_id", "reply_id", "push_id", "ask_id", "alert_id",
              "provider_message_id", "group_id")


def backfill(db: Path, root: Path, until: datetime | None, *, llm_log: Path | None = None, cache_dir: Path | None = None,
             history: list[dict] | None = None, files_root: Path | None = None) -> Counter:
    """Write the records no earlier run wrote; the count of new records per type."""
    seen = _seen(root / "backfill")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    temp, final = root / "backfill" / f".{stamp}", root / "backfill" / stamp
    out: dict[str, object] = {}
    counts: Counter = Counter()

    def write(row: dict) -> None:
        if row["event_id"] in seen:
            return
        if until and row["at"] and row["at"] >= _utc(until):
            return
        seen.add(row["event_id"])
        if row["type"] not in out:
            temp.mkdir(parents=True, exist_ok=True)
            out[row["type"]] = (temp / f"{row['type']}.jsonl").open("a", encoding="utf-8")
        out[row["type"]].write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        counts[row["type"]] += 1

    try:
        for row in _from_db(db):
            write(row)
        for row in _from_llm_log(llm_log):
            write(row)
        for row in _from_cache(cache_dir):
            write(row)
        for row in _from_sources(history or [], files_root, root):
            write(row)
    finally:
        for f in out.values():
            f.close()
    if out:
        temp.rename(final)
    return counts


def _from_db(db: Path):
    con = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table, keys, at_col, kind in TABLES:
            if table not in have:
                continue
            for n, r in enumerate(con.execute(f"SELECT * FROM {table}")):
                row = {k: _parsed(v) if k in JSON_COLUMNS else v for k, v in dict(r).items()}
                body = row.get("body") if isinstance(row.get("body"), dict) else {}
                ids = {k: row.get(k) or body.get(k) for k in ID_COLUMNS if row.get(k) or body.get(k)}
                kind_now = kind or DIRECTIONS.get(row.get("direction") or "", "message_in")
                key = ":".join(str(row.get(k)) for k in keys)
                yield _record(kind_now, row.get(at_col), ids, row, {"table": table, "key": key}, n,
                              body.get("pipeline_version"), body.get("config_hash"))
    finally:
        con.close()


def _from_llm_log(path: Path | None):
    if not path or not path.exists():
        return
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        try:
            u = json.loads(line)
        except ValueError:
            continue
        metrics = {k: v for k, v in u.items() if k not in ("at", "status", "model", "prompt_version")}
        yield _record("llm_call", u.get("at"), {}, {"status": u.get("status"), "request": {
            "model": u.get("model"), "prompt_version": u.get("prompt_version")}},
            {"table": "llm_calls.jsonl", "key": str(n)}, n, None, None,
            metrics={**metrics, "cache_hit": u.get("status") == "cache_hit"})


def _from_cache(folder: Path | None):
    if not folder or not folder.exists():
        return
    for n, f in enumerate(sorted(folder.glob("*.json"))):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        at = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()
        yield _record("llm_cache", at, {}, {"cache_key": f.stem, "parsed": data.get("parsed"), "model": data.get("model")},
                      {"table": "cache", "key": f.stem}, n, None, None,
                      metrics={**(data.get("usage") or {}), "seconds": data.get("seconds")})


def _from_sources(history: list[dict], files_root: Path | None, root: Path):
    for n, h in enumerate(history):
        missing = []
        for rel in h.get("files") or []:
            src = (files_root / rel) if files_root else Path(rel)
            dest = root / "files" / "sources" / str(h.get("kind")) / str(h.get("version")) / Path(rel).name
            if not src.exists():
                missing.append(rel)
            elif not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        yield _record("source_version", h.get("first_used"), {}, {**h, "missing": missing},
                      {"table": "sources", "key": f"{h.get('kind')}:{h.get('version')}"}, n, None, None)


def _record(kind: str, at, ids: dict, payload: dict, source: dict, seq: int, pipeline_version, config_hash,
            metrics: dict | None = None) -> dict:
    return {"event_id": uuid.uuid5(NAMESPACE, f"{source['table']}:{source['key']}").hex, "type": kind, "at": _utc(at),
            "schema": capture.SCHEMA, "agent": "group" if str(ids.get("chat_id") or "").startswith("group:") else "dm",
            "host": "backfill", "pid": 0, "seq": seq, "pipeline_version": pipeline_version, "config_hash": config_hash,
            **capture.scrub(ids), "payload": capture.scrub(payload), "metrics": metrics or {}, "backfilled": True,
            "source": source}


def _seen(folder: Path) -> set[str]:
    """Event ids every earlier run wrote (finished runs only: a hidden folder is a run that died)."""
    seen = set()
    for f in folder.glob("[0-9]*/*.jsonl") if folder.exists() else ():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["event_id"])
            except (ValueError, KeyError):
                continue
    return seen


def _utc(at) -> str | None:
    """A time as the capture writes it: UTC, milliseconds, Z. A time without a zone is taken as UTC."""
    if at is None or at == "":
        return None
    try:
        t = at if isinstance(at, datetime) else datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parsed(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return value


def first_live_record(root: Path) -> datetime | None:
    """When the live capture's first record was made: where the live records begin (the earliest hour's files)."""
    hourly = sorted(root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/*.jsonl"))
    if not hourly:
        return None
    first_hour = [f for f in hourly if f.parent == hourly[0].parent and f.name[:2] == hourly[0].name[:2]]
    times = []
    for f in first_hour:
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    times.append(datetime.fromisoformat(json.loads(line)["at"].replace("Z", "+00:00")))
                    break
                except (ValueError, KeyError):
                    continue
    return min(times) if times else None


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Records for everything stored before the data capture began.")
    p.add_argument("--db", type=Path, required=True, help="the agent's database, e.g. data/processed/live.db")
    p.add_argument("--until", help="leave out rows from this time on (ISO); default: the first live capture hour")
    args = p.parse_args()
    from purchase_agent.config import ROOT, get_settings
    from purchase_agent.core import llm
    from purchase_agent.njt import sources
    s = get_settings()
    root = ROOT / str((s.capture or {}).get("dir") or "data/capture")
    until = datetime.fromisoformat(args.until.replace("Z", "+00:00")) if args.until else first_live_record(root)
    if until is None:
        raise SystemExit("no live capture files yet: start the capture first (capture.enabled), or give --until")
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    counts = backfill(args.db, root, until, llm_log=llm.USAGE_LOG, cache_dir=llm.CACHE_DIR,
                      history=sources._state(s).get("history") or [], files_root=ROOT)
    print(f"backfilled until {_utc(until)}: {sum(counts.values())} new records")
    for kind, n in sorted(counts.items()):
        print(f"  {kind}: {n}")


if __name__ == "__main__":
    main()
