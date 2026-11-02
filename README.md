# NJT Purchase Agent

A WhatsApp purchase agent for NJT (NewJaisa). It reads traders' offers on NJT's purchase number, prices them against NJT's quotation model, asks for missing details, negotiates within NJT's limits, and records every offer in the Google Sheet. It never commits NJT to a purchase, a price, a payment or a delivery: a buyer confirms every deal.

## Start here

- `docs/HANDOVER.md`: what the agent does, how a message goes through, how to run it, the sheet, the settings and the code
- `docs/DEPLOYMENT.md`: installing and running it on a machine
- `docs/reply_templates.md`: every message it may send
- `docs/pricing_logic.md`: how target prices are worked out
- `docs/WHATSAPP_TEMPLATES.md`: the templates Meta must approve

## Quick start

From the code folder, with Python 3.11+ and `uv` installed (`DEPLOYMENT.md` §3):

```
uv sync
copy .env.example .env
uv run pytest
uv run python -m purchase_agent.serve --log data/logs/serve.log --quick-tunnel
```

Fill in `.env` before starting (`DEPLOYMENT.md` §2). `data/` and `.env` hold NJT's data and keys: they stay on the machine and are never committed.
