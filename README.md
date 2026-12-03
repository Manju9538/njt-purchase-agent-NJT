# NJT Purchase Agent

A WhatsApp purchase agent for NJT (NewJaisa). It reads traders' offers on NJT's purchase number (text, and stock lists sent as files or pictures), prices them with NJT's ERP (through a pricing API inside it) and NJT's quotation model for what the ERP can't price, asks for missing details, negotiates within NJT's limits, quotes stock lists as lots for the buyers, and records every offer in the Google Sheet. It remembers what each trader told us and follows up on what they promised, and sends NJT's requirements to each trader at most once in 3 days, at their hour, only what is relevant to them. It never commits NJT to a purchase, a price, a payment or a delivery: a buyer confirms every deal, and approves every lot's offer before it goes.

It runs on NJT's AWS server as the systemd service `njt-purchase-agent`, behind nginx at `https://13-203-52-185.sslip.io/purchase-agent/` (the server's address; Meta's webhook is `https://13-203-52-185.sslip.io/purchase-agent/webhooks/meta`).

## Start here

- `docs/HANDOVER.md`: what the agent does, how a message goes through, how to run it, the sheet, the settings and the code
- `docs/DEPLOYMENT.md`: the server, installing, updating and troubleshooting
- `docs/reply_templates.md`: every message it may send
- `docs/pricing_logic.md`: how target prices are worked out, for offers and lots
- `docs/WHATSAPP_TEMPLATES.md`: the templates Meta must approve

## Quick start (development)

From the code folder, with `uv` installed (`DEPLOYMENT.md` §3, §9):

```
uv sync
cp .env.example .env
uv run pytest
uv run python -m purchase_agent.simulate
```

Fill in `.env` first: reading messages calls OpenAI, even on the fake Meta (`DEPLOYMENT.md` §2). `data/` and `.env` hold NJT's data and keys: they stay on the machine and are never committed.
