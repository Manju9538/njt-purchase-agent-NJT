"""Where Meta sends the purchase number's webhooks (DEC-126).

    uv run python -m purchase_agent.webhook.subscriptions show                  # read only
    uv run python -m purchase_agent.webhook.subscriptions set --url https://<address>
    uv run python -m purchase_agent.webhook.subscriptions clear

The app's own callback URL and the fields it receives (messages, smb_message_echoes, account_update) are set once in
the app's dashboard (WhatsApp > Configuration): Meta doesn't take WhatsApp webhooks through its subscriptions API
(graph-api/reference/application/subscriptions, checked 16 Nov 2026). `show` reads them with the app's own token
(channel.meta.app_id and META_APP_SECRET).

`set` gives the purchase number an alternate callback URL, <url>/webhooks/meta, ahead of the app's
(webhooks/override, checked 16 Nov 2026: POST /{phone-number-id} with webhook_configuration.override_callback_uri and
the verify token; the number's URL first, then the account's, then the app's). Meta checks the address with the verify
token at once, so the agent must already be answering there. `clear` removes it, and the app's URL applies again.
Only while one agent runs: Meta sends the number's messages to one address.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from purchase_agent.config import get_secrets, get_settings


def _graph() -> tuple[str, dict]:
    m = get_settings().channel["meta"]
    return f"{m['graph_url'].rstrip('/')}/{m['api_version']}", m


def _answer(response: httpx.Response) -> dict:
    data = response.json() if response.content else {}
    if response.status_code >= 400:
        error = data.get("error") or {}
        raise SystemExit(f"Meta refused it ({response.status_code}): {error.get('error_user_msg') or error.get('message')}")
    return data


def show() -> list[str]:
    base, m = _graph()
    s = get_secrets()
    lines = []
    if s.meta_app_secret and m.get("app_id"):
        app_token = f"{m['app_id']}|{s.meta_app_secret.get_secret_value()}"
        subs = _answer(httpx.get(f"{base}/{m['app_id']}/subscriptions", params={"access_token": app_token}, timeout=30))
        for sub in subs.get("data") or []:
            if sub.get("object") == "whatsapp_business_account":
                fields = sorted(f["name"] for f in sub.get("fields") or [])
                lines.append(f"app: {sub.get('callback_url')} ({'active' if sub.get('active') else 'not active'}); "
                             f"fields: {', '.join(fields) or 'none'}")
                missing = {"messages", "smb_message_echoes"} - set(fields)
                if missing:
                    lines.append(f"  missing: {', '.join(sorted(missing))} (subscribe in the app's dashboard)")
        if not lines:
            lines.append("app: no WhatsApp webhook set (the app's dashboard, WhatsApp > Configuration)")
    else:
        lines.append("app: not read (channel.meta.app_id and META_APP_SECRET are needed)")
    if not s.meta_access_token:
        raise SystemExit("META_ACCESS_TOKEN isn't set")
    headers = {"Authorization": f"Bearer {s.meta_access_token.get_secret_value()}"}
    number = _answer(httpx.get(f"{base}/{m['phone_number_id']}", params={"fields": "webhook_configuration"},
                               headers=headers, timeout=30))
    conf = number.get("webhook_configuration") or {}
    in_effect = conf.get("phone_number") or conf.get("whatsapp_business_account") or conf.get("application")
    lines.append(f"number: {conf.get('phone_number') or 'no URL of its own'}; Meta sends to: {in_effect or 'nowhere'}")
    return lines


def set_url(url: str) -> str:
    base, m = _graph()
    s = get_secrets()
    if not (s.meta_access_token and s.meta_verify_token):
        raise SystemExit("META_ACCESS_TOKEN and META_VERIFY_TOKEN are needed")
    callback = "" if not url else f"{url.rstrip('/')}/webhooks/meta"
    config = {"override_callback_uri": callback, **({"verify_token": s.meta_verify_token.get_secret_value()} if callback else {})}
    _answer(httpx.post(f"{base}/{m['phone_number_id']}", json={"webhook_configuration": config}, timeout=30,
                       headers={"Authorization": f"Bearer {s.meta_access_token.get_secret_value()}"}))
    return f"number: {callback}" if callback else "number: its own URL removed (the app's applies)"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Where Meta sends the purchase number's webhooks.")
    ap.add_argument("action", choices=["show", "set", "clear"])
    ap.add_argument("--url", help="set: the agent's public address (https://...), without /webhooks/meta")
    args = ap.parse_args()
    if args.action == "show":
        print("\n".join(show()))
    elif args.action == "set":
        if not (args.url or "").startswith("https://"):
            raise SystemExit("set needs --url https://<address>")
        print(set_url(args.url))
    else:
        print(set_url(""))


if __name__ == "__main__":
    main()
