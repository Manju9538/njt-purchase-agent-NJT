# NJT Purchase Agent: handover

For whoever takes over running or changing the agent, at NJT or at Vero. What it is, how it works, where everything is, how to run it, and what is still open. Written 2 Nov 2026 for the code as committed that day (`pipeline_version` 0.35.0, 346 tests passing).

Installing and running it on a machine is in `DEPLOYMENT.md`. The rules and their reasons are in `DECISIONS.md` (DEC-001 to DEC-088); this page points to them rather than repeating them.

## 1. What it does

A WhatsApp purchase agent on NJT's purchase number (+91 76192 78001, through NJT's Infobip account). For every trader who messages the number and is switched on in the sheet, it:
1. reads each message (text, and PDF or Excel stock lists) and finds every item offered;
2. prices each item against NJT's own quotation model and checks it against what NJT needs to buy;
3. asks for whatever is missing, all in one message;
4. negotiates within NJT's limits: three counters, below target, at target, then above it;
5. records every offer in the Google Sheet as Winning, Lost or Escalated, with a reason.

It is assistive only. It never accepts an offer, never promises a payment, a purchase order or a delivery, and every price it sends is "subject to confirmation" and never above the walk-away. A buyer confirms every deal. Photos and voice notes are stored and linked, not read.

## 2. How one message goes through

1. **Infobip** sends the message to the agent's webhook through a Cloudflare tunnel (DEC-087). The webhook stores it in a few milliseconds and answers Infobip at once.
2. **Reading.** OpenAI's model (`gpt-6.1-sol`, low effort) reads the message with the chat's recent messages and the question the agent last asked (prompt `extract_v16`; stock lists `document_v6`). It returns the items and fields; it never sets a price.
3. **Normalising and pricing** (code only, DEC-019/031/033): the item's fields are cleaned (brand from a model family, laptop from a laptop line, DEC-045, DEC-080), then priced with NJT's Target-ROCE model from the master quotation sheet and the ROCE template, read from NJT's Drive (DEC-037). GST: a cash or "+ GST" price counts at × 1.09 against the GST-inclusive target (DEC-054).
4. **Demand** (DEC-030, DEC-074): the item is matched against the To Purchase tab. An offer NJT doesn't need hears "we don't need this right now" (DEC-075).
5. **Outcome and tab** (spec §9): incomplete, Winning (at or near target), above the band (counter), or a person (Escalations) for what the agent can't handle.
6. **Conversation** (`njt/conversation.py`), once the trader has been quiet for a moment:
   - missing details: all in one numbered message, each answer checked, the next message only what is left (DEC-084);
   - Grade A offers: the three checks, paint, screen and battery (DEC-027);
   - above the band: the ladder, 5% below target, at target, then 5% above, each step only after the trader came down; "our rate stays" when they didn't (DEC-083, DEC-086);
   - Winning: a recap of the offer as the agent has it, subject to confirmation (DEC-078);
   - anything it can't take further: a person, and the trader hears "Noted sir, will check and get back to you" (DEC-062).
7. **Guardrails** (`njt/guardrails.py`) check every message before it goes (section 6).
8. **The sheet** is updated within seconds; buyers approve counters there.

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
| PO deadlines from To Purchase (DEC-028) | `uv run python -m purchase_agent.njt.po_tracking` |
| Requirement pushes, preview only (off until NJT approves the templates) | `uv run python -m purchase_agent.njt.pushes --dry-run` |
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
| Approve Replies | counters waiting for a buyer's tick (every counter, until `pricing.rules_confirmed`) | buyers tick `approve`, may edit |
| Trader Questions | traders' questions the agent couldn't answer | buyers |
| Traders | who the agent may talk to: `agent_enabled`, `pilot`, `opted_in`, lot seller, auto-counter, language | NJT |
| Pushes | requirement pushes sent | read |
| Autonomy | how much the agent handled against how much went to a person | read |
| PO Tracking | PO and goods deadlines from To Purchase (DEC-028) | read |
| Control | `sending_enabled`: untick to stop all sending at once | NJT |
| Progress | the delivery timeline shared with NJT (kept by hand) | Vero |

The agent writes only to this sheet. It never writes to NJT's pricing, To Purchase or ERP sheets.

## 5. Settings that matter (`config/njt.yaml`)

Every rule is a setting, with a comment saying what it does and which decision set it.

| Setting | Now | What it does |
|---|---|---|
| `channel.live_sending` | on | off: messages go only to the test numbers in `allowed_test_recipients` |
| `channel.pilot_traders_only` | on | replies only to traders ticked `pilot` (everyone is still recorded) |
| `pricing.rules_confirmed` | off | on, once NJT signs off the pricing rules: counters within the gates may go without a tick (DEC-046) |
| `negotiation.ladder` | 0.95, 1.00, 1.05 | the three counters as a share of target (DEC-083; N10: to review with NJT) |
| `negotiation.max_holds` | 2 | "our rate stays" in a row before a person (DEC-086) |
| `decide.max_asks`, `max_ask_rounds`, `max_idle_replies` | 2, 3, 2 | when the questions stop (DEC-078, DEC-084) |
| `decide.ask_timeout_hours`, `lost_after_hours` | 12, 48 | no answer to a question, a person; no reply after a counter, Lost |
| `pricing.device_from_model` | on | a laptop line's model is a laptop, flagged (DEC-080; P38) |
| `autonomy.*` | see file | per message kind: off, suggest, approve or auto |
| `llm.model`, `llm.reasoning_effort`, `llm.store` | gpt-6.1-sol, low, on | the OpenAI model; `store` keeps calls in OpenAI's dashboard logs (S18) |
| `media.store`, `media.gdrive_folder_id` | local, none | files go to NJT's shared Drive folder once it exists (S9) |
| `pushes.enabled`, `alerts.enabled` | off | on once NJT approves their WhatsApp templates |
| `versions.pipeline_version` | 0.35.0 | on every record, with the model, prompt and config hash |

Secrets (OpenAI, Infobip, Google, the webhook password, the sending switch) live in `.env`, never in the code (`DEPLOYMENT.md` §2).

## 6. Rules that never change

These are enforced in code and covered by tests:
- **Sending is locked down:** only with `live_sending` on, only to traders with `agent_enabled`, never while the kill switch is off or a buyer has taken over the chat (a buyer's own reply pauses the agent in that chat for 12 hours).
- **Never commits NJT:** no message may accept, order, pay or promise delivery; banned phrases are blocked (`guardrails.banned_phrases`).
- **Prices come from code, never from the model:** a message with a price must be a counter or a recap, say "subject to confirmation", and stay at or below the walk-away. A lot never gets a price (DEC-026).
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
| `core/documents.py`, `core/media.py`, `core/google_files.py` | stock lists in parts; stored files; NJT's Drive files |
| `njt/extract.py`, `njt/prompts/` | what the model is asked, versioned |
| `njt/normalise.py`, `njt/vocabulary.py` | cleaning fields; brands, processors, model lines |
| `njt/pricing.py`, `njt/pricing_extras.py`, `njt/sources.py` | the Target-ROCE engine; Mac, Chromebook and graphics; NJT's files, vetted and versioned |
| `njt/demand.py`, `njt/decide.py` | To Purchase matching; outcomes and tabs |
| `njt/conversation.py`, `njt/replies.py`, `njt/guardrails.py` | the conversation; every fixed message text; the checks before sending |
| `njt/pushes.py`, `njt/alerts.py`, `njt/po_tracking.py`, `njt/plain.py` | pushes; buyer alerts; PO deadlines; the sheet's plain words |

## 8. Testing, evaluation and cost

- **Tests** (`uv run pytest`, five files, 346 tests): pricing against NJT's own sheets, outcomes, coverage, the chat-export parser, and the conversation and guardrails. Each fix from the live tests came with a test that failed first.
- **Evaluation** (`eval/run_eval.py`): extraction scored against hand-labelled real messages, a dev set of 329 for tuning and holdouts scored once each. The latest dev run (`extract_v16`, 28 Oct, `docs/reports/eval_dev_sol_low_v16.md`): items 272/272, prices 264/265, outcomes 272/272, intents 267/285; escalations 23% of items against the spec's 15% target. One run costs about $1.80.
- **Cost:** about $5 of OpenAI per 1,000 trader messages ($0.02–0.04 for a negotiated offer of about 10 messages); WhatsApp's own charges are separate. `uv run python -m purchase_agent.core.llm` shows spend so far.

## 9. Where the records are

| File | Holds |
|---|---|
| `docs/BUILD_SPEC.md` | what was agreed to build, and why |
| `docs/DECISIONS.md` | every decision, its reason and who agreed it |
| `docs/questions.md` | open questions for NJT, each with the default the agent uses meanwhile |
| `docs/STATUS.md` | what was tested and fixed, run by run |
| `docs/reply_templates.md` | every message the agent can send, in English and Hinglish |
| `docs/PRICING_NOTES.md`, `docs/pricing_logic.md` | how NJT's pricing works and how the engine reproduces it |
| `docs/DEPLOYMENT.md` | installing, running, updating, troubleshooting |
| `docs/WHATSAPP_TEMPLATES.md` | the templates Meta must approve (pushes, alerts) |

## 10. What is open

**Planned (the Progress tab):**
- Lot files: every stock list processed and priced into a Lots Quote tab for NJT's buyers, with a link to the file on the shared Drive (5 Nov).
- Cross-checking a trader's specs on the web, as a flag for the buyer (7 Nov).

**Later or to discuss with NJT:**
- Finish the flow before handing over (DEC-085: design agreed, parked for phase 2).
- Group chats, voice notes and images.
- The pilot report (spec §16), not built yet.

**Waiting on NJT:**
- A Cloudflare account and domain for the permanent tunnel, and whether trader messages may pass through Cloudflare (S20).
- The number's inbound setting in Infobip, and who sends templates from it (S19).
- The shared Drive folder (S9).
- The 3–5 pilot traders, opted in on the Traders tab.
- Approval of the WhatsApp templates (S7).
- Sign-off of the pricing rules (`rules_confirmed`), the ladder's steps (N10), the laptop rule (P38) and the not-needed reply (D4).

## 11. Who owns what

| Who | Owns |
|---|---|
| NJT's owner of the agent | the switches (`live_sending`, `rules_confirmed`, the kill switch), the accounts and keys, the machine |
| NJT's buyers | the Traders tab, approvals, Escalations, Trader Questions, confirming Winning offers |
| Vero, during the pilot | fixes, updates and the pilot report |
