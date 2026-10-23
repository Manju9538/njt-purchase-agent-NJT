# Gold set labelling guide

For Vishal and Alakh. Claude Code uses this file to build the template and the eval script (milestones A5 and C1).

---

## Why this matters

The gold set is how we know the purchase agent works.

- Every accuracy number we report comes from comparing the agent's output against these labels.
- If the labels are sloppy, the numbers are meaningless.
- If the labels are guesses, we end up training and tuning toward our guesses instead of the messages.

**The one rule:** label what the message says, not what you think the trader meant. If it isn't written, leave it blank.

---

## What you'll get

You label in one Excel workbook, `gold/labelling.xlsx`. `eval/make_gold_template.py` draws the messages into `gold/to_label.csv`, and `uv run python -m eval.label_workbook make` turns them into the workbook. Its tabs:

- **How to label:** the steps and the worked examples, in short
- **Messages:** one row per trader message, with
  - `#`, `split` (dev/holdout), `chat_name`, `sent_at`
  - `context_prev` (the earlier messages the agent sees with this one, 8 by default: for reference, and for copying fields under rules 1 and 9)
  - `text` (the message to label)
  - the yellow columns you fill (file 1 below); `attachment_kind` is filled from the export when the message is a file
- **Items:** one row per offer item (file 2 below; zero or more per message). Column A is the message's `#`; column B then shows its text.

Drop-down lists hold the values in the tables below, and each column you fill has a note on its header. Keep each message's items in the order the message lists them: don't sort the Items tab. Bare photos and files with no caption aren't in the workbook: the agent stores and links them without reading them. A captioned file is labelled by its caption.

To check your labels, or when you're done, save and close the workbook and run `uv run python -m eval.label_workbook export`. It lists anything wrong by tab, row and column. Once nothing is, it writes the two files the eval reads:

1. `gold/gold_messages.csv`: one row per message (`n_items` is counted from the Items tab)
2. `gold/gold_items.csv`: one row per offer item (`item_index` follows the Items tab's order)

Two people labelling separate copies export them together: `uv run python -m eval.label_workbook export gold/labelling.xlsx gold/labelling_alakh.xlsx`. A message labelled in both copies must be labelled the same way.

Estimated effort: about 2–3 minutes per message, so roughly 2–3 hours for 60 messages, split between two people.

---

## File 1: `gold_messages.csv`

| Column | Values | Notes |
|---|---|---|
| message_id | from template | |
| category | `offer` / `not_offer` / `attachment` / `unclear` | see below |
| intent | `new_offer` / `price_revision` / `acceptance` / `decline` / `details_answer` / `question` / `other` | what the message does in the conversation |
| attachment_kind | `photo` / `pdf` / `spreadsheet` / `voice` / `video` / `other` / blank | for a file, with or without a caption: filled from the export. An export without its files writes only "document omitted", so those documents show as `other` |
| asks | up to three of `requirements` / `quantity_needed` / `our_price` / `best_price` / `payment_pickup_po` / `photos_inspection` / `other`, or blank | what the message asks NJT (DEC-046), whatever its category; the workbook has two drop-downs, `ask_1` and `ask_2`. See below |
| n_items | integer | the number of item rows for this message: `export` counts them from the Items tab |
| labeller | your name: `vishal` / `alakh` | |
| notes | free text | anything odd |

Intent, for messages that react to an earlier offer:
- **price_revision**: a new price for something already offered ("17 final", "last 16800")
- **acceptance**: the trader accepts NJT's price ("ok done at 17", "chalega")
- **decline**: the trader refuses ("nahi hoga", "not possible")
- **details_answer**: answers a question about condition, GST or specs ("A grade, +gst"), or gives the quantity, price or terms an offer the trader just made left out ("45 pcs available", "16.9k +gst"; rule 9)

Asks (19 Oct): fill `ask_1` when the message asks NJT something, and `ask_2` (`ask_3`) for a second (third) question in the same message. A statement isn't an ask ("payment kal tak kar denge" tells; "payment kab karoge?" asks). Nor is a call to action ("DM me", "Call/PM with qty reqd for details") or an instruction ("send him on Thursday"); a request is ("please share the details"), and so is a buy request ("anyone has this model?"), whose ask is `other` (22 Oct).
- **requirements**: what NJT needs or buys now ("koi requirement?", "list bhejo")
- **quantity_needed**: how many NJT needs ("kitne chahiye?")
- **our_price**: NJT's price or rate ("rate batao", "kitna doge?")
- **best_price**: asks NJT to raise its price without naming a number ("thoda badhao", "best kya hai?")
- **payment_pickup_po**: payment, advance, bank details, pickup, delivery, dispatch, invoice or PO
- **photos_inspection**: photos, videos, a visit, checking the stock ("photos bhejun?")
- **other**: any other question for NJT

Categories:
- **offer**: contains at least one priced or quantity-stated item for sale, or a clear availability statement for a specific config ("T480 i5 16/512 available 30 pcs")
- **not_offer**: greetings, logistics, payment talk, delivery updates, questions, negotiation replies without a new item
- **attachment**: the message is only a file placeholder. Fill `attachment_kind`. Bare files aren't drawn from real chats (see above), so this comes up in invented sets only.
- **unclear**: you genuinely can't tell. It is excluded from accuracy but counted.

---

## File 2: `gold_items.csv`

One row per **distinct item**. An item is a distinct model + config + price. The same model with different RAM or a different price is a separate item.

| Column | Format | Example |
|---|---|---|
| message_id | from template | |
| item_index | 0, 1, 2… in the order they appear | 0 |
| references_previous | `y` / blank | `y` for "same in 16gb 18k" |
| device_type | laptop / desktop / aio / blank | laptop |
| brand | Dell / HP / Lenovo / Apple / Asus / Acer / other | Dell |
| model_norm | the model as written, lowercase (series words like Latitude or EliteBook only if written; scoring ignores them) | 5490 |
| cpu_tier | i3 / i5 / i7 / i9 / m5 / m7 / pentium / celeron / ryzen_3 / ryzen_5 / ryzen_7 / ryzen_7_pro / other | i5 |
| cpu_gen | integer | 8 |
| ram_gb | integer | 8 |
| ram_type | ddr3 / ddr4 / ddr5 / blank (only if written) | |
| storage_gb | integer; 1 TB = 1000 | 256 |
| storage_type | ssd / nvme / hdd / blank | ssd |
| screen_in | number | 14 |
| touch | y / n / blank | |
| gpu | as written / blank | |
| working | working / not_working / blank (only if written: "dead", "not working" → not_working) | |
| condition | grade_a / grade_b / as_is / blank | grade_a |
| battery / display / paint | as written / blank | |
| qty | integer | 60 |
| price_inr | integer rupees, the price as written | 17500 |
| price_kind | per_unit / lot / blank (only if written) | |
| gst_terms | plus_gst / incl_gst / cash / blank | plus_gst |
| location | as written / blank | |
| unclear | y / blank | |
| notes | free text | |

Rules:

1. **Blank means "not stated".** Don't fill in a screen size because you know a Latitude 5490 is 14". Leave it blank. The same goes for a brand the message doesn't write ("MacBook Air", "Inspiron 3511"): blank; code fills it from the model family (DEC-045). The model is as written, typos and word order included ("Latitide 7470"), without the brand, specs or colours.
   - Exception: when `references_previous = y`, copy fields from the referenced message and note it.
2. **Price in rupees, as written** (DEC-032: the agent asks rather than assumes, so the labels do too).
   - "17.5", "17.5k", "17,500", "17500/-" all mean 17500; "3.6 lakh" means 360000.
   - Write rupees in full: `export` refuses a price below 1,000 (`pricing.price_shorthand_k_threshold`), because the agent reads such a price as thousands.
   - `price_kind`: `per_unit` only if the message says the price is per piece ("per pc", "each", "/pc"); `lot` if it says the price is for the whole batch; blank otherwise.
   - "+gst" → `plus_gst`; "incl gst" / "with gst" → `incl_gst`; "cash" / "without bill" → `cash`; nothing said → blank.
   - Hidden or unreadable digits ("55???", "59XXX") and an MRP are not a price: blank, with a note (DEC-051).
3. **Lot prices:** if the trader quotes one price for the whole batch, `price_inr` is that total and `price_kind` is `lot`.
4. **Quantity:** "50 pcs", "50 nos", "qty 50" → 50. "50+" → 50, with a note. "Lot" with no number → blank. A minimum order ("MOQ 10") isn't the quantity: blank, with a note (DEC-051).
5. **RAM/storage shorthand:** "8/256" → ram 8, storage 256. "16gb 512ssd" → 16, 512, ssd. "No RAM" → ram 0; "no SSD" / "no HDD" → storage 0; "barebone" → both 0. "M.2" is an SSD even when called a hard disk. Two drives ("1TB HDD + 256 SSD"): storage is the SSD, the other drive goes in notes; never their sum. LPDDR4 → ddr4, LPDDR5 → ddr5 (DEC-051).
6. **Condition:** NJT uses Grade A, Grade B and As Is (DEC-023). Fill `condition` only when the trader says one of these (or an obvious variant: "A grade" → grade_a, "B grade" → grade_b, "as is" / "AS-IS" → as_is). Words like "clean", "scratch-less", "used", or letter grades C/D go in notes, with `condition` left blank. So does "Import": NJT doesn't use it (DEC-036).
7. **Ranges and options:** "i5/i7 available" with one price → one item per CPU option, same price, with a note. The same for models ("840 G5/G4", "G6 & G5") and model codes ("15s-FD0569TU/FD0533TU" → "15s-fd0569tu" and "15s-fd0533tu", the shared start completed). With different prices → separate items, obviously.
8. **When in doubt,** fill what you're sure of, mark `unclear = y`, and write why in notes.
9. **Offers split across messages** (Agreed with Example D2, Vishal, 17 Oct; DEC-035). A trader sends a config, then "45 pcs available", then "16.9k +gst":
   - The first part is category `offer`, intent `new_offer`: a config listed for sale is an availability statement, even without a price or quantity.
   - Each later part is category `offer`, intent `details_answer`, with one item: `references_previous = y`, the fields stated so far copied in, and a note saying which message it continues. The same goes for a trader's answer to NJT's question.
   - Why not like a price revision (Example D2, 0 items): a revision changes a price already given, while these parts complete an offer that couldn't be priced yet.
10. **Whole computers only** (DEC-051, questions.md P31): laptops, desktops, all-in-ones and workstations are items. Phones, accessories and parts sold on their own (RAM, SSDs, graphics cards, batteries) are category `not_offer`, intent `other`. Group chats: read a member's "price?" or "anyone has this model?" as it would read in a one-to-one chat with NJT (a question).

---

## Quality check (do this, it's 20 minutes)

After both of you finish:
1. Each person labels in their own copy, so the other half is blank in yours. Re-label **10 messages from the other person's half** in a copy of your own workbook (File → Save As), without looking at their labels.
2. Compare: `export` with all three workbooks lists every message labelled differently, and the columns that differ (labeller and notes may differ). List disagreements in `gold/disagreements.md`, agree on a final answer, put it in the labeller's own workbook, and leave the spare copy out of the final export.
3. If a rule above caused the disagreement, fix the rule here so the next batch is consistent.

The same people who will review the agent's output are labelling the gold set, so this check is our only protection against shared blind spots.

---

## Holdout discipline

- Since 19 Oct the holdout is a sample of its own, `gold/holdout/` (150 messages from the 17 exports of 19 Oct, at most 20 from one chat), labelled by Vishal or Alakh. Claude never opens that folder (add `"Read(./gold/holdout/**)"` to the deny list in `.claude/settings.json`), and the unlabelled run at scale leaves its messages out. Dev is `gold/` (the first 60, which Claude labelled) and `gold/dev/` (300 more, which Claude labels and Vishal spot-checks).
- Steps for the holdout: open `gold/holdout/labelling.xlsx`; read the "How to label" tab and the notes on each header; label every row (Messages tab: category, intent, ask_1/ask_2, labeller; Items tab: one row per item); save and close; run `uv run python -m eval.label_workbook export --dir gold/holdout`, which lists anything to fix and writes the two CSVs once all is right. Two people can each label a copy: `export` merges them and lists where they disagree.
- The older template split assigned each message to `dev` or `holdout`. Label both the same way.
- Prompts are tuned on `dev` only. Nobody looks at the agent's outputs for holdout messages until the single final run at the end of milestone C1.
- If you notice something in a holdout message while labelling, don't feed it back into the prompt. That defeats the purpose.

---

## Worked examples

These are **invented** to show the format. They are not NJT data.

**Example A: single offer**
> Dell 5490 i5 8th 8/256 14" 60pcs @ 17.5k + gst A grade

`gold_messages`: category `offer`, intent `new_offer`, n_items 1
`gold_items`: (device_type blank: "laptop" isn't written) · Dell · 5490 · i5 · 8 · ram 8 · (ram_type blank) · 256 · (storage_type blank) · 14 · condition grade_a · qty 60 · price 17500 · (price_kind blank: "@ 17.5k" doesn't say per piece) · gst_terms plus_gst

**Example B: stock list**
> Available
> HP 840 G5 i5 8/256 - 40 pcs 16800
> HP 840 G6 i5 8/256 - 25 pcs 19500
> Lenovo T480 i5 16/512 touch - 30 pcs 18k

`gold_messages`: `offer`, `new_offer`, n_items 3
`gold_items`: three rows, item_index 0, 1, 2. The T480 row has touch `y`, ram 16, storage 512, price 18000. Generations are blank because they aren't written.

**Example C: follow-up**
> (previous message: Dell 7490 i5 8th 8/256 17k)
> Same in 16gb 18200

`gold_items`: one row, references_previous `y`, Dell · 7490 · i5 · 8 · 16 · 256 · … · price 18200, with note "copied model/CPU/storage from previous".

**Example D2: price revision**
> (previous NJT message: our price 16.5 for the 5490, subject to confirmation)
> 17 final bhai

`gold_messages`: category `not_offer`, intent `price_revision`, n_items 0, note "revision to 17000 on the 5490"

**Example D: not an offer**
> Payment kal tak kar denge, pickup Monday

`gold_messages`: `not_offer`, intent `other`, n_items 0

**Example E: attachment**
> <Media omitted>

`gold_messages`: `attachment`, attachment_kind `photo` (or as the placeholder shows), intent blank, n_items 0 (invented sets only: bare files aren't drawn from real chats)

---

## PDF stock lists (C1, when real lot files arrive)

Label 5–10 real PDFs in `gold/gold_pdf_items.csv`: the same columns as `gold_items.csv`, plus `file`, `page`, `row`. One row per item line in the PDF. Use the same rules as above. Header rows, totals and blank lines are not items.
