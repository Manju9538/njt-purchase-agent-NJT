# CLAUDE.md — NJT Purchase Agent

Build spec (read before any work): @docs/BUILD_SPEC.md

**You (Claude Code) build this. The agent itself calls the OpenAI API at runtime.** Never call Anthropic's API from the agent's code.

Read these when the milestone calls for them:
- `docs/PRICING_NOTES.md`: what we already know about NJT's pricing sheet (milestone A2)
- `docs/GOLD_SET_GUIDE.md`: how humans label the test set (A5, C1)
- `docs/WHATSAPP_TEMPLATES.md`: message template drafts for pushes and follow-ups (B3)
- `docs/questions.md`: open questions for NJT. Keep it current; it is how unknowns reach the client.

---

## What this is

**NJT (NewJaisa)** is a Bangalore company that buys used laptops in bulk from traders, refurbishes them and sells them.

How buying works today:
1. NJT knows what it needs. Some needs are B2B orders for specific models; others are stock replenishment by brand and processor ("any of these processors, 50 units").
2. NJT's buyers send these requirements to traders on WhatsApp and chase them for replies.
3. Traders reply with offers. These are mostly short Hinglish text ("5490 i5 8th 8/256 60pcs 17.5 +gst"), sometimes PDF or Excel stock lists, sometimes photos.
4. Buyers price each offer by hand against NJT's pricing sheet (the "Price Finder"), negotiate, and track deals by hand.

**Why NJT wants an agent:** NJT promises customers delivery in about 14 days, so purchases have to close within days. Pricing every offer by hand, across many traders and messy formats, is slow and inconsistent, and offers get missed or never recorded.

**What this repo builds**, an AI purchase agent that:
1. Pushes NJT's open requirements to opted-in traders, and follows up once.
2. Reads every inbound trader message: text, and PDF stock lists.
3. Extracts each offered item, prices it against NJT's sheet, and matches it to a requirement.
4. Replies within guardrails: asks for missing details, counters at the target price, and answers what traders ask where it can (the requirement list, a request for their best price); the rest goes to a person. A counter goes on its own only when every gate in `autonomy.auto_counter` holds, otherwise after a buyer's approval (DEC-046). A counter never commits NJT: it is always "subject to confirmation" and never above the walk-away.
5. Records every offer in NJT's sheet with an outcome: **Winning**, **Lost** or **Escalated**.
6. Produces a pilot report.

Photos and voice notes are stored and linked in the sheet, never processed.

**The agent is assistive only.** It never commits NJT to a purchase, a price, a payment or a delivery. A buyer can take over any chat at any time, and the agent steps back.

## How success is judged

1. **Acceptance test (contract).** During UAT, 100% of trader offers received through the agreed channel must land in the agreed sheet, each with a clear outcome. That includes offers where no negotiation happened, and offers near the target where negotiation wasn't completed. This is the coverage invariant (Hard rule 7). Build and protect this path first.
2. **Pilot.** In weeks 3–4 after kickoff, with 3–5 traders on NJT's real number, followed by a pilot report.
3. **Correct prices.** Every target price must reproduce NJT's sheet exactly.

Everything else matters, but comes after these three.

## Why it's built this way

- **The LLM reads; code decides.**
  - The LLM's jobs are classifying messages, extracting fields, and drafting short replies to traders' plain questions (DEC-046). A drafted reply carries no number of any kind and nothing that commits NJT; code checks it, and a buyer approves it while `autonomy.llm_reply` is `approve`.
  - Target prices, tolerances, outcomes, routing, and every price that appears in an outgoing message come from deterministic code built from NJT's sheet.
  - Why: prices must be auditable and reproducible, a wrong price costs NJT real money, and the agent must stay assistive.
- **Coverage before cleverness.** A dropped message fails the acceptance test. When unsure, record `needs_human` and escalate. Never drop silently.
- **Unknown business rules become config switches, not guesses.** NJT hasn't answered several pricing and negotiation questions yet. Each unknown gets:
  - a config value with a default
  - a flag on every affected record
  - an entry in `docs/questions.md`

  When NJT answers, we flip a switch rather than rewrite code.
- **The channel sits behind an adapter.**
  - Development uses Meta's free WhatsApp test number on Vishal's own developer account.
  - The pilot uses NJT's new purchase number through a WhatsApp partner (a BSP) with "coexistence". Buyers keep the number in the WhatsApp Business app on a phone and can reply themselves at any time; the agent sees their replies as "echo" events.
  - Only the adapter differs between the two.
- **Official WhatsApp API only.** Unofficial automation (WhatsApp Web scripts, Baileys and similar libraries) can get NJT's trading number banned.
- **`core/` vs `njt/`.**
  - `core/` is client-agnostic and reusable.
  - Anything with NJT names, rules, prompts or data lives in `njt/` or `config/`.
- **Measure extraction on real messages.** Extraction quality comes from a hand-labelled gold set and an eval script, not from unit tests.

---

## Hard rules

1. **Sending is locked down.**
   - Never send a WhatsApp message to anyone outside `channel.allowed_test_recipients` unless `channel.live_sending` is `true`. Only Vishal sets that, for the pilot.
   - Even with live sending on, send only to traders whose `agent_enabled` is true in the Traders tab, and only if the kill switch is off.
   - Templates (pushes and follow-ups) go only to traders with `opted_in` true.
2. **Official channels only.** Never connect to or automate a WhatsApp app or WhatsApp Web session. Inputs are:
   - exported chat files
   - the official WhatsApp Cloud API, directly or through a partner
3. **Never commit NJT.**
   - No message from the agent may accept an offer, promise payment, confirm a purchase order, or agree a delivery.
   - Any outgoing message that contains a price must come from an approved deterministic reply template, must carry the "subject to confirmation" wording, and must not exceed the walk-away price.
   - The LLM never writes outgoing price text. A reply it drafts may hold no digits or number words (DEC-046).
   - This is enforced in code (`njt/guardrails.py`) and tested.
4. **Read-only on NJT systems.**
   - Never write to NJT's pricing, demand or ERP sheets.
   - The only sheet the agent writes to is the configured output sheet. That is a Vero test sheet until Vishal switches it to NJT's.
5. **NJT data is confidential.** This covers chats, trader names and numbers, prices, the pricing sheet and media files.
   - Raw data lives in `data/` and the gold set in `gold/`. Both are gitignored, never committed and never copied elsewhere.
   - Don't print whole files or long stretches of chat to the terminal. Inspect data with scripts: counts, distributions, and samples of at most 10 messages.
   - Never paste real messages, trader details or pricing-sheet values into code, prompts, tests, docs or commit messages. Invent look-alikes instead. Tests read real data from `data/raw/` at runtime only.
   - Reports in `docs/reports/` contain aggregates and pseudonymised short examples only.
6. **Prices come from deterministic code** (see "Why it's built this way").
7. **Coverage is 100%.**
   - Every inbound trader message, text or attachment, produces at least one record.
   - Every offer item lands in the Offers Log with an outcome.
8. **Git is local only.** Never push, add remotes or force-push. Make small commits with clear messages.
9. **Ask before adding any dependency** not listed under Stack.
10. **Don't invent business rules.** When an NJT rule is unclear:
    - add it to `docs/questions.md`
    - apply the default in the spec or config
    - flag the affected records
11. **Stop and wait for Vishal's review** where the spec marks ⏸.

---

## Stack

- Python 3.11+, managed with `uv`
- pydantic v2 for every schema; pydantic-settings for config and `.env`
- pytest
- openpyxl: reads the pricing sheet including formulas, cached values and cell comments, and reads Excel stock lists
- openai SDK for all runtime LLM calls, including PDFs (OpenAI models accept PDFs as file inputs, reading text and page images)
- gspread + google-auth for Google Sheets: reading NJT sources later, writing the output sheet
- FastAPI + uvicorn for the webhook
- httpx for WhatsApp Cloud API calls
- SQLite (stdlib `sqlite3`) for messages, offers and the outbox; CSV export
- pypdf, only for page counts and splitting large PDFs

LLM (OpenAI):
- All calls go through `core/llm.py`, a thin provider interface, so the provider can change without touching `njt/`.
- Model names come from config, never hardcoded. Vishal sets `llm.model`. Once the eval exists, compare a cheaper model for cost.
- Use the Responses API with structured outputs (JSON schema) and validate every result with pydantic.
- Some OpenAI models reject `temperature`. Send it only if the config sets it and the model accepts it.
- Check the current SDK syntax in OpenAI's official docs before writing the client. Don't rely on memory.
- Cache every response under `data/cache/`, keyed by hash(model + prompt_version + input).
- Log tokens and estimated cost per call. Log WhatsApp template sends with their category, for cost.

No agent frameworks and no task queues. Background work (follow-ups, approval polling, retries) runs as plain CLI commands on a timer. Prefer plain, boring code.

---

## Testing: keep it minimal

Test only what would silently corrupt results or embarrass NJT. **Five test files, no more**, unless Vishal agrees:

| File | What it checks |
|---|---|
| `tests/test_pricing.py` | Data-driven: the engine reproduces every sheet-computed price available in `data/raw/pricing/`, read at runtime. Skips if the sheet is absent. |
| `tests/test_outcomes.py` | One table-driven test of the outcome and routing rules (spec §9) |
| `tests/test_coverage.py` | Every in-scope inbound message, text or attachment, produces at least one record |
| `tests/test_parser.py` | A few synthetic lines for each export format actually found |
| `tests/test_guardrails.py` | Never-commit check, send allowlist, kill switch, takeover pause, walk-away cap |

Do **not**:
- test prompts or LLM calls, config loading, sinks, the webhook plumbing, CLI wrappers or small helpers
- create throwaway test scripts or one-off check files in the repo
- run the suite after every small edit. Run it after major changes and before reporting a milestone.

Extraction quality is measured by the eval (`eval/run_eval.py`), not by tests.

---

## Layout

```
purchase-agent/
  CLAUDE.md  README.md  pyproject.toml  .env.example  .gitignore
  .claude/settings.json         # guardrails. Don't edit.
  config/njt.yaml               # all NJT rules, thresholds and switches
  src/purchase_agent/
    core/                       # client-agnostic: no NJT names, rules or data
      whatsapp_export.py        # parser for exported chats
      llm.py                    # OpenAI provider behind a thin interface; caching, cost logging
      store.py                  # SQLite access
      sinks.py                  # CSV + Google Sheets writers
      channel/
        base.py                 # ChannelAdapter interface
        meta_cloud.py           # Meta Cloud API (test number now, direct later)
        bsp.py                  # partner adapter for coexistence (finished in C3)
      media.py                  # download on receipt, store, return a link
      documents.py              # PDF/Excel → table text or page chunks
      conversation.py           # generic per-chat state machine and outbox
    njt/
      vocabulary.py             # brands, CPUs, RAM/storage labels, demand↔price mapping
      prompts/                  # versioned extraction prompts
      extract.py                # classify + extract (calls core/llm)
      normalise.py              # "17.5k" → 17500, "8/256" → RAM/storage, flags
      pricing.py                # deterministic engine reproducing the sheet
      demand.py                 # requirement matching
      decide.py                 # outcome rules + tab routing
      replies.py                # deterministic reply templates
      guardrails.py             # never-commit, allowlist, kill switch, walk-away
      pushes.py                 # requirement pushes + follow-ups
      pilot_report.py
    pipeline.py                 # offline run over exported chats
    profile.py                  # message profile report
    webhook/app.py              # live inbound
    jobs.py                     # timer jobs: follow-ups, approvals, retries
  eval/
    make_gold_template.py
    run_eval.py
    synthetic/                  # invented messages in NJT's style (committed)
  tests/                        # the five test files only
  docs/
    BUILD_SPEC.md  PRICING_NOTES.md  GOLD_SET_GUIDE.md  WHATSAPP_TEMPLATES.md
    pricing_logic.md            # one page, written in A2 after the engine passes its test
    reply_templates.md          # drafted in B2; Vishal reviews before live sending
    questions.md                # open questions for NJT
    reports/                    # aggregates only
  data/                         # gitignored: raw/, processed/, cache/, media/, out/
  gold/                         # gitignored
```

## Commands (create these as you build)

```
uv run pytest
uv run python -m purchase_agent.core.whatsapp_export data/raw/chats --db data/processed/njt.db
uv run python -m purchase_agent.profile --db data/processed/njt.db
uv run python -m purchase_agent.pipeline --db data/processed/njt.db --out data/out/records.csv
uv run python -m eval.make_gold_template --db data/processed/njt.db --n 60
uv run python -m eval.run_eval --split dev        # holdout only once, at C1's end
uv run python -m purchase_agent.core.llm          # LLM spend so far, from the usage log
uv run python -m purchase_agent.serve             # NJT's machine: the webhook, and the jobs on each message and every 30 s (DEC-057, DEC-059)
uv run python -m purchase_agent.webhook.subscriptions list   # our Infobip webhooks (set --url / remove)
uv run python -m purchase_agent.njt.po_tracking   # PO deadlines (DEC-028): counts by status
uv run uvicorn purchase_agent.webhook.app:app --port 8000
uv run python -m purchase_agent.jobs --once       # follow-ups, approvals, retries
uv run python -m purchase_agent.jobs --setup-sheet <sheet id>   # set up every tab of a new output sheet
uv run python -m purchase_agent.njt.pushes --dry-run
uv run python -m purchase_agent.njt.pilot_report --from 2026-10-20 --to 2026-11-02
```

---

## Working style: implement fast, keep it small

- **Don't spend time planning or scaffolding.** State the plan concisely, then write the code.
- **Scaffold only what the current milestone uses.** No empty modules, placeholder classes or speculative abstractions. The Layout section shows where things go when they're needed; it is not a list to create up front.
- **Prefer working code over docs.** Write only the docs the spec asks for, and keep them short.
- **Report each milestone concisely:**
  - what works
  - how to run it
  - test or eval numbers
  - new questions added
- **Stop at every ⏸** and wait for review. Otherwise keep going to the next milestone.
- **Version everything that shapes output.** Every record stores `model`, `prompt_version`, `pipeline_version` and `config_hash`.
- **When the spec and reality disagree** (real data, API behaviour), follow reality, note the difference in the milestone report, and propose a spec change.
- **Check external APIs against the official docs** before building on them. WhatsApp, OpenAI and Google APIs change; the spec notes which facts to re-verify.


## Project memory

The repo is the durable memory. Conversation is context, not the source of truth.

| File | Holds | Who updates it |
|---|---|---|
| `docs/BUILD_SPEC.md` | Intent: scope, design, milestones | Vishal. You propose changes; you don't edit it on your own. |
| `docs/DECISIONS.md` | Decisions, why, agreement status, supersession | Add an entry only when Vishal states a decision in the session. Otherwise mark it Proposed. |
| `docs/questions.md` | Open questions for NJT, with defaults | You add; Vishal records answers |
| `docs/STATUS.md` | Current phase, verified progress, blockers, next action | You, at each milestone end. About one screen. |

Rules:
- **Intent vs reality.** The spec states intent; code and test runs show what exists. When they disagree, note it in STATUS and propose a spec change. Don't silently change either side.
- **Label claims:** Agreed / Proposed / Assumption / Unknown. "Verified" needs evidence: a commit plus a test or eval result.
- **Snapshots.** Files pasted from chat are snapshots. The repo is canonical; reconcile before applying.
- **Keep it light.** No reports beyond STATUS and the milestone summary.

## Glossary

- **Requirement:** something NJT needs to buy. B2B rows name a specific model; replenishment rows name a brand, a list of acceptable processors, a quantity and possibly a price band.
- **Offer item:** one distinct thing a trader offers: model + config + price (+ qty). One message or PDF can contain many.
- **Price Finder / target price:** NJT's sheet computes a target cash price for a config, separately for Grade A and As Is.
- **Condition:** Grade A, Import or As Is, as stated by the trader. It changes the target price.
- **GST terms:** "+gst" (GST charged on top, on a bill), "incl gst" (price includes GST), "cash" (no GST bill). How these compare with the sheet's cash price is an open question.
- **Tolerance / band:** how far above target an offer can be and still count as Winning (default 5%).
- **Walk-away:** the highest price the agent may ever put in a message (default: target × (1 + tolerance)).
- **Winning / Lost / Escalated:** the three outcome tabs in NJT's sheet. Winning means within band and awaiting a buyer's confirmation, never "bought".
- **Push:** a business-initiated template message sending requirements to a trader.
- **24-hour window:** free-form replies are only allowed within 24 hours of the trader's last message. Outside it, only approved templates can be sent.
- **Coexistence:** the same number used in the WhatsApp Business app and the Cloud API at once.
- **Echo:** a webhook event for a message a buyer sent from the Business app. It triggers takeover.
- **Takeover:** the agent pauses in a chat because a human is handling it.
- **Kill switch:** a global flag that stops all sending immediately.
- **Lot price:** one price for a whole batch, not per unit.
- **"17.5" / "17.5k":** trade shorthand for ₹17,500 per unit.
