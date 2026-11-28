"""NJT's source files, read from NJT's Google Drive (milestone C2; DEC-037, DEC-038).

    uv run python -m purchase_agent.njt.sources            # check now: fetch and vet anything new
    uv run python -m purchase_agent.njt.sources --retry    # also re-check versions refused before

- The ROCE template is an .xlsx file in NJT's Drive: a changed checksum means a new version, which
  is downloaded. The master quotation sheet is a Google Sheet since 7 Nov (DEC-097): when its last
  edit time changes it is exported as .xlsx and checked, and kept as a new version only if a value
  the engine reads changed (NJT edits its other tabs often). The To Purchase tab of Purchase Plan &
  inventory is a Google Sheet: the tab is read and compared with the last snapshot.
- Every version is kept in sources.versions_dir, named by date and checksum, never overwritten.
  current.json there says which versions are in use, keeps a history of every version used (by the
  sheet_hash and demand_hash records carry), and what was refused.
- A new pricing version is used only once the engine loads it, reproduces the master's own buy-price
  grid, and takes no value from the template that it took from the master before (a master cell
  gone blank or to an error, like 13 Oct's #REF!). A new To Purchase snapshot is used only once its
  header row is found and it isn't empty. Otherwise the last good version stays, and the check says
  why. A refusal is remembered (by checksum and pipeline version) only when the file is at fault.
- Offline runs check at their start; the live loop's timer (B1/B2) calls refresh() and Google is
  asked at most every sources.check_every_minutes. With sources.read_from: local, or when Google
  can't be reached, the last good versions are used, then the files at pricing.template_path,
  pricing.master_path and demand.to_purchase_path.

Prints counts, file names and processor labels, never sheet values (Hard rule 5).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from purchase_agent.config import ROOT, Settings, get_secrets, get_settings
from purchase_agent.core.google_files import GOOGLE_SHEET, GoogleFiles
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.pricing import PriceTemplate, SheetChanged, sheet_hash
from purchase_agent.core import capture

STATE = "current.json"
FROM_TEMPLATE = "template used"  # how the engine's `differences` mark a value taken from the template


def _folder(s: Settings) -> Path:
    return ROOT / s.sources["versions_dir"]


def _google(s: Settings) -> bool:
    return s.sources["read_from"] == "google"


def _state(s: Settings) -> dict:
    """current.json, or {} when it's missing or unreadable: a run never stops over it."""
    try:
        return json.loads((_folder(s) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(s: Settings, state: dict) -> None:
    path = _folder(s) / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # whole or not at all


def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _recorded(state: dict, name: str) -> Path | None:
    entry = state.get(name) or {}
    return ROOT / entry["path"] if entry.get("path") else None


def _in_use(state: dict, name: str) -> Path | None:
    path = _recorded(state, name)
    return path if path and path.exists() else None


def pricing_paths(s: Settings) -> tuple[Path, Path]:
    """(template, master) in use: the last vetted versions, else pricing.template_path and master_path."""
    state = _state(s) if _google(s) else {}
    return (_in_use(state, "template") or ROOT / s.pricing.template_path,
            _in_use(state, "master") or ROOT / s.pricing.master_path)


def demand_path(s: Settings) -> Path:
    """The To Purchase rows in use: the last good snapshot, else demand.to_purchase_path."""
    state = _state(s) if _google(s) else {}
    return _in_use(state, "to_purchase") or ROOT / s.demand["to_purchase_path"]


def describe(s: Settings) -> str:
    """Which versions are in use, and where a config copy stands in for a version from Drive."""
    state = _state(s) if _google(s) else {}
    parts = []
    for name, path in zip(("template", "master", "to_purchase"), (*pricing_paths(s), demand_path(s))):
        recorded = _recorded(state, name)
        note = ("" if not _google(s) or (recorded and recorded.exists()) else
                " (its recorded version is missing: the config's copy)" if recorded else " (the config's copy)")
        parts.append(f"{name} {path.name}{note}")
    return "sources in use: " + "; ".join(parts)


def warnings(s: Settings) -> str:
    """What is wrong with NJT's files right now (a version refused, a file that can't be read), kept until a
    later check finds it fixed: the Control tab shows it (DEC-038)."""
    return " | ".join(w for w in (_state(s).get("warnings") or {}).values() if w) if _google(s) else ""


def _warn(state: dict, kind: str, notes: list[str], problem: bool) -> list[str]:
    state.setdefault("warnings", {})[kind] = " ".join(notes) if problem else ""
    return notes


def _history(state: dict, kind: str, version: str, files: list[Path]) -> None:
    """Map a version records carry (sheet_hash, demand_hash) to its files, once."""
    history = state.setdefault("history", [])
    if not any(h["kind"] == kind and h["version"] == version for h in history):
        history.append({"kind": kind, "version": version, "files": [_rel(f) for f in files], "first_used": _now()})
        capture.record("source_version", payload={"kind": kind, "version": version, "files": [_rel(f) for f in files]})
        for f in files:  # the file itself, kept with the capture
            capture.keep_file(f, f"sources/{kind}/{version}")


def refresh(s: Settings, force: bool = False, retry: bool = False) -> list[str]:
    """Check NJT's files and bring in whatever is new and passes its checks: one line per outcome.
    retry forgets earlier refusals. Never raises: a run goes on with the last good versions."""
    if not _google(s):
        return ["sources: read_from is local, so the files named in config are used"]
    state = _state(s)
    last = state.get("checked_at")
    every = timedelta(minutes=s.sources["check_every_minutes"])
    if not force and last and datetime.fromisoformat(last) > datetime.now(timezone.utc) - every:
        return []
    if retry:
        state.pop("rejected", None)
        state.pop("rejected_to_purchase", None)
    key = get_secrets().google_sa_json
    if not key:
        return ["sources: GOOGLE_SA_JSON isn't set, so Google wasn't checked: the last good versions are used"]
    try:
        files = GoogleFiles(Path(key) if Path(key).is_absolute() else ROOT / key)
    except Exception as e:
        return [f"sources: no Google access ({type(e).__name__}: {str(e)[:150]}): the last good versions are used"]
    notes = []
    for name, step in (("pricing", _refresh_pricing), ("demand", _refresh_demand)):
        try:
            notes += step(s, files, state)
        except Exception as e:  # network, permissions, quota: never stop a run over it
            notes += _warn(state, name, [f"{name}: couldn't check ({type(e).__name__}: {str(e)[:150]}); the last good "
                                         f"version stays"], True)
    # whatever this check leaves in use (the state in hand, not yet saved), so every version records carry is
    # traceable; a fresh install has no files until a check has fetched them
    template = _in_use(state, "template") or ROOT / s.pricing.template_path
    master = _in_use(state, "master") or ROOT / s.pricing.master_path
    if template.exists() and master.exists():
        _history(state, "pricing", sheet_hash(template, master), [template, master])
    if (demand := _in_use(state, "to_purchase") or ROOT / s.demand["to_purchase_path"]).exists():
        _history(state, "demand", hashlib.sha256(demand.read_bytes()).hexdigest()[:12], [demand])
    state["checked_at"] = _now()
    try:
        _save(s, state)
    except OSError as e:
        notes.append(f"sources: couldn't save {STATE} ({type(e).__name__}); the next check repeats this one")
    return notes


def _refresh_pricing(s: Settings, files: GoogleFiles, state: dict) -> list[str]:
    cfg = s.pricing
    in_use = dict(zip(("template", "master"), pricing_paths(s)))
    candidate, new, notes = dict(in_use), [], []
    exported: dict[str, str] = {}  # DEC-097: Google Sheets exported this check, {name: "file id@modifiedTime"}
    seen = state.setdefault("drive_modified", {})
    for name, file_id in (("template", cfg.template_sheet_id), ("master", cfg.master_sheet_id)):
        if not file_id:
            continue
        meta = files.meta(file_id)
        md5 = meta.get("md5Checksum")
        stamp = f"{file_id}@{meta.get('modifiedTime')}"
        if meta.get("mimeType") == GOOGLE_SHEET:  # exported as .xlsx, when it has been edited since the last look
            if seen.get(name) == stamp:
                continue
            data = files.export_xlsx(file_id)
            md5 = hashlib.md5(data).hexdigest()
            path = _folder(s) / name / f"{meta['modifiedTime'][:16].replace(':', '')}Z_{md5[:8]}.xlsx"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            exported[name] = stamp
        elif not md5:  # neither an uploaded file nor a Google Sheet
            notes.append(f"pricing: the {name} on Drive is a {meta.get('mimeType')}, which isn't read; the {name} in "
                         f"use stays")
            continue
        else:
            if in_use[name].exists() and _md5(in_use[name]) == md5:
                continue
            path = _folder(s) / name / f"{meta['modifiedTime'][:16].replace(':', '')}Z_{md5[:8]}.xlsx"
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(files.download(file_id, md5))
        candidate[name] = path
        new.append(f"{name} ({meta['name']}, saved as {path.name})")
    if not new:
        return _warn(state, "pricing", notes or ["pricing: master and template unchanged"], bool(notes))
    what = "; ".join(new)
    refused = state.setdefault("rejected", {})
    key = f"{_md5(candidate['template'])}+{_md5(candidate['master'])}@{s.pipeline_version}"
    if key in refused:
        seen.update(exported)
        return _warn(state, "pricing", notes + [f"pricing: the new {what} failed its checks before ({refused[key]}); "
                                                f"the last good version stays (--retry checks it again)"], True)
    try:
        before = PriceTemplate.load(cfg, in_use["template"], in_use["master"])
    except Exception:
        before = None
    try:
        engine = PriceTemplate.load(cfg, candidate["template"], candidate["master"])
        grid, problems = engine.master_grid()
    except SheetChanged as e:  # a formula or named range the engine reads has moved
        engine, grid, problems = None, {}, [f"SheetChanged: {e}"]
    except Exception as e:  # not shown to be the file's fault (a lock, a bug): not remembered
        return _warn(state, "pricing", notes + [f"pricing: couldn't check the new {what} ({type(e).__name__}: "
                                                f"{str(e)[:150]}); the last good version stays and the next check tries again"], True)
    if engine and before:
        was = {d for d in before.differences if FROM_TEMPLATE in d}
        problems += [f"now taken from the template: {d}" for d in engine.differences
                     if FROM_TEMPLATE in d and d not in was]
    if problems:
        seen.update(exported)  # the file's fault: not exported again until it is edited
        refused[key] = "; ".join(problems[:3])[:300]
        return _warn(state, "pricing", notes + [f"pricing: the new {what} is NOT used, {len(problems)} problem(s): "
                                                + "; ".join(problems[:5]) + ". The last good version stays."], True)
    seen.update(exported)
    if (before and exported and len(exported) == len(new) and _inputs(before) == _inputs(engine)
            and before.master_grid()[0] == grid):  # an edit elsewhere in the Sheet: no new version
        for name in exported:
            candidate[name].unlink(missing_ok=True)
        return _warn(state, "pricing", notes + [f"pricing: the {', '.join(exported)} on Drive was edited, but no value "
                                                f"the engine reads changed; the version in use stays"], bool(notes))
    unpriced = [d for d in engine.differences if "only in the master" in d]
    moved = (f"{_changes(before.master_grid()[0], grid)} {_inputs_moved(_inputs(before), _inputs(engine))}"
             if before else "No earlier version to compare with.")
    for name in ("template", "master"):
        state[name] = {"path": _rel(candidate[name]), "md5": _md5(candidate[name]), "in_use_since": _now()}
    return _warn(state, "pricing", notes + [f"pricing: new {what} in use (version {engine.sheet_hash}): all {len(grid)} "
                                            f"master buy prices reproduced. {moved}"
                                            + (f" {len(unpriced)} processor(s) only in the master aren't priced (no "
                                               f"generation in the template): {unpriced[:5]}" if unpriced else "")], bool(notes))


def _changes(old: dict, new: dict) -> str:
    """How the master's buy prices moved: counts and the median change, never the prices (Hard rule 5)."""
    both = old.keys() & new.keys()
    moved = [k for k in both if old[k] != new[k]]
    up = sum(new[k] > old[k] for k in moved)
    pct = [new[k] / old[k] - 1 for k in moved if old[k]]
    text = f"Against the version before: {len(moved)} of {len(both)} buy prices changed ({up} up, {len(moved) - up} down"
    text += f", median change {statistics.median(pct):+.1%})" if pct else ")"
    if added := len(new.keys() - old.keys()):
        text += f"; {added} new"
    if gone := len(old.keys() - new.keys()):
        text += f"; {gone} no longer listed"
    return text + "."


def _inputs(engine: PriceTemplate) -> dict[tuple, object]:
    """Every value the engine reads from the two files, by name: rate tables, K, C, GST %, settings."""
    out: dict[tuple, object] = {("GST %",): engine.gst}
    out |= {("K", k): v for k, v in engine.k.items()} | {("C", k): v for k, v in engine.c.items()}
    out |= {("setting", k): v for k, v in engine.variables.items()}
    for key, rows in engine.tables.items():
        out |= {(*key, str(row[0])): tuple(row[1:]) for row in rows}
    return out


def _inputs_moved(old: dict, new: dict) -> str:
    """Counts, by kind, of the engine's inputs that differ between two versions (no values: Hard rule 5)."""
    differ = [k for k in old.keys() | new.keys() if old.get(k) != new.get(k)]
    if not differ:
        return f"Every value the engine reads ({len(new)}) is unchanged, so no target moves."
    kinds = Counter(k[0] if k[0] in ("GST %", "K", "C", "setting") else f"{k[0]} {k[1]} rates" for k in differ)
    return (f"{len(differ)} of {len(old.keys() | new.keys())} values the engine reads differ ("
            + ", ".join(f"{kind}: {n}" for kind, n in sorted(kinds.items())) + "), so targets may move.")


def _refresh_demand(s: Settings, files: GoogleFiles, state: dict) -> list[str]:
    sheet_id, tab = s.demand.get("to_purchase_sheet_id"), s.demand["to_purchase_tab"]
    if not sheet_id:
        return []
    grid = files.tab(sheet_id, tab)
    rows_sha = hashlib.sha256(json.dumps(grid, ensure_ascii=False, default=str).encode()).hexdigest()
    if rows_sha == (state.get("to_purchase") or {}).get("rows_sha256"):
        return _warn(state, "demand", ["demand: To Purchase unchanged"], False)
    refused = state.setdefault("rejected_to_purchase", {})
    if (key := f"{rows_sha}@{s.pipeline_version}") in refused:
        return _warn(state, "demand", [f"demand: To Purchase still holds the version refused before ({refused[key]}); "
                                       f"the last good one stays (--retry checks it again)"], True)
    now = _now()
    content = json.dumps({"sheet_id": sheet_id, "tab": tab, "fetched_at": now, "rows": grid},
                         ensure_ascii=False).encode("utf-8")
    version = hashlib.sha256(content).hexdigest()[:12]  # what records carry as demand_hash
    path = _folder(s) / "to_purchase" / f"{now[:16].replace(':', '')}Z_{version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    try:
        demand = Demand.load(path, s.demand)
    except Exception as e:  # not shown to be the tab's fault: not remembered
        return _warn(state, "demand", [f"demand: couldn't read the new To Purchase snapshot ({type(e).__name__}); "
                                       f"the last good one stays and the next check tries again"], True)
    if not demand.header_found:
        refused[key] = "its header row (Brand, Processor) wasn't found"
        return _warn(state, "demand", [f"demand: the new To Purchase snapshot is NOT used ({refused[key]}); the last "
                                       f"good one stays"], True)
    if not demand.requirements:  # NJT needs nothing, or the tab was cleared by mistake? (an open question for NJT)
        refused[key] = "it has a header but no rows"
        return _warn(state, "demand", [f"demand: To Purchase has a header but no rows, so the last good snapshot stays "
                                       f"in use (to confirm with NJT); --retry after NJT confirms"], True)
    state["to_purchase"] = {"path": _rel(path), "rows_sha256": rows_sha, "in_use_since": now}
    return _warn(state, "demand", [f"demand: new To Purchase snapshot in use (version {version}). {demand.summary()}"], False)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Check NJT's source files on Google now (counts and file names only).")
    ap.add_argument("--retry", action="store_true", help="check again versions refused before")
    args = ap.parse_args()
    s = get_settings()
    capture.start(s)  # what this command does goes into the data capture too (capture.enabled)
    for note in refresh(s, force=True, retry=args.retry):
        print(note)
    print(describe(s))


if __name__ == "__main__":
    main()
