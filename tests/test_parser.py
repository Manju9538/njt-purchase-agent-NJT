"""The export parser on a few invented lines per format actually found (Android so far; the parser
also reads iOS exports, untested until one turns up). Real exports are checked by counts (C1)."""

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
