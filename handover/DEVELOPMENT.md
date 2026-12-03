# Developing the purchase agent

For developers who change the agent. Updated 3 Dec 2026 (`pipeline_version` 0.108.1).

Read `HANDOVER.md` first: what the agent does, how a message goes through, and what each file holds (its section 7). This page covers how to change the agent safely.

## 1. Setting up a laptop

With Python 3.11+ and `uv`, from the code folder:

```
uv sync
cp .env.example .env        # then fill it in, and set AGENT_SENDING_ENABLED=false (below)
uv run pytest               # every test should pass
```

- **`.env`** holds the keys: OpenAI, Meta, Google, the data capture and NJT's ERP. `DEPLOYMENT.md` §2 says where each comes from. It never leaves the machine and is never committed.
  - `.env.example` is the server's: it ships `AGENT_SENDING_ENABLED=true`. On a laptop set it to `false` and leave `CAPTURE_SHIP_ENABLED` empty, so nothing is sent and nothing is uploaded. `config/njt.yaml` is the live one too (`channel.live_sending` on, `outputs.google_sheet_id` NJT's own sheet).
- **`simulate`** plays an invented trader conversation through the live code path, on a fake Meta: nothing goes to WhatsApp, but reading the messages calls OpenAI. It runs only on the fake channel: in your working copy, set `channel.provider: fake` in `config/njt.yaml` (never commit that), then run `uv run python -m purchase_agent.simulate --no-sheet`. Without `--no-sheet` it writes to the sheet in `outputs.google_sheet_id`, which is NJT's live sheet: point that at a test sheet of your own first.
- **`data/`** (gitignored) holds everything real: the database, NJT's pricing files, media, the AI's cache and the capture. Keep NJT's data on NJT's machines.
- **Never point Meta's webhook at a laptop while the server runs.** That is what `serve --quick-tunnel` with `subscriptions set --url` does (`HANDOVER.md` §3), and it would send the purchase number's messages to the laptop instead.

## 2. Rules the code must keep

They are the reason the agent can run on NJT's real number. Each is enforced in code; the tests cover pricing, never committing NJT, coverage and the sending locks.

1. **The AI reads; code decides.** The model classifies messages and extracts fields, and drafts short answers to plain questions with no numbers in them. Target prices, counters, outcomes, routing and every price in an outgoing message come from deterministic code (`njt/pricing.py`, `njt/erp_pricing.py`, `njt/decide.py`, `njt/replies.py`).
2. **Never commit NJT.**
   - No message may accept an offer, or promise a payment, a PO or a delivery.
   - Banned phrases are blocked in `njt/guardrails.py` (`guardrails.banned_phrases`).
   - A message with a price must come from a fixed template, say "subject to confirmation", and stay at or below the walk-away.
3. **Coverage is 100%.** Every inbound trader message makes at least one record, and every offer gets an Offers Log row with an outcome. When unsure, the code records the offer and hands it to a person; it never drops it.
4. **Sending is locked down.** A message goes only when all of these hold:
   - `channel.live_sending` is on (or the number is a test number);
   - the trader is ticked `agent_enabled`;
   - the kill switch is off (`AGENT_SENDING_ENABLED` and the Control tab's `sending_enabled`);
   - no buyer has the chat.
5. **Official WhatsApp only.** Meta's Cloud API; never WhatsApp Web or app automation, which can get the number banned.
6. **An unknown business rule is a setting, not a guess.** Give it a default in `config/njt.yaml` and a flag on the records it affects, and ask NJT.
7. **NJT's data stays out of the code.** No real message, trader, number or price in code, prompts, tests, docs or commit messages. Invent look-alikes. Tests read real files from `data/raw/` at runtime only.

## 3. Versions

Every record stores the `model`, the `prompt_version`, the `pipeline_version` and the `config_hash`, so any output can be traced to what made it.

- **`versions.pipeline_version`** in `config/njt.yaml`: raise it with every change that changes what the agent does. Raise the last number for a fix and the middle one for new behaviour (0.108.1 → 0.108.2, or → 0.109.0). The Control tab shows the running version.
- **`config_hash`** is computed from the whole config (`config.py`), so any setting change shows on the records with no further step. Secrets are kept out of it.
- **Prompts** live in `src/purchase_agent/njt/prompts/`, one file per version, and are never edited in place.
  - To change one, copy it to the next number (`extract_v17.md` → `extract_v18.md`), edit the copy, and point its constant at it (`njt/extract.py`, `njt/specs.py`).
  - The AI's answers are cached under `data/cache/`, keyed by the model, effort, prompt version, instructions, input and schema. So a new version is read fresh, and an old one replays from the cache for free.
- **Models** come from config (`llm.model`, `memory.model`), never from code.

## 4. Making common changes

| To change | Where | Also |
|---|---|---|
| A rule, a threshold, a switch | `config/njt.yaml`; every setting has a comment saying what it does | raise `pipeline_version`; `HANDOVER.md` §5 lists the ones that matter |
| A message the agent writes itself | `njt/replies.py` (English and Hinglish) | the same words in `reply_templates.md`; `tests/test_guardrails.py` checks every fixed text against the banned phrases |
| A WhatsApp template (requirement lists, promise reminders, alerts) | Meta must approve it first: `WHATSAPP_TEMPLATES.md` and `njt/templates.py`, word for word | `uv run python -m purchase_agent.njt.templates --submit`, then `--status` until approved; Meta sets its category (utility or marketing), which sets its price |
| What the AI is asked | a new prompt version (section 3) | check it on real messages before deploying it (there are no prompt tests); compare the records' outcomes before and after |
| Pricing | `njt/pricing.py`, `njt/pricing_extras.py` (the engine), `njt/erp_pricing.py`, `njt/erp_map.py` (the ERP) | `pricing_logic.md`; `tests/test_pricing.py` must still reproduce NJT's sheets; `ERP_PRICING_API.md` for the ERP's side |
| A sheet column | `core/sinks.py` (the writers), `njt/column_notes.py` (its header note) | the agent finds columns by name, so NJT may move them; `jobs --setup-sheet <id>` sets up a new sheet |
| Who may be messaged, and when | `njt/guardrails.py`, `njt/conversation.py` | `tests/test_guardrails.py` |

Code comments cite the decision behind a rule (DEC-…). `DECISION_LOG.md` lists every decision the code uses.

## 5. Tests

`uv run pytest` runs five files in under a minute (687 tests on 3 Dec with NJT's pricing files in `data/raw/pricing/`; without them the pricing tests skip):

| File | Checks |
|---|---|
| `tests/test_pricing.py` | the engine reproduces every price NJT's own sheets compute (it reads them from `data/raw/pricing/`, and skips without them) |
| `tests/test_outcomes.py` | outcomes and routing: which tab every kind of offer lands in |
| `tests/test_coverage.py` | every inbound message, text or attachment, makes a record |
| `tests/test_parser.py` | the exported-chat parser |
| `tests/test_guardrails.py` | never committing NJT, the send allowlist, the kill switch, takeover, the walk-away cap; the conversation end to end on the fake Meta |

Keep to these five: test what would silently corrupt results or embarrass NJT, not prompts, AI calls, config loading or small helpers. Extraction quality is measured on hand-labelled real messages, kept outside the repository with NJT's data, not by tests.

## 6. Shipping a change

1. Commit on a branch: small commits, clear messages, `pipeline_version` raised, every test passing.
2. Merge into `main` on NJT's repository. The server runs `main` exactly as it is.
3. On the server: `DEPLOYMENT.md` §7 (stop, back up, `git pull --ff-only`, `uv sync`, `uv run pytest`, start). Never edit code on the server.
4. Check the log's start lines and the Control tab's `pipeline_version`, then watch the first few chats on the sheet.

If a change goes wrong, go back to the commit that ran (`DEPLOYMENT.md` §7). The database keeps every message, offer and draft across updates.

## 7. Looking into what happened

| To see | Use |
|---|---|
| What the agent is doing now | `tail -f data/logs/serve.log` on the server: one line per message and per pass, never message text or phone numbers |
| One trader's messages, offers and outcomes | the sheet's Offers Log (filter by `trader_phone`), and `data/processed/live.db` on the server (SQLite: `messages`, `records`, `offers`, `outbox`) |
| What the agent remembers about a trader | `uv run python -m purchase_agent.njt.memory --show <number>` (read only) |
| Everything it saw and did, with every AI call in full | the data capture: hourly add-only files under `data/capture/`, uploaded to the capture bucket, and tables built from them each night (`core/capture.py`, `njt/shaping.py`) |
| Reply times, AI cost per message and per deal, a person's share | `uv run python -m purchase_agent.njt.metrics --from <date> --to <date>` |
| AI spend so far | `uv run python -m purchase_agent.core.llm` |
| The requirement lists as they would go now | `uv run python -m purchase_agent.njt.pushes --dry-run` |
