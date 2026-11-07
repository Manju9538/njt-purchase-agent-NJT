# Deploying and running the NJT Purchase Agent

For whoever at NJT will run the agent on NJT's own machine. Updated 2 Nov 2026 for the code as committed that day (`pipeline_version` 0.35.0). The agent runs on Windows today; Linux and macOS notes are given where the steps differ.

## 1. What runs where

- **One process on one machine.** `uv run python -m purchase_agent.serve` runs two things together:
  - the webhook, which receives WhatsApp messages and delivery reports from Infobip;
  - the jobs, which read each message, price it, reply, and write the Google Sheet.
- **A tunnel** (Cloudflare Tunnel) gives Infobip a public HTTPS address for the machine's port 8000. Nothing else on the machine is exposed. Cloudflare's network handles the HTTPS, so webhook contents pass through Cloudflare in the clear.
- **Outside services:**
  - OpenAI reads each message;
  - Google Sheets and Drive hold the agent sheet, NJT's pricing files, the To Purchase sheet, and the folder for photos and PDFs;
  - Infobip sends and receives WhatsApp.
- **Keep the machine on, awake and online.**
  - If it is off, nothing is lost, but nothing is answered either.
  - Infobip resends what it couldn't deliver after 1, 3, 8, 18 … minutes, for up to 41.5 hours.
  - Turn off sleep in the power settings.

## 2. Accounts and keys

| What | Where it comes from | Where it goes |
|---|---|---|
| OpenAI API key, on an account NJT pays for | platform.openai.com | `.env`: `OPENAI_API_KEY` |
| Infobip API key that may send WhatsApp messages and manage subscriptions (`subscriptions:manage`) | NJT's Infobip account | `.env`: `INFOBIP_API_KEY` |
| A Google service account and its JSON key | Google Cloud console: create a project, a service account, then a key (JSON). Enable the Google Sheets API and the Google Drive API | the JSON file stays outside the code folder; its path goes in `.env`: `GOOGLE_SA_JSON` |
| A webhook password: a long random string you make up | you | `.env`: `WEBHOOK_SECRET` |
| The developers' log token (optional): lets the agent send its log of what it does to the developers' Axiom account (`telemetry` in config): message and reply text, trader names and what the agent did; phone numbers and email addresses are removed first. Without it nothing is sent | the developers | `.env`: `TELEMETRY_TOKEN` |
| A Cloudflare account, with a domain added to it (Cloudflare: "Before you publish an application through your tunnel, you must add a website to Cloudflare") | dash.cloudflare.com | the tunnel and its public address (section 5) |

Share these with the service account's email (it ends in `iam.gserviceaccount.com`):

| What | Access |
|---|---|
| The agent sheet ("NJT Purchase Agent", or a copy NJT owns) | Editor |
| The master quotation sheet, the ROCE quotation template, and the To Purchase sheet | Viewer |
| The shared-drive folder for photos and PDFs | Content manager |
| NJ Quotations, where each lot's quotation workbook is filed | Content manager (it must sit in a shared drive: a service account can't own files in a person's My Drive) |

The service account used during the pilot has this access. NJT's own service account needs the same, and the pilot's one can then be removed.

## 3. Install

1. **Python 3.11 or later** from python.org.
2. **uv**, which installs the right packages:
   - Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` (or `winget install --id=astral-sh.uv -e`);
   - macOS and Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
3. **The code.** Clone the repository into a folder, for example `C:\njt-purchase-agent`, and open a terminal there.
4. Run `uv sync`. This installs exactly the package versions in `uv.lock`.
5. **The secrets.** Copy `.env.example` to `.env` and fill in the five values from section 2. Set `AGENT_SENDING_ENABLED=true` only when the agent should send.
6. **Check the install:** `uv run pytest`. Every test should pass. The pricing tests read NJT's pricing files from `data/raw/pricing/` and are skipped if those files are absent.

`data/` (messages, records, cached files) and `.env` never leave this machine and are never copied into the code. The pilot's history is handed over separately, if NJT wants it.

## 4. Settings (`config/njt.yaml`)

The settings file holds every rule and switch. These are the ones to set or check on NJT's machine:

| Setting | What it is | Pilot value |
|---|---|---|
| `channel.infobip.base_url` | NJT's Infobip API address | as set |
| `channel.infobip.sender` | the purchase number, country code first, no `+` | `917619278001` |
| `channel.live_sending` | on: the agent may message pilot traders; off: only the numbers in `allowed_test_recipients` | on |
| `channel.pilot_traders_only` | reply only to traders ticked `pilot` on the Traders tab (everyone is still recorded) | on |
| `channel.njt_staff_numbers` | NJT staff who forward offers from groups: their messages are tagged, never answered | NJT's list |
| `outputs.google_sheet_id`, `outputs.real_data_sheet_id` | the agent sheet's id (from its link), the same in both | the agent sheet |
| `pricing.master_sheet_id`, `pricing.template_sheet_id`, `demand.to_purchase_sheet_id` | NJT's files on Drive, read only | as set |
| `media.store`, `media.gdrive_folder_id`, `media.real_data_folder_id` | `gdrive`, and the shared-drive folder's id (from its link), the same in both | once the folder exists |
| `llm.model` | the OpenAI model | `gpt-6.1-sol` |
| `pricing.rules_confirmed` | on: counters within the agreed limits may go without a buyer's tick | off until NJT signs off the pricing rules |
| `alerts.enabled`, `alerts.recipients` | WhatsApp alerts to buyers | off until the alert templates are approved and the handler is confirmed |
| `pushes.enabled` | requirement pushes and follow-ups | off until the templates are approved |
| `lots.quotation_folder_id` | NJ Quotations' id (from its link): each lot's quotation is copied there and linked on the Lots tab | once the service account can add files to it; until then quotations stay in `data/out/quotations` |

Each setting's comment in the file says what it does.

## 5. First start

1. **The sheet.** For a new, empty sheet, run `uv run python -m purchase_agent.jobs --setup-sheet <sheet id>`. This creates every tab, its note and its headers. The existing "NJT Purchase Agent" sheet is already set up.
2. **Start the agent:** `uv run python -m purchase_agent.serve --log data/logs/serve.log`, from the code folder (the log's path is relative to it). The terminal and the log both show `logging to <full path>`, `serving: provider infobip …`, then `warmed up in … s`, and a line every few seconds. Run only one copy: a second one can't take the port and stops at once. To follow the log from another window: `Get-Content data\logs\serve.log -Wait -Tail 20` (PowerShell).
3. **The tunnel.** In the Cloudflare dashboard, open Networking > Tunnels and create a tunnel (type Cloudflared). Choose Windows, copy the install command the dashboard shows, and run it in a terminal opened as administrator: it installs `cloudflared` as a Windows service, which starts with the machine. Then publish an application on the tunnel: a hostname such as `agent` on your domain, service type HTTP, URL `127.0.0.1:8000`. The public address is `https://agent.<your domain>`; the dashboard shows the tunnel as Healthy when it is connected.
   - *Without a permanent tunnel (testing):* install `cloudflared` (`winget install --id Cloudflare.cloudflared`) and start the agent with `--quick-tunnel`: `uv run python -m purchase_agent.serve --log data/logs/serve.log --quick-tunnel`. It starts a quick tunnel, points Infobip's webhooks at its temporary `https://….trycloudflare.com` address (so step 4 isn't needed), and stops it with the agent. The address changes on every start, so it is for testing only (Cloudflare: "Quick Tunnels are for testing and development").
4. **Infobip's webhooks** (with a permanent tunnel; `--quick-tunnel` does this itself): `uv run python -m purchase_agent.webhook.subscriptions set --url https://agent.<your domain> --kinds inbound,echo,delivery,seen`, then check them with `uv run python -m purchase_agent.webhook.subscriptions list`. Only the agent's own subscriptions (ids starting `purchase-agent`) are created or changed. Nothing else on the Infobip account is touched.
5. **A test.** Tick a test phone as `agent_enabled` and `pilot` on the Traders tab. Send an offer from it to the purchase number. Within about 10 seconds:
   - the log shows `webhook inbound: kept in … ms`;
   - the Offers Log has a row;
   - the phone gets the agent's reply.

## 6. Start it automatically

Use **Windows Task Scheduler**: Create Task.
- **General:** "Run whether user is logged on or not".
- **Trigger:** "At startup".
- **Action:**
  - program: the full path to `uv.exe` (`where uv` prints it);
  - arguments: `run python -m purchase_agent.serve --log data/logs/serve.log`;
  - start in: the code folder.
- **Settings:** "If the task fails, restart every 1 minute". Don't stop it on battery.

On **Linux**, use a systemd service with `WorkingDirectory=` the code folder, `ExecStart=` the full path to `uv` with the same arguments, and `Restart=always`.

Stop it with Ctrl+C in its window, or by ending the task. A pass in progress finishes first.

## 7. Day to day

| To | Do |
|---|---|
| Stop all sending at once | untick `sending_enabled` on the Control tab (the agent keeps recording); or set `AGENT_SENDING_ENABLED=false` in `.env` and restart |
| Take over a chat | untick `agent_enabled` for that trader on the Traders tab, then reply from your own WhatsApp (the pilot number can't be used in the Business app) |
| Approve a counter | tick `approve` on Approve Replies; to change the wording first, type it in `edited_text`. It goes within a few seconds |
| See that it is running | the Control tab's `last_job_run` is updated at least every 5 minutes; `data/logs/serve.log` gets a line every few seconds; `http://127.0.0.1:8000/health` answers on the machine |
| See OpenAI spend | `uv run python -m purchase_agent.core.llm` |
| Find a backup | `data/backups/`: a copy of the database every day, the last 14 kept |

The log never contains message text or phone numbers.

## 8. Updating

1. Stop the agent.
2. Replace the code folder's contents with the new version. Keep `.env`, `data/` and the service-account key.
3. Run `uv sync`, then `uv run pytest`.
4. Start the agent again.

The database keeps every message, offer and draft across updates.

## 9. When something goes wrong

| What you see | Look at |
|---|---|
| No reply to a trader | Is the agent running (section 7)? Is the tunnel up (the Cloudflare dashboard shows it Healthy; `sc query cloudflared` on the machine)? Do Infobip's webhooks point at its address (`subscriptions list`)? Is `sending_enabled` ticked on Control? Is the trader ticked `agent_enabled` and `pilot`? Is `live_sending` on? |
| `webhook …: refused, wrong or missing password` | `WEBHOOK_SECRET` changed: run `subscriptions set --url …` again |
| `webhook …: … s after Infobip had it` | Infobip delivered late or retried; nothing is lost. A minute or more means Infobip's first try failed and it retried (after about 1, then 3, then 8 minutes): the tunnel or the machine was unreachable. Repeated, check the tunnel |
| `sheet: couldn't read it (APIError 429)` or `couldn't write it (… 429)` | Google's limit of 60 sheet reads a minute; it recovers by itself within a minute |
| `jobs failed: …` | The next pass runs as usual. If it repeats, send the log lines to the agent's maintainers |
| A trader's offer went to Escalations | The Escalations row's reason and suggested next step say why |

## 10. More

- `docs/HANDOVER.md`: how the agent works, the sheet, the settings and the code;
- `docs/reply_templates.md`: every message it may send;
- `docs/pricing_logic.md`: how target prices are worked out;
- `docs/WHATSAPP_TEMPLATES.md`: the templates Meta must approve.
