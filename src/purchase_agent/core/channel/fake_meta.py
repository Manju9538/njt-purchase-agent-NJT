"""A local stand-in for Meta's Cloud API (DEC-124, DEC-126): development and tests run the agent against it.

    uv run uvicorn purchase_agent.core.channel.fake_meta:app --port 8101     # the fake Graph API
    uv run python -m purchase_agent.core.channel.fake_meta inbound --text "..." [--photo | --pdf | --file NAME] [--no-phone]
    uv run python -m purchase_agent.core.channel.fake_meta status --message-id ID [--status delivered]

The API side answers what the adapter uses, in the shapes of Meta's documentation (checked 14 Nov 2026): sending
(each send is appended to data/out/fake_meta_sent.jsonl, nothing leaves the machine) and media (a media id's URL,
then the file: a small invented image, an empty PDF, or an invented stock list from eval/synthetic/lots/).
channel.provider: fake points the agent at it (channel.fake_base_url), with an invented number and no token. The command side POSTs invented webhook bodies to our endpoint, signed with
META_APP_SECRET as Meta signs them. Every number, id and text here is invented.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, HTTPException, Request, Response

from purchase_agent.config import ROOT, get_secrets

SENT = ROOT / "data" / "out" / "fake_meta_sent.jsonl"
PHONE_NUMBER_ID = "100000000000001"  # an invented business phone number id (the DM number)
GROUPS_NUMBER_ID = "100000000000002"  # an invented second number: the groups number (DEC-129)
DISPLAY_NUMBER = "15550000001"
TRADER = "919811111111"  # an invented trader number
TRADER_BSUID = "IN.10000000000000000001"  # an invented business-scoped user id
GROUP_ID = "Y2FwaV9ncm91cDpJTlZFTlRFRDox"  # an invented group id, in the shape of Meta's examples
INVITE = "https://chat.whatsapp.com/InventedInviteLink"
LOTS = ROOT / "eval" / "synthetic" / "lots"  # invented stock lists (B4)
TYPES = {".pdf": "application/pdf", ".csv": "text/csv", ".xls": "application/vnd.ms-excel",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
# a 1x1 PNG and a one-page PDF, enough to store and link
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

app = FastAPI(title="fake Meta", docs_url=None, redoc_url=None, openapi_url=None)


def _auth(request: Request) -> None:
    if not request.headers.get("authorization", "").startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization: Bearer <token> expected")


@app.post("/{version}/{phone_number_id}/messages")
async def send(version: str, phone_number_id: str, request: Request) -> dict:
    _auth(request)
    body = await request.json()
    message_id = f"wamid.fake-out-{uuid.uuid4().hex}"
    SENT.parent.mkdir(parents=True, exist_ok=True)
    with SENT.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "id": message_id, "body": body}) + "\n")
    to = body.get("to") or body.get("recipient")
    return {"messaging_product": "whatsapp", "contacts": [{"input": to, "wa_id": to}], "messages": [{"id": message_id}]}


def _content(media_id: str) -> tuple[bytes, str]:
    if media_id.startswith("file-"):  # file-<id>-<name>: that invented list
        path = LOTS / media_id.split("-", 2)[2]
        if path.parent != LOTS or not path.is_file():
            raise HTTPException(status_code=404, detail="no such media")
        return path.read_bytes(), TYPES.get(path.suffix.lower(), "application/octet-stream")
    if media_id.startswith("pdf-"):
        return PDF, "application/pdf"
    return PNG, "image/png"


@app.post("/{version}/{phone_number_id}/groups")
async def create_group(version: str, phone_number_id: str, request: Request) -> dict:
    """Meta answers the call and sends the group's id and invite link in a group_create event (see group_created)."""
    _auth(request)
    body = await request.json()
    return {"messaging_product": "whatsapp", "request_id": f"fake-{uuid.uuid4().hex[:8]}", "subject": body.get("subject")}


@app.get("/{version}/{group_id}/invite_link")
def invite_link(version: str, group_id: str, request: Request) -> dict:
    _auth(request)
    return {"messaging_product": "whatsapp", "invite_link": INVITE}


@app.post("/{version}/{group_id}/join_requests")
async def approve(version: str, group_id: str, request: Request) -> dict:
    _auth(request)
    return {"messaging_product": "whatsapp", "approved_join_requests": (await request.json()).get("join_requests", [])}


@app.get("/download/{media_id}")
def download(media_id: str, request: Request) -> Response:
    _auth(request)
    content, mime = _content(media_id)
    return Response(content, media_type=mime)


@app.get("/{version}/{media_id}")
def media(version: str, media_id: str, request: Request) -> dict:
    _auth(request)
    _, mime = _content(media_id)
    return {"messaging_product": "whatsapp", "id": media_id, "mime_type": mime,
            "url": f"{str(request.base_url).rstrip('/')}/download/{media_id}"}


# --- the webhook side: invented events, as Meta would POST them ----------------------------------------

def _envelope(value: dict, number: str = PHONE_NUMBER_ID) -> dict:
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "200000000000002", "changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp",
                "metadata": {"display_phone_number": DISPLAY_NUMBER, "phone_number_id": number}, **value}}]}]}


def inbound_body(text: str, frm: str = TRADER, kind: str = "text", name: str = "Invented Trader",
                 at: datetime | None = None, reply_to: str | None = None, file: str | None = None,
                 phone: bool = True, number: str = PHONE_NUMBER_ID) -> dict:
    """kind: text, image or document; file: a document that is one of the invented lists in eval/synthetic/lots/.
    phone=False: Meta shares only the business-scoped user id, no number."""
    message: dict = {"from_user_id": TRADER_BSUID, "id": f"wamid.fake-{uuid.uuid4().hex}",
                     "timestamp": str(int((at or datetime.now(timezone.utc)).timestamp())), "type": kind,
                     **({"from": frm} if phone else {}), **({"context": {"from": DISPLAY_NUMBER, "id": reply_to}} if reply_to else {})}
    if kind == "text":
        message["text"] = {"body": text}
    else:
        media_id = f"file-{uuid.uuid4().hex[:8]}-{file}" if file else f"{'pdf' if kind == 'document' else 'img'}-{uuid.uuid4().hex[:8]}"
        media: dict = {"id": media_id, "mime_type": "application/pdf" if kind == "document" else "image/jpeg",
                       "sha256": "invented"}
        if kind == "document":
            media["filename"] = file or "stock.pdf"
        if text:
            media["caption"] = text
        message[kind] = media
    contact = {"profile": {"name": name}, "user_id": TRADER_BSUID, **({"wa_id": frm} if phone else {})}
    return _envelope({"contacts": [contact], "messages": [message]}, number)


def group_message_body(text: str, group_id: str = GROUP_ID, frm: str = TRADER, name: str = "Invented Trader",
                       phone: bool = True, user_id: str = TRADER_BSUID, number: str = PHONE_NUMBER_ID) -> dict:
    """A member's text in a group: Meta adds group_id; the sender is from_user_id, and from when it may share it."""
    body = inbound_body(text, frm, name=name, phone=phone, number=number)
    value = body["entry"][0]["changes"][0]["value"]
    value["messages"][0].update(group_id=group_id, from_user_id=user_id)
    value["contacts"][0]["user_id"] = user_id
    return body


def group_event_body(field: str, *groups: dict) -> dict:
    """A group webhook: field group_lifecycle_update, group_participants_update, ...; the events in value.groups."""
    body = _envelope({"groups": list(groups)})
    body["entry"][0]["changes"][0]["field"] = field
    return body


def group_created(group_id: str = GROUP_ID, subject: str = "Invented Traders") -> dict:
    return {"timestamp": str(int(datetime.now(timezone.utc).timestamp())), "group_id": group_id, "type": "group_create",
            "request_id": f"fake-{uuid.uuid4().hex[:8]}", "subject": subject, "invite_link": INVITE,
            "join_approval_mode": "approval_required"}


def join_request(group_id: str = GROUP_ID, wa_id: str | None = TRADER, user_id: str = TRADER_BSUID) -> dict:
    return {"timestamp": str(int(datetime.now(timezone.utc).timestamp())), "group_id": group_id,
            "type": "group_join_request_created", "reason": "invite_link", "join_request_id": f"jr-{uuid.uuid4().hex[:8]}",
            **({"wa_id": wa_id} if wa_id else {}), "user_id": user_id}


def participant_added(group_id: str = GROUP_ID, wa_id: str | None = TRADER, user_id: str = TRADER_BSUID) -> dict:
    return {"timestamp": str(int(datetime.now(timezone.utc).timestamp())), "group_id": group_id,
            "type": "group_participants_add", "reason": "invite_link",
            "added_participants": [{**({"wa_id": wa_id} if wa_id else {}), "user_id": user_id}]}


def echo_body(text: str, to: str = TRADER, kind: str = "text", original: str | None = None) -> dict:
    """A buyer's message from the WhatsApp Business app on the purchase number (coexistence): field
    smb_message_echoes, its items in message_echoes, from the business to the trader. kind edit: the buyer changed an
    earlier message (original) to `text`; kind revoke: they deleted it."""
    echo: dict = {"from": DISPLAY_NUMBER, "to": to, "to_user_id": TRADER_BSUID, "id": f"wamid.fake-echo-{uuid.uuid4().hex}",
                  "timestamp": str(int(datetime.now(timezone.utc).timestamp())), "type": kind}
    if kind == "text":
        echo["text"] = {"body": text}
    elif kind == "edit":
        echo["edit"] = {"original_message_id": original, "message": {"type": "text", "text": {"body": text}}}
    elif kind == "revoke":
        echo["revoke"] = {"original_message_id": original}
    body = _envelope({"contacts": [{"user_id": TRADER_BSUID, "wa_id": to}], "message_echoes": [echo]})
    body["entry"][0]["changes"][0]["field"] = "smb_message_echoes"
    return body


def status_body(message_id: str, status: str = "delivered", to: str = TRADER) -> dict:
    row: dict = {"id": message_id, "status": status, "timestamp": str(int(datetime.now(timezone.utc).timestamp())),
                 "recipient_id": to, "recipient_user_id": TRADER_BSUID}
    if status == "failed":
        row["errors"] = [{"code": 131047, "title": "Re-engagement message"}]
    return _envelope({"statuses": [row]})


def signature(body: bytes, secret: str) -> str:
    """The X-Hub-Signature-256 header Meta sends: "sha256=" + the HMAC-SHA256 of the body with the app secret."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description="POST invented Meta webhook events to our endpoint, signed.")
    ap.add_argument("kind", choices=["inbound", "status"])
    ap.add_argument("--text", default="")
    ap.add_argument("--photo", action="store_true", help="an image (the text becomes its caption)")
    ap.add_argument("--pdf", action="store_true", help="an empty PDF document (the text becomes its caption)")
    ap.add_argument("--file", help="an invented list from eval/synthetic/lots/, by name (the text becomes its caption)")
    ap.add_argument("--from", dest="frm", default=TRADER, help="the trader's number (invented)")
    ap.add_argument("--no-phone", action="store_true", help="Meta shares only the business-scoped user id")
    ap.add_argument("--message-id", help="status: the id our send got back")
    ap.add_argument("--status", default="delivered", choices=["sent", "delivered", "read", "failed"])
    ap.add_argument("--webhook", default="http://127.0.0.1:8000", help="our endpoint's base URL")
    args = ap.parse_args()
    secret = get_secrets().meta_app_secret
    if not secret:
        raise SystemExit("META_APP_SECRET isn't set (.env or the environment)")
    if args.kind == "inbound":
        kind = "image" if args.photo else "document" if args.pdf or args.file else "text"
        body = inbound_body(args.text, args.frm, kind, file=args.file, phone=not args.no_phone)
    else:
        if not args.message_id:
            raise SystemExit("status needs --message-id")
        body = status_body(args.message_id, args.status, args.frm)
    raw = json.dumps(body).encode()
    response = httpx.post(f"{args.webhook.rstrip('/')}/webhooks/meta", content=raw, timeout=10,
                          headers={"Content-Type": "application/json",
                                   "X-Hub-Signature-256": signature(raw, secret.get_secret_value())})
    print(response.status_code, response.text)


if __name__ == "__main__":
    main()
