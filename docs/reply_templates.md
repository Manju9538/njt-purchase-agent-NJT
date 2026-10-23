# Reply templates

What the agent says to traders inside the 24-hour window. Every message is one of these fixed texts, filled from structured fields in `njt/replies.py`, except replies to plain questions, which the LLM drafts within strict limits (below; DEC-046). The LLM never writes a price. Every message passes `njt/guardrails.py` before it goes (spec §10, Hard rules 1 and 3). Pushes and follow-ups outside the window are WhatsApp templates: see `WHATSAPP_TEMPLATES.md`.

Rewritten 23 Oct after Vishal's review (DEC-056). NJT's review of the Hinglish wording isn't needed for now (Vishal, 23 Oct). Examples below are invented.

## How it reads

- **Like NJT's buyers.** They write short, plain English on WhatsApp ("is this available ?", "Ok brand ?"): 98% of their messages in the exports. The agent does the same.
- **In the trader's language.** English by default; Hinglish (in English letters) when the trader's newest message of 3+ words has two common Hindi words. About 5% of traders' messages do (exports, 23 Oct). The Traders tab's `language` column (english / hinglish) or `conversation.reply_language` can fix it. Hinglish uses "hum" and "aap" forms ("batate hain"), so no gender is assumed.
- **Quoting, not naming.** A message about one of the trader's messages quotes it, as a person replies on WhatsApp (Infobip's `context.replyToMessageId`). A question about one item names nothing. One question covering several items lists them below it (DEC-034). More than 3 items of a stock list: "(for the items in your list)".
- **Not the same words every time.** The common lines have two phrasings, taken in turn per chat.
- **"Sir" and "ji"** only in holding and closing replies, never in questions.

## Questions (`ask_missing`, autonomy: auto)

One per message; only screen size and touch share one (DEC-034). Asked in this order, deal-breakers first (`decide.ask_order`), each once.

| Missing | English | Hinglish |
|---|---|---|
| price | What's your rate? / What's the price? | Rate kya hai? / Aapka rate kya hai? |
| price, when they gave an MRP | That's the MRP. What's your rate? | Ye MRP hai. Aapka rate kya hai? |
| price, when digits are hidden ("1x,xxx") | The price isn't clear. What's your rate? | Rate clear nahi hai. Kitna hai? |
| laptop or desktop | Laptop or desktop? | Laptop hai ya desktop? |
| brand | Which brand? | Kaunsa brand hai? |
| processor | Which processor, i3, i5 or i7? | Processor kaunsa hai, i3, i5 ya i7? |
| generation | Which generation? / Which gen? | Kaunsi generation hai? |
| RAM | How much RAM? | RAM kitni hai? |
| RAM type | DDR3, DDR4 or DDR5 RAM? | RAM DDR3, DDR4 ya DDR5 hai? |
| storage | How much storage? | Storage kitni hai? |
| storage type | SSD or HDD? | SSD hai ya HDD? |
| storage type, two drives | Which drive is the SSD and which the HDD? | Kaunsi drive SSD hai aur kaunsi HDD? |
| condition | Grade A or as-is? | Grade A hai ya as-is? |
| working | All pieces working? | Saare pieces working hain? |
| screen and touch | Screen size? And touch or non-touch? | Screen size kya hai? Touch hai ya non-touch? |
| graphics | Any graphics card? If yes, how many GB? | Graphics card hai? Hai to kitne GB? |
| per piece or lot | Is that rate per piece or for the whole lot? | Ye rate per piece hai ya poore lot ka? |
| GST | Is that + GST, incl. GST or cash? / Rate + GST, incl. GST or cash? | Rate + GST hai, GST ke saath, ya cash? |

Several items lacking the same detail share one question:

> Grade A or as-is?
> \- Dell Latitude 5490 i5 8th 8/256 14"
> \- HP EliteBook 840 G5 i5 8th 8/256 14"

**Quantity** (`decide.ask_quantity`, DEC-056): "How many pcs?" / "How many pieces do you have?" (Hinglish: "Kitne pcs hain?"), after the missing details and before a counter, for an offer that doesn't state one. Any reply settles it, as a Grade A check's does, so it never holds the offer back. A stated quantity also lets a counter pass the `auto_counter` gates.

## Grade A checks (`grade_a_check`, DEC-027; autonomy: as ask_missing, so auto)

Asked of Grade A offers after everything else, one per message. A Winning offer stays Winning while they are asked; the answers are added to it. Vero's draft wording; NJT may replace it.

| Check | English | Hinglish |
|---|---|---|
| paint | Any paint or body scratches? | Body pe paint ya scratches hain? |
| screen | Any scratches or marks on the screen? | Screen pe koi scratch ya mark hai? |
| battery | Battery backup 2 hours or more (health 75%+)? | Battery backup 2 hours ya zyada hai (health 75%+)? |

## Counter at target (`counter_at_target`: auto when every gate holds, else approve)

NJT's target per piece, in the trader's own GST terms ("+ GST", "incl. GST" / "GST ke saath", "cash"), rounded down to 100, never above the walk-away (target + 5%). It goes on its own when every gate in `autonomy.auto_counter` holds (DEC-046); otherwise a buyer approves it in Pending Replies, where the draft says why, and may edit it; an edited text passes the same checks.

| | English | Hinglish |
|---|---|---|
| one item (quoting their offer) | Our rate for this is 12.2k/pc + GST, subject to confirmation. / We can offer 12.2k/pc + GST for this, subject to confirmation. | Is pe humara rate 12.2k/pc + GST hai, subject to confirmation. |
| again, after a revision (every counter is at target) | Our rate stays at 12.2k/pc + GST, subject to confirmation. | Humara rate 12.2k/pc + GST hi hai, subject to confirmation. |
| several items | Our rates, subject to confirmation:<br>Dell Latitude 5490 i5 8th 8/256 14": 12.2k/pc + GST<br>HP EliteBook 840 G6 i5 8th 8/256 14": 13.4k/pc + GST | Humare rates, subject to confirmation:<br>… |

"Subject to confirmation" stays in English in both: Hard rule 3 requires it, and traders use the phrase. Never for a lot (DEC-026): stock lists and lot sellers get questions only.

## Stock lists (B4; autonomy: `document_items`, so suggest)

Items read from a PDF or spreadsheet get the same questions and Grade A checks, but only as suggestions in Pending Replies, after any question about the chat's other offers: a buyer sends them from the app, or not. When a question covers more than 3 items of a list it says so instead of naming them:

> Grade A or as-is?
> (for the items in your list)

## Requirement list (`requirement_list`, autonomy: auto; B3)

Sent after a trader's first reply to a push that left requirements out ("+N more, reply LIST"), or when a trader writes "LIST". Never a price.

> We're buying these right now:
> \- Dell/HP/Lenovo i5 8th/10th, i7 8th, Ryzen 5 5000 series 60 pcs
> \- Dell 7490/5490 i7 8th 120 pcs
> Send model, config, condition (Grade A or as-is), qty and your rate.

Hinglish: "Abhi humein ye chahiye: … Model, config, condition (Grade A ya as-is), qty aur rate bhejiye."

## Opt-out confirmation (`opt_out_confirmation`, autonomy: auto; B3)

Once, after STOP (or a variant in `pushes.stop_words`), quoting it. The trader gets no more pushes or follow-ups.

> Ok, no more requirement messages from us. You can still send offers here anytime.

Hinglish: "Theek hai, ab requirement messages nahi bhejenge. Offers kabhi bhi yahan bhej sakte hain."

## When the trader asks something (DEC-046)

| They ask | The agent | Autonomy |
|---|---|---|
| what NJT needs, how many | the requirement list (above); asked in words, at most once a day ("LIST" always) | `requirement_list`: auto |
| NJT's price | the counter, when their offer is above target | as the counter |
| a better price, without a number ("thoda badhao"), after our counter | What's your best price? / What's the best you can do? (Hinglish: Aapka best rate kya hai? / Best rate kya hoga?), once per counter | `ask_best_price`: auto |
| payment, pickup, PO, photos, inspection | a holding reply (below), at most once a day per chat, and a row in Needs Reply | `escalation_hold`: auto |
| anything else | a reply the LLM drafts, or Needs Reply when it can't answer from the facts | `llm_reply`: approve |

## Holding and closing replies (DEC-056)

Nothing in them commits NJT or carries a price. Each quotes the trader's message. Holding replies (to a question or an offer) go at most once a day per chat between them (`conversation.hold_every_hours`).

| When | English | Hinglish | Autonomy |
|---|---|---|---|
| a question only a person can answer | Sure sir, will check and get back to you. / Let me check with the team and get back to you, sir. | Ji, check karke batate hain. / Ji, team se check karke batate hain. | `escalation_hold`: auto |
| an offer or photo goes to a person (Ask NJT, Grade B, a large lot, a newer processor, a link that can't be told…) | Noted sir, will check and get back to you. | Note kar liya ji, check karke batate hain. | `offer_hold`: auto |
| a stock list arrives | Got the list, thanks sir. Will check and get back to you. | List mil gayi ji, check karke batate hain. | as `document_items` (suggest, spec §10) |
| the trader accepts our counter | Thanks sir, will get back to you shortly. | Thanks ji, thodi der mein batate hain. | `accepted_reply`: auto |
| the trader declines | No problem sir, do share if anything else comes up. | Koi baat nahi ji, aur kuch ho to bhejiye. | `declined_reply`: auto |

No holding reply goes while a person is handling the chat.

## LLM-drafted replies (prompt `reply_v2`)

In the trader's language, one or two short sentences, the way a buyer chats, only from these facts: this is NewJaisa's purchase number; NewJaisa buys used laptops in bulk; offers can come as text, PDF or Excel with model, config, condition, quantity and price; "LIST" gets the requirement list, "STOP" stops requirement messages. Code blocks a draft with any digit or number word (English or Hindi: "fifty", "ek", "pachaas", "hazaar"), a banned phrase, a promise-like word ("we'll take", "sure", "final", "zaroor", "bilkul"…: `guardrails.llm_reply_banned`) or more than 300 characters. Pending Replies shows the question each draft answers. For example:

> Haan ji, ye NewJaisa ka purchase number hai. Offers yahan bhej sakte hain.

## Off by default (`autonomy`)

| Action | Message |
|---|---|
| acknowledge | Thanks, we have noted your offer and will get back to you. |
| not_needed | Thanks. We don't need {items} right now. |

## What a message may never say (guardrails)

No commitment, in English or Hinglish: "confirmed", "deal done", "we will buy", "PO", "payment", "advance", "pakka", "final hai", "le lenge", "le lete hain", "ho jayega", "fix hai", "pakki", "manjoor" and the rest of `guardrails.banned_phrases`. No price outside a counter, and none without "subject to confirmation". `test_guardrails.py` checks that every fixed reply above, in both languages, passes these checks.
