# NJT Purchase Agent: where we are (24 Oct 2026)

*A snapshot of 24 Oct, kept as a record. The current picture, how to run the agent and what is open: `HANDOVER.md` (2 Nov).*

A snapshot for Vishal and NJT. The detail and evidence live in `STATUS.md`, `DECISIONS.md` and `questions.md`. Examples below are invented.

**In one line:** the agent is built and committed, and since 24 Oct it runs on Vishal's laptop against NJT's Infobip account, reading real messages correctly. It sends nothing yet: that waits on NJT's own sheet, and buyer takeover waits on a number with coexistence. Section 4 lists what stands between today and the pilot.

## 1. What is built

| Part | What it does | Where |
|---|---|---|
| Inputs | Exported WhatsApp chats (offline). Live messages from Infobip's webhook, stored first and processed at once, several traders' messages read in parallel (DEC-059). | `core/whatsapp_export.py`, `webhook/app.py`, `jobs.py` |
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

**Checked (24 Oct):**
- 226 tests pass.
- Real messages on NJT's Infobip account (24 Oct): every test message arrived and got a record.
- The simulator passes every loop: B2 negotiation, B3 pushes, B4 lists, and trader questions with automatic counters.
- Five real lot files were read: 301 items standing for 5,531 laptops, every field traced back to its own row, $0.63.

## 2. What it handles today

- **A text offer, priced:** "Dell 5490 i5 8th 8/256 14" non-touch, A grade, 20 pcs, 17.5k +gst" → Winning, a counter, or Offers Log.
- **A desktop offer, the same way:** "OptiPlex 7070 SFF i5 9th 8/256, all working, no graphics, A grade, 30 pcs, 14k cash" → priced on NJT's desktop tables; screen and touch are never asked. "SFF", "Tiny", "Micro" or "Tower" says it's a desktop; otherwise the agent asks "laptop or desktop?". The type of desktop isn't priced, matched or asked.
- **A text offer with gaps:** asked one question at a time, quoting the trader's message, e.g. "Grade A or as-is?" (in Hinglish when the trader writes Hinglish: "Grade A hai ya as-is?") When the answer arrives, the offer is priced again.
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
  | "thoda badhao" after our counter | "Best rate kya hoga?", once per counter |
  | "payment kab?" | "Ji, check karke batate hain." and a Needs Reply row |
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

- **Send on NJT's number.** Replies go out only once NJT's own sheet exists: the agent reads the kill switch and the Traders tab from it. Nothing has been sent on NJT's number yet, so delivery and read reports are untested.
- **Step back when a buyer replies from the app, on a real number.** That reply (the echo) is handled from Infobip's event name only; its contents are a guess until the coexistence number is on a phone.
- **Counters on their own, for now.** None go until `pricing.rules_confirmed` is true and NJT ticks traders.
- **LLM replies on their own, for now.** They need a buyer's approval until they prove reliable.
- **Answering payment, pickup, PO, photos or inspection.** A person answers these; the agent sends a holding reply.
- **Every offer sent in pieces.** In holdout v2, 15 of 32 follow-ups that complete an offer ("30 pcs available, 18.2k" after the config) were read that way; for the rest the agent may ask again for a detail just sent.
- **Price a fifth of offers.** 22% of holdout v2's items escalate, almost all to Ask NJT: brands the template doesn't price (Acer, Asus and others), Apple-silicon Macs, and configs with no row (P10, P19).
- **Clickable file links** for buyers: no shared drive yet.
- **Reading photos or voice notes.** Out of scope; link only.
- **The pilot report** (D2).

## 4. Before the pilot (updated 24 Oct)

The one checklist from here to the first live trader. The pilot was planned for 20 Oct – 2 Nov and is running late. Items 1, 4, 5 and 8 wait on NJT; the technical items run alongside them.

**Must be done**

| # | Item | What it involves | Why it matters | Who | Where it stands |
|---|---|---|---|---|---|
| 1 | Infobip on a number with coexistence | The purchase number sends its inbound messages, buyers' replies from the app (echo), and delivery and seen reports to the agent, for that number only. A buyer then sends 2–3 messages from the WhatsApp Business app, so the agent's reader can be fixed to the echo's real format | Buyers keep the app; a reply from it must pause the agent in that chat. Infobip names the echo event but doesn't document its contents | NJT (the number), someone with its phone, Claude | **Format test done 23–24 Oct** on +91 76192 78001 (the first number's inbound goes to WebEngage, and it is API-only: S15). Text, a Hinglish offer, an offer in two messages, a question, a photo, an Excel list and a quoted reply all arrived and were read; two fixes to the reader (file downloads, a file name sent as a caption). Our webhooks (inbound, echo, delivery, seen) cover that number only, in their own group; the account had no other WhatsApp webhooks. **Left:** the coexistence number (NJT, in 1–2 days) and the echo test on it; delivery and seen once replies can go (item 4) |
| 2 | NJT's machine and a public HTTPS address | NJT runs the agent on a machine of its own first (DEC-057; AWS only if that proves costly). One command runs the webhook, the jobs (on each message and every 30 s, DEC-059) and a daily database backup; Cloudflare Tunnel gives Infobip a fixed HTTPS address (DEC-087); the agent starts by itself at boot | Infobip needs a fixed public address, and the agent must run day and night | NJT (the machine), Vishal, Claude (setup) | **Running on Vishal's laptop** as the stand-in since 24 Oct (`purchase_agent.serve` behind Tailscale). **Left:** the runbook and the Windows startup task (Claude); NJT's machine, always on, with Tailscale set to run unattended and key expiry off; moving the webhooks to it (one command) |
| 3 | NJT's cash rule in the engine | A cash price counts at × 1.09 against the GST-inclusive target (DEC-054) | The agent judged offers about 8% more expensive than NJT does | Claude | **Done 23 Oct** |
| 4 | The output sheet | "NJT Purchase Agent": a Google Sheet Vero owns and shares with NJT (Vishal, 24 Oct), every tab the agent uses set up in order, the agent's service account an editor. Set as the output sheet in config | Live records go only to this sheet. Without it no offer lands anywhere, nothing can be sent, and the acceptance test fails | Vishal (the setting, sharing with NJT) | **Created 24 Oct** (11 tabs, sending off in Control). Left: Vishal sets it in config and shares it with NJT's buyers |
| 5 | Pilot traders | 3–5 traders in the Traders tab (name, number) with `opted_in`, `agent_enabled` and `pilot` ticked, and lot sellers marked. S13: does a trader's first message count as opting in? | The agent replies only to these traders; everyone else is recorded, and their open offers go to a person | NJT | S8, S13 open |
| 6 | Who handles what (N5) | Which buyers approve drafts, answer Needs Reply and clear Escalations | Drafts and escalations need someone watching the sheet | NJT | Not blocking (Vishal, 23 Oct): NJT's own matter |
| 7 | Reply wording | English or Hinglish as the trader writes, quoting their message, short and human (DEC-056) | The spec requires Vishal's review before live sending | Vishal | **Done 23 Oct**; tuned further in the pilot |
| 8 | UAT set and a dry run | Agree with NJT which messages and which sheet the acceptance test uses, and what passes (every offer in the sheet with an outcome). Then a day or two on real traffic with sending off, checking that coverage is 100% | The contract's acceptance test (milestone C3) | Vishal and NJT agree; Claude runs it | Not started |
| 9 | Commit, then deploy | What runs in the pilot must be a known, committed version | So a problem can be traced to a version | Vishal | **Committed** through a68172c (12 commits). Since then uncommitted: the Infobip fixes, `serve`, the webhook tool and a conversation fix |
| 11 | PO deadline tracking (DEC-028) | For each To Purchase row: a PO due 5 days after its Date Added, goods due 10 days after. Read from To Purchase's Po, Po Date and Status columns; the day goods arrived, from the first saved version of the tab whose Status says so. A "PO Tracking" tab in NJT's sheet shows each row on time, late, overdue or not yet due | NJT's purchase lead is measured on it (8 Oct meeting); agreed in scope 9 Oct | Claude; NJT answers D6 | **Built 24 Oct** (`njt/po_tracking.py`; 234 tests pass). On NJT's history: 14 rows, POs 2 on time, 1 late, 9 overdue, 2 not yet due. The tab appears once NJT's sheet is set. D6's answers can change the defaults |
| 10 | Live sending on | `channel.live_sending: true`, the kill switch off, the pilot traders enabled | The last switch. Only Vishal sets it | Vishal | After 1–9 |

**Recommended before the pilot**

| Item | What it involves | Where it stands |
|---|---|---|
| Holdout v2 | 300 messages labelled by Vishal, scored once | **Done 23 Oct** (`docs/reports/eval_holdout_v2.md`): items found 99%, prices 100%, fields 99–100% except model 92% and GPU 88%, intent 89%, escalations 22%. Rescored 24 Oct after Claude reviewed the differences (`eval_holdout_v2_rescored.md`): model 100% and GPU 100%; the gaps were labelling conventions and spacing, not misreads |
| Holdout v3 | 500 messages for Vishal to label (`gold/holdout_v3_pack.zip`): 30 long lists, 119 edge cases (17 kinds, 7 each), 50 new formats and the usual kinds; scored once | **Drawn 24 Oct**; waits for labels. About $3 to score |
| The 5,000-message run | The final setup over 5,000 unlabelled trader messages: the escalation rate and failure patterns at scale | On Vishal's go, about $20 |
| The 5 real lot files again | Re-read with the current list prompt (`document_v5`) | On Vishal's go, about $0.65 |

**Off at the start, switched on when their inputs arrive**

| Feature | Needs | Until then |
|---|---|---|
| Requirement pushes and the follow-up | S7: NJT approves the wording (ready, 24 Oct); the templates are created on the pilot number and approved by Meta (the new numbers have none yet); their category and India rate go in config | No pushes. Traders who write in are still handled |
| Buyer alerts | The two alert templates approved; where alerts land; which buyers get them | Buyers watch the sheet |
| Automatic counters | `pricing.rules_confirmed` (Vishal); the gate values (N9); NJT ticks `auto_counter` for trusted traders; answers to P10, P19, P34, P31, P35, P36 and P37 | Every counter waits for a buyer's approval |
| File links buyers can open | A folder in a Google Workspace shared drive (S9) | Files stay on the machine, and the sheet's links don't open for buyers |
| A lot quotation file (DEC-055) | Parked (Vishal, 23 Oct); three questions in section 5 | Lots go to the sheet with both grade targets per row. No price is sent for a lot either way |

## 5. Open items (updated 24 Oct)

**NJT**
- **The pilot number with coexistence** (expected in 1–2 days; S15): logged into the WhatsApp Business app, then 2–3 messages sent from the app for the echo test.
- **The machine** for the local run (DEC-057): which OS, and kept on day and night.
- **NJT's own Google sheet**, shared with the service account (checklist item 4).
- **Pilot traders and opt-in** (S8, S13).
- **Approve the template wording** (S7): `WHATSAPP_TEMPLATES.md`, refreshed 24 Oct to the replies' tone. Then the templates are created on the pilot number and approved by Meta.
- **Pricing answers**, in order of the escalations they would clear: P10 (Acer, Asus and other brands: 38 of holdout v2's 121 escalated items), P19 (Apple-silicon Macs: 27), configs without a row (45); then P34 (newer processor names), P36 (the GST rate on a "+ GST" quote), P37 (NJT's floor and ceiling), P31, P35, P30, P27–P29. Demand: D5, D7, D8. P13: a past purchase log for the pricing sanity check.
- **D6, for PO tracking:** which To Purchase Status values mean the goods arrived (default: Closed, Received, Delivered); are the 5 and 10 days calendar days (default) or working days; is there a date for goods received anywhere, or does the first version of the tab showing the status do?
- N7: where Arun wants list rows. N8: confirm the list assumptions. N9: which counters may go on their own.
- A Google Workspace shared drive, if file links are wanted.
- Answered 23–24 Oct: the cash rule (DEC-054), lots stay with the team (DEC-055), local running first (DEC-057), N5, S12 (no other WhatsApp webhooks on the account), S14.

**Closed by Vishal, 24 Oct:** the ten older decisions still marked Proposed, agreed as built (DEC-006, 007, 011, 012, 013, 018, 030, 044, 047, 049's cadence and wording); PO deadline tracking to be built now (DEC-028); every review (DEC-033's ⏸, DEC-038, DEC-041, DEC-043, the DEC-046 gate values, DEC-051, DEC-053, how DEC-057 runs, the holdout strata, the large-lot safety net), the spec changes (BUILD_SPEC updated), the stock list's holding reply (sent on its own), holdout v2's model and GPU review (rescored), and the dev-label spot-check (dropped).

**Vishal**
- **`.claude/settings.json`:** the holdout deny rules (`Read(./gold/holdout/**)`, `Read(./gold/holdout_v2/**)`) are still missing, though the last settings commit names them.
- **The tunnel on the laptop:** `cloudflared` as a Windows service (DEPLOYMENT.md §5), so it starts with the machine (DEC-087).
- **Holdout v3:** label `gold/holdout_v3_pack.zip` (500 messages; the 30 long lists take the longest), add `"Read(./gold/holdout_v3/**)"` to the deny list, then export.
- **Commit** the changes since a68172c (21 files; Claude can split them into commits).
- Where buyer alerts land: a second number writing to the purchase number, or the purchase number writing to buyers' own WhatsApp.
- Switches when ready: `pricing.rules_confirmed`, NJT's sheet (`google_sheet_id` and `real_data_sheet_id`), `live_sending`.
- The lot quotation file (DEC-055), parked. Before building: copy NJT's own lot quotation layout or a plain one; Grade A, As Is or both; a linked file or a "Lot Quotes" tab.
- A few lot files exactly as traders send them on WhatsApp.

**Claude**
- The runbook and the Windows startup task for NJT's machine.
- The reply test once NJT's sheet exists: offer → question → answer → counter (approved) → delivery and seen reports.
- The echo test on the coexistence number, and the echo reader fixed to the real format.
- Score holdout v3 once, when its labels are in, with a breakdown by edge-case rule and for the new formats.
- The 5,000-message run (about $20) and the 5 lot files again (about $0.65).
- The lot quotation skeleton, once unparked.
- After pilot week 1: propose wider gates from the Autonomy tab's numbers. The pilot report (D2).
