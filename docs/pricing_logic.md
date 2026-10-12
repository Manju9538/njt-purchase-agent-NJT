# Pricing logic

How `njt/pricing.py` prices an offer with NJT's Target-ROCE quotation template (DEC-019, DEC-031). Symbolic on purpose: every number is read from the template at runtime, by named range.

**Checked 11 Oct 2026** against NJT's template (9 rows, Google's cached values) and the private test copy (the same 9 rows plus 15 invented rows, recalculated by LibreOffice), using `tests/test_pricing.py`:
- **Quotes:** all 33 reproduced exactly.
- **In-between values:** each one the quote is built from also matches. Google's cached values differ from a recalculation by about 1e-10 relative, because K is a long fraction.
- **Offer path** (structured fields → template labels): of the 24 test-copy rows, 20 get the sheet's quote for both grades. The other 4 are refused by agreed rules:
  - 13th gen with DDR4: the old RAM check
  - a bare Pentium (P16)
  - "I5" with no generation (P14)
  - a stripped unit with no fields to price

## The template's formula (one Summary row)

```
R   SP config      16/512 if the processor row's gen ≥ Gen_16_512, else 8/256   (gen blank → 0)
S   base SP        the processor row's SP for that config                       (not found → no quote)
T   SP adjustment  Premium_Adj | Entry_Adj by series; Disp_LT14_Adj if screen < 14, Disp_GE15_Adj if ≥ 15
U   SP             S + T
V W K, C           K_by_Grade, C_by_Grade for "<Type> <Grade>", else "<Type> As Is"
X   buy at std     K × SP − C
Y   std RAM        16GB DDR4 (16/512); 8GB DDR4 if gen ≥ 7, else 8GB DDR3 (8/256)
Z   std SSD        512SSD (16/512) or 256SSD (8/256)
AA  processor      X − Y − Z
AB AC              offered RAM and storage values (not found → 0)
N   quote          ROUND(MAX(Quote_Floor, MAX(0, AA) × (NotWorking_Pct if Not Working) + AB + AC − Std_Deduction), 0)
```

- **The template's own arithmetic.** The engine follows it operation for operation, so the floats match. ROUND is spreadsheet rounding (half away from zero). Lookups are case-insensitive, and the first match wins.
- **K and C** are read as the values the template computes. If NJT changes how K is built (P18), the engine follows automatically.
- **Two grades are priced:** Grade A and As Is. Grade B is never priced (DEC-023).
- **Cash target** = quote ÷ (1 + `njt_gst_rate`) while `target_includes_gst` is true (P17; Vishal's decision, pending Vishesh). If the quote turns out to be cash, the switch goes to false and cash target = quote.
- **Comparing with a trader's price** (DEC-020, `gst_compare_divisors`): the trader's price is divided by a factor before comparing.

  | Trader's terms | Compared as |
  |---|---|
  | cash X | X |
  | "X + gst" | X |
  | "X incl gst" | X ÷ 1.09 |
  | not stated | treated as cash, flagged `gst_terms_assumed_cash` |

## Rules the template doesn't have

| Rule | Source | Engine |
|---|---|---|
| RAM validity | the old Proposal Form's RAM check (DEC-031) | 13th gen+ must be DDR5; 8th–12th must be DDR4; below 8th, DDR5 is rejected. A processor with no generation in its label isn't checked. Rejected → `impossible_config`, no price. |
| Mac | NJT's quotation skill (P19) | base SP × `Mac_Factor`, laptop tables, K and C. Apple silicon → Ask NJT. Flags `mac_sp_factor`, `skill_rule_unconfirmed` |
| Chromebook | skill (P19) | base SP × `Chromebook_Factor`. Flags `chromebook_sp_factor`, `skill_rule_unconfirmed` |
| GPU | skill (P19) | quote + (GB ÷ 2, rounded down) × `GPU_Adj_per_2GB`, before the floor and the rounding. Flags `gpu_uplift`, `skill_rule_unconfirmed`. The template's label calls this an "SP uplift" (P19). |

- **Where the skill's rules live:** `njt/pricing_extras.py`, each with its own switch under `pricing.extras`.
- **Switched off:** Mac and Chromebook offers go to Ask NJT and are never priced as a plain laptop. A GPU is ignored, as the template does, with the flag `gpu_ignored`.

## From an offer to template labels (`njt/vocabulary.py`)

- **Matching by format.** Labels are matched by their format ("I5-10TH", "8GB DDR4", "256SSD"), never from a list typed into the code.
  - If two labels mean the same thing at different prices, the field is ambiguous and goes to Ask NJT.
  - A bare "Pentium" always goes to Ask NJT, because it could be either Pentium row (P16).
  - These labels can't be reached from an offer and escalate: AMD A-series processors, dual-drive storage, "no RAM" and "no HDD".
- **Ask, don't assume (DEC-032).** Anything the price depends on that the trader didn't write is asked, in the one ask that lists every missing field. The only things filled in are those covered by agreed rules: DEC-021, DEC-022 and series (below).
- **RAM type not stated (DEC-021),** by a generation the trader wrote: below 6th gen → DDR3; 6th–12th → DDR4; 13th and above → DDR5.
  - The template has no DDR5 rates, so 13th gen and above goes to Ask NJT (P21).
  - With no written generation (Ryzen, Core M), the agent asks for the RAM type.
  - A stated type wins, subject to the RAM check.
- **Storage type not stated (DEC-022),** flagged `storage_type_assumed`:
  - 128/240/256/480/512 → SSD; 160/320/500/750/1000 → HDD.
  - 250 → HDD below 10th gen, the 256 SSD entry from 10th gen. With no written generation, the agent asks SSD or HDD, even if it is also asking for the generation.
  - Any other size → the agent asks.
  - A stated "250 GB SSD" has no template entry → Ask NJT (P26).
- **Brand (P10):** Dell, HP and Lenovo are priced. Other brands go to Ask NJT, and Apple is priced only through the Mac rule.
- **Asked when not stated:**
  - generation (P14)
  - screen size, for laptops (P15)
  - working or dead
  - laptop or desktop (an all-in-one goes to Ask NJT)
  - a dedicated graphics card ("integrated" or "no graphics" counts as stated: none)
  - per piece or lot, unless qty is 1 (in `normalise.py`)
- **Series** not stated → no uplift, flagged `series_not_stated`. A trader can't answer this: it's NJT's classification from the model (P22).
- **Grade B** is never priced: the pipeline escalates it (DEC-023).
- **Desktops** ignore the screen.
- **Every priced result** carries `pricing_rules_unconfirmed` until `pricing.rules_confirmed` is true. A target at the quote floor is flagged `target_at_floor`.

## Safety

- **Formula check at load.** The first laptop row and the first desktop row in Summary must hold the formulas `pricing.py` mirrors (LibreOffice's `FALSE()` spelling is accepted). If NJT changes them, loading stops with `SheetChanged`. Missing named ranges and non-numeric rates stop it too.
- **Which file.** The engine reads `pricing.template_path`, and every result records its `sheet_hash`. Private test copies go in `data/raw/pricing/roce/oracles/`.

## Not proven by the test rows

- **Rounding ties:** no row lands on one.
- **The skill's rules:** no formula in the template uses them, so there's no oracle. The tests check how they relate to the template formula instead: SP scaled by the factor, quote moved by the GPU amount.
- **Live rates:** the template's rate tables are a snapshot. Master or template is P25; live reading is P12.

## Legacy engine

`njt/pricing_legacy.py` reproduces the old vendor Proposal Form, and its tests still run. It isn't used by the pipeline. Its RAM check and its spreadsheet rounding are reused here.
