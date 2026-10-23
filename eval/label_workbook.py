"""The gold set as one Excel workbook for labellers (docs/GOLD_SET_GUIDE.md), and back to the CSVs the eval reads.

    uv run python -m eval.label_workbook make      # gold/to_label.csv → gold/labelling.xlsx
    uv run python -m eval.label_workbook export    # gold/labelling.xlsx → gold/gold_messages.csv, gold_items.csv
    uv run python -m eval.label_workbook export gold/labelling.xlsx gold/labelling_alakh.xlsx   # copies, merged

make never overwrites a workbook that holds labels. It copies in any labels the CSVs already hold.
The value lists come from the extraction schema, so labels and extraction can't drift apart. export
checks every label and writes the two CSVs only when nothing is wrong. It reports tab, row and
column, never message text (Hard rule 5). Messages without a category yet are left out, so a
part-labelled workbook exports what is done. A message labelled in two copies must get the same
category, intent, attachment kind and items in both (labeller and notes may differ): that is also
how the guide's quality check finds disagreements.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import sys
import typing
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import ValidationError

from eval.make_gold_template import ITEM_COLUMNS, MESSAGE_COLUMNS, WORKBOOK, workbook_has_labels
from eval.run_eval import gold_item
from purchase_agent.config import ROOT, get_settings
from purchase_agent.core.message import AttachmentKind
from purchase_agent.njt.extract import AskKind, ExtractedItem, Intent


def _literals(annotation) -> list[str]:
    """The values a Literal (or an optional one) allows, without "unknown": blank means not stated."""
    out: list[str] = []
    for a in typing.get_args(annotation):
        if typing.get_args(a):
            out += _literals(a)
        elif isinstance(a, str) and a != "unknown":
            out.append(a)
    return out


_F = ExtractedItem.model_fields
CHOICES = {
    "category": ["offer", "not_offer", "attachment", "unclear"],
    "intent": _literals(Intent),
    "attachment_kind": _literals(AttachmentKind),
    "references_previous": ["y"],
    "device_type": _literals(_F["device_type"].annotation),
    "brand": ["Dell", "HP", "Lenovo", "Apple", "Asus", "Acer", "other"],
    "cpu_tier": _literals(_F["cpu_tier"].annotation),
    "ram_type": _literals(_F["ram_type"].annotation),
    "storage_type": _literals(_F["storage_type"].annotation),
    "touch": ["y", "n"],
    "working": _literals(_F["working"].annotation),
    "condition": _literals(_F["condition_norm"].annotation),
    "price_kind": _literals(_F["price_kind"].annotation),
    "gst_terms": _literals(_F["gst_terms"].annotation),
    "ask_1": _literals(AskKind),  # what the message asks NJT (DEC-046): up to two kinds
    "ask_2": _literals(AskKind),
    "ask_3": _literals(AskKind),
    "unclear": ["y"],
}
LABELLERS = ["vishal", "alakh"]  # suggested; any name is accepted
K = get_settings().pricing.price_shorthand_k_threshold  # a price below it is read as thousands
WHOLE = {"cpu_gen": (1, 30), "ram_gb": (0, 256), "storage_gb": (0, 20000),  # 0: "no RAM" / "no SSD" written (DEC-051)
         "qty": (1, 1_000_000),
         "price_inr": (K, 100_000_000)}
DECIMAL = {"screen_in": (7, 40)}
TEXT = {"labeller", "notes", "model_norm", "gpu", "battery", "display", "paint", "location"}  # Excel mustn't convert

GIVEN = ["#", "split", "chat_name", "sent_at", "context_prev", "text"]
LABELS = ["category", "intent", "ask_1", "ask_2", "ask_3", "attachment_kind", "labeller", "notes"]
COMPARED = ["category", "intent", "ask_1", "ask_2", "ask_3", "attachment_kind"]  # what two copies must agree on
OPTIONAL = {"ask_3"}  # added 20 Oct (DEC-051): workbooks made before it still read
MESSAGES_TAB = [*GIVEN, *LABELS, "items", "message_id"]
ITEM_FIELDS = [c for c in ITEM_COLUMNS if c not in ("message_id", "item_index")]
ITEMS_TAB = ["#", "message", *ITEM_FIELDS]
MAX_ITEM_ROWS = 2000
MAX_CELL = 32000  # Excel holds 32,767 characters per cell

TIPS = {
    "#": "The message's number. In Items: the # of the message this item belongs to.",
    "context_prev": "The 8 earlier messages the agent sees with this one: for reference, and for copying fields "
                    "(references_previous, rule 9).",
    "category": "offer: at least one item for sale (priced, with a quantity, or a clear 'available').\n"
                "not_offer: greetings, logistics, payment, questions, negotiation without a new item.\n"
                "attachment: only a file. unclear: you can't tell (counted, not scored).",
    "intent": "new_offer · price_revision ('17 final') · acceptance ('ok done at 17') · decline ('nahi hoga') · "
              "details_answer ('A grade +gst', '45 pcs available') · question · other",
    "attachment_kind": "Filled from the export when the message is a file (documents show as 'other'). Change it "
                       "only if wrong.",
    "ask_1": "What the message asks NJT, if anything (whatever its category): requirements ('koi requirement?') · "
             "quantity_needed ('kitne chahiye?') · our_price ('rate batao') · best_price ('thoda badhao', no number) · "
             "payment_pickup_po (payment, advance, pickup, delivery, invoice, PO) · photos_inspection ('photos bhejun?') · "
             "other (any other question for NJT). Blank: it asks nothing.",
    "ask_2": "A second question in the same message ('kitne chahiye, payment kab?'); else blank.",
    "ask_3": "A third question in the same message; else blank.",
    "labeller": "Your name: vishal or alakh.",
    "notes": "Anything odd, and which message you copied fields from.",
    "items": "Item rows in the Items tab with this #, counted for you.",
    "message": "The message's text, shown so you can check the #.",
    "references_previous": "y for 'same in 16gb 18k': copy the fields from the message it refers to, and say so "
                           "in notes.",
    "device_type": "Only if written: 'laptop', 'desktop', 'AIO'.",
    "brand": "Dell / HP / Lenovo / Apple / Asus / Acer; any other brand is 'other'.",
    "model_norm": "The model as written, lowercase: 5490, 840 g6, t480. Series words (Latitude, EliteBook) only "
                  "if written.",
    "cpu_gen": "8 for '8th'.",
    "ram_gb": "'8/256' → 8. 'No RAM' written → 0.",
    "ram_type": "Only if written.",
    "storage_gb": "'8/256' → 256. 1 TB = 1000. 'No SSD/HDD' written → 0. Two drives: the SSD here, the other in notes; never their sum.",
    "storage_type": "Only if written.",
    "screen_in": "Only if written: 14, 15.6.",
    "touch": "y / n, only if written.",
    "gpu": "As written.",
    "working": "Only if written: 'dead', 'not working' → not_working.",
    "condition": "Only when written: 'A grade' → grade_a, 'B grade' → grade_b, 'as is' → as_is. 'Clean', "
                 "'used', letter grades C/D and 'Import' (DEC-036) go in notes, with condition blank.",
    "battery": "As written.",
    "display": "As written.",
    "paint": "As written.",
    "qty": "'50 pcs', 'qty 50' → 50. '50+' → 50 with a note. 'Lot' with no number → blank.",
    "price_inr": f"Rupees in full, as written: 17.5 / 17.5k / 17,500 → 17500; 3.6 lakh → 360000. A lot price is "
                 f"the batch total. Below {K:,} is refused: the agent would read it as thousands.",
    "price_kind": "per_unit only if it says per piece ('per pc', 'each', '/pc'); lot if one price is for the "
                  "whole batch; else blank.",
    "gst_terms": "+gst → plus_gst; incl / with gst → incl_gst; cash / without bill → cash; nothing said → blank.",
    "location": "As written.",
    "unclear": "y when unsure: fill what you're sure of and say why in notes.",
}

GUIDE = [
    "How to label (the full rules: docs/GOLD_SET_GUIDE.md). Each column you fill has a note on its header.",
    "",
    "1. Messages tab: one row per message. Read 'text', and 'context_prev' for what came before.",
    "   Fill category, intent and labeller; ask_1 (ask_2, ask_3) when it asks NJT something; notes for anything odd.",
    "2. Items tab: one row per distinct item of an offer (a different RAM or price is a new row), in the order",
    "   the message lists them. Type the message's # in column A; column B then shows its text.",
    "   Keep each message's items in that order: don't sort the Items tab.",
    "3. The one rule: label what the message says. Blank means not stated. Never fill a field from what you",
    "   know about the model.",
    "4. Unsure? Fill what you're sure of, set unclear = y, and say why in notes.",
    "5. Label the dev rows first (filter the split column). Label holdout rows the same way, and don't feed",
    "   anything you notice in them back into the prompt.",
    "6. To check your labels, or when done: save, close, and run",
    "   uv run python -m eval.label_workbook export",
    "   It lists anything wrong by tab, row and column, and writes the CSVs the eval reads once all is right.",
    "",
    "Examples (invented, not NJT data)",
    "• 'Dell 5490 i5 8th 8/256 14\" 60pcs @ 17.5k + gst A grade' → offer, new_offer; one item: Dell · 5490 · i5 · 8 ·",
    "  ram 8 · storage 256 · screen 14 · grade_a · qty 60 · price 17500 · price_kind blank ('@' isn't 'per pc') ·",
    "  plus_gst.",
    "• 'same in 16gb 18200' after a 7490 offer → offer, new_offer; one item, references_previous y, the 7490's",
    "  fields copied with ram 16 and price 18200, note 'copied from previous'.",
    "• Model, then '45 pcs available', then '16.9k +gst' (rule 9): the first is new_offer; each later",
    "  part is details_answer with one item, references_previous y, the fields so far copied in.",
    "• '17 final bhai' after NJT's price → not_offer, price_revision, no items; note 'revision to 17000 on the 5490'.",
    "• 'Payment kal tak kar denge, pickup Monday' → not_offer, other; ask blank (it tells, it doesn't ask).",
    "• 'Rate kya hai?' → not_offer, question, ask_1 our_price.  'Payment kab karoge?' → not_offer, question,",
    "  ask_1 payment_pickup_po.  '5490 i5 8th 20 pcs 17k, kitne chahiye?' → offer, new_offer, ask_1 quantity_needed.",
    "• A photo captioned 'T480 i5 available 30 pcs' → offer, new_offer, attachment_kind photo; one item.",
]

GREY = PatternFill("solid", fgColor="D9D9D9")
YELLOW = PatternFill("solid", fgColor="FFF2CC")
WRAP = Alignment(wrap_text=True, vertical="top")
WIDTHS = {"#": 5, "split": 8, "chat_name": 16, "sent_at": 16, "context_prev": 55, "text": 55, "notes": 30,
          "message_id": 12, "message": 40, "items": 7, "model_norm": 14, "gpu": 16, "battery": 12, "display": 12,
          "paint": 12, "location": 12, "labeller": 10}


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _header(ws, columns: list[str], labels: set[str]) -> None:
    for c, name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=c, value=name)
        cell.font = Font(bold=True)
        cell.fill = YELLOW if name in labels else GREY
        if name in TIPS:
            cell.comment = Comment(TIPS[name], "label_workbook", width=320, height=140)
        ws.column_dimensions[get_column_letter(c)].width = WIDTHS.get(name, 13)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}1"


def _as_text(ws, columns: list[str], last_row: int) -> None:
    """Text format on the free-text columns, so Excel keeps '80%', '3/4' or '+gst …' as typed."""
    for name in TEXT & set(columns):
        c = columns.index(name) + 1
        for r in range(2, last_row + 1):
            ws.cell(row=r, column=c).number_format = "@"


def _validate(ws, columns: list[str], column: str, last_row: int, **kw) -> None:
    letter = get_column_letter(columns.index(column) + 1)
    dv = DataValidation(allow_blank=True, **kw)
    dv.add(f"{letter}2:{letter}{last_row}")
    ws.add_data_validation(dv)


def _choice(ws, columns: list[str], column: str, last_row: int, values: list[str], strict: bool = True) -> None:
    _validate(ws, columns, column, last_row, type="list", formula1=f'"{",".join(values)}"',
              errorStyle="stop" if strict else "information", showErrorMessage=True,
              error=f"Choose one of: {', '.join(values)}" + ("" if strict else " (or type another name)"))


def _value(column: str, v: str):
    """A CSV value as a typed cell, so number checks apply to it."""
    if not v:
        return None
    if column in WHOLE or column in DECIMAL:
        n = float(v.replace(",", ""))
        return int(n) if n.is_integer() else n
    return v


def make(folder: Path) -> None:
    path = folder / WORKBOOK
    if workbook_has_labels(path):
        raise SystemExit(f"{path} holds labels: it is never overwritten (move it away to start again)")
    messages = _read(folder / "to_label.csv")
    if not messages:
        raise SystemExit(f"{folder / 'to_label.csv'} not found or empty: run eval.make_gold_template first")
    labels = {r["message_id"]: r for r in _read(folder / "gold_messages.csv") if r["category"].strip()}
    for r in labels.values():  # "asks" in the CSV, three drop-downs in the workbook
        asks = [a for a in (r.get("asks") or "").split(",") if a]
        r["ask_1"], r["ask_2"], r["ask_3"] = (asks + ["", "", ""])[:3]
    items: dict[str, list[dict]] = defaultdict(list)
    for r in sorted(_read(folder / "gold_items.csv"), key=lambda r: float(r["item_index"] or 0)):
        items[r["message_id"]].append(r)

    wb = Workbook()
    guide = wb.active
    guide.title = "How to label"
    guide.column_dimensions["A"].width = 120
    bold = {1, GUIDE.index("Examples (invented, not NJT data)") + 1}
    for i, line in enumerate(GUIDE, start=1):
        guide.cell(row=i, column=1, value=line).font = Font(bold=i in bold)

    ms = wb.create_sheet("Messages")
    _header(ms, MESSAGES_TAB, set(LABELS))
    text_col = get_column_letter(MESSAGES_TAB.index("text") + 1)
    last = len(messages) + 1
    _as_text(ms, MESSAGES_TAB, last)
    item_rows = []
    for n, r in enumerate(messages, start=1):
        label = labels.get(r["message_id"], {})
        row = dict(r, **{"#": n, "sent_at": r["sent_at"][:16].replace("T", " "),
                         "context_prev": r["context_prev"][-MAX_CELL:], "text": r["text"][:MAX_CELL],
                         "attachment_kind": label.get("attachment_kind") or r["attachment_kind"],
                         "items": f"=COUNTIF(Items!$A:$A,A{n + 1})"})
        row.update({k: label.get(k, "") for k in LABELS if k != "attachment_kind"})
        for c, name in enumerate(MESSAGES_TAB, start=1):
            value = row.get(name) or None
            if isinstance(value, str):  # control characters Excel can't hold (seen in real exports): dropped
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = ms.cell(row=n + 1, column=c, value=value)
            cell.alignment = WRAP
        ms.row_dimensions[n + 1].height = 110
        item_rows += [(n, it) for it in items.get(r["message_id"], [])]
    ms.freeze_panes = "B2"
    for column in COMPARED:
        _choice(ms, MESSAGES_TAB, column, last, CHOICES[column])
    _choice(ms, MESSAGES_TAB, "labeller", last, LABELLERS, strict=False)

    its = wb.create_sheet("Items")
    _header(its, ITEMS_TAB, set(ITEM_FIELDS) | {"#"})
    last = MAX_ITEM_ROWS + 1
    _as_text(its, ITEMS_TAB, last)
    for r in range(2, last + 1):
        its.cell(row=r, column=2, value=f'=IF(A{r}="","",IFERROR(LEFT(INDEX(Messages!${text_col}:${text_col},'
                                        f'MATCH(A{r},Messages!$A:$A,0)),100),"no such #"))')
    for r, (n, it) in enumerate(item_rows, start=2):
        its.cell(row=r, column=1, value=n)
        for c, name in enumerate(ITEM_FIELDS, start=3):
            its.cell(row=r, column=c, value=_value(name, it.get(name, "").strip()))
    its.freeze_panes = "C2"
    _validate(its, ITEMS_TAB, "#", last, type="whole", operator="between", formula1="1",
              formula2=str(len(messages)), showErrorMessage=True, error=f"A message # from 1 to {len(messages)}")
    for column, values in CHOICES.items():
        if column in ITEM_FIELDS:
            _choice(its, ITEMS_TAB, column, last, values)
    for column, (lo, hi) in WHOLE.items():
        _validate(its, ITEMS_TAB, column, last, type="whole", operator="between", formula1=str(lo),
                  formula2=str(hi), showErrorMessage=True, error=f"A whole number from {lo} to {hi}"
                  + (" (rupees in full: 17.5k → 17500)" if column == "price_inr" else ""))
    for column, (lo, hi) in DECIMAL.items():
        _validate(its, ITEMS_TAB, column, last, type="decimal", operator="between", formula1=str(lo),
                  formula2=str(hi), showErrorMessage=True, error=f"A number from {lo} to {hi}")
    wb.active = 1
    try:
        wb.save(path)
    except PermissionError:
        raise SystemExit(f"{path} is open in Excel: close it and run make again") from None
    print(f"{path}: {len(messages)} messages ({len(labels)} already labelled), {len(item_rows)} items")


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else str(v)
    return str(v).strip()


def _converted(v) -> str | None:
    """Why a free-text cell looks changed by Excel, or None."""
    if isinstance(v, bool):
        return "TRUE/FALSE"
    if isinstance(v, (datetime.date, datetime.time, datetime.timedelta)):
        return "a date or time"
    if isinstance(v, float) and not v.is_integer():
        return "a fraction ('80%' becomes 0.8)"
    if isinstance(v, str) and v.startswith("="):
        return "a formula"
    return None


def _free_text(where: str, column: str, v, errors: list[str]) -> str:
    if reason := _converted(v):
        errors.append(f"{where}, {column}: Excel turned this into {reason}: format the cell as Text and type it again")
    return _text(v)


def _rows(ws, columns: list[str], book: str):
    header = [_text(c.value) for c in ws[1]]
    missing = [c for c in columns if c not in header and c not in OPTIONAL]
    if missing:
        raise SystemExit(f"{book} tab {ws.title}: columns missing or renamed: {missing}")
    at = {c: header.index(c) for c in columns if c in header}  # an optional column absent reads as blank
    for r, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        yield r, {c: values[at[c]] if c in at and at[c] < len(values) else None for c in columns}


def _item(where: str, raw: dict, errors: list[str]) -> dict:
    """An Items row checked and written as gold_items.csv holds it."""
    out = {}
    for c in ITEM_FIELDS:
        if c in TEXT:
            v = _free_text(where, c, raw[c], errors)
            out[c] = v.lower() if c == "model_norm" else v
            continue
        v = _text(raw[c])
        if v and c in CHOICES:
            canon = {x.lower(): x for x in CHOICES[c]}
            if v.lower() not in canon:
                errors.append(f"{where}, {c}: '{v}' is not one of {', '.join(CHOICES[c])}")
            v = canon.get(v.lower(), v)
        elif v and (c in WHOLE or c in DECIMAL):
            lo, hi = WHOLE.get(c) or DECIMAL[c]
            try:
                n = float(v.replace(",", ""))
            except ValueError:
                errors.append(f"{where}, {c}: '{v}' is not a number")
            else:
                if c in WHOLE and not n.is_integer():
                    errors.append(f"{where}, {c}: {v} is not a whole number"
                                  + (" (rupees in full: 17.5k → 17500)" if c == "price_inr" else ""))
                elif not lo <= n <= hi:
                    errors.append(f"{where}, {c}: {v} is outside {lo}–{hi}"
                                  + (" (rupees in full: 17.5k → 17500)" if c == "price_inr" and n < lo else ""))
                v = _text(n)
        out[c] = v
    if not any(out.values()):
        errors.append(f"{where}: only a #, no fields")
    return out


def _differences(a: tuple[dict, list[dict]], b: tuple[dict, list[dict]]) -> list[str]:
    """The columns two copies disagree on; labeller and notes may differ."""
    (la, ia), (lb, ib) = a, b
    out = [c for c in COMPARED if la[c] != lb[c]]
    if len(ia) != len(ib):
        return out + [f"number of items ({len(ia)} vs {len(ib)})"]
    return out + [f"item {i} {c}" for i, (x, y) in enumerate(zip(ia, ib), start=1)
                  for c in ITEM_FIELDS if c != "notes" and x[c] != y[c]]


def export(folder: Path, books: list[Path]) -> None:
    to_label = _read(folder / "to_label.csv")
    if not to_label:
        raise SystemExit(f"{folder / 'to_label.csv'} not found or empty")
    split = {r["message_id"]: r["split"] for r in to_label}
    errors: list[str] = []
    done: dict[str, tuple[dict, list[dict], str]] = {}  # message_id → (labels, items, where)
    for book in books:
        if not book.exists():
            raise SystemExit(f"{book} not found: run `eval.label_workbook make` first")
        wb = load_workbook(book)
        number_to_id, labelled = {}, {}
        for r, row in _rows(wb["Messages"], MESSAGES_TAB, book.name):
            mid, number = _text(row["message_id"]), _text(row["#"])
            if not mid:
                continue
            where = f"{book.name} Messages row {r} (# {number})"
            if mid not in split:
                errors.append(f"{where}: message_id isn't in to_label.csv (edited?)")
                continue
            if number in number_to_id or mid in number_to_id.values():
                errors.append(f"{where}: this # or message appears twice in the tab")
                continue
            number_to_id[number] = mid
            label = {c: _text(row[c]) for c in COMPARED}
            label |= {c: _free_text(where, c, row[c], errors) for c in ("labeller", "notes")}
            if not label["category"]:
                if label["intent"] or label["labeller"] or label["notes"]:
                    errors.append(f"{where}: category missing")
                continue
            for c in COMPARED:
                if label[c] and label[c] not in CHOICES[c]:
                    errors.append(f"{where}, {c}: '{label[c]}' is not one of {', '.join(CHOICES[c])}")
            if label["category"] in ("offer", "not_offer") and not label["intent"]:
                errors.append(f"{where}: intent missing")
            if label["category"] == "attachment" and not label["attachment_kind"]:
                errors.append(f"{where}: attachment_kind missing")
            if not label["labeller"]:
                errors.append(f"{where}: labeller missing")
            labelled[mid] = (label, [], where)
        for r, row in _rows(wb["Items"], ITEMS_TAB, book.name):
            number = _text(row["#"])
            where = f"{book.name} Items row {r}"
            if not number:
                if any(_text(row[c]) for c in ITEM_FIELDS):
                    errors.append(f"{where}: # missing")
                continue
            mid = number_to_id.get(number)
            if mid is None:
                errors.append(f"{where}: no message # {number}")
                continue
            before = len(errors)
            item = _item(where, row, errors)
            if mid not in labelled:
                errors.append(f"{where}: message # {number} has items but no category")
                continue
            if len(errors) == before:  # the schema's own check, for anything the lists above miss
                try:
                    gold_item(dict(item, item_index="0"))
                except (ValidationError, ValueError) as e:
                    errors.append(f"{where}: {' '.join(str(e).split())[:160]}")
            labelled[mid][1].append(item)
        for mid, (label, items, where) in labelled.items():
            if label["category"] == "offer" and not items:
                errors.append(f"{where}: an offer needs at least one row in Items")
            if label["category"] != "offer" and items:
                errors.append(f"{where}: Items rows on a message not labelled offer")
            if mid in done and (differ := _differences(done[mid][:2], (label, items))):
                errors.append(f"{where}: labelled differently in {done[mid][2]}: {', '.join(differ)}")
            done.setdefault(mid, (label, items, where))

    if errors:
        print(f"{len(errors)} problem(s); nothing written:")
        for e in errors[:100]:
            print(f"  {e}")
        if len(errors) > 100:
            print(f"  … and {len(errors) - 100} more")
        raise SystemExit(1)
    msg_rows, item_rows = [], []
    for r in to_label:
        if (mid := r["message_id"]) in done:
            label, items, _ = done[mid]
            asks = ",".join(dict.fromkeys(a for a in (label.pop("ask_1"), label.pop("ask_2"), label.pop("ask_3")) if a))
            msg_rows.append(dict(label, message_id=mid, n_items=len(items), asks=asks))
            item_rows += [dict(item, message_id=mid, item_index=i) for i, item in enumerate(items)]
    for name, columns, rows in (("gold_messages.csv", MESSAGE_COLUMNS, msg_rows),
                                ("gold_items.csv", ITEM_COLUMNS, item_rows)):
        with (folder / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=columns)
            w.writeheader()
            w.writerows(rows)
    by_split = defaultdict(int)
    for r in msg_rows:
        by_split[split[r["message_id"]]] += 1
    print(f"labelled: {len(msg_rows)} of {len(to_label)} messages ({dict(by_split)}), {len(item_rows)} items; "
          f"written to {folder / 'gold_messages.csv'} and gold_items.csv")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    s = get_settings()
    ap = argparse.ArgumentParser(description="The labelling workbook: make it, or export its labels to the CSVs.")
    ap.add_argument("action", choices=["make", "export"])
    ap.add_argument("workbooks", nargs="*", type=Path, help="export: workbooks to merge (default: the folder's own)")
    ap.add_argument("--dir", type=Path, default=ROOT / s.eval["gold_dir"], help="folder with to_label.csv")
    args = ap.parse_args()
    if args.action == "make":
        make(args.dir)
    else:
        export(args.dir, args.workbooks or [args.dir / WORKBOOK])


if __name__ == "__main__":
    main()
