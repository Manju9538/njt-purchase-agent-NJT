"""The developers' own log of what the agent does: structured events sent to Axiom over HTTPS, wherever the agent
runs (a laptop, a container). Not the client's sheet: it is for following how the agent behaves on real chats.

Off unless a running agent starts it (`start`, from purchase_agent.serve and jobs) with telemetry.enabled, a
telemetry.base_url and TELEMETRY_TOKEN in .env; never under tests or on the local fake channel. It never stops the
agent: events wait in memory (at most telemetry.max_queue, the oldest dropped first) and go as one batch every
telemetry.flush_seconds from a background thread; a batch that fails is tried on the next two rounds, then dropped.

What leaves the machine: phone numbers and email addresses are scrubbed from every text value, and a chat is known
by a short keyed hash of its number (HMAC with the token), never the number. Text values (messages, replies) are
kept only with telemetry.include_text. Axiom's ingest API: POST https://<edge domain>/v1/ingest/<dataset>, a JSON
array of events, Bearer token (Axiom's docs, "Send data" and "REST API ingest", checked 7 Nov 2026).
"""

from __future__ import annotations

import atexit
import hashlib
import hmac
import json
import re
import socket
import sys
import threading
from collections import deque
from datetime import datetime, timezone

import httpx

_RUN = re.compile(r"(?<![\w.,])\+?\d[\d\s\-()]{8,17}\d(?![\w.,])")  # a phone number's digits, with spaces or dashes
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_lock = threading.Lock()
_sink: _Sink | None = None


def _phone(run: str) -> bool:
    """Whether a run of digits is a phone number: an Indian mobile in any common writing, or a +country number."""
    d = re.sub(r"\D", "", run)
    return ((len(d) == 10 and d[0] in "6789") or (len(d) == 11 and d[0] == "0" and d[1] in "6789")
            or (len(d) == 12 and d.startswith("91") and d[2] in "6789") or (run.startswith("+") and 10 <= len(d) <= 15))


def scrub(text: str) -> str:
    """Text with phone numbers and email addresses replaced: prices, quantities and model numbers stay."""
    text = _RUN.sub(lambda m: "<number>" if _phone(m.group()) else m.group(), text)
    return _EMAIL.sub("<email>", text)


def _clean(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in value]
    return value


class _Sink:
    def __init__(self, base_url: str, dataset: str, token: str, flush_seconds: float, max_queue: int,
                 include_text: bool, common: dict) -> None:
        self.url = f"{base_url.rstrip('/')}/v1/ingest/{dataset}"
        self.key = token.encode()
        self.http = httpx.Client(timeout=15, headers={"Authorization": f"Bearer {token}"})
        self.every, self.include_text, self.common = flush_seconds, include_text, common
        self.queue: deque[dict] = deque(maxlen=max_queue)
        self.retry: list[dict] = []
        self.tries = 0
        self.stop = threading.Event()
        threading.Thread(target=self._run, name="telemetry", daemon=True).start()
        atexit.register(self.flush)

    def chat(self, chat_id: str | None) -> str | None:
        """A person's chat by their number's digits; a group's ("group:<id>") by its whole id, not the digits in it."""
        key = chat_id if (chat_id or "").startswith("group:") else re.sub(r"\D", "", chat_id or "")
        return hmac.new(self.key, key.encode(), hashlib.sha256).hexdigest()[:10] if key else None

    def _run(self) -> None:
        while not self.stop.wait(self.every):
            self.flush()

    def flush(self) -> None:
        with _lock:
            batch = self.retry or [self.queue.popleft() for _ in range(min(len(self.queue), 5000))]
        if not batch:
            return
        try:
            self.http.post(self.url, json=batch).raise_for_status()
            sent = True
        except Exception:
            sent = False
        with _lock:
            if sent or self.tries >= 2:
                self.retry, self.tries = [], 0
            else:
                self.retry, self.tries = batch, self.tries + 1


def start(settings, token: str | None) -> bool:
    """Begin sending, once per process; False (and nothing sent) when switched off or not set up."""
    global _sink
    t = getattr(settings, "telemetry", None) or {}
    if _sink is not None or "pytest" in sys.modules:
        return _sink is not None
    if not (t.get("enabled") and t.get("base_url") and t.get("dataset") and token):
        return False
    if settings.channel.get("provider") == "fake":  # real chats only
        return False
    _sink = _Sink(t["base_url"], t["dataset"], token, float(t.get("flush_seconds", 10)), int(t.get("max_queue", 20000)),
                  bool(t.get("include_text")), {"service": t.get("service", "purchase-agent"), "host": socket.gethostname(),
                                                "pipeline_version": settings.pipeline_version})
    return True


def chat_key(chat_id: str | None) -> str | None:
    """A chat's name in the log: a keyed hash of its number, the same every time; None when off."""
    return _sink.chat(chat_id) if _sink else None


def emit(event: str, text: str | None = None, **fields) -> None:
    """One event; text (a message or a reply) only with telemetry.include_text. Never raises."""
    if _sink is None:
        return
    try:
        row = {"_time": datetime.now(timezone.utc).isoformat(), "event": event, **_sink.common,
               **{k: _clean(v) for k, v in fields.items() if v is not None}}
        if text and _sink.include_text:
            row["text"] = scrub(text)
        json.dumps(row)  # anything that can't be sent is dropped here, not in the batch
        with _lock:
            _sink.queue.append(row)
    except Exception:
        pass


def shape(body, prefix: str = "", depth: int = 0) -> list[str]:
    """The field names in a webhook body, no values: what a provider sends that its docs don't describe."""
    out: list[str] = []
    if depth > 4:
        return out
    if isinstance(body, dict):
        for k, v in body.items():
            out += [f"{prefix}{k}"] + shape(v, f"{prefix}{k}.", depth + 1)
    elif isinstance(body, list) and body:
        out += shape(body[0], f"{prefix.rstrip('.')}[].", depth + 1)
    return out


class Tee:
    """sys.stdout for a running agent: what it prints goes on to the terminal (or log file) and, line by line, to
    the log as `printed` events."""

    def __init__(self, inner) -> None:
        self.inner, self.part = inner, ""

    def write(self, data: str) -> int:
        n = self.inner.write(data)
        self.part += data
        *lines, self.part = self.part.split("\n")
        for line in lines:
            if line.strip():
                emit("printed", line=line[:2000])
        return n

    def flush(self) -> None:
        self.inner.flush()

    def __getattr__(self, name):
        return getattr(self.inner, name)
