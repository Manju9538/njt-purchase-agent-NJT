# WhatsApp message templates (drafts for NJT to approve)

Business-initiated messages need Meta-approved templates. That covers pushes, follow-ups, and anything sent more than 24 hours after a trader's last message. Free-form replies are only allowed inside the 24-hour window. Templates have to be approved inside NJT's WhatsApp Business account, so the wording needs NJT's OK early (questions.md S7).

Notes for submission:
- **Category:** Meta assigns utility or marketing at review. Requirement pushes will probably be classed as marketing, which is priced higher (our inference). Record whatever Meta assigns.
- **Variables:** keep each one on a single line. Meta rejects newlines and long runs of spaces inside variables (re-verify at setup).
- **Language:** English (`en`). Traders write Hinglish, but short English templates are clear to them.
- Meta asks for sample values when you submit, so examples are given below. They are invented.
- No em dashes, no emojis, no prices in pushes.

---

## 0. Trader intro and opt-in (not a template)

NJT staff post this in their existing trader groups or send it from their own phones. The trader's first message to the new number opens the 24-hour window and serves as their opt-in. Record it in the Traders tab.

> Hi, NewJaisa purchase requirements will now come from our purchase number +91XXXXXXXXXX. Please save it and send "Hi" there to receive our requirements. You can share offers there anytime. Reply STOP on that number to stop messages.

A wa.me link with prefilled text makes this one tap: `https://wa.me/91XXXXXXXXXX?text=Hi`

## 1. `njt_requirement_push`

Body:
> Hi {{1}}, NewJaisa is buying: {{2}}. Please reply with model, config, condition (Grade A or As Is), quantity and your price.

Footer: `Reply STOP to stop these messages`

Quick-reply buttons: `Have stock` · `No stock` · `Stop messages`

| Variable | Meaning | Sample |
|---|---|---|
| {{1}} | trader name | Ramesh |
| {{2}} | one-line requirement summary | Dell/HP i5 8th/10th 50 pcs \| HP 840 G5/G6 i5 40 pcs \| +2 more, reply LIST |

When the trader replies (any button or text), the window opens. If the summary left requirements out ("+N more"), the agent then sends the full list as free text, once; a trader can also write "LIST" any time (DEC-042).

## 2. `njt_requirement_followup`

Sent once, `follow_up_after_hours` after a push, only if the trader hasn't messaged since.

Body:
> Hi {{1}}, checking again on our requirement: {{2}}. Do you have stock? Reply with price and quantity.

Footer: `Reply STOP to stop these messages`

Quick-reply buttons: `Have stock` · `No stock` · `Stop messages`

## 3. `njt_offer_followup`

For a trader who went quiet after NJT's counter, when the 24-hour window has closed. The price in {{3}} must pass the same guardrail as any price message: it must be the computed counter, never above walk-away.

Body:
> Hi {{1}}, following up on your offer for {{2}}. Our price was Rs {{3}} per unit, subject to confirmation. Let us know if it works for you.

| Variable | Meaning | Sample |
|---|---|---|
| {{1}} | trader name | Ramesh |
| {{2}} | item summary | Dell 5490 i5 8th 8/256, 60 pcs |
| {{3}} | counter price | 16,500 |

## 4. Opt-out confirmation (free text, inside the window)

> Okay, you won't get requirement messages from us any more. You can still send offers here anytime.

(Was "Done, …": "done" is now a banned phrase, so the agent can't send it; changed 18 Oct, B3.)

## 5. `njt_buyer_alert` (to NJT's buyers, DEC-049)

Sent at most every 30 minutes, only when something new needs a person. Counts and the sheet's link only: never a price, a trader's name or a message. Expected category: utility.

Body:
> NJT purchase agent: {{1}} need you. Open the sheet: {{2}}

| Variable | Meaning | Sample |
|---|---|---|
| {{1}} | what's new since the last alert | 3 escalations, 2 trader questions, 1 reply to approve or send |
| {{2}} | the purchase sheet's link | https://docs.google.com/spreadsheets/d/… |

## 6. `njt_daily_summary` (to NJT's buyers, DEC-049)

Once a day at 09:00, for the day before; none after a day with nothing in it.

Body:
> NJT purchase agent, {{1}}: {{2}}. Sheet: {{3}}

| Variable | Meaning | Sample |
|---|---|---|
| {{1}} | the day | 18 Oct |
| {{2}} | its numbers | 42 offer items, 6 Winning, 3 Lost, 5 escalated, 81% handled by the agent |
| {{3}} | the purchase sheet's link | https://docs.google.com/spreadsheets/d/… |
