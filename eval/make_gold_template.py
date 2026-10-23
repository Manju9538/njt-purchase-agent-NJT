"""Pick trader messages for humans to label (docs/GOLD_SET_GUIDE.md) and write gold/to_label.csv.

    uv run python -m eval.make_gold_template --chat data/raw/whatsapp --n 60
    uv run python -m eval.make_gold_template --chat eval/synthetic/chats --staff "Ravi (NJT Purchase)" \
        --all --out eval/synthetic/labels
    uv run python -m eval.make_gold_template --chat data/raw/chats_media --n 150 --split holdout \
        --max-per-chat 20 --out gold/holdout          # a holdout of its own (19 Oct): Claude never opens it
    uv run python -m eval.make_gold_template --chat data/raw/whatsapp --chat data/raw/chats_media --n 300 \
        --split holdout --max-per-chat 20 --max-per-sender 10 --long-lists 20 --exclude gold/holdout/to_label.csv \
        --exclude gold/dev/to_label.csv --exclude gold/to_label.csv --out gold/holdout_v2      # holdout v2 (23 Oct)

Only a few percent of trader messages are text offers, so a random sample would hold almost none.
Messages are drawn per kind (eval.gold_quotas), found by rough text patterns: the patterns only
choose what people label, and their labels are the answer key. Each kind is split between dev and
holdout (eval.holdout_fraction, eval.random_seed), unless --split puts every pick in one. --exclude skips messages
already drawn (another sample's to_label.csv) and reposts of them; --max-per-chat and --max-per-sender keep a big
group or a busy trader from filling the sample; --long-lists keeps places for long stock lists, which a random draw
almost never holds. A text repeated word for word (8+ words: a reposted ad) is drawn once. Skipped: chats in senders.set_aside_chats, NJT
staff, system lines, deleted messages and bare attachments (stored and linked, never read). --all
takes every trader message, all in dev: for invented sets, which have no holdout. Each message comes
with the earlier messages the LLM sees with it (extraction.previous_messages_context), so labellers
can copy fields from a message it refers to (guide rules 1 and 9).

Prints counts only (Hard rule 5). Never overwrites labels: the two label files are created empty
once, and to_label.csv is rewritten only while neither they nor the labelling workbook
(eval/label_workbook.py) holds a label.
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import sys
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook

from purchase_agent.config import ROOT, get_settings
from purchase_agent.core.message import Message
from purchase_agent.core.whatsapp_export import chat_files, parse_file
from purchase_agent.pipeline import context
from purchase_agent.profile import _CONFIG, _PRICE, _offer_like

TO_LABEL = ["message_id", "split", "chat_name", "sent_at", "attachment_kind", "context_prev", "text"]
MESSAGE_COLUMNS = ["message_id", "category", "intent", "attachment_kind", "n_items", "labeller", "notes",
                   "asks"]  # asks (19 Oct, DEC-046): what the message asks NJT, kinds joined by ","
ITEM_COLUMNS = [
    "message_id", "item_index", "references_previous", "device_type", "brand", "model_norm", "cpu_tier", "cpu_gen",
    "ram_gb", "ram_type", "storage_gb", "storage_type", "screen_in", "touch", "gpu", "working", "condition",
    "battery", "display", "paint", "qty", "price_inr", "price_kind", "gst_terms", "location", "unclear", "notes",
]
WORKBOOK = "labelling.xlsx"  # eval/label_workbook.py: where labellers work; the two label CSVs are exported from it
LONG_LIST_LINES = 15  # config-like lines that make a message a long list (--long-lists): 1.4% of offers (23 Oct)
_FOLLOW_UP = re.compile(r"\b(final|last|same|ok+|okay|done|chalega|nahi|nhi|not possible|best|kam)\b", re.I)


def kind(m: Message) -> str | None:
    """The stratum a trader message is drawn from; None for a bare attachment."""
    text = m.text.strip()
    if m.attachment_kind:
        return "caption" if text else None
    if _offer_like(text):
        return "text_offer"
    if _CONFIG.search(text):
        return "specs_no_price"
    if len(text) <= 60 and (_FOLLOW_UP.search(text) or _PRICE.search(text)):
        return "follow_up"
    return "chat"


def _shown(m: Message) -> str:
    body = f"[{m.attachment_kind}] {m.text}".strip() if m.attachment_kind else m.text
    return f"{m.sender}: {body}"


def _quotas(quotas: dict[str, int], n: int) -> dict[str, int]:
    """Quotas scaled to n, adding up to exactly n (the largest remainders get the spare places)."""
    total = sum(quotas.values())
    exact = {k: q * n / total for k, q in quotas.items()}
    scaled = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: exact[k] - scaled[k], reverse=True)[: n - sum(scaled.values())]:
        scaled[k] += 1
    return scaled


def same_text_key(text: str) -> str | None:
    """A message's text with case, spacing and punctuation ignored, for 8+ words: a repeated ad has the same
    key. Shorter texts ("ok", "17 final") repeat as different answers, so they have none."""
    words = re.sub(r"[^\w/.+]", " ", text.lower()).split()
    return " ".join(words) if len(words) >= 8 else None


def long_list(m: Message) -> bool:
    return sum(bool(_CONFIG.search(line)) for line in m.text.splitlines()) >= LONG_LIST_LINES


def pick(candidates: dict[str, list[Message]], quotas: dict[str, int], holdout_fraction: float,
         seed: int, only: str | None = None, max_per_chat: int | None = None, max_per_sender: int | None = None,
         seen: set[str] | None = None) -> tuple[dict[str, str], dict[str, tuple[int, int]], int]:
    """{message_id: split}, per kind (taken, available), and the repeats skipped. A shortfall passes to the next
    kind; a message drawn under an earlier kind isn't drawn again. only: every pick in that split. max_per_chat,
    max_per_sender: at most that many picks from one chat or one sender, over all kinds. seen: same_text_key of
    texts already labelled; a text whose key is seen, there or earlier in this draw, is skipped."""
    rng = random.Random(seed)
    splits, counts, carry, per_chat, per_sender, seen, repeats = {}, {}, 0, Counter(), Counter(), set(seen or ()), 0
    for k, quota in quotas.items():
        pool = sorted(candidates.get(k, []), key=lambda m: m.message_id)
        rng.shuffle(pool)
        taken = []
        for m in pool:
            if len(taken) == quota + carry:
                break
            if m.message_id in splits or (max_per_chat and per_chat[m.chat_id] >= max_per_chat) \
                    or (max_per_sender and per_sender[m.sender] >= max_per_sender):
                continue
            if (key := same_text_key(m.text)) in seen:
                repeats += 1
                continue
            if key:
                seen.add(key)
            taken.append(m)
            per_chat[m.chat_id] += 1
            per_sender[m.sender] += 1
        carry = quota + carry - len(taken)
        n_dev = round(len(taken) * (1 - holdout_fraction))
        for i, m in enumerate(taken):
            splits[m.message_id] = only or ("dev" if i < n_dev else "holdout")
        counts[k] = (len(taken), len(pool))
    return splits, counts, repeats


def _has_labels(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open(newline="", encoding="utf-8") as f:
        return any(any(v.strip() for v in row.values() if v) for row in csv.DictReader(f))


def workbook_has_labels(path: Path) -> bool:
    """Whether the labelling workbook holds anything a labeller typed: a Messages label or an Items row."""
    if not path.exists():
        return False
    wb = load_workbook(path, read_only=True)
    try:
        for tab, typed in (("Messages", {"category", "intent", "labeller", "notes"}), ("Items", None)):
            if tab not in wb.sheetnames:
                return True  # not a workbook make wrote: treat it as labels
            rows = wb[tab].iter_rows(values_only=True)
            header = ["" if v is None else str(v) for v in next(rows, ())]
            cols = [i for i, h in enumerate(header) if (h in typed if typed else h and h != "message")]
            if any(i < len(row) and row[i] not in (None, "") for row in rows for i in cols):
                return True
        return False
    finally:
        wb.close()


def _write(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    s = get_settings()
    ev = s.eval
    ap = argparse.ArgumentParser(description="Write the gold-set template (counts printed, never text).")
    ap.add_argument("--chat", action="append", type=Path, help="export file or folder; repeatable (default data/raw/whatsapp)")
    ap.add_argument("--staff", action="append", default=[], help="NJT staff sender name as in the export; repeatable")
    ap.add_argument("--n", type=int, default=sum(ev["gold_quotas"].values()), help="messages to pick (quotas scale)")
    ap.add_argument("--all", action="store_true", help="every trader message, all dev (invented sets)")
    ap.add_argument("--out", type=Path, default=ROOT / ev["gold_dir"], help="folder for the three files")
    ap.add_argument("--split", choices=["dev", "holdout"], help="every pick in this split (default: eval.holdout_fraction)")
    ap.add_argument("--exclude", action="append", type=Path, default=[],
                    help="another sample's to_label.csv: its messages aren't drawn again; repeatable")
    ap.add_argument("--max-per-chat", type=int, help="at most this many messages from one chat")
    ap.add_argument("--max-per-sender", type=int, help="at most this many messages from one sender")
    ap.add_argument("--long-lists", type=int, default=0,
                    help=f"picks kept for messages with {LONG_LIST_LINES}+ config-like lines, drawn first; the rest by quota")
    args = ap.parse_args()
    drawn, seen = set(), set()
    for path in args.exclude:
        with path.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                drawn.add(r["message_id"])
                seen.add(same_text_key(r["text"]))  # a repost of a labelled message isn't drawn either

    staff = set(s.senders.get("njt_senders") or []) | set(args.staff)
    set_aside = [c.lower() for c in s.senders.get("set_aside_chats") or []]
    window = s.extraction.previous_messages_context
    candidates: dict[str, list[Message]] = {}
    rows: list[tuple[Message, list[Message]]] = []
    for i, f in enumerate(chat_files(args.chat or [ROOT / "data" / "raw" / "whatsapp"])):
        messages = parse_file(f, staff or None).messages  # as pipeline.py
        name = messages[0].chat_name.lower() if messages else ""
        if any(c in name for c in set_aside):
            print(f"chat{i}: set aside (senders.set_aside_chats)")
            continue
        trader = [m for m in messages if m.sender_role in ("trader", "unknown") and m.msg_type != "system"
                  and not m.deleted]
        for m in trader:
            k = "all" if args.all else kind(m)
            if k and m.message_id not in drawn:
                candidates.setdefault(k, []).append(m)
                rows.append((m, context(messages, m, window)))
        print(f"chat{i}: {len(trader)} trader messages")

    repeats = 0
    if args.all:
        splits = {m.message_id: "dev" for m in candidates.get("all", [])}
        counts = {"all": (len(splits), len(splits))}
    else:
        quotas = _quotas(ev["gold_quotas"], args.n - args.long_lists)
        if args.long_lists:
            candidates["long_list"] = [m for ms in candidates.values() for m in ms if long_list(m)]
            quotas = {"long_list": args.long_lists, **quotas}
        splits, counts, repeats = pick(candidates, quotas, ev["holdout_fraction"], ev["random_seed"], args.split,
                                       args.max_per_chat, args.max_per_sender, seen - {None})

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if workbook_has_labels(out / WORKBOOK):
        raise SystemExit(f"{out / WORKBOOK} holds labels: to_label.csv is left as it is "
                         "(move the workbook away first to draw a new sample)")
    if labelled := [name for name in ("gold_messages.csv", "gold_items.csv") if _has_labels(out / name)]:
        raise SystemExit(f"{', '.join(labelled)} in {out} already hold labels: to_label.csv is left as it is "
                         "(move the labels away first to draw a new sample)")
    picked = sorted((r for r in rows if r[0].message_id in splits), key=lambda r: (r[0].chat_id, r[0].line_no))
    _write(out / "to_label.csv", TO_LABEL, [
        dict(message_id=m.message_id, split=splits[m.message_id], chat_name=m.chat_name,
             sent_at=m.sent_at.isoformat(), attachment_kind=m.attachment_kind or "",
             context_prev="\n".join(map(_shown, ctx)), text=m.text)
        for m, ctx in picked
    ])
    for name, columns in (("gold_messages.csv", MESSAGE_COLUMNS), ("gold_items.csv", ITEM_COLUMNS)):
        if not (out / name).exists():
            _write(out / name, columns, [])

    print("\nkind: picked of available")
    for k, (taken, available) in counts.items():
        print(f"  {k}: {taken} of {available}")
    print(f"splits: {dict(Counter(splits.values()))}; {len(picked)} messages in {out / 'to_label.csv'}")
    ms = [m for m, _ in picked]  # the spread, in counts only
    chats, senders = Counter(m.chat_id for m in ms), Counter(m.sender for m in ms)
    lines = Counter(next(b for top, b in ((1, "0-1"), (5, "2-5"), (14, "6-14"), (10**9, "15+"))
                         if sum(bool(_CONFIG.search(x)) for x in m.text.splitlines()) <= top) for m in ms)
    print(f"spread: {len(chats)} chats (most from one: {max(chats.values(), default=0)}); {len(senders)} senders "
          f"(most from one: {max(senders.values(), default=0)}); config-like lines {dict(sorted(lines.items()))}; "
          f"attachments {dict(Counter(m.attachment_kind for m in ms if m.attachment_kind))}; "
          f"months {len({m.sent_at.strftime('%Y-%m') for m in ms})}; repeats skipped {repeats}")
    if (out / WORKBOOK).exists():
        print(f"{out / WORKBOOK} now lists the old sample: run `eval.label_workbook make` again")
    if not args.all and len(picked) < ev["min_gold_messages"]:
        print(f"WARNING: fewer than eval.min_gold_messages ({ev['min_gold_messages']}) messages (spec §15)")


if __name__ == "__main__":
    main()
