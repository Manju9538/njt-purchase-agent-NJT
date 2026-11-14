# NJT Purchase Agent: handover

For whoever runs or changes the agent: what it is, how it works, where everything is and how to run it. Updated 6 Nov 2026 for the code as committed that day (`pipeline_version` 0.39.0, 348 tests passing). Stock lists sent as pictures added 14 Nov 2026 (0.66.0, DEC-121).

Installing and running it on a machine is in `DEPLOYMENT.md`.

## 1. What it does

A WhatsApp purchase agent on NJT's purchase number (+91 76192 78001, through NJT's Infobip account). For every trader who messages the number and is switched on in the sheet, it:
1. reads each message (text, PDF or Excel stock lists, and pictures of stock lists) and finds every item offered;
2. prices each item against NJT's own quotation model and checks it against what NJT needs to buy;
3. asks for whatever is missing, all in one message;
4. negotiates within NJT's limits: three counters, below target, at target, then above it;
5. records every offer in the Google Sheet as Winning, Lost or Escalated, with a reason.

It is assistive only. It never accepts an offer, never promises a payment, a purchase order or a delivery, and every price it sends is "subject to confirmation" and never above the walk-away. A buyer confirms every deal. Photos and voice notes are stored and linked, not read.

## 2. How one message goes through

1. **Infobip** sends the message to the agent's webhook through a Cloudflare tunnel. The webhook stores it in a few milliseconds and answers Infobip at once.
2. **Reading.** OpenAI's model (`gpt-6.1-sol`, low effort) reads the message with the chat's recent messages and the question the agent last asked (prompt `extract_v16`; stock lists `document_v7`, which also reads a picture of a list and never reads an item off a photo of a device). It returns the items and their fields; it never sets a price.
3. **Normalising and pricing** (code only): the item's fields are cleaned (the brand from a model family, a laptop from a laptop line), then priced with NJT's Target-ROCE model, using the master quotation sheet (a Google Sheet, exported and checked whenever it is edited) and the ROCE template read from NJT's Drive. GST: a cash or "+ GST" price counts at × 1.09 against the GST-inclusive target.
4. **Demand:** the item is matched against the To Purchase tab (Item_group, Brand, Model or "e.g Model", Processor, qty, Price Range or "Purchase Price Range", and a Priority column once NJT adds one). An offer NJT doesn't need hears "we don't need this right now".
5. **Outcome and tab:** incomplete, Winning (at or near target), above the band (counter), or a person (Escalations) for what the agent can't handle.
6. **Conversation** (`njt/conversation.py`), once the trader has been quiet for a moment:
   - missing details: all in one numbered message, each answer checked, the next message only what is left;
   - Grade A offers: the three checks, paint, screen and battery;
   - above the band: the ladder, 5% below target, at target, then 5% above, each step only after the trader came down; "our rate stays" when they didn't;
   - Winning: a recap of the offer as the agent has it, subject to confirmation;
   - anything it can't take further: a person, and the trader hears "Noted sir, will check and get back to you".
7. **Spec check** (`njt/specs.py`): once an offer names its model, one web search per model (OpenAI's web search, manufacturer pages first, cached) gives the configurations it shipped with; code compares the offer's processor, screen, touch, graphics card and RAM with them. A mismatch: the trader is asked once to recheck before any counter or recap; still not matching, a person takes the offer. The Offers Log's `spec_check` column and each lot quotation line show the result with its source.
8. **Guardrails** (`njt/guardrails.py`) check every message before it goes (section 6).
9. **The sheet** is updated within seconds; buyers approve counters there.

## 3. Running it

From the code folder, in a terminal:

| To | Run |
|---|---|
| Start the agent, on a machine without a permanent tunnel (testing) | `uv run python -m purchase_agent.serve --log data/logs/serve.log --quick-tunnel` |
| Start it with a permanent tunnel (a Windows service, `DEPLOYMENT.md` §5) | `uv run python -m purchase_agent.serve --log data/logs/serve.log` |
| Stop it | Ctrl+C in its window (a pass in progress finishes first; a quick tunnel stops with it) |
| Follow its log from another window | `Get-Content data\logs\serve.log -Wait -Tail 20` (PowerShell) |
| See Infobip's webhooks for the number | `uv run python -m purchase_agent.webhook.subscriptions list` |
| Point them at a new address | `uv run python -m purchase_agent.webhook.subscriptions set --url https://<address> --kinds inbound,echo,delivery,seen` |
| See OpenAI spend | `uv run python -m purchase_agent.core.llm` |
| Set up every tab of a new, empty sheet | `uv run python -m purchase_agent.jobs --setup-sheet <sheet id>` |
| Play an invented conversation on the fake Infobip, nothing sent | `uv run python -m purchase_agent.simulate` |
| PO deadlines from To Purchase | `uv run python -m purchase_agent.njt.po_tracking` |
| Requirement messages, preview only (off until the templates are approved) | `uv run python -m purchase_agent.njt.pushes --dry-run` (the 10:00 list), `--kind new` (the 14:00 and 17:00 message) |
| Run the tests | `uv run pytest` |

Run one copy only: a second one can't take the port and stops. `--quick-tunnel` gets a new public address on every start and points Infobip at it itself; for a machine that should run unattended, use the permanent tunnel and Task Scheduler (`DEPLOYMENT.md` §5–6). The log never holds message text or phone numbers.

What the log tells you:
- `webhook inbound: kept in 15 ms, 2.6 s after Infobip had it`: a message arrived. A minute or more after Infobip had it means Infobip's first try failed and it retried (after about 1, 3, then 8 minutes): check the tunnel.
- `run: {...}`: one pass, with what it did and how long each part took.

## 4. The sheet ("NJT Purchase Agent")

| Tab | What it is | Who works in it |
|---|---|---|
| Offers Log | one row per offer item, with its outcome, status and reason | read by everyone |
| Winning | offers at or near target, waiting for a buyer to confirm | buyers mark them bought or dropped |
| Lost | offers that ended | read |
| Escalations | offers and messages a person must handle, with the reason and a suggested next step | buyers |
| Lots | every lot (a stock list sent as a file or a picture, a message listing more than 15 items, or one price for the whole batch), one row per lot, quoted as a whole: NJT's quote As Is (GST included), its cash equivalent and the Grade A quote, in lakhs, with a quotation workbook per lot (a line per config, a row per unit, the seller's original sheets) in `data/out/quotations` and copied to the Quotations folder in NJT's shared drive. A row giving only its model gets its processor from NJT's model table (`lots.model_cpu`) or a guess flagged for the buyer to check, and RAM and storage from the base config (8 GB, 256 GB SSD). As NJT's own lot quotations do: a storage size the pricing sheet lacks adds nothing, an SSD of 240-270 GB counts as 256, a size with no type counts as a hard disk, and the device type comes from the model's name (a laptop when the name doesn't tell). The agent asks the lot's missing facts once (cash or GST bill, where the material is, full lot or part); what the trader says next about the lot (their price in lakhs, GST terms, full lot or part) shows on the row. The trader gets no price from the agent | buyers fill in decision, offer and notes |
| Approve Replies | counters waiting for a buyer's tick (every counter, until `pricing.rules_confirmed`) | buyers tick `approve`, may edit |
| Trader Questions | traders' questions the agent couldn't answer | buyers |
| Traders | who the agent may talk to: `agent_enabled`, `pilot`, `opted_in`, lot seller, auto-counter, language (a dropdown), and the item groups each trader deals in (laptop, desktop, mac, chromebook, aio; none ticked: all). When a trader says they don't, only or also deal in a group, or have left the business, the agent changes the ticks (or unticks agent_enabled) and adds a dated note (prompt `trader_profile_v1`, `pushes.profile_updates`) | NJT |
| Pushes | requirement messages sent: at 10:00 the day's list; at 14:00 and 17:00 only what each trader hasn't had that day, High Priority rows first and marked (Urgent); each trader only the item groups ticked for them | read |
| Autonomy | how much the agent handled against how much went to a person | read |
| PO Tracking | PO and goods deadlines from To Purchase | read |
| Control | `sending_enabled`: untick to stop all sending at once | NJT |

The agent writes only to this sheet. It never writes to NJT's pricing, To Purchase or ERP sheets.

## 5. Settings that matter (`config/njt.yaml`)

Every rule is a setting, with a comment saying what it does.

| Setting | Now | What it does |
|---|---|---|
| `channel.live_sending` | on | off: messages go only to the test numbers in `allowed_test_recipients` |
| `channel.pilot_traders_only` | on | replies only to traders ticked `pilot` (everyone is still recorded) |
| `pricing.rules_confirmed` | off | on, once NJT signs off the pricing rules: counters within the limits may go without a buyer's tick |
| `negotiation.ladder` | 0.95, 1.00, 1.05 | the three counters as a share of target |
| `negotiation.max_holds` | 2 | "our rate stays" in a row before a person |
| `pricing.price_kind_by_size_inr` | 20000, 50000 | a price that doesn't say per piece or for the lot: per piece below the first, for the lot above the second, asked between (NJT's rule) |
| `specs.enabled`, `specs.recheck` | on, on | the web spec check, and the trader asked once to recheck a mismatch (about $0.06-0.15 per new model, once) |
| `decide.max_asks`, `max_ask_rounds`, `max_idle_replies` | 2, 3, 2 | when the questions stop |
| `decide.ask_timeout_hours`, `lost_after_hours` | 12, 48 | no answer to a question: a person; no reply after a counter: Lost |
| `pricing.device_from_model` | on | a laptop line's model is read as a laptop, flagged |
| `autonomy.*` | see file | per message kind: off, suggest, approve or auto |
| `llm.model`, `llm.reasoning_effort`, `llm.store` | gpt-6.1-sol, low, on | the OpenAI model; `store` keeps calls in OpenAI's dashboard logs |
| `media.store`, `media.gdrive_folder_id`, `lots.quotation_folder_id` | gdrive; the Media and Quotations folders in NJT's shared drive "NJT Quotations" | photos, files and lot quotations are copied there and linked in the sheet (the service account is a member of the shared drive: it may add files and move them to the bin, not delete them) |
| `documents.image_enabled`, `llm.image_detail` | on, high | a trader's picture is read: a list or table written out (a screenshot, a photo of a printed or handwritten list) becomes a lot, as a file does; a photo of the laptops gives no rows and is linked for a person. Each picture costs one reading |
| `pushes.enabled`, `alerts.enabled` | on, off | requirement messages on since the templates were approved (still only to traders ticked opted_in, agent_enabled and pilot); alerts off |
| `pushes.greet_as` | Sir | the name in the requirement messages' greeting; empty: the Traders tab's name |
| `pushes.daily_cap` | 1900 | different traders sent a template in any 24 hours, as Meta's messaging limit counts them (250 for a new business, 2,000 and up after verification; see WhatsApp Manager). Keep it above the number of traders: below it the same traders keep the places |
| `pushes.schedule`, `slot_window_minutes` | 10:00 list, 14:00 and 17:00 new; 90 | when requirement messages go (India time); a slot missed by more than 90 minutes is skipped, never sent late |
| `pushes.new_only_priority` | off | on: the 14:00 and 17:00 messages carry only High Priority rows |
| `telemetry.*` | on, with `TELEMETRY_TOKEN` | the developers' log in Axiom of what the agent does on real chats (messages read, outcomes, replies drafted, sent or blocked, takeovers, model calls, what it prints): message and reply text and trader names, never phone numbers or email addresses (removed from all text); a chat is a short code, not its number. Without the token nothing is sent |
| `versions.pipeline_version` | 0.47.0 | on every record, with the model, prompt and config hash |

Secrets (OpenAI, Infobip, Google, the webhook password, the sending switch) live in `.env`, never in the code (`DEPLOYMENT.md` §2).

## 6. Rules that never change

These are enforced in code and covered by tests:
- **Sending is locked down:** only with `live_sending` on, only to traders with `agent_enabled`, never while the kill switch is off or a buyer has taken over the chat (a buyer's own reply from the WhatsApp Business app pauses the agent in that chat for 12 hours; a buyer's message into a quiet chat, one where the trader hasn't written for 24 hours and has nothing open, such as an introduction, doesn't: `conversation.echo_takeover_hours`).
- **Never commits NJT:** no message may accept, order, pay or promise delivery; banned phrases are blocked (`guardrails.banned_phrases`).
- **Prices come from code, never from the model:** a message with a price must be a counter or a recap, say "subject to confirmation", and stay at or below the walk-away. A lot never gets a price.
- **Coverage is 100%:** every trader message gets a record; every offer item gets a row with an outcome.
- **NJT's data stays private:** chats, traders, prices and NJT's files live in `data/`, which never leaves the machine or goes into the code.
- **Official channels only:** the WhatsApp Business API through Infobip; never WhatsApp Web or app automation.

## 7. The code

`src/purchase_agent/`, with `core/` reusable for any client and `njt/` holding everything NJT-specific:

| Part | What it does |
|---|---|
| `serve.py` | runs the webhook and the jobs in one process; `--quick-tunnel`, `--log` |
| `webhook/app.py`, `webhook/subscriptions.py` | receives Infobip's calls; manages the agent's Infobip subscriptions |
| `jobs.py` | one pass: read new messages, price, decide, reply, write the sheet |
| `pipeline.py` | message → records (extraction, normalising, pricing, demand, outcome); also runs offline over chat exports |
| `core/channel/` | Infobip (and a fake for development) behind one interface |
| `core/llm.py` | the OpenAI calls: structured output, a local cache, cost logging |
| `core/store.py`, `core/sinks.py` | the SQLite database; the sheet and CSV writers |
| `core/documents.py`, `core/media.py`, `core/google_files.py` | stock lists in parts (PDF, Excel, CSV, pictures); stored files; NJT's Drive files |
| `njt/extract.py`, `njt/prompts/` | what the model is asked, versioned |
| `njt/normalise.py`, `njt/vocabulary.py` | cleaning fields; brands, processors, model lines |
| `njt/pricing.py`, `njt/pricing_extras.py`, `njt/sources.py` | the Target-ROCE engine; Mac, Chromebook and graphics; NJT's files, checked and versioned |
| `njt/demand.py`, `njt/decide.py` | To Purchase matching; outcomes and tabs |
| `njt/specs.py`, `njt/lots.py`, `njt/lot_workbook.py` | the web spec check; lots: grouping, quotation lines and totals; the quotation workbook |
| `njt/conversation.py`, `njt/replies.py`, `njt/guardrails.py` | the conversation; every fixed message text; the checks before sending |
| `njt/pushes.py`, `njt/alerts.py`, `njt/po_tracking.py`, `njt/plain.py` | pushes; buyer alerts; PO deadlines; the sheet's plain words |

Code comments cite decision numbers (DEC-…); each comment states the rule itself.

## 8. Tests

`uv run pytest`: five files, 348 tests, covering pricing against NJT's own sheets, outcomes, coverage, the chat-export parser, and the conversation and guardrails. The pricing tests read NJT's files from `data/raw/pricing/` and are skipped without them.

## 9. Other documents

| File | Holds |
|---|---|
| `docs/DEPLOYMENT.md` | installing, running, updating, troubleshooting |
| `docs/reply_templates.md` | every message the agent can send, in English and Hinglish |
| `docs/pricing_logic.md` | how the engine reproduces NJT's pricing |
| `docs/WHATSAPP_TEMPLATES.md` | the templates Meta must approve (pushes, alerts) |

## 10. Not in this version

- Group chats, voice notes (stored and linked, not transcribed) and images (linked, not read).
- The pilot report.
- Buyer alerts are built but off until their WhatsApp templates are approved.
- Every column header in the agent's sheet has a note saying what the column holds (hover over it).
