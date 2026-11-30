"""Shipping the data capture to its buckets (logging design, 23 Nov 2026).

Each run (every `capture.ship_every_seconds`, from serve) uploads to every enabled destination in
`capture.destinations`:
- each closed hourly file, gzipped, to `raw/v1/date=YYYY-MM-DD/hour=HH/<host>-<pid>-<sha256[:16]>.jsonl.gz`, and each
  finished backfill run's files to `raw/v1/backfill/<run>/<type>-<sha256[:16]>.jsonl.gz`;
- the daily tables (`<capture.dir>/shaped/v1/...`) to the same path: derived and rewritten by each re-shaping, so
  sent again when rewritten and never under retention;
- each stored attachment (`media.local_dir`) to `media/<path>`, and each kept file version (`<capture.dir>/files`)
  to `media/files/<path>`.

Each object goes once, under governance-mode retention for `capture.retention_years` with a SHA-256 checksum, and
counts as shipped only when the bucket reports it at its size; then a line goes into `<capture.dir>/manifest.jsonl`.
Nothing local is ever deleted.

Also (26 Nov) the database's daily copy (`serve.backup_dir`) of the last `capture.backup_days` days, gzipped, to
`backups/<file>.gz`, with no retention: the bucket's lifecycle rule on `backups/` deletes each after that many days
(the key can't delete). A backup that fails is noted and tried again on the next run; it never holds up the capture.

A failed upload backs off 1, 2, 4 … minutes, at most 60. A destination that refuses the key (its owner closed it, or
the key lost a permission) is noted once and tried again every 6 hours. The control of a bucket stays with its owner.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import sys
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

CLOSED_CODES = {"AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch", "AllAccessDisabled", "AccountProblem"}
CLOSED_RETRY = timedelta(hours=6)
MAX_BACKOFF_MINUTES = 60
GRACE = timedelta(minutes=2)  # an hour's file counts as closed this long after the hour ends
HOUR_FILE = re.compile(r"^(\d{2})-(.+)\.jsonl$")

LAST: ShipReport | None = None  # the latest run's report (the Control tab's warning)


@dataclass
class ShipReport:
    shipped: int = 0
    pending: int = 0  # files waiting for a destination that is open
    oldest_pending_hours: float = 0.0
    failed: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)  # destinations refusing the key: their owner closed them
    free_disk_gb: float | None = None
    warning: str = ""  # the backlog too old or the disk too full, for the Control tab
    at: datetime | None = None  # when the run ended


@dataclass
class _Item:
    path: Path
    rel: str  # the file's path under the data folder, as the manifest names it
    kind: str  # raw or media
    key: str  # the object key without the destination's prefix; {sha} is the content's sha256[:16]
    since: datetime  # when it could first be shipped
    size: int
    ident: str = ""  # what makes it "already shipped": its size; a daily table's size and time (it is rewritten)


class ShipError(RuntimeError):
    pass


class Shipper:
    def __init__(self, settings, client_for: Callable[[dict], object] | None = None, root: Path | None = None,
                 media_dir: Path | None = None, backups_dir: Path | None = None) -> None:
        from purchase_agent.config import ROOT
        cfg = getattr(settings, "capture", None) or {}
        media = getattr(settings, "media", None) or {}
        serve = getattr(settings, "serve", None) or {}
        self.cfg = cfg
        self.backups = Path(backups_dir) if backups_dir else ROOT / str(serve.get("backup_dir") or "data/backups")
        self.backup_days = float(cfg.get("backup_days") or 0)  # 0: the database's copies stay on the server only
        self._backup_error = ""
        self.data = ROOT / "data"
        self.root = Path(root) if root else ROOT / str(cfg.get("dir") or "data/capture")
        self.media_dir = Path(media_dir) if media_dir else ROOT / str(media.get("local_dir") or "data/media")
        self.dests = [d for d in cfg.get("destinations") or [] if d.get("enabled", True)]
        self.client_for = client_for or s3_client
        self.years = int(cfg.get("retention_years") or 10)
        self.manifest = self.root / "manifest.jsonl"
        self._clients: dict[str, object] = {}
        self._next_try: dict[str, datetime] = {}
        self._failures: dict[str, int] = {}
        self._closed: set[str] = set()
        self._done: set[tuple[str, str, str]] | None = None  # the manifest, read once, then kept up to date here
        global _WARN_HOURS
        _WARN_HOURS = float(self.cfg.get("backlog_warn_hours") or 3)

    def ship_once(self, now: datetime | None = None) -> ShipReport:
        """One run: whatever is not yet in each open destination, uploaded and checked. Never raises."""
        global LAST
        now = now or datetime.now(timezone.utc)
        report = ShipReport()
        items = self._items(now)
        if self._done is None:
            self._done = self._shipped()
        done = self._done
        for dest in self.dests:
            name = dest["name"]
            todo = [i for i in items if (name, i.rel, i.ident) not in done]
            if not todo or (name in self._next_try and now < self._next_try[name]):
                continue
            try:
                client = self._client(dest)
                for item in todo:
                    self._put(client, dest, item, now)
                    done.add((name, item.rel, item.ident))
                    report.shipped += 1
            except Exception as e:
                self._failed(dest, e, now, report)
            else:
                self._failures.pop(name, None)
                self._next_try.pop(name, None)
                if name in self._closed:
                    self._closed.discard(name)
                    print(f"capture: {name} takes uploads again", flush=True)
        for dest in self.dests if self.backup_days else []:  # after the capture, and never in its way
            if dest["name"] in self._closed or (dest["name"] in self._next_try and now < self._next_try[dest["name"]]):
                continue
            try:
                report.shipped += self._ship_backups(self._client(dest), dest, now, done)
                self._backup_error = ""
            except Exception as e:
                error = f"{dest['name']}: backups: {_code(e) or type(e).__name__}"
                report.failed.append(error)
                if error != self._backup_error:  # once, not every run
                    print(f"capture: the database's backup couldn't be uploaded ({error}); tried again next run", flush=True)
                self._backup_error = error
        report.closed = sorted(self._closed)
        waiting = [i for i in items if any((d["name"], i.rel, i.ident) not in done
                                           for d in self.dests if d["name"] not in self._closed)]
        report.pending = len(waiting)
        if waiting:
            report.oldest_pending_hours = round(max((now - i.since).total_seconds() for i in waiting) / 3600, 2)
        report.free_disk_gb = _free_gb(self.root)
        report.warning = self._warning(report)
        report.at = now
        LAST = report
        _record(report)
        return report

    def _items(self, now: datetime) -> list[_Item]:
        """Every closed hourly file and every media file, oldest first."""
        items = []
        if self.root.exists():
            for f in sorted(self.root.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/*.jsonl")):
                m = HOUR_FILE.match(f.name)
                if not m:
                    continue
                y, mo, d = f.parent.parent.parent.name, f.parent.parent.name, f.parent.name
                start = datetime(int(y), int(mo), int(d), int(m.group(1)), tzinfo=timezone.utc)
                if now < start + timedelta(hours=1) + GRACE:
                    continue  # this hour's file is still being written
                items.append(_Item(f, _rel(f, self.data), "raw",
                                   f"raw/v1/date={y}-{mo}-{d}/hour={m.group(1)}/{m.group(2)}-{{sha}}.jsonl.gz",
                                   start + timedelta(hours=1), f.stat().st_size, str(f.stat().st_size)))
            for f in sorted(self.root.glob("backfill/[0-9]*/*.jsonl")):  # a finished backfill run (a hidden folder isn't)
                st = f.stat()
                items.append(_Item(f, _rel(f, self.data), "raw", f"raw/v1/backfill/{f.parent.name}/{f.stem}-{{sha}}.jsonl.gz",
                                   datetime.fromtimestamp(st.st_mtime, timezone.utc), st.st_size, str(st.st_size)))
            for f in sorted(self.root.glob("shaped/v1/*/date=*/part-0.jsonl.gz")):  # the daily tables
                st = f.stat()
                items.append(_Item(f, _rel(f, self.data), "shaped", f.relative_to(self.root).as_posix(),
                                   datetime.fromtimestamp(st.st_mtime, timezone.utc), st.st_size,
                                   f"{st.st_size}:{st.st_mtime_ns}"))
        for base, under in ((self.media_dir, ""), (self.root / "files", "files/")):  # media: by date; files: by kind
            if not base.exists():
                continue
            for f in sorted(p for p in base.rglob("*") if p.is_file()):
                st = f.stat()
                items.append(_Item(f, _rel(f, self.data), "media", f"media/{under}{f.relative_to(base).as_posix()}",
                                   datetime.fromtimestamp(st.st_mtime, timezone.utc), st.st_size, str(st.st_size)))
        return items

    def _shipped(self) -> set[tuple[str, str, str]]:
        """(destination, file, what identified it when shipped) for every line of the manifest."""
        done = set()
        if self.manifest.exists():
            for line in self.manifest.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    done.add((row["destination"], row["file"], str(row.get("ident") or row["local_size"])))
                except (ValueError, KeyError, TypeError):
                    continue  # a line cut short by a crash: that file is checked again
        return done

    def _client(self, dest: dict):
        if dest["name"] not in self._clients:
            self._clients[dest["name"]] = self.client_for(dest)
        return self._clients[dest["name"]]

    def _put(self, client, dest: dict, item: _Item, now: datetime) -> None:
        data = item.path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        body = gzip.compress(data, mtime=0) if item.kind == "raw" else data
        key = (dest.get("prefix") or "") + item.key.replace("{sha}", sha[:16])
        kept = {} if item.kind == "shaped" else {  # the daily tables are derived: rewritten, never retained
            "ObjectLockMode": "GOVERNANCE", "ObjectLockRetainUntilDate": _years_after(now, self.years)}
        put = client.put_object(Bucket=dest["bucket"], Key=key, Body=body, ChecksumAlgorithm="SHA256", **kept,
                                ContentType="application/gzip" if item.kind in ("raw", "shaped") else _mime(item.path))
        verified = True
        try:
            head = client.head_object(Bucket=dest["bucket"], Key=key)
        except Exception as e:  # the key can't read back (a 403): S3 took the upload, so it isn't sent again
            if _code(e) not in CLOSED_CODES | {"403", "Forbidden"}:
                raise
            verified, head = False, None
        if head is not None and int(head.get("ContentLength", -1)) != len(body):
            raise ShipError(f"{key}: the bucket holds {head.get('ContentLength')} bytes, {len(body)} were sent")
        line = {"file": item.rel, "destination": dest["name"], "key": key, "sha256": sha, "size": len(body),
                "local_size": item.size, "ident": item.ident, "etag": (put or {}).get("ETag"), "verified": verified,
                "at": now.isoformat(timespec="seconds")}
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        with self.manifest.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    def _ship_backups(self, client, dest: dict, now: datetime, done: set) -> int:
        """The database's daily copies from the last capture.backup_days days, each once, gzipped, to backups/ with no
        retention (the bucket's lifecycle rule deletes them). A copy still being written (changed in the last 10
        minutes) waits for the next run. Returns how many went."""
        sent = 0
        for f in sorted(self.backups.glob("*.db")) if self.backups.exists() else []:
            st = f.stat()
            age = now - datetime.fromtimestamp(st.st_mtime, timezone.utc)
            rel, ident = _rel(f, self.data), str(st.st_size)
            if age > timedelta(days=self.backup_days) or age < timedelta(minutes=10) or (dest["name"], rel, ident) in done:
                continue
            key = (dest.get("prefix") or "") + f"backups/{f.name}.gz"
            tmp = self.backups / ".upload" / f"{f.name}.gz"
            tmp.parent.mkdir(exist_ok=True)
            try:
                with f.open("rb") as src, gzip.open(tmp, "wb", compresslevel=6) as out:
                    shutil.copyfileobj(src, out)
                size = tmp.stat().st_size
                client.upload_file(str(tmp), dest["bucket"], key,
                                   ExtraArgs={"ContentType": "application/gzip", "ChecksumAlgorithm": "SHA256"})
            finally:
                tmp.unlink(missing_ok=True)
            verified = True
            try:
                head = client.head_object(Bucket=dest["bucket"], Key=key)
            except Exception as e:  # the key can't read back (a 403): S3 took the upload
                if _code(e) not in CLOSED_CODES | {"403", "Forbidden"}:
                    raise
                verified, head = False, None
            if head is not None and int(head.get("ContentLength", -1)) != size:
                raise ShipError(f"{key}: the bucket holds {head.get('ContentLength')} bytes, {size} were sent")
            line = {"file": rel, "destination": dest["name"], "key": key, "size": size, "local_size": st.st_size,
                    "ident": ident, "kind": "backup", "verified": verified, "at": now.isoformat(timespec="seconds")}
            self.manifest.parent.mkdir(parents=True, exist_ok=True)
            with self.manifest.open("a", encoding="utf-8") as m:
                m.write(json.dumps(line, ensure_ascii=False) + "\n")
            done.add((dest["name"], rel, ident))
            sent += 1
        return sent

    def _failed(self, dest: dict, e: Exception, now: datetime, report: ShipReport) -> None:
        name, code = dest["name"], _code(e)
        report.failed.append(f"{name}: {code or type(e).__name__}: {str(e)[:200]}")
        if code in CLOSED_CODES:  # the owner closed it (or the key lost a permission): quiet, every 6 hours
            if name not in self._closed:
                print(f"capture: {name} refuses the key ({code}): closed by the bucket owner, or the key lost "
                      f"s3:PutObject / s3:PutObjectRetention / s3:GetObject. Local files are kept; tried again every "
                      f"6 hours", flush=True)
            self._closed.add(name)
            self._next_try[name] = now + CLOSED_RETRY
            self._clients.pop(name, None)
            return
        n = self._failures[name] = self._failures.get(name, 0) + 1
        wait = min(2 ** (n - 1), MAX_BACKOFF_MINUTES)
        self._next_try[name] = now + timedelta(minutes=wait)
        print(f"capture: shipping to {name} failed ({code or type(e).__name__}); next try in {wait} min", flush=True)

    def _warning(self, report: ShipReport) -> str:
        notes = []
        if report.oldest_pending_hours > float(self.cfg.get("backlog_warn_hours") or 3):
            notes.append(f"data capture: {report.pending} files not shipped, the oldest {report.oldest_pending_hours:.0f} h")
        if report.free_disk_gb is not None and report.free_disk_gb < float(self.cfg.get("disk_warn_gb") or 2):
            notes.append(f"data capture: {report.free_disk_gb:.1f} GB of disk free")
        return "; ".join(notes)


_WARN_HOURS = 3.0


def warning() -> str:
    """For the Control tab, empty when all is well: the latest run's warning (backlog or disk), no shipping run for
    capture.backlog_warn_hours (the shipper stalled), records this process couldn't write."""
    from purchase_agent.core import capture
    notes = [LAST.warning] if LAST and LAST.warning else []
    if LAST and LAST.at and datetime.now(timezone.utc) - LAST.at > timedelta(hours=_WARN_HOURS):
        notes.append(f"data capture: no shipping run for {(datetime.now(timezone.utc) - LAST.at).total_seconds() / 3600:.0f} h")
    if capture.failures():
        notes.append(f"data capture: {capture.failures()} records couldn't be written")
    return "; ".join(notes)


def s3_client(dest: dict):
    """An S3 client for one destination: the capture's own key from .env when set, else the machine's role."""
    import boto3

    from purchase_agent.config import get_secrets
    secrets = get_secrets()
    key, secret = secrets.capture_aws_access_key_id, secrets.capture_aws_secret_access_key
    creds = ({"aws_access_key_id": key.get_secret_value(), "aws_secret_access_key": secret.get_secret_value()}
             if key and secret else {})
    return boto3.client("s3", region_name=dest.get("region") or "ap-south-1", **creds)


def run_forever(settings, stop: threading.Event, before: Callable[[datetime], object] | None = None) -> None:
    """serve's background thread: every capture.ship_every_seconds until stopped, `before` (the nightly shaping),
    then a shipping run when a destination is set."""
    shipper = Shipper(settings)
    every = float((settings.capture or {}).get("ship_every_seconds") or 300)
    while not stop.is_set():
        if before:
            try:
                before(datetime.now(timezone.utc))
            except Exception as e:  # never stops the shipping
                print(f"capture: the step before shipping failed ({type(e).__name__})", flush=True)
        if not shipper.dests:
            stop.wait(every)
            continue
        try:
            report = shipper.ship_once()
        except Exception as e:  # never ends the thread: the next run tries again
            print(f"capture: the shipping run failed ({type(e).__name__}: {str(e)[:200]})", flush=True)
            stop.wait(every)
            continue
        if report.shipped or report.failed or report.warning:
            print(f"capture: shipped {report.shipped}, waiting {report.pending}"
                  + (f", oldest {report.oldest_pending_hours} h" if report.pending else "")
                  + (f"; {report.warning}" if report.warning else ""), flush=True)
        stop.wait(every)


def _code(e: Exception) -> str | None:
    """The S3 error code (botocore's ClientError carries it in response['Error']['Code'])."""
    try:
        return str(getattr(e, "response", {}).get("Error", {}).get("Code") or "") or None
    except Exception:
        return None


def _rel(path: Path, data: Path) -> str:
    try:
        return path.resolve().relative_to(data.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _years_after(at: datetime, years: int) -> datetime:
    try:
        return at.replace(year=at.year + years)
    except ValueError:  # 29 Feb
        return at.replace(year=at.year + years, day=28)


def _mime(path: Path) -> str:
    import mimetypes
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _free_gb(path: Path) -> float | None:
    try:
        probe = path if path.exists() else path.parent
        return round(shutil.disk_usage(probe).free / 1e9, 1)
    except OSError:
        return None


def _record(report: ShipReport) -> None:
    """DEC-224: each shipping round's report in the capture itself (it goes up with the next hour's file)."""
    try:
        from purchase_agent.core import capture
        capture.record("capture_ship", payload={k: v for k, v in asdict(report).items() if k != "failed"},
                       metrics={"failed": len(report.failed)})
    except Exception:
        pass


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Ship the data capture to its buckets once and report.")
    p.parse_args()
    from purchase_agent.config import get_settings
    s = get_settings()
    if not (s.capture or {}).get("destinations"):
        raise SystemExit("capture.destinations is empty: nowhere to ship")
    report = Shipper(s).ship_once()
    print(json.dumps(asdict(report), indent=1))


if __name__ == "__main__":
    main()
