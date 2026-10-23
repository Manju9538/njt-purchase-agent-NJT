# Status — NJT Purchase Agent

Keep this to about one screen. Update it at each milestone end and before ending a substantial session. Link to evidence rather than copying it here.

**As of:** 23 Oct 2026 · **Base:** last commit 6f907c2; everything since is uncommitted · **Phase:** A (core pipeline) done: A5 (16 Oct), A3 (16 Oct), A4 (15 Oct). C2's live reads done (17 Oct). Gold set labelled by Claude (17 Oct), for Vishal's review. B1–B4 done on a local fake Infobip (18 Oct, DEC-039); lot fixes (DEC-045) and more autonomy (DEC-046) 19 Oct. Next: the dev eval once Vishal has reviewed the gold labels; Phase II when NJT's Infobip access arrives. See Open items. The 13 Oct pricing update (DEC-033) still waits for Vishal's review (⏸).

## Before the pilot (23 Oct)

The full checklist, with what each item involves and why, is in `docs/OVERVIEW.md` §4. In short:

| # | Must be done | Who | Stands |
|---|---|---|---|
| 1 | Infobip webhooks for the purchase number only, plus the echo test (a buyer's app reply must pause the agent; its format is undocumented) | Vishal, Claude, NJT's phone holder | Access arrived 23 Oct. Read-only check: number connected, quality high, limit 100K. Config set; fake mode can no longer reach the real account. Next: look at existing subscriptions and the number's inbound setting, then a tunnel test or wait for the server |
| 2 | Server and HTTPS subdomain (DEC-040) | NJT, Vishal, Claude | Proposed |
| 3 | NJT's cash rule: × 1.09 against the GST-inclusive target (DEC-054) | Claude | Done 23 Oct (`pipeline_version` 0.13.0) |
| 4 | NJT's own output sheet (`real_data_sheet_id`); live records can't go to the test sheet | NJT, Vishal | Not started |
| 5 | 3–5 pilot traders in the Traders tab; opt-in (S8, S13) | NJT | Open |
| 6 | Buyer roles (N5): drafts, Needs Reply, Escalations | NJT | Not blocking (Vishal, 23 Oct): NJT's own matter |
| 7 | Reply wording (`reply_templates.md`), and the facts LLM replies may state (S14) | Vishal | Done 23 Oct (DEC-056); S14 answered: no review before the pilot |
| 8 | UAT set agreed, and a dry run on real traffic with sending off (C3) | Vishal, NJT, Claude | Not started |
| 9 | Housekeeping and commit before deploying | Vishal | Nothing committed since 6f907c2 |
| 10 | `live_sending` on | Vishal | Last |

Recommended: holdout v2 (Vishal labels 300; about $1.50 to score), the 5,000-message run (about $20), and re-reading the 5 lot files (about $0.65). Off until their inputs arrive: pushes (S7), buyer alerts, automatic counters (`rules_confirmed`, N9, P34), file links (S9), and the lot quotation file (DEC-055, parked by Vishal 23 Oct; three questions before building, in OVERVIEW §5).

## Progress

- **Eval set, round 2** (20 Oct; Vishal agreed 19 Oct to all three layers, and to Claude reading the 300 dev messages):
  - Holdout: `gold/holdout/` (150 messages from the 17 new exports, at most 20 per chat; 38 text offers, 37 specs-only, 30 captions, 25 follow-ups, 20 other), for Vishal or Alakh to label in `labelling.xlsx`. Claude never opens it. Packed with the guide and steps in `gold/holdout_pack.zip` (gitignored, 20 Oct).
  - Dev: `gold/` (the first 60) plus `gold/dev/` (300 from all 23 chats, at most 30 per chat, none from the holdout or the first 60): all 300 labelled by Claude (255 items, 20 Oct), for Vishal's spot-check.
  - Labels gained `ask_1` / `ask_2` (what the message asks NJT; exported as `asks`); the sampler gained `--split`, `--exclude`, `--max-per-chat`. GOLD_SET_GUIDE updated.
  - Unlabelled run at scale: stopped at about 500 messages ($1.4, nothing kept) on Vishal's word, 20 Oct; off until the LLM config is settled.
  - Model and effort comparison on the dev set (Vishal, 20 Oct): Sol low/medium/high and Luna medium/high/xhigh, output cap 4,000, $5.80 in all. Results in `docs/reports/eval_model_comparison.md`. `eval/run_eval.py` gained `--model`, `--effort`, `--workers` and asks scoring; `llm.prices` is now per model (a call is costed at its own model's prices). Sol low kept (DEC-050).
  - Extraction round 3 (20 Oct; DEC-051 Agreed; prompt `extract_v6`, `document_v4`, `pipeline_version` 0.10.0): every remaining difference traced to a cause, then fixed in labels (Claude's, by the guide), the prompt, the price reader, text cleanup and the template's no-RAM, no-HDD and two-drive rows. Dev eval, Sol low (`docs/reports/eval_dev_sol_low_v6.md`, $1.23): price and quantity exact 100%, offer detection 100% / 98%, items 99% / 97%, intent 95%, asks 99%, outcomes 99%, every field 99-100% except model (90%); escalations 20%. Questions P31-P35 added (P32, P33 answered from the template).
  - Round 4 (21 Oct; Vishal's go on all four groups; prompt `extract_v7`, `document_v5`, `pipeline_version` 0.11.0): labels fixed by the guide, model keys ignore a part number (B2B matcher too), general prompt rules for the patterns the model missed. Dev eval, Sol low (`docs/reports/eval_dev_sol_low_v7.md`, $1.23): price, quantity and outcomes exact 100%; offer detection 100% / 99%; items 100% / 99%; intent 98%; asks 97%; every field 99-100%; escalations 19% (Ask NJT: newer CPUs, P34). 29 differences left, for Vishal's rulings. Checked: 214 tests pass; simulator loops B2, B3, B4, asks pass.
  - Round 5 (22 Oct; Vishal agreed to Claude's label calls; prompt `extract_v8`): dev eval (`docs/reports/eval_dev_sol_low_v8.md`, $1.24): price, quantity, items found, asks and outcomes 100%; offer precision 99%; intent 98%; every field 100% except device type (99%). 10 differences left, all one-off model misses (a caption naming NJT, "with laptop box", other-vs-question on three requests, a parts remark, an instruction read as a pickup ask): tuning stops here; the holdout gives the honest number. 214 tests pass.
  - **Holdout scored once** (22 Oct, Vishal's go; `docs/reports/eval_holdout.md`, $0.61; Vishal's 150 labels, prompt `extract_v8`): coverage 100%; price and quantity exact 100%; fields on matched items 97-100%; outcomes 98%; offer detection 93% / 98%; item recall 62% / precision 98%; intent 85%; asks 97%; escalations 28%. 58 of the 77 missed items are in two long messages whose answer was cut off at the 4,000-token output cap (recorded and escalated, not lost); without them item recall is 87% and offer recall 95%. Weak spots: long multi-item messages (the cap) and offers split across messages (details answers read as chat). Per-message differences for Vishal in `data/out/eval_holdout_differences.csv`.
  - Round 6 (22-23 Oct, Vishal's go; prompt `extract_v9`, output cap 16,000, DEC-052). The first dev run was invalid: the OpenAI account ran out of credits and 94 calls were refused. Re-run on 23 Oct (`docs/reports/eval_dev_sol_low_v9.md`, 329 messages with the 29 split-offer additions, $1.33): items found 100% (272/272), precision 98%; price, quantity and config fields 99-100%; intent 98%; asks 99%; outcomes 100%; split-offer follow-ups 17/17. 26 differences in 14 messages. 6 messages carry over from v8. 4 are new non-offers read as follow-ups: one in the first 300, and three remarks on a distributor's price.
  - Long messages read in parts (23 Oct, DEC-053, `pipeline_version` 0.12.0): above 50 lines naming a processor, in equal parts, each seeing the whole message. Only one distinct list outside the holdouts is that long (91 processor lines). It now reads as 95 items in two parts, where one call broke the cap. 214 tests pass.
  - Holdout v2 drawn for Vishal to label (23 Oct, Vishal's go; `gold/holdout_v2/`, pack `gold/holdout_v2_pack.zip`). It has 300 trader messages from all 20 chats, none from holdout v1, dev or the first 60, at most 20 per chat and 10 per sender (92 senders). The sampler gained `--max-per-sender` (5 couldn't fill 300), `--long-lists` (20 places for 15+-line lists, Proposed beside DEC-035's quotas: a random draw held 1), and a skip for word-for-word reposts of labelled messages (8+ words). It also prints the spread. Claude never opens the folder. Scored once when the labels are in.
  - Cash rule (23 Oct, Vishal's go; DEC-054, NJT's answer): the cash target is the GST-inclusive quote ÷ 1.09 (`pricing.cash_gst_factor`), not ÷ 1.18. Cash and "+ GST" prices therefore count at × 1.09 against the quote, and "incl GST" prices as quoted, as NJT compares. Cash targets, counters and the walk-away rise about 8.3%. `pipeline_version` 0.13.0; `test_pricing.py` adds NJT's "15K cash" example for each set of terms; 217 tests pass. The dev eval can't show the effect: none of its matched items reaches a price comparison (they are incomplete, Ask NJT or not in demand).
  - Replies rewritten (23 Oct, Vishal's go; DEC-056, `pipeline_version` 0.14.0): English, or Hinglish when the trader writes it; quoting the trader's message instead of naming one item; short wording in NJT's buyers' style; holding replies for offers, photos and lists that go to a person, replies after an acceptance or a decline, "how many pcs?" before a counter, and worded questions for an MRP, hidden digits and two drives. Hinglish commitment phrases and Hindi number words blocked; prompt `reply_v2`. 225 tests pass (`test_guardrails.py`: every fixed reply passes the guardrails in both languages; Hinglish counters, commitments and number words). The simulator's five loops pass on the fake (offers, questions, lists, pushes, alerts), $0.18.
  - **Holdout v2 scored once** (23 Oct, Vishal's 300 labels, 544 items; prompt `extract_v9`, cap 16,000, `pipeline_version` 0.14.0; `docs/reports/eval_holdout_v2.md`, $1.76): coverage 100%; offer recall 99% / precision 97%; item recall 99% / precision 99%; price exact 100%; quantity 99%; fields 99-100% except model 92% and GPU 88%; intent 89%; asks 98%; outcomes 99%; escalations 22%. The 20 long lists lost no item. GPU: 53 of 58 differences are spacing or case only (the scorer). Model: all 38 in 4 long lists, for Vishal to check. Follow-ups completing an offer: 15 of 32 (dev 17/17), the main reading weakness. Escalations: 109 of 121 are Ask NJT (Acer, Asus and other unpriced brands 38, Apple-silicon Macs 27, configs without a row 45).
  - LLM spend to date: $21.60 (7-23 Oct, from the usage log at config prices; the OpenAI bill is exact). `uv run python -m purchase_agent.core.llm` prints it by day, model and prompt version.
- **WhatsApp alerts for NJT's buyers** (19 Oct; DEC-049): `njt/alerts.py`, run by the jobs. A digest at most every 30 minutes when something new needs a person (escalations, Needs Reply questions, drafts to approve or send, new Winning offers), each named once; a 09:00 summary of the day before; quiet 21:00-08:00; counts and the sheet link only; templates §5-6. Off (`alerts.enabled: false`) until the templates are approved and recipients set. The purchase number can't message itself (Meta error 131021): a second number on the Infobip account can send to it (alerts in the Business app), or the purchase number to buyers' own WhatsApp. 200 tests pass (alert recipients, quiet hours). `uv run python -m purchase_agent.simulate --alerts`: PASS on the fake.
- **New NJT data, 19 Oct** (Vishal: 18 zips in `data/raw/`): 17 WhatsApp exports with their media, extracted into `data/raw/chats_media/` (gitignored), plus a copy of NJT's lot-quotation skill identical to `data/raw/reference/`. All 17 chats are new (no overlap with the 6 in `data/raw/whatsapp/`) and parse with 0 unparsed lines; every attachment they name is in the export. They hold 89 documents (57 PDFs, mostly 1-2 pages; 31 Excel; 1 CSV): 86 within the list reader's limits, 3 too long. `docs/reports/profile.md` regenerated over all 23 chats (99,791 messages, 25% attachments; about 26% of non-staff messages look like offers). Three big groups (hundreds of senders) were exported without media.
  - 10 of the documents (5 PDFs, 5 sheets, across 7 chats) through the list reader ($2.30, 28 calls): the 5 PDFs are paperwork, not stock lists (a ledger statement, invoices, a tax invoice with e-way bill, a tax registration, a purchase order for accessories), each recognised and sent to Escalations as `pdf_no_items`; one sheet is spare-parts records (no items, rightly). The 4 stock sheets: 858 rows read of 866, fields traced back to their rows except 4 storage cells.
  - Fixed from them: maker names as asset lists write them ("Dell Inc.", "Hewlett-Packard") are now the brand (229 rows of one list went to Ask NJT), and "1024 GB" is 1 TB (43 rows). Still Ask NJT, rightly: other brands (P10), a bare "Pentium" (P16), 160 GB HDDs, i9 10th gen. One list of old Pentium machines prices them under ₹3,000: `price_out_of_range` (P30).
  - Then (Vishal, 19 Oct): the two senders were NJT staff ("New Jaisa", the purchase account, and Arun), now in `senders.njt_senders`; profile regenerated. Paperwork isn't escalated (DEC-048, prompt `document_v3`): a file with no offers that is an invoice, e-way bill, ledger, certificate or PO goes to the Offers Log as `not_an_offer`. 189 tests pass. The B4 simulator scenario wasn't re-run (no PDF tests for now).
- **Desktops on** (19 Oct; DEC-047, D3 answered by Vishal): `demand.desktops_enabled: true`. Desktop offers are matched to To Purchase's desktop rows, priced on the template's desktop tables (Grade A and As Is), asked for what they lack (working, graphics card…; never screen or touch) and countered like laptops; pushes include desktop requirements, marked "desktop". A written form factor (SFF, Tiny, Micro, Tower…) now states desktop in both prompts (`extract_v5`, `document_v2`); a model name alone doesn't. D9 answered (Vishal): the type of desktop isn't priced, matched or asked for now. 188 tests pass.
- **More autonomy, aiming at 80% agent / 20% human** (19 Oct; DEC-046 Agreed, gate values Proposed):
  - Prompt `extract_v5`: the LLM also says what a message asks NJT (requirements, quantity, our price, a better price, payment/pickup/PO, photos/inspection, other) and sums it up in English.
  - `njt/conversation.py` answers after the quiet window: the requirement list; "please share your best price" after our counter ("thoda badhao"), once per counter; the counter for "your price?". Payment, pickup, PO, photos and inspection get a holding reply (once a day per chat) and a row in the new **Needs Reply** tab. Other plain questions get an LLM-drafted reply (prompt `reply_v1`, a short list of facts) that a buyer approves; code blocks any digit, banned phrase or long text.
  - Counters go on their own when every gate in `autonomy.auto_counter` holds (high-confidence reading, nothing assumed, at most 1.30x target, ₹3 lakh, counters 1-2, the trader ticked `auto_counter`, pricing rules confirmed); otherwise approval, with the reasons in Pending Replies. None go on their own until `pricing.rules_confirmed` is true. An **Autonomy** tab shows the last 7 days' split.
  - Reviewed against the instruction (2 must-fix, 6 should-fix), then fixed: a question counted as answered before its reply went (now only once sent; anything cancelled, expired or blocked goes to Needs Reply); the counter gates now let through only agreed or demand-only flags, so anything new stops a counter, check lots themselves and apply even if counters are set to auto; a takeover cancels every unsent message and questions asked during one go to Needs Reply; LLM replies also block number words and promise-like words; several questions per message; the list isn't resent within a day; the split shows today and 7 days and no longer counts holding replies as the agent's.
  - Checked 19 Oct (uncommitted): 188 tests pass (`test_guardrails.py`: every counter gate, LLM-written replies; `test_coverage.py`: no question goes silent). `uv run python -m purchase_agent.simulate --asks` with the test sheet: a clean counter went on its own; "thoda badhao" → best-price request; a payment question → holding reply and Needs Reply; a second one → no second hold; a plain question → an LLM draft for approval; "koi requirement?" → the list; no question left open. The B2, B3 and B4 loops still pass. pipeline_version 0.9.0.
- **B4: stock lists** (18 Oct; DEC-043 Proposed; built on the fake, reviewed against the spec):
  - A PDF or spreadsheet a trader sends is stored on receipt (B1), then read: `core/documents.py` cuts it into parts (PDF: 2 pages per call, as a file input with page images; Excel/CSV: 50 rows per call as text, sheet row numbers kept; old .xls sent as a file), and prompt `document_v1` reads each part with the caption and chat context (`njt/extract.py`). Every row becomes an item with its page or row, priced and routed like a text item; the file gets its own record (`document_read`, Offers Log; `document_lot_price` in Escalations when one price covers the whole list). The caption is read on its own too (an offer in it kept, flagged `caption_with_list`). No items → `pdf_no_items` / `spreadsheet_no_items`; over `documents.max_pages` (20) or `max_rows` (1000) → `document_too_large`; damaged or password-protected → `document_unreadable`; a part whose reading fails → its own needs_human record, the other parts' items stand; nothing read → one record for a buyer. All of these go to Escalations. A list whose download failed is read when a later run fetches it. Lists next to exported chats are read only with `pipeline --read-files` (NJT files to OpenAI).
  - `documents.xlsx_enabled` on (C1 found lots arriving as Excel lists). List items never get a counter and never take a later answer or revision, so they can't lose their lot status (DEC-026); questions about them are only ever suggestions for a buyer, after the chat's other offers' questions, naming "the items in your list" when more than 3. Offers Log `source` pdf / spreadsheet; `message_ref` adds the page and row. pipeline_version 0.8.0.
  - Reviewed (3 must-fix, 6 should-fix), then fixed: a text revision could link to a list item and drop its lot status (a price could then go out on approval); an offer in a list's caption was dropped; a price for the whole list never reached a tab buyers read; plus unambiguous page numbers, Excel files saved under another extension, late downloads, list questions holding up text offers' automatic ones, export files gated, .xls rows. NJT question N7 (where Arun wants list rows).
  - Checked 18 Oct (uncommitted): 164 tests pass (`test_coverage.py` adds lists read, a failed part, nothing read, no items, too long, unreadable, a whole-list price, a caption offer, Excel rows, an export's list unread; `test_guardrails.py` adds: a list item never takes a revision). `uv run python -m purchase_agent.simulate --documents` with the test sheet, on invented files (`eval/synthetic/lots/`): a 2-page PDF → 18 rows from both pages, all 18 priced (17 above band, 1 not in demand); a company-profile PDF → `pdf_no_items` in Escalations; an Excel list → 6 rows with their sheet rows; no counter, nothing sent, suggestions only. B4's done-when, on the fake. Real lot files not tried yet (see Open items).
  - Also fixed: question labels showed "ryzen_5" (now "Ryzen 5").
  - Real lot files (19 Oct, Vishal's OK; 5 files in `data/raw/lots/`), after DEC-045's fixes (SRC sheet only; repeated rows merged; brand from the model family; both grade targets on list rows): 4,200+ sheet rows became 301 items standing for 5,531 laptops (an SRC sheet of 1,591 rows: 77 lines, 2 calls). 9 calls, $0.63, ~2 min each. Every model, processor, generation, RAM and storage traced back to its own row except 2 RAM cells written as two sticks (added up); unread rows were titles, totals, rate adjustments and notes. Brand from the model: 67 rows. Still almost no targets: 1 row got both grade targets, because the lists rarely state graphics, touch, working or screen (some not RAM or storage either) and DEC-032 asks rather than assumes; 49 rows lack only those besides price, grade and GST. One single-sheet file is NJT's own quotation snapshot (its title says so), not a trader's list: its prices were read as the trader's. Its notes say NJT assumed "working" when the vendor gave no status (question N8). Then (Vishal, 19 Oct) list rows assume what they leave out (graphics, touch, working, screen; flagged, reference targets only, never asked): 50 of 301 rows now show both grade targets. The rest lack more: one file never says laptop (114 rows: device type is asked), others lack RAM or storage.
- **B3: requirement pushes** (18 Oct; DEC-042 Agreed by Vishal, 18 Oct; built on the fake, reviewed against the spec):
  - `njt/pushes.py` (`uv run python -m purchase_agent.njt.pushes --dry-run | --send`): NJT's open requirements as one-line summaries (never a price; "+N more, reply LIST"), as a template to traders with opted_in and agent_enabled ticked (pilot, allowlist while live sending is off; never staff or anyone who sent STOP), through the guardrails (kill switch, opt-in), under its own id, within `pushes.daily_cap` templates in any 24 h. Sending needs `pushes.enabled` and a person running it; on the fake, invented requirements only.
  - In the jobs: one follow-up `follow_up_after_hours` later if the trader hasn't written; a reply within the window links its offers to the push (push_id, pushed requirements first, matched by the line sent); the full list once when the push left some out, or on "LIST"; STOP opts out (Traders tab unticked, a row added if missing, one confirmation). Delivery reports set each push's delivery. Pushes tab in the sheet; each send's category and cost (once `pushes.rates_inr` is set).
  - Reviewed (4 must-fix, 12 should-fix), then fixed: "LIST" as the first reply sent the list twice; model cells with line breaks could break Meta's one-line rule; a long first line could empty the summary; STOP overwrote the buyer's note; plus the quiet window for free text, one confirmation per STOP, the rolling 24-hour cap with follow-ups, delivery reports, matching by line, re-opt-in, Hard rule 5 on the fake.
  - Checked 18 Oct (uncommitted): 157 tests pass (39 guardrail cases, opt-in for templates among them). `uv run python -m purchase_agent.simulate --pushes` with the test sheet: dry run (one trader, nothing stored) → push → follow-up 25 h later → "LIST" (list once) → an offer linked to the push and matched to the pushed requirement → STOP twice (opted out, one confirmation) → no further push. B3's done-when, on the fake (DEC-039).
- **B2: conversation layer** (18 Oct; DEC-041 Proposed; built on the fake, reviewed against the spec):
  - `njt/conversation.py`: offers form threads (an answer or revision is the item's new version, linked by reply context, the one open offer, or the model it names; else it escalates). After the quiet window (DEC-018), one message per chat at a time: a missing detail (DEC-034 order, one question covering every offer lacking it, each asked once), then a counter at target (never above the walk-away, at most 5, never for a lot: DEC-025, DEC-026), then DEC-027's Grade A checks. A reply that doesn't answer an ask, or none in 24 h → unclear_after_ask. After a counter: acceptance → Winning at our counter; revision → its own outcome (counter again, or Lost when counters run out); decline or 48 h silence → Lost. An echo hands the chat to the buyer for 12 h (drafts cancelled, offers human_handling).
  - `njt/replies.py`: fixed wording (`docs/reply_templates.md`, for Vishal's review before live sending). `njt/guardrails.py`: every send passes the kill switch (`.env` and the Control tab), the allowlist or Traders tab, staff numbers, takeover, the 24-hour window, banned phrases, and the price checks (a price template only, with "subject to confirmation", never above the walk-away of the item on its line, never for a lot).
  - Autonomy per action: asks and checks auto, counters approve (Pending Replies tab: a buyer ticks approve, may edit; edits pass the same checks), document items suggest. The outbox is written before every send; blocked or failed sends retry each run; a draft not sent within 24 h expires and escalates. The Control tab carries the kill switch and DEC-038's warning about refused NJT files; the Traders tab (people keep it) holds agent_enabled, pilot and lot_seller.
  - Reviewed against the spec and the decisions (6 must-fix, 17 should-fix), then fixed: a Winning offer stays Winning (a check answer used to reprice it); one sheet row per offer, updated in place; items of one message never link to each other; acceptances and declines are tied to their counter or escalate; the price reader now sees 17500/-, 17500/pc, 17.5 and 17, and a line naming two items gets the lower walk-away; sends are claimed under our own message id, a timeout is left unconfirmed rather than resent, refusals retry up to `send_retries`; DEC-038's warning stays on the Control tab until fixed; counters don't hold new offers back; nothing is drafted for a recipient the guardrails never allow; drafts expire when the window closes; undelivered messages escalate; the cap escalates (DEC-025); agent_enabled always required (spec §10); banned phrases any case, plus delivery words (Proposed); the Traders tab gets missing columns (lot_seller). All in DEC-041 (Proposed).
  - Checked 18 Oct (uncommitted): 155 tests pass (`test_guardrails.py`: 37 cases, and counters never above the walk-away). `uv run python -m purchase_agent.simulate` with the test sheet: offer → automatic ask → answer → counter drafted, ticked in Pending Replies, sent → revision at the counter → Winning → Grade A check → the trader's answer keeps it Winning → next check. B2's done-when, on the fake (DEC-039). Printed prices are masked (Hard rule 5).
  - Sheets' read quota (60 a minute) shaped the sheet side: only tabs with rows are written; a sheet that can't be read sends nothing that run; one that can't be written is retried next run.
- **B1: live inbound path on Infobip, against a local fake** (18 Oct; DEC-039; Phase I step 1, with steps 2–3 begun):
  - Infobip chosen: NJT already uses it, and the purchase number is a new one already on the WhatsApp Business app, so coexistence works (Vishal, 18 Oct). Hosting proposed: Lightsail in NJT's AWS, Mumbai (DEC-040, Proposed).
  - `core/channel/infobip.py` follows Infobip's OpenAPI spec (WhatsApp, v3.250.0): inbound, delivery and seen bodies, send text and template, media download (the API key goes to Infobip's host only). The Business-app echo is listed by Infobip but undocumented: read leniently, finished from real payloads in Phase II.
  - `webhook/app.py` keeps every body as received (`/webhooks/infobip/<kind>`, one URL per kind) and answers at once. It authenticates with HTTP Basic (user "infobip", password `WEBHOOK_SECRET`), one of the three methods Infobip's subscriptions offer, so the secret stays out of URLs and logs.
  - `jobs.py --once` parses item by item, saves each event's records before marking it done, gives a record to any inbound message still without one, retries failed downloads, and writes every record not yet in the sheet (a failed write is retried next run). A message from our own number is an echo whichever URL it comes to; a message to another number on the account is skipped (S12). Files are typed by what was downloaded; a file that can't be fetched is flagged `media_download_failed`, never linked at Infobip. Staff numbers are tagged `forwarded_by` (spec §11). Without an OpenAI key the events stay pending. Live data goes only to NJT's own sheet; in fake mode the test sheet takes only the fake's message ids (Hard rule 5).
  - `core/channel/fake_infobip.py`: a local Infobip that records sends (nothing leaves the machine) and serves invented media, plus a command posting invented inbound, echo and delivery events.
  - Checked 18 Oct (uncommitted): 118 tests pass (`test_coverage.py` adds the live path: text, photo, a PDF whose download fails, a redelivery, a good item beside an unreadable one, a non-JSON body, a message left without records, echoes on either URL, another number, a delivery report). End to end on the fake: invented offers, a photo, a PDF and an echo → Offers Log and Escalations rows in the test sheet; files stored under `data/media/` and linked, the PDF typed `pdf`; a wrong or missing password gets 401.
  - Reviewed against the spec and the plan: fixed two ways records could go missing (a run dying mid-batch; a failed sheet write) and the points above. FastAPI, uvicorn and httpx added (all in the Stack). `channel.provider: fake` until Phase II.
  - Differs from the plan and spec: the outbox, stateful offers (§6.4) and takeover were B2's, and are built. An unreadable echo gets an Escalations record (spec §9 says echoes make none) while the echo's format is unknown. The adapter's send methods have no checks of their own: B2's guardrails will be their only caller, and will hold the allowlist, `live_sending` and kill-switch checks. `/health` is extra, for the server's monitoring.

- **17 Oct: labelling workbook and NJT's source files.**
  - `eval/label_workbook.py`: `make` turns `gold/to_label.csv` into `gold/labelling.xlsx` (drop-downs from the extraction schema, a rule on each header); `export` checks the labels and writes the two CSVs the eval reads, and merges two people's copies. `gold/labelling.xlsx` is ready (60 messages). Checked on the invented set: the round trip gives the same 33 + 30 label rows; 13 kinds of planted mistakes (among them cells Excel converted, a duplicate #, and two copies that disagree) are caught with nothing written; copies differing only in labeller or notes merge. `GOLD_SET_GUIDE.md` updated to match, after a review against it (intents added to its examples, rupees in full, don't sort Items).
  - Labelling rules agreed (DEC-035: quotas, price as written, rule 9 with D2). "Import" dropped as a condition value in extraction and labels (DEC-036): prompt `extract_v4`, `pipeline_version` 0.6.2. Invented-set eval unchanged: item recall 30/30, price exact 30/30, outcome agreement 30/30, intent 29/31; 117 tests pass.
- **C2: NJT's live sources** (17 Oct; DEC-037; `pipeline_version` 0.7.0): built. Not yet done: the past-purchase sanity check (P13, no log yet) and clearing `pricing_rules_unconfirmed` (Vishal).
  - P12: NJT's three files are shared read-only with the service account; IDs in config (`pricing.master_sheet_id`, `pricing.template_sheet_id`, `demand.to_purchase_sheet_id`).
  - `njt/sources.py` (`uv run python -m purchase_agent.njt.sources`), over `core/google_files.py` (read-only scopes): master and template are .xlsx files in NJT's Drive, downloaded when their checksum changes; To Purchase is read through the Sheets API. Every version is kept in `data/raw/sources/`. A new pricing version is used only once the engine reproduces the master's buy-price grid, and the check reports how many buy prices and engine inputs moved (counts only); a To Purchase snapshot only once it parses. Otherwise the last good version stays. `pipeline` and `run_eval` check at their start; the live loop's timer will call the same check (every 15 min, `sources.check_every_minutes`). `pricing.source` gave way to `sources.read_from`.
  - Records carry `demand_hash` beside `sheet_hash`, and the matched rows as written (`requirements`, records CSV only), since row numbers shift when NJT edits the tab. `current.json` in `data/raw/sources/` maps every version used to its files. The master-grid check moved from `test_pricing.py` into the engine (`master_grid`), so the test and the check share it; the test runs on the version in use.
  - After a review against the spec and the agreed design: the parts beyond the agreement are DEC-038 (Proposed): the warning is printed until the Control tab exists (B1/B2); a To Purchase snapshot needs its header row and rows (an emptied tab keeps the last list, D8); a master value newly taken from the template refuses the version; refusals are remembered by checksum and pipeline version only when the file is at fault (`--retry`). Also: `current.json` is saved whole and read leniently; one file turned into a Google Sheet no longer stops the other's check; a non-numeric qty no longer drops the whole tab.
  - Checked 17 Oct (uncommitted): NJT's master "v2_1" passes (214 of 214 buy prices reproduced) and **no target moves**: the 214 buy prices and all 212 values the engine reads are the same as the 13 Oct copy; only parts the engine doesn't read changed. Live To Purchase: 7 of 12 rows used (2 B2B), against 9 of 19 in the 8 Oct copy; every processor spelling maps. With a fake Google: a failing master, a master cell newly falling back to the template, a tab without a header and an emptied tab are refused and remembered, and `--retry` re-checks them; a locked file isn't remembered and is tried again; an unreachable Google or a damaged `current.json` leaves the last good versions (or the config's copies, said so) in use; the 15-minute throttle holds. 117 tests pass; the invented chats give the same outcomes as before.
  - Differs from the spec: §7 and §17 C2 say "the master through the Sheets API". The master and template are uploaded .xlsx files, which that API refuses, so they're downloaded through the Drive API into the same engine. Proposed: reword §7.

- **A5: eval harness and gold-set tools** (16 Oct; `pipeline_version` 0.6.1): done. Extraction, cache, cost log and the parser were built earlier.
  - `eval/make_gold_template.py` draws trader messages per kind (`eval.gold_quotas`, Proposed), skipping `senders.set_aside_chats`, and splits each kind between dev and holdout. It never overwrites labels. `gold/to_label.csv` is ready: 60 messages (29 dev, 31 holdout) from the 3 trader chats.
  - The 3 trader chats hold few text offers: all 9 offer-like texts and all 16 specs-only messages are in, and captioned photos fill the shortfall. Item-level numbers will rest on about 25 messages; more one-to-one trader chats would help.
  - `eval/run_eval.py` scores every §15 metric. It runs gold fields through the same engine for outcome agreement, writes aggregates to `docs/reports/eval_<name>.md` and differences to `data/out/` (gitignored), and records any holdout run (a second needs `--again`).
  - Parser fix: NJT's exports are `chat.txt` inside per-chat folders, so all 6 chats shared one name and chat id. The folder now names the chat, and `test_parser.py` checks it. Invented chats keep their ids.
  - Invented set: a third chat (Verma Laptop Point) with fully stated offers, and labels for all 33 invented trader messages (`eval/synthetic/labels/`).
  - Verified 16 Oct: 117 tests pass. Eval on the invented set: coverage 33/33, item recall 30/30, price exact 30/30, outcome agreement 30/30, intent 29/31 (`docs/reports/eval_synthetic.md`). Pipeline on 3 invented chats: 34/34 covered; Winning 2, above band 2, large lot 3. Test sheet: 11 + 2 + 4 rows added, existing rows updated in place.
  - Guide changes (`GOLD_SET_GUIDE.md`): price as written plus per piece / lot / not stated (proposed 12 Oct); `model_norm` as written; the full CPU list; context = the 8 messages the agent sees. Proposed: rule 9 for offers split across messages.
  - Differs from the spec: the self-made test export never came; NJT's real exports parse with 0 unparsed lines instead. `make_gold_template` takes `--chat`, not CLAUDE.md's `--db` (no store until B1/B2).
  - Found in A4's rules: `large_lot` fires on size (100 units or ₹5 lakh), but N4 / DEC-026 (Agreed 9 Oct) say a lot is a PDF/Excel list or a lot-seller's message, not a size. Not changed: for Vishal.
- **A3: demand matcher** (16 Oct; `pipeline_version` 0.6.0): done.
  - `njt/demand.py` reads To Purchase (DEC-030) from NJT's 8 Oct copy, or invented rows in a CSV with the same columns (`eval/synthetic/to_purchase.csv`). Open Demand isn't read: To Purchase replaced it (D2 superseded).
  - An item fits a row when device, brand and processor fit, plus the model on B2B rows naming models. Rows are alternative pools: every fitting row is recorded in `requirement_ref`, and quantities are never added up. Unstated fields make a match partial (flag `demand_partial`), never a non-match.
  - Rule 6 is on: an item that every row rules out is `not_in_demand` (Offers Log only, no reply, D4). It comes after rules 1–5 and before the asks (rule 7).
  - The mapping table is a parser in `vocabulary.py` (`demand_cpu`, `model_key`): NJT's spellings ("I5 - 8TH", "CORE I5 - 8TH GEN", "AMDRYZEN7-3000SERIES", "AMDRYZEN7PRO") follow one pattern.
  - NJT's copy: 9 of 19 rows are used (8 B2C, 1 B2B). The 9 desktop rows wait on `desktops_enabled` (D3), and 1 monitor row is out of scope. Only "UNKNOWN PROCESSOR" doesn't map. All 8 B2C laptop rows list models, so D7 decides how strict matching is.
  - Verified 16 Oct: 116 tests pass (`test_outcomes.py`: 4 rule-6 cases and 23 matching cases on invented rows; `test_coverage.py` adds "demand matching fails"). Invented chats + invented demand: 18 partial, 3 `not_in_demand`, 1 Asus offer `ask_njt` (rule 4 first); the test sheet updated in place (27 + 3 rows, none added).
  - After the spec review: anything the matcher can't tell never rules an item out. That covers a processor spelling it doesn't know, and a Ryzen Pro offer against a plain Ryzen row. Flags mark what rule 6 sets aside so buyers can find it: `desktop_demand_off` (D3) and `b2b_model_differs` (a B2B row missed only on the model). "Latitude5410" now reads as 5410. `demand.source` and `overlapping_rows` are checked, not ignored.
  - Proposed (my calls): Price Range is kept, not matched (D5); a Ryzen without "Pro" written fits plain Ryzen rows and is partial on Pro rows; a Ryzen "3000 series" is generation 3; series words (EliteBook, ProBook/PB, Latitude, ThinkPad) are ignored when comparing models; `requirement_ref` is "To Purchase row N" text, a link once the live sheet is read (C2 reads it now; the link waits for NJT's own output sheet, since the Vero test sheet takes invented chats only); the matching table sits in `test_outcomes.py` as a second test (rule 6's input), keeping five test files.

- **A4: outcomes, routing and the sheet writer** (14–15 Oct; `pipeline_version` 0.5.0): done.
  - `njt/decide.py`: all of spec §9's order in one place (rules 1–7, 9–12; rule 6 since A3). Rule 8 and Lost wait for B2. No SQLite store until B1/B2 (Vishal, 14 Oct).
  - `core/sinks.py`: CSV and Google Sheets. Rows are keyed by a hidden `offer_id`, so re-runs update in place; buyer columns (Winning status/buyer/notes, Escalations assigned_buyer/resolved) are written once and never overwritten. An offer that moves to another tab keeps its old row, and the run says so (deleting it could lose a buyer's notes; the live flow's tab moves are a B2 question).
  - `pipeline --to-sheet` writes to the Vero test sheet. Real chats are refused unless `google_sheet_id` equals `outputs.real_data_sheet_id` (NJT's sheet, unset) (Hard rule 5). The webhook (B1) needs the same check.
  - Verified 15 Oct: 88 tests pass (`test_outcomes.py` 21 cases, `test_coverage.py` 3 failure modes). The invented chats are in the test sheet: Offers Log 27 rows, Escalations 3; a second run updated all 30 rows and added none.
  - The invented offers predate DEC-032, so 21 of 27 records are incomplete and Winning is empty.
  - Fixed after the spec review: the ratio is compared unrounded (1.0504 is above the band, not near it); row ids use the full message id and the item's position; a photo whose caption holds no offer escalates; `gst_terms_assumed_cash` only when GST isn't asked.
  - Proposed (my calls; the spec is silent): a `missing` column in the Offers Log; the Offers Log `status` is §6.4's lifecycle (new, priced, winning_pending_confirmation, escalated); a deleted message is `not_an_offer`; Grade B is `needs_human` (DEC-023); a PDF or Excel file escalates until B4 reads it; a priced item with nothing to compare escalates.
- **Questions to traders (DEC-034, 14 Oct):** one question per message (screen + touch together), deal-breakers first, one question covering every item that lacks the detail, each asked once, asks outside the 5-message cap. DEC-027's Grade A checks come last.
  - Settings in `decide.ask_*`; outcomes (A4) and the conversation layer (B2) are built to them. BUILD_SPEC §9 rules 7–8 and §10 updated with Vishal's approval.
  - A written "Import" is now asked like an unstated grade, no longer priced as Grade A (DEC-023); BUILD_SPEC §7 and PRICING_NOTES updated. `pipeline_version` 0.4.1.
- **Pricing engine updated to NJT's 13 Oct answers** (`njt/pricing.py`, DEC-033):
  - NJT answered P17 (the quote includes GST), P25 (the master is the main sheet) and most of P19 (Mac, Chromebook, GPU). P20 is fixed in their new master.
  - Numbers come from the master (selling prices, K, C, RAM and storage rates, GST %); the template supplies the formula, the settings, generations and RAM rates by DDR type. The template's 8/256 selling prices disagree with the master's for 31 of 48 laptop processors; the master's are used (P28).
  - New template formula: series, screen, touch and GPU are rupee additions to the CP. C now includes GST and a capex charge.
  - Mac and Chromebook: the factor on the base CP, as NJT's message says (the template puts it on SP: P27). Interim, in `njt/pricing_extras.py`.
  - Touch is a new field: asked when a laptop offer doesn't state it. Extraction prompt `extract_v3` reads it.
  - The 8 Oct master and template are in `data/raw/pricing/roce/archive/`.
  - Tests (`uv run pytest` → 64 passed, 14 Oct, after DEC-034):
    - 36 template rows (NJT's 14 and 22 invented, recalculated by Excel): quotes exact, in-between values within 1e-9
    - the master's own buy prices: 214 of 214 processor and grade cells
    - offer path: 28 of 36 rows priced exactly as the sheet; the 4 Mac/Chromebook rows by the interim rule; 4 refused by agreed rules
    - the rule tables, the cash target, the CP additions and the interim Mac/Chromebook rule
  - The pipeline uses it (`pipeline_version` 0.4.0). Details: `docs/pricing_logic.md`.
- **A2-R pricing engine** (DEC-031), built 11 Oct and superseded in part by DEC-033 on 13 Oct:
  - The old sheet's RAM check is kept.
  - Ask, don't assume (DEC-032): anything the price depends on that the trader didn't write is asked (one question per message since 14 Oct, DEC-034).
    - Only the agreed rules fill gaps (GST, RAM type, storage type); series stays unadjusted and flagged.
    - Extraction prompt `extract_v2` reads Grade B (escalated, never priced) and dead units.
    - On an invented typical offer, the agent now asks for 6 details: laptop/desktop, screen, touch (13 Oct), working, graphics, per piece or lot. Real chats (C1) will show how often.
- **C1 first pass on real chats** (12 Oct): 6 exports from Arun's WhatsApp (made by Alakh), in `data/raw/whatsapp/`, are parsed.
  - The parser now reads this export style (month-first dates, `<… omitted>` placeholders with captions, `[Forwarded]`): 0 unparsed lines in 6,607 messages.
  - `docs/reports/profile.md` holds the aggregates. 5 of 6 chats are groups; 17% of messages are attachments (890 photos, 210 documents); about 4% of non-staff messages look like a text offer (rough pattern, not extraction).
  - Every sender in the in-scope chats has a role (X1 answered, 14 Oct): 5 NJT names, including "You" (Arun). Purchase NJ Group, B2B Sales & Purchases and B2B Support aren't trader chats: set aside (Vishal, 14 Oct). That leaves the two trader groups and the one-to-one chat.
  - `purchase_agent.profile` reads exports directly until the store exists; the CLAUDE.md command shows `--db`.
- **A2 legacy engine** (old vendor Proposal Form): moved to `njt/pricing_legacy.py` (DEC-019) and no longer used by the pipeline. Its tests still pass.
- **Demo flow** (part of A5): export parser, extraction, normaliser and pipeline. First run on 8 Oct: 22 calls, about $0.06, coverage 25/25. Split offers create fragments; continuation linking is proposed and needs the store (A4).
- **NJT meeting, 8 Oct** (`docs/Transcripts/`): NJT now prices with a Target-ROCE model; demand comes from To Purchase; Arun handles lots, which are never quoted back; Grade A offers get three checks; the purchase lead's PO deadlines (5 and 10 days). The files NJT shared are filed under `data/raw/`: `pricing/roce/`, `demand/`, `lots/quotations/`, `reference/` (quotation skill).
- **Investigation, 9 Oct:**
  - The live master's own buy prices follow the template's formula (144/144 cells reproduced).
  - NJT's quotation skill adds 18% GST and uses a two-tier return rate, so it quotes about 18% above the master (questions P17, P18).
  - The template's 8/256 selling prices didn't match the master's (P25, answered 13 Oct: the master).
  - In the master's 16/512 selling-price columns, 7 processors showed `#REF!` (P20, fixed 13 Oct).
- **Records:** decisions DEC-019 to DEC-034 added (DEC-004, 008, 009 superseded; DEC-019, DEC-025, DEC-031 and DEC-032 in part). `questions.md`: P17, P25 answered, P18 answered by implication (confirmed by Vishal, 14 Oct), P19 partly, P20 resolved (13 Oct); new P27, P28.
- **Test rows** (`data/raw/pricing/roce/oracles/template_test_rows.xlsx`, rebuilt 13 Oct):
  - The downloaded 13 Oct template holds formulas but no computed values, so its 14 rows can't be checked against Google's results.
  - The copy holds NJT's 14 rows plus 22 invented rows, with the template's own formulas, recalculated by Excel: 468 of 468 computed cells are numbers.
  - Not testable against a sheet: Mac and Chromebook on CP (NJT's sheet has no such formula, P27).

## Proposed spec changes (BUILD_SPEC untouched; Vishal to accept or reject)

- §3 and §18: lots in scope, with no price ever sent (DEC-026); PO deadline tracking no longer parked (DEC-028); Grade A checks (DEC-027).
- §4 and §7: pricing = Target-ROCE with the master's numbers and the template's formula (DEC-019, DEC-031, DEC-033), with the GST (DEC-020), RAM (DEC-021), storage (DEC-022) and grade (DEC-023) rules, the old sheet's RAM check, and NJT's interim Mac/Chromebook rule behind switches. Tolerance 5% (DEC-024).
- §8 and §17 A3: demand from To Purchase, read from NJT's copy now (DEC-030, Proposed), instead of Open Demand plus synthetic To Purchase rows.
- §11 and §17 B1/C3: B1 builds the Infobip adapter (`core/channel/infobip.py`, not C3's `bsp.py`) with a local fake instead of Meta's test number; `meta_cloud.py` isn't needed (DEC-039).
- §7 and §17 C2: the master and template are downloaded through the Drive API (they're .xlsx files the Sheets API refuses), vetted, and versioned; To Purchase through the Sheets API (DEC-037).
- §13 and §17 B4: Excel lists read too (`xlsx_enabled` on: C1 found them), CSV as well, old .xls through OpenAI's file input; a `max_rows` limit beside `max_pages`. OpenAI's file-input guide (18 Oct) gives no page limit, only 50 MB per file and 50 MB per request in all, so the "100 pages" note can go.
- §10 and §14 (DEC-046): applied 19 Oct at Vishal's request to CLAUDE.md and BUILD_SPEC §3 and §10 (counters on their own past every gate, never a commitment; LLM-drafted replies to plain questions; the holding and best-price replies). Still to add to §14: the Needs Reply and Autonomy tabs, the Traders tab's `auto_counter` and the Offers Log's `our_counter`.
- §13 (DEC-048): a document with no items that is paperwork goes to the Offers Log as `not_an_offer`; only an unreadable list or an unplaceable file gets `pdf_no_items` in Escalations. B4's done-when ("a 0-item PDF escalates") holds for those.
- §9: Grade B → Escalations; lots → never a price reply; at most 5 agent messages per offer (DEC-025) instead of `max_rounds`; asks don't count (DEC-034).
- Still open from 8 Oct:
  - sender_role `staff`
  - the LLM returns `price_text`
  - `model_norm` not extracted yet (now also needed for series and generation-from-model, P22)
  - `core/message.py`
  - 8 context messages
  - explicit cache breakpoint
  - pipeline CLI `--chat/--staff`
  - `price_kind_assumed_unit`
  - revisions as new rows
  - the gold-guide conflict on revisions (Example D2)

## Open items (18 Oct)

**Now:** Phase I on Infobip (DEC-039): B1–B4 done on the fake, with DEC-045 and DEC-046. Overview for NJT: `docs/OVERVIEW.md`. The items below wait until we come back to them.

**Alerts (DEC-049)**

| Owner | Item |
|---|---|
| Vishal, NJT | Where alerts land: a second WhatsApp number on NJT's Infobip account sending to the purchase number (they show in the Business app; NJT adds the number), or the purchase number sending to each buyer's own WhatsApp. Then `alerts.sender`, `alerts.recipients` (N5: which buyers), `alerts.enabled` |
| NJT | Approve templates `njt_buyer_alert` and `njt_daily_summary` (WHATSAPP_TEMPLATES.md §5-6) with S7; their category and rate for `pushes.categories` / `rates_inr` |

**New data (19 Oct)**

| Owner | Item |
|---|---|
| Vishal | Later (not now, Vishal 19 Oct): read all 86 documents as the start of C1's PDF/Excel test set; draw more gold-set messages from the new one-to-one chats once the current 60 are reviewed |

**Autonomy (DEC-046)**

| Owner | Item |
|---|---|
| Vishal | `pricing.rules_confirmed`: no counter goes on its own until it is true |
| Vishal, NJT | N9: the gate values (1.30x target, ₹3 lakh, counters 1-2); NJT ticks `auto_counter` in the Traders tab for trusted traders |
| Vishal | `series_not_stated` is on every offer (the series isn't read yet, P22) and is allowed through the counter gates; take it out of `autonomy.auto_counter.allowed_flags` if the series should stop automatic counters (then none go until it's read) |
| — | S14 answered (Vishal, 23 Oct): facts as drafted, replies as rewritten (DEC-056); reviewed in the pilot |
| Vishal | After pilot week 1: widen the gates where buyers approved counters unchanged (Autonomy tab); `llm_reply` to auto once drafts go unchanged |

**Infobip and hosting**

| Owner | Item |
|---|---|
| Vishal | Hosting (DEC-040, tentative): discuss with NJT; Caddy for HTTPS needs your OK (a server tool, not a Python dependency) |
| Vishal | Review `docs/reply_templates.md` (before live sending), DEC-041 (B2) and DEC-043 (B4) choices (Proposed). DEC-042 (B3) agreed 18 Oct |
| Vishal, NJT | S9 answered (Drive folder, DEC-044; built 19 Oct, checked with a stand-in for Drive only). Waiting: neither NJT nor Vero has a Google Workspace shared drive yet (Vishal, 19 Oct: will come back). Needed: a folder in a shared drive, the service account as Content manager, the buyers as members; then `media.gdrive_folder_id` (and `real_data_folder_id` for NJT's) and `media.store: gdrive`. Until then files stay on the server only (`media.store: local`) and the sheet's links can't be opened by buyers |
| NJT | N8: confirm what list rows may assume (Vishal, 19 Oct: no graphics card, no touch, working, no screen adjustment; built as `documents.list_assumptions`, reference targets only) |
| Vishal | A few lot files exactly as traders send them on WhatsApp: one file in `data/raw/lots/` is NJT's own quotation. (Device type from the model family: declined, Vishal 19 Oct: traders state it, or are asked) |
| NJT | S13: does a trader's first message count as opt-in, or does NJT tick it? Approve the push and follow-up template wording (S7). N7: where Arun wants a stock list's rows |
| Vishal | `WEBHOOK_SECRET` in `.env`: fill it any time before Phase II (a long random string); it becomes Infobip's Basic-auth password |
| Vishal | Optional, early: a free Infobip trial for Vero, to check real send and delivery formats before NJT's account arrives |
| NJT (Vishesh) | S12: other numbers, webhooks or bots on the Infobip account? |
| Phase II | NJT's API key and base URL in `.env`, the sender in config; the server (DEC-040) and a subdomain; Infobip subscriptions (inbound, echo, delivery, seen, template updates) to `/webhooks/infobip/<kind>`, with a Basic authentication setting (user "infobip", password `WEBHOOK_SECRET`); check that each kind really arrives on its own URL; templates submitted (push, follow-up) and their Meta categories and India rates set in `pushes.categories` / `rates_inr`; the echo test (10 app messages → real payloads become fixtures); start from an empty `data/processed/live.db` (it holds the fake's test events); dry run with sending off |

**Gold set.** Claude labelled all 60 messages on 17 Oct at Vishal's request, a one-off exception to Hard rule 5's 10-message limit.

| Owner | Item |
|---|---|
| Vishal | Add `"Read(./gold/holdout/**)"` to `.claude/settings.json`'s deny list (the rest of `gold/` stays readable: Claude labels dev). Label `gold/holdout/labelling.xlsx` (150 messages), then `uv run python -m eval.label_workbook export --dir gold/holdout` |
| Vishal | Review Claude's labels in `gold/labelling.xlsx` (60 messages, 22 items, labeller "claude"), then run `uv run python -m eval.label_workbook export` and tell Claude to run the dev eval. Judgement calls to check: answers our fields can't hold (an SSD brand, "no RAM/SSD", a lot's generations) are not_offer + details_answer with no item; a quantity NJT asked for isn't copied as the trader's; a CPU model number alone leaves tier and generation blank, and "Ryzen 3 Pro" is `ryzen_3`; NEC without "Lenovo" is brand other; device_type is blank for SFF and Tiny; bare file names are attachments typed by their extension; #26 is new_offer; prices are as written (#7); 3 unclear (#4, #39, #46) |
| Claude | The holdout no longer tests the prompt independently: Claude, who tunes it, has read it. Every eval report says so |
| Vishal | The set is thin: 17 of 60 messages are bare file names (Excel lists, invoices), and the dev offers come mostly from one thread (about 12 dev items). More one-to-one trader chats would help most. Proposed: `make_gold_template` treats a file name alone as a bare file, not a caption |

**C2** (built 17 Oct)

| Owner | Item |
|---|---|
| Vishal | Accept or change DEC-038 (Proposed). Above all: the warning about a refused file reaches the sheet only with the Control tab (B1/B2), the one gap against the agreed design |
| Vishal | Mark P12 answered; ask NJT P29 (prices changing mid-negotiation), D8 (an emptied To Purchase) and P13 (a past purchase log, for C2's last step: the pricing sanity check) |
| Vishal | Add `uv run python -m purchase_agent.njt.sources [--retry]` to CLAUDE.md's Commands (your file) |
| Vishal | `pricing.rules_confirmed`, to clear `pricing_rules_unconfirmed` where NJT has answered |
| Claude | `requirement_ref` becomes a link once NJT's own output sheet is set (S10) |

**Earlier**

| Owner | Item |
|---|---|
| Vishal | Review the 13 Oct pricing update (⏸) |
| Vishal | Accept or reject the proposed spec changes (below) |
| Vishal | `large_lot` by size vs DEC-026: drop the size rule? |
| Vishal | Ask NJT P27 (Mac/Chromebook factor on CP or SP), P28 (the template's stale 8/256 prices), the rest of P19 (Apple-silicon and desktop Macs), and D7 (do B2C rows' model lists restrict offers?) with D3 (desktops) and D5 (Price Range) |
| Vishal | Go or no-go on recording the 9 Oct call with Alakh (X1 exports received, S11 groups vs one-to-one) |
| Vishal | Housekeeping, then commit (nothing committed since 6f907c2): delete `eval/synthetic/gold/`; move `docs/Transcripts/` to `data/` or gitignore it (NJT cost figures, staff names); remove the crash logs (`hs_err_pid*.log`, `replay_pid*.log`) |
| NJT (Arun) | The trader contact list, marking which traders are lot sellers |
| NJT | Their number, the partner signup and approved templates, by about 20 Oct (DEC-007) |

## Blockers

- None for C1 sender roles (X1 answered 14 Oct).

## Risks

- Prompt `extract_v5` is untested on real chats: the dev eval (C1) runs on it. Its new `ask` field isn't in the gold labels, so it isn't scored yet.
- Asking instead of assuming (DEC-032, and touch since 13 Oct) makes most first replies an ask. The eval (C1) must also score the price as written: extraction no longer turns an unstated price into a per-piece price.
- NJT's number, the partner signup and approved templates are needed by about 20 Oct (DEC-007). The groups question is deferred (S11).
- Scope beyond the contract is verbal only (DEC-002). It now also covers lots, PO tracking and the Grade A checks.

## Pending permissions (Vishal only)

- `channel.live_sending`
- switching `outputs.google_sheet_id` to NJT's sheet
- `pricing.rules_confirmed`

## Read pointers

- `docs/BUILD_SPEC.md` §17 (milestones)
- `docs/questions.md`
- `docs/DECISIONS.md`
- `docs/Transcripts/Meet with Vishesh.md`
