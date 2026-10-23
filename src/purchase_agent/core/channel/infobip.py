"""Infobip's WhatsApp API (DEC-039), from Infobip's OpenAPI specification (WhatsApp, v3.250.0, 15 Oct 2026):

- inbound messages: webhook `receive-inbound-whatsapp-messages`, body {results: [{from, to, integrationType,
  receivedAt, messageId, message: {type, text | url + caption, context: {id}}, contact: {name}}], ...}
- delivery and seen reports: webhooks `receive-whatsapp-delivery-reports` / `-seen-reports`, {results: [...]}
- send: POST /whatsapp/1/message/text (context.replyToMessageId quotes an inbound message) and
  /whatsapp/1/message/template; header "Authorization: App <key>"
- inbound media: the message's url, under GET /whatsapp/1/senders/{sender}/media/{mediaId}

Messages sent from the WhatsApp Business app (coexistence) arrive as the BUSINESS_APP_MESSAGE_ECHO event, whose
body the specification doesn't describe. It is read leniently here: the contact is whichever of from/to isn't
the business number. Phase II replaces this guess with real payloads (the echo test).
"""

from __future__ import annotations

from datetime import datetime, timezone, tzinfo
from urllib.parse import urlparse

import httpx

from purchase_agent.core.channel.base import Skipped, Status, Unreadable
from purchase_agent.core.message import Message

# Infobip message type → (msg_type, attachment_kind)
TYPES = {
    "TEXT": ("text", None), "BUTTON": ("text", None), "INTERACTIVE_BUTTON_REPLY": ("text", None),
    "INTERACTIVE_LIST_REPLY": ("text", None), "INTERACTIVE_FLOW_REPLY": ("text", None),
    "IMAGE": ("image", "photo"), "DOCUMENT": ("document", "other"), "AUDIO": ("audio", "voice"),
    "VOICE": ("audio", "voice"), "VIDEO": ("video", "video"), "STICKER": ("sticker", "other"),
}
DOCUMENT_KINDS = {".pdf": "pdf", ".xlsx": "spreadsheet", ".xls": "spreadsheet", ".csv": "spreadsheet"}


def _digits(number: str | None) -> str:
    return "".join(c for c in number or "" if c.isdigit())


class Infobip:
    name = "infobip"

    def __init__(self, base_url: str, api_key: str, sender: str, tz: tzinfo = timezone.utc,
                 timeout: float = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.sender = _digits(sender)
        self.tz = tz
        self.http = httpx.Client(base_url=self.base_url, timeout=timeout, headers={"Authorization": f"App {api_key}"})

    # --- webhooks -------------------------------------------------------------------------------

    def parse(self, kind: str, payload: dict) -> list[Message | Status | Skipped | Unreadable]:
        """Item by item, so one bad item doesn't cost the others."""
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            results = [payload]  # an undocumented body (the echo) may not be wrapped
        read = {"inbound": lambda r: self._message(r, "inbound"), "echo": lambda r: self._message(r, "echo"),
                "delivery": self._delivery, "seen": lambda r: Status(r["messageId"], "seen", r.get("seenAt"))}
        if kind not in read:
            raise ValueError(f"unknown webhook kind {kind!r}")
        items = []
        for i, r in enumerate(results):
            try:
                if not isinstance(r, dict):
                    raise ValueError("not an object")
                items.append(read[kind](r))
            except Exception as e:
                items.append(Unreadable(i, f"{type(e).__name__}: {e}"[:300]))
        return items

    def _time(self, r: dict) -> datetime:
        for key in ("receivedAt", "sentAt", "createdAt", "timestamp"):
            if value := r.get(key):
                return datetime.fromisoformat(value).astimezone(self.tz)
        return datetime.now(timezone.utc).astimezone(self.tz)

    def _message(self, r: dict, direction: str) -> Message | Skipped:
        msg = r.get("message") or {}
        kind = (msg.get("type") or "TEXT").upper()
        msg_type, attachment = TYPES.get(kind, ("other", None))
        url = msg.get("url")
        text = msg.get("text") or msg.get("caption") or msg.get("title") or msg.get("payload") or ""
        if kind == "DOCUMENT":
            name = (msg.get("caption") or urlparse(url or "").path).lower()
            attachment = next((k for ext, k in DOCUMENT_KINDS.items() if name.endswith(ext)), "other")
        frm, to = _digits(r.get("from")), _digits(r.get("to"))
        if not (r.get("messageId") or r.get("id")) or (direction == "inbound" and not frm):
            raise ValueError(f"{direction} message without a messageId or sender")
        if direction == "inbound" and frm == self.sender:
            direction = "echo"  # the business's own message, whichever URL it came to
        elif direction == "inbound" and to and to != self.sender:
            return Skipped("sent to another number on the account")
        contact = to if direction == "echo" else frm
        if direction == "echo" and contact == self.sender:
            contact = frm if frm != self.sender else ""  # can't tell whose chat: the caller decides
        name = (r.get("contact") or {}).get("name") if direction == "inbound" else None
        return Message(
            message_id=r.get("messageId") or r.get("id") or "",
            source="live", chat_id=contact, chat_name=name or (f"+{contact}" if contact else "unknown"),
            sender=name if direction == "inbound" else "business app",
            sender_phone=f"+{frm}" if frm else None,
            sender_role="trader" if direction == "inbound" else "staff", direction=direction,
            sent_at=self._time(r), text=text, msg_type=msg_type, attachment_kind=attachment, media_ref=url,
            reply_to=(msg.get("context") or {}).get("id"),
        )

    @staticmethod
    def _delivery(r: dict) -> Status:
        status = (r.get("status") or {}).get("groupName") or (r.get("status") or {}).get("name") or "UNKNOWN"
        error = r.get("error") or {}
        failed = error.get("id") not in (None, 0)
        return Status(r["messageId"], status.lower(), r.get("doneAt") or r.get("sentAt"),
                      error.get("name") if failed else None)

    # --- sending (only njt/conversation.py's send() and njt/pushes.py's _send() call these, after the guardrails) --

    def send_text(self, to: str, text: str, client_id: str | None = None, reply_to: str | None = None) -> str:
        body = {"from": self.sender, "to": _digits(to), "content": {"text": text},
                **({"messageId": client_id} if client_id else {}),
                **({"context": {"replyToMessageId": reply_to}} if reply_to else {})}  # shown quoting their message
        response = self.http.post("/whatsapp/1/message/text", json=body)
        response.raise_for_status()
        return response.json()["messageId"]

    def send_template(self, to: str, name: str, language: str, placeholders: list[str],
                      client_id: str | None = None, sender: str | None = None) -> str:
        """sender: another number on the account (an alerts sender, DEC-049); else the purchase number."""
        content = {"templateName": name, "language": language,
                   "templateData": {"body": {"type": "POSITIONAL_PARAMETERS", "placeholders": placeholders}}}
        body = {"messages": [{"from": _digits(sender) or self.sender, "to": _digits(to), "content": content,
                              **({"messageId": client_id} if client_id else {})}]}
        response = self.http.post("/whatsapp/1/message/template", json=body)
        response.raise_for_status()
        return response.json()["messages"][0]["messageId"]

    # --- media ---------------------------------------------------------------------------------------

    def fetch_media(self, url: str) -> tuple[bytes, str | None]:
        u, base = urlparse(url), urlparse(self.base_url)
        if (u.scheme, u.netloc) != (base.scheme, base.netloc):  # the API key goes to Infobip only, as configured
            raise ValueError(f"media URL isn't on the Infobip host: {u.scheme}://{u.netloc}")
        response = self.http.get(url)
        response.raise_for_status()
        return response.content, response.headers.get("content-type")
