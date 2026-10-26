# WhatsApp message templates (ready for NJT to approve, 24 Oct)

Business-initiated messages need Meta-approved templates. That covers pushes, follow-ups, and anything sent more than 24 hours after a trader's last message. Free-form replies are only allowed inside the 24-hour window; their wording is in `reply_templates.md`. Templates are created on the pilot number in NJT's Infobip account and approved by Meta, so the wording needs NJT's OK first (questions.md S7).

Rewritten 24 Oct in the same short, plain tone as the agent's replies (DEC-056): the way NJT's buyers write on WhatsApp.

Notes for submission:
- **Category:** Meta assigns utility or marketing at review. Requirement pushes will probably be classed as marketing, which is priced higher (our inference). Record whatever Meta assigns.
- **Variables:** keep each one on a single line. Meta rejects newlines and long runs of spaces inside variables (re-verify at setup).
- **Language:** English (`en`). A template goes before the trader has written, so their language isn't known yet; short English is clear to every trader. Once they reply, the agent answers in their language (DEC-056). A Hinglish version can be added later as its own template.
- Meta asks for sample values when you submit, so examples are given below. They are invented.
- No em dashes, no emojis, no prices in pushes.

---

## 0. Trader intro and opt-in (not a template)

NJT staff post this in their existing trader groups or send it from their own phones. The trader's first message to the new number opens the 24-hour window and serves as their opt-in. Record it in the Traders tab.

> Hi, this is NewJaisa. Our purchase requirements will now come from +91XXXXXXXXXX. Please save it and send "Hi" there to get them. You can send offers there anytime, and reply STOP there to stop requirement messages.

A wa.me link with prefilled text makes this one tap: `https://wa.me/91XXXXXXXXXX?text=Hi`

## 1. `njt_requirement_push`

Body:
> Hi {{1}}, we're buying: {{2}}. Send model, config, condition (Grade A or as-is), qty and your rate.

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
> Hi {{1}}, any stock for this? {{2}}. If yes, send your rate and qty.

Footer: `Reply STOP to stop these messages`

Quick-reply buttons: `Have stock` · `No stock` · `Stop messages`

## 3. `njt_offer_followup`

For a trader who went quiet after NJT's counter, when the 24-hour window has closed. The price in {{3}} must pass the same guardrail as any price message: it must be the computed counter, never above walk-away.

Body:
> Hi {{1}}, about your {{2}}: our rate was Rs {{3}}/pc, subject to confirmation. Let us know if it works.

| Variable | Meaning | Sample |
|---|---|---|
| {{1}} | trader name | Ramesh |
| {{2}} | item summary | Dell 5490 i5 8th 8/256, 60 pcs |
| {{3}} | counter price | 16,500 |

## 4. Opt-out confirmation (free text, inside the window)

> Ok, no more requirement messages from us. You can still send offers here anytime.

Hinglish, when the trader writes Hinglish: "Theek hai, ab requirement messages nahi bhejenge. Offers kabhi bhi yahan bhej sakte hain." ("Done" is a banned phrase, so it never starts with it.)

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
