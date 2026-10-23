# Week 1 spec — NJT Purchase Agent

> **Superseded by `docs/BUILD_SPEC.md` (7 Oct 2026).** Kept for history only. Don't build from it.

Period: week 1 (week of 4 Oct 2026). Owner: Vishal.

---

## 1. Goal of week 1

By the end of the week, have an **offline pipeline** that:
- reads NJT's exported trader chats
- turns every trader message into one or more records:
  - one record per offer item, or
  - one record for a non-offer or attachment message
- prices each offer item against NJT's pricing sheet and assigns an outcome
- is measured against a hand-labelled gold set

This is the foundation for the contract's acceptance test. During UAT, 100% of trader offers received through the agreed channel must land in the agreed sheet, each with a clear outcome. That includes offers where no negotiation happens and offers near the target price where negotiation wasn't completed.

### What comes back to Vishal at the end of week 1

| # | Artifact | Where |
|---|---|---|
| 1 | Message profile report | `docs/reports/profile.md` |
| 2 | Pricing logic write-up + passing pricing test | `docs/pricing_logic.md`, `tests/test_pricing.py` |
| 3 | Eval report on the **holdout** split | `docs/reports/eval_holdout.md` |
| 4 | Records output for all exported chats | `data/out/records.csv` (+ test Google Sheet) |
| 5 | Open questions for NJT | `docs/questions.md` |
| 6 | Stretch: webhook demo on Meta test number | `src/purchase_agent/webhook/` |

---

## 2. Business context

Collected from conversations with NJT. **Treat as unverified**; the data wins.

- **Fast buying.** NJT promises customers delivery within about 14 days, so buying has to close fast. Internally they aim to close a purchase within roughly 4 days of the need appearing.
- **Where offers come from.** Traders send offers on WhatsApp. The chats appear to be organised as **one group per trader**, with an NJT salesperson in each group. Confirm this from the exports.
- **What offers look like.**
  - They carry brand, model, CPU tier and generation, RAM/storage, screen size, sometimes GPU or touch, condition/grade, quantity and price.
  - They are often abbreviated and Hinglish, with several items in one message.
  - Some stock lists arrive as images or Excel files.
- **NJT's pricing sheet** works like this:
  - choose brand, screen size, CPU, RAM, GPU and similar
  - the sheet computes a **target price**
  - it contains validity rules: some combinations are impossible (e.g. a CPU generation restricts other options)
  - it has some idiosyncrasies NJT describes as "simple rules"
  - NJT said the sheet can be used as the baseline
- **Acceptable price.**
  - Below target is fine.
  - Above target by more than about 5% (NJT also mentioned 10%) is not acceptable.
  - Tolerance is config (default 5%).
- **Demand.**
  - Week 1 source: the demand sheet NJT shares with its field buyers (e.g. "Dell / HP / Lenovo, 6th–7th gen, 50 units"), if we get it.
  - Week 2 source: a daily ERP query giving sales run rate and stock → days of inventory → open demand.
- **Condition and price.** Grade or condition changes price. Clean units and units with defects are priced differently.
- **After a deal is agreed:** supplier advance payment, sample testing, sometimes an engineer visit to verify grade. All human, all out of scope.

---

## 3. Inputs and status

| Input | Status | Put it in |
|---|---|---|
| Exported WhatsApp chats (4–5 trader groups, `.txt`/`.zip`) | Coming from Alakh | `data/raw/chats/` |
| NJT pricing sheet (Excel sample) | Received | `data/raw/pricing/` |
| List of NJT-side sender names in those chats | Ask Alakh | `config/njt.yaml` → `njt_senders` |
| Field buyers' demand sheet | Ask NJT | `data/raw/demand/` |
| ERP demand query | Week 2 | — |
| Meta developer app + test number (stretch) | Vishal to create | `.env` |

If an input is missing, build against a synthetic stand-in and note it in `docs/questions.md`.

Notes on the chat exports:
- Exports can only be made from the **phone** that owns the WhatsApp account, chat by chat. WhatsApp Web and Desktop don't offer export.
- Export at least one or two chats **with media**. The file names then show whether stock lists arrive as images, PDFs or spreadsheets. Media files are not used in week 1.
- A chat where the other side has turned on WhatsApp's Advanced Chat Privacy may not allow export. Log it and move on.

Config starts from `config/njt.yaml` (starter provided). Fill `njt_senders` and the token prices before M3.

---

## 4. Pipeline

```
exported chats ──► parse ──► messages (SQLite) ──► profile report
                                   │
                                   ▼
                   classify (LLM): offer | not_offer | unclear
                                   │
                                   ▼
          extract items (LLM, structured; context = previous 3 messages in same chat)
                                   │
                                   ▼
               normalise + validate (code) ──► flags
                                   │
                                   ▼
          match demand (code) ──► price (code: pricing engine) ──► decide outcome (code)
                                   │
                                   ▼
                    records (SQLite) ──► CSV / Google Sheet
```

The LLM's job ends at "extract items". Everything after that is deterministic code. Only pricing, outcome rules and coverage get tests (see Testing in `CLAUDE.md`).

### 4.1 Parsing exported chats

WhatsApp exports differ by phone OS, locale and app version. **Inspect the actual files first** (line-pattern counts, not full dumps), then handle what is present.

Known variants to check for:
- Android style `DD/MM/YY, h:mm am - Sender: text` vs iOS style `[DD/MM/YY, h:mm:ss AM] Sender: text`
- day/month order and 12h vs 24h clocks
- invisible Unicode characters around timestamps and names (e.g. narrow no-break space, left-to-right marks)
- multi-line messages: continuation lines carry no timestamp
- system lines: encryption notice, joins/leaves, group changes, "This message was deleted", "<This message was edited>"
- media placeholders: "<Media omitted>" or "<attached: …>" file references

Requirements:
- **No line silently lost.** The parser reports unparsed lines with file and line number.
- **Stable IDs:** `message_id = sha1(chat_id + sent_at + sender + ordinal_within_minute + text)`.
- **Sender role:**
  - `njt` if the sender is in `njt_senders`
  - `system` for system lines
  - otherwise `trader` (or `unknown` if no sender list exists yet)
- **One parser test** (`tests/test_parser.py`) with a few synthetic lines per variant actually found. Never use real lines.

### 4.2 Message profile report (`docs/reports/profile.md`)

Aggregates only:
- messages per chat and per sender role
- text vs attachment vs system share
- attachments by type (image / pdf / spreadsheet / other)
- messages per day
- length distribution
- estimated share of trader messages that contain offers (from the classifier once M3 runs)
- share of multi-item messages

This sizes the problem and answers two questions:
- How many offers arrive as attachments rather than text?
- Are offers mostly in groups or one-to-one?

---

## 5. Data model

### 5.1 Message

| Field | Type | Notes |
|---|---|---|
| message_id | str | stable hash (4.1) |
| chat_id, chat_name | str | from file name / header |
| sender | str | as shown in export |
| sender_role | enum | trader / njt / system / unknown |
| sent_at | datetime | ISO-8601 with +05:30 |
| text | str | full text, continuation lines joined with `\n` |
| msg_type | enum | text / attachment / system |
| attachment_name, attachment_kind | str / enum | image / pdf / spreadsheet / other |
| edited, deleted | bool | |
| source_file, line_no | str, int | traceability |

### 5.2 OfferItem (LLM output, validated by pydantic)

| Field | Type | Notes |
|---|---|---|
| item_index | int | order within message |
| raw_span | str | substring of the message this item came from |
| references_previous | bool | e.g. "same in 16gb 18k" |
| brand | enum | from vocabulary + `other` |
| model_raw, model_norm | str | as written / normalised |
| cpu_vendor | enum | intel / amd / apple / other / null |
| cpu_tier | str | i3/i5/i7/i9/ryzen_3/5/7/… |
| cpu_gen | int / null | |
| ram_gb | int / null | |
| storage_gb | int / null | 1 TB = 1000 |
| storage_type | enum | ssd / nvme / hdd / null |
| screen_in | float / null | |
| touch | bool / null | |
| gpu | str / null | |
| grade_raw, grade_norm | str, enum | A / B / C / D / unknown |
| condition_notes | str / null | |
| qty | int / null | |
| unit_price_inr | int / null | |
| lot_price_inr | int / null | |
| gst | enum | incl / excl / unknown |
| location | str / null | |
| llm_confidence | enum | low / medium / high |

**Leave a field null when the message doesn't state it. Never infer.**

### 5.3 Record (one output row)

| Field | Notes |
|---|---|
| record_id, message_id, item_index | `item_index` null for non-item records |
| received_at, chat_name, trader | |
| record_type | offer_item / not_an_offer / attachment_not_parsed / needs_human |
| all OfferItem fields | |
| demand_match, demand_ref | match / partial / none / no_demand_data |
| target_price_inr, price_ratio, tolerance_pct | from pricing engine |
| outcome, outcome_reason | §6 |
| suggested_action | proceed_to_confirm / counter_at_target / ask_price / ask_details / ignore / human_review |
| suggested_reply | stretch only (M7) |
| negotiation_status | always `none` in week 1 |
| validation_flags | list, e.g. `price_scaled_k`, `gst_basis_unclear`, `price_out_of_range`, `impossible_config` |
| model, prompt_version, pipeline_version, created_at | |

**Coverage invariant (test it):** every message with `sender_role` in {trader, unknown} and `msg_type` in {text, attachment} has at least one record.

NJT-side messages are stored and used as context but produce no record.

---

## 6. Outcome rules

Apply in this order. The first match wins.

| # | Condition | outcome | suggested_action |
|---|---|---|---|
| 1 | Attachment with no usable text | `attachment_not_parsed` | human_review |
| 2 | Classifier says not an offer | `not_an_offer` | ignore |
| 3 | Validation failed or `llm_confidence = low` | `needs_human` | human_review |
| 4 | Demand data exists and the item doesn't match it | `not_in_demand` | ignore |
| 5 | No unit price (and no lot price + qty) | `price_missing` | ask_price |
| 6 | Pricing engine can't price the config | `unpriceable` | ask_details |
| 7 | ratio ≤ 1.00 | `at_or_below_target` | proceed_to_confirm |
| 8 | 1.00 < ratio ≤ 1 + tolerance | `near_target` | counter_at_target |
| 9 | ratio > 1 + tolerance | `above_band` | counter_at_target |

Here, ratio = unit_price ÷ target_price.

Defaults until NJT answers (log each in `docs/questions.md`):
- **GST:**
  - assume the sheet's targets are **excluding GST**
  - an offer marked "+gst" is excl, "incl" is incl
  - unknown → compare as-is and flag `gst_basis_unclear`
- **Lot price:** unit price = lot ÷ qty when both exist; otherwise `price_missing`.
- **Price shorthand:** a price under 1,000 in a price position is read as thousands ("17.5" → 17,500) and flagged `price_scaled_k`.
- **Plausible range:** a unit price outside ₹3,000–₹1,50,000 (config) → `needs_human`, flag `price_out_of_range`.
- **Grade:** use it in pricing only if the sheet prices grades. Otherwise record it and don't price it.
- **Impossible configs:** if the sheet's validity rules reject a combination → `needs_human`, flag `impossible_config`.

Contract mapping: the case "near the target price but no negotiation completed" is `near_target` + `negotiation_status: none`. Every week-1 record of that type already states it.

---

## 7. Milestones

All milestones fall within week 1. Work them in this order. M4 labelling can run in parallel with M2–M3 once the template exists.

If the chat exports haven't arrived, do the M1 scaffold (repo, config, store) and then go straight to M2a, since the pricing sheet is already available. Come back to the parser and profile when the exports land.

| # | Milestone | Done when |
|---|---|---|
| M1 | **Scaffold + parser + profile.** Repo, pyproject, config, `.gitignore`, store, parser + its one test, profile report. | All export files parse; unparsed lines listed with file/line (target 0); `profile.md` written. |
| M2a ⏸ | **Read the pricing sheet.** Read every tab with openpyxl **including formulas**. Write `docs/pricing_logic.md`: inputs, lookup tables, formula chain, validity rules, quirks, open questions. **Stop for Vishal's review.** | Vishal confirms the write-up. |
| M2b | **Pricing engine.** Implement `njt/pricing.py` from the reviewed write-up. | The one pricing test reproduces **every** priced example in the sheet exactly; invalid combinations rejected as the sheet does. |
| M3 | **Extraction v1.** Classifier + item extraction prompts (versioned files), JSON-schema tool output, pydantic validation, normaliser, cache, cost log. Run on all messages. | Runs end to end on all exports; cost per 100 messages reported. |
| M4 | **Gold set tooling.** `eval/make_gold_template.py` samples a stratified set (§8.1) into `gold/to_label.csv` with 2 previous messages as context, and assigns dev/holdout split. Humans label per `docs/GOLD_SET_GUIDE.md`. | Template generated; Vishal and Alakh label ≥ 50 messages. |
| M5 | **Eval v1 on dev.** `eval/run_eval.py` computes §8.2 metrics, writes `docs/reports/eval_dev.md` with top failure modes (pseudonymised). Fix the top errors (prompt, normaliser or vocabulary). | Two dev iterations done; changes logged with prompt_version. |
| M6 | **Decide + sinks.** Outcome rules (§6) with one table-driven test, coverage test, records table, CSV export, Google Sheet writer (to a **Vero test sheet**, not NJT's), coverage check. | Coverage = 100% on all exports; sheet populated. |
| M7 | **(Stretch) Live path on test number.** See §9. | One WhatsApp message from Vishal's phone lands as a sheet row. |
| M8 | **Holdout eval + wrap-up.** Single run on holdout at the end of the week. Write `eval_holdout.md`, update `questions.md`, list week-2 decisions. | Artifacts in §1 complete. |

If time runs short, cut M7 first. Never cut the gold set, eval or coverage check.

---

## 8. Evaluation

### 8.0 How it works

The eval is **manual labelling once, automatic scoring every time**. It is not a test suite.

1. **Manual, once:** Vishal and Alakh hand-label a sample of real trader messages: what each message offers, field by field (`GOLD_SET_GUIDE.md`).
2. **Automatic, every run:** `eval/run_eval.py` compares the pipeline's output against those labels and writes a short report with numbers and the top failure modes. A rerun takes seconds, so every prompt, normaliser or model change gets measured the same way.
3. **Human reading:** Vishal reads the summary and the top failure modes only, not every row.

What the eval is for:
- knowing whether extraction is good enough before any trader sees the agent
- comparing prompt versions and models (e.g. the Sonnet vs Haiku cost decision) on the same messages
- giving NJT honest numbers
- a dry run of the format the week-2 UAT test set will use

### 8.1 Gold set

- **Size:** at least 50 trader messages, ideally 60–80.
- **Stratified sample:** multi-item stock lists, single offers, follow-ups that reference earlier messages ("same in 16gb"), very short messages, Hinglish, non-offers (greetings, logistics, payment talk), and attachments.
- **Split:** roughly 50/50 into `dev` and `holdout`, assigned by the script.
  - **Holdout discipline:** don't look at holdout outputs while tuning prompts. Run holdout once, at M8.
  - The UAT test set agreed with NJT in week 2 is a **separate** set.

### 8.2 Metrics

| Metric | Definition | Initial target |
|---|---|---|
| Coverage | share of in-scope messages with ≥ 1 record | **100% (hard)** |
| Offer detection | message-level precision / recall for "contains an offer" | ≥ 95% recall |
| Item recall | gold items matched by an extracted item | ≥ 95% |
| Item precision | extracted items that match a gold item | ≥ 90% |
| Price accuracy | exact `unit_price_inr` on matched items | ≥ 95% |
| Quantity accuracy | exact `qty` on matched items | ≥ 95% |
| Config fields | brand, model_norm, cpu_tier, cpu_gen, ram_gb, storage_gb, screen_in | ≥ 90% each |
| Outcome agreement | outcome from extracted fields vs outcome from gold fields (both via the engine) | report |
| needs_human rate | share of records routed to a human | ≤ 10% |
| Cost and latency | tokens, cost per 100 messages, seconds per message | report |

These targets are starting points to revisit after the first dev run, not contract numbers.

**Item matching:** within a message, match each extracted item to a gold item by best agreement on (model_norm, ram_gb, storage_gb, unit_price_inr). Report unmatched items on both sides.

### 8.3 Eval report format

For each run:
- metrics table
- per-field accuracy
- confusion of outcomes
- top 10 failure modes, each with count, pseudonymised short example, suspected cause and proposed fix
- model, prompt_version and cost

---

## 9. Stretch (M7)

### 9.1 Webhook on Meta's test number

- Vishal creates a Meta developer app with the WhatsApp product. Meta provides a test business number, and Vishal's own phone is added as an allowed recipient.
- `webhook/app.py` (FastAPI):
  - implements webhook verification (verify token from `.env`)
  - receives incoming messages
  - converts each into the same `Message` model
  - runs the pipeline and appends records to the test Google Sheet
- Expose locally through a tunnel for testing.
- **Send nothing**, except optionally an acknowledgement to Vishal's own number.
- Keep the "incoming payload → `Message`" conversion in a small **channel adapter**. In week 2 the live source may be Meta directly or a WhatsApp partner (BSP) running coexistence, and only the adapter should change.

### 9.2 Suggested replies

For `near_target`, `above_band`, `price_missing` and `unpriceable`:
- Produce a short suggested reply from **deterministic templates** filled with structured fields (e.g. counter at target, ask price, ask missing spec).
- The reply must never state or imply a commitment. Wording stays "subject to confirmation".
- Store it in `suggested_reply`. **Do not send it.**
- LLM rewording can come later, after templates are reviewed.

---

## 10. Out of scope for week 1

- Live WhatsApp channels, NJT's real number, sending any message to traders
- Multi-turn negotiation and recording agreed deals
- ERP integration
- Parsing attachments (images/PDF/Excel stock lists). Count them in the profile only.
- NJT hosting, deployment, NJT's real sheet
- Dashboards or UI

---

## 11. Week 2 preview (brief)

To be planned after the week-1 results:
- **Live channel:**
  - NJT's new purchase number, set up in NJT's own Meta Business account. Business verification is not required for a small pilot, since replies to traders who message first are not capped.
  - Channel model, pending NJT's decision:
    - (A) direct on the Cloud API: only the agent is on the number, and buyers approve replies through a relay we build
    - (B) coexistence through a WhatsApp partner: buyers keep using the number in the WhatsApp Business app, and the agent reads and drafts
  - a forward-to-number path for offers that arrive in groups the API can't read
  - hosting for the always-on webhook on NJT's chosen infrastructure
- **Demand:** daily ERP query integration (sales run rate + stock → days of inventory → open demand).
- **Negotiation assist:**
  - suggested replies that an NJT person approves, edits or sends
  - record the agreed outcome only after human confirmation
- **Attachments:** parse Excel stock lists and/or images, if the profile shows a large share and NJT agrees it's in scope.
- **Deployment and handover prep:** host on NJT's chosen infrastructure and write to NJT's real sheet.
- **UAT preparation:**
  - an agreed UAT test set with NJT
  - pilot preparation with 3–5 traders for weeks 3–4

---

## 12. Open questions (start `docs/questions.md` with these)

| Question | Default meanwhile |
|---|---|
| Which senders in the chats are NJT staff? | Ask Alakh; until then `unknown` |
| Are the sheet's target prices incl. or excl. GST? | Excl.; flag mismatches |
| Tolerance above target: 5% or 10%? Same for all models? | 5%, config |
| Does the sheet price grades / conditions? | Record grade; price only if the sheet does |
| How do traders quote lots, and does NJT buy lots? | unit = lot ÷ qty |
| Demand sheet format and update frequency | Synthetic list of (brand, model family, gen range, qty) |
| Which chats are trader chats vs internal or customer chats? | Alakh's selection only |
| Price shorthand conventions ("17.5", "17.5k", "17,500/-") | §6 defaults, flagged |