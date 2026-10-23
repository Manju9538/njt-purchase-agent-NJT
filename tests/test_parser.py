"""The export parser on a few invented lines per format actually found: Android, and the iOS-style
export of NJT's chats (month-first dates, <... omitted> placeholders, [Forwarded]). Real exports are
checked by counts (C1)."""

from datetime import datetime, timedelta, timezone

from purchase_agent.core.whatsapp_export import parse_file

IST = timezone(timedelta(hours=5, minutes=30))
NNBSP = " "

ANDROID = f"""\
06/10/26, 10:02{NNBSP}am - Messages and calls are end-to-end encrypted. Only people in this chat can read, listen to, or share them. Learn more.
06/10/26, 10:05{NNBSP}am - Buyer One: need i5 8th, 50 pcs
06/10/26, 10:21{NNBSP}am - Trader X: Available
HP 840 G5 i5 8/256 - 40 pcs 16800

Lenovo T480 i5 16/512 - 30 pcs 18k
06/10/26, 10:21{NNBSP}am - Trader X: <Media omitted>
06/10/26, 10:22{NNBSP}am - Trader X: IMG-20261006-WA0002.jpg (file attached)
06/10/26, 1:15{NNBSP}pm - Trader X: This message was deleted
06/10/26, 1:16{NNBSP}pm - Trader X: 17 final <This message was edited>
06/10/26, 13:17 - Trader X: list.pdf (file attached)
see page 2
"""

def _parse(tmp_path, text, name="WhatsApp Chat with Trader X.txt"):
    f = tmp_path / name
    f.write_text("header line before any message\n" + text, encoding="utf-8")
    return parse_file(f, {"Buyer One"})


def test_android_export(tmp_path):
    r = _parse(tmp_path, ANDROID)
    assert r.unparsed == [(str(tmp_path / "WhatsApp Chat with Trader X.txt"), 1)]  # reported, not dropped
    m = r.messages
    assert [x.sender_role for x in m] == ["system", "staff"] + ["trader"] * 6
    assert m[0].chat_name == "Trader X"
    assert m[2].text.count("\n") == 3 and m[2].text.endswith("18k")  # multi-line, blank line kept
    assert m[2].sent_at == datetime(2026, 10, 6, 10, 21, tzinfo=IST)
    assert (m[3].msg_type, m[3].attachment_kind) == ("other", "other")
    assert (m[4].attachment_kind, m[4].media_ref) == ("photo", "IMG-20261006-WA0002.jpg")
    assert m[5].deleted and m[5].text == ""
    assert m[6].edited and m[6].text == "17 final" and m[6].sent_at.hour == 13
    assert (m[7].attachment_kind, m[7].text, m[7].sent_at.hour) == ("pdf", "see page 2", 13)
    assert m[2].message_id != m[3].message_id  # same sender and minute, different ordinal
    assert [x.message_id for x in _parse(tmp_path, ANDROID).messages] == [x.message_id for x in m]  # stable


IOS = """Messages and calls are end-to-end encrypted. Only people in this chat can read, listen to, or share them.
[10/6/26, 10:05:12 AM] Buyer One: need i5 8th, 50 pcs
[10/6/26, 10:21:40 AM] Trader X: [Forwarded] HP 840 G5 i5 8/256 40 pcs 16800
[10/6/26, 10:22:01 AM] Trader X: <image omitted>
[10/6/26, 10:22:30 AM] Trader X: <document omitted> stock list
page 2 has the dells
[10/6/26, 10:23:00 AM] Trader X: [Forwarded many times] <album message>
[10/13/26, 1:15:00 PM] Trader X: <voice message omitted>
[10/13/26, 1:16:00 PM] Trader X: <unknown message>
"""


def test_ios_style_export(tmp_path):
    f = tmp_path / "WhatsApp Chat - Trader X.txt"
    f.write_text(IOS, encoding="utf-8")
    r = parse_file(f, {"Buyer One"})
    assert r.unparsed == [] and r.skipped == [(str(f), 1)]  # the notice is recognised, not lost
    m = r.messages
    assert [x.sender_role for x in m] == ["staff"] + ["trader"] * 6
    assert m[1].forwarded and m[1].text.startswith("HP 840") and m[0].forwarded is None
    assert (m[2].msg_type, m[2].attachment_kind, m[2].text) == ("image", "photo", "")
    assert (m[3].msg_type, m[3].text) == ("document", "stock list\npage 2 has the dells")  # caption kept
    assert m[4].forwarded and m[4].attachment_kind == "photo"
    assert (m[5].attachment_kind, m[6].attachment_kind) == ("voice", "other")
    assert m[5].sent_at == datetime(2026, 10, 13, 13, 15, tzinfo=IST)  # month-first, 12-hour clock


def test_export_in_its_own_folder(tmp_path):
    """NJT's exports: a chat.txt inside a folder named after the chat. Two chats must not share an id."""
    chats = set()
    for folder in ("WhatsApp Chat - Trader X", "Trader Y"):
        (tmp_path / folder).mkdir()
        f = tmp_path / folder / "chat.txt"
        f.write_text(IOS, encoding="utf-8")
        m = parse_file(f, {"Buyer One"}).messages[0]
        chats.add((m.chat_name, m.chat_id, m.message_id))
    assert {c[0] for c in chats} == {"Trader X", "Trader Y"}
    assert len({c[1] for c in chats}) == len({c[2] for c in chats}) == 2
