"""Target prices from NJT's ERP (DEC-195 to DEC-209).

The API inside NJT's ERP (api/agent_pricing.py, on the Item Wizard's own calculation) prices an offer by its
attributes. This module names the offer's attributes as the ERP does (njt/erp_map.py), asks the API, and puts the
ERP's As Is price in place of the engine's. The engine still prices everything else (DEC-196):
- a barebone (no RAM or no disk) and an offer whose model the trader hasn't named;
- a value the ERP lacks (a model, a processor, a RAM or storage row at 0 or missing): each such value becomes one
  row for NJT on Escalations (sync_gaps), however many offers wait on it, and closes once the ERP holds it;
- Grade A, until the API returns the ERP's Grade A price (DEC-198, DEC-233);
- anything, while the ERP doesn't answer (a warning on the Control tab).

`erp_pricing.source` is "engine" until it is switched to "erp" (once NJT has deployed the API and checked its prices).
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx

from purchase_agent.config import ROOT, Settings, get_secrets
from purchase_agent.njt import erp_map
from purchase_agent.njt.erp_map import ErpNames, ErpRequest, Problem
from purchase_agent.njt.pricing import PriceQuery, PriceResult, Target

METHOD = "/api/method/nj_p1_features.nj_p1_features.api.agent_pricing."
# the API's errors as the attribute they are about (the response names the value)
_REQUIRED = {"processor": erp_map.PROCESSOR, "ram": erp_map.RAM, "storage": erp_map.STORAGE, "model": erp_map.MODEL,
             "ram_ddr4_adjustment": erp_map.RAM}
_ISSUE = {"price_row_missing": "missing_in_erp", "price_missing_or_zero": "no_value",
          "model_price_missing_or_zero": "no_value"}


class ErpUnavailable(RuntimeError):
    """The ERP didn't answer, or answered something that isn't the API's shape."""


@dataclass
class ErpQuote:
    status: str  # "priced": the ERP's price; "engine": the engine prices it (reason says why)
    base_cost: float | None = None  # the ERP's As Is buy price, GST included (the target's quote)
    selling_price: float | None = None
    grade_a_cost: float | None = None  # the ERP's Grade A buy price, GST included at 18% (DEC-233); None: the engine's
    reason: str = ""
    problems: list[Problem] = field(default_factory=list)  # values NJT is asked to add (DEC-196)
    flags: list[str] = field(default_factory=list)
    request: ErpRequest | None = None


def holds(names: ErpNames | None, gap: dict) -> bool:
    """Does the ERP hold the value now, priced in its column?"""
    n = names.exists(gap["attribute"], gap["name"]) if names else None
    return bool(n and names.valued(gap["attribute"], n, gap["column"]))


_SHARED: ErpPricing | None = None


def shared(s: Settings) -> ErpPricing:
    """One per process: the ERP's names are read once an hour, not once a run."""
    global _SHARED
    if _SHARED is None or _SHARED.s is not s:
        _SHARED = ErpPricing(s)
    return _SHARED


def gap_key(p: Problem) -> str:
    """One row per value: a model by its core ("PROBOOK 440" and "ProBook 440" alike), anything else by its name."""
    name = (erp_map.model_parts(p.name)[0] or p.name) if p.attribute == erp_map.MODEL else p.name
    return f"{p.attribute}|{name.strip().lower()}|{p.column}"


def problem_words(p: Problem) -> str:
    column = "laptop" if p.column == "laptop_value" else "desktop"
    what = {"missing_in_erp": "isn't in the ERP", "no_value": f"has no {column} price in the ERP",
            "not_mapped": "has no ERP name the agent can match"}[p.issue]
    return f"{p.attribute} {p.name} {what}"


class ErpPricing:
    """The ERP's prices for offers; injectable backends, so the replay runs the same code on a snapshot."""

    def __init__(self, s: Settings, price_batch: Callable[[list[dict]], list[dict]] | None = None,
                 load_names: Callable[[], dict] | None = None) -> None:
        self.s = s
        self.cfg: dict[str, Any] = dict(getattr(s, "erp_pricing", None) or {})
        self._price_batch = price_batch or self._http_price
        self._load_names = load_names or self._http_names
        self._names: ErpNames | None = None
        self._names_at = 0.0
        self.unavailable: str | None = None  # the last failure, for the Control tab; None once the ERP answers
        self._lock = threading.Lock()
        self._answers: dict[str, ErpQuote] = {}  # the ERP's answer per request: a stock list asked in one call (DEC-197)

    @property
    def on(self) -> bool:
        return self.cfg.get("source") == "erp"

    # -- the API
    def _headers(self) -> dict[str, str]:
        key = get_secrets().erp_mcp_api_key
        if not key:
            raise ErpUnavailable("ERP_MCP_API_KEY isn't set")
        return {"X-Purchase-Agent-Key": key.get_secret_value(), "Accept": "application/json"}

    def _call(self, method: str, data: dict | None = None) -> Any:
        url = str(self.cfg.get("base_url", "")).rstrip("/") + METHOD + method
        try:
            with httpx.Client(timeout=float(self.cfg.get("timeout_seconds", 8))) as c:
                r = c.post(url, data=data or {}, headers=self._headers())
        except httpx.HTTPError as e:
            raise ErpUnavailable(f"the ERP didn't answer ({type(e).__name__})") from None
        if r.status_code != 200:
            raise ErpUnavailable(f"the ERP answered HTTP {r.status_code}")
        try:
            return r.json()["message"]
        except (ValueError, KeyError, TypeError):
            raise ErpUnavailable("the ERP's answer isn't the API's") from None

    def _http_names(self) -> dict:
        return self._call("pricing_values")

    def _http_price(self, payloads: list[dict]) -> list[dict]:
        out: list[dict] = []
        step = int(self.cfg.get("max_offers", 500))
        for i in range(0, len(payloads), step):
            got = self._call("price_offers", {"offers": json.dumps(payloads[i:i + step])})
            results = got.get("results") if isinstance(got, dict) else None
            if not isinstance(results, list) or len(results) != len(payloads[i:i + step]):
                raise ErpUnavailable("the ERP's answer isn't the API's")
            out += results
        return out

    # -- the ERP's names, refreshed every erp_pricing.refresh_minutes, kept on disk for a restart
    def _cache_path(self) -> Path:
        return ROOT / str(self.cfg.get("names_cache", "data/processed/erp_names.json"))

    def names(self) -> ErpNames | None:
        with self._lock:
            fresh = time.monotonic() - self._names_at < float(self.cfg.get("refresh_minutes", 60)) * 60
            if self._names is not None and fresh:
                return self._names
            try:
                got = self._load_names()
                self._names, self._names_at = ErpNames.from_api(got), time.monotonic()
                self.unavailable = None
                try:
                    path = self._cache_path()
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(got), encoding="utf-8")
                except OSError:
                    pass
            except ErpUnavailable as e:
                self.unavailable = str(e)
                self._names_at = time.monotonic()  # tried: not again until the next refresh
                if self._names is None and self._cache_path().exists():
                    try:
                        self._names = ErpNames.from_api(json.loads(self._cache_path().read_text(encoding="utf-8")))
                    except (OSError, ValueError, KeyError):
                        self._names = None
            return self._names

    # -- quotes
    def quote_many(self, queries: list[PriceQuery]) -> list[ErpQuote]:
        """Each offer's ERP price, or why the engine prices it. A stock list's offers go in one call."""
        names = self.names()
        if names is None:
            return [ErpQuote("engine", reason=f"the ERP's names aren't available ({self.unavailable})",
                             flags=["erp_unavailable"]) for _ in queries]
        reqs = [erp_map.map_offer(q, names, self.s.pricing) for q in queries]
        out: list[ErpQuote | None] = [None] * len(reqs)
        send = []
        for i, r in enumerate(reqs):
            if r.engine_only == "barebone":
                out[i] = ErpQuote("engine", reason="a barebone: priced on our engine", flags=r.flags, request=r)
            elif r.problems:
                out[i] = ErpQuote("engine", reason="; ".join(problem_words(p) for p in r.problems),
                                  problems=r.problems, flags=r.flags + ["erp_value_missing"], request=r)
            elif r.missing:
                why = "no model named" if r.missing == ["model"] else "not given yet: " + ", ".join(r.missing)
                out[i] = ErpQuote("engine", reason=why, flags=r.flags, request=r)
            else:
                send.append(i)
        if send:
            unique = list(dict.fromkeys(_key(reqs[i]) for i in send))  # the same config asked once
            payloads = {k: next(reqs[i].payload() for i in send if _key(reqs[i]) == k) for k in unique}
            try:
                got = self._price_batch([{**payloads[k], "ref": str(n)} for n, k in enumerate(unique)])
                answer = dict(zip(unique, got))
                self.unavailable = None
            except ErpUnavailable as e:
                self.unavailable = str(e)
                answer = None
            for i in send:
                r = reqs[i]
                if answer is None:
                    out[i] = ErpQuote("engine", reason=f"the ERP didn't price it: {self.unavailable}",
                                      flags=r.flags + ["erp_unavailable"], request=r)
                    continue
                res = answer[_key(r)] or {}
                if res.get("status") == "success" and (res.get("base_cost") or 0) > 0:
                    grade_a = res.get("grade_a_cost") or 0  # DEC-233: once the API gives it, and not switched off
                    out[i] = ErpQuote("priced", base_cost=float(res["base_cost"]),
                                      selling_price=res.get("selling_price"), flags=r.flags + ["erp_priced"], request=r,
                                      grade_a_cost=float(grade_a) if grade_a > 0 and self.cfg.get("grade_a", True) else None)
                else:  # the names said it would price: the ERP changed since, or says why not
                    probs = [p for e in res.get("errors") or [] if (p := _problem(e, r))]
                    words = "; ".join(problem_words(p) for p in probs) or ", ".join(
                        str(e.get("issue")) for e in res.get("errors") or []) or "no price"
                    out[i] = ErpQuote("engine", reason=words, problems=probs,
                                      flags=r.flags + ["erp_value_missing"], request=r)
        for i in send:
            if out[i] is not None and "erp_unavailable" not in out[i].flags:
                if len(self._answers) > 5000:
                    self._answers.clear()
                self._answers[_key(reqs[i])] = out[i]
        return [q for q in out if q is not None]

    def prefetch(self, queries: list[PriceQuery]) -> None:
        """A stock list's rows asked in one call (DEC-197); each row's quote() then finds its answer."""
        if self.on and queries:
            self.quote_many(queries)

    def quote(self, q: PriceQuery) -> ErpQuote:
        names = self.names()
        if names is not None:
            req = erp_map.map_offer(q, names, self.s.pricing)
            if req.priceable and (hit := self._answers.get(_key(req))) is not None:
                return hit
        return self.quote_many([q])[0]


def _key(req: ErpRequest) -> str:
    return json.dumps(req.payload(), sort_keys=True)


def _problem(error: dict, req: ErpRequest) -> Problem | None:
    attribute = _REQUIRED.get(str(error.get("required") or ""))
    issue = _ISSUE.get(str(error.get("issue") or ""))
    if not attribute or not issue:
        return None
    return Problem(attribute, str(error.get("value") or req.model or "?"), issue, req.column)


def _target(grade: str, quote_inr: float, cash_factor: float, selling_price: float | None, cfg) -> Target:
    """One of the ERP's prices as a target: the cash target is the quote ÷ the grade's cash factor."""
    cash = quote_inr / cash_factor if cfg.target_includes_gst else quote_inr
    return Target(grade=grade, sp_config="erp", base_sp=float(selling_price or 0), k=0.0, c=0.0, base_cp=quote_inr,
                  cp_adj=0.0, cp=quote_inr, std_ram=0.0, std_ssd=0.0, processor_value=0.0, ram_value=0.0,
                  storage_value=0.0, quote_inr=quote_inr, cash_target_inr=cash, at_floor=False)


def apply(priced: PriceResult, quote: ErpQuote, s: Settings) -> PriceResult:
    """The engine's result with the ERP's As Is price in place of its own (DEC-195), and the ERP's Grade A price in
    place of the engine's once the API gives one (DEC-233); until then Grade A stays the engine's (DEC-198). The cash
    target: As Is ÷ pricing.cash_gst_factor (1.09, DEC-054); Grade A ÷ erp_pricing.grade_a_cash_factor (1.18: GST at
    18%, NJT 2 Dec)."""
    cfg = s.pricing
    as_is = _target("ERP As Is", float(quote.base_cost or 0), cfg.cash_gst_factor, quote.selling_price, cfg)
    if quote.grade_a_cost:
        factor = float((getattr(s, "erp_pricing", None) or {}).get("grade_a_cash_factor", 1.18))
        targets = {"grade_a": _target("ERP Grade A", quote.grade_a_cost, factor, quote.selling_price, cfg), "as_is": as_is}
    else:
        targets = {**({"grade_a": priced.targets["grade_a"]} if "grade_a" in priced.targets else {}), "as_is": as_is}
    flags = (priced.flags if priced.status == "priced" else []) + quote.flags  # an engine that couldn't price: its flags go
    if "grade_a" in targets and not quote.grade_a_cost:
        flags.append("grade_a_from_engine")
    return priced.model_copy(update={"status": "priced", "targets": targets, "missing_fields": [], "reason": None,
                                     "flags": list(dict.fromkeys(flags))})


# -- one row for NJT per value the ERP lacks (DEC-196)
def _next_step(p: Problem, done: bool) -> str:
    column = "laptop" if p.column == "laptop_value" else "desktop"
    if done:
        return "Nothing: the agent prices it from the ERP now"
    if p.issue == "not_mapped":  # e.g. a newer processor the agent's reading has no name for (Core Ultra)
        return "A processor the agent can't name in the ERP: if NJT buys it, add it to the ERP and tell Vero its name"
    if p.attribute == erp_map.MODEL and p.issue == "missing_in_erp":  # the trader's own words, maybe misspelt
        return (f"As the trader wrote it: if NJT buys this model, add it to the ERP's MODEL with a {column} price; "
                f"if the ERP has it under another name, tell Vero")
    return f"Add the {column} price for \"{p.name}\" under {p.attribute} in the ERP"


def gap_rows(gaps: list[dict]) -> list[dict]:
    """Escalations rows for the values the ERP lacks, keyed by the value (not by an offer): how many offers waited on
    it, and, once the ERP holds it (closed_at), that it is done."""
    rows = []
    for g in gaps:
        p = Problem(g["attribute"], g["name"], g["issue"], g["column"])
        done = bool(g.get("closed_at"))
        offers = len(g.get("offers") or [])
        summary = (f"{problem_words(p)}: {offers} offer{'s' if offers != 1 else ''} priced on our engine meanwhile, "
                   f"the latest on {g['last_seen'][:10]}")
        rows.append({
            "offer_id": f"erp-gap:{g['key']}", "date": g["first_seen"][:10], "trader": "NJT's ERP",
            "reason": "ERP value missing", "summary": ("Added in the ERP: " if done else "") + summary,
            "media_link": "",
            "suggested_next_step": _next_step(p, done),
            "channel": "",
        })
    return rows
