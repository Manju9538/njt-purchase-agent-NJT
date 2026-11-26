"""NJT's ERP (Frappe), read only (26 Nov 2026): a look at what it holds, never part of the agent's pricing.

    uv run python -m purchase_agent.njt.erp --whoami

Credentials come from .env through get_secrets (ERP_URL, and ERP_API_KEY + ERP_API_SECRET, or ERP_USERNAME +
ERP_PASSWORD) and are never printed. A login uses Frappe's own session login, not NJT's custom login method, which
issues API keys and could replace keys other applications use. Only GET requests, besides logging in and out:
nothing is written, submitted or deleted.
"""

from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import quote

import httpx

from purchase_agent.config import get_secrets

LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Fold", "Heading", "Button"}  # no data in them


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

    def doctypes(self, text: str) -> list[dict]:
        """The record types whose name holds `text`, as far as this account may list them."""
        return self.get("/api/resource/DocType", {
            "fields": json.dumps(["name", "module", "istable", "issingle", "custom"]),
            "filters": json.dumps([["name", "like", f"%{text}%"]]), "limit_page_length": 200})["data"]

    def fields(self, doctype: str) -> list[dict]:
        """A record type's fields (name, type, label, options), its child tables' fields too."""
        docs = self.get("/api/method/frappe.desk.form.load.getdoctype", {"doctype": doctype})["docs"]
        return [{"doctype": d["name"], "fieldname": f.get("fieldname"), "fieldtype": f.get("fieldtype"),
                 "label": f.get("label"), "options": f.get("options")}
                for d in docs for f in d.get("fields") or [] if f.get("fieldtype") not in LAYOUT]

    def count(self, doctype: str) -> int | None:
        try:
            return self.get("/api/method/frappe.client.get_count", {"doctype": doctype})["message"]
        except ERPError:
            return None

    def records(self, doctype: str, fields: list[str] | None = None, limit: int = 5, filters: list | None = None,
                order_by: str | None = None) -> list[dict]:
        params = {"fields": json.dumps(fields or ["*"]), "limit_page_length": limit}
        if filters:
            params["filters"] = json.dumps(filters)
        if order_by:
            params["order_by"] = order_by
        return self.get(f"/api/resource/{quote(doctype)}", params)["data"]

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
    ap.add_argument("--find", nargs="+", metavar="WORD", help="record types whose name holds any of these words")
    ap.add_argument("--fields", nargs="+", metavar="DOCTYPE", help="a record type's fields, and how many records")
    ap.add_argument("--sample", metavar="DOCTYPE", help="a few records of a record type")
    ap.add_argument("--cols", help="the fields to show with --sample, comma-separated (default: every field)")
    ap.add_argument("--where", help="with --sample: Frappe filters as JSON, e.g. '[[\"item_code\", \"like\", \"%5490%\"]]'")
    ap.add_argument("--limit", type=int, default=5, help="with --sample: how many records (at most 20)")
    args = ap.parse_args()
    try:
        erp = ERP()
    except (ERPError, httpx.HTTPError) as e:
        raise SystemExit(f"ERP: {e}")
    try:
        if args.whoami:
            print(f"ERP: logged in to {get_secrets().erp_url} as {_masked(erp.whoami())}")
        for word in args.find or []:
            try:
                found = erp.doctypes(word)
                print(f"\n'{word}': {len(found)} record types")
                for d in found:
                    kind = "child table" if d.get("istable") else "single" if d.get("issingle") else "records"
                    print(f"  {d['name']}  [{d.get('module')}; {kind}{'; custom' if d.get('custom') else ''}]")
            except ERPError as e:
                print(f"\n'{word}': {e}")
        for doctype in args.fields or []:
            try:
                rows = erp.fields(doctype)
                print(f"\n{doctype}: {erp.count(doctype)} records; {len(rows)} fields")
                for f in rows:
                    where = "" if f["doctype"] == doctype else f"  (in child table {f['doctype']})"
                    print(f"  {f['fieldname']}: {f['fieldtype']}{' → ' + f['options'] if f['options'] else ''}"
                          f"  \"{f['label'] or ''}\"{where}")
            except ERPError as e:
                print(f"\n{doctype}: {e}")
        if args.sample:
            cols = [c.strip() for c in args.cols.split(",")] if args.cols else None
            rows = erp.records(args.sample, cols, min(args.limit, 20), json.loads(args.where) if args.where else None)
            print(f"\n{args.sample}: {len(rows)} records")
            for r in rows:
                print("  " + json.dumps(r, ensure_ascii=False, default=str))
    except (ERPError, httpx.HTTPError) as e:
        raise SystemExit(f"ERP: {e}")
    finally:
        erp.close()


if __name__ == "__main__":
    main()
