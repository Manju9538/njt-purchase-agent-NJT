"""The pricing engines reproduce every sheet-computed price in data/raw/pricing/, read at runtime.

ROCE engine (DEC-019, DEC-031): NJT's quotation template and the private copies in roce/oracles/
(invented rows, recalculated by LibreOffice), each checked against its own tables.
Legacy engine: the old vendor Proposal Form and its private copies.
Tests skip when the sheets are absent. No sheet values are stored here.
"""

import copy
import math

import pytest

from purchase_agent.config import ROOT, PricingExtrasConfig, get_settings
from purchase_agent.njt.pricing import COLUMNS, GRADES, PriceQuery, PriceTemplate, RowLabels, target_for
from purchase_agent.njt.pricing_legacy import PriceQuery as LegacyQuery
from purchase_agent.njt.pricing_legacy import PriceSheet, SheetRow
from purchase_agent.njt.vocabulary import (
    RYZEN_TIERS, gpu_key, processor_key, ram_key, screen_key, storage_key,
)

CFG = get_settings().pricing

# --- ROCE template ------------------------------------------------------------------------

TEMPLATE = ROOT / CFG.template_path
TEMPLATES = [TEMPLATE, *sorted(TEMPLATE.parent.glob("oracles/*.xlsx"))] if TEMPLATE.exists() else []


@pytest.fixture(scope="module", params=TEMPLATES, ids=lambda p: f"template{TEMPLATES.index(p)}")
def template(request):
    return PriceTemplate(request.param, CFG)


def _with(template: PriceTemplate, **extras) -> PriceTemplate:
    """The same loaded template under other pricing.extras switches."""
    t = copy.copy(template)
    t.cfg = CFG.model_copy(update={"extras": PricingExtrasConfig(**extras)})
    return t


def test_template_reproduces_every_row(template):
    """Every filled Summary row: the quote exactly, and each value it's built from. Google's cached
    intermediates differ from a recalculation by ~1e-10 relative (K is a long fraction); the
    quotes are identical."""
    rows = template.filled_rows()
    assert rows, "no filled Summary rows to check against"
    problems = []
    for r, labels, grade, cached in rows:
        if bad := template.formula_mismatches(r):
            problems.append(f"row {r}: formula differs from the contract in {bad}")
            continue
        got = template.quote_row(labels, grade)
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
    return PriceQuery(
        device_type=labels.type.lower(), brand="Dell", cpu_tier=tier, cpu_gen=gen,
        ram_gb=rk[0], ram_type=rk[1], storage_gb=sk[0], storage_type="ssd" if sk[1] else "hdd",
        screen_in=labels.display, series=series if series in ("premium", "mid", "entry") else None,
        working=(labels.working or "").lower() != "not working", gpu_gb=0,
    )


def _refusal(template: PriceTemplate, labels: RowLabels, q: PriceQuery) -> str | None:
    """The agreed rule that refuses to price this row's offer, if any."""
    gen = template.generation(labels.type, labels.processor)
    if gen >= CFG.ram_ddr5_from_gen and q.ram_type != "ddr5":
        return "impossible_config"  # the old sheet's RAM check (DEC-031)
    if q.cpu_tier == "pentium":
        return "ask_njt"  # P16
    if q.cpu_tier in ("i3", "i5", "i7") and q.cpu_gen is None and CFG.missing_cpu_gen == "ask":
        return "incomplete"  # P14
    return None


def test_offers_price_like_the_template(template):
    """Offer fields resolved through the vocabulary land on the sheet row's quote for both grades,
    or are refused by an agreed rule (the old RAM check, P14, P16). Never a different price, and
    never refused for any other reason."""
    priced, problems = 0, []
    for r, labels, _, _ in template.filled_rows():
        if (q := _roce_query(labels)) is None:
            continue
        got, refusal = template.price(q), _refusal(template, labels, q)
        if refusal or got.status != "priced":
            if got.status != refusal:
                problems.append(f"row {r}: {got.status} ({got.reason}), expected {refusal or 'priced'}")
            continue
        priced += 1
        for g, grade in GRADES.items():
            if got.targets[g] != template.quote_row(labels, grade):  # labels only: no prices printed
                problems.append(f"row {r}: {q} resolved to {got.labels}, {g} quote differs")
    assert not problems, "\n".join(problems)
    assert priced, "the structured path priced none of the template rows"


ROCE_BASE = dict(device_type="laptop", brand="Dell", cpu_tier="i5", cpu_gen=8, ram_gb=8, ram_type="ddr4",
                 storage_gb=256, storage_type="ssd", screen_in=14.0, series="mid", working=True, gpu_gb=0)


@pytest.mark.parametrize("fields, status, ram, storage, note", [  # note: a flag or a missing field
    ({}, "priced", (8.0, "ddr4"), (256.0, True), None),
    ({"ram_type": None, "cpu_gen": 5}, "priced", (8.0, "ddr3"), None, "ram_type_from_gen_rule"),  # DEC-021
    ({"ram_type": None, "cpu_gen": 6}, "priced", (8.0, "ddr4"), None, "ram_type_from_gen_rule"),
    ({"ram_type": None, "cpu_gen": 12}, "priced", (8.0, "ddr4"), None, "ram_type_from_gen_rule"),
    ({"ram_type": "ddr3", "cpu_gen": 6}, "priced", (8.0, "ddr3"), None, None),  # a stated type wins
    ({"ram_type": "ddr4", "cpu_gen": 6}, "priced", (8.0, "ddr4"), None, None),
    ({"ram_type": "ddr3", "cpu_gen": 10}, "impossible_config", None, None, None),  # old sheet's RAM check
    ({"ram_type": "ddr5", "cpu_gen": 10}, "impossible_config", None, None, None),
    ({"ram_type": "ddr4", "cpu_gen": 13}, "impossible_config", None, None, None),
    ({"storage_type": None, "storage_gb": 256}, "priced", None, (256.0, True), "storage_type_assumed"),  # DEC-022
    ({"storage_type": None, "storage_gb": 500}, "priced", None, (500.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 1000}, "priced", None, (1000.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 250}, "priced", None, (250.0, False), "storage_type_assumed"),
    ({"storage_type": None, "storage_gb": 250, "cpu_gen": 10}, "priced", None, (256.0, True), "storage_250_as_256_ssd"),
    ({"storage_type": "ssd", "storage_gb": 1000}, "priced", None, (1000.0, True), None),
    ({"storage_type": "ssd", "storage_gb": 250}, "ask_njt", None, None, None),  # no 250 SSD entry (P26)
    ({"storage_type": None, "storage_gb": 64}, "incomplete", None, None, "storage_type"),  # DEC-032: ask
    ({"storage_type": None, "storage_gb": 250, "cpu_gen": None}, "incomplete", None, None, "storage_type"),
    ({"screen_in": None}, "incomplete", None, None, "screen_in"),  # DEC-032: ask, don't assume
    ({"working": None}, "incomplete", None, None, "working"),
    ({"gpu_gb": None}, "incomplete", None, None, "gpu_gb"),
    ({"device_type": "unknown", "screen_in": None}, "incomplete", None, None, "device_type"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None, "ram_type": None}, "incomplete", None, None, "ram_type"),
    ({"cpu_tier": "ryzen_5", "cpu_gen": None}, "priced", (8.0, "ddr4"), None, None),
    ({"series": None}, "priced", None, None, "series_not_stated"),
    ({"cpu_gen": None}, "incomplete", None, None, None),  # P14: ask the trader
    ({"cpu_tier": "pentium", "cpu_gen": None}, "ask_njt", None, None, None),  # P16
    ({"brand": None}, "incomplete", None, None, None),
    ({"brand": "Asus"}, "ask_njt", None, None, None),  # P10
    ({"device_type": "aio"}, "ask_njt", None, None, None),
    ({"brand": "Apple", "model": "MacBook Air", "cpu_vendor": "apple", "cpu_tier": "other", "cpu_gen": None},
     "ask_njt", None, None, None),  # Apple silicon: no processor row (P19)
])
def test_offer_rules(template, fields, status, ram, storage, note):
    result = template.price(PriceQuery(**{**ROCE_BASE, **fields}))
    assert result.status == status, (result.status, result.reason, result.missing_fields)
    if status == "priced":
        assert set(result.targets) == {"grade_a", "as_is"}  # Grade B is never priced (DEC-023)
        assert target_for(result, "grade_b", CFG)[1] is None
        assert ram is None or ram_key(result.labels.ram) == ram
        assert storage is None or storage_key(result.labels.storage) == storage
    assert note is None or note in result.flags + result.missing_fields, (result.flags, result.missing_fields)


def test_13th_gen_untyped_ram_needs_ddr5(template):
    """DEC-021: 13th gen and above → DDR5. While the template has no DDR5 rates, Ask NJT (P21)."""
    has_ddr5 = (16.0, "ddr5") in template.vocab._idx["laptop", "ram"].label
    result = template.price(PriceQuery(**{**ROCE_BASE, "cpu_gen": 13, "ram_gb": 16, "ram_type": None}))
    assert result.status == ("priced" if has_ddr5 else "ask_njt"), result.status


def test_skill_rules(template):
    """pricing_extras: Mac and Chromebook scale the base SP by the template's factors, a GPU adds
    the template's per-2GB amount to the quote. Switched off, Mac and Chromebook go to Ask NJT and
    a GPU is ignored. Offers without them price the same either way."""
    # Comparisons are reduced to booleans first, so a failure prints no prices (Hard rule 5).
    on, off = _with(template), _with(template, mac=False, chromebook=False, gpu=False)
    v = template.variables
    plain = on.price(PriceQuery(**ROCE_BASE))
    assert plain.status == "priced"
    same = plain.targets == off.price(PriceQuery(**ROCE_BASE)).targets
    assert same, "switching the extras off changed an offer that uses none of them"

    gpu = PriceQuery(**{**ROCE_BASE, "gpu_gb": 4})
    with_gpu = on.price(gpu)
    assert {"gpu_uplift", "skill_rule_unconfirmed"} <= set(with_gpu.flags)
    for g in GRADES:
        assert not plain.targets[g].at_floor, f"{g}: the base offer sits at the quote floor"
        added = with_gpu.targets[g].quote_inr - plain.targets[g].quote_inr
        ok = abs(added - 2 * v["GPU_Adj_per_2GB"]) <= 1  # ±1 for the rounding
        assert ok, f"{g}: a 4 GB GPU doesn't add twice the template's per-2GB amount"
    ignored = off.price(gpu)
    same = ignored.targets == plain.targets
    assert same and "gpu_ignored" in ignored.flags, "with gpu off, a GPU must be ignored and flagged"

    for fields, factor in (
        ({"brand": "Apple", "model": "MacBook Pro", "cpu_vendor": "intel"}, "Mac_Factor"),
        ({"brand": "HP", "model": "Chromebook 14"}, "Chromebook_Factor"),
    ):
        q = PriceQuery(**{**ROCE_BASE, **fields})
        got = on.price(q)
        assert got.status == "priced" and "skill_rule_unconfirmed" in got.flags, (got.status, got.reason)
        for g in GRADES:
            a, b = got.targets[g], plain.targets[g]
            scaled = a.base_sp == b.base_sp * v[factor]
            assert scaled, f"{factor}, {g}: base SP isn't scaled by the factor"
            rest = (a.k, a.c, a.std_ram, a.std_ssd, a.ram_value, a.storage_value) == (
                b.k, b.c, b.std_ram, b.std_ssd, b.ram_value, b.storage_value)
            assert rest, f"{factor}, {g}: the factor changed more than the base SP"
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
