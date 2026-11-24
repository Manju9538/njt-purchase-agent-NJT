"""Run the agent on one machine (DEC-057): the webhook and the jobs, in one process.

    uv run python -m purchase_agent.serve [--no-sheet] [--log data/logs/serve.log] [--quick-tunnel]

The webhook listens on serve.host:serve.port. 127.0.0.1 means only this machine can reach it; Cloudflare Tunnel gives
Meta the public HTTPS address (DEC-087): a permanent tunnel runs as a Windows service (DEPLOYMENT.md), or, with
--quick-tunnel, a temporary one starts with the agent, its callback URL is printed for the Meta app, and it stops
with the agent (DEC-088). The jobs run one pass at a
time, exactly as `jobs --once`: at once when the webhook keeps a trader's or a buyer's message (the message is read
while its quiet window runs), again just after that window ends (the reply goes then), and every
serve.jobs_every_seconds regardless (the sheet's approvals and kill switch) (DEC-059). While a draft made within the
last serve.approval_watch_minutes waits for a buyer's approval, every serve.approval_poll_seconds instead, so a tick
goes out within seconds (DEC-070). A pass that fails is logged and the next one runs as usual. Once a day
the live database is copied into serve.backup_dir with SQLite's own backup, which is
safe while the database is in use, keeping serve.backup_keep_days copies. Ctrl+C stops both. Prints counts, never
message text (Hard rule 5).
"""

from __future__ import annotations

import argparse
import io
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import uvicorn

from purchase_agent import jobs
from purchase_agent.config import ROOT, Settings, get_secrets, get_settings
from purchase_agent.core import capture, capture_ship, telemetry
from purchase_agent.webhook.app import ARRIVALS, app

CLOUDFLARED = r"C:\Program Files (x86)\cloudflared\cloudflared.exe"  # where winget installs it


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class _Both(io.TextIOBase):
    """What is printed goes to the terminal and to the log file (2 Nov: with the file alone, a running agent looked
    like one that hadn't started). Without a terminal (a scheduled task), the file alone. A full text stream, as
    uvicorn's logging asks it whether it is a terminal; it says no, so no colour codes reach the file."""

    encoding = "utf-8"

    def __init__(self, *streams) -> None:
        super().__init__()
        self.streams = [s for s in streams if s is not None]

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def write(self, text: str) -> int:
        for stream in self.streams:
            try:
                stream.write(text)
            except (OSError, ValueError):  # no terminal to write to
                pass
        return len(text)

    def flush(self) -> None:
        for stream in self.streams:
            try:
                stream.flush()
            except (OSError, ValueError):
                pass


def quick_tunnel(port: int, exe: str | None = None) -> tuple[subprocess.Popen, str]:
    """DEC-088: a Cloudflare quick tunnel to the webhook, for testing: no account needed, but its address changes on
    every run. The running process and its https://….trycloudflare.com address."""
    exe = exe or shutil.which("cloudflared") or CLOUDFLARED
    try:
        proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace")
    except FileNotFoundError:
        raise SystemExit("cloudflared isn't installed: winget install --id Cloudflare.cloudflared") from None
    for line in proc.stdout:
        if found := re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line):
            threading.Thread(target=_drain, args=(proc.stdout,), name="cloudflared", daemon=True).start()
            return proc, found.group()
    proc.wait()
    raise SystemExit(f"cloudflared stopped before giving an address (exit code {proc.returncode})")


def _drain(stream) -> None:
    """Keep reading the tunnel's output, so it never blocks on a full pipe; nothing is kept."""
    for _ in stream:
        pass


def backup(db: Path, folder: Path, keep_days: int, today: date) -> Path | None:
    """Today's copy of the database, unless it exists already; older copies beyond keep_days are removed."""
    target = folder / f"{db.stem}-{today:%Y%m%d}.db"
    if target.exists() or not db.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    src, dst = sqlite3.connect(db), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    for old in sorted(folder.glob(f"{db.stem}-*.db"))[:-keep_days]:
        old.unlink()
    return target


MIN_GAP = 1.0  # seconds between two passes' starts (DEC-070: was 5; only messages wake a pass now, not reports)


def next_pass(started: float, every: float, dues: list[float]) -> float:
    """When the next pass starts: the timer's turn, or sooner when a trader's quiet window ends."""
    return min([started + every, *dues])


def _every(s: Settings) -> float:
    """The timer: shorter while a draft waits for a buyer's approval (DEC-070)."""
    c, until = s.serve, jobs.WATCH["approvals_until"]
    if until and datetime.now(until.tzinfo) < until:
        return min(c.get("approval_poll_seconds", 3), c.get("jobs_every_seconds", 30))
    return c.get("jobs_every_seconds", 30)


def _jobs(s: Settings, no_sheet: bool, stop: threading.Event) -> None:
    c = s.serve
    quiets = {s.conversation["quiet_window_seconds"], s.conversation.get("quiet_short_seconds", 0),
              s.conversation.get("quiet_partial_seconds", 0)}  # DEC-066, DEC-068: any of them may end
    db, folder = ROOT / s.channel["webhook_db"], ROOT / c.get("backup_dir", "data/backups")
    dues: list[float] = []  # when quiet windows end (monotonic): a pass then sends what waited for them
    try:
        print(f"{_now()} {jobs.warm_up(s)}", flush=True)
    except Exception as e:  # the first pass loads them instead
        print(f"{_now()} warm-up failed: {type(e).__name__}; the first message loads them", flush=True)
    started = time.monotonic() - MIN_GAP
    while not stop.is_set():
        stop.wait(max(0.0, started + MIN_GAP - time.monotonic()))
        started = time.monotonic()
        dues = [d for d in dues if d > started] + [t + q + 1 for t in ARRIVALS.take() for q in quiets if q]
        try:
            print(f"{_now()} {jobs.run_once(s, no_sheet)}", flush=True)
        except SystemExit as e:  # the jobs refused to run (a setting is missing): tried again next pass
            print(f"{_now()} jobs stopped: {e}", flush=True)
        except Exception as e:  # never the message: an error's text can quote one
            print(f"{_now()} jobs failed: {type(e).__name__}; the next pass runs as usual", flush=True)
            capture.record("error", payload={"where": "jobs pass", "error": f"{type(e).__name__}: {str(e)[:1000]}"})
        try:
            if made := backup(db, folder, c.get("backup_keep_days", 14), date.today()):
                print(f"{_now()} backup: {made.relative_to(ROOT)}", flush=True)
        except Exception as e:
            print(f"{_now()} backup failed: {type(e).__name__}", flush=True)
        if not stop.is_set():  # a new body (or stopping) wakes it early
            ARRIVALS.event.wait(max(0.5, next_pass(started, _every(s), dues) - time.monotonic()))


def _git_commit() -> str | None:
    """The commit the code folder is on (read from .git, no git command), for the capture's deploy record."""
    try:
        git = ROOT / ".git"
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head[5:]
        if (git / ref).exists():
            return (git / ref).read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split()[0]
    except Exception:
        pass
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="The webhook and the jobs every minute, in one process (DEC-057).")
    ap.add_argument("--no-sheet", action="store_true", help="records to the store only; nothing is sent")
    ap.add_argument("--log", type=Path, help="append everything printed to this file (a scheduled task has no console)")
    ap.add_argument("--quick-tunnel", action="store_true",
                    help="start a Cloudflare quick tunnel and print Meta's callback URL on it (testing; a permanent "
                         "tunnel runs as a Windows service instead)")
    args = ap.parse_args()
    terminal = sys.stdout
    try:
        terminal.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # no terminal (a scheduled task)
        pass
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = _Both(terminal, open(args.log, "a", encoding="utf-8", buffering=1))
        print(f"{_now()} logging to {args.log.resolve()}", flush=True)
    s = get_settings()
    token = get_secrets().telemetry_token
    if capture.start(s):  # the data capture (capture.enabled): which code and settings are running from now
        capture.record("deploy", payload={"pipeline_version": s.pipeline_version, "config_hash": s.config_hash,
                                          "git_commit": _git_commit(),
                                          "env_sending_enabled": bool(get_secrets().agent_sending_enabled),
                                          "live_sending": (s.channel or {}).get("live_sending")})
    if telemetry.start(s, token.get_secret_value() if token else None):  # DEC-100: what is printed goes there too
        sys.stdout = telemetry.Tee(sys.stdout)
        sys.stderr = sys.stdout if args.log else telemetry.Tee(sys.stderr)
        print(f"{_now()} telemetry: on (Axiom dataset {s.telemetry['dataset']})", flush=True)
    c = s.serve
    print(f"{_now()} serving: provider {s.channel['provider']}, webhook on {c.get('host', '127.0.0.1')}:{c.get('port', 8000)}, "
          f"jobs on each new message and every {c.get('jobs_every_seconds', 30)} s"
          f"{', no sheet: nothing is sent' if args.no_sheet else ''}", flush=True)
    tunnel = None
    if args.quick_tunnel:
        tunnel, url = quick_tunnel(c.get("port", 8000), c.get("cloudflared"))
        print(f"{_now()} quick tunnel: {url}; to send the number's webhooks here (only while no other agent runs): "
              f"python -m purchase_agent.webhook.subscriptions set --url {url}, and clear it after", flush=True)
    stop = threading.Event()
    worker = threading.Thread(target=_jobs, args=(s, args.no_sheet, stop), name="jobs", daemon=True)
    worker.start()
    if capture.active():  # the capture's nightly tables and uploads, beside the jobs
        from purchase_agent.njt import shaping
        shipping = s if get_secrets().capture_ship_enabled else s.model_copy(  # only the agent's server uploads
            update={"capture": {**s.capture, "destinations": []}})
        threading.Thread(target=capture_ship.run_forever, args=(shipping, stop),
                         kwargs={"before": lambda now: shaping.nightly(s, now)}, name="capture-ship", daemon=True).start()
        to = (", ".join(d["name"] for d in s.capture.get("destinations") or [] if d.get("enabled", True))
              if get_secrets().capture_ship_enabled else "nowhere (CAPTURE_SHIP_ENABLED is off: kept on this machine)")
        to = to or "no bucket (capture.destinations)"
        print(f"{_now()} data capture: tables at {s.capture.get('shape_at', '02:00')} India time; shipping to {to} every "
              f"{s.capture.get('ship_every_seconds', 300)} s", flush=True)
    try:
        uvicorn.run(app, host=c.get("host", "127.0.0.1"), port=c.get("port", 8000), log_level="warning")
    finally:
        stop.set()
        ARRIVALS.event.set()  # out of its wait
        worker.join(timeout=120)  # a pass in progress finishes first
        if tunnel:
            tunnel.terminate()
        print(f"{_now()} stopped", flush=True)


if __name__ == "__main__":
    main()
