# njt-purchase-agent

WhatsApp purchase agent for NJT (NewJaisa). This README is for humans. Claude Code reads `CLAUDE.md` and `docs/BUILD_SPEC.md`.

**Start with `docs/HANDOVER.md`** (what the agent does, how to run it, what is open) and `docs/DEPLOYMENT.md` (installing and running it). The notes below are the first-session setup from 6 Oct, kept as a record.

## Before the first Claude Code session (Vishal)

1. Install Python 3.11+, `uv` and Claude Code. Unzip, `cd` in and run `git init`. Check that the hidden `.claude/settings.json` came through: `ls -a .claude`.
2. Download NJT's pricing sheet copy as **.xlsx** into `data/raw/pricing/`.
   - Don't edit NJT's copy.
   - Optional but valuable: in a private copy of the sheet, fill 15–20 varied configs in the Proposal Form and download that too. More rows means more test cases (see `docs/PRICING_NOTES.md` §3).
3. `cp .env.example .env` and add `OPENAI_API_KEY`. It's needed from milestone A5. Check that your OpenAI organisation's data controls are acceptable for NJT data.
4. In `config/njt.yaml` → `llm`, set `model` (a current OpenAI model that supports structured outputs and PDF input) and fill the token prices, so the cost reports aren't blank.
5. **Make a test export** (needed for A5, and it involves no NJT data):
   - Make a WhatsApp group with Alakh.
   - Post 15–20 invented offers in trader style: multi-item lists, Hinglish, a price revision, "same in 16gb", a photo, a PDF.
   - Export it from your phone "with media" into `data/raw/chats_test/`.

## Before milestone A4

- Create a Google service account and download its JSON key. Put the key's path in `GOOGLE_SA_JSON` in `.env`.
- Make a **Vero test** Google Sheet, share it with the service account email, and put its id in `outputs.google_sheet_id`.

## Before milestone B1

- Create a Meta developer app with the WhatsApp product on **your own** account. It gives you a free test number.
- Add your phone (and Alakh's) as recipients, and put the numbers in `channel.allowed_test_recipients`.
- Fill the `META_*` values in `.env`.
- Install a tunnel (cloudflared or ngrok) so Meta can reach your local webhook.

## When NJT's inputs arrive

| Input | Where it goes |
|---|---|
| Chat exports (receive them privately, not in a group) | `data/raw/chats/` |
| NJT staff names | `senders.njt_senders` |
| Lot files | `data/raw/lots/` |
| Answers | record in `docs/questions.md`, then flip the switch in `config/njt.yaml` |
| Access to the master sheet / To Purchase | share with the service account; milestone C2 |

## First prompt for Claude Code

> Read CLAUDE.md and docs/BUILD_SPEC.md. In two lines, say what you'll build first and which inputs are missing. Then build A1 (minimal) and A2, and stop with the pricing test results.

## Where Claude Code stops for you (⏸)

- **A2:** the pricing engine's test results and the one-page `docs/pricing_logic.md`. Pricing is the one place a silent mistake costs NJT money.

Before you turn on live sending, review `docs/reply_templates.md`. It doesn't block the build; sending stays limited to test numbers until you switch it.

## Switches only you flip

- `channel.live_sending`: pilot only
- `outputs.google_sheet_id`: from the Vero test sheet to NJT's sheet
- `pricing.rules_confirmed`: once NJT has answered the pricing questions
- `AGENT_SENDING_ENABLED` in `.env`, and the Control tab cell: the kill switch
