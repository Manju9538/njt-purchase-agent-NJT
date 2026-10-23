"""Outcome and routing rules (spec §9): what processing found, the outcome, and which tabs show it.
Plus the inputs of rules 6 and 7: demand matching (spec §8), on invented To Purchase rows, and a trader's
price as written."""

import pytest

from purchase_agent.njt.decide import ESCALATIONS, OFFERS_LOG, WINNING, Rules, decide, route
from purchase_agent.njt.demand import Demand
from purchase_agent.njt.normalise import parse_price

RULES = Rules(tolerance_pct=5, large_lot_qty=100, large_lot_value_inr=500_000)


@pytest.mark.parametrize("status, facts, outcome, tab", [
    ("attachment_linked", {"attachment_kind": "photo"}, "attachment_linked", ESCALATIONS),  # rule 1
    ("attachment_linked", {"attachment_kind": "photo", "usable_text": True}, "attachment_linked", OFFERS_LOG),
    ("attachment_linked", {"attachment_kind": "pdf", "usable_text": True}, "attachment_linked", ESCALATIONS),  # not read
    ("document_read", {"attachment_kind": "pdf"}, "attachment_linked", OFFERS_LOG),  # §13: its rows carry outcomes
    ("pdf_no_items", {"attachment_kind": "pdf"}, "needs_human", ESCALATIONS),  # §13: a list the agent couldn't read
    ("document_not_offer", {"attachment_kind": "pdf"}, "not_an_offer", OFFERS_LOG),  # paperwork (DEC-048)
    ("spreadsheet_no_items", {"attachment_kind": "spreadsheet"}, "needs_human", ESCALATIONS),
    ("document_too_large", {"attachment_kind": "pdf"}, "needs_human", ESCALATIONS),  # above documents.max_pages
    ("document_unreadable", {"attachment_kind": "spreadsheet"}, "needs_human", ESCALATIONS),
    ("not_an_offer", {}, "not_an_offer", OFFERS_LOG),  # rule 2
    ("deleted", {}, "not_an_offer", OFFERS_LOG),
    ("needs_human", {}, "needs_human", ESCALATIONS),  # rule 3
    ("priced", {"flags": ["llm_low_confidence"], "ratio": 0.9}, "needs_human", ESCALATIONS),  # 3 before 10
    ("ask_njt", {"flags": ["price_out_of_range"]}, "needs_human", ESCALATIONS),  # 3 before 4
    ("grade_b", {}, "needs_human", ESCALATIONS),  # DEC-023
    ("ask_njt", {"missing": ["touch"]}, "ask_njt", ESCALATIONS),  # rule 4, before 7
    ("impossible_config", {"flags": ["impossible_config"]}, "needs_human", ESCALATIONS),  # rule 5
    ("ask_njt", {"demand_match": "none"}, "ask_njt", ESCALATIONS),  # 4 before 6
    ("incomplete", {"missing": ["cpu_gen"], "demand_match": "none"}, "not_in_demand", OFFERS_LOG),  # rule 6, before 7
    ("priced", {"ratio": 0.9, "demand_match": "none"}, "not_in_demand", OFFERS_LOG),  # 6 before 10
    ("incomplete", {"missing": ["touch"], "demand_match": "partial"}, "incomplete", OFFERS_LOG),  # asked, not ruled out
    ("incomplete", {"missing": ["working"]}, "incomplete", OFFERS_LOG),  # rule 7
    ("reference_priced", {}, "reference_target", OFFERS_LOG),  # a list row priced only by assuming: never compared
    ("priced", {"missing": ["gst_terms"], "ratio": 0.9}, "incomplete", OFFERS_LOG),  # 7 before 10
    ("priced", {"ratio": 0.9, "qty": 101, "unit_price_inr": 10_000}, "large_lot", ESCALATIONS),  # rule 9: units
    ("priced", {"ratio": 0.9, "qty": 40, "unit_price_inr": 15_000}, "large_lot", ESCALATIONS),  # rule 9: value
    ("priced", {"ratio": 0.9, "qty": 100, "unit_price_inr": 5_000}, "at_or_below_target", WINNING),  # at the limits
    ("priced", {"ratio": 1.0}, "at_or_below_target", WINNING),  # rule 10
    ("priced", {"ratio": 1.05}, "near_target", WINNING),  # rule 11: the band's edge is in
    ("priced", {"ratio": 1.0504}, "above_band", OFFERS_LOG),  # rule 12: just past the edge, unrounded
    ("priced", {}, "needs_human", ESCALATIONS),  # priced, but no price to compare
    ("a_new_status", {}, "needs_human", ESCALATIONS),  # never dropped
])
def test_outcome_and_tabs(status, facts, outcome, tab):
    assert decide(status, rules=RULES, **facts) == (outcome, tab)
    record = dict(record_id="r1", message_id="m1", chat="chat", sender="Trader", sender_phone=None, line_no=7,
                  sent_at="2026-10-14T10:00:00+05:30", item="Dell i5-8 8/256", condition="grade_a",
                  gst_terms="cash", qty=facts.get("qty"), their_price_inr=facts.get("unit_price_inr"),
                  status=status, outcome=outcome, tab=tab, target_inr=None, ratio=facts.get("ratio"),
                  missing=", ".join(facts.get("missing", [])), reason="", flags=", ".join(facts.get("flags", [])),
                  attachment_kind=facts.get("attachment_kind"), media_ref=None, sheet_labels="")
    shown_in = {name for name, rows in route([record]).items() if any(r["offer_id"] == "r1" for r in rows)}
    assert shown_in == {OFFERS_LOG, tab}  # every record is in the Offers Log, and in its own tab


CFG = {"source": "to_purchase", "overlapping_rows": "alternative_pools", "to_purchase_tab": "To Purchase",
       "model_must_match_sources": ["B2B", "B2B/B2C"], "desktops_enabled": False}
DEMAND = Demand.from_rows([  # invented rows in the sheet's own spellings; the numbers are sheet rows
    (3, {"Item_group": "Laptops", "Brand": "Dell, HP, Lenovo", "Source": "B2C",
         "Processor": "I5 - 8TH, I5-10TH, Core i7 - 8th Gen, AMDRYZEN5-5000SERIES, AMDRYZEN7PRO"}),
    (4, {"Item_group": "Laptops", "Brand": "Dell", "Processor": "CORE I5 - 8TH GEN", "Source": "B2C"}),
    (5, {"Item_group": "Laptops", "Brand": "Lenovo", "Model": "T470, L13", "Processor": "I5 - 7TH", "Source": "B2C"}),
    (6, {"Item_group": "Laptops", "Brand": "HP", "Model": "ELITEBOOK 830 G6, PB 440 G6", "Processor": "I7-10TH",
         "Source": "B2B"}),
    (7, {"Item_group": "Laptops", "Brand": "Dell", "Model": 5410.0, "Processor": "I5-10TH", "Source": "B2B/B2C"}),
    (8, {"Item_group": "Desktops", "Brand": "Dell", "Processor": "I3 - 10TH", "Source": "B2C"}),
    (9, {"Item_group": "MONITOR", "Brand": "Zentek", "Processor": "22 INCH", "Source": "B2C"}),
    (10, {"Item_group": "Laptops", "Brand": "Acer", "Processor": "AMDRYZEN7", "Source": "B2C"}),
    (11, {"Item_group": "Laptops", "Brand": "Asus", "Processor": "MIXED PROCESSOR", "Source": "B2C"}),  # unmapped
], CFG)


@pytest.mark.parametrize("offer, result, rows, flags", [
    ({"brand": "Dell", "cpu_tier": "i5", "cpu_gen": 8}, "match", ("3", "4"), ()),  # two pools, both recorded
    ({"brand": "hp", "cpu_tier": "i5", "cpu_gen": 8}, "match", ("3",), ()),
    ({"brand": "Dell", "cpu_tier": "i5"}, "partial", ("3", "4", "7"), ()),  # generation not stated
    ({"brand": "Dell", "cpu_tier": "i5", "cpu_gen": 8, "device_type": "unknown"}, "partial", ("3", "4"), ()),
    ({"cpu_tier": "i5", "cpu_gen": 8}, "partial", ("3", "4", "11"), ()),  # brand not stated
    ({"brand": "Samsung", "cpu_tier": "i5", "cpu_gen": 8}, "none", (), ()),
    ({"brand": "Dell", "cpu_tier": "i3", "cpu_gen": 8}, "none", (), ()),
    ({"brand": "Asus", "cpu_tier": "i3", "cpu_gen": 8}, "partial", ("11",), ()),  # an unmapped spelling: can't tell
    ({"brand": "Dell", "cpu_tier": "i3", "cpu_gen": 10, "device_type": "desktop"}, "none", (),
     ("desktop_demand_off",)),  # desktops off (D3)
    ({"brand": "HP", "model": "EliteBook 830 G6", "cpu_tier": "i7", "cpu_gen": 10}, "match", ("6",), ()),  # B2B model
    ({"brand": "HP", "model": "440G6", "cpu_tier": "i7", "cpu_gen": 10}, "match", ("6",), ()),
    ({"brand": "HP", "model": "PRO-BOOK 440 G6 6XJ55AV", "cpu_tier": "i7", "cpu_gen": 10}, "match", ("6",),
     ()),  # a part number after the model doesn't count (DEC-051)
    ({"brand": "HP", "model": "840 G6", "cpu_tier": "i7", "cpu_gen": 10}, "none", (),
     ("b2b_model_differs",)),  # B2B, another model
    ({"brand": "HP", "model": "830 G6 Gen 2", "cpu_tier": "i7", "cpu_gen": 10}, "none", (),
     ("b2b_model_differs",)),  # more than a part number after it: another model
    ({"brand": "HP", "cpu_tier": "i7", "cpu_gen": 10}, "partial", ("6",), ()),  # B2B, model not stated
    ({"brand": "Dell", "model": "5410", "cpu_tier": "i5", "cpu_gen": 10}, "match", ("3", "7"), ()),  # B2B/B2C
    ({"brand": "Dell", "model": "Latitude5410", "cpu_tier": "i5", "cpu_gen": 10}, "match", ("3", "7"), ()),
    ({"brand": "Dell", "model": "5420", "cpu_tier": "i5", "cpu_gen": 10}, "match", ("3",), ()),
    ({"brand": "Lenovo", "model": "T470", "cpu_tier": "i5", "cpu_gen": 7}, "match", ("5",), ()),
    ({"brand": "Lenovo", "model": "E470", "cpu_tier": "i5", "cpu_gen": 7}, "match", ("5",),
     ("requirement_models_not_checked",)),  # a B2C row's model list (D7)
    ({"brand": "Lenovo", "cpu_tier": "ryzen_5"}, "partial", ("3",), ()),  # 5000 series not stated
    ({"brand": "Lenovo", "cpu_tier": "ryzen_7_pro"}, "match", ("3",), ()),
    ({"brand": "Lenovo", "cpu_tier": "ryzen_7"}, "partial", ("3",), ()),  # Pro not written
    ({"brand": "Acer", "cpu_tier": "ryzen_7"}, "match", ("10",), ()),
    ({"brand": "Acer", "cpu_tier": "ryzen_7_pro"}, "partial", ("10",), ()),  # a Pro on a plain row: can't tell
])
def test_demand_match(offer, result, rows, flags):
    offer = {"device_type": "laptop", "brand": None, "model": None, "cpu_gen": None, **offer}
    assert DEMAND.match(**offer) == (result, rows, flags)
    assert Demand.from_rows([], CFG).match(**offer).result == "no_demand_data"


@pytest.mark.parametrize("text, rupees, flag", [  # rule 7's input: a trader's price as written (spec §9 notes)
    ("17.5k", 17_500, None), ("16,800/-", 16_800, None), ("3.6 lakh", 360_000, None), ("17", 17_000, "price_scaled_k"),
    ("55???", None, "price_hidden"), ("59XXX", None, "price_hidden"), ("₹18,XXX/-", None, "price_hidden"),
    ("1XXXXX", None, "price_hidden"), ("4?750", None, "price_hidden"),  # never a number read in: asked (DEC-051)
    ("MRP 199900", None, "price_is_mrp"),
    ("25,45O", 25_450, "price_letter_o"),
])
def test_price_as_written(text, rupees, flag):
    value, flags = parse_price(text, 1000)
    assert value == rupees and (flag is None or flag in flags), (value, flags)
