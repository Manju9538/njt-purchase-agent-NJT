# Pricing logic

An offer's target price has two possible sources. **NJT's ERP** prices it when `erp_pricing.source` is `erp` (built 28-29 Nov 2026; switched on since 0.106.2 and live since 2 Dec; its prices start once NJT deploys its pricing API, and NJT checks them on the live agent). **The agent's own engine**, which reproduces NJT's Target-ROCE sheets, prices everything the ERP can't, and everything while the switch is off. The Offers Log's `price_source` column says which priced each offer, and why the engine did when the ERP is on.

## Target prices from NJT's ERP (DEC-195 to DEC-211)

### Where the price comes from

An API inside NJT's ERP app (`nj_p1_features/nj_p1_features/api/agent_pricing.py`) prices an offer given by its attributes, whether or not an Item exists for that configuration. It uses the ERP's own calculation, the one its Item Wizard uses for Shopify (`doctype/item_wizards/shopify_price_core.py`, `sum_shopify_price`):

- **The column:** each value is read in the item group's column: `laptop_value` for Laptops, Chromebooks and MacBooks, `desktop_value` for every other group.
- **The sum:** the processor's, RAM's and storage's values (Item Attribute values, by name), plus the model's. The model's value is the MODEL attribute's value when it isn't 0, else the Models record's `model_price`.
- **RAM:** for an Intel processor of 5th gen or later, a RAM row that isn't DDR4 is priced on its "<size> DDR4" row, when that row has a value. This is the ERP's own rule, kept as it is (DEC-199).
- **Strict:** no price is returned when a required processor, RAM, storage, model or DDR4 row is missing or 0. The checks are those of the ERP's `get_item_price`, whose helpers the API uses. Each error names the value, so it can be added in the ERP.
- **The selling price** is the ERP's own: (buy x (1 + GST) + C) / K, rounded up to the next hundred minus 1, with the item group's K and C. The agent shows it but doesn't use it.

The API has two read-only methods. Both take the key in an `X-Purchase-Agent-Key` header: the internal MCP's key, or `purchase_agent_api_key` from the site config when one is set.

- **`price_offers(offers)`** prices one offer, or a stock list of up to 500, in one call. Each offer is `{ref, item_group, model, attributes: [{attribute, attribute_value}]}`. The answer has the shape of `get_item_price`: `status`, `base_cost`, `selling_price`, the components, the errors and the factors used.
- **`pricing_values()`** lists the processor, RAM, storage and model names the ERP holds. Each name says whether it carries a value in the laptop and the desktop column; the values themselves are never returned. A model also carries its group, its brand and how many Items use it.

Moving the sum into `shopify_price_core.py` left the website's prices unchanged. Before and after gave the same total and breakup on 280 sampled Items and 5,000 generated ones, and the API gave the same prices as `get_item_price` on every Item that method prices.

### The target

- **As Is target:** the ERP's buy price, GST included, is the As Is quote. The cash target is that quote / `pricing.cash_gst_factor`, as for the engine's quote (DEC-054).
- **Grade A:** the ERP's Grade A buy price once our API returns one (`grade_a_cost`, DEC-233), GST included at 18%, so its cash target is the quote / 1.18 (`erp_pricing.grade_a_cash_factor`; NJT, 2 Dec), where As Is's is the quote / 1.09. The API works it out from the selling price the Item Wizard gives for As Is, with the Grade A K and C NJT added to NJ Settings' ROCE item group table on 30 Nov (the formula NJT confirmed on 2 Dec; NJT's API commit `67a7563`). Until the API returns it, or with `erp_pricing.grade_a: false`, the engine's target (DEC-198, flagged `grade_a_from_engine`), whose cash target stays the quote / 1.09 like As Is's for now. A Grade A offer neither can price goes to a person. A Grade A offer is still asked the engine's questions first (DEC-215 covers As Is offers only).

### Naming an offer as the ERP does (`njt/erp_map.py`)

The agent turns an offer's fields into the ERP's names, read from `pricing_values` once an hour and kept on disk (`erp_pricing.names_cache`). Each field tries names that mean the same thing, and takes the first the ERP holds with a value in the item group's column. When none has one, that value is named for NJT to add; another row never stands in.

- **Item group:** from the device. A laptop is Laptops, or Chromebooks or MacBooks by its brand and model; a desktop is Desktops; an all-in-one is AIO. Only the price column matters for the As Is price.
- **Processor:** Intel Core as "Core i5 - 8th Gen", matched without case. A Ryzen goes on its series' row ("AMD Ryzen 5 - 5000 Series"), else on its plain Ryzen row, flagged. Core M, Pentium and Celeron go on their own rows. A processor the agent's reading has no name for (a newer Intel) is named for NJT and priced by the engine.
- **RAM:** for Intel 5th gen and later, the "<size> DDR4" row, the row the ERP's rule ends on and its strict check requires. Otherwise the stated type's row, or the plain row when none was stated. DDR5 counts at DDR4 rates for now (DEC-172).
- **Storage:** by drives, pairs included ("500 GB-256 GB SSD"). A size stated with no type is read as DEC-022 reads it. An NVMe goes on the SSD row, flagged.
- **Model:**
  - Matched by its core, the agent's model key, with the ERP's short forms read ("EB", "PB").
  - Then by variant: the touch answer, and form factors such as SFF, Tiny, Tower, Fullset and AIO.
  - Then the processor's own row, when the ERP keeps one ("(I5)"); never another processor's row.
  - A tie goes to the spelling most of NJT's Items carry.
  - A row with another variant is flagged.
  - **Touch** decides the row only for a model the ERP holds both a touch and a plain row of; for that model, an offer that doesn't say is asked touch or non-touch before the ERP is asked (DEC-215).
- **Brand** (DEC-214): the ERP's model carries it. A model number its family name doesn't place ("5490") takes the one brand NJT's items give it in the ERP. Held under no brand, or two, the trader is asked the brand first.

### What is asked while the ERP prices (DEC-215)

An offer naming a model, As Is or with its grade not given yet, is put to the ERP before the engine has every detail it would need. The ERP's sum is model + processor + RAM + storage, so the trader is asked only:
- the processor, RAM and storage, when not stated;
- touch or non-touch, for a model with a touch row of its own (above);
- the deal terms, as for every offer: the rate, grade and working, GST, quantity;

The graphics card isn't asked: NJT puts it in the model's value until it adds a graphics attribute to the item code (DEC-229, 1 Dec 2026). `erp_pricing.also_ask: [gpu_gb]` would ask it once, for when it does. The engine still asks it when the engine prices: NJT's template adds an amount per 2 GB.

Not asked: the screen size, the RAM type or the series. The engine's Grade A target, shown to the buyer, is then worked out on the assumed defaults (non-touch, no graphics card, the model's screen or 14"), flagged `grade_a_on_assumed_specs`. When the ERP then can't price the offer (a value it lacks, the ERP not answering), the engine's own questions are asked in the next message. `erp_pricing.ask_only_what_it_prices: false` brings back the engine's questions first.

### When the engine prices instead (DEC-196, DEC-209)

- **A barebone** (no RAM or no disk) is priced by the engine and raises nothing for NJT.
- **No model named:** while the ERP prices, the model is asked once, in the first question message, and only when the trader named none ("Which model is it, sir?", DEC-210). Not answered, the engine prices the offer and it is never asked again.
- **A value the ERP lacks** (a model, processor, RAM or storage row missing or at 0): the engine prices the offer, and the value is one Escalations row, "ERP value missing". That row counts the offers waiting on it, keys a model by its core however the trader spelt it, and says what NJT can do. It closes itself once the ERP holds the value.
- **The ERP not answering** (`erp_pricing.timeout_seconds`): the engine prices the offer, and the Control tab says so.
- **Grade A, and an offer naming no model:** the engine's questions first. The ERP is asked once the engine can price it, or can't (Ask NJT); an all-in-one, which the engine can't price, is priced this way.

### Lots

A stock list's rows go to the ERP in one call before they are priced (DEC-197). Each row is priced as it is, and on what the list's assumptions give it. The quotation's Price Source column says, per line, whether the ERP or the engine priced it, or whether it was a fixed value. An i3 of 5th gen or older counts at `lots.old_i3_unit_inr` a unit, whichever source (DEC-201).

Before a list's rows are priced (DEC-220):
- **The generation of a processor number:** a row that writes only the processor number ("i5-10310U", "i7-1165G7") takes its generation from it, before NJT's model table fills anything. Text offers do the same.
- **A row with alternatives** ("i3/i5", "10th/11th") is one line with its quantity once, priced at the lower option and flagged (`lots.row_alternatives`; `none`: a person prices it).
- **Laptop or desktop:** taken from the ERP's own record of the model while the ERP prices, then from desktop family names (HP Pro and Elite x00, ProDesk, EliteDesk, Veriton, Vostro desktops). A row that still doesn't tell takes what most of its list's rows are (two thirds or more), else a laptop. Either way it is flagged assumed.
- **The maker:** one named in the model wins over a list's maker column that says another.
- **An inspection sheet's values win:** its processor and generation, as well as its RAM, storage, working and grade.

In the quotation workbook, a line the ERP priced, or a fixed value, shows that price. The template's formulas, which work out the engine's price, are written only for a line the engine priced.

## The engine's rules that changed alongside

- **DDR4 and DDR5 on 12th and 13th gen** are both valid, each at its own rate (`pricing.ddr4_and_ddr5_gens`, DEC-168). The old Proposal Form's check still applies elsewhere: DDR4 on 8th to 11th gen, DDR5 from 14th, no DDR5 below 8th.
- **Every brand is priced** (`pricing.priced_brands: all`, DEC-214). The template has no brand term, so an Acer or Asus laptop gets a Dell's price at the same config; Macs and Chromebooks keep their own rules.
- **A single i3 of 5th gen or older** is not bought. It stays on the Offers Log, and the trader hears "Sorry sir, we don't buy i3 5th gen and older." (`lots.old_i3_max_gen`, DEC-201, DEC-210).

## The engine (Target-ROCE)

How `njt/pricing.py` prices an offer with NJT's Target-ROCE model (DEC-019, DEC-031, DEC-033). Symbolic on purpose: every number is read from NJT's sheets at runtime. Updated 14 Nov 2026: details assumed after two asks, and lots.

**Two sheets (DEC-033).**
- **The master quotation sheet** is NJT's main sheet. From it come the selling prices (8/256 and 16/512), K and C for each grade, RAM and storage rates, and the GST %. Its tabs are found by their header labels, since it has no named ranges.
- **"NJ Quotation Template - ROCE"** supplies the formula and whatever the master lacks: processor generations, RAM rates by DDR type, and the quote settings (floor, standard deduction, not-working %, 16/512 cut-off, series/screen/touch/GPU amounts, Mac and Chromebook factors).
- **Where both hold a value, the master's wins.** `PriceTemplate.differences` lists the template's processor and storage values that disagree with the master or fill a gap (labels only), and the pipeline prints it at start. An offer priced on a processor or storage value the master lacks is flagged `rate_from_template`. RAM rates by DDR type come from the template by design and aren't flagged.
- **13 Oct files:** the template's 8/256 selling prices differ from the master's for 31 of 48 laptop processors. Everything else they share matches.

**Checked 13 Oct 2026** with `tests/test_pricing.py`:
- **Template formula:** 36 rows reproduced (NJT's 14 template rows plus 22 invented ones covering touch, GPU, Mac, Chromebook, dead units, desktops and the floor). They were recalculated by Excel, because the downloaded template holds no computed values. Quotes are exact; the values in between match to 1e-9.
- **Master:** the engine's selling prices, K and C reproduce the master's own buy prices (K × SP − C, rounded, never below 0) for all 214 processor and grade cells.
- **Offer path:** of the 36 rows, 28 price exactly as the sheet does; the 4 Mac and Chromebook rows price by NJT's interim rule (the factor on CP, not the sheet's SP), checked against the same formula with that one change; 4 are refused:
  - 13th gen with DDR4: the old RAM check
  - a bare Pentium
  - "I5" with no generation
  - a stripped unit with no fields to price

## The template's formula (one Summary row)

```
R   SP config      16/512 if the processor row's gen ≥ Gen_16_512, else 8/256   (gen blank → 0)
S   base SP        the processor's SP for that config                           (not found → no quote)
T U K, C           for "<Type> <Grade>", else "<Type> As Is"
V   base CP        K × SP − C
W   CP additions   Premium_Adj | Entry_Adj by series; Disp_LT14_Adj if screen < 14, Disp_GE15_Adj if ≥ 15;
                   Touch_Adj if touch; INT(GPU GB ÷ 2) × GPU_Adj_per_2GB   (all in rupees)
X   CP             V + W
Z   std RAM        16GB DDR4 (16/512); 8GB DDR4 if gen ≥ 7, else 8GB DDR3 (8/256)
AA  std SSD        512SSD (16/512) or 256SSD (8/256)
AB  processor      X − Z − AA
AC AD              offered RAM and storage values (not found → 0)
N   quote          ROUND(MAX(Quote_Floor, MAX(0, AB) × (NotWorking_Pct if Not Working) + AC + AD − Std_Deduction), 0)
```

- **The template's own arithmetic.** The engine follows it operation for operation, so the floats match. ROUND is spreadsheet rounding (half away from zero). Lookups are case-insensitive, and the first match wins.
- **K and C** are the values the master computes. Since 13 Oct, C includes GST and a capex charge; the engine follows whatever the master computes.
- **Two grades are priced:** Grade A and As Is. Grade B is never priced (DEC-023).
- **Cash target** = quote ÷ 1.09 (`pricing.cash_gst_factor`). The quote includes GST (NJT, 13 Oct), and NJT counts a cash price at × 1.09 against it: "15K cash" is 16,350 incl GST (DEC-054, NJT 23 Oct). Until 23 Oct it was quote ÷ 1.18, the master's GST %, which judged offers about 8% more expensive than NJT does.
- **Comparing with a trader's price** (DEC-020, `gst_compare_divisors`): the trader's price is divided by a factor and compared with the cash target. That is NJT's own comparison, the price in GST-inclusive terms against the quote:

  | Trader's terms | Compared as | NJT's view |
  |---|---|---|
  | cash X | X | X × 1.09 against the quote |
  | "X + gst" | X | the same, while traders bill 9% |
  | "X incl gst" | X ÷ 1.09 | X against the quote |
  | not stated | treated as cash, flagged `gst_terms_assumed_cash` | |

  Counters and the walk-away are worked out the same way and given in the trader's own terms. A cash counter at target is quote ÷ 1.09, rounded down to 100.

## Rules outside the template's formula

| Rule | Source | Engine |
|---|---|---|
| RAM validity | the old Proposal Form's RAM check (DEC-031) | 13th gen+ must be DDR5; 8th–12th must be DDR4; below 8th, DDR5 is rejected. A processor with no generation in its label isn't checked. Rejected → `impossible_config`, no price. |
| Mac | NJT's message, 13 Oct (DEC-033); interim until NJT's ERP logic | base CP × `Mac_Factor`, then the formula as usual, on the laptop tables, K and C. The template puts the factor on SP instead. Apple silicon → Ask NJT. Flags `mac_cp_factor`, `interim_rule` |
| Chromebook | same | base CP × `Chromebook_Factor`. Flags `chromebook_cp_factor`, `interim_rule` |

- **Where the interim rule lives:** `njt/pricing_extras.py`, each kind with its own switch under `pricing.extras`. Switched off, that kind goes to Ask NJT; it's never priced as a plain laptop.
- **GPU and touch** are part of NJT's formula now (column W), not extras.

## From an offer to template labels (`njt/vocabulary.py`)

- **Matching by format.** Labels are matched by their format ("I5-10TH", "8GB DDR4", "256SSD"), never from a list typed into the code. The two sheets' labels are matched ignoring case and spaces ("16 GB DDR4" = "16GB DDR4").
  - If two labels mean the same thing at different prices, the field is ambiguous and goes to Ask NJT.
  - A bare "Pentium" always goes to Ask NJT.
  - "No RAM" or "no SSD/HDD" written (read as 0) lands on the template's "NO RAM" and "no HDD" rows, so the standard part comes off as DEC-019 swaps any part (DEC-051). Two drives land on a combined row ("256 GB SSD - 1TB"), either order, never on their sum; a pair the table lacks, including any two-drive desktop, is Ask NJT.
  - AMD A-series processors still can't be reached from an offer and escalate.
- **Ask first, then NJT's defaults (DEC-032, DEC-117, DEC-119).** Anything the price depends on that the trader didn't write is asked, all in one message (DEC-084). Filled in without asking: only what agreed rules cover (DEC-021, DEC-022 and series, below). Still not given after two asks, a detail with a default in `decide.assume_after_asks` is assumed (As Is, non-touch, no graphics card, working, cash, no RAM, no SSD, the screen from the model's specs or 14"), flagged (`*_assumed`, `ram_assumed_none`, `storage_assumed_none`, `screen_from_model`), the offer is priced again on it, and its counter goes to a buyer. The processor, its generation and the RAM type have no default.
- **RAM type not stated (DEC-021),** by a generation the trader wrote: below 6th gen → DDR3; 6th–12th → DDR4; 13th and above → DDR5.
  - The sheets have no DDR5 rates, so 13th gen and above goes to Ask NJT.
  - With no written generation (Ryzen, Core M), the agent asks for the RAM type.
  - A stated type wins, subject to the RAM check.
- **Storage type not stated (DEC-022),** flagged `storage_type_assumed`:
  - 128/240/256/480/512 → SSD; 160/320/500/750/1000 → HDD.
  - 250 → HDD below 10th gen, the 256 SSD entry from 10th gen. With no written generation, the agent asks SSD or HDD.
  - Any other size → the agent asks.
  - A stated "250 GB SSD" has no entry → Ask NJT.
- **Ryzen** is priced on the template's Ryzen rows. A Ryzen with no row is priced as the nearest Intel tier, the lower, as NJT's lot-quotation skill does (`pricing.ryzen_as_intel`; a laptop Ryzen 3 as i3 8th), flagged `cpu_mapped_from_ryzen`; desktops have no mapping and go to Ask NJT (DEC-122).
- **Brand:** every brand is priced the same (`pricing.priced_brands: all`, DEC-214; until 29 Nov only Dell, HP and Lenovo, the rest Ask NJT). Chromebooks take the Chromebook rule whatever their brand, and Apple is priced only through the Mac rule.
- **Desktop Macs** (iMac, Mac mini) take the laptop path, so the agent asks for screen and touch too (open with NJT).
- **Asked when not stated:**
  - generation
  - screen size and touch, for laptops (DEC-033)
  - working or dead
  - laptop or desktop (an all-in-one goes to Ask NJT)
  - a dedicated graphics card ("integrated" or "no graphics" counts as stated: none)
  - per piece or lot, unless qty is 1 or the price's size tells (`pricing.price_kind_by_size_inr`: below the first amount per piece, above the second for the lot, flagged; DEC-094)
- **Series** not stated → no addition, flagged `series_not_stated`. A trader can't answer this: it's NJT's classification from the model.
- **Grade B** is never priced: the pipeline escalates it (DEC-023).
- **"Import"** isn't one of NJT's grades: a trader who writes it is asked Grade A or As Is (DEC-023).
- **Desktops** have no screen or touch in the template.
- **Every priced result** carries `pricing_rules_unconfirmed` until `pricing.rules_confirmed` is true. A target at the quote floor is flagged `target_at_floor`.

## Lots (stock lists)

A stock list (a file or a picture of one, a message listing more than 15 items, or one price for the whole batch) is quoted as a whole (DEC-091). Each row goes through the same formula, for both grades, with NJT's lot rules, as NJT's own lot quotations work:
- **What a row leaves out is assumed, never asked** (`documents.list_assumptions`, flagged `*_assumed`): working, non-touch, no graphics card, no screen adjustment (the template's blank), and RAM and storage at the base config, 8 GB + 256 GB SSD (DEC-092).
- **The processor from the model** (DEC-092): NJT's model table (`lots.model_cpu`; a model sold in two generations takes the lower), else one model call per lot for the models left (flagged `cpu_guessed_from_model`, for a buyer to check; an unsure answer leaves the row unpriced). A stated generation outside the table's is flagged on the line (DEC-120).
- **The brand from the model family** (DEC-110): a ThinkPad or ThinkCentre number written alone is Lenovo; with no brand found the row is still priced (the template has no brand term), flagged `brand_not_stated`.
- **Storage** (DEC-093): an SSD of 240-270 GB counts as 256; a size with no type counts as a hard disk; a size the template lacks adds nothing (flagged) instead of going to Ask NJT.
- **Inspection** (DEC-114): an inspection (QC) sheet joined to the list by serial replaces the list's RAM, storage, working and grade for the units it covers, so those units are priced as found; Not Working at the template's not-working %.
- **Not computers** (DEC-111): monitors, printers, switches and the like are lines with no price, to price by hand.
- **The quotation** holds both grades' quotes per line, As Is by default, GST included; the Lots tab shows the totals in lakhs and the cash equivalent (the quote ÷ `pricing.cash_gst_factor`). A trader hears the lot's price only as the offer a buyer approved: the buyer's `our_offer`, or NJT's As Is quote when every unit is priced (DEC-116).
- **The quotation shows the working** (DEC-123): it is NJT's quotation template with the lot's lines, each line carrying the template's own formulas (the ones this engine mirrors) over an Assumptions sheet holding the engine's numbers, so a line recalculates in Excel or Sheets exactly as here. A Mac or Chromebook line takes its factor on the base CP (the interim rule), not on SP as the template does. Each line's Check column is its Quote Price minus the engine's.

## Safety

- **Formula check at load.** The first laptop row and the first desktop row in Summary must hold the formulas `pricing.py` mirrors (LibreOffice's `FALSE()` spelling is accepted). If NJT changes them, loading stops with `SheetChanged`. Missing named ranges, non-numeric settings, and master headers, K, C or GST rows that can't be found stop it too.
- **Which files.** The engine reads the last vetted versions from NJT's Drive (`njt/sources.py`), else `pricing.master_path` and `pricing.template_path`, and every result records a `sheet_hash` of both. The master is a Google Sheet since 7 Nov: when it is edited it is exported as .xlsx and checked like any new version (every master buy price reproduced), and kept only if a value the engine reads changed; the template is an uploaded .xlsx, downloaded when its checksum changes. Private test copies go in `data/raw/pricing/roce/oracles/`; superseded copies in `roce/archive/`.

## Not proven by the test rows

- **Rounding ties:** no row lands on one.
- **Mac and Chromebook on CP:** NJT's sheet has no formula for it (the template's is on SP), so there's no oracle. The tests check the relationship instead: the base CP scaled by the factor, nothing else changed.
- **Live rates:** the downloaded files are snapshots. The agent reads NJT's live files from Drive (`njt/sources.py`).
- **Excel as the oracle:** the template rows were recalculated by Excel, not Google Sheets. On 9 Oct, LibreOffice matched Google's own results on every quote; Excel uses the same standard functions.

## Legacy engine

`njt/pricing_legacy.py` reproduces the old vendor Proposal Form, and its tests still run. It isn't used by the pipeline. Its RAM check and its spreadsheet rounding are reused here.
