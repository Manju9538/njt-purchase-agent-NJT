# CLAUDE.md — NJT Purchase Agent

Week 1 spec (read before any work): @docs/WEEK1_SPEC.md

The human labelling guide for the gold test set is `docs/GOLD_SET_GUIDE.md`. Read it when building the gold-set and eval tooling (M4–M5).

---

## What this is

**NJT (NewJaisa)** is a Bangalore company that buys used laptops in bulk from traders, refurbishes them and sells them.

Buying happens on **WhatsApp**:
1. Traders post stock offers: brand, model, CPU, RAM/storage, condition, quantity, price.
2. NJT's buyers decide whether to buy and at what price, using an internal **pricing sheet** and what NJT currently needs (**demand**).
3. They negotiate and record deals by hand.

This repo builds an **AI purchase agent** that:
- reads trader offers
- prices each one against NJT's sheet and demand
- suggests a response
- records **every** offer with an outcome

**The agent is assistive only.** It never commits NJT to a purchase or a price. An authorised NJT person confirms every commitment.

## Current phase: week 1

This is an offline pipeline over **exported WhatsApp chats**. There is no live WhatsApp connection, and no messages are sent to anyone. The full scope, milestones and acceptance criteria are in `docs/WEEK1_SPEC.md`.

---

## Hard rules

1. **Never send a WhatsApp message to a real trader or NJT number.** The only exception is the week-1 stretch milestone: Meta's test number, sending only to Vishal's own phone.
2. **Never connect to or automate a live WhatsApp account or session.** That includes WhatsApp Web automation and unofficial libraries such as whatsapp-web.js or Baileys. Input is exported chat files only now, and the official WhatsApp Cloud API later.
3. **NJT data is confidential.** That covers chats, trader names and phone numbers, prices and the pricing sheet.
   - Raw data lives in `data/raw/` and the gold set in `gold/`. Both are gitignored, never committed, never copied elsewhere.
   - Don't print whole files or long stretches of raw chat to the terminal. Inspect with scripts (counts, distributions, samples of at most 10 messages).
   - Never paste real messages or pricing-sheet values into test code, prompt examples, docs or commit messages. Invent look-alike examples instead. (The pricing test reads the sheet from `data/raw/` at runtime; it doesn't copy values.)
4. **Prices come from deterministic code** built from NJT's pricing sheet. The LLM only classifies messages and extracts fields. It never decides a target price, a tolerance or an outcome.
5. **Coverage is 100%.** Every inbound trader message must produce at least one output record. When unsure, record `needs_human`; never drop a message silently.
6. **Git is local only.** Never push, add remotes or force-push. Make small commits with clear messages.
7. **Ask before adding any dependency** not listed under Stack.
8. **Don't invent business rules.** When an NJT rule is unclear (pricing quirks, GST, grades, tolerance), add the question to `docs/questions.md`, apply the default stated in the spec, and flag affected records.

---

## Stack

- Python 3.11+, managed with `uv`
- pydantic v2 for every schema
- pytest
- openpyxl, to read the pricing sheet **including formulas**, not just cached values
- anthropic SDK for LLM calls
- gspread for Google Sheets output (M6)
- FastAPI + uvicorn, only for the stretch webhook (M7)
- SQLite (stdlib `sqlite3`) for messages and records; CSV export

LLM:
- All calls go through a small provider interface in `core/llm.py`.
- The model name comes from config, never hardcoded.
- Start with `claude-sonnet-5-5` to set the quality baseline. Once the eval exists, test `claude-haiku-4-5-20251001` for cost.
- Use tool use with a JSON schema for structured output, then validate with pydantic. Temperature 0.
- Cache every response under `data/cache/`, keyed by hash(model + prompt_version + input).
- Log input/output tokens and estimated cost per run.

No agent frameworks in week 1. Prefer plain, boring code.

---

## Testing: keep it minimal

Test only the things that would silently corrupt results. Week 1 has **four test files, no more** unless Vishal agrees:

| File | What it checks |
|---|---|
| `tests/test_pricing.py` | One data-driven test: the engine reproduces every priced example in NJT's sheet, read from `data/raw/` at runtime. Skips if the sheet is absent. |
| `tests/test_outcomes.py` | One table-driven test of the §6 outcome rules |
| `tests/test_coverage.py` | Every in-scope message produces at least one record |
| `tests/test_parser.py` | A few synthetic lines for each export format actually found |

Do **not**:
- write tests for LLM prompts or calls, config loading, sinks, the webhook, CLI wrappers or small helpers
- create throwaway test scripts or one-off check files in the repo
- run the test suite after every small edit; run it after major changes and before reporting a milestone

Extraction quality is measured by the **eval** (`eval/run_eval.py`), not by unit tests.

---

## Layout

```
purchase-agent/
  CLAUDE.md
  pyproject.toml
  .env.example              # ANTHROPIC_API_KEY, GOOGLE_SA_JSON, META_* (stretch)
  .gitignore                # data/, gold/, .env, cache
  config/
    njt.yaml                # starter provided: model, tolerance, price range, NJT senders, outputs, eval
  .claude/settings.json     # guardrails: no git push, no reading .env, data/raw or gold via the Read tool. Don't edit.
  src/purchase_agent/
    core/                   # client-agnostic: no NJT names, rules or data in here
      whatsapp_export.py    # parser for exported chats
      llm.py                # provider interface, caching, cost logging
      store.py              # SQLite access
      sinks.py              # CSV + Google Sheets writers
    njt/                    # NJT-specific
      vocabulary.py         # brands, model families, grade terms from the pricing sheet
      prompts/              # extraction prompt files, each with a prompt_version
      extract.py            # classify + extract, calls core/llm
      normalise.py          # units, "17.5k" → 17500, 8/256 → RAM/storage, validation flags
      pricing.py            # deterministic engine reproducing the pricing sheet
      demand.py             # demand matching
      decide.py             # outcome rules
    pipeline.py             # end-to-end run
    profile.py              # message profile report
    webhook/app.py          # stretch (M7) only
  eval/
    make_gold_template.py
    run_eval.py
  tests/                    # the four test files only (see Testing)
  docs/
    WEEK1_SPEC.md
    GOLD_SET_GUIDE.md
    pricing_logic.md        # you write this in M2; Vishal reviews it
    questions.md            # open questions for NJT
    reports/                # profile and eval reports (aggregates only, no raw messages)
  data/                     # gitignored: raw/, processed/, cache/, out/
  gold/                     # gitignored
```

## Commands (create these as you build)

```
uv run pytest
uv run python -m purchase_agent.core.whatsapp_export data/raw/chats --db data/processed/njt.db
uv run python -m purchase_agent.profile --db data/processed/njt.db
uv run python -m purchase_agent.pipeline --db data/processed/njt.db --out data/out/records.csv
uv run python -m eval.make_gold_template --db data/processed/njt.db --n 60
uv run python -m eval.run_eval --split dev        # or holdout, only at the end of week 1
```

---

## Working style

- **Before each milestone:** restate the plan in 3–5 lines and list any assumptions.
- **After each milestone:**
  - what changed
  - how to run it
  - test and eval numbers
  - new entries in `docs/questions.md`
- **Stop and wait for review** where the spec marks ⏸.
- **Prompts are versioned:** every output record stores `model`, `prompt_version` and `pipeline_version`.
- **Reports are aggregates only:**
  - files in `docs/reports/` contain counts, rates and pseudonymised short examples
  - no trader names, no phone numbers, no real message text longer than a few words

## Glossary

- **Offer item:** one distinct thing a trader offers: model + config + price (+ qty). One message can contain many.
- **Target price:** what NJT's pricing sheet says NJT should pay for a config.
- **Tolerance / band:** how far above target an offer can be and still be negotiable (default 5%).
- **Demand:** what NJT currently needs to buy (models/generations/quantities).
- **Grade:** condition class of a unit (e.g. A/B/C/D) as stated by the trader.
- **Lot price:** one price for a whole batch, not per unit.
- **"17.5" / "17.5k":** trade shorthand for ₹17,500 per unit.