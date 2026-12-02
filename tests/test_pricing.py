"""The pricing engines reproduce every sheet-computed price in data/raw/pricing/, read at runtime.

ROCE engine (DEC-019, DEC-031, DEC-033): the master quotation sheet's numbers with the template's
formula and settings. Checked against
- the private copies in roce/oracles/ (NJT's template rows plus invented rows, recalculated by Excel,
  since the downloaded template holds no computed values), each priced with its own numbers;
- the master's own buy-price grid, K × 8/256 SP − C, for every processor and grade.
Legacy engine: the old vendor Proposal Form and its private copies.
Tests skip when the sheets are absent. No sheet values are stored or printed here.
"""

import copy
import tempfile
from pathlib import Path
import math

import pytest

from purchase_agent.config import ROOT, PricingExtrasConfig, get_settings
from purchase_agent.njt.pricing import (
    COLUMNS, GRADES, PriceQuery, PriceTemplate, RowLabels, target_for,
)
from purchase_agent.njt.pricing_legacy import PriceQuery as LegacyQuery
from purchase_agent.njt.pricing_legacy import PriceSheet, SheetRow
from purchase_agent.njt.sources import pricing_paths
from purchase_agent.njt.vocabulary import (
    RYZEN_TIERS, clean, device_from_model, gpu_key, processor_key, ram_key, screen_key, storage_key,
)

CFG = get_settings().pricing

# --- ROCE ---------------------------------------------------------------------------------

TEMPLATE, MASTER = pricing_paths(get_settings())  # the versions in use (njt/sources.py), else the config's
ORACLES = sorted((ROOT / CFG.template_path).parent.glob("oracles/*.xlsx"))


@pytest.fixture(scope="module", params=ORACLES, ids=lambda p: f"oracle{ORACLES.index(p)}")
def oracle(request):
    """A recalculated template copy, priced with its own numbers."""
    return PriceTemplate(request.param, CFG)


@pytest.fixture(scope="module")
def engine():
    """The production engine: master numbers, template formula and settings."""
    if not (TEMPLATE.exists() and MASTER.exists()):
        pytest.skip("master or template not found (data/raw/pricing/roce/ or data/raw/sources/)")
    return PriceTemplate.load(CFG, TEMPLATE, MASTER)


def _with(template: PriceTemplate, **extras) -> PriceTemplate:
    """The same loaded engine under other pricing.extras switches."""
    t = copy.copy(template)
    t.cfg = CFG.model_copy(update={"extras": PricingExtrasConfig(**extras)})
    return t


def _factor(template: PriceTemplate, labels: RowLabels) -> float:
    """The Mac or Chromebook factor for a Summary row's type (1 for the rest)."""
    name = {"Mac": "Mac_Factor", "Chromebook": "Chromebook_Factor"}.get(labels.type)
    return template.variables[name] if name else 1.0


def test_template_reproduces_every_row(oracle):
    """Every filled Summary row: the quote exactly, and each value it's built from. Mac and
    Chromebook rows use the template's own factor on SP. Cached intermediates may differ from
    Python's by float noise (K is a long fraction); the quotes are identical."""
    rows = oracle.filled_rows()
    assert rows, "no filled Summary rows to check against"
    problems = []
    for r, labels, grade, cached in rows:
        if bad := oracle.formula_mismatches(r):
            problems.append(f"row {r}: formula differs from the contract in {bad}")
            continue
        got = oracle.quote_row(labels, grade, sp_factor=_factor(oracle, labels))
        if got is None:
            problems.append(f"row {r}: engine gives no quote, sheet N is {type(cached['N']).__name__}")
            continue
        for col, field in COLUMNS.items():
            a, b = cached[col], getattr(got, field)
            ok = a == b if col == "N" else (
                isinstance(a, (int, float)) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6))
            if not ok:  # column names only: keep sheet prices out of terminal output
                problems.append(f"row {r}: column {col} differs")
    assert not problems, "\n".join(problems)


def test_master_buy_prices(engine):
    """The master is the main sheet (DEC-033): the engine reproduces the master's own buy-price grid,
    MAX(0, ROUND(K × 8/256 SP − C)), for every processor and grade, with the master's selling prices.
    The same check vets each new master version before it is used (njt/sources.py)."""
    grid, problems = engine.master_grid()
    problems += [d for d in engine.differences if "only in the master" in d]  # no generation: not priced
    assert not problems, "\n".join(problems)
    assert grid, "no master buy prices found to check"


def _roce_query(labels: RowLabels) -> PriceQuery | None:
    """The structured offer a trader would send for this Summary row, if its labels have one."""
    pk, rk, sk = (f(x) if x else None for f, x in (
        (processor_key, labels.processor), (ram_key, labels.ram), (storage_key, labels.storage)))
    if not (pk and rk and sk):
        return None
    if pk[0] == "intel":
        tier, gen = pk[1], pk[2]
    elif pk[0] == "core_m":
        tier, gen = pk[1], None
    elif pk[0] == "ryzen":
        tier, gen = next(t for t, k in RYZEN_TIERS.items() if k == pk[1:]), None
    else:
        tier, gen = "pentium", None
    series = (labels.series or "").lower()
    brand, model, device = {
        "Mac": ("Apple", "MacBook Pro", "laptop"), "Chromebook": ("HP", "Chromebook 14", "laptop"),
    }.get(labels.type, ("Dell", None, labels.type.lower()))
    return PriceQuery(
        device_type=device, brand=brand, model=model, cpu_vendor="intel" if pk[0] in ("intel", "core_m") else None,
        cpu_tier=tier, cpu_gen=gen, ram_gb=rk[0], ram_type=rk[1], storage_gb=sk[0],
        storage_type="ssd" if sk[1] else "hdd", screen_in=labels.display, touch=clean(labels.touch or "") == "touch",
        series=series if series in ("premium", "mid", "entry") else None,
        working=(labels.working or "").lower() != "not working", gpu_gb=int(labels.gpu_gb or 0),
    )


def _refusal(template: PriceTemplate, labels: RowLabels, q: PriceQuery) -> str | None:
    """The agreed rule that refuses to price this row's offer, if any."""
    gen = template.generation("Desktop" if labels.type == "Desktop" else "Laptop", labels.processor)
    if gen >= CFG.ram_ddr5_from_gen and q.ram_type != "ddr5":
        if gen in CFG.ddr4_and_ddr5_gens and q.ram_type == "ddr4":
            return "dec168"  # the template still refuses it; DEC-168 prices it: nothing of the template's to compare
        return "impossible_config"  # the old sheet's RAM check (DEC-031)
    if q.cpu_tier == "pentium":
        return "ask_njt"  # a bare Pentium
    if q.cpu_tier in ("i3", "i5", "i7") and q.cpu_gen is None and CFG.missing_cpu_gen == "ask":
        return "incomplete"  # no generation: asked
    return None


def test_offers_price_like_the_template(oracle):
    """Offer fields resolved through the vocabulary land on the sheet row's quote for both grades,
    or are refused by an agreed rule (the old RAM check, no generation, a bare Pentium). Mac and Chromebook rows land on
    NJT's interim rule instead (the factor on CP, DEC-033). Never a different price, and never
    refused for any other reason."""
    priced, problems = 0, []
    for r, labels, _, _ in oracle.filled_rows():
        if (q := _roce_query(labels)) is None:
            continue
        got, refusal = oracle.price(q), _refusal(oracle, labels, q)
        if refusal == "dec168":
            if got.status != "priced":
                problems.append(f"row {r}: {got.status} ({got.reason}), expected priced (DEC-168)")
            continue
        if refusal or got.status != "priced":
            if got.status != refusal:
                problems.append(f"row {r}: {got.status} ({got.reason}), expected {refusal or 'priced'}")
            continue
        priced += 1
        for g, grade in GRADES.items():
            if got.targets[g] != oracle.quote_row(labels, grade, cp_factor=_factor(oracle, labels)):
                problems.append(f"row {r}: {q} resolved to {got.labels}, {g} quote differs")  # labels only
    assert not problems, "\n".join(problems)
    assert priced, "the structured path priced none of the template rows"


ROCE_BASE = dict(device_type="laptop", brand="Dell", cpu_tier="i5", cpu_gen=8, ram_gb=8, ram_type="ddr4",
                 storage_gb=256, storage_type="ssd", screen_in=14.0, touch=False, series="mid", working=True,
                 gpu_gb=0)


@pytest.mark.parametrize("fields, status, ram, storage, note", [  # note: a flag or a missing field
    ({}, "priced", (8.0, "ddr4"), (256.0, True), None),
    ({"ram_type": None, "cpu_gen": 5}, "priced", (8.0, "ddr3"), None, "ram_type_from_gen_rule"),  # DEC-021
    ({"ram_type": None, "cpu_gen": 6}, "priced", (8.0, "ddr4"), None, "ram_type_from_gen_rule"),
    ({"ram_type": None, "cpu_gen": 12}, "priced", (8.0, "ddr4"), None, "ram_type_from_gen_rule"),
    ({"ram_type": "ddr3", "cpu_gen": 6}, "priced", (8.0, "ddr3"), None, None),  # a stated type wins
    ({"ram_type": "ddr4", "cpu_gen": 6}, "priced", (8.0, "ddr4"), None, None),
    ({"ram_type": "ddr3", "cpu_gen": 10}, "impossible_config", None, None, None),  # old sheet's RAM check
    ({"ram_type": "ddr5", "cpu_gen": 10}, "impossible_config", None, None, None),
    ({"ram_type": "ddr4", "cpu_gen": 13}, "priced", None, None, None),  # DEC-168: 12th and 13th take DDR4 or DDR5
    ({"ram_type": "ddr3", "cpu_gen": 13}, "impossible_config", None, None, None),
    ({"storage_type": None, "storage_gb": 256}, "priced", None, (256.0, True), "storage_type_assumed"),  # DEC-022
    ({"storage_type": None, "storage_gb": 500}, "priced", None, (500.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 1000}, "priced", None, (1000.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 250}, "priced", None, (250.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 250, "cpu_gen": 10}, "priced", None, (256.0, True), "storage_250_as_256_ssd"),
    ({"storage_type": "ssd", "storage_gb": 1000}, "priced", None, (1000.0, True), None),
    ({"storage_type": "ssd", "storage_gb": 250}, "ask_njt", None, None, None),  # no 250 SSD entry
    ({"storage_type": None, "storage_gb": 64}, "incomplete", None, None, "storage_type"),  # DEC-032: ask
    ({"storage_type": None, "storage_gb": 250, "cpu_gen": None}, "incomplete", None, None, "storage_type"),
    ({"screen_in": None}, "incomplete", None, None, "screen_in"),  # DEC-032: ask, don't assume
    ({"touch": None}, "incomplete", None, None, "touch"),  # DEC-033: ask the trader
    ({"device_type": "desktop", "screen_in": None, "touch": None}, "priced", None, None, None),  # no screen on desktops
    ({"working": None}, "incomplete", None, None, "working"),
    ({"gpu_gb": None}, "incomplete", None, None, "gpu_gb"),
    ({"device_type": "unknown", "screen_in": None}, "incomplete", None, None, "device_type"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "ram_type": None}, "incomplete", None, None, "ram_type"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None}, "priced", (8.0, "ddr4"), None, None),
    ({"series": None}, "priced", None, None, "series_not_stated"),
    ({"cpu_gen": None}, "incomplete", None, None, None),  # no generation: ask the trader
    ({"cpu_tier": "pentium", "cpu_gen": None}, "ask_njt", None, None, None),  # a bare Pentium
    ({"brand": None}, "incomplete", None, None, None),
    ({"brand": "Asus"}, "priced", None, None, None),  # DEC-214: every brand, the template having no brand term
    ({"device_type": "aio"}, "ask_njt", None, None, None),
    ({"brand": "Apple", "model": "MacBook Air", "cpu_vendor": "apple", "cpu_tier": "other", "cpu_gen": None},
     "ask_njt", None, None, None),  # Apple silicon: no processor row
])
def test_offer_rules(engine, fields, status, ram, storage, note):
    result = engine.price(PriceQuery(**{**ROCE_BASE, **fields}))
    assert result.status == status, (result.status, result.reason, result.missing_fields)
    if status == "priced":
        assert set(result.targets) == {"grade_a", "as_is"}  # Grade B is never priced (DEC-023)
        assert target_for(result, "grade_b", CFG)[1] is None
        assert target_for(result, "import", CFG)[1] is None  # asked, never priced as a grade (DEC-023)
        assert ram is None or ram_key(result.labels.ram) == ram
        assert storage is None or storage_key(result.labels.storage) == storage
        assert all(  # the quote includes GST; a cash price counts at × 1.09 against it (DEC-054)
            math.isclose(t.cash_target_inr, t.quote_inr / CFG.cash_gst_factor) for t in result.targets.values())
    assert note is None or note in result.flags + result.missing_fields, (result.flags, result.missing_fields)


@pytest.mark.parametrize("brand, model, device", [
    ("Dell", "5420", "laptop"), ("Dell", "Latitude 7490", "laptop"), ("Dell", "E5470", "laptop"), (None, "latitude 5490", "laptop"),
    ("HP", "840 G7", "laptop"), ("HP", "EliteBook 830 G6", "laptop"), ("HP", "ProBook 440 G8", "laptop"),
    ("HP", "ZBook 15 G5", "laptop"), ("Lenovo", "T480", "laptop"), ("Lenovo", "E14", "laptop"), ("Lenovo", "T14s Gen 2", "laptop"),
    ("Lenovo", "ThinkPad X1 Carbon", "laptop"), ("Dell", "lati 5410", "laptop"), ("Dell", "Inspiron 3520", "laptop"),
    ("HP", "250 G8", "laptop"), ("Lenovo", "V14 (82YTA00TIN)", "laptop"),
    ("Dell", "OptiPlex 7070", None), ("Dell", "7070", None), ("Dell", "Precision 3640", None), ("Dell", "3420", None),
    ("Dell", "5420 tower", None), ("Dell", "5400", None), ("Dell", "Inspiron 24 5410", None), ("Lenovo", "V530", None), ("Lenovo", "P360", None),
    ("Lenovo", "E73", None), ("Dell", "Inspiron 5415", None),
    ("HP", "800 G3", None), ("HP", "EliteDesk 800 G4", None), ("HP", "EliteOne 800 G3", None),
    ("Lenovo", "M720q", None), ("Lenovo", "ThinkCentre M920", None), ("Dell", None, None), (None, "5420", None),
])
def test_laptop_lines_are_laptops(brand, model, device):
    """DEC-080 (28 Oct): NJT's buyers never ask a trader "laptop or desktop?" (none in their chats, after
    15,956 offers that don't say): they know a Latitude, EliteBook or ThinkPad is a laptop, written with its line or
    as traders write it without ("dell 5420", "840 G7", "T480"). Desktop lines, and numbers Dell also gives desktops,
    stay a question: a desktop priced as a laptop would be priced wrong."""
    assert device_from_model(brand, model) == device


@pytest.mark.parametrize("terms, price, comparable", [
    ("cash", 15000, 16350),  # NJT's own example (23 Oct): "15K cash" = 15 × 1.09 incl GST
    ("plus_gst", 15000, 16350),  # like cash while traders bill 9%
    ("incl_gst", 16350, 16350),  # compared as quoted
])
def test_gst_terms_compare_as_njt_does(terms, price, comparable):
    """DEC-054: the ratio the pipeline takes (price ÷ divisor ÷ cash target) is NJT's: the comparable price ÷ the
    GST-inclusive quote. Guards the config: cash_gst_factor and the divisors must move together."""
    quote = 20000.0  # invented
    ratio = price / CFG.gst_compare_divisors[terms] / (quote / CFG.cash_gst_factor)
    assert math.isclose(ratio, comparable / quote)


def test_missing_parts_and_two_drives(engine):
    """DEC-019, DEC-051: "no RAM" / "no HDD" written land on the template's own rows, so the standard part comes
    off; two drives land on a combined row, never their sum; a combination the template lacks is Ask NJT."""
    full = engine.price(PriceQuery(**ROCE_BASE))
    no_ram = engine.price(PriceQuery(**{**ROCE_BASE, "ram_gb": 0, "ram_type": None}))
    no_drive = engine.price(PriceQuery(**{**ROCE_BASE, "storage_gb": 0, "storage_type": None}))
    for result, label in ((no_ram, no_ram.labels and no_ram.labels.ram), (no_drive, no_drive.labels and no_drive.labels.storage)):
        assert result.status == "priced" and clean(label).replace(" ", "") in ("noram", "nohdd"), (result.status, result.reason)
        assert all(result.targets[g].quote_inr <= full.targets[g].quote_inr for g in GRADES)
    two = dict(ROCE_BASE, storage_gb=256, storage_type="ssd", storage2_gb=1000, storage2_type="hdd")
    combined = engine.price(PriceQuery(**two))
    assert combined.status == "priced" and "two_drives" in combined.flags, (combined.status, combined.reason)
    assert storage_key(combined.labels.storage) is None  # a combined row, not a one-drive label
    assert engine.price(PriceQuery(**{**two, "storage2_type": None})).missing_fields == ["storage_type"]
    has = any(k[0] == "two_drives" for k in engine.vocab._idx["desktop", "storage"].label)
    desktop = engine.price(PriceQuery(**{**two, "device_type": "desktop"}))
    assert desktop.status == ("priced" if has else "ask_njt"), (desktop.status, desktop.reason)


def test_13th_gen_untyped_ram_needs_ddr5(engine):
    """DEC-021: 13th gen and above → DDR5. While the sheets have no DDR5 rates, Ask NJT."""
    has_ddr5 = (16.0, "ddr5") in engine.vocab._idx["laptop", "ram"].label
    result = engine.price(PriceQuery(**{**ROCE_BASE, "cpu_gen": 13, "ram_gb": 16, "ram_type": None}))
    assert result.status == ("priced" if has_ddr5 else "ask_njt"), result.status


def test_a_list_row_assumes_what_it_leaves_out(engine):
    """19 Oct (TBC with NJT): a stock list's row that doesn't state graphics, touch, working or screen
    is priced assuming none, no touch, working and no screen adjustment, flagged, for the buyer only: both grade
    targets shown, nothing compared, none of those asked. The same text offer is still asked (DEC-032)."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.njt.extract import ExtractedItem
    from purchase_agent.pipeline import Pipeline

    pipe = Pipeline(get_settings(), engine, llm=None)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="document")
    item = ExtractedItem(item_index=0, raw_span="", references_previous=False, device_type="laptop", brand="Dell",
                         model_raw="Latitude 5490", cpu_vendor="intel", cpu_tier="i5", cpu_gen=8, ram_gb=8, ram_type=None,
                         storage_gb=256, storage_type="ssd", storage2_gb=None, storage2_type=None, screen_in=None, touch=None, gpu=None, working="unknown",
                         condition_raw=None, condition_norm="unknown", battery_raw=None, display_raw=None, paint_raw=None,
                         gpu_gb=None, paint_check=None, screen_check=None, battery_check=None,
                         qty=10, price_text=None, price_kind="unknown", gst_terms="unknown", location=None,
                         llm_confidence="high")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    assumed = {"working", "touch", "gpu_gb", "screen_in"}
    listed = pipe.item(m, "-d1", item, versions, listed=True)
    assert listed.target_grade_a_inr and listed.target_as_is_inr and listed.target_inr is None and listed.ratio is None
    assert {"working_assumed", "touch_assumed", "gpu_assumed", "screen_not_stated"} <= set(listed.flags.split(", "))
    assert not assumed & set(listed.missing.split(", ")) and listed.status == "incomplete"  # price, grade, GST asked
    stated = item.model_copy(update={"price_text": "17500", "price_kind": "per_unit", "condition_norm": "grade_a",
                                     "gst_terms": "cash"})
    full = pipe.item(m, "-d2", stated, versions, listed=True)
    assert full.status == "reference_priced" and full.ratio is None  # priced only by assuming: never compared
    text = pipe.item(m, "-1", item, versions)
    assert assumed <= set(text.missing.split(", ")) and text.target_grade_a_inr is None
    # DEC-174 (NJT's feedback, 26 Nov: the Grade A target in the Offers Log): a text offer the engine can price shows both
    # grades' targets, its grade stated or not; only the stated grade's is compared
    specs = {"working": "working", "touch": False, "gpu_gb": 0, "screen_in": 14.0}
    unstated = pipe.item(m, "-2", item.model_copy(update=specs), versions)
    assert unstated.target_grade_a_inr and unstated.target_as_is_inr and unstated.target_inr is None, unstated
    graded = pipe.item(m, "-3", item.model_copy(update={**specs, "condition_norm": "as_is", "price_text": "9000",
                                                        "price_kind": "per_unit", "gst_terms": "cash"}), versions)
    assert graded.target_inr == graded.target_as_is_inr and graded.target_grade_a_inr > graded.target_as_is_inr, graded
    # as asset lists write them: the maker's company name, and 1024 GB for 1 TB
    asset = item.model_copy(update={"brand": "Dell Inc.", "storage_gb": 1024, "storage_type": "ssd"})
    row = pipe.item(m, "-d3", asset, versions, listed=True)
    assert row.status != "ask_njt" and row.target_grade_a_inr, (row.status, row.reason)


def test_a_lists_spec_searches_stay_within_the_cap(monkeypatch):
    """DEC-113: specs.max_models_per_lot capped only the searches made before a lot's rows were priced; every row
    of another model then searched on its own, however many models the list held. A list's row beyond the cap uses its model's specs only when already looked up,
    else says "not checked"; a text offer is still searched."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from purchase_agent import pipeline as pl
    from purchase_agent.core.llm import LLMError
    from purchase_agent.core.message import Message
    from purchase_agent.njt import specs

    searched, cached = [], {"hp elitebook 840 g5"}  # looked up before, for another lot (names as specs.model_name gives them)

    def lookup(llm, name, cfg, cache_only=False):  # as core.llm does: a search once per model, then the cache
        hit = name in cached
        if not hit and cache_only:
            raise LLMError("not in the local cache")
        if not hit:
            searched.append(name)
            cached.add(name)
        spec = specs.ModelSpec(found=True, model=name, device_type="laptop", processors=[], screen_sizes_in=[],
                               touch="unknown", graphics="unknown", ram_types=[], max_ram_gb=None, sources=[])
        return SimpleNamespace(parsed=spec, from_cache=hit, usage=SimpleNamespace())

    monkeypatch.setattr(pl.specs, "lookup", lookup)
    base = get_settings()
    s = base.model_copy(update={"specs": {**base.specs, "enabled": True, "lots": True, "max_models_per_lot": 1}})  # lots: off since DEC-120
    pipe = pl.Pipeline(s, None, llm=object(), check_specs=True)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="document")
    row = lambda brand, model, qty: SimpleNamespace(brand=brand, model_raw=model, qty=qty)  # noqa: E731
    pipe._prefetch_specs([row("Dell", "Latitude 5490", 30), row("Lenovo", "ThinkPad T480", 5), row("HP", "EliteBook 840 G5", 2)])
    q = lambda brand, model: SimpleNamespace(brand=brand, model=model, device_type="laptop", cpu_tier="i5", cpu_gen=8,  # noqa: E731
                                             screen_in=None, touch=None, gpu_gb=None, ram_gb=8, ram_type=None)
    assert pipe._spec_check(m, q("Dell", "Latitude 5490"), listed=True)["status"] == "ok"  # searched: the most units
    assert pipe._spec_check(m, q("Lenovo", "ThinkPad T480"), listed=True)["status"] == "not_checked"
    assert pipe._spec_check(m, q("HP", "EliteBook 840 G5"), listed=True)["status"] == "ok"  # already looked up
    assert searched == ["dell latitude 5490"], searched  # the cap: one search for the list
    assert specs.words({"status": "not_checked"}).startswith("not checked")
    pipe._spec_check(m, q("Lenovo", "ThinkPad T480"))  # a text offer: searched
    assert searched == ["dell latitude 5490", "lenovo thinkpad t480"], searched


def test_an_offer_whose_questions_ran_out_is_priced_on_what_is_assumed(engine, monkeypatch):
    """DEC-117 (finish the flow, DEC-085): a detail the trader still hadn't given after two asks sent the offer to a
    person. Now what has a safe default is assumed and priced, each assumption flagged: non-touch, no graphics card,
    all pieces working, cash; no RAM and no SSD priced as none (the template's NO RAM and no-drive rows); the screen
    from the model when its specs give one size, else 14"; As Is for the grade (DEC-119). The price itself is never
    assumed."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.njt import specs
    from purchase_agent.njt.extract import ExtractedItem
    from purchase_agent.pipeline import Pipeline

    pipe = Pipeline(get_settings(), engine, llm=object())
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    bare = dict(item_index=1, raw_span="", references_previous=False, cpu_vendor="intel", ram_gb=None, ram_type=None,
                storage_gb=None, storage_type=None, storage2_gb=None, storage2_type=None, screen_in=None, touch=None,
                gpu=None, working="unknown", condition_raw=None, condition_norm="unknown", battery_raw=None,
                display_raw=None, paint_raw=None, gpu_gb=None, paint_check=None, screen_check=None, battery_check=None,
                qty=20, price_text=None, price_kind="unknown", gst_terms="unknown", location=None, llm_confidence="high",
                brand="Dell", device_type="laptop", model_raw="5490", cpu_tier="i5", cpu_gen=8)
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    asked = pipe.item(m, "-1", ExtractedItem(**bare), versions)
    assert asked.status == "incomplete" and not asked.target_inr, asked.missing
    fields = ["ram_gb", "storage_gb", "touch", "gpu_gb", "working", "screen_in", "gst_terms", "condition"]
    got = pipe.assumed(m, asked.model_dump(), fields)
    flags = set(got.flags.split(", "))
    assert got.target_inr and got.missing == "price", (got.status, got.missing, got.reason)
    assert {"ram_assumed_none", "storage_assumed_none", "touch_assumed", "gpu_assumed", "working_assumed",
            "screen_assumed", "gst_terms_assumed_cash", "condition_assumed_as_is"} <= flags, flags
    assert got.condition == "as_is" and got.target_basis == "as_is", (got.condition, got.target_basis)
    stated = pipe.item(m, "-2", ExtractedItem(**{**bare, "ram_gb": 8, "storage_gb": 256, "storage_type": "ssd", "touch": False,
                                                 "gpu_gb": 0, "working": "working", "screen_in": 14.0, "gst_terms": "cash",
                                                 "condition_norm": "as_is"}), versions)
    assert stated.target_inr > got.target_inr  # no RAM, no SSD: priced below the same machine with them

    class Found:  # the model's specs, as the web check cached them (DEC-095): one screen size
        parsed = specs.ModelSpec(found=True, model="Latitude 5490", device_type="laptop", touch="optional", graphics="none",
                                 processors=[], screen_sizes_in=[15.6], ram_types=["ddr4"], max_ram_gb=32, sources=[])
    monkeypatch.setattr(specs, "lookup", lambda llm, name, cfg, cache_only=False: Found())
    pipe.check_specs = True
    screen = pipe.assumed(m, asked.model_dump(), ["screen_in"])
    assert screen.extracted["screen_in"] == 15.6 and "screen_from_model" in screen.flags, screen.flags


def test_a_lots_generation_is_checked_against_njts_table_not_the_web(engine, monkeypatch):
    """DEC-120: the web spec check (DEC-095) cost a search per model of a list (up to 30, about $0.07-0.17 and 14-36 s
    each) for a flag that changes nothing; NJT's lot-quotation skill has none. A lot's rows aren't searched
    (specs.lots off); instead a row's stated generation is checked against NJT's model table (lots.model_cpu, from
    the skill, whose generation columns it calls unreliable): outside the model's generations, it is flagged for the
    buyer, shown in the quotation's Spec Check. A model sold in two generations (the skill's straddlers) takes
    either. A text offer is still searched."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.njt import specs
    from purchase_agent.njt.extract import ExtractedItem
    from purchase_agent.pipeline import Pipeline

    searched = []

    def lookup(llm, name, cfg, cache_only=False):
        searched.append(name)
        raise RuntimeError("offline")

    monkeypatch.setattr(specs, "lookup", lookup)
    pipe = Pipeline(get_settings(), engine, llm=object(), check_specs=True)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="document")
    blank = dict(item_index=0, raw_span="", references_previous=False, cpu_vendor="intel", ram_gb=8, ram_type=None,
                 storage_gb=256, storage_type="ssd", storage2_gb=None, storage2_type=None, screen_in=None, touch=None,
                 gpu=None, working="unknown", condition_raw=None, condition_norm="unknown", battery_raw=None,
                 display_raw=None, paint_raw=None, gpu_gb=None, paint_check=None, screen_check=None, battery_check=None,
                 qty=2, price_text=None, price_kind="unknown", gst_terms="unknown", location=None, llm_confidence="high",
                 device_type="laptop", cpu_tier="i5")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    rows = {("HP", "240 G7", 10): True,  # the table: 8th gen (the skill: "240 often mis-tagged 10th")
            ("HP", "ProBook 440 G5", 8): False,  # sold in 7th and 8th gen: either
            ("Dell", "Latitude 5490", 8): False,
            ("Dell", "Latitude 7490", 8): False}  # not in the table: not checked
    items = [ExtractedItem(**blank, brand=b, model_raw=model, cpu_gen=gen) for b, model, gen in rows]
    pipe._prefetch_specs(items)
    for (brand, model, gen), flagged in rows.items():
        r = pipe.item(m, "-d1", ExtractedItem(**blank, brand=brand, model_raw=model, cpu_gen=gen), versions, listed=True)
        check = r.spec_check or {}
        assert (check.get("status") == "mismatch") == flagged, (model, check)
        if flagged:
            assert "spec_mismatch" in r.flags and "NJT's model table" in specs.words(check) and "8th" in specs.words(check), check
    assert not searched, searched  # a lot's rows: no web search, not even up front
    pipe.item(m, "-1", items[2], versions)  # a text offer: still searched
    assert searched, "the text offer wasn't checked"


def test_a_lot_row_needs_no_brand(engine):
    """DEC-110 (a list whose only device column is a Model Name): NJT's lot-quotation skill prices a row without a
    make ("Derive Make from the model family"); the agent asked for the brand and left those rows unpriced. A lot's row
    takes its brand from a ThinkPad or ThinkCentre number (L470, L14, M710) or a line's name (Yoga), flagged, and is
    priced without one otherwise (the template has no brand term), flagged; its processor comes from NJT's table with
    no brand written (L14: 10th gen). A text offer with no brand is still asked (DEC-032), unless a ThinkPad
    number names it (DEC-138)."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.njt import lots
    from purchase_agent.njt.extract import ExtractedItem
    from purchase_agent.pipeline import Pipeline

    pipe = Pipeline(get_settings(), engine, llm=object())
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="document")
    blank = dict(item_index=0, raw_span="", references_previous=False, cpu_vendor=None, ram_gb=None, ram_type=None,
                 storage_gb=None, storage_type=None, storage2_gb=None, storage2_type=None, screen_in=None, touch=None,
                 gpu=None, working="unknown", condition_raw=None, condition_norm="unknown", battery_raw=None,
                 display_raw=None, paint_raw=None, gpu_gb=None, paint_check=None, screen_check=None, battery_check=None,
                 qty=2, price_text=None, price_kind="unknown", gst_terms="unknown", location=None, llm_confidence="high",
                 brand=None)
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    rows = {"L470": ExtractedItem(**blank, device_type="laptop", model_raw="L470", cpu_tier="i5", cpu_gen=7),
            "Yoga 9-14ITL5": ExtractedItem(**blank, device_type="laptop", model_raw="Yoga 9-14ITL5", cpu_tier="i7", cpu_gen=11),
            "M710": ExtractedItem(**blank, device_type="desktop", model_raw="M710", cpu_tier="i5", cpu_gen=7),
            "V520": ExtractedItem(**blank, device_type="desktop", model_raw="V520", cpu_tier="i5", cpu_gen=7)}
    for name, it in rows.items():
        r = pipe.item(m, "-d1", it, versions, listed=True)
        flags = set(r.flags.split(", "))
        assert r.target_as_is_inr and "brand" not in (r.missing or ""), (name, r.status, r.missing, r.reason)
        assert ("brand_not_stated" if name == "V520" else "brand_from_model") in flags, (name, flags)
    text = pipe.item(m, "-1", rows["L470"], versions)  # a text offer: a ThinkPad number names Lenovo too (DEC-138)
    assert "brand" not in text.missing and "brand_from_model" in text.flags, (text.missing, text.flags)
    other = pipe.item(m, "-2", rows["V520"], versions)  # a number that names no maker: still asked
    assert "brand" in other.missing and not other.target_as_is_inr
    l14 = ExtractedItem(**blank, device_type="laptop", model_raw="L14", cpu_tier=None, cpu_gen=None)
    (resolved, flag), = pipe._model_cpus(m, [l14])
    assert (resolved.cpu_gen, flag) == (10, "cpu_from_model_table"), (resolved, flag)
    # a lot line's note names only what stops its price, never the price, grade or GST terms it never needs
    unpriced = {**pipe.item(m, "-d2", l14, versions, listed=True).model_dump(), "missing": "price, condition, gst_terms, cpu_tier"}
    assert lots.quote_lines([unpriced])[0].note == "missing: processor"


def test_a_lot_row_with_only_a_model_is_priced_from_the_model(engine):
    """DEC-092 (lots only): a row giving only its model gets its processor from NJT's table (the skill's), else from
    one guess call, flagged for the buyer, and RAM and storage from the base config (8 GB, 256 GB SSD); a guess the
    model isn't sure of leaves the row unpriced. A text offer with only a model is still asked (DEC-032)."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from purchase_agent.core.message import Message
    from purchase_agent.njt.extract import ExtractedItem, ModelGuess, ModelGuesses
    from purchase_agent import pipeline as pl

    pipe = pl.Pipeline(get_settings(), engine, llm=object())
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="document")
    blank = dict(item_index=0, raw_span="", references_previous=False, device_type="laptop", cpu_vendor=None,
                 cpu_tier=None, cpu_gen=None, ram_gb=None, ram_type=None, storage_gb=None, storage_type=None,
                 storage2_gb=None, storage2_type=None, screen_in=None, touch=None, gpu=None, working="unknown",
                 condition_raw=None, condition_norm="unknown", battery_raw=None, display_raw=None, paint_raw=None,
                 gpu_gb=None, paint_check=None, screen_check=None, battery_check=None, qty=5, price_text=None,
                 price_kind="unknown", gst_terms="unknown", location=None, llm_confidence="high")
    rows = [ExtractedItem(**blank, brand="Lenovo", model_raw="L490"),  # in NJT's table: i5, 8th
            ExtractedItem(**blank, brand="Dell", model_raw="Latitude 7480"),  # not in it: guessed
            ExtractedItem(**blank, brand="HP", model_raw="Notebook")]  # not enough to tell
    asked = []

    def guess(llm, models):
        asked.extend(models)
        return SimpleNamespace(parsed=ModelGuesses(models=[ModelGuess(index=1, cpu_tier="i5", cpu_gen=7, confidence="medium"),
                                                           ModelGuess(index=2, cpu_tier=None, cpu_gen=None, confidence="low")]),
                               from_cache=True, usage=None)

    original = pl.guess_models
    pl.guess_models = guess
    try:
        resolved = pipe._model_cpus(m, rows)
    finally:
        pl.guess_models = original
    assert asked == ["Dell Latitude 7480 (laptop)", "HP Notebook (laptop)"]  # the table's model isn't asked
    assert [(it.cpu_tier, it.cpu_gen, flag) for it, flag in resolved] == [
        ("i5", 8, "cpu_from_model_table"), ("i5", 7, "cpu_guessed_from_model"), (None, None, "")]
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    table, guessed, unknown = (pipe.item(m, f"-d{n}", it, versions, listed=True) for n, (it, _) in enumerate(resolved))
    assert table.quote_as_is_inr and guessed.quote_as_is_inr and unknown.quote_as_is_inr is None
    assert {"ram_assumed", "storage_assumed"} <= set(table.flags.split(", "))  # the base config, said
    assert table.labels.get("ram", "").startswith("8GB") and table.labels.get("storage") == "256SSD", table.labels
    text = pipe.item(m, "-1", rows[0], versions)  # a text offer: asked, never assumed (DEC-032)
    assert text.quote_as_is_inr is None and "cpu_tier" in text.missing

    # DEC-093, as NJT's skill: storage the template lacks adds nothing (a text offer still goes to Ask NJT); an SSD
    # of 240-270 GB counts as 256; the device type from the model's words
    odd = rows[0].model_copy(update={"cpu_tier": "i5", "cpu_gen": 8, "cpu_vendor": "intel", "ram_gb": 8,
                                     "storage_gb": 500, "storage_type": "ssd"})
    row = pipe.item(m, "-d4", odd, versions, listed=True)
    assert row.quote_as_is_inr and "storage_not_in_template" in row.flags, (row.status, row.reason)
    assert pipe.item(m, "-2", odd, versions).status == "ask_njt"
    near = pipe.item(m, "-d5", odd.model_copy(update={"storage_gb": 250}), versions, listed=True)
    assert near.labels.get("storage") == "256SSD" and "storage_as_256_ssd" in near.flags
    desk = ExtractedItem(**{**blank, "device_type": "unknown"}, brand="HP", model_raw="EliteDesk 800 G3")
    (it, flag), = pipe._model_cpus(m, [desk])
    assert it.device_type == "desktop" and "device_from_model_words" in flag


def test_a_ryzen_without_a_template_row_is_priced_as_the_nearest_intel_tier(engine):
    """DEC-122: a laptop Ryzen 3 has no row in the template, so it went to Ask NJT; NJT's lot-quotation skill prices
    a Ryzen as the nearest Intel tier, the lower one (Ryzen 3 3200U/3300U: i3 8th). Only where the template has no
    row: a Ryzen 5 keeps the template's own row, and a desktop Ryzen (the skill's table is laptop chips) stays with
    Ask NJT. The mapped price is exactly the Intel tier's, flagged for the buyer."""
    ryzen = dict(ROCE_BASE, cpu_vendor="amd", cpu_gen=None, ram_type="ddr4")
    r3 = engine.price(PriceQuery(**{**ryzen, "cpu_tier": "ryzen_3"}))
    i3 = engine.price(PriceQuery(**{**ROCE_BASE, "cpu_tier": "i3", "cpu_gen": 8}))
    assert r3.status == "priced" and "cpu_mapped_from_ryzen" in r3.flags, (r3.status, r3.reason)
    assert r3.labels.processor == i3.labels.processor
    assert {g: t.quote_inr for g, t in r3.targets.items()} == {g: t.quote_inr for g, t in i3.targets.items()}
    r5 = engine.price(PriceQuery(**{**ryzen, "cpu_tier": "ryzen_5"}))
    assert r5.status == "priced" and "cpu_mapped_from_ryzen" not in r5.flags and "RYZEN" in r5.labels.processor.upper()
    desk = engine.price(PriceQuery(**{**ryzen, "cpu_tier": "ryzen_3", "device_type": "desktop", "screen_in": None,
                                      "touch": None}))
    assert desk.status == "ask_njt", (desk.status, desk.reason)


def test_a_lots_quotation_is_njts_template_with_the_agents_numbers(engine, tmp_path):
    """DEC-123: NJT asked for the file a lot's price is worked out in, to check it, and for a view to share with the
    seller (qty and price per config). NJT's quotation template, which its lot-quotation skill fills, is that file:
    Summary A-P is the quote (the seller's view), Q blank, R onward the working as live formulas over the Assumptions
    sheet's named ranges. The agent's quotation is now that template with the lot's lines: the template's own formulas
    in every working column, Assumptions holding the numbers the engine priced with (the master's selling prices,
    RAM and storage rates, K, C and GST), drop-downs on what a buyer may change, and the engine's quote beside each
    line with a Check column. A line the engine couldn't price gets no formulas. Invented configs; the files' values
    are read at runtime only."""
    import re

    import openpyxl
    from openpyxl.utils import get_column_letter

    from purchase_agent.njt import lot_workbook, lots
    from purchase_agent.njt.pricing import _formula_text
    from purchase_agent.njt.vocabulary import clean

    def record(n, q):
        r = engine.price(q)
        t = r.targets
        return dict(record_id=f"m-d{n}", item_index=n, qty=5 + n, units=[], sheet="List", status=r.status, flags="",
                    labels=r.labels.model_dump() if r.labels else {}, item=f"line {n}", demand_match="none",
                    quote_as_is_inr=t["as_is"].quote_inr if "as_is" in t else None,
                    quote_grade_a_inr=t["grade_a"].quote_inr if "grade_a" in t else None,
                    extracted={"brand": q.brand, "model_raw": q.model, "raw_span": f"line {n}"})

    queries = [
        PriceQuery(**ROCE_BASE, model="Latitude 5490"),
        PriceQuery(**{**ROCE_BASE, "working": False, "cpu_gen": 10, "ram_gb": 16, "storage_gb": 512, "series": "premium"},
                   model="Latitude 7410"),
        PriceQuery(device_type="desktop", brand="Dell", model="OptiPlex 3060", cpu_vendor="intel", cpu_tier="i5",
                   cpu_gen=8, ram_gb=8, ram_type="ddr4", storage_gb=256, storage_type="ssd", working=True, gpu_gb=0),
        PriceQuery(**{**ROCE_BASE, "device_type": "aio"}, model="OptiPlex 7480 AIO"),  # the template has no all-in-ones
        PriceQuery(**{**ROCE_BASE, "brand": "Apple", "screen_in": 13.3}, model="MacBook Pro"),  # NJT's factor on CP
    ]
    q = lots.quote_lines([record(n, x) for n, x in enumerate(queries, start=1)])
    assert sum(line.priced for line in q) == 4, [(line.model, line.note) for line in q]
    path = lot_workbook.write(tmp_path / "q.xlsx", title="invented", lines=q, totals=lots.summary(q, CFG.cash_gst_factor),
                              cash_factor=CFG.cash_gst_factor, raw={}, layout=None, basis=[("Pricing", "invented")],
                              engine=engine)
    wb, tpl = openpyxl.load_workbook(path), openpyxl.load_workbook(engine.path)
    s, ts = wb["Summary"], tpl["Summary"]
    assert wb.sheetnames[:3] == ["Summary", "Assumptions", "Details"], wb.sheetnames
    assert [c.value for c in s[1]][:33] == [c.value for c in ts[1]][:33] and s["Q1"].value in (None, "")  # A..AG
    first = {t: next(r for r in range(2, ts.max_row + 1) if ts[f"B{r}"].value == t) for t in ("Laptop", "Desktop")}
    working = ["N", "O", *[get_column_letter(c) for c in range(18, 34)]]  # N, O and R..AG
    rows = {s[f"C{r}"].value: r for r in range(2, 2 + len(q))}
    for line in q:
        r = rows[f"{line.brand} {line.model}"]
        if not line.priced:
            assert s[f"N{r}"].value is None and s[f"R{r}"].value is None and s[f"AJ{r}"].value is None
            continue
        src = first["Desktop" if line.labels["type"] == "Desktop" else "Laptop"]
        mac = line.labels["type"] == "Mac"  # the interim rule (DEC-033): the factor on the base CP, not on SP
        for col in working:
            want = re.sub(rf"(\$[A-Z]{{1,3}}){src}(?![0-9])", rf"\g<1>{r}", _formula_text(ts[f"{col}{src}"].value))
            if mac and col in ("S", "V"):
                assert ("Mac_Factor" in s[f"{col}{r}"].value) == (col == "V"), (col, s[f"{col}{r}"].value)
                continue
            assert s[f"{col}{r}"].value == want, (col, r, s[f"{col}{r}"].value)
        assert s[f"P{r}"].value == "As Is" and s[f"AH{r}"].value == line.quote_as_is and s[f"AI{r}"].value == line.quote_grade_a
        assert str(s[f"AJ{r}"].value).startswith("=")  # Check: the formula's quote against the engine's

    def cells(book, name):
        sheet, ref = book.defined_names[name].attr_text.split("!")
        rng = book[sheet.strip("'")][ref.replace("$", "")]
        return [[c.value for c in row] for row in (rng if isinstance(rng, tuple) else ((rng,),))]

    assert set(tpl.defined_names.keys()) <= set(wb.defined_names.keys())
    keys = [clean(k) for k in cells(wb, "Grade_Keys")[0]]
    assert cells(wb, "K_by_Grade")[0] == [engine.k[k] for k in keys]
    assert cells(wb, "C_by_Grade")[0] == [engine.c[k] for k in keys] and cells(wb, "GST_Pct") == [[engine.gst]]
    for t in ("Laptop", "Desktop"):
        for kind, name in (("processor", f"{t}_Processor_SP"), ("ram", f"{t}_RAM_Price"), ("storage", f"{t}_SSD_Price")):
            assert [tuple(row) for row in cells(wb, name)] == [tuple(row) for row in engine.tables[t, kind]], name
    validated = {re.match(r"[A-Z]+", ref)[0] for dv in s.data_validations.dataValidation for ref in str(dv.sqref).split()}
    assert {"D", "F", "G", "I", "K", "P"} <= validated, validated


def test_cp_additions_and_interim_mac_rule(engine):
    """GPU and touch add the template's rupee amounts to the CP; Mac and Chromebook scale the base CP
    by the template's factors (NJT's interim rule, DEC-033) and change nothing else. Switched off,
    Mac and Chromebook go to Ask NJT; other offers price the same either way."""
    # Comparisons are reduced to booleans first, so a failure prints no prices (Hard rule 5).
    on, off = _with(engine), _with(engine, mac=False, chromebook=False)
    v = engine.variables
    plain = on.price(PriceQuery(**ROCE_BASE))
    assert plain.status == "priced"
    same = plain.targets == off.price(PriceQuery(**ROCE_BASE)).targets
    assert same, "switching the Mac/Chromebook rule off changed an offer that uses neither"

    for fields, added in (({"gpu_gb": 4}, 2 * v["GPU_Adj_per_2GB"]), ({"gpu_gb": 3}, v["GPU_Adj_per_2GB"]),
                          ({"touch": True}, v["Touch_Adj"])):
        got = on.price(PriceQuery(**{**ROCE_BASE, **fields}))
        assert got.status == "priced", (fields, got.status)
        for g in GRADES:
            a, b = got.targets[g], plain.targets[g]
            ok = a.base_cp == b.base_cp and math.isclose(a.cp_adj - b.cp_adj, added, abs_tol=1e-9)
            assert ok, f"{fields}, {g}: not the template's CP addition"

    for fields, factor in (
        ({"brand": "Apple", "model": "MacBook Pro", "cpu_vendor": "intel"}, "Mac_Factor"),
        ({"brand": "HP", "model": "Chromebook 14"}, "Chromebook_Factor"),
    ):
        q = PriceQuery(**{**ROCE_BASE, **fields})
        got = on.price(q)
        assert got.status == "priced" and "interim_rule" in got.flags, (got.status, got.reason)
        for g in GRADES:
            a, b = got.targets[g], plain.targets[g]
            scaled = a.base_sp == b.base_sp and math.isclose(a.base_cp, b.base_cp * v[factor], rel_tol=1e-12)
            assert scaled, f"{factor}, {g}: base CP isn't scaled by the factor"
            rest = (a.k, a.c, a.cp_adj, a.std_ram, a.std_ssd, a.ram_value, a.storage_value) == (
                b.k, b.c, b.cp_adj, b.std_ram, b.std_ssd, b.ram_value, b.storage_value)
            assert rest, f"{factor}, {g}: the factor changed more than the base CP"
        assert off.price(q).status == "ask_njt"


# --- legacy Proposal Form -----------------------------------------------------------------

FOLDER = ROOT / CFG.sheet_dir
FILES = sorted(FOLDER.rglob("*.xlsx")) if FOLDER.exists() else []


@pytest.fixture(scope="module", params=FILES, ids=lambda p: f"sheet{FILES.index(p)}")
def sheet(request):
    return PriceSheet(request.param, CFG)


def _close(a, b) -> bool:
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-6


def test_reproduces_every_sheet_row(sheet):
    rows = sheet.filled_rows()
    assert rows, "no filled Proposal Form rows to check against"
    problems = []
    for r, row, cached in rows:
        if bad := sheet.formula_mismatches(r):
            problems.append(f"row {r}: formula differs from row 5 in {bad}")
            continue
        got = sheet.price_labels(row)
        m = cached["M"]
        if isinstance(m, (int, float)):
            ok = (
                got.status == "priced" and _close(got.base, m)
                and _close(got.as_is_inr, cached["I"]) and _close(got.grade_a_inr, cached["J"])
            )
        elif m == "Ask NJT":
            ok = got.status == "ask_njt"
        elif m in (None, ""):
            ok = got.status == "blank"
        else:  # the RAM-check warning text
            ok = got.status == "impossible_config" and cached["K"] == m
        if not ok:  # statuses only: keep sheet prices out of terminal output
            problems.append(f"row {r}: {row}: sheet M is {type(m).__name__}, engine {got.status}")
    assert not problems, "\n".join(problems)


def _query(row: SheetRow) -> LegacyQuery | None:
    """The structured offer a trader would send for this sheet row, if its labels have one."""
    pk, rk, sk = (f(x) if x else None for f, x in (
        (processor_key, row.processor), (ram_key, row.ram), (storage_key, row.storage)))
    if not (pk and rk and sk):
        return None
    if pk[0] == "intel":
        tier, gen = pk[1], pk[2]
    elif pk[0] == "core_m":
        tier, gen = pk[1], None
    elif pk[0] == "ryzen":
        tier, gen = next(t for t, k in RYZEN_TIERS.items() if k == pk[1:]), None
    else:
        tier, gen = "pentium", None
    return LegacyQuery(
        device_type=row.type.lower(), brand=row.brand, cpu_tier=tier, cpu_gen=gen,
        ram_gb=rk[0], ram_type=rk[1], storage_gb=sk[0], storage_type="ssd" if sk[1] else "hdd",
        screen_in=screen_key(row.screen) if row.screen else None,
        gpu_gb=gpu_key(row.gpu) if row.gpu else None,
    )


def test_offers_never_price_differently_from_the_sheet(sheet):
    """Resolving offer fields through the vocabulary lands on the sheet row's price, or refuses
    (ask / Ask NJT) where a rule says so. It never prices differently from a priced row, and never
    prices a row the RAM check rejects. (A row the sheet can't price because it mixes laptop labels
    into a desktop row may still be priced from the desktop table's own labels.)"""
    priced, problems = 0, []
    for r, row, _ in sheet.filled_rows():
        if (q := _query(row)) is None:
            continue
        got, expected = sheet.price(q), sheet.price_labels(row)
        if got.status != "priced":
            continue
        priced += 1
        if expected.status == "priced" and got.variants[0].price != expected:
            problems.append(f"row {r}: {q} resolved to {got.variants[0].sheet_row}, price differs")
        if expected.status in ("impossible_config", "blank"):
            problems.append(f"row {r}: {q} priced, but the sheet gives {expected.status}")
    assert not problems, "\n".join(problems)
    assert priced, "the structured path priced none of the sheet rows"


BASE = dict(device_type="laptop", brand="Dell", cpu_tier="i5", cpu_gen=8, ram_gb=8,
            storage_gb=256, storage_type="ssd", screen_in=14.0)


@pytest.mark.parametrize("fields, status, n_variants", [
    ({}, "priced", 1),
    ({"cpu_gen": 10}, "priced", 1),                        # untyped RAM → DDR4 by the sheet's rule
    ({"cpu_gen": 10, "ram_type": "ddr3"}, "impossible_config", 1),  # the RAM check rejects it
    ({"cpu_gen": 6}, "priced", 2),                         # DDR3 or DDR4: priced both ways
    ({"cpu_tier": "ryzen_5", "cpu_gen": None}, "priced", 1),  # no generation: untyped RAM entry
    ({"cpu_gen": None}, "incomplete", 0),                  # generation must be asked
    ({"ram_gb": None, "storage_gb": None}, "incomplete", 0),
    ({"cpu_tier": "other"}, "ask_njt", 0),
    ({"brand": "Any"}, "ask_njt", 0),                      # never priced via the vendor-form "Any" row
])
def test_legacy_offer_rules(sheet, fields, status, n_variants):
    result = sheet.price(LegacyQuery(**{**BASE, **fields}))
    assert (result.status, len(result.variants)) == (status, n_variants), result.status


def test_legacy_13th_gen_needs_ddr5(sheet):
    """Untyped RAM on 13th gen resolves only to a DDR5 entry; while the sheet has none, Ask NJT."""
    has_ddr5 = (16.0, "ddr5") in sheet.vocab.index("LR").label
    result = sheet.price(LegacyQuery(**{**BASE, "cpu_gen": 13, "ram_gb": 16}))
    assert result.status == ("priced" if has_ddr5 else "ask_njt"), result.status


@pytest.mark.parametrize("model, brand", [
    ("T14 Gen 2", "Lenovo"), ("T480", "Lenovo"), ("E14", "Lenovo"), ("L14", "Lenovo"), ("X1 Carbon", "Lenovo"),
    ("445R G5", "HP"), ("445 G6", "HP"), ("840 G5", "HP"), ("x360 1030 G3", "HP"),
    ("5490", None), ("x360", None), ("P330", None), ("800 G3", None), ("M720q", None),
])
def test_a_laptop_number_written_alone_names_its_maker(model, brand):
    """DEC-138 (18 Nov, the first day on real traders): "T14 Gen 2" got "Laptop or desktop? Which brand?" and
    "445R G5" got laptop or desktop, brand and processor. A ThinkPad number alone is Lenovo's and an HP laptop number
    with its generation is HP's, so the device follows (DEC-080); a number any maker could use is still asked, and
    a desktop's (800 G3, M720q) stays a question."""
    from purchase_agent.njt.vocabulary import brand_from_number

    assert brand_from_number(model) == brand
    assert device_from_model(brand, model) == ("laptop" if brand else None)


def _offer(**fields):
    from purchase_agent.njt.extract import ExtractedItem

    blank = dict(item_index=0, raw_span="", references_previous=False, device_type="laptop", brand="Dell",
                 model_raw="Latitude 5490", cpu_vendor="intel", cpu_tier="i5", cpu_gen=8, ram_gb=8, ram_type=None,
                 storage_gb=256, storage_type="ssd", storage2_gb=None, storage2_type=None, screen_in=14, touch=False,
                 gpu=None, working="working", condition_raw=None, condition_norm="as_is", battery_raw=None,
                 display_raw=None, paint_raw=None, gpu_gb=0, paint_check=None, screen_check=None, battery_check=None,
                 qty=10, price_text=None, price_kind="unknown", gst_terms="cash", location=None, llm_confidence="high")
    return ExtractedItem(**{**blank, **fields})


def test_a_price_between_20k_and_50k_is_per_piece_unless_far_above_the_target(engine):
    """DEC-137 (18 Nov): "per piece or for the whole lot?" was asked of plain laptop prices. Between 20,000 and
    50,000 a price is per piece. It is read for the lot only when that gives at least 8,000 a piece and per piece
    would be more than twice the target; the offer's price is then the price a piece, flagged."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.pipeline import Pipeline

    pipe = Pipeline(get_settings(), engine, llm=None)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    target = pipe.item(m, "-0", _offer(price_text="15000", price_kind="per_unit"), versions).target_inr
    assert target, "the base offer wasn't priced"
    far = round(2.2 * target * CFG.gst_compare_divisors["cash"])  # more than twice the target, per piece
    if not 20000 <= far <= 50000:
        pytest.skip(f"the invented offer's target ({target:.0f}) puts the test price outside the band")
    for qty, unit, flag in ((2, far / 2, "lot_price_assumed_from_target"),  # 1.1 x target a piece: the lot's
                            (far // 8000 + 1, far, "per_piece_assumed_in_band"),  # under 8,000 a piece as a lot: per piece
                            (None, far, "per_piece_assumed_in_band")):  # no quantity: per piece
        r = pipe.item(m, "-1", _offer(price_text=str(far), qty=qty), versions)
        assert (r.their_price_inr, flag in r.flags) == (unit, True), (qty, r.their_price_inr, r.flags)
        assert "price_kind" not in (r.missing or "")
    near = pipe.item(m, "-2", _offer(price_text="21000", qty=2), versions)  # not twice the target: per piece
    assert near.their_price_inr == 21000 or 21000 > 2 * target * CFG.gst_compare_divisors["cash"], near.flags


def test_a_laptop_with_no_screen_written_takes_its_models_one_size(engine, monkeypatch):
    """DEC-138 (18 Nov): "Dell Latitude 5430" got "Screen size?". A laptop's screen, when not written, is its model's
    when the model's specs give exactly one size (the web check, DEC-095, searched once either way), flagged; a model
    sold in two sizes is still asked."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from purchase_agent.core.message import Message
    from purchase_agent.njt import specs
    from purchase_agent.pipeline import Pipeline

    sizes = {"dell latitude 5490": [14.0], "hp probook 450 g5": [15.6, 14.0]}

    def lookup(llm, name, cfg, cache_only=False):
        spec = specs.ModelSpec(found=True, model=name, device_type="laptop", processors=[], screen_sizes_in=sizes[name],
                               touch="unknown", graphics="unknown", ram_types=[], max_ram_gb=None, sources=[])
        return SimpleNamespace(parsed=spec, from_cache=True)

    monkeypatch.setattr(specs, "lookup", lookup)
    pipe = Pipeline(get_settings(), engine, llm=object(), check_specs=True)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    one = pipe.item(m, "-1", _offer(screen_in=None, price_text="15000", price_kind="per_unit"), versions)
    assert "screen_from_model" in one.flags and "screen_in" not in (one.missing or ""), (one.flags, one.missing)
    two = pipe.item(m, "-2", _offer(screen_in=None, brand="HP", model_raw="ProBook 450 G5", price_text="15000",
                                    price_kind="per_unit"), versions)
    assert "screen_from_model" not in two.flags and "screen_in" in (two.missing or ""), (two.flags, two.missing)


# --- The ERP's names (DEC-195, DEC-196, DEC-199): an invented names table, no NJT values ------------------------

def _erp():
    from purchase_agent.njt import erp_map as em
    v, z, d = [True, True], [False, False], [False, True]  # a value in both columns, at 0, the desktop column only
    attrs = {
        em.PROCESSOR: {"CORE I5 - 8TH GEN": v, "Core i5 - 4th Gen": v, "AMD RYZEN 5": v, "RYZEN 5": v,
                       "AMD Ryzen 5 - 5000 Series": v, "Intel Celeron N4100": v},
        em.RAM: {"8 GB": v, "8 GB DDR4": v, "32 GB": z, "32 GB DDR4": v, "4 GB DDR3": v, "NO RAM": z, "12 GB": z},
        em.STORAGE: {"256 GB SSD": v, "256 GB": v, "1 TB": v, "1 TB HDD": v, "500 GB-256 GB SSD": v, "NO DISK": z},
        em.MODEL: {"T480": v, "T480 TOUCH": v, "PB 450 G7(I5)": v, "PB 450 G7": z, "Optiplex 7010 SFF": d, "X999": z},
    }
    models = {"T480": {"brand": "Lenovo", "uses": 9}, "PB 450 G7(I5)": {"brand": "HP", "uses": 3}}
    return em, em.ErpNames(attrs, models)


def _q(**kw):
    base = dict(device_type="laptop", brand="Lenovo", model="ThinkPad T480", cpu_vendor="intel", cpu_tier="i5",
                cpu_gen=8, ram_gb=8, storage_gb=256, storage_type="ssd", touch=False)
    return PriceQuery(**{**base, **kw})


@pytest.mark.parametrize("kw, field, name", [
    ({}, "Processor Type1", "CORE I5 - 8TH GEN"),  # the ERP's own spelling, matched without case
    ({}, "RAM Capacity", "8 GB DDR4"),  # 5th gen and later: the file's DDR4 row, nothing written
    ({"ram_type": "ddr3"}, "RAM Capacity", "8 GB DDR4"),  # the file's rule, whatever was written
    ({"ram_gb": 32}, "RAM Capacity", "32 GB DDR4"),  # the plain row at 0 doesn't matter: the DDR4 row is used
    ({"cpu_gen": 4, "ram_gb": 4, "ram_type": "ddr3"}, "RAM Capacity", "4 GB DDR3"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "cpu_vendor": "amd"}, "RAM Capacity", "8 GB"),  # AMD: the plain row
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "cpu_vendor": "amd", "ram_type": "ddr4"}, "RAM Capacity", "8 GB DDR4"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "cpu_vendor": "amd", "ram_type": "ddr5"}, "RAM Capacity", "8 GB DDR4"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": 5, "cpu_vendor": "amd"}, "Processor Type1", "AMD Ryzen 5 - 5000 Series"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "cpu_vendor": "amd"}, "Processor Type1", "AMD RYZEN 5"),
    ({}, "Storage Capacity", "256 GB SSD"),
    ({"storage_gb": 1000, "storage_type": "hdd"}, "Storage Capacity", "1 TB"),
    ({"storage_gb": 500, "storage_type": "hdd", "storage2_gb": 256, "storage2_type": "ssd"}, "Storage Capacity",
     "500 GB-256 GB SSD"),
    ({}, "MODEL", "T480"),
    ({"touch": True}, "MODEL", "T480 TOUCH"),  # the touch answer picks the touch row
    ({"brand": "HP", "model": "ProBook 450 G7"}, "MODEL", "PB 450 G7(I5)"),  # the ERP's short form, the i5's row
    ({"device_type": "desktop", "brand": "Dell", "model": "OptiPlex 7010 SFF"}, "MODEL", "Optiplex 7010 SFF"),
])
def test_erp_names_for_an_offer(kw, field, name):
    em, names = _erp()
    r = em.map_offer(_q(**kw), names, CFG)
    got = r.model if field == em.MODEL else r.attributes.get(field)
    assert got == name, (got, r.problems, r.missing)
    assert not r.problems and r.priceable, (r.problems, r.missing)


@pytest.mark.parametrize("kw, attribute, name, issue", [
    ({"ram_gb": 12}, "RAM Capacity", "12 GB DDR4", "missing_in_erp"),  # 8th gen needs the DDR4 row: NJT adds it
    ({"cpu_tier": "celeron", "cpu_gen": None}, "Processor Type1", "Intel Celeron", "missing_in_erp"),
    ({"brand": "HP", "model": "ProBook 450 G7", "cpu_tier": "i7"}, "MODEL", "PB 450 G7", "no_value"),  # not the i5 row
    ({"brand": None, "model": "X999"}, "MODEL", "X999", "no_value"),  # the row is there at 0
    ({"model": "Latitude 9999", "brand": "Dell"}, "MODEL", "Latitude 9999", "missing_in_erp"),
])
def test_erp_gaps_name_what_njt_should_add(kw, attribute, name, issue):
    """DEC-196: a value the ERP lacks is never priced from another row: the engine prices the offer and NJT is told
    exactly what to add. Another processor's model row never stands in (an i7 offer, the ERP holding only the i5's)."""
    em, names = _erp()
    r = em.map_offer(_q(**kw), names, CFG)
    assert not r.priceable
    assert any(p.attribute == attribute and p.name == name and p.issue == issue for p in r.problems), r.problems


@pytest.mark.parametrize("kw", [{"ram_gb": 0, "storage_gb": 0}, {"ram_gb": 0}, {"storage_gb": 0}])
def test_a_barebone_goes_to_the_engine(kw):
    """28 Nov: every barebone (no RAM or no disk) is priced on the engine; nothing for NJT to add."""
    em, names = _erp()
    r = em.map_offer(_q(**kw), names, CFG)
    assert r.engine_only == "barebone" and not r.priceable and not r.problems


def test_erp_asks_what_the_trader_hasnt_given():
    """No model, no generation: asked as today, never an ERP gap (DEC-196: the model asked once, then the engine)."""
    em, names = _erp()
    r = em.map_offer(_q(model=None, cpu_gen=None), names, CFG)
    assert {"model", "cpu_gen"} <= set(r.missing) and not r.problems


# --- The ERP's price in the pipeline (DEC-195, DEC-196, DEC-198): a stand-in for the API, invented names ------------

def _erp_pricing(on=True, unavailable=False, grade_a=None):
    from purchase_agent.njt import erp_map as em
    from purchase_agent.njt import erp_pricing as ep
    names = {"version": "t", "models": {"5490": {"brand": "Dell", "uses": 4}},
             "attributes": {em.PROCESSOR: {"Core i5 - 8th Gen": [True, True]}, em.RAM: {"8 GB DDR4": [True, True]},
                            em.STORAGE: {"256 GB SSD": [True, True]}, em.MODEL: {"5490": [True, False], "X999": [False, False]}}}
    calls = []

    def price_batch(payloads):
        calls.append(payloads)
        if unavailable:
            raise ep.ErpUnavailable("the ERP didn't answer (ConnectTimeout)")
        return [{"status": "success", "base_cost": 20000.0, "selling_price": 33899.0,
                 **({"grade_a_cost": grade_a} if grade_a else {})} for _ in payloads]

    erp = ep.ErpPricing(get_settings(), price_batch=price_batch, load_names=lambda: names)
    erp.cfg["source"] = "erp" if on else "engine"
    # never the agent's own cache: these invented names would stand in for the ERP's whenever it doesn't answer
    erp.cfg["names_cache"] = str(Path(tempfile.mkdtemp()) / "erp_names.json")
    return erp, calls


def _priced(engine, erp, **fields):
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.pipeline import Pipeline

    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    item = _offer(**{"price_text": "15000", "price_kind": "per_unit", **fields})
    return (Pipeline(get_settings(), engine, llm=None, erp=erp).item(m, "-0", item, versions),
            Pipeline(get_settings(), engine, llm=None).item(m, "-0", item, versions))


def test_the_erps_as_is_price_replaces_the_engines(engine):
    """With the ERP on, an As Is offer's target is the ERP's price (cash: the quote / the cash factor, as the engine's,
    DEC-054); Grade A stays the engine's until NJT adds it (DEC-198), on the offer and in the Offers Log."""
    erp, calls = _erp_pricing()
    r, alone = _priced(engine, erp)
    assert alone.target_inr, "the engine didn't price the invented offer"
    assert (r.price_source, r.quote_inr, r.target_inr) == ("ERP", 20000.0, round(20000.0 / CFG.cash_gst_factor, 2))
    assert "erp_priced" in r.flags and r.target_grade_a_inr == alone.target_grade_a_inr and len(calls) == 1
    a, alone_a = _priced(engine, erp, condition_norm="grade_a")
    assert (a.target_inr, a.price_source) == (alone_a.target_inr, "engine: Grade A isn't in the ERP yet")


@pytest.mark.parametrize("switched_on", [True, False])
def test_the_erps_grade_a_price_replaces_the_engines_once_the_api_gives_it(engine, switched_on):
    """DEC-233 (1-2 Dec): once NJT's API returns a Grade A price, a Grade A offer's target is the ERP's (cash: the quote
    / 1.18, GST at 18% as NJT said, where As Is is / 1.09), and an As Is offer shows it as its Grade A target too; with
    erp_pricing.grade_a false, or an API that doesn't give it (the test above), Grade A stays the engine's."""
    erp, _ = _erp_pricing(grade_a=23000.0)
    erp.cfg["grade_a"] = switched_on
    a, alone_a = _priced(engine, erp, condition_norm="grade_a")
    r, alone = _priced(engine, erp)
    assert alone_a.target_inr and alone.target_grade_a_inr, "the engine didn't price the invented offer"
    erps = round(23000.0 / 1.18, 2)
    assert get_settings().erp_pricing["grade_a_cash_factor"] == 1.18 != CFG.cash_gst_factor
    if switched_on:
        assert (a.price_source, a.quote_inr, a.target_inr) == ("ERP", 23000.0, erps)
        assert "grade_a_from_engine" not in a.flags and r.target_grade_a_inr == erps
    else:
        assert (a.price_source, a.target_inr) == ("engine: Grade A isn't in the ERP yet", alone_a.target_inr)
        assert "grade_a_from_engine" in a.flags and r.target_grade_a_inr == alone.target_grade_a_inr
    assert r.target_inr == round(20000.0 / CFG.cash_gst_factor, 2) and r.price_source == "ERP"


@pytest.mark.parametrize("on, unavailable, model, source, flag, gap", [
    (True, False, "X999", "engine: MODEL X999 has no laptop price in the ERP", "erp_value_missing", "X999"),
    (True, True, "Latitude 5490", "engine: the ERP didn't price it: the ERP didn't answer (ConnectTimeout)",
     "erp_unavailable", None),
    (False, False, "Latitude 5490", "engine", None, None),
])
def test_the_engine_prices_what_the_erp_cant(engine, on, unavailable, model, source, flag, gap):
    """DEC-196: a value the ERP lacks, or an ERP that doesn't answer, leaves the engine's target, says why, and names
    the value for NJT (one Escalations row per value); with the switch off the ERP is never asked."""
    erp, calls = _erp_pricing(on=on, unavailable=unavailable)
    r, alone = _priced(engine, erp, model_raw=model)
    assert r.target_inr == alone.target_inr and r.price_source == source, (r.price_source, r.flags)
    assert flag is None or flag in r.flags
    assert [g["name"] for g in r.erp_gaps] == ([gap] if gap else [])
    if not on or gap:
        assert not calls  # off: never asked; a value the names say is missing: nothing to ask


def test_one_escalation_row_per_missing_erp_value(tmp_path):
    """DEC-196: however many offers wait on a value, it is one Escalations row, counting them; once the ERP holds it
    the row says so, and an offer needing it again opens it again."""
    from purchase_agent.core.store import Store
    from purchase_agent.njt import erp_pricing as ep

    store = Store(tmp_path / "t.db")
    gap = {"key": "MODEL|x999|laptop_value", "attribute": "MODEL", "name": "X999", "issue": "no_value",
           "column": "laptop_value"}
    for offer, at in (("o1", "2026-11-28T10:00:00+05:30"), ("o2", "2026-11-28T11:00:00+05:30"),
                      ("o1", "2026-11-28T12:00:00+05:30"), ("o3", "2026-11-29T09:00:00+05:30")):
        store.add_gap(gap, offer, at)
    rows = ep.gap_rows(store.gaps(unsynced_only=True))
    assert len(rows) == 1 and rows[0]["offer_id"] == "erp-gap:MODEL|x999|laptop_value"
    assert "3 offers" in rows[0]["summary"] and "2026-11-29" in rows[0]["summary"] and rows[0]["date"] == "2026-11-28"
    store.mark_gaps_synced([gap["key"]])
    assert not store.gaps(unsynced_only=True)
    store.close_gap(gap["key"], "2026-11-30T10:00:00+05:30")
    done = ep.gap_rows(store.gaps(unsynced_only=True))[0]
    assert done["summary"].startswith("Added in the ERP") and done["suggested_next_step"].startswith("Nothing")
    store.add_gap(gap, "o4", "2026-12-01T10:00:00+05:30")
    assert not store.gaps()[0].get("closed_at")


def test_every_brand_is_priced_at_the_same_formula(engine):
    """DEC-214 (29 Nov): the template has no brand term, so another brand's laptop gets a Dell's price at the same
    config; with priced_brands listed, as before 29 Nov, other brands are Ask NJT. Compared as booleans (Hard rule 5)."""
    dell = engine.price(PriceQuery(**ROCE_BASE))
    for brand in ("Asus", "Acer", "MSI", "Samsung"):
        other = engine.price(PriceQuery(**{**ROCE_BASE, "brand": brand}))
        same = other.status == "priced" and other.targets == dell.targets
        assert same, brand
    listed = copy.copy(engine)
    listed.cfg = CFG.model_copy(update={"priced_brands": ["Dell", "HP", "Lenovo"]})
    assert listed.price(PriceQuery(**{**ROCE_BASE, "brand": "Asus"})).status == "ask_njt"


def test_a_models_brand_comes_from_the_erp_or_is_asked(engine):
    """DEC-214: while the ERP prices, a bare number the ERP holds under one brand ("5490", its Dell) takes that brand
    and isn't asked it; one it doesn't hold, or holds under two brands, is asked the brand. Invented names."""
    from purchase_agent.njt import erp_map as em

    erp, _ = _erp_pricing()
    r, _ = _priced(engine, erp, brand=None, model_raw="5490")
    assert "brand_from_erp_model" in r.flags and "brand" not in (r.missing or ""), (r.flags, r.missing)
    unknown, _ = _priced(engine, erp, brand=None, model_raw="7777")
    assert "brand" in (unknown.missing or "") and "brand_from_erp_model" not in unknown.flags, unknown.missing
    _, names = _erp()
    two = em.ErpNames({**names.attributes, em.MODEL: {**names.attributes[em.MODEL], "Latitude 840": [True, True],
                                                      "EliteBook 840": [True, True]}},
                      {**names.models, "Latitude 840": {"brand": "Dell"}, "EliteBook 840": {"brand": "HP"}})
    req = em.map_offer(_q(brand=None, model="840"), two, CFG)
    assert "brand" in req.missing and not req.problems, (req.missing, req.problems)
    assert "brand" in em.map_offer(_q(brand=None, model="7777"), two, CFG).missing  # not in the ERP at all


def test_while_the_erp_prices_only_what_it_prices_by_is_asked(engine):
    """DEC-215 (29 Nov): an offer naming a model the ERP holds, As Is, isn't asked the screen size, touch or the RAM
    type (the model's value carries them, the ERP uses none): the ERP prices it, the engine's Grade A target kept for
    the buyer on assumed specs (DEC-174). A detail the ERP needs (the RAM) is asked without the engine's extras.
    DEC-229 (1 Dec, NJT): the model's value covers its graphics card too, so it isn't asked; erp_pricing.also_ask
    brings it back as one question, for when NJT adds it. Invented names and prices."""
    erp, calls = _erp_pricing()
    bare = dict(model_raw="5490", screen_in=None, touch=None, gpu_gb=None, ram_type=None)
    r, alone = _priced(engine, erp, **bare)
    assert "touch" in (alone.missing or "") and "screen_in" in (alone.missing or ""), alone.missing  # the engine's
    assert r.price_source == "ERP" and r.quote_inr == 20000.0 and len(calls) == 1, (r.price_source, r.missing)
    assert not r.missing, r.missing  # never the screen, touch, RAM type or graphics card
    assert r.target_grade_a_inr and "grade_a_on_assumed_specs" in r.flags, r.flags
    ram, _ = _priced(engine, erp, **{**bare, "ram_gb": None})
    assert ram.missing == "ram_gb" and len(calls) == 1, ram.missing  # nothing sent yet
    erp.cfg["also_ask"] = ["gpu_gb"]  # once NJT prices the graphics card apart
    gpu, _ = _priced(engine, erp, **bare)
    assert gpu.missing == "gpu_gb", gpu.missing


@pytest.mark.parametrize("fields, why", [
    ({"model_raw": "X999"}, "a model the ERP holds at 0: the engine prices it"),
    ({"condition_norm": "grade_a"}, "Grade A: the engine's (DEC-198)"),
    ({"ram_gb": 0}, "a barebone: the engine's (DEC-209)"),
])
def test_the_engines_questions_when_the_engine_prices(engine, fields, why):
    """DEC-215: an offer the engine prices (a value the ERP lacks, Grade A, a barebone) is asked what the engine
    needs, the screen and touch included, as before."""
    erp, _ = _erp_pricing()
    r, _ = _priced(engine, erp, **{"model_raw": "5490", "screen_in": None, "touch": None, **fields})
    assert {"screen_in", "touch"} <= set((r.missing or "").split(", ")), (why, r.missing)


def test_touch_is_asked_only_when_the_erp_prices_it_apart(engine):
    """DEC-215: the ERP holds a touch and a plain row of a model (two values): touch is asked, and the answer picks the
    row; a model with one row isn't asked it. Invented names."""
    from purchase_agent.njt import erp_map as em

    erp, calls = _erp_pricing()
    names = erp._load_names()
    names["attributes"][em.MODEL]["5490 TOUCH"] = [True, False]
    erp._load_names = lambda: names
    r, _ = _priced(engine, erp, model_raw="5490", touch=None, screen_in=None)
    assert "touch" in r.missing.split(", ") and "screen_in" not in r.missing and not calls, r.missing
    t, _ = _priced(engine, erp, model_raw="5490", touch=True, screen_in=None)
    assert t.price_source == "ERP" and calls[-1][0]["model"] == "5490 TOUCH", (t.price_source, calls)


@pytest.mark.parametrize("text, tier, want", [
    ("Intel(R) Core(TM) i5-10310U", None, ("i5", 10)), ("Core i5 8365U", "i5", ("i5", 8)),
    ("i7-1165G7", None, ("i7", 11)), ("i5-6500", "i5", ("i5", 6)), ("i3-2120", None, ("i3", 2)),
    ("i5 1000 pcs", None, None),  # no maker's letter, no dash: a quantity, not a processor
    ("i5 8th 8/256", None, None), ("i5-8350U / i7-8650U", None, None), ("i5-8350U / i7-8650U", "i5", ("i5", 8)),
])
def test_a_processor_numbers_generation_is_read(text, tier, want):
    """DEC-220 (F1; a picture's "Intel(R) Core(TM) i5-10310U" left without a generation, then filled in as 8th from
    NJT's model table): a processor number written gives its generation; two that differ give none."""
    from purchase_agent.njt.vocabulary import gen_from_processor_number
    assert gen_from_processor_number(text, tier) == want


def test_an_offers_processor_number_gives_its_generation():
    """DEC-220 (F1): a text offer too. Invented offer."""
    from purchase_agent.njt.normalise import normalise
    n = normalise(_offer(cpu_gen=None, raw_span="ThinkPad X390 i5-10310U 8/256 16 pcs"), CFG)
    assert n.query.cpu_gen == 10 and "gen_from_processor_number" in n.flags, (n.query.cpu_gen, n.flags)
    stated = normalise(_offer(cpu_gen=8, raw_span="ThinkPad X390 i5-10310U 8th gen"), CFG)
    assert stated.query.cpu_gen == 8 and "gen_from_processor_number" not in stated.flags  # what the reader read stands


@pytest.mark.parametrize("model, device", [
    ("HP PRO 400 G4", "desktop"), ("Dell Vostro 3669", "desktop"), ("Vostro 3591", "laptop"),
    ("Acer Veriton M4660G", "desktop"), ("HP 280 G3", "desktop"), ("HP Desktop Pro A G3", "desktop"),
    ("Latitude 5490", "laptop"),
])
def test_desktop_families_a_list_doesnt_call_desktops(model, device):
    """DEC-220 (F3; 157 of a picture's 202 barebone desktops priced as laptops): desktop families are desktops."""
    from purchase_agent.njt import lots
    assert lots.device_from_words(None, model) == device


def test_an_erp_priced_lot_line_shows_the_erps_price(engine, tmp_path):
    """DEC-220 (E1): in a lot's quotation, a line the ERP priced (or a fixed value) shows that price, the grade choosing
    between the agent's two quotes, never the template's formulas (they would work out the engine's): the lot's total
    is the ERP's. A line the engine priced keeps the template's formulas. Invented lines."""
    import openpyxl

    from purchase_agent.njt import lot_workbook, lots

    def record(n, q, source):
        t = engine.price(q).targets
        return dict(record_id=f"m-d{n}", item_index=n, qty=3, units=[], sheet="List", status="priced", flags="",
                    labels=engine.price(q).labels.model_dump(), item=f"line {n}", demand_match="none",
                    quote_as_is_inr=20000.0 if source == "ERP" else t["as_is"].quote_inr,
                    quote_grade_a_inr=t["grade_a"].quote_inr, price_source=source,
                    extracted={"brand": q.brand, "model_raw": q.model, "raw_span": f"line {n}"})

    q = lots.quote_lines([record(1, PriceQuery(**ROCE_BASE, model="Latitude 5490"), "ERP"),
                          record(2, PriceQuery(**ROCE_BASE, model="Latitude 5480"), "engine: a barebone")])
    path = lot_workbook.write(tmp_path / "q.xlsx", title="invented", lines=q, totals=lots.summary(q, CFG.cash_gst_factor),
                              cash_factor=CFG.cash_gst_factor, raw={}, layout=None, basis=[("Pricing", "invented")],
                              engine=engine)
    s = openpyxl.load_workbook(path)["Summary"]
    rows = {s[f"C{r}"].value: r for r in range(2, 4)}
    erp, own = rows["Dell Latitude 5490"], rows["Dell Latitude 5480"]
    assert s[f"N{erp}"].value == f'=IF($P{erp}="Grade A",AI{erp},AH{erp})' and s[f"R{erp}"].value is None, s[f"N{erp}"].value
    assert s[f"AH{erp}"].value == 20000.0 and s[f"AP{erp}"].value == "ERP"
    assert str(s[f"R{own}"].value).startswith("=") and "AH" not in str(s[f"N{own}"].value)  # the engine's: the template


def test_the_model_is_asked_only_when_none_was_named_and_once(engine):
    """DEC-210: while the ERP prices, an offer naming no model is missing which_model (asked in the first message);
    one naming a model isn't; once asked and not given, the offer is priced on the engine and never asked again,
    an answer to another question keeping it so."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.pipeline import Pipeline

    erp, _ = _erp_pricing()
    pipe = Pipeline(get_settings(), engine, llm=None, erp=erp)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    bare = pipe.decided(pipe.item(m, "-0", _offer(model_raw=None, price_text="15000", price_kind="per_unit"), versions))
    assert "which_model" in bare.missing and bare.outcome == "incomplete", (bare.missing, bare.outcome)
    named = pipe.item(m, "-1", _offer(price_text="15000", price_kind="per_unit"), versions)
    assert "which_model" not in (named.missing or "")
    given_up = pipe.assumed(m, bare.model_dump(), ["which_model"])
    assert given_up and "which_model" not in (given_up.missing or "") and "model_not_given" in given_up.flags
    assert given_up.target_inr and given_up.price_source.startswith("engine"), given_up.price_source
    answer = {**given_up.extracted, "qty": 30, "cpu_gen": None}  # an answer: the quantity, the rest left out
    later = pipe.carried(m, {**given_up.model_dump(), "extracted": answer}, given_up.extracted, given_up.flags)
    assert later and "which_model" not in (later.missing or "") and "model_not_given" in later.flags
    off = Pipeline(get_settings(), engine, llm=None).item(m, "-2", _offer(model_raw=None, price_text="15000",
                                                                         price_kind="per_unit"), versions)
    assert "which_model" not in (off.missing or "")  # the engine alone never asks it


def test_an_old_i3_is_not_bought_alone_and_500_a_unit_in_a_lot(engine):
    """DEC-201, DEC-210: a single i3 of 5th gen or older is not bought (the Offers Log only, its own reply); in a lot it
    counts at lots.old_i3_unit_inr a unit, whatever the ERP or the engine says; a 6th gen is priced as any."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.pipeline import Pipeline

    pipe = Pipeline(get_settings(), engine, llm=None)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    old = pipe.decided(pipe.item(m, "-0", _offer(cpu_tier="i3", cpu_gen=4, ram_type="ddr3", price_text="3500",
                                                 price_kind="per_unit"), versions))
    assert (old.outcome, old.tab) == ("not_bought", "Offers Log") and "old_i3_not_bought" in old.flags, old.outcome
    newer = pipe.decided(pipe.item(m, "-1", _offer(cpu_tier="i3", cpu_gen=6, price_text="9000", price_kind="per_unit"),
                                   versions))
    assert newer.outcome != "not_bought"
    row = pipe.item(m, "-2", _offer(cpu_tier="i3", cpu_gen=3, ram_type="ddr3"), versions, listed=True)
    unit = get_settings().lots["old_i3_unit_inr"]
    assert (row.quote_as_is_inr, row.quote_grade_a_inr) == (unit, unit) and "old_i3_lot_value" in row.flags
    assert row.price_source.startswith("fixed")


def test_a_stock_lists_rows_go_to_the_erp_in_one_call(engine):
    """DEC-197: with the ERP on, a list's rows are priced by the ERP line by line, all asked in one call before they are
    priced; each row says whose price it is."""
    from datetime import datetime, timezone

    from purchase_agent.core.message import Message
    from purchase_agent.pipeline import Pipeline

    erp, calls = _erp_pricing()
    pipe = Pipeline(get_settings(), engine, llm=None, erp=erp)
    m = Message(message_id="m", source="live", chat_id="c", chat_name="c", sender=None, sender_role="trader",
                direction="inbound", sent_at=datetime.now(timezone.utc), text="", msg_type="text")
    versions = dict(model="stub", prompt_version="stub", intent="new_offer")
    rows = [_offer(qty=5), _offer(qty=7, ram_gb=None)]  # the second leaves its RAM to the list's assumptions
    pipe._prefetch_erp(rows)
    out = [pipe.item(m, f"-{n}", it, versions, listed=True) for n, it in enumerate(rows)]
    assert len(calls) == 1, calls
    assert out[0].quote_as_is_inr == 20000.0 and out[0].price_source == "ERP", (out[0].quote_as_is_inr, out[0].price_source)


@pytest.mark.parametrize("text, now, kept, changed", [
    # 20 Nov: answers whose readings carried the other offer's specs, copied from the chat around them
    ("Cash I have 200 quantity", {"device_type": "aio", "ram_gb": 8.0, "storage_gb": 256.0, "gst_terms": "cash", "qty": 200},
     {"device_type": "desktop", "ram_gb": 0.0, "storage_gb": 0.0}, {"gst_terms": "cash", "qty": 200}),
    ("No scratches no marks Cash If gst want 18% extra", {"ram_gb": 0.0, "storage_gb": 0.0, "gst_terms": "plus_gst"},
     {"ram_gb": 8.0, "storage_gb": 256.0}, {"gst_terms": "plus_gst"}),
    # what an answer does say still changes the offer
    ("No PROCESSOR no ram No hard disk", {"ram_gb": 0.0, "storage_gb": 0.0}, {}, {"ram_gb": 0.0, "storage_gb": 0.0}),
    ("16/512 hai sir", {"ram_gb": 16.0, "storage_gb": 512.0}, {}, {"ram_gb": 16.0, "storage_gb": 512.0}),
    ("i7 10th gen", {"cpu_tier": "i7", "cpu_gen": 10}, {}, {"cpu_tier": "i7", "cpu_gen": 10}),
    ("all in one sir", {"device_type": "aio"}, {}, {"device_type": "aio"}),
])
def test_an_answer_changes_only_the_specs_its_message_says(text, now, kept, changed):
    """DEC-211 (20 Nov: a desktop and an all-in-one offered minutes apart; each answer's reading copied the other's
    device, RAM and disk from the chat, so each offer took the other's): an answer laid over an offer changes a spec
    only when its own message says something of it; the rest of what it says (terms, quantity) as before."""
    from purchase_agent.pipeline import carry_over, evidenced

    before = {"device_type": "desktop" if "ram_gb" in kept and kept["ram_gb"] == 0.0 else "aio",
              "ram_gb": 0.0 if kept.get("ram_gb") == 0.0 else 8.0, "storage_gb": 0.0 if kept.get("storage_gb") == 0.0 else 256.0,
              "cpu_tier": "i5", "cpu_gen": 8, "gst_terms": "unknown", "qty": None}
    reading = {**{k: None for k in before}, **now}
    merged = carry_over(before, evidenced(reading, before, text)[0])
    assert {k: merged[k] for k in kept} == kept and {k: merged[k] for k in changed} == changed, merged

