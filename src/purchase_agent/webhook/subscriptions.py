"""This agent's webhook subscriptions on the Infobip account (DEC-039, DEC-057), through Infobip's Subscriptions API
(OpenAPI 3.254.0; the API key needs the subscriptions:manage scope).

    uv run python -m purchase_agent.webhook.subscriptions list
    uv run python -m purchase_agent.webhook.subscriptions set --url https://<public address> [--kinds inbound,delivery,seen]
    uv run python -m purchase_agent.webhook.subscriptions remove

Ours are one per kind, each with its own notification profile pointing at /webhooks/infobip/<kind>, and HTTP Basic
authentication (user "infobip", password WEBHOOK_SECRET from .env, as webhook/app.py expects). They sit in a group of
their own, so whatever else is on the account keeps its events ("Subscriptions with different group IDs for the same
event will each receive the event independently"), and they cover the business number only (resources). Only ids
starting with PREFIX are ever created, changed or deleted: nothing else on the account is touched. `list` reads only.
Prints ids, events and counts; never a message.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from purchase_agent.config import get_secrets, get_settings
from purchase_agent.core.channel.base import KINDS

PREFIX = "purchase-agent"
CHANNEL = "WHATSAPP"
EVENTS = {"inbound": "INBOUND_MESSAGE", "echo": "BUSINESS_APP_MESSAGE_ECHO", "delivery": "DELIVERY", "seen": "SEEN"}


def _client() -> tuple[httpx.Client, str]:
    s, key = get_settings(), get_secrets().infobip_api_key
    if not key:
        raise SystemExit("INFOBIP_API_KEY isn't set in .env")
    c = s.channel["infobip"]
    return httpx.Client(base_url=c["base_url"], timeout=30, headers={"Authorization": f"App {key.get_secret_value()}",
                                                                      "Accept": "application/json"}), c["sender"]


def _mask(number: str) -> str:
    return f"…{number[-4:]}" if number.isdigit() and len(number) > 4 else number


def subscriptions(http: httpx.Client) -> list[dict]:
    out, page = [], 0
    while True:
        r = http.get(f"/subscriptions/1/subscription/{CHANNEL}", params={"page": page, "size": 100})
        r.raise_for_status()
        body = r.json()
        out += body.get("results") or []
        paging = body.get("paging") or {}
        page += 1
        if page >= paging.get("totalPages", 1):
            return out


def show(http: httpx.Client, sender: str) -> None:
    subs = subscriptions(http)
    print(f"{len(subs)} {CHANNEL} subscriptions on the account")
    for x in subs:
        resources = x.get("resources") or []
        scope = ("every number" if not resources else
                 ("this number" + (f" and {len(resources) - 1} more" if len(resources) > 1 else "")) if sender in resources
                 else f"{len(resources)} other numbers ({', '.join(_mask(r) for r in resources[:3])})")
        events = ", ".join(e.get("event", str(e)) if isinstance(e, dict) else str(e) for e in x.get("events") or [])
        print(f"  {'OURS ' if x.get('subscriptionId', '').startswith(PREFIX) else 'other'} {x.get('subscriptionId')} | "
              f"group {x.get('subscriptionGroupId') or '-'} | {events} | {scope} | profile {(x.get('profile') or {}).get('profileId')}"
              + (" | keywords" if x.get("keywords") else "") + (" | criteria" if x.get("criteria") else ""))


def remove(http: httpx.Client) -> None:
    """Ours only: subscriptions, then their profiles and security settings."""
    for kind in KINDS:
        for path in (f"/subscriptions/1/subscription/{CHANNEL}/{PREFIX}-{kind}", f"/subscriptions/1/profiles/{PREFIX}-{kind}",
                     f"/subscriptions/1/security/{PREFIX}-{kind}"):
            r = http.delete(path)
            if r.status_code not in (200, 204, 404):
                r.raise_for_status()
            if r.status_code in (200, 204):
                print(f"  removed {path.removeprefix('/subscriptions/1/')}")


def create(http: httpx.Client, sender: str, url: str, kinds: list[str]) -> None:
    secret = get_secrets().webhook_secret
    if not secret:
        raise SystemExit("WEBHOOK_SECRET isn't set in .env: the webhook would refuse every call")
    for kind in kinds:
        body = {"subscriptionId": f"{PREFIX}-{kind}", "name": f"Purchase agent: {kind}", "subscriptionGroupId": PREFIX,
                "events": [EVENTS[kind]], "resources": [sender],
                "profile": {"profileId": f"{PREFIX}-{kind}",
                            "webhook": {"notifyUrl": f"{url.rstrip('/')}/webhooks/infobip/{kind}"},
                            "security": {"authId": f"{PREFIX}-{kind}", "type": "BASIC",
                                         "credentials": {"username": "infobip", "password": secret.get_secret_value()}}}}
        r = http.post(f"/subscriptions/1/subscription/{CHANNEL}", json=body)
        if r.is_error:  # Infobip's own error text names the field; it holds no message
            raise SystemExit(f"{kind}: Infobip refused it ({r.status_code}): {r.text[:300]}")
        print(f"  {kind}: {EVENTS[kind]} for {_mask(sender)} → {url.rstrip('/')}/webhooks/infobip/{kind}")


def point(url: str, kinds: tuple[str, ...] = KINDS) -> None:
    """Our subscriptions at this address, replacing the old ones (a quick tunnel's address changes every run)."""
    http, sender = _client()
    remove(http)
    create(http, sender, url, list(kinds))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="This agent's Infobip webhook subscriptions.")
    ap.add_argument("action", choices=["list", "set", "remove"])
    ap.add_argument("--url", help="set: the public HTTPS address the tunnel gives (no path)")
    ap.add_argument("--kinds", default="inbound,delivery,seen",
                    help="set: which events (inbound, echo, delivery, seen); echo once the number has coexistence")
    args = ap.parse_args()
    http, sender = _client()
    if args.action == "list":
        show(http, sender)
        return
    if args.action == "set":
        kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
        if not args.url or not args.url.startswith("https://") or set(kinds) - set(EVENTS):
            raise SystemExit("set needs --url https://... and --kinds from inbound, echo, delivery, seen")
    remove(http)  # set replaces ours: an address that changed (a quick tunnel) is simply set again
    if args.action == "set":
        create(http, sender, args.url, kinds)
    show(http, sender)


if __name__ == "__main__":
    main()
