"""The live inbound endpoint (spec §11): keep each webhook body as received, answer at once, and leave the work
to the jobs (`purchase_agent.jobs`), so a slow LLM call never makes the provider retry.

    uv run uvicorn purchase_agent.webhook.app:app --port 8000

The provider calls POST /webhooks/<provider>/<kind>, one URL per kind (inbound, echo, delivery, seen), with
HTTP Basic authentication: user "infobip", password WEBHOOK_SECRET from .env. Infobip's subscriptions offer
Basic, HMAC or OAuth 2.0 per notification profile (docs: subscriptions/manage/authentication-settings); Basic
keeps the secret out of URLs and access logs. Without WEBHOOK_SECRET every call is refused. Every body is kept,
even one that isn't JSON: the job gives it a record (coverage). A redelivered body is kept once. /health is for
the server's monitoring (DEC-040).
"""

from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from hmac import compare_digest

from fastapi import FastAPI, HTTPException, Request

from purchase_agent.config import ROOT, get_secrets, get_settings
from purchase_agent.core.channel.base import KINDS
from purchase_agent.core.store import Store

PROVIDERS = ("infobip",)
USER = b"infobip"

app = FastAPI(title="purchase agent webhook", docs_url=None, redoc_url=None, openapi_url=None)


@lru_cache(maxsize=1)
def _store() -> Store:
    return Store(ROOT / get_settings().channel["webhook_db"])


def _authorised(header: str | None) -> bool:
    secret = get_secrets().webhook_secret
    if not secret or not header or not header.startswith("Basic "):
        return False
    try:
        user, _, password = base64.b64decode(header[6:], validate=True).partition(b":")
    except (binascii.Error, ValueError):
        return False
    return compare_digest(user, USER) & compare_digest(password, secret.get_secret_value().encode())


@app.post("/webhooks/{provider}/{kind}")
async def receive(provider: str, kind: str, request: Request) -> dict:
    if provider not in PROVIDERS or kind not in KINDS:
        raise HTTPException(status_code=404)
    if not _authorised(request.headers.get("authorization")):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})
    body = (await request.body()).decode("utf-8", errors="replace")
    new = _store().add_event(provider, kind, body)
    return {"ok": True, "duplicate": not new}


@app.get("/health")
async def health() -> dict:  # async like receive(): both run on the event loop, one thread for the store
    return {"ok": True, "pending_events": _store().count_pending()}
