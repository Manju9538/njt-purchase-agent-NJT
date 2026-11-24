"""The data capture: an add-only record of everything the agent sees and does, kept for good (logging design, 23 Nov).

One JSON line per event, appended to an hourly file per process: `<capture.dir>/YYYY/MM/DD/HH-<host>-<pid>.jsonl`
(UTC). A file is never rewritten or deleted here; `core/capture_ship.py` uploads closed hours to the configured
buckets. Recording never raises and never makes the agent wait on anything but one small append.

Each record: event_id, type, at (UTC, milliseconds), schema, agent (dm, group, or null when no chat is known), host,
pid, seq (the process's own counter), pipeline_version, config_hash, the IDs it concerns (chat_id, message_id,
offer_id …, merged from any enclosing `context`; an ID named like one of the record's own fields is kept as
`<name>_ref`), payload and metrics. Keys, tokens and passwords never enter a record (`scrub`).

A write that fails (a full disk, a permission) is counted (`failures`) and said in the log once an hour.

Off unless a running agent starts it with capture.enabled (`start`, from serve, jobs and the command-line tools);
never under tests unless a test gives its own folder.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = "v1"
OWN_FIELDS = {"event_id", "type", "at", "schema", "agent", "host", "pid", "seq", "pipeline_version", "config_hash",
              "payload", "metrics", "backfilled", "source"}
# A key that names a secret, as a whole name ("api_key", "access_token", "Authorization", "app_secret"); plural counts
# ("max_output_tokens", "input_tokens") are not secrets and stay
_SECRET_KEY = re.compile(r"(?i)(?:^|[_-])(api_?key|apikey|token|access_?key|secret|secret_?key|password|passwd"
                         r"|authorization|private_?key|credentials?|cookie)$")
_SECRET_IN_TEXT = [
    (re.compile(r"(?i)\b(access_token|token|api_?key|key|secret|signature|sig|password)=([^&\s\"']+)"), r"\1=***"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer ***"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-***"),
]
_ids: contextvars.ContextVar[dict] = contextvars.ContextVar("capture_ids", default={})
_lock = threading.Lock()
_state: dict | None = None


def start(settings, root: Path | None = None) -> bool:
    """Begin recording, once per process. False (nothing recorded) when capture.enabled is off, or under tests without
    a folder of their own."""
    global _state
    if root is None and ("pytest" in sys.modules or not (getattr(settings, "capture", None) or {}).get("enabled")):
        return False
    if root is None:
        from purchase_agent.config import ROOT
        root = ROOT / str(settings.capture.get("dir") or "data/capture")
    with _lock:
        _state = {"root": Path(root), "host": socket.gethostname(), "seq": 0, "opened": set(), "failures": 0,
                  "said_hour": None, "pipeline_version": settings.pipeline_version, "config_hash": settings.config_hash}
    return True


def stop() -> None:
    """Stop recording (the process is ending)."""
    global _state
    with _lock:
        _state = None


def active() -> bool:
    return _state is not None


def root() -> Path | None:
    """The capture's folder while recording."""
    return (_state or {}).get("root")


def failures() -> int:
    """Records this process couldn't write (a full disk, a permission): each one lost."""
    return (_state or {}).get("failures", 0)


def api_call(service: str, method: str, endpoint: str, started: float, *, status=None, request=None, response=None,
             error: str | None = None) -> None:
    """A call to an outside service (Meta, Google): what was sent, what came back, how long it took."""
    record("api_call", payload={"service": service, "method": method, "endpoint": endpoint, "status": status,
                                "request": request, "response": response, "error": error},
           metrics={"seconds": round(time.monotonic() - started, 3)})


def keep_file(path, under: str) -> None:
    """A copy of a file (one of NJT's file versions) kept with the capture and shipped with the media. Never raises;
    a failure is counted and said like a record's."""
    base = root()
    if base is None:
        return
    try:
        dest = Path(base) / "files" / under / Path(path).name
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    except Exception as e:
        _failed(_state, e, "a file")


@contextlib.contextmanager
def context(**ids):
    """IDs (chat_id, message_id …) added to every record made inside the block."""
    token = _ids.set({**_ids.get(), **{k: v for k, v in ids.items() if v is not None}})
    try:
        yield
    finally:
        _ids.reset(token)


def scrub(obj):
    """The same data without secrets: keys that name one are dropped; tokens inside text are masked."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if not (isinstance(k, str) and _SECRET_KEY.search(k))}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        for pattern, repl in _SECRET_IN_TEXT:
            obj = pattern.sub(repl, obj)
        return obj
    return obj


def record(type: str, *, ids: dict | None = None, payload: dict | None = None, metrics: dict | None = None) -> None:
    """One event, appended to this process's file for the hour. Never raises; the line is built before the lock, so
    the lock covers only the counter and one append."""
    state = _state
    if state is None:
        return
    try:
        now = datetime.now(timezone.utc)
        merged = {**_ids.get(), **{k: v for k, v in (ids or {}).items() if v is not None}}
        merged = {(f"{k}_ref" if k in OWN_FIELDS else k): v for k, v in scrub(merged).items()}
        pid = os.getpid()
        chat = str(merged.get("chat_id") or "")
        body = json.dumps({"event_id": uuid.uuid4().hex, "type": type,
                           "at": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "schema": SCHEMA,
                           "agent": ("group" if chat.startswith("group:") else "dm") if chat else None,
                           "host": state["host"], "pid": pid, "pipeline_version": state["pipeline_version"],
                           "config_hash": state["config_hash"], **merged, "payload": scrub(payload or {}),
                           "metrics": metrics or {}}, ensure_ascii=False, default=str)
        path = _path(state["root"], now, state["host"], pid)
        with _lock:
            state["seq"] += 1
            line = '{"seq": %d, ' % state["seq"] + body[1:] + "\n"
            if path not in state["opened"]:  # first write here: a folder, and a line of its own after a dead process's
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists() and path.stat().st_size and not _ends_in_newline(path):
                    line = "\n" + line
                state["opened"].add(path)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
    except Exception as e:
        _failed(state, e, "a record")  # the capture never stops the agent


def _failed(state: dict | None, e: Exception, what: str) -> None:
    """Count a lost write and say so in the log, once an hour."""
    if state is None:
        return
    try:
        state["failures"] = state.get("failures", 0) + 1
        hour = datetime.now(timezone.utc).strftime("%Y-%m-%d %H")
        if state.get("said_hour") != hour:
            state["said_hour"] = hour
            print(f"capture: couldn't write {what} ({type(e).__name__}: {str(e)[:200]}); {state['failures']} lost so "
                  f"far in this process", flush=True)
    except Exception:
        pass


def _ends_in_newline(path: Path) -> bool:
    with path.open("rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) == b"\n"


def files(day: date, root: Path | None = None) -> list[Path]:
    """The day's capture files (UTC day), every process and hour."""
    base = root or (_state or {}).get("root")
    if base is None:
        return []
    folder = Path(base) / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}"
    return sorted(folder.glob("*.jsonl")) if folder.exists() else []


def _path(root: Path, at: datetime, host: str, pid: int) -> Path:
    return root / f"{at:%Y}" / f"{at:%m}" / f"{at:%d}" / f"{at:%H}-{host}-{pid}.jsonl"
