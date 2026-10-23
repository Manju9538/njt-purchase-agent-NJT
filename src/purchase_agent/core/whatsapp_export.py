"""Parser for exported WhatsApp chats (.txt). Spec §5.1.

Handles Android ("06/10/26, 10:05 am - Name: text") and iOS ("[06/10/26, 10:05:12 AM] Name: text")
lines, 12- and 24-hour clocks, invisible Unicode around timestamps, multi-line messages, system
lines, media placeholders (bare or in angle brackets, with or without a caption), "[Forwarded]"
prefixes, and deleted/edited markers. No line is silently lost: the encryption notice some exports
put above the first message is returned in `skipped`; any other line that can't be attached to a
message is returned in `unparsed`, both with file and line number.

    uv run python -m purchase_agent.core.whatsapp_export <file-or-folder>... [--staff NAME]...

prints counts only (never message text).
"""

from __future__ import annotations

import argparse
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

from purchase_agent.core.message import AttachmentKind, Message, MsgType

_INVISIBLE = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮⁦⁧⁨⁩﻿"))
_SP = "[   ]"
_DATE = r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})"
_TIME = rf"(\d{{1,2}}):(\d{{2}})(?::(\d{{2}}))?(?:{_SP}?([AaPp])\.?[Mm]\.?)?"
_ANDROID = re.compile(rf"{_DATE},{_SP}{_TIME}{_SP}-{_SP}(.*)")
_IOS = re.compile(rf"\[{_DATE},{_SP}{_TIME}\]{_SP}(.*)")
_SENDER = re.compile(r"(.+?): (.*)", re.S)
_LOOKS_STAMPED = re.compile(rf"\[?{_DATE},")  # a continuation line that may be a mis-parsed timestamp
_PHONE = re.compile(r"\+?[\d \-()]{8,}")

_EDITED = "<This message was edited>"
_DELETED = ("This message was deleted", "This message was deleted.", "You deleted this message", "You deleted this message.")
_OMITTED: dict[str, tuple[MsgType, AttachmentKind]] = {  # lowercase; written bare or as <...>
    "media omitted": ("other", "other"),
    "image omitted": ("image", "photo"),
    "album message": ("image", "photo"),
    "video omitted": ("video", "video"),
    "audio omitted": ("audio", "voice"),
    "voice message omitted": ("audio", "voice"),
    "sticker omitted": ("sticker", "other"),
    "gif omitted": ("video", "video"),
    "document omitted": ("document", "other"),  # no file name, so PDF or spreadsheet is unknown
    "unknown message": ("other", "other"),
}
_PLACEHOLDER = re.compile(rf"<?({'|'.join(map(re.escape, _OMITTED))})>?(?:\s+(?P<caption>.*))?", re.S | re.I)
_FORWARDED = re.compile(r"\[Forwarded(?: many times)?\]\s*")
_NOTICE = "Messages and calls are end-to-end encrypted"
_FILE_ANDROID = re.compile(r"(?P<file>\S.*?\.(?P<ext>[A-Za-z0-9]{2,5})) \(file attached\)(?:\n(?P<caption>.*))?", re.S)
_FILE_IOS = re.compile(r"<attached: (?P<file>.+?\.(?P<ext>[A-Za-z0-9]{2,5}))>(?:\n(?P<caption>.*))?", re.S)
_EXT_KIND: dict[str, tuple[MsgType, AttachmentKind]] = {
    **dict.fromkeys(("jpg", "jpeg", "png", "heic"), ("image", "photo")),
    "webp": ("sticker", "other"),
    "pdf": ("document", "pdf"),
    **dict.fromkeys(("xls", "xlsx", "csv"), ("document", "spreadsheet")),
    **dict.fromkeys(("opus", "ogg", "m4a", "mp3", "aac", "amr"), ("audio", "voice")),
    **dict.fromkeys(("mp4", "3gp", "mov", "mkv"), ("video", "video")),
}


@dataclass
class ParseResult:
    messages: list[Message] = field(default_factory=list)
    unparsed: list[tuple[str, int]] = field(default_factory=list)  # (file, line number)
    skipped: list[tuple[str, int]] = field(default_factory=list)  # recognised non-message lines


@dataclass
class _Raw:
    line_no: int
    stamp: tuple[int, int, int, int, int, int, str | None]  # a, b, year, hour, minute, second, am/pm
    rest: str
    ios: bool
    extra: list[str] = field(default_factory=list)


_GENERIC_STEMS = {"chat", "_chat"}  # an export unzipped into its own folder: the folder carries the chat's name


def _named_by_folder(path: Path) -> bool:
    return path.stem.lower() in _GENERIC_STEMS and bool(path.parent.name)


def chat_name_from_file(path: Path) -> str:
    stem = path.parent.name if _named_by_folder(path) else path.stem
    return re.sub(r"^WhatsApp Chat (with|-) ", "", stem).strip() or stem


def _match(line: str) -> _Raw | None:
    clean = line.translate(_INVISIBLE)
    for pattern, ios in ((_IOS, True), (_ANDROID, False)):
        if m := pattern.fullmatch(clean):
            a, b, y, hh, mm, ss, ampm, rest = m.groups()
            if ios:  # keep the body's own invisible marks: iOS flags system lines with one
                rest = line[line.index("]") + 1 :].lstrip("   ")
            stamp = (int(a), int(b), int(y), int(hh), int(mm), int(ss or 0), ampm.lower() if ampm else None)
            return _Raw(0, stamp, rest, ios)
    return None


def _day_first(raws: list[_Raw]) -> bool:
    """Day/month order for the file: a first field above 12 means day-first, a second above 12
    means month-first; otherwise day-first (Indian locale)."""
    if any(r.stamp[0] > 12 for r in raws):
        return True
    if any(r.stamp[1] > 12 for r in raws):
        return False
    return True


def _when(raw: _Raw, day_first: bool, tz: tzinfo) -> datetime:
    a, b, year, hour, minute, second, ampm = raw.stamp
    day, month = (a, b) if day_first else (b, a)
    if year < 100:
        year += 2000
    if ampm == "p" and hour != 12:
        hour += 12
    elif ampm == "a" and hour == 12:
        hour = 0
    return datetime(year, month, day, hour, minute, second, tzinfo=tz)


def _classify(text: str) -> tuple[MsgType, AttachmentKind | None, str | None, str]:
    """(msg_type, attachment_kind, media_ref, remaining text) for a message body."""
    stripped = text.translate(_INVISIBLE).strip()
    if m := _PLACEHOLDER.fullmatch(stripped):
        msg_type, kind = _OMITTED[m[1].lower()]
        return msg_type, kind, None, (m["caption"] or "").strip()
    for pattern in (_FILE_ANDROID, _FILE_IOS):
        if m := pattern.fullmatch(stripped):
            msg_type, kind = _EXT_KIND.get(m["ext"].lower(), ("document", "other"))
            return msg_type, kind, m["file"], (m["caption"] or "").strip()
    return "text", None, None, text


def parse_file(
    path: Path,
    staff_senders: set[str] | None = None,
    tz: tzinfo = timezone(timedelta(hours=5, minutes=30)),
) -> ParseResult:
    """Parse one export. staff_senders are the business's own people (exactly as named in the
    export); with no list, every non-system sender's role is "unknown"."""
    result = ParseResult()
    raws: list[_Raw] = []
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for no, line in enumerate(lines, start=1):
        if raw := _match(line):
            raw.line_no = no
            raws.append(raw)
        elif raws:
            raws[-1].extra.append(line)  # continuation line
            if _LOOKS_STAMPED.match(line.translate(_INVISIBLE)):
                result.unparsed.append((str(path), no))  # kept, but reported: likely a format variant
        elif line.translate(_INVISIBLE).strip().startswith(_NOTICE):
            result.skipped.append((str(path), no))  # the encryption notice, above the first message
        elif line.strip():
            result.unparsed.append((str(path), no))

    chat_name = chat_name_from_file(path)
    label = f"{path.parent.name}/{path.name}" if _named_by_folder(path) else path.name  # ids unchanged for named files
    chat_id = hashlib.sha1(label.encode()).hexdigest()[:12]
    day_first = _day_first(raws)
    per_minute: Counter[tuple] = Counter()
    for raw in raws:
        body = "\n".join([raw.rest, *raw.extra]).rstrip()
        sent_at = _when(raw, day_first, tz)
        m = _SENDER.fullmatch(body)
        sender = m[1].translate(_INVISIBLE).strip() if m else None
        text = m[2] if m else body
        forwarded = None
        if m and (f := _FORWARDED.match(text.translate(_INVISIBLE))):
            forwarded, text = True, text.translate(_INVISIBLE)[f.end():]
        msg_type, kind, media_ref, text = _classify(text) if m else ("system", None, None, text)
        edited = text.rstrip().endswith(_EDITED)
        if edited:
            text = text.rstrip()[: -len(_EDITED)].rstrip()
        deleted = text.translate(_INVISIBLE).strip() in _DELETED
        if deleted:
            msg_type, text = "other", ""
        # Android system lines have no "Name: "; iOS ones carry a sender but start with a
        # left-to-right mark (which iOS also puts on attachments, handled above).
        if m and raw.ios and msg_type == "text" and m[2].startswith("‎"):
            msg_type = "system"
        if msg_type == "system":
            sender, role, direction = None, "system", None
        elif staff_senders is None:
            role, direction = "unknown", "inbound"
        elif sender in staff_senders:
            role, direction = "staff", "outbound"
        else:
            role, direction = "trader", "inbound"

        minute = (sender, sent_at.replace(second=0))
        ordinal = per_minute[minute]
        per_minute[minute] += 1
        key = f"{chat_id}|{sent_at.isoformat()}|{sender}|{ordinal}|{text}"
        result.messages.append(Message(
            message_id=hashlib.sha1(key.encode()).hexdigest(),
            source="export", chat_id=chat_id, chat_name=chat_name,
            sender=sender,
            sender_phone=sender.replace(" ", "") if sender and _PHONE.fullmatch(sender) else None,
            sender_role=role, direction=direction, sent_at=sent_at, text=text.translate(_INVISIBLE).strip(),
            msg_type=msg_type, attachment_kind=kind, media_ref=media_ref, forwarded=forwarded,
            edited=edited, deleted=deleted, source_file=str(path), line_no=raw.line_no,
        ))
    return result


def chat_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        files += sorted(p.rglob("*.txt")) if p.is_dir() else [p]
    return files


def main() -> None:
    ap = argparse.ArgumentParser(description="Parse WhatsApp exports and print counts (no message text).")
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--staff", action="append", default=None, help="a staff sender name; repeatable")
    args = ap.parse_args()
    staff = set(args.staff) if args.staff else None
    for f in chat_files(args.paths):
        r = parse_file(f, staff)
        roles = Counter(m.sender_role for m in r.messages)
        types = Counter(m.msg_type for m in r.messages)
        print(f"{f.name}: {len(r.messages)} messages | roles {dict(roles)} | types {dict(types)}")
        for file, line_no in r.unparsed:
            print(f"  UNPARSED {file}:{line_no}")


if __name__ == "__main__":
    main()
