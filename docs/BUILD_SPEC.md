# Build spec — NJT Purchase Agent

Owner: Vishal. Kickoff: 6 Oct 2026; the contract timeline counts from this date. Week 1 = 6–12 Oct, week 2 = 13–19 Oct, pilot = weeks 3–4 (20 Oct – 2 Nov).

This spec replaces the earlier week-1 spec. It covers the whole build. Work milestone by milestone (§17).

---

## 1. Goal

A WhatsApp purchase agent for NJT that:
- pushes requirements to traders
- reads and prices their offers (text and PDF)
- replies within guardrails
- records every offer in NJT's sheet as Winning, Lost or Escalated
- reports on the pilot

What "done" means, in priority order:
1. **Acceptance test.** In UAT, 100% of trader offers received through the agreed channel land in the agreed sheet with a clear outcome. That includes near-target offers where negotiation wasn't completed.
2. **Pilot.** The agent runs on NJT's number with 3–5 traders in weeks 3–4.
3. **Pilot report** at the end of the pilot.

## 2. Business context

Facts from conversations with NJT. Treat them as unverified; the data wins.

- **Speed.** NJT promises customers delivery in about 14 days, so purchases need to close within a few days.
- **Where offers arrive.**
  - Historically: in WhatsApp groups, one group per trader, with an NJT salesperson in each.
  - Going forward: traders message NJT's new purchase number one-to-one. The API cannot read groups.
  - Offers that still arrive in groups get forwarded to the number by NJT staff.
- **What offers look like.** Abbreviated, often Hinglish, often several items per message. Fields include brand, model, CPU tier and generation, RAM/storage, screen, sometimes GPU or touch, condition, quantity, price and GST terms. Stock lists sometimes arrive as PDF, Excel or photos.
- **Pricing.**
  - NJT's Price Finder computes a target cash price for a config: an additive base value, scaled differently for Grade A and As Is.
  - Details are in `PRICING_NOTES.md`.
  - Lookups that fail show "Ask NJT".
- **Acceptable price.** Below target is fine. A "winning deal" is within +5% of target (tolerance is config). Above that, negotiate or let it go.
- **Like with like.** Confirm condition (Grade A / Import / As Is) and GST terms before treating a price as comparable.
- **Matching** (from NJT's scope doc):
  - laptops: brand + model + processor must match the requirement, while RAM/SSD can differ, with the price adjusted
  - desktops: brand/chassis must match, and the rest is adjustable. Whether NJT buys desktops at all is an open question.
- **What stays human:** confirming any deal, advance payment to traders, sample testing, engineer verification visits.

## 3. Scope

| Item | Status |
|---|---|
| Read trader text offers, extract items, price against the Price Finder | **In** |
| Ask for missing details: price, condition, GST terms, specs | **In** |
| Basic counter-offers within NJT's limits (on their own when every gate holds, else approved by a buyer; never a commitment: DEC-046, 19 Oct) | **In** |
| Match offers to requirements (Open Demand now; To Purchase when access arrives), including model for B2B rows | **In** |
| Record every offer: Offers Log + Winning / Lost / Escalations tabs | **In** |
| Human takeover of any chat; kill switch | **In** |
| Push requirements to traders + one follow-up | **In** |
| PDF stock lists read into offer rows | **In** |
| Pilot report | **In** |
| Photos and videos: store and link in the sheet, no processing | **In (link only)** |
| Voice notes: store and link, no transcription | Link only now; transcription is a later add-on |
| Excel stock lists | Optional: same path as PDFs, only if they appear in the data and time allows. Not promised. |
| 4-day requirement / PO tracking and PO-based metrics | **Parked** (definition unclear). Store the timestamps that would allow it later; build nothing for it. |
| Desktops | Behind a config flag until NJT confirms they buy them |
| ERP integration, purchase orders, payments, grading laptops, dashboards beyond the sheet | Out |

## 4. Inputs and status

| Input | Status | Blocks | Put it in |
|---|---|---|---|
| Pricing sheet (a vendor copy of the Price Finder) | Have it. Vishal downloads it as .xlsx | A2 | `data/raw/pricing/` |
| Open Demand tab | In the same file | A3 | (same) |
| Chat exports from NJT (2+ temporary from Alakh, proper ones from NJT's phone) | Pending | C1 only | `data/raw/chats/` |
| NJT staff names/numbers in those chats | Pending | C1 sender roles | `config/njt.yaml` |
| Self-made test export (a WhatsApp group Vishal and Alakh fill with invented offers) | Vishal can make it now | A5 parser | `data/raw/chats_test/` |
| Master "NJT Buy Price" sheet, To Purchase tab, Purchase Dashboard | Access pending | C2 | read via Sheets API |
| Answers to pricing, demand and negotiation questions | Pending | C2 (switches) | `config/njt.yaml` |
| Past purchase log (deals with the price actually paid) | Pending | Pricing sanity check | `data/raw/purchases/` |
| Sample lot files (PDF/Excel) | Pending | B4 tuning | `data/raw/lots/` |
| OpenAI API key + model choice (`llm.model`) | Vishal | A5 | `.env`, config |
| Google service account + Vero test sheet | Vishal | A4 sheet writer | `.env`, config |
| Meta developer app + test number, Vishal's phone as recipient | Vishal | B1 | `.env` |
| NJT Meta Business account, SIM, partner signup, hosting, approved templates | NJT (Alakh's list) | C3 | — |

**If an input is missing, build against a synthetic stand-in, note it in `questions.md`, and move on.**

## 5. Architecture

```
                 ┌──────────── offline (exports) ────────────┐
exported chats ──► parse ─┐
                          ├─► messages (SQLite) ─► classify + extract (LLM)
WhatsApp webhook ─► channel adapter ─► media store         │
   (test number now; partner later)                        ▼
                                  normalise + validate (code) ─► flags
                                                           │
                         match requirement (code) ─► price (code) ─► decide + route (code)
                                                           │
                         ┌─────────────────────────────────┼──────────────────────┐
                         ▼                                 ▼                      ▼
              Offers Log / Winning /             conversation layer       pilot report
              Lost / Escalations (sheet)     (reply templates, approvals,
                                              takeover, guardrails, outbox)
                                                           │
                         requirement pushes + follow-ups ──┘ (templates, timer jobs)
```

- The offline path (exports) and the live path (webhook) share everything after the `Message` model.
- The offline path never sends anything.

### 5.1 Parsing exported chats

WhatsApp exports differ by phone OS, locale and app version. **Inspect the actual files first** (line-pattern counts, not full dumps), then handle what is present. Known variants:
- Android style `DD/MM/YY, h:mm am - Sender: text` vs iOS style `[DD/MM/YY, h:mm:ss AM] Sender: text`
- day/month order; 12-hour vs 24-hour clocks
- invisible Unicode characters around timestamps and names (narrow no-break space, left-to-right marks)
- multi-line messages, where continuation lines carry no timestamp
- system lines: encryption notice, joins and leaves, group changes, "This message was deleted", "<This message was edited>"
- media placeholders: "<Media omitted>", or "<attached: …>" file references when exported with media

Requirements:
- **No line silently lost.** Report unparsed lines with file and line number.
- **Stable ids:** `message_id = sha1(chat_id + sent_at + sender + ordinal_within_minute + text)`.
- **Sender role:** `njt` if the sender is in `senders.njt_senders`, `system` for system lines, otherwise `trader`. Use `unknown` if no sender list exists yet.
- Exports come only from the phone that owns the account. WhatsApp Web and Desktop can't export. A chat with Advanced Chat Privacy turned on may refuse to export; log it and move on.

### 5.2 Message profile report (`docs/reports/profile.md`, C1)

Aggregates only:
- messages per chat and per sender role
- text vs attachment vs system share
- attachments by kind (photo / pdf / spreadsheet / voice / other)
- messages per day; length distribution
- the share of trader messages containing offers, and the share with several items

It answers two questions: how many offers arrive as attachments rather than text, and whether Excel lists justify `documents.xlsx_enabled`.

## 6. Data model

### 6.1 Message (both sources)

| Field | Notes |
|---|---|
| message_id | stable hash for exports; WhatsApp message id (`wamid`) for live |
| source | export / live |
| chat_id, chat_name | export file or trader phone |
| sender, sender_phone, sender_role | trader / njt / agent / system / unknown |
| direction | inbound / outbound / echo (a buyer's message sent from the Business app) |
| sent_at | ISO-8601, +05:30 |
| text | continuation lines joined with `\n` |
| msg_type | text / image / document / audio / video / sticker / system / other |
| attachment_kind | photo / pdf / spreadsheet / voice / video / other |
| media_ref | stored path or link |
| forwarded, reply_to, edited, deleted | |
| source_file, line_no | exports only |

### 6.2 Message intent (LLM, per inbound trader message)

`new_offer` / `price_revision` / `acceptance` / `decline` / `details_answer` / `question` / `other`.

- Revisions, acceptances, declines and details answers link to an open offer through the WhatsApp reply context first, then the most recent open offer in that chat.
- If the link is ambiguous, escalate.

### 6.3 OfferItem (LLM output, validated by pydantic)

| Field | Notes |
|---|---|
| item_index, raw_span, references_previous | |
| source_kind, page, row | text / pdf / xlsx; page/row for documents |
| device_type | laptop / desktop / aio / unknown |
| brand | from vocabulary + `other` |
| model_raw, model_norm | |
| cpu_vendor, cpu_tier, cpu_gen | gen null for Ryzen unless stated |
| ram_gb, ram_type | ram_type ddr3/ddr4/ddr5/null; never inferred by the LLM |
| storage_gb, storage_type | 1 TB = 1000; ssd / nvme / hdd / null |
| screen_in, touch, gpu | |
| condition_raw, condition_norm | grade_a / import / as_is / unknown |
| battery_raw, display_raw, paint_raw | as written; normalised in code against the Proposal Form lists |
| qty, unit_price_inr, lot_price_inr | |
| gst_terms | plus_gst / incl_gst / cash / unknown |
| location | |
| llm_confidence | low / medium / high |

**Leave a field null when it isn't stated. Never infer.** Code may derive values later (for example DDR type from CPU generation), but only behind a config switch and with a flag.

### 6.4 Offer (one per item, stateful)

offer_id, message_id, item fields, trader, requirement_ref, target_price_inr, price_basis (grade_a / as_is), price_ratio, tolerance_pct, walk_away_inr, outcome, outcome_reason, tab, status, rounds, last_counter_inr, flags, timestamps (received, first_reply, countered, closed), model, prompt_version, pipeline_version, config_hash.

Status lifecycle:
```
new → priced → (awaiting_trader) → (countered) → winning_pending_confirmation
                                   ↘ lost
                   any state → escalated | human_handling
```

### 6.5 Other entities

- **Requirement:** req_id, source (open_demand / to_purchase), type (b2b / replenishment), brand, model (B2B), processors[], price_band, qty, created_at.
- **Trader:** name, phone, opted_in, opted_in_at, pilot, agent_enabled, notes. Maintained in the sheet's Traders tab.
- **Push:** push_id, trader, req_ids, template, sent_at, status, follow_up_sent_at, replied_at.
- **PendingReply:** reply_id, offer_id, chat, template_id, draft_text, price_in_text, created_at, approved, edited_text, sent_at, expired.

## 7. Pricing

Full notes are in `PRICING_NOTES.md`. In short:
- **Base value** = processor + RAM + storage (+ screen adjustment for laptops) + brand adjustment + GPU adjustment, all looked up in the Lists tab.
- **Grade A target** and **As Is target** are computed from the base with constants stored in Lists.
- **"Import" condition:** NJT doesn't use it (DEC-023). A trader who writes it is asked Grade A or As Is, like an unstated condition.
- **Validity:** the sheet's RAM check (confirmed from its cell comment; see `PRICING_NOTES.md` §5) rejects impossible CPU-generation/DDR combinations, and when it warns the sheet calculates no price. Mirror that exactly: no price, `impossible_config`, Escalations. A failed lookup means "Ask NJT", which also goes to Escalations.
- **Source:** the .xlsx download now. In C2, switch to the master sheet through the Sheets API with a read-only service account, behind the same interface.
- **Unknowns are config switches with defaults** (§12 of `PRICING_NOTES.md`). Every priced offer carries `pricing_rules_unconfirmed` until Vishal marks the rules confirmed in config.

## 8. Demand matching

- **Now:** the Open Demand tab, where each row is brand + "any of these processors" + qty.
  - Treat rows as alternative pools. Record every matching row id. Don't add up quantities.
  - Demand rows and price lists use different spellings ("INTELM5" vs "Intel Core M5"), so build a mapping table in `vocabulary.py`.
- **Later:** the To Purchase tab, with two row types:
  - B2B rows: a specific model; model must match
  - replenishment rows: brand + processor list + price band
  - Build the matcher against a `Requirement` interface now and use synthetic To Purchase rows until access arrives.
- **Laptops:** brand + processor must match (and model, for B2B rows). RAM/SSD may differ; the engine simply prices the offered config.
- **Desktops:** behind `demand.desktops_enabled`, default false.
- **Result per item:** `match` / `partial` (some fields unknown) / `none` / `no_demand_data`.
- **Pushes narrow the search:** when a trader replies within the window after a push, match against the pushed requirements first.

## 9. Outcomes, escalation and tab routing

Apply per offer item, in order. The first match wins. **Every record appears in the Offers Log.** The Tab column says where else it appears.

| # | Condition | outcome | Tab | Agent action |
|---|---|---|---|---|
| 1 | Photo, video or voice note with no usable text | `attachment_linked` | Escalations | none (link stored) |
| 2 | Not an offer | `not_an_offer` | Offers Log only | none |
| 3 | Validation failed or `llm_confidence = low` | `needs_human` | Escalations | none |
| 4 | Brand or config the sheet can't price ("Ask NJT") | `ask_njt` | Escalations | none |
| 5 | Impossible config (validity rules) | `needs_human` + `impossible_config` | Escalations | none |
| 6 | Demand data exists and the item clearly doesn't match | `not_in_demand` | Offers Log only | none (config can enable a polite reply) |
| 7 | Missing price, condition, GST terms (if `ask_gst_terms`) or a spec the price needs | `incomplete` | Offers Log | ask the missing details one question per message (a linked pair at most), in the configured order (DEC-034) |
| 8 | A question the trader's reply doesn't answer, or no reply within `ask_timeout_hours` | `unclear_after_ask` | Escalations | none |
| 9 | Lot over `large_lot_qty` units or `large_lot_value_inr` | `large_lot` | Escalations (still priced, for the buyer) | none |
| 10 | ratio ≤ 1.00 | `at_or_below_target` | Winning (pending confirmation) | none: the buyer confirms |
| 11 | 1.00 < ratio ≤ 1 + tolerance | `near_target` | Winning (pending confirmation) | none |
| 12 | ratio > 1 + tolerance | `above_band` | Offers Log | counter at target (§10) |

Notes on the rules:
- ratio = comparable unit price ÷ target price. "Comparable" applies the GST factor for the stated terms (config; unconfirmed).
- **Re-evaluation:** a trader's answer to an ask re-runs the item through these rules.
- **Lot price:** unit = lot ÷ qty when both exist; otherwise treat the price as missing.
- **Shorthand:** a price below `price_shorthand_k_threshold` in a price position is read as thousands and flagged `price_scaled_k`.
- **Plausible range:** a unit price outside `plausible_unit_price_inr` gets `needs_human` + `price_out_of_range`.

After a counter:
- The trader accepts, or revises to ≤ walk-away → Winning (pending confirmation).
- The trader revises above walk-away and rounds < `max_rounds` → another counter.
- Rounds are used up, or the trader declines → Lost, with reason `price_above_band` or `trader_declined`.
- No reply within `lost_after_hours` → Lost, reason `no_reply`.

**Takeover:** an echo in the chat sets status `human_handling` and stops the agent in that chat. The buyer sets the final status in the sheet; a sync job reads it back for the report.

**Coverage invariant:**
- Every inbound trader message (text or attachment) has ≥ 1 record.
- Every offer item has a row in the Offers Log with an outcome.
- NJT-side messages and echoes are stored and used as context. They produce no offer records.

## 10. Conversation layer

- **State:** per chat and per offer, as in §6.4. Generic machinery in `core/conversation.py`; NJT rules in `njt/`.
- **Reply templates** (`njt/replies.py`, wording in `docs/reply_templates.md`; drafted in B2, reviewed by Vishal before live sending). They are deterministic strings filled with structured fields:
  - `ask_missing`: one question per message (a linked pair at most), covering every item that lacks that detail
  - `counter_at_target`: per item, states NJT's price "subject to confirmation"
  - `acknowledge` (optional) and `not_needed` (optional): off by default
  - `escalation_hold`: "our team will get back to you", sent only if config enables it (on since DEC-046: for questions only a person can answer, once a day per chat)
  - `ask_best_price` (DEC-046): "please share your best price", after our counter, when the trader asks for more without a number
  - `llm_reply` (DEC-046): the one reply not from a fixed text: the LLM drafts a short answer to a plain question from a few given facts; no numbers, nothing that commits NJT, checked by code, approved by a buyer while set to `approve`
  - English by default, short, matching trade shorthand (17.5k). Hinglish variants later, if NJT wants them.
- **Autonomy per action** (config):

  | Mode | Meaning |
  |---|---|
  | `off` | no message |
  | `suggest` | draft written to Pending Replies; the buyer sends it themselves from the app |
  | `approve` | draft written to Pending Replies; the agent sends it after the buyer ticks approve (the buyer may edit) |
  | `auto` | sent directly |

  Pilot defaults:
  - `ask_missing: auto`
  - `counter_at_target: approve`, but a counter goes on its own when every gate in `autonomy.auto_counter` holds (DEC-046, 19 Oct): pricing rules confirmed, not a lot, read with high confidence, nothing assumed beyond agreed rules, at most 1.30x target, at most ₹3 lakh, counters 1-2, the trader ticked `auto_counter`. Aim: 80% agent, 20% person.
  - `ask_best_price: auto`, `escalation_hold: auto`, `llm_reply: approve` (DEC-046)
  - `acknowledge: off`
  - `not_needed: off`
  - There is no accept action at all.
- **Counter offers:**
  - opening counter = target × `negotiation.opening_factor` (default 1.00)
  - never above walk-away
  - at most `max_rounds` counters (default 2)
- **Stock lists from PDFs** get no automatic counters. Their items go to the sheet, and replies for them are `suggest` only.
- **Guardrails** (`njt/guardrails.py`, every send goes through it):
  - Sending is allowed only if:
    - the kill switch is off (`.env` `AGENT_SENDING_ENABLED` and the Control tab cell)
    - the recipient passes the allowlist rules (Hard rule 1)
    - the trader's `agent_enabled` is true
    - the chat isn't in takeover
  - Free-form messages go only inside the 24-hour window. Outside it, templates only.
  - A message containing a price must come from a reply template, include the "subject to confirmation" wording, and every price in it must be ≤ the offer's walk-away.
  - Block banned phrases: "confirmed", "deal done", "we will buy", "PO", "payment", "advance", and Hinglish equivalents (list in config).
- **Takeover:** an echo in a chat:
  - cancels that chat's pending drafts
  - pauses sending there for `takeover_pause_hours`
  - marks open offers `human_handling`
- **Quiet window (Proposed, 8 Oct 2026; DEC-018):** traders often split one offer across several quick messages.
  - Before any outbound action in a chat (sending, or writing a draft to Pending Replies), wait until the trader has been silent there for `conversation.quiet_window_seconds` (config, default 75).
  - Each new trader message in that chat restarts the window. Each chat has its own window.
  - When it ends, decide on the chat's state as it is then, so continuation messages are already merged into their offer.
  - Recording is never delayed: every inbound message is still stored and logged at once (coverage). Only outbound actions wait.
  - The timer job must run at least as often as the window.
- **Outbox:** every send is recorded before the API call; retries are idempotent; delivery and failure statuses come back from status webhooks.

## 11. Live channel

- **Adapter interface (`core/channel/base.py`):**
  - parse a webhook payload into `Message`s and status events
  - send text
  - send a template
  - fetch media
- **`meta_cloud.py`:** Meta Cloud API. Used now with the test number, and later if NJT ever goes direct.
- **`bsp.py`:** finished in C3, once NJT picks a partner.
  - Some partners pass Meta's payload through unchanged; others wrap it and rename events. For example, the echo event is called `message.echo` by one partner and `smb_message_echoes` by Meta.
  - Map whichever arrives to the same `Message` model with `direction=echo`.
- **Webhook (`webhook/app.py`):**
  - GET verification
  - POST signature check (`X-Hub-Signature-256`, app secret)
  - return 200 fast and process from a SQLite queue
  - dedupe by message id, because webhooks can arrive more than once
  - store status events
- **Media (verified against Meta docs, 7 Oct 2026):**
  - A media URL from the API expires after 5 minutes.
  - Media from a webhook can be downloaded for 7 days using its media id.
  - So download on receipt, store it (`media.store`: local in dev; Google Drive folder or NJT bucket for the pilot), and put the stored link in the sheet.
  - Never link Meta's temporary URL.
- **Groups:** the API can't read them. Messages forwarded by NJT staff (numbers in `njt_staff_numbers`) are treated as offers with trader `forwarded_by:<staff>`. The agent never auto-replies to staff numbers.
- **Pilot scoping:** with `pilot_traders_only: true`, every inbound message is still recorded (coverage), but the agent replies only to pilot traders.

## 12. Requirement pushes and follow-ups

- **Source:** open requirements from §8, filtered by `pushes.brands` / `pushes.max_requirements_per_push`.
- **Recipients:** traders with `opted_in` and `agent_enabled` in the Traders tab. Meta requires opt-in before business-initiated messages. NJT collects it when introducing the number (intro text in `WHATSAPP_TEMPLATES.md`).
- **Message:** one approved template per trader per push, with the requirement summary as variables.
  - Re-verify at setup: Meta rejects newlines and long runs of spaces inside template variables, so keep the summary on one line ("Dell i5 8th–10th 50 | HP i5 8th 40"). Show "+N more, reply LIST" when it's too long.
  - A reply opens the 24-hour window, and then the full list goes as free text.
- **Follow-up:** one only, after `follow_up_after_hours`, if the trader hasn't messaged since the push. It uses the follow-up template.
- **Opt-out:** "STOP" (and variants in config) sets `opted_in: false` and sends one confirmation.
- **Limits:**
  - `pushes.daily_cap`
  - Until NJT's business is verified, Meta limits business-initiated conversations to roughly 250 people a day. Re-check the current limit in Meta's docs at setup.
- **Linking:** offers arriving after a push carry `push_id` and are matched to the pushed requirements first.
- **Dev:** create matching templates in the test account and send only to allowlisted numbers.
- **Run:** `pushes` is a CLI with `--dry-run` that prints what would be sent. Live pushes are triggered by Vishal or NJT, not on a schedule, until the pilot has settled.
- **Template category:** Meta assigns utility or marketing at review. Store the category and log the cost per send.

## 13. PDF stock lists (and optional Excel)

- On a document message:
  1. store the file
  2. classify it by MIME type
  3. for PDFs, send the file to the OpenAI Responses API as an `input_file` (base64 or file id), with `detail` from `llm.pdf_detail`, and the same structured-output schema as text extraction
- The model reads both the extracted text and an image of each page, so scanned PDFs work too, with lower accuracy. Check the current file-input docs before building.
- Limits:
  - OpenAI's docs say each file must be under 50 MB. Older guidance also mentioned a 100-page limit per request, so check the current limit. Split larger files with pypdf either way.
  - Above `documents.max_pages` (default 20), escalate instead of reading.
- Each extracted row becomes an OfferItem with `page` and `row`, then is priced and routed like text items.
- A PDF that yields no items gets one record, `pdf_no_items`, routed to Escalations.
- Low-confidence rows go to Escalations. No automatic counters for document items (§10).
- **Excel (optional, `documents.xlsx_enabled`, default false):** convert the sheet to a text table with openpyxl and reuse the same extraction. Enable it only if the C1 profile shows Excel stock lists.
- Accuracy is measured in C1 on a small PDF gold set (5–10 real lot files), not promised in advance.

## 14. Output sheet

**Pilot:** the Vero test sheet, then NJT's sheet when Vishal switches `outputs.google_sheet_id`. When access to NJT's Purchase Dashboard arrives, rename columns to match theirs.

| Tab | One row per | Columns |
|---|---|---|
| Offers Log | offer item (plus one row per non-item record) | received_at, trader, trader_phone, source (text/pdf/photo/voice), item summary, config fields, condition, gst_terms, qty, their_price, target_price, ratio, requirement_ref, outcome, status, flags, media_link, message_ref |
| Winning | offer that reached winning_pending_confirmation | date, trader, trader_phone, config, condition, qty, their_price, our_target, ratio, requirement_ref (link to the requirement row), status (pending NJT confirmation), buyer, notes |
| Lost | offer that ended | date, trader, trader_phone, config, qty, their_last_price, our_last_counter, target, reason_lost, requirement_ref |
| Escalations | offer or message needing a human | date, trader, reason, summary, media_link, suggested_next_step, assigned_buyer, resolved |
| Pending Replies | draft awaiting a buyer | chat, offer, draft_text, approve (checkbox), edited_text, status |
| Traders | trader (maintained by NJT/us) | name, phone, opted_in, opted_in_at, pilot, agent_enabled, notes |
| Pushes | push | date, trader, requirements, template, status, follow_up, replied |
| Control | — | sending_enabled, last_job_run, pipeline_version |

Rows update in place by `offer_id` (stored in a hidden column). The sheet writer is idempotent.

Buyers write back in two places:
- the Winning status column (`bought` / `dropped`)
- the Escalations `resolved` column

A sync job reads these back for the pilot report. The agent never treats `bought` as anything it did.

## 15. Evaluation

- **Manual labelling once, automatic scoring every time.** See `GOLD_SET_GUIDE.md`.
- **Gold set:** ≥ 50 real trader messages from NJT's exports (60–80 ideally), stratified, split 50/50 into dev and holdout. Plus 5–10 PDFs when lot files arrive.
- **Holdout discipline:** tune on dev only, and run holdout once at the end of C1. The UAT test set agreed with NJT is a separate set.
- **Before real exports arrive:** run the pipeline on `eval/synthetic/` (30–40 invented messages in NJT's style, written by you, reviewed by Vishal). This proves the plumbing, not quality. Don't tune prompts hard on invented text.

| Metric | Target (starting point, not a contract number) |
|---|---|
| Coverage | **100% (hard)** |
| Offer detection recall | ≥ 95% |
| Item recall / precision | ≥ 95% / ≥ 90% |
| Price and quantity exact | ≥ 95% |
| Config fields (brand, model, cpu tier/gen, RAM, storage, screen, condition) | ≥ 90% each |
| Intent accuracy (revision / accept / decline / details) | report |
| Outcome agreement (extracted vs gold fields, both through the engine) | report |
| Escalation rate | ≤ 15% of offer items, excluding photos |
| Cost and latency | cost per 100 messages, seconds per message, report |

- **Report format:** a metrics table, per-field accuracy, an outcome confusion table, the top 10 failure modes with count, a pseudonymised short example, suspected cause and proposed fix, and the model, prompt_version and cost.

## 16. Pilot report (agreed deliverable)

Generated by `njt/pilot_report.py` as Markdown plus a sheet tab, for any date range.

| Section | Contents |
|---|---|
| Volume | traders active, messages in, offer items by source (text / PDF / photo / voice) |
| Coverage | % of inbound trader messages with records (must be 100%) |
| Outcomes | Winning / Lost / Escalated counts; lost reasons; escalation reasons |
| Price | median ratio to target; share at/below target and within band; by brand and CPU tier |
| Pushes | sent, delivered, read, replied; reply rate; median time to first offer |
| Speed | agent's median time to first reply |
| Human-in-the-loop | drafts approved / edited / rejected; takeovers |
| Quality | extraction accuracy (latest eval + UAT); pricing gaps ("Ask NJT" counts by reason) |
| Cost | LLM and WhatsApp spend; cost per offer |
| Findings | issues found and recommended next steps (written by Vishal) |

PO conversion and 4-day metrics are excluded (parked).

## 17. Phases and milestones

| # | Milestone | Needs | Target | Done when |
|---|---|---|---|---|
| **A** | **Core pipeline. No NJT inputs needed.** | | **Week 1** | |
| A1 | Scaffold: pyproject, config loader (`config_hash`), `.env`, store, all schemas | — | | Schemas validate; `uv run pytest` runs |
| A2 ⏸ | Pricing engine. First check whether Lists holds values or only import formulas (if empty, stop and report). Read the formulas, comments and named ranges, then go straight to code: engine + vocabulary normaliser + config switches + `test_pricing.py`. Then write a one-page `docs/pricing_logic.md` listing anything that differs from `PRICING_NOTES.md`. **Stop for review with the test results.** | xlsx | | `test_pricing.py` reproduces every sheet-computed price available, exactly. Invalid combos give no price, as the sheet does. |
| A3 | Demand matcher (Open Demand + synthetic To Purchase) | A2 | | Correct pools matched on invented cases; mapping table built |
| A4 | Decide + routing + sinks: outcomes (§9), Offers Log/Winning/Lost/Escalations to CSV and the Vero test sheet, coverage check | A2, A3 | | `test_outcomes.py`, `test_coverage.py` pass; sheet populated from synthetic records |
| A5 | Extraction v0 (intent + items, versioned prompts, cache, cost log); export parser on the self-made test export; eval harness; `eval/synthetic/` set | OpenAI key + model | | End-to-end run on synthetic messages; parser handles the test export with 0 unparsed lines; eval runs |
| **B** | **Live loop on Meta's test number** | | **Week 2** | |
| B1 | Channel adapter + webhook + media store + outbox + status events | Meta test app | | A message from Vishal's phone becomes sheet rows; a photo is stored and linked |
| B2 | Conversation layer: states, reply templates, autonomy modes, Pending Replies approval, takeover, kill switch, guardrails, per-chat quiet window before any outbound action (Proposed, §10). Draft `reply_templates.md` as you go; sending stays limited to the allowlisted test numbers, and Vishal reviews the wording before live sending. | B1 | | `test_guardrails.py` passes; full loop on the test number: offer → ask → answer → counter (approved) → revision → Winning |
| B3 | Pushes + follow-ups + opt-in/STOP + reply linking (test templates) | B2 | | Dry run correct; a push and a follow-up delivered to Vishal's phone; the reply links to the requirement |
| B4 | PDF stock lists (and optional Excel) on self-made PDFs | A5 | | A 2-page invented list becomes priced rows; a 0-item PDF escalates |
| **C** | **Real data and NJT setup, as inputs arrive** | | **Week 2** | |
| C1 | NJT exports: parser variants, `profile.md`, gold-set labelling (humans), eval on dev, fix the top errors, holdout once. PDF gold set if lot files arrive. | exports | | Holdout report; profile answers how many offers arrive as attachments |
| C2 | NJT sources: master sheet + To Purchase via the Sheets API; apply NJT's answers by flipping switches; sanity-check pricing against past purchases | access, answers | | `pricing_rules_unconfirmed` cleared where answered |
| C3 | Deploy on NJT's hosting; NJT number through the partner (`bsp.py`); templates approved in NJT's account; UAT test set agreed with NJT; dry run on real traffic with sending off | NJT setup | | Live inbound recorded on NJT's number with sending off; UAT set run with coverage 100% |
| **D** | **Pilot** | | **Weeks 3–4** | |
| D1 | Pilot ops: turn on live sending for 3–5 traders; daily check of Escalations and errors; fixes | C3 | | Pilot running; UAT passed |
| D2 | Pilot report | D1 | | Report generated for the pilot period |

Nothing in scope gets cut. If time runs short:
- B4 (PDFs) goes live during the pilot rather than at its start.
- Never cut coverage, the pricing test, the gold set or the guardrails.

## 18. Out of scope / parked

- Voice transcription (add-on); photo processing (link only).
- 4-day / PO tracking and PO metrics. Parked, but keep received/pushed/closed timestamps.
- Accepting offers, purchase orders, payments, delivery commitments.
- ERP integration; writing to NJT's source sheets.
- Unofficial WhatsApp automation; reading WhatsApp groups.
- Dashboards or UI beyond the sheet.

## 19. Open questions

All in `docs/questions.md`, with the default the code uses meanwhile. Add new ones as you find them. Never resolve them by guessing.
