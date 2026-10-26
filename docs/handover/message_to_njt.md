# Message to NJT: starting the pilot (27 Oct 2026)

**Subject: NJT Purchase Agent: what we need from you to start the pilot**

Hi team,

The purchase agent is ready for the pilot. Over the last two days we ran it end to end on the purchase number: it reads traders' offers (text, PDF and Excel), prices them against your quotation template, asks for missing details and the Grade A checks, counters at your target, and records every offer in a Google Sheet. To start with your traders, we need the following from you.

**1. Pilot traders.** Please send the names and WhatsApp numbers of 3 to 5 traders for the pilot. For each, tell us whether they mostly sell lots, and whether they write in English or Hindi/Hinglish. Please make sure each of them has agreed to get messages from the purchase number; you then tick them as opted in on the Traders tab of the agent sheet (the agent never ticks this itself).

**2. The number.** The pilot runs on **+91 76192 78001**, through your Infobip account. This number works only through the API: it can't be opened in the WhatsApp Business app, so your buyers can't reply from it themselves. When a buyer wants to take over a chat, they untick "agent_enabled" for that trader on the Traders tab and carry on from their own WhatsApp. Please confirm this works for the pilot, or tell us if you'd rather wait for a number connected from the Business app. Once confirmed, please tell the pilot traders to send their offers to this number.

**3. Templates and wording to review.** Both are in the attached review pack.
- *WhatsApp templates* (`WHATSAPP_TEMPLATES.md`): the requirement push, the follow-ups, the buyer alert and the daily summary. Once you approve the wording, we submit them to Meta through your Infobip account. Until they are approved, the agent sends no pushes or follow-ups, so traders need to message the number first.
- *The agent's own replies* (`reply_templates.md`): its questions, counters, holding and closing replies, in English and Hinglish. These can be changed at any time.

**4. A Drive folder for photos and PDFs.** Please create a folder in a Google *shared drive* (Google Workspace), add **vero-sheets-agent@vero-sheets-mcp.iam.gserviceaccount.com** as *Content manager* and your buyers as members, and send us the folder link. Until then, photos and files stay on the agent's machine and the sheet can't link them.

**5. The agent sheet.** Everything the agent records goes to the "NJT Purchase Agent" sheet: https://docs.google.com/spreadsheets/d/1SgFIZVXjlgpAxZqmXa4HXUcqDvV6j8Nr8id9sk56yfU. Please send the email addresses of the buyers who should use it, and we'll share it with edit access. Buyers use it to approve the agent's counters (Approve Replies), handle Escalations and Trader Questions, and mark Winning offers bought or dropped.

**6. No automatic counters and no alerts for now.** Until you confirm who handles approvals and alerts, every counter waits for a buyer's tick in Approve Replies before it goes, and buyers get no WhatsApp alerts: they check the sheet. Once that is confirmed, and your pricing rules are signed off, counters within the agreed limits can go on their own, and alerts can start once their templates are approved.

The review pack also has the open questions we still need answered (`questions.md`; the ones marked "open") and a deployment and handover guide (`DEPLOYMENT.md`) for when you run the agent on your own machine.

Thanks,
Vishal
