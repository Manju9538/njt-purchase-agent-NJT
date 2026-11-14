"""Meta's WhatsApp Cloud API, directly (DEC-124): the groups number's channel, and the DM agent's on Meta's test number
for testing. From Meta's developer documentation, checked 14 Nov 2026:

- webhooks: one callback URL for every field; Meta verifies it with GET hub.mode=subscribe, hub.verify_token and
  hub.challenge (answer 200 with the challenge), and signs each POST with X-Hub-Signature-256: "sha256=" + the
  HMAC-SHA256 of the body with the app secret (webhooks/create-webhook-endpoint). Undelivered POSTs are retried for
  up to 7 days, so the same body can come twice (the store keeps it once).
- a `messages` change: {object, entry: [{id, changes: [{field: "messages", value: {metadata: {phone_number_id},
  contacts: [{profile: {name}, wa_id, user_id}], messages: [...], statuses: [...]}}]}]} (webhooks/reference/messages).
  A message's sender is `from` (the phone number) when Meta may share it, else only `from_user_id`, the
  business-scoped user id (BSUID, "IN.1349…"), which every message carries (business-scoped-user-ids).
- a document: {id, filename, mime_type, sha256, caption}; media are downloaded by id: GET /{media-id} gives a URL
  valid for 5 minutes, fetched with the same token (business-phone-numbers/media).
- send: POST /{version}/{phone-number-id}/messages, Bearer token, {messaging_product: "whatsapp", recipient_type:
  "individual", to (a number) or recipient (a BSUID), type: "text", text: {body}, context: {message_id}} (a reply
  quoting the trader's message: messages/contextual-replies); the answer's messages[0].id is the message's id. The
  examples use version v27.0 (messages/send-messages).

Meta takes no message id of ours, so a send whose answer never came stays "unconfirmed" for a person, as with any
provider (njt/conversation.py never resends one blindly). Group messages and group events come in phase 2.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone, tzinfo
from urllib.parse import urlparse

import httpx

from purchase_agent.core.channel.base import Skipped, Status, Unreadable
from purchase_agent.core.message import Message

# Meta message type → (msg_type, attachment_kind)
TYPES = {
    "text": ("text", None), "button": ("text", None), "interactive": ("text", None),
    "image": ("image", "photo"), "document": ("document", "other"), "audio": ("audio", "voice"),
    "video": ("video", "video"), "sticker": ("sticker", "other"),
}
MEDIA = ("image", "document", "audio", "video", "sticker")
DOCUMENT_KINDS = {".pdf": "pdf", ".xlsx": "spreadsheet", ".xls": "spreadsheet", ".csv": "spreadsheet"}
STATUSES = {"sent": "pending", "delivered": "delivered", "read": "seen", "failed": "undeliverable"}  # Infobip's words
BSUID = re.compile(r"^[A-Z]{2}\.[A-Za-z0-9]{1,128}$")  # a business-scoped user id: country code, a period, the id
MEDIA_HOSTS = ("fbsbx.com", "facebook.com", "whatsapp.net")  # where Meta's media URLs point; the token goes nowhere else


def _digits(number: str | None) -> str:
    return "".join(c for c in number or "" if c.isdigit())


def event_time(body: dict) -> datetime | None:
    """When Meta says the first message or status in a webhook body happened, or None (the webhook logs lateness)."""
    try:
        value = body["entry"][0]["changes"][0]["value"]
        item = (value.get("messages") or value.get("statuses") or [{}])[0]
        return datetime.fromtimestamp(int(item["timestamp"]), tz=timezone.utc) if item.get("timestamp") else None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return None


def has_messages(body: dict) -> bool:
    """A body holding a message (a trader's), not only status reports: it is kept as kind "inbound"."""
    try:
        return any(change.get("value", {}).get("messages") for entry in body.get("entry") or []
                   for change in entry.get("changes") or [])
    except AttributeError:
        return False


class MetaCloud:
    name = "meta"

    def __init__(self, graph_url: str, api_version: str, phone_number_id: str, token: str,
                 tz: tzinfo = timezone.utc, timeout: float = 20, transport: httpx.BaseTransport | None = None) -> None:
        self.graph = graph_url.rstrip("/")
        self.base = f"{self.graph}/{api_version}"
        self.phone_number_id = str(phone_number_id)
        self.tz = tz
        self.http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {token}"}, transport=transport)

    # --- webhooks -------------------------------------------------------------------------------

    def parse(self, kind: str, payload: dict) -> list[Message | Status | Skipped | Unreadable]:
        """Every change of a webhook body, item by item, so one bad item doesn't cost the others. `kind` is ours
        (inbound or delivery, from has_messages); Meta's body says what each item is."""
        if not isinstance(payload, dict) or not isinstance(payload.get("entry"), list):
            raise ValueError("not a WhatsApp webhook body")
        items: list[Message | Status | Skipped | Unreadable] = []
        n = 0
        for entry in payload["entry"]:
            for change in (entry or {}).get("changes") or []:
                field, value = change.get("field"), change.get("value") or {}
                if field != "messages":  # group events (phase 2), account updates, template statuses
                    items.append(Skipped(f"webhook field {field!r} isn't read"))
                    continue
                for read, rows in ((self._message, value.get("messages") or []), (self._status, value.get("statuses") or [])):
                    for row in rows:
                        try:
                            if not isinstance(row, dict):
                                raise ValueError("not an object")
                            items.append(read(row, value))
                        except Exception as e:
                            items.append(Unreadable(n, f"{type(e).__name__}: {e}"[:300]))
                        n += 1
        return items

    def _time(self, row: dict) -> datetime:
        stamp = row.get("timestamp")
        at = datetime.fromtimestamp(int(stamp), tz=timezone.utc) if stamp else datetime.now(timezone.utc)
        return at.astimezone(self.tz)

    def _message(self, m: dict, value: dict) -> Message | Skipped:
        to = str((value.get("metadata") or {}).get("phone_number_id") or "")
        if to and to != self.phone_number_id:
            return Skipped("sent to another number on the account")
        kind = m.get("type") or "text"
        if kind == "system":  # a user changed number or business-scoped id: not a trader's message
            return Skipped("a WhatsApp system message")
        phone, bsuid = _digits(m.get("from")), m.get("from_user_id") or ""
        if not m.get("id") or not (phone or bsuid):
            raise ValueError("message without an id or a sender")
        contact = next((c for c in value.get("contacts") or []
                        if (phone and _digits(c.get("wa_id")) == phone) or (bsuid and c.get("user_id") == bsuid)), {})
        name = (contact.get("profile") or {}).get("name")
        msg_type, attachment = TYPES.get(kind, ("other", None))
        body = m.get(kind) if isinstance(m.get(kind), dict) else {}
        text, media_ref, file_name = "", None, None
        if kind == "text":
            text = body.get("body") or ""
        elif kind == "button":  # a template's quick-reply button
            text = body.get("text") or body.get("payload") or ""
        elif kind == "interactive":
            reply = body.get("button_reply") or body.get("list_reply") or {}
            text = reply.get("title") or ""
        elif kind in MEDIA:
            text = body.get("caption") or ""
            media_ref = f"{self.base}/{body['id']}" if body.get("id") else None
            if kind == "document":
                file_name = body.get("filename")
                name_ = (file_name or "").lower()
                attachment = next((k for ext, k in DOCUMENT_KINDS.items() if name_.endswith(ext)), "other")
        elif kind == "reaction":
            text = body.get("emoji") or ""
        context = m.get("context") or {}
        chat = phone or bsuid
        return Message(
            message_id=m["id"], source="live", chat_id=chat, chat_name=name or (f"+{phone}" if phone else bsuid),
            sender=name, sender_phone=f"+{phone}" if phone else None, sender_role="trader", direction="inbound",
            sent_at=self._time(m), text=text, msg_type=msg_type, attachment_kind=attachment, media_ref=media_ref,
            file_name=file_name, reply_to=context.get("id") or (body.get("message_id") if kind == "reaction" else None),
            forwarded=True if context.get("forwarded") or context.get("frequently_forwarded") else None,
        )

    def _status(self, s: dict, value: dict) -> Status:
        errors = s.get("errors") or []
        error = None
        if errors:
            e = errors[0] if isinstance(errors[0], dict) else {}
            error = f"{e.get('code', '')} {e.get('title') or e.get('message') or ''}".strip() or "failed"
        status = s.get("status") or "unknown"
        at = self._time(s).isoformat() if s.get("timestamp") else None
        return Status(s["id"], STATUSES.get(status, status), at, error)

    # --- sending (only njt/conversation.py's send() and njt/pushes.py's _send() call these, after the guardrails) --

    @staticmethod
    def _to(to: str) -> dict:
        """A number goes in `to`; Meta's business-scoped user id, when that is all Meta gave, in `recipient`."""
        to = (to or "").strip()
        return {"recipient": to} if BSUID.match(to) else {"to": _digits(to)}

    def _post(self, body: dict) -> str:
        response = self.http.post(f"{self.base}/{self.phone_number_id}/messages", json=body)
        response.raise_for_status()
        return response.json()["messages"][0]["id"]

    def send_text(self, to: str, text: str, client_id: str | None = None, reply_to: str | None = None) -> str:
        return self._post({"messaging_product": "whatsapp", "recipient_type": "individual", **self._to(to),
                           "type": "text", "text": {"body": text, "preview_url": False},
                           **({"context": {"message_id": reply_to}} if reply_to else {})})  # shown quoting their message

    def send_template(self, to: str, name: str, language: str, placeholders: list[str],
                      client_id: str | None = None, sender: str | None = None) -> str:
        if sender and _digits(sender) and _digits(sender) != self.phone_number_id:
            raise ValueError("another sender isn't set up on Meta's channel")
        template: dict = {"name": name, "language": {"code": language}}
        if placeholders:
            template["components"] = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in placeholders]}]
        return self._post({"messaging_product": "whatsapp", "recipient_type": "individual", **self._to(to),
                           "type": "template", "template": template})

    # --- media ---------------------------------------------------------------------------------------

    def fetch_media(self, url: str) -> tuple[bytes, str | None]:
        """url: the media's address on the Graph API (media_ref); its answer names the file's own URL, valid for
        5 minutes, fetched with the same token. The token goes only to the Graph API's host and Meta's media hosts."""
        graph = urlparse(self.graph)
        u = urlparse(url)
        if (u.scheme, u.netloc) != (graph.scheme, graph.netloc):
            raise ValueError(f"media reference isn't on the Graph API: {u.scheme}://{u.netloc}")
        meta = self.http.get(url, params={"phone_number_id": self.phone_number_id})
        meta.raise_for_status()
        info = meta.json()
        d = urlparse(info["url"])
        if not ((d.scheme, d.netloc) == (graph.scheme, graph.netloc)
                or (d.scheme == "https" and any(d.hostname == h or (d.hostname or "").endswith("." + h) for h in MEDIA_HOSTS))):
            raise ValueError(f"media URL isn't on a Meta host: {d.scheme}://{d.netloc}")
        response = self.http.get(info["url"])
        response.raise_for_status()
        return response.content, info.get("mime_type") or response.headers.get("content-type")
