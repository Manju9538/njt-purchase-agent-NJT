# Pricing notes — what we already know about NJT's pricing sheet

These notes were decoded in chat on 5 Oct 2026 by reading the sheet's formulas through the Google Sheets API, plus the sheet's RAM-check comment (shared by Vishal on 7 Oct). **Treat them as a map to verify, not as truth.** In milestone A2, check them against the actual .xlsx while building the engine, and list any differences in `docs/pricing_logic.md`.

Values are written symbolically on purpose (Hard rule 5). The engine reads every number from the sheet at runtime.

---

## 1. The file

- It is a per-vendor **copy** of NJT's "NJT Buy Price" master, titled like "NJT Vendor Proposal Form – <vendor>".
- Its price lists and demand appear to be pulled live from the master. We have no access to the master yet.
- Vishal downloads the copy as .xlsx into `data/raw/pricing/`.
  - Excel may warn about circular references. That doesn't matter: openpyxl reads stored formulas and cached values without recalculating.
  - **Check first** whether the Lists tab holds real cached values or only import formulas with empty values. If it's empty, stop and report; we switch to the Sheets API.

## 2. Tabs

| Tab | What it is | Use |
|---|---|---|
| Proposal Form | Vendor form. Dropdowns for Brand / Type (Laptop/Desktop) / Processor / RAM / Storage / Screen / GPU; NJT's prices and "qty needed" fill in automatically. The vendor fills Qty, Price, Condition, Name, Location, Battery, Display, Paint. One example row is filled. | The **formula chain** lives here. The filled row is a test oracle: its cached outputs are sheet-computed. The dropdown lists give the allowed values for Condition, Battery, Display, Paint. |
| Lists | Lookup tables: laptop and desktop processor / RAM / storage values; brand, screen-size and GPU adjustments; a block of constants (headings include multipliers and a divider). Some columns have no headings. | **The price data.** |
| Current Open Demand | Rows of brand + "any of these processors" + qty (7 rows when read) | Week-1 demand source |
| DD (hidden) | Helper rows that filter dropdowns by Laptop vs Desktop | Probably not needed; confirm |

The RAM-check column carries a cell comment with the validity rule (§5). Read all cell comments in A2; there may be others.

## 3. Formula chain (decoded, symbolic)

```
Base     = P_cpu(processor) + P_ram(ram label) + P_storage(storage label)
           + A_screen(size)      [laptops only]
           + A_brand(brand)
           + A_gpu(gpu GB)

GradeA   = round(Base × C1 ÷ C2) ÷ C3
AsIs     = (round(Base) − C4) ÷ C3
```

- C1–C4 are constants in Lists. C3 looked like a GST-style divisor; C4 is a fixed rupee deduction applied only to As Is.
- `round()` appeared to round to the nearest ₹10 before dividing. Confirm the exact ROUND arguments.
- Any failed lookup shows **"Ask NJT"** instead of a price.
- **Qty needed** = the sum of quantities across every Open Demand row whose brand and processor list match.
- **Check performed in chat:** for the filled example row, this chain reproduced the sheet's base, Grade A, As Is and qty-needed values exactly, to the rupee. That's one row; A2 must confirm on more.
- **Getting more test oracles:** if Vishal can make a private copy of the sheet, he can fill 15–20 varied configs in the Proposal Form (laptop and desktop, each condition, GPU, small and large screens, a 13th-gen) and re-download it. Each row's cached outputs then become test cases. Never edit NJT's own copy.

## 4. Adjustments as decoded

- **Brand:** an adjustment exists only for Dell, HP and Lenovo. Any other brand → "Ask NJT".
- **Screen:** 14" is the zero baseline; smaller sizes get a negative adjustment and larger sizes a positive one. Only the listed sizes exist (11.6–13.3, 14, 15.6, 17.3). Other sizes → "Ask NJT".
- **GPU:** a fixed amount per 2 GB.

## 5. Validity rule (RAM check), from the sheet's own cell comment

The generation is read from the processor name ("I5-10TH" → 10).

| Processor | Allowed RAM |
|---|---|
| 8th–12th gen | DDR4 only |
| 13th gen and above | DDR5 only |
| below 8th gen | DDR3 (any RAM entry without "DDR4" in its name) or DDR4; never DDR5 |
| no generation in the name ("I5", AMD, Pentium) | not checked |
| "No RAM" options | not checked |

**If the check warns, the sheet calculates no price.** The engine does the same: no price, flag `impossible_config`, route to Escalations.

What this means for offers that don't state the DDR type (most of them):
- **8th–12th gen:** the only valid RAM entry is the DDR4 one, so the engine uses it. That follows the sheet's own rule; it isn't a guess. Flag `ram_type_from_gen_rule` (informational only).
- **13th gen and above:** DDR5 only, and Lists has no DDR5 prices, so the result is "Ask NJT".
- **Below 8th gen:** DDR3 and DDR4 are both valid and priced differently.
  - Default: price the item both ways.
  - If the outcome (tab and action) is the same either way, use the DDR3 value and flag `ram_type_ambiguous`.
  - If the outcome differs, add RAM type to the ask.
- **Processors with no generation:** use the untyped RAM entry; no check applies.

## 6. Data quirks (each needs a default and a question)

| Quirk | Effect |
|---|---|
| Inconsistent labels: capitalisation ("i5-3rd" vs "I5-4TH"); several spellings of "no RAM" | Normaliser must map all of them |
| Two storage labels for 512 (an "SSD" label and a plain "GB" label) with different values | Which applies? |
| RAM with no DDR type in the label counts as DDR3, far below DDR4 | Matters only below 8th gen; for 8th gen and above the RAM check forces the DDR type (§5) |
| No DDR5 rows, although 13th gen+ requires DDR5 | Every 13th-gen+ laptop → "Ask NJT" |
| No 6 GB or 12 GB DDR4, no 2 TB, no NVMe vs SATA distinction | "Ask NJT" for those |
| No 13", 15", 16" screens | "Ask NJT" |
| AMD Ryzen has no generation | Can't distinguish Ryzen generations |
| Odd values: Ryzen 5 above Ryzen 7; Core M7 below M5; A8 7th gen below 6th gen; monitor sizes and two unlabelled small values inside the desktop processor table | Possible copy-paste errors; ask |
| Demand vocabulary differs from price vocabulary ("INTELM5" vs "Intel Core M5", "AMDRYZEN5-3000SERIES" vs "AMD RYZEN 5") | Mapping table needed |
| Open Demand rows overlap ("any of these 34 processors"), and qty-needed adds every matching row | Overstates need; treat rows as alternative pools |
| Laptop **model** plays no part in price | Simplifies extraction. An offer like "5490 i5" with no generation can't be priced; ask for details |

## 7. Deltas (RAM/SSD differences)

There's no need for a separate delta table, because the price is additive.
- The difference between two configs = the difference in component values, scaled by the condition's factor (Grade A ≈ C1÷C2÷C3; As Is ≈ 1÷C3), within ±₹10 of rounding.
- The engine always prices the config actually offered.
- Deltas only matter for explaining a counter ("the 16 GB version adds about ₹X").

## 8. Condition

- The trader states the condition; it is never inferred.
- Grade A → Grade A target. As Is → As Is target.
- "Import" → not one of NJT's grades (DEC-023): the agent asks Grade A or As Is, like an unstated condition.

## 9. GST

The sheet labels its outputs "Cash Price" and divides by C3.

NJT's scope doc says a cash (non-GST) quote "needs ~9% GST added to be comparable". These two readings point in opposite directions, and the gap is larger than the whole 5% tolerance. **The comparison rule is unknown.** The engine therefore:
- records `gst_terms` per offer (plus_gst / incl_gst / cash / unknown)
- applies a configurable comparison factor per term (default 1.0 for all)
- flags every priced offer `gst_rule_unconfirmed` until Vishal marks it confirmed
- asks the trader for GST terms when unstated, if `ask_gst_terms` is true

## 10. Battery, Display, Paint

These are recorded against the Proposal Form's allowed values. Price effect: none, until NJT says otherwise.

## 11. Desktops

Desktop tables exist in Lists and the engine should support them (no screen adjustment). Demand matching for desktops stays off until NJT confirms they buy desktops.

## 12. Config switches (in `config/njt.yaml` → `pricing`)

| Switch | Default | Flag on affected records |
|---|---|---|
| `gst_compare_factors` | all 1.0 | `gst_rule_unconfirmed` |
| `ask_gst_terms` | true | — |
| `ram_type_rule` | `sheet_gen_rule` (8th–12th → DDR4 entry, 13th+ → DDR5 entry) | `ram_type_from_gen_rule` (info) |
| `below_8th_untyped_ram` | `price_both_then_ask` | `ram_type_ambiguous` |
| `storage_512_label` | the SSD label when type is ssd/nvme/unknown; the GB label when hdd | `storage_label_ambiguous` |
| `upgrade_policy` | `full_value` (alternative: `cap_at_requirement`) | `upgrade_over_requirement` |
| `condition_attribute_pricing` (battery/display/paint) | `none` | — |
| `tolerance_pct` | 5 | — |
| `rules_confirmed` | false → every priced offer gets `pricing_rules_unconfirmed` | `pricing_rules_unconfirmed` |
