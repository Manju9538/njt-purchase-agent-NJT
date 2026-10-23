# NJT Purchase Agent: where we are (23 Oct 2026)

A snapshot for Vishal and NJT. The detail and evidence live in `STATUS.md`, `DECISIONS.md` and `questions.md`. Examples below are invented.

**In one line:** the whole agent is built and tested on a local stand-in for Infobip. NJT's Infobip access arrived on 23 Oct, and section 4 lists what stands between today and the pilot. Nothing has been committed since 6f907c2.

## 1. What is built

| Part | What it does | Where |
|---|---|---|
| Inputs | Exported WhatsApp chats (offline). Live messages from Infobip's webhook, stored first and processed every minute. | `core/whatsapp_export.py`, `webhook/app.py`, `jobs.py` |
| Reading (LLM) | OpenAI reads each trader message: its intent (new offer, revision, acceptance, decline, details answer, question, other); every item (model, CPU, RAM, storage, screen, condition, quantity, price as written, GST terms); and what it asks NJT, if anything, summed up in English. | `njt/extract.py`, prompt `extract_v5` |
| Stock lists (LLM) | PDFs (text and page images) and Excel/CSV lists, read row by row. In a workbook, only the sheet named "SRC". Repeated one-per-laptop rows are merged into one row per configuration with its count. | `core/documents.py`, prompt `document_v1` |
| Numbers (code) | Prices as written become rupees ("17.5k" → 17,500). Brand comes from the model family when unwritten ("Latitude" → Dell, flagged). | `njt/normalise.py` |
| Pricing (code) | NJT's Target-ROCE formula with the master's rates, laptops and desktops. It reproduces NJT's sheet exactly in the tests. | `njt/pricing.py` |
| NJT's files (code) | The master, the ROCE template and To Purchase, read live from NJT's Google Drive (read-only). A new version is used only after it passes checks, and every version is kept. | `njt/sources.py` |
| Demand (code) | Each item is matched to To Purchase rows (brand, processor, and the model for B2B rows), laptops and desktops alike (DEC-047). | `njt/demand.py` |
| Outcomes (code) | Each item is placed in Winning (within 5% of target, pending buyer confirmation), Lost, Escalations or Offers Log, and written to the Google Sheet. | `njt/decide.py`, `core/sinks.py` |
| Conversation (code) | One question at a time for missing details. Counters at target, never above the walk-away price. Lost after 48 h of silence or 5 counters. Grade A checks (paint, screen, battery). | `njt/conversation.py`, `njt/replies.py` |
| Trader questions | Answered where code can: the requirement list; "please share your best price" after a counter; the counter itself. Anything only a person can answer goes to a Needs Reply tab, with one holding reply a day. Plain questions get an LLM-drafted reply (no numbers) for a buyer to approve. A question counts as answered only once its reply went; it never goes silent. | `njt/conversation.py`, prompt `reply_v1` |
| Autonomy (code) | A counter goes on its own when every gate holds; otherwise a buyer approves it in Pending Replies. An Autonomy tab shows the agent/person split, today and over 7 days. Target: 80% agent, 20% person. | `njt/guardrails.py` (`counter_gates`) |
| Guardrails (code) | Every send is checked: kill switch, allowlist, Traders tab, takeover, the 24-hour window, banned words ("confirm", "PO", "payment"…), every price ≤ walk-away with "subject to confirmation", and no digits in an LLM-written reply. | `njt/guardrails.py` |
| Alerts (code) | WhatsApp alerts to NJT's buyers: a digest of new escalations, questions, drafts to approve and Winning offers (at most every 30 minutes, quiet at night), and a 09:00 summary. Counts and the sheet link only. Off until the templates are approved. | `njt/alerts.py` |
| Pushes (code) | Requirement summaries go as templates to opted-in traders, with one follow-up 24 h later, "LIST" for the full list and "STOP" to opt out. A daily cap applies. | `njt/pushes.py` |
| Files | Every attachment is downloaded and stored on receipt. A copy to Google Drive with a link in the sheet is built but switched off (needs a shared drive). | `core/media.py`, `core/google_files.py` |
| Test harness | A fake Infobip and a simulator that plays invented trader chats through the live path. | `core/channel/fake_infobip.py`, `simulate.py` |

**Checked (19 Oct):**
- 200 tests pass.
- The simulator passes every loop: B2 negotiation, B3 pushes, B4 lists, and trader questions with automatic counters.
- Five real lot files were read: 301 items standing for 5,531 laptops, every field traced back to its own row, $0.63.

## 2. What it handles today (on the fake)

- **A text offer, priced:** "Dell 5490 i5 8th 8/256 14" non-touch, A grade, 20 pcs, 17.5k +gst" → Winning, a counter, or Offers Log.
- **A desktop offer, the same way:** "OptiPlex 7070 SFF i5 9th 8/256, all working, no graphics, A grade, 30 pcs, 14k cash" → priced on NJT's desktop tables; screen and touch are never asked. "SFF", "Tiny", "Micro" or "Tower" says it's a desktop; otherwise the agent asks "laptop or desktop?". The type of desktop isn't priced, matched or asked.
- **A text offer with gaps:** asked one question at a time, e.g. "Dell 5490 i5 8th 8/256: Grade A or As Is?" When the answer arrives, the offer is priced again.
- **A revision, acceptance or decline:** linked to its offer through WhatsApp's reply, the only open offer, or the model named. If the link is unclear, it escalates.
- **Counters:**
  - **On its own:** a counter goes without approval when every gate holds:
    - the offer was read with high confidence, and nothing was assumed beyond the agreed RAM- and storage-type rules;
    - it isn't a stock list or from a lot seller;
    - their price is at most 1.30x target, and it's worth at most ₹3 lakh (quantity stated);
    - it's the 1st or 2nd counter;
    - the trader is ticked `auto_counter`;
    - pricing rules are confirmed.
  - **Otherwise:** a buyer approves it in Pending Replies, and the draft says why. Every counter sent shows in the Offers Log.
- **Trader questions:**

  | The trader writes | The agent |
  |---|---|
  | "koi requirement?" | sends the requirement list |
  | "thoda badhao" after our counter | "Please share your best price for …", once per counter |
  | "payment kab?" | "Thanks, our team will get back to you on this." (once a day) and a Needs Reply row |
  | "ye NewJaisa ka number hai na?" | an LLM-drafted answer, approved by a buyer before it goes |
- **Stock lists:**
  - every row is read and priced; repeats are merged;
  - rows that state no grade show both targets;
  - rows that leave out graphics card, touch, working or screen are priced as reference only, assuming what's missing, and never asked about those details;
  - lists never get a price reply (DEC-026); questions about them are suggestions for a buyer;
  - a file with no offers, over 20 pages, or unreadable goes to Escalations.
- **Photos, voice notes, video:** stored and linked, then escalated unless the caption carries an offer.
- **A buyer replying from the WhatsApp Business app:** the agent steps back from that chat for 12 h and cancels everything unsent there. The trader's open questions show as "a buyer replied"; new ones go straight to Needs Reply.
- **Failures:** duplicate webhooks, failed downloads (retried), failed sends (retried, never sent twice). Every trader message gets at least one sheet row.

## 3. What it cannot do yet

- **Real WhatsApp traffic.** It has never been connected to NJT's Infobip account. The event for buyer replies from the app (coexistence) is undocumented, so its handling is a guess until tested.
- **Counters on their own, for now.** None go until `pricing.rules_confirmed` is true and NJT ticks traders.
- **LLM replies on their own, for now.** They need a buyer's approval until they prove reliable.
- **Answering payment, pickup, PO, photos or inspection.** A person answers these; the agent only holds.
- **Measured accuracy on NJT's real chats.** The dev eval waits on the gold-label review. The new question reading (`extract_v5`) is untested on real chats.
- **Clickable file links** for buyers: no shared drive yet.
- **Reading photos or voice notes.** Out of scope; link only.
- **The pilot report** (D2) and deployment (hosting is tentative).

## 4. Before the pilot (updated 23 Oct)

The one checklist from here to the first live trader. The pilot was planned for 20 Oct – 2 Nov and is running late. Items 4, 5 and 8 sit with NJT and take the longest; the technical items run alongside them.

**Must be done**

| # | Item | What it involves | Why it matters | Who | Where it stands |
|---|---|---|---|---|---|
| 1 | Infobip webhooks and the buyer-reply (echo) test | Infobip sends the purchase number's inbound messages, buyers' replies from the app (echo), and delivery and seen reports to the agent, for this number only, each kind to its own address. Then a buyer sends 2–3 messages from the Business app; we read the real format and fix the agent's reader to match | A buyer's reply from the app must pause the agent in that chat. Infobip lists the echo event but doesn't document what it contains, so today's handling is a guess | Vishal, Claude, and someone with NJT's purchase phone | Access arrived 23 Oct. Checked: the number is connected, quality high, messaging limit 100K. Config set. Next: look at the account's existing webhooks and the number's own inbound setting first, because other numbers share the account and Infobip sends each message to only one subscription per group. Then test through a temporary tunnel from Vishal's laptop, or wait for the server |
| 2 | Server and HTTPS address | One Lightsail instance (2 GB) in NJT's AWS account, Mumbai region. A subdomain of NJT's domain with HTTPS (Caddy). The webhook runs as a service, the jobs every minute, and SQLite gets daily snapshots. About $12 a month (DEC-040) | Infobip needs a fixed public address to deliver messages; a laptop can't run the pilot | NJT (AWS access, the subdomain), Vishal (Caddy OK), Claude (setup) | DEC-040 Proposed; not yet agreed with NJT |
| 3 | NJT's cash rule in the engine | A cash price counts at × 1.09 against the GST-inclusive target (DEC-054): one change in the engine, its test and the pricing docs | Until 23 Oct the agent judged offers about 8% more expensive than NJT does, more than the whole 5% band. It would have countered too low and marked fair offers as above the band | Claude | **Done 23 Oct** (`pipeline_version` 0.13.0; 217 tests pass) |
| 4 | NJT's own output sheet | A Google Sheet owned by NJT, shared with the agent's service account as editor, and its ID set as the output sheet. The agent creates the tabs | Live records may go only to NJT's own sheet, never to Vero's test sheet (confidentiality). Without it no offer lands anywhere, and the acceptance test fails | NJT (the sheet), Vishal (the setting) | Not started |
| 5 | Pilot traders | 3–5 traders in the Traders tab (name, number) with `opted_in`, `agent_enabled` and `pilot` ticked, and lot sellers marked. S13: does a trader's first message count as opting in? | The agent replies only to these traders; everyone else is recorded, never answered | NJT | S8, S13 open |
| 6 | Who handles what (N5) | Which buyers approve drafts (Pending Replies), answer traders' questions (Needs Reply) and clear Escalations. Arun handles lots | Counters wait for a buyer's approval. Without named owners they pile up and offers go cold | NJT | Not blocking (Vishal, 23 Oct): NJT's own matter. Anyone with the sheet can approve and clear |
| 7 | Reply wording | Rewritten 23 Oct after Vishal's review: English or Hinglish as the trader writes, quoting their message, short and human (DEC-056). The facts LLM replies may state stand as drafted (S14) | The spec requires Vishal's review before live sending: done. LLM replies work now, each approved by a buyer | Vishal | Done 23 Oct; reviewed further in the pilot (Vishal, 23 Oct) |
| 8 | UAT set and a dry run | Agree with NJT which messages and which sheet the acceptance test uses, and what passes (every offer in the sheet with an outcome). Then a day or two on real traffic with sending off, checking that coverage is 100% | This is the contract's acceptance test (milestone C3) | Vishal and NJT agree; Claude runs it | Not started |
| 9 | Commit, then deploy | Housekeeping (delete `eval/synthetic/gold/`, move `docs/Transcripts/` out of git, remove the crash logs), then a commit. The server gets a copy of the committed code | Nothing has been committed since 6f907c2. What runs in the pilot must be a known version | Vishal | Waiting |
| 10 | Live sending on | `channel.live_sending: true`, the kill switch off, the pilot traders enabled | The last switch. Only Vishal sets it | Vishal | After 1–9 |

**Recommended before the pilot**

| Item | What it involves | Why | Who | Cost |
|---|---|---|---|---|
| Holdout v2 | Vishal labels 300 messages (`gold/holdout_v2_pack.zip`; 20 are long lists and hold most of the items), then Claude scores them once | An honest accuracy figure for the final prompt and the long-list reading, on messages nobody tuned on. Holdout v1 already met the spec's "holdout once" | Vishal labels; Claude scores | About $1.50 |
| The 5,000-message run | The final setup over 5,000 unlabelled trader messages | The escalation rate and failure patterns at scale, before traders meet the agent | Claude, on Vishal's go | About $20 |
| The 5 real lot files again | Re-read with the current list prompt (`document_v5`) | Confirms the list reader after this week's prompt changes | Claude, on Vishal's go | About $0.65 |

**Off at the start, switched on when their inputs arrive**

| Feature | Needs | Until then |
|---|---|---|
| Requirement pushes and the follow-up | S7: NJT approves the wording, then Meta approves the templates; their category and India rate go in config | No pushes. Traders who write in are still handled |
| Buyer alerts | The two alert templates approved; where alerts land (a second number on the account, or the purchase number writing to buyers' own WhatsApp); which buyers get them (N5) | Buyers watch the sheet |
| Automatic counters | `pricing.rules_confirmed` (Vishal); the gate values (N9); NJT ticks `auto_counter` for trusted traders; answers to P34 (the newer processor names, most of today's escalations), P31, P35, P36 and P37 | Every counter waits for a buyer's approval |
| File links buyers can open | A folder in a Google Workspace shared drive (S9) | Files stay on the server, and the sheet's links don't open for buyers |
| A lot quotation file (DEC-055) | Parked (Vishal, 23 Oct); see open items | Lots go to the sheet with both grade targets per row, as today. No price is sent for a lot either way |

## 5. Open items (updated 23 Oct)

**NJT**
- Infobip: access, key, base URL and number arrived 23 Oct. Left: the webhook subscriptions and one buyer reply from the app (the echo test). S12: other numbers share the account (Vishal, 23 Oct); do any of them have webhooks or bots?
- Templates: S7 push wording and the two buyer-alert templates (WHATSAPP_TEMPLATES §5–6). S13: does a trader's first message count as opting in? (S14 answered 23 Oct: replies as rewritten, reviewed in the pilot.)
- N7: where Arun wants list rows. N8: confirm the list assumptions. N9: which counters may go on their own.
- Pricing: the cash rule is answered (× 1.09, DEC-054); still open are P36 (the GST rate on a "+ GST" quote) and P37 (NJT's floor and ceiling), P34 (the newer processor names, which drive most of today's 19% escalation rate), P31 (parts offers), P35 (MOQ), P30 (units under ₹3,000), P27, P28, P29. Demand: D5, D7, D8. P13: a past purchase log for the pricing sanity check.
- The trader list with lot sellers marked and the traders trusted for automatic counters. N5 is NJT's own matter and doesn't block the agent (Vishal, 23 Oct); alerts, if switched on, need the buyers' numbers.
- A Google Workspace shared drive, if file links are wanted.

**Vishal**
- Holdout: v1 was scored on 22 Oct. Holdout v2: add `"Read(./gold/holdout_v2/**)"` and `"Read(./gold/holdout/**)"` to `.claude/settings.json` (both missing), label `gold/holdout_v2_pack.zip` (300 messages), then export.
- Spot-check Claude's labels: the 300 dev messages (`gold/dev/labelling.xlsx`) and the first 60.
- Buyer alerts: a second number sending to the purchase number, or the purchase number sending to buyers' own WhatsApp (the same number can't message itself).
- Reviews:
  - `reply_templates.md`, before live sending;
  - DEC-038, DEC-041, DEC-043 (Proposed); DEC-046's gate values, including Claude's "quantity stated" gate and `series_not_stated` among the allowed flags;
  - DEC-051's use of the template's combined drive rows for P33 (Proposed);
  - the 13 Oct pricing update (⏸) and the proposed spec changes.
- Hosting with NJT (DEC-040). Caddy for HTTPS. `WEBHOOK_SECRET` in `.env`.
- Switches when ready: `pricing.rules_confirmed` (needed for automatic counters), `live_sending`, NJT's sheet.
- Rules to settle: the size-based "large lot" rule vs DEC-026.
- The lot quotation file (DEC-055; NJT asked 23 Oct to provide for quoting lots later), parked by Vishal on 23 Oct. Before building, three answers are needed:
  - Layout: copy NJT's own lot quotations (two real ones in `data/raw/lots/quotations/`), or a plain layout for the first review?
  - Which target: Grade A, As Is, or both (lists rarely state the grade)?
  - Where the team finds it: a file linked from the lot's row (buyers can open it only once the shared drive exists, S9), or a "Lot Quotes" tab in NJT's sheet?
- A few lot files exactly as traders send them on WhatsApp.
- Housekeeping, then commit (nothing committed since 6f907c2):
  - delete `eval/synthetic/gold/`;
  - move `docs/Transcripts/` out of git;
  - remove the crash logs;
  - add the sources command to CLAUDE.md.

**Claude** (each on Vishal's go)
- Score holdout v2 once, when its labels are in.
- The lot quotation file skeleton (DEC-055), once Vishal unparks it and answers its three questions.
- Re-read the 5 real lot files with `document_v5`, to confirm the list reader after this week's prompt changes (about $0.65).
- The 5,000-message unlabelled run on the final setup (about $20): the escalation rate and failure patterns at scale.
- Phase II wiring and the buyer-reply test when NJT's access arrives.
- After pilot week 1: propose wider gates from the Autonomy tab's numbers.
- The pilot report (D2). `requirement_ref` as a link once NJT's sheet is set.
