"""Score extraction against the human labels (spec §15, docs/GOLD_SET_GUIDE.md).

    uv run python -m eval.run_eval --split dev        # holdout only once, at C1's end
    uv run python -m eval.run_eval --gold eval/synthetic/labels --chat eval/synthetic/chats \
        --staff "Ravi (NJT Purchase)" --demand eval/synthetic/to_purchase.csv --name synthetic
    uv run python -m eval.run_eval --gold gold/dev --chat data/raw/whatsapp --chat data/raw/chats_media \
        --model gpt-6-luna --effort medium --workers 4 --name dev_luna_medium     # compare a model and effort

Each labelled message is read again from the exports (by message_id) and run through the pipeline as
pipeline.py runs it, with the same context, so the LLM cache answers and a re-run costs nothing. The
gold items go through the same normaliser, demand matcher, engine and outcome rules, so outcome
agreement compares like with like. Blank means "not stated" (the guide's one rule): a value the
labels leave blank counts as wrong when extraction fills it in.

Writes aggregates to docs/reports/eval_<name>.md and every difference to
data/out/eval_<name>_differences.csv (gitignored: it holds real values). Any run that scores holdout
messages (--split holdout or all) is recorded in the gold folder; a second one needs --again.
Latency is the API call's own time, kept with the cache entry (calls cached before 16 Oct have none).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import statistics
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from purchase_agent.config import ROOT, LLMConfig, get_secrets, get_settings
from purchase_agent.core.llm import LLM
from purchase_agent.core.whatsapp_export import chat_files, parse_file
from purchase_agent.njt import sources
from purchase_agent.njt.decide import ESCALATIONS
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.extract import PROMPT_VERSION, ExtractedItem, extract
from purchase_agent.njt.normalise import parse_price
from purchase_agent.njt.pricing import PriceTemplate
from purchase_agent.njt.vocabulary import CORE_M_TIERS, INTEL_TIERS, RYZEN_TIERS, clean, model_key
from purchase_agent.pipeline import Pipeline, context

GUIDE_BRANDS = {"dell", "hp", "lenovo", "apple", "asus", "acer"}  # any other brand is "other"
CONFIG_FIELDS = ("brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb", "screen_in", "condition")
OTHER_FIELDS = ("device_type", "ram_type", "storage_type", "touch", "gpu", "working", "gst_terms", "qty",
                "price", "price_kind")
MATCH_KEYS = ("brand", "model", "cpu_tier", "cpu_gen", "ram_gb", "storage_gb", "price")


def _blank(v: str | None) -> str | None:
    return (v or "").strip() or None


def _num(v: str | None) -> float | None:
    v = (_blank(v) or "").replace(",", "")
    return float(v) if v else None


def _gold_gpu_gb(label: str | None) -> int | None:
    """A labelled graphics card ("MX250 2GB", "no graphics") as GB, 0 = none: the labels are words (DEC-076)."""
    text = (_blank(label) or "").lower()
    if not text:
        return None
    if re.search(r"\b(integrated|no|none|without|nahi|not available)\b", text):
        return 0
    m = re.search(r"(\d+)\s*gb", text)
    return int(m[1]) if m else None


def gold_item(row: dict) -> ExtractedItem:
    """A gold_items.csv row as the extractor would have returned it: blank stays null."""
    tier = _blank(row["cpu_tier"])
    vendor = ("intel" if tier in INTEL_TIERS | CORE_M_TIERS | {"pentium", "celeron"} else
              "amd" if tier in RYZEN_TIERS else "other" if tier else None)
    price, qty, gen = _num(row["price_inr"]), _num(row["qty"]), _num(row["cpu_gen"])
    return ExtractedItem(
        item_index=int(_num(row["item_index"]) or 0), raw_span="",
        references_previous=(row["references_previous"] or "").strip().lower() == "y",
        device_type=_blank(row["device_type"]) or "unknown", brand=_blank(row["brand"]),
        model_raw=_blank(row["model_norm"]), cpu_vendor=vendor, cpu_tier=tier,
        cpu_gen=int(gen) if gen is not None else None, ram_gb=_num(row["ram_gb"]),
        ram_type=_blank(row["ram_type"]), storage_gb=_num(row["storage_gb"]),
        storage_type=_blank(row["storage_type"]), storage2_gb=None, storage2_type=None, screen_in=_num(row["screen_in"]),
        touch={"y": True, "n": False}.get((row["touch"] or "").strip().lower()), gpu=_blank(row["gpu"]),
        working=_blank(row["working"]) or "unknown", condition_raw=None,
        condition_norm=_blank(row["condition"]) or "unknown", battery_raw=_blank(row["battery"]),
        display_raw=_blank(row["display"]), paint_raw=_blank(row["paint"]),
        paint_check=None, screen_check=None, battery_check=None,  # not labelled: not scored (DEC-073)
        gpu_gb=_gold_gpu_gb(row["gpu"]),
        qty=int(qty) if qty is not None else None, price_text=f"{price:.0f}" if price is not None else None,
        price_kind=_blank(row["price_kind"]) or "unknown", gst_terms=_blank(row["gst_terms"]) or "unknown",
        location=_blank(row["location"]), llm_confidence="high",
    )


def gpu_key(gpu: str | None) -> str | None:
    """A graphics card as compared: its numbers when it has any ("RTX2050 4GB", "rtx 2050 4gb" and "4gb RTX 2050
    graphics" alike), else its letters without "graphics" ("Intel Iris Xe graphics", "intel irisxe"). Holdout v2,
    24 Oct: 53 of 58 GPU differences were spacing, punctuation or that word."""
    if not gpu:
        return None
    s = clean(gpu)
    numbers = sorted(set(re.findall(r"\d+", s)))
    return " ".join(numbers) if numbers else re.sub(r"graphics|[^a-z]", "", s)


def fields(i: ExtractedItem, k_threshold: int) -> dict:
    """The compared values, the same way for both sides; None means not stated."""
    brand = clean(i.brand) if i.brand else None
    return dict(
        device_type=None if i.device_type == "unknown" else i.device_type,
        brand=brand if brand is None or brand in GUIDE_BRANDS else "other",
        model=model_key(i.model_raw), cpu_tier=i.cpu_tier, cpu_gen=i.cpu_gen, ram_gb=i.ram_gb,
        ram_type=i.ram_type, storage_gb=i.storage_gb, screen_in=i.screen_in,
        storage_type={"nvme": "ssd"}.get(i.storage_type, i.storage_type),  # the engine prices NVMe as SSD
        touch=i.touch, gpu=gpu_key(i.gpu),
        working=None if i.working == "unknown" else i.working,
        condition=None if i.condition_norm == "unknown" else i.condition_norm,
        qty=i.qty, price=parse_price(i.price_text, k_threshold)[0] if i.price_text else None,
        price_kind=None if i.price_kind == "unknown" else i.price_kind,
        gst_terms=None if i.gst_terms == "unknown" else i.gst_terms,
    )


def match(gold: list[dict], pred: list[dict]) -> list[tuple[int, int]]:
    """(gold, extracted) item pairs within one message, greedily by how many key fields agree."""
    if len(gold) == len(pred) == 1:
        return [(0, 0)]
    scored = sorted(((sum(g[k] is not None and g[k] == p[k] for k in MATCH_KEYS), gi, pi)
                     for gi, g in enumerate(gold) for pi, p in enumerate(pred)), key=lambda t: (-t[0], t[1], t[2]))
    pairs, used_g, used_p = [], set(), set()
    for score, gi, pi in scored:
        if score and gi not in used_g and pi not in used_p:
            pairs.append((gi, pi))
            used_g.add(gi)
            used_p.add(pi)
    return pairs


def _read(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"{path} not found: run eval.make_gold_template first")
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else "-"


class Score:
    def __init__(self) -> None:
        self.n = Counter()  # message and item counts
        self.right = Counter()  # per field: equal on matched items
        self.seen = Counter()  # per field: matched items scored
        self.outcomes = Counter()  # (gold fields' outcome, extracted outcome)
        self.failures = Counter()
        self.examples: dict[str, str] = {}  # failure → the first message it was seen in
        self.intents = Counter()  # gold intent → messages, and "<intent> right"
        self.asks = Counter()  # (ask kind, "gold" | "extracted" | "both") → messages
        self.differences: list[dict] = []

    def differ(self, mid: str, what: str, gold=None, pred=None) -> None:
        self.failures[what] += 1
        self.examples.setdefault(what, mid[:10])
        self.differences.append(dict(message_id=mid, what=what, gold="" if gold is None else gold,
                                     extracted="" if pred is None else pred))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    s = get_settings()
    ap = argparse.ArgumentParser(description="Score extraction against the gold labels.")
    ap.add_argument("--split", choices=["dev", "holdout", "all"], default="dev")
    ap.add_argument("--gold", type=Path, default=ROOT / s.eval["gold_dir"], help="folder with to_label.csv and the labels")
    ap.add_argument("--chat", action="append", type=Path, help="the exports the labelled messages came from (default data/raw/whatsapp)")
    ap.add_argument("--staff", action="append", default=[], help="NJT staff sender name as in the export; repeatable")
    ap.add_argument("--demand", type=Path, help="To Purchase .xlsx or .json snapshot, or invented rows as .csv (default: the snapshot in use)")
    ap.add_argument("--name", help="report name (default: the split)")
    ap.add_argument("--again", action="store_true", help="score the holdout a second time")
    ap.add_argument("--model", help="model to extract with instead of llm.model (to compare cost and accuracy)")
    ap.add_argument("--effort", choices=get_args(get_args(LLMConfig.model_fields["reasoning_effort"].annotation)[0]),
                    help="reasoning effort instead of llm.reasoning_effort")
    ap.add_argument("--workers", type=int, default=1, help="LLM calls in parallel (the answers are cached, then scored in order)")
    args = ap.parse_args()
    name = args.name or args.split
    if args.model or args.effort:  # for this run only; the cache keys on both, so each pair is asked once
        s.llm = s.llm.model_copy(update={k: v for k, v in (("model", args.model), ("reasoning_effort", args.effort)) if v})
        if s.llm.model not in s.llm.prices:
            print(f"no prices for {s.llm.model} in llm.prices: cost is not reported")

    labels = {r["message_id"]: r for r in _read(args.gold / "gold_messages.csv") if _blank(r["category"])}
    gold_rows: dict[str, list[dict]] = defaultdict(list)
    for r in _read(args.gold / "gold_items.csv"):
        gold_rows[r["message_id"]].append(r)
    chosen = [r for r in _read(args.gold / "to_label.csv") if args.split == "all" or r["split"] == args.split]
    labelled = [r for r in chosen if r["message_id"] in labels]
    if not labelled:
        raise SystemExit(f"no labelled messages in split {args.split} ({len(chosen)} waiting for labels)")
    marker = args.gold / "holdout_scored.txt"
    holdout = any(r["split"] == "holdout" for r in labelled)
    if holdout and marker.exists() and not args.again:
        raise SystemExit(f"the holdout was scored already ({marker}); it is scored once, at C1's end (--again to override)")

    staff = set(s.senders.get("njt_senders") or []) | set(args.staff)
    found = {}
    for f in chat_files(args.chat or [ROOT / "data" / "raw" / "whatsapp"]):
        messages = parse_file(f, staff or None).messages  # as pipeline.py, or the cache misses
        found.update({m.message_id: (m, messages) for m in messages})
    for note in sources.refresh(s, force=True):  # as pipeline.py: NJT's files, vetted
        print(note)
    print(sources.describe(s))
    demand_path = args.demand or sources.demand_path(s)
    demand = Demand.load(demand_path, s.demand) if demand_path.exists() else None
    key = get_secrets().openai_api_key
    llm = LLM(s.llm, key.get_secret_value() if key else None)
    pipe = Pipeline(s, PriceTemplate.load(s.pricing, *sources.pricing_paths(s)), llm, demand)
    k = s.pricing.price_shorthand_k_threshold
    window, per_call = s.extraction.previous_messages_context, s.extraction.item_lines_per_call

    failed: dict[str, Exception] = {}  # message_id → the extraction error, from the parallel pass

    def ask(mid: str) -> None:
        m, messages = found[mid]
        try:
            extract(llm, m, context(messages, m, window), per_call)
        except Exception as e:  # scored below, without asking again
            failed[mid] = e

    if args.workers > 1:  # every call first, in parallel; the loop below then reads the cache
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(ask, [r["message_id"] for r in labelled if r["message_id"] in found and found[r["message_id"]][0].text]))

    sc, costs, seconds, outputs, model = Score(), [], [], [], s.llm.model
    for row in labelled:
        mid, label = row["message_id"], labels[row["message_id"]]
        if mid not in found:
            sc.n["not found in the exports"] += 1
            continue
        m, messages = found[mid]
        ctx = context(messages, m, window)
        sc.n["messages"] += 1
        pred, intent, asks = [], None, []
        if m.text:  # first, so its latency is measured; process() below then reads the cache
            try:
                if mid in failed:
                    raise failed[mid]
                res = extract(llm, m, ctx, per_call)
                pred, intent, asks, model = res.parsed.items, res.parsed.intent, res.parsed.asks, res.model
                costs.append(res.usage.cost_usd or 0.0)  # cache entries keep the first run's cost
                outputs.append(res.usage.output_tokens)
                if res.call_seconds is not None:
                    seconds.append(res.call_seconds)
            except Exception as e:
                sc.differ(mid, "extraction failed", pred=f"{type(e).__name__}: {e}"[:200])
        records = {r.record_id: r for r in pipe.process(m, ctx)}
        sc.n["covered"] += bool(records)
        for r in records.values():
            if r.item_index is not None:
                sc.n["items extracted (all)"] += 1
                sc.n["items escalated"] += r.tab == ESCALATIONS

        category = label["category"].strip()
        if category == "unclear":
            sc.n["unclear (not scored)"] += 1
            continue
        if gold_intent := _blank(label["intent"]):
            sc.n["intents"] += 1
            sc.intents[gold_intent] += 1
            if intent == gold_intent:
                sc.n["intents right"] += 1
                sc.intents[f"{gold_intent} right"] += 1
            else:
                sc.differ(mid, f"intent {label['intent'].strip()} read as {intent}")
        if m.text and "asks" in label:  # label sets made before DEC-046 have no asks
            gold_asks, pred_asks = {a for a in label["asks"].split(",") if a.strip()}, {a.kind for a in asks}
            sc.n["asks messages"] += 1
            sc.n["asks exact"] += gold_asks == pred_asks
            for kind in gold_asks | pred_asks:
                sc.asks[kind, "gold"] += kind in gold_asks
                sc.asks[kind, "extracted"] += kind in pred_asks
                sc.asks[kind, "both"] += kind in gold_asks and kind in pred_asks
                if (kind in gold_asks) != (kind in pred_asks):
                    sc.differ(mid, f"ask {kind}: {'missed' if kind in gold_asks else 'extra'}")
        if gold_intent == "price_revision":  # labelled with no item (DEC-035, D2); the prompt returns the revised
            sc.n["revisions (items not scored)"] += 1  # item, as the pipeline needs, so its item isn't counted
            continue
        gold_offer, pred_offer = category == "offer", bool(pred)
        sc.n["gold offers"] += gold_offer
        sc.n["extracted offers"] += pred_offer
        sc.n["offers found"] += gold_offer and pred_offer
        if gold_offer != pred_offer:
            sc.differ(mid, "offer missed" if gold_offer else "not an offer, read as one")

        gold = []
        for g in sorted(gold_rows.get(mid, []), key=lambda r: _num(r["item_index"]) or 0):
            try:
                gold.append((g, gold_item(g)))
            except (ValidationError, ValueError) as e:  # a value outside the guide's lists, or not a number
                sc.differ(mid, "label error", gold=" ".join(str(e).split())[:200])
        if _num(label["n_items"]) is not None and int(_num(label["n_items"])) != len(gold_rows.get(mid, [])):
            sc.differ(mid, "label error: n_items differs from the item rows")
        versions = dict(model="gold", prompt_version="gold", intent=label["intent"].strip() or None)
        gold_outcomes = [pipe.decided(pipe.item(m, f"-gold{n}", item, versions), usable_text=True).outcome
                         for n, (_, item) in enumerate(gold, start=1)]
        gf = [fields(item, k) for _, item in gold]
        pf = [fields(item, k) for item in pred]
        pairs = match(gf, pf)
        sc.n["gold items"] += len(gf)
        sc.n["extracted items"] += len(pf)
        sc.n["matched items"] += len(pairs)
        for gi in set(range(len(gf))) - {g for g, _ in pairs}:
            sc.differ(mid, "item missed", gold=gold[gi][0]["item_index"])
        for pi in set(range(len(pf))) - {p for _, p in pairs}:
            sc.differ(mid, "item extra", pred=pred[pi].raw_span)
        for gi, pi in pairs:
            outcome = records[f"{mid}-{pi + 1}"].outcome if f"{mid}-{pi + 1}" in records else "no record"
            sc.outcomes[(gold_outcomes[gi], outcome)] += 1
            if (_blank(gold[gi][0]["unclear"]) or "").lower() == "y":
                sc.n["unclear items (fields not scored)"] += 1
                continue
            g, p = gf[gi], pf[pi]
            sc.n["price exact"] += g["price"] == p["price"] and g["price_kind"] == p["price_kind"]
            for f in CONFIG_FIELDS + OTHER_FIELDS:
                sc.seen[f] += 1
                if g[f] == p[f]:
                    sc.right[f] += 1
                else:
                    kind = "missed" if p[f] is None else "filled in, not stated" if g[f] is None else "wrong"
                    sc.differ(mid, f"{f}: {kind}", g[f], p[f])

    label_set = hashlib.sha256(b"".join((args.gold / f).read_bytes() for f in
                                        ("to_label.csv", "gold_messages.csv", "gold_items.csv"))).hexdigest()[:12]
    inputs = dict(sheet_hash=pipe.sheet.sheet_hash, labels=label_set,
                  demand=f"{demand_path.name} ({demand.source_hash})" if demand else "none")
    report = _report(name, args.split, sc, costs, seconds, outputs, model, s, inputs)
    out = ROOT / "docs" / "reports" / f"eval_{name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    diffs = ROOT / "data" / "out" / f"eval_{name}_differences.csv"
    diffs.parent.mkdir(parents=True, exist_ok=True)
    with diffs.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["message_id", "what", "gold", "extracted"])
        w.writeheader()
        w.writerows(sc.differences)
    if holdout:
        marker.write_text(f"scored {datetime.now():%Y-%m-%d %H:%M}, config {s.config_hash}\n", encoding="utf-8")
    print(report)
    print(f"report: {out}\ndifferences: {diffs}")


def _report(name: str, split: str, sc: Score, costs: list[float], seconds: list[float], outputs: list[int],
            model: str, s, inputs: dict) -> str:
    n = sc.n
    scored_msgs = n["messages"] - n["unclear (not scored)"]
    rows = [
        ("Coverage (messages with a record)", _pct(n["covered"], n["messages"]), "100%"),
        ("Offer detection recall", _pct(n["offers found"], n["gold offers"]), "≥ 95%"),
        ("Offer detection precision", _pct(n["offers found"], n["extracted offers"]), "report"),
        ("Item recall", _pct(n["matched items"], n["gold items"]), "≥ 95%"),
        ("Item precision", _pct(n["matched items"], n["extracted items"]), "≥ 90%"),
        ("Price exact (rupees, and per piece or lot)", _pct(n["price exact"], sc.seen["price"]), "≥ 95%"),
        ("Quantity exact", _pct(sc.right["qty"], sc.seen["qty"]), "≥ 95%"),
        ("Intent accuracy", _pct(n["intents right"], n["intents"]), "report"),
        ("Asks: same kinds as the labels (messages with text)", _pct(n["asks exact"], n["asks messages"]), "report"),
        ("Outcome agreement (matched items)",
         _pct(sum(v for (g, p), v in sc.outcomes.items() if g == p), sum(sc.outcomes.values())), "report"),
        ("Escalation rate (extracted items)", _pct(n["items escalated"], n["items extracted (all)"]), "≤ 15%"),
        ("Cost (as first run; cached calls keep their cost)",
         f"${sum(costs):.4f} for {n['messages']} messages ({len(costs)} LLM calls), "
         f"${sum(costs) / n['messages'] * 100:.3f} per 100 messages" if n["messages"] else "-", "report"),
        ("Latency (seconds per LLM call)",
         f"median {statistics.median(seconds):.1f} s, max {max(seconds):.1f} s ({len(seconds)} of {len(costs)} calls timed)"
         if seconds else "not recorded (calls cached before 16 Oct)", "report"),
        ("Output tokens per LLM call, reasoning included",
         f"median {statistics.median(outputs):.0f}, max {max(outputs)}" if outputs else "-", "report"),
    ]
    out = [
        f"# Extraction eval: {name}",
        "",
        f"Run {datetime.now():%d %b %Y} by `eval/run_eval.py`, split `{split}`: {n['messages']} labelled messages "
        f"({scored_msgs} scored). Model `{model}`, effort `{s.llm.reasoning_effort}`, prompt `{PROMPT_VERSION}`, "
        f"pipeline `{s.pipeline_version}`, "
        f"config `{s.config_hash}`, pricing sheet `{inputs['sheet_hash']}`, demand `{inputs['demand']}`, "
        f"labels `{inputs['labels']}`. Aggregates only; each difference is listed in "
        f"`data/out/eval_{name}_differences.csv` (gitignored).",
        "",
        "| Metric | Result | Target (spec §15) |",
        "|---|---|---|",
        *[f"| {a} | {b} | {c} |" for a, b, c in rows],
        "",
        "## Fields, on matched items",
        "",
        "Blank in the labels means not stated, so a value extraction fills in counts as wrong.",
        "",
        "| Field | Right | Target |",
        "|---|---|---|",
        *[f"| {f} | {_pct(sc.right[f], sc.seen[f])} | "
          f"{'≥ 90%' if f in CONFIG_FIELDS else '≥ 95%' if f in ('qty', 'price') else 'report'} |"
          for f in CONFIG_FIELDS + OTHER_FIELDS],
        "",
        "## Intent, by the labelled intent",
        "",
        "| Intent | Right |",
        "|---|---|",
        *[f"| {i} | {_pct(sc.intents[f'{i} right'], sc.intents[i])} |"
          for i in sorted(k for k in sc.intents if not k.endswith(" right"))],
        "",
        "## Asks, by kind (messages with text)",
        "",
        "| Ask | Recall | Precision |",
        "|---|---|---|",
        *[f"| {kind} | {_pct(sc.asks[kind, 'both'], sc.asks[kind, 'gold'])} | "
          f"{_pct(sc.asks[kind, 'both'], sc.asks[kind, 'extracted'])} |"
          for kind in sorted({k for k, _ in sc.asks})],
        "",
        "## Outcomes, on matched items",
        "",
        "Rows: the gold fields through the engine. Columns: the extracted fields through the same engine.",
        "",
    ]
    cols = sorted({p for _, p in sc.outcomes})
    out += [f"| gold \\ extracted | {' | '.join(cols)} |", "|---" * (len(cols) + 1) + "|"]
    for g in sorted({g for g, _ in sc.outcomes}):
        out.append(f"| {g} | {' | '.join(str(sc.outcomes[(g, p)] or '') for p in cols)} |")
    out += [
        "",
        "## Top failure modes",
        "",
        "The example is a message id (first 10 characters) to look up in the differences file. Suspected "
        "causes and fixes are filled in by hand (C1); examples quoted here must be pseudonymised.",
        "",
        "| # | Failure | Count | Example | Suspected cause | Proposed fix |",
        "|---|---|---|---|---|---|",
        *[f"| {i} | {what} | {c} | {sc.examples[what]} | | |"
          for i, (what, c) in enumerate(sc.failures.most_common(10), start=1)],
        "",
        "## Counts",
        "",
        *[f"- {k}: {v}" for k, v in n.items()],
        "",
    ]
    return "\n".join(out)


if __name__ == "__main__":
    main()
