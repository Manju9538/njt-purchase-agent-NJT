"""Coverage (Hard rule 7): every inbound trader message, text or attachment, gets at least one record
with an outcome and a tab, whatever fails, from exports and from the live webhook path. No LLM, no pricing
sheet and no network: all stubs here."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from purchase_agent import jobs, pipeline
from purchase_agent.config import get_settings
from purchase_agent.core.channel import fake_infobip
from purchase_agent.core.channel.infobip import Infobip
from purchase_agent.core.store import Store
from purchase_agent.core.whatsapp_export import chat_files, parse_file
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.extract import DocumentExtraction, DocumentItem, ExtractedItem, MessageExtraction

SYNTHETIC = Path(__file__).parents[1] / "eval" / "synthetic"  # invented chats and demand rows, committed
CHATS = SYNTHETIC / "chats"
ITEM = dict(  # an invented offer line
    item_index=1, raw_span="5490 i5 8th 8/256 17.5", references_previous=False, device_type="laptop",
    brand="Dell", model_raw="5490", cpu_vendor="intel", cpu_tier="i5", cpu_gen=8, ram_gb=8, ram_type=None,
    storage_gb=256, storage_type=None, storage2_gb=None, storage2_type=None, screen_in=14, touch=False, gpu=None, working="working",
    condition_raw=None, condition_norm="grade_a", battery_raw=None, display_raw=None, paint_raw=None, qty=10,
    price_text="17.5", price_kind="per_unit", gst_terms="cash", location=None, llm_confidence="high",
)


class BrokenSheet:
    sheet_hash = "stub"

    def price(self, query):
        raise RuntimeError("pricing failed")


class BrokenDemand(Demand):
    def match(self, *args):
        raise RuntimeError("demand matching failed")


def _messages():
    messages = [m for f in chat_files([CHATS]) for m in parse_file(f).messages]  # no staff list: all inbound
    m = messages[0]
    return messages + [
        m.model_copy(update={"message_id": "deleted", "deleted": True}),
        m.model_copy(update={"message_id": "photo", "text": "", "msg_type": "image", "attachment_kind": "photo"}),
        m.model_copy(update={"message_id": "pdf", "text": "stock list", "msg_type": "document",
                             "attachment_kind": "pdf"}),
    ]


@pytest.mark.parametrize("failure", ["extraction fails", "no items extracted", "demand matching fails",
                                     "pricing fails"])
def test_every_inbound_message_gets_a_record(monkeypatch, failure):
    def fake_extract(llm, message, context, per_call):
        if failure == "extraction fails":
            raise RuntimeError("API down")
        items = [] if failure == "no items extracted" else [ExtractedItem(**ITEM)]
        return SimpleNamespace(parsed=MessageExtraction(intent="new_offer", items=items, asks=[]), from_cache=True,
                               model="stub", prompt_version="stub", usage=None)

    monkeypatch.setattr(pipeline, "extract", fake_extract)
    settings = get_settings()
    demand = (BrokenDemand if failure == "demand matching fails" else Demand).load(
        SYNTHETIC / "to_purchase.csv", settings.demand)
    pipe = pipeline.Pipeline(settings, BrokenSheet(), llm=None, demand=demand)
    inbound = [m for m in _messages() if m.sender_role in pipeline.INBOUND_ROLES]
    assert len(inbound) > 20
    for m in inbound:
        records = pipe.process(m, [])
        assert records, m.line_no
        assert all(r.message_id == m.message_id and r.outcome and r.tab for r in records), records


def test_live_webhooks_get_records(monkeypatch, tmp_path):
    """The live path: every trader message in Infobip webhook bodies gets a record, once: text, a photo, a PDF
    whose download fails, a good item beside an unreadable one, a body that isn't JSON, and a message kept by
    a run that died before recording it. Echoes (on either URL), delivery reports and messages to another
    number on the account get none."""
    monkeypatch.setattr(pipeline, "extract", lambda llm, message, context, per_call: SimpleNamespace(
        parsed=MessageExtraction(intent="new_offer", items=[ExtractedItem(**ITEM)], asks=[]), from_cache=True,
        model="stub", prompt_version="stub", usage=None))
    monkeypatch.setattr(jobs, "ROOT", tmp_path)  # stored files go to the test's folder
    settings = get_settings()
    sender = settings.channel["infobip"]["sender"]
    channel = Infobip(settings.channel["fake_base_url"], "key", sender)

    def fetch(url):  # no network: images download, PDFs fail
        if "/pdf-" in url:
            raise OSError("download failed")
        return b"invented", "image/png"

    monkeypatch.setattr(channel, "fetch_media", fetch)
    store = Store(tmp_path / "live.db")
    text = fake_infobip.inbound_body("Dell 5490 i5 8th 8/256 10 pcs 17.5k cash")
    photo = fake_infobip.inbound_body("", kind="IMAGE")
    pdf = fake_infobip.inbound_body("stock list", kind="DOCUMENT")
    good_and_bad = fake_infobip.inbound_body("HP 840 G5 i5 8th 8/256 16.8k")
    good_and_bad["results"].append({"to": sender})  # no messageId, no sender
    other_number = fake_infobip.inbound_body("for another number")
    other_number["results"][0]["to"] = "919700000000"
    own = fake_infobip.inbound_body("sent from the business app")
    own["results"][0]["from"] = sender  # an echo arriving on the inbound URL
    crashed = channel.parse("inbound", fake_infobip.inbound_body("Lenovo T480 i5 8th 8/256 18k"))[0]
    store.add_message(crashed)  # kept by a run that died before recording it
    for kind, body in [("inbound", text), ("inbound", text), ("inbound", photo), ("inbound", pdf),
                       ("inbound", good_and_bad), ("inbound", other_number), ("inbound", own),
                       ("echo", fake_infobip.echo_body("rate kal confirm")),
                       ("delivery", fake_infobip.delivery_body("wamid.sent-1"))]:
        store.add_event("infobip", kind, json.dumps(body))
    store.add_event("infobip", "inbound", "not json")
    records = jobs.Jobs(settings, store, channel, pipeline.Pipeline(settings, BrokenSheet(), llm=None)).run()

    by_message = {}
    for r in records:
        by_message.setdefault(r.message_id, []).append(r)
    ids = {b["results"][0]["messageId"] for b in (text, photo, pdf, good_and_bad)} | {crashed.message_id}
    unreadable = {m for m in by_message if m.startswith("event-")}
    assert set(by_message) == ids | unreadable and len(unreadable) == 2, sorted(by_message)
    assert all(r.outcome and r.tab for r in records), records
    stored = [r for r in by_message[photo["results"][0]["messageId"]] if r.status == "attachment_linked"]
    assert stored and stored[0].media_ref and not stored[0].media_ref.startswith("http"), stored
    failed = by_message[pdf["results"][0]["messageId"]]
    assert all(r.media_ref is None and "media_download_failed" in r.flags for r in failed), failed
    assert not store.uncovered_inbound()
    store.close()


def test_stock_lists_get_records(monkeypatch, tmp_path):
    """Stock lists sent as files (spec §13): each row an item with its page or row, plus the file's own record;
    an offer in the caption kept too. A list with no offers, one too long, one that can't be opened, one with a
    price for the whole list, a part whose reading fails and a list no part of which could be read each still
    leave records, routed to Escalations. A list next to an export is read only when asked (export_files)."""
    from openpyxl import Workbook
    from pypdf import PdfWriter

    def pdf(name, pages):
        w = PdfWriter()
        for _ in range(pages):
            w.add_blank_page(595, 842)
        with (tmp_path / name).open("wb") as f:
            w.write(f)

    pdf("list.pdf", 3)  # read 2 pages at a time: pages 1-2 read, page 3 fails
    pdf("empty.pdf", 1)
    pdf("allfail.pdf", 1)
    pdf("invoice.pdf", 1)
    pdf("lot.pdf", 1)
    pdf("long.pdf", 6)
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    wb = Workbook()
    for row in (["Model", "CPU", "Qty", "Rate"], ["5490", "i5 8th", 10, 17500], ["840 G5", "i5 8th", 5, 16800]):
        wb.active.append(row)
    wb.save(tmp_path / "list.xlsx")
    wb = Workbook()  # NJT's workbook: the trader's original is the sheet named SRC, one row per laptop
    wb.active.title = "Quote"
    wb.active.append(["NJT quote", "not to be read"])
    src = wb.create_sheet("Trader SRC")
    for row in (["Serial No", "Model", "CPU", "RAM"], ["5CG0000AA1", "840 G5", "i5 8th", 8], ["5CG0000AA2", "840 G5", "i5 8th", 8],
                ["5CG0000AA3", "840 G5", "i5 8th", 8], ["5CG0000AA4", "T480", "i5 8th", 8], ["5CG0000AA5", "T480", "i5 8th", 8]):
        src.append(row)
    wb.save(tmp_path / "units.xlsx")

    def fake_extract_document(llm, message, chunk, context, model=None, max_output_tokens=None):
        if chunk.label == "pages 3-3" or message.message_id == "allfail":
            raise RuntimeError("API down")
        if message.message_id == "invoice":
            return SimpleNamespace(parsed=DocumentExtraction(document_kind="invoice", items=[], list_price_text=None,
                                                             no_items_reason="a tax invoice"),
                                   from_cache=True, model="stub", usage=None)
        if message.message_id == "empty":
            return SimpleNamespace(parsed=DocumentExtraction(document_kind="other", items=[], list_price_text=None, no_items_reason="a profile"),
                                   from_cache=True, model="stub", usage=None)
        sheet = "sheet" in chunk.label
        rows = [(None, 2), (None, 3)] if sheet else [(1, None), (2, None), (5, None)]  # page 5 isn't in this part
        if message.message_id == "units":  # the merged lines: rows 2-4 and 5-6
            assert chunk.label.startswith("sheet Trader SRC") and "5CG" not in chunk.text, chunk.text
            rows = [(None, 2), (None, 5)]
        qty = None if message.message_id == "units" else ITEM["qty"]
        items = [DocumentItem(**{**ITEM, "item_index": i, "page": page, "row": row, "qty": qty})
                 for i, (page, row) in enumerate(rows)]
        return SimpleNamespace(parsed=DocumentExtraction(document_kind="stock_list", items=items, no_items_reason=None,
                                                         list_price_text="3.5 lakh full lot" if message.message_id == "lot" else None),
                               from_cache=True, model="stub", usage=None)

    monkeypatch.setattr(pipeline, "extract_document", fake_extract_document)
    monkeypatch.setattr(pipeline, "extract", lambda llm, message, context, per_call: SimpleNamespace(
        parsed=MessageExtraction(intent="new_offer", items=[ExtractedItem(**ITEM)], asks=[]), from_cache=True,
        model="stub", prompt_version="stub", usage=None))  # the caption, read on its own
    base = get_settings()
    settings = base.model_copy(update={"documents": {**base.documents, "pdf_enabled": True, "xlsx_enabled": True,
                                                     "pages_per_call": 2, "rows_per_call": 50, "max_pages": 5}})
    pipe = pipeline.Pipeline(settings, BrokenSheet(), llm=None, export_files=True)
    m = _messages()[0]
    files = {"list": ("list.pdf", "pdf"), "empty": ("empty.pdf", "pdf"), "long": ("long.pdf", "pdf"),
             "broken": ("broken.pdf", "pdf"), "sheet": ("list.xlsx", "spreadsheet"), "allfail": ("allfail.pdf", "pdf"),
             "lot": ("lot.pdf", "pdf"), "caption": ("list.xlsx", "spreadsheet"), "units": ("units.xlsx", "spreadsheet"), "invoice": ("invoice.pdf", "pdf")}
    out = {}
    for message_id, (name, kind) in files.items():
        msg = m.model_copy(update={"message_id": message_id, "text": "5490 i5 8th 10 pcs 17.5" if message_id == "caption" else "",
                                   "msg_type": "document", "attachment_kind": kind, "media_ref": str(tmp_path / name)})
        out[message_id] = pipe.process(msg, [])
        assert out[message_id] and all(r.message_id == message_id and r.outcome and r.tab for r in out[message_id])
    unread = pipeline.Pipeline(settings, BrokenSheet(), llm=None).process(msg, [])  # an export's list, not asked for

    def own(message_id):
        return next(r for r in out[message_id] if r.record_id.endswith("-att"))

    listed = [r for r in out["list"] if r.item_index is not None]
    assert own("list").status == "document_read" and own("list").tab == "Offers Log"
    assert [r.page for r in listed] == [1, 2, None] and all(r.attachment_kind == "pdf" for r in listed), listed
    assert any(r.status == "needs_human" and "pages 3-3" in r.reason for r in out["list"])  # the failed part
    assert (own("empty").status, own("empty").tab) == ("pdf_no_items", "Escalations")
    assert (own("invoice").status, own("invoice").tab) == ("document_not_offer", "Offers Log")  # DEC-048
    assert (own("long").status, own("long").tab) == ("document_too_large", "Escalations")
    assert (own("broken").status, own("broken").tab) == ("document_unreadable", "Escalations")
    assert [(r.status, r.tab) for r in out["allfail"]] == [("attachment_linked", "Escalations")]
    assert (own("lot").status, own("lot").tab) == ("document_lot_price", "Escalations") and "3.5 lakh" in own("lot").reason
    assert [r.row for r in out["sheet"] if r.item_index is not None] == [2, 3]
    caption = [r for r in out["caption"] if r.item_index is not None and not r.attachment_kind]
    assert len(caption) == 1 and "caption_with_list" in caption[0].flags  # the caption's own offer, kept
    assert [r.status for r in unread if r.record_id.endswith("-att")] == ["attachment_linked"]
    units = [r for r in out["units"] if r.item_index is not None]  # one item per distinct laptop, its count the qty
    assert [(r.row, r.qty) for r in units] == [(2, 3), (5, 2)] and all("identical_rows_merged" in r.flags for r in units)


def test_no_question_goes_silent(tmp_path):
    """DEC-046: whatever a trader asks ends answered or with a person (Needs Reply), never silently. Here nothing
    can reach the trader (no Control tab read, not in the Traders tab), so every kind of question must end with a
    person, a question asked during a takeover included."""
    from datetime import datetime, timedelta

    from purchase_agent.core.message import Message
    from purchase_agent.jobs import IST
    from purchase_agent.njt.conversation import Conversation
    from purchase_agent.njt.extract import DraftReply

    store = Store(tmp_path / "talk.db")
    talk = Conversation(get_settings(), store, None)
    talk.drafter = lambda m, context: SimpleNamespace(parsed=DraftReply(can_answer=True, text="Yes, please share it here."))
    now = datetime.now(IST)
    kinds = ["requirements", "quantity_needed", "our_price", "best_price", "payment_pickup_po", "photos_inspection", "other"]

    def ask(message_id: str, chat: str, kind: str) -> None:
        m = Message(message_id=message_id, source="live", chat_id=chat, chat_name=f"+{chat}", sender="Trader",
                    sender_role="trader", direction="inbound", sent_at=now - timedelta(minutes=10), text="?", msg_type="text")
        store.add_message(m)
        talk.take(m, [{"record_id": message_id, "message_id": message_id, "item_index": None, "intent": "question",
                       "asks": [{"kind": kind, "summary": "asks something"}]}])

    for i, kind in enumerate(kinds):
        ask(f"m{i}", "919811111111", kind)
    store.set_takeover("919822222222", (now + timedelta(hours=1)).isoformat())
    ask("t1", "919822222222", "other")
    talk.step(now)
    statuses = {a["ask_id"]: a["status"] for a in store.asks(None, ("open", "replying", "answered", "needs_reply", "buyer_replied"))}
    assert len(statuses) == len(kinds) + 1 and set(statuses.values()) == {"needs_reply"}, statuses
    store.close()
