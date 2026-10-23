"""A local stand-in for Infobip (Phase I, DEC-039), so the whole live path runs before NJT's account exists.

    uv run uvicorn purchase_agent.core.channel.fake_infobip:app --port 8100     # the fake API
    uv run python -m purchase_agent.core.channel.fake_infobip inbound --text "..." [--photo | --pdf | --file NAME]
    uv run python -m purchase_agent.core.channel.fake_infobip echo --text "..."
    uv run python -m purchase_agent.core.channel.fake_infobip delivery --message-id ID [--status DELIVERED]

The API side answers the endpoints the adapter uses, in the shapes of Infobip's OpenAPI specification:
sending text and templates (each send is appended to data/out/fake_infobip_sent.jsonl, nothing leaves the
machine) and downloading inbound media (a small invented image or empty PDF, or an invented stock list from
eval/synthetic/lots/). The command side POSTs invented webhook bodies to our endpoint, as Infobip would. Every
number and text here is invented.
"""

from __future__ import annotations

import argparse
import base64
import json
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, HTTPException, Request, Response

from purchase_agent.config import ROOT, get_secrets, get_settings

SENT = ROOT / "data" / "out" / "fake_infobip_sent.jsonl"
TRADER = "919811111111"  # an invented trader number
LOTS = ROOT / "eval" / "synthetic" / "lots"  # invented stock lists (B4)
TYPES = {".pdf": "application/pdf", ".csv": "text/csv", ".xls": "application/vnd.ms-excel",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
# a 1x1 PNG and a one-page PDF, enough to store and link
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

app = FastAPI(title="fake Infobip", docs_url=None, redoc_url=None, openapi_url=None)


def _auth(request: Request) -> None:
    if not request.headers.get("authorization", "").startswith("App "):
        raise HTTPException(status_code=401, detail="Authorization: App <key> expected")


def _sent(kind: str, body: dict) -> str:
    message_id = body.get("messageId") or str(uuid.uuid4())  # Infobip keeps a messageId the request gives
    SENT.parent.mkdir(parents=True, exist_ok=True)
    with SENT.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), "kind": kind, "messageId": message_id, "body": body}) + "\n")
    return message_id


def _pending() -> dict:
    return {"groupId": 1, "groupName": "PENDING", "id": 7, "name": "PENDING_ENROUTE",
            "description": "Message sent to next instance"}


@app.post("/whatsapp/1/message/text")
async def send_text(request: Request) -> dict:
    _auth(request)
    body = await request.json()
    return {"to": body["to"], "messageCount": 1, "messageId": _sent("text", body), "status": _pending()}


@app.post("/whatsapp/1/message/template")
async def send_template(request: Request) -> dict:
    _auth(request)
    body = await request.json()
    return {"messages": [{"to": m["to"], "messageCount": 1, "messageId": _sent("template", m), "status": _pending()}
                         for m in body["messages"]], "bulkId": str(uuid.uuid4())}


@app.get("/whatsapp/1/senders/{sender}/media/{media_id}")
def media(sender: str, media_id: str, request: Request) -> Response:
    _auth(request)
    if media_id.startswith("file-"):  # file-<id>-<name>: that invented list
        path = LOTS / media_id.split("-", 2)[2]
        if path.parent != LOTS or not path.is_file():
            raise HTTPException(status_code=404, detail="no such media")
        return Response(path.read_bytes(), media_type=TYPES.get(path.suffix.lower(), "application/octet-stream"))
    if media_id.startswith("pdf-"):
        return Response(PDF, media_type="application/pdf")
    return Response(PNG, media_type="image/png")


# --- the webhook side: invented events, as Infobip would POST them -------------------------------------

def _now(at: datetime | None = None) -> str:
    return (at or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")  # Infobip's style


def inbound_body(text: str, frm: str = TRADER, kind: str = "TEXT", name: str = "Invented Trader",
                 at: datetime | None = None, reply_to: str | None = None, file: str | None = None) -> dict:
    """file: a DOCUMENT that is one of the invented lists in eval/synthetic/lots/ (by name); else the empty PDF."""
    s = get_settings().channel["infobip"]
    message: dict = {"type": kind, **({"context": {"id": reply_to}} if reply_to else {})}
    if kind == "TEXT":
        message["text"] = text
    else:
        media_id = (f"file-{uuid.uuid4().hex[:8]}-{file}" if file
                    else f"{'pdf' if kind == 'DOCUMENT' else 'img'}-{uuid.uuid4().hex[:8]}")
        message["url"] = f"{get_settings().channel['fake_base_url'].rstrip('/')}/whatsapp/1/senders/{s['sender']}/media/{media_id}"
        if text:
            message["caption"] = text
    return {"results": [{"from": frm, "to": s["sender"], "integrationType": "WHATSAPP", "receivedAt": _now(at),
                         "messageId": f"wamid.fake-{uuid.uuid4().hex}", "pairedMessageId": None,
                         "callbackData": None, "message": message, "contact": {"name": name},
                         "price": {"pricePerMessage": 0, "currency": "INR"}}],
            "messageCount": 1, "pendingMessageCount": 0}


def echo_body(text: str, to: str = TRADER) -> dict:
    """A guess at the undocumented BUSINESS_APP_MESSAGE_ECHO body, shaped like an inbound message."""
    s = get_settings().channel["infobip"]
    return {"results": [{"from": s["sender"], "to": to, "integrationType": "WHATSAPP", "sentAt": _now(),
                         "messageId": f"wamid.fake-echo-{uuid.uuid4().hex}", "message": {"type": "TEXT", "text": text}}]}


def delivery_body(message_id: str, status: str = "DELIVERED", to: str = TRADER) -> dict:
    return {"results": [{"messageId": message_id, "to": to, "sentAt": _now(), "doneAt": _now(), "messageCount": 1,
                         "status": {"groupId": 3, "groupName": status, "id": 5, "name": f"{status}_TO_HANDSET"},
                         "error": {"groupId": 0, "groupName": "OK", "id": 0, "name": "NO_ERROR", "permanent": False}}]}


def main() -> None:
    ap = argparse.ArgumentParser(description="POST invented Infobip webhook events to our endpoint.")
    ap.add_argument("kind", choices=["inbound", "echo", "delivery"])
    ap.add_argument("--text", default="")
    ap.add_argument("--photo", action="store_true", help="an image (the text becomes its caption)")
    ap.add_argument("--pdf", action="store_true", help="an empty PDF document (the text becomes its caption)")
    ap.add_argument("--file", help="an invented list from eval/synthetic/lots/, by name (the text becomes its caption)")
    ap.add_argument("--from", dest="frm", default=TRADER, help="the trader's number (invented)")
    ap.add_argument("--message-id", help="delivery: the id our send got back")
    ap.add_argument("--status", default="DELIVERED")
    ap.add_argument("--webhook", default="http://127.0.0.1:8000", help="our endpoint's base URL")
    args = ap.parse_args()
    secret = get_secrets().webhook_secret  # .env or the environment, as the webhook reads it
    if not secret:
        raise SystemExit("WEBHOOK_SECRET isn't set (.env or the environment)")
    if args.kind == "inbound":
        kind = "IMAGE" if args.photo else "DOCUMENT" if args.pdf or args.file else "TEXT"
        body = inbound_body(args.text, args.frm, kind, file=args.file)
    elif args.kind == "echo":
        body = echo_body(args.text, args.frm)
    else:
        if not args.message_id:
            raise SystemExit("delivery needs --message-id")
        body = delivery_body(args.message_id, args.status, args.frm)
    response = httpx.post(f"{args.webhook.rstrip('/')}/webhooks/infobip/{args.kind}", json=body, timeout=10,
                          auth=("infobip", secret.get_secret_value()))
    print(response.status_code, response.text)


if __name__ == "__main__":
    main()
