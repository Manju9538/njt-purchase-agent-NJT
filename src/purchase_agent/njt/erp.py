"""NJT's ERP (Frappe), read only (26 Nov 2026): a look at what it holds, never part of the agent's pricing.

    uv run python -m purchase_agent.njt.erp --whoami

Credentials come from .env through get_secrets (ERP_URL, and ERP_API_KEY + ERP_API_SECRET, or ERP_USERNAME +
ERP_PASSWORD) and are never printed. A login uses Frappe's own session login, not NJT's custom login method, which
issues API keys and could replace keys other applications use. Only GET requests, besides logging in and out:
nothing is written, submitted or deleted.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from purchase_agent.config import get_secrets


class ERPError(RuntimeError):
    pass


class ERP:
    def __init__(self, timeout: float = 20.0) -> None:
        s = get_secrets()
        if not s.erp_url:
            raise ERPError("ERP_URL isn't set in .env")
        self.client = httpx.Client(base_url=s.erp_url.rstrip("/"), timeout=timeout, follow_redirects=False)
        self.session = False
        if s.erp_api_key and s.erp_api_secret:
            self.client.headers["Authorization"] = (f"token {s.erp_api_key.get_secret_value()}:"
                                                    f"{s.erp_api_secret.get_secret_value()}")
        elif s.erp_username and s.erp_password:
            r = self.client.post("/api/method/login", data={"usr": s.erp_username.get_secret_value(),
                                                            "pwd": s.erp_password.get_secret_value()})
            if r.status_code != 200:
                raise ERPError(f"the ERP refused the login (HTTP {r.status_code})")
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if "verification" in body or body.get("message") not in ("Logged In", "No App"):
                raise ERPError("the login needs a further step (two-factor or a password change): finish it in the browser")
            self.session = True
        else:
            raise ERPError("no ERP credentials in .env (ERP_API_KEY + ERP_API_SECRET, or ERP_USERNAME + ERP_PASSWORD)")

    def get(self, path: str, params: dict | None = None) -> dict:
        r = self.client.get(path, params=params)
        if r.status_code in (401, 403):
            raise ERPError(f"not permitted (HTTP {r.status_code}): {path}")
        if r.status_code != 200:
            raise ERPError(f"HTTP {r.status_code}: {path}")
        return r.json()

    def whoami(self) -> str:
        return self.get("/api/method/frappe.auth.get_logged_user")["message"]

    def close(self) -> None:
        if self.session:
            self.client.post("/api/method/logout")  # ends this session only
        self.client.close()


def _masked(user: str) -> str:
    name, _, domain = user.partition("@")
    return f"{name[:2]}***@{domain}" if domain else f"{user[:2]}***"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="NJT's ERP, read only.")
    ap.add_argument("--whoami", action="store_true", help="log in and say who as (the login checked, nothing read)")
    args = ap.parse_args()
    try:
        erp = ERP()
    except (ERPError, httpx.HTTPError) as e:
        raise SystemExit(f"ERP: {e}")
    try:
        if args.whoami:
            print(f"ERP: logged in to {get_secrets().erp_url} as {_masked(erp.whoami())}")
    except (ERPError, httpx.HTTPError) as e:
        raise SystemExit(f"ERP: {e}")
    finally:
        erp.close()


if __name__ == "__main__":
    main()
