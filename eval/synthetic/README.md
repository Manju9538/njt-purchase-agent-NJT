# Synthetic messages

Invented trader messages in NJT's style, written in milestone A5 to test the pipeline before real exports arrive. They prove the plumbing, not extraction quality.

Rules:
- Invented only. Never copy or lightly edit a real NJT message.
- Cover: single offers, multi-item lists, "same in 16gb" follow-ups, Hinglish, missing price/condition/GST, price revisions, acceptances, declines, greetings, logistics talk, and attachment placeholders.
- Vishal reviews the set once for realism.

`to_purchase.csv` holds invented demand rows with the columns and spellings of NJT's To Purchase tab, for `pipeline --demand`.

`labels/` holds labels for every invented trader message, written to `docs/GOLD_SET_GUIDE.md`, so `eval/run_eval.py` runs before real labels exist (command in its docstring). Its `to_label.csv` comes from `eval.make_gold_template --all`. (Not `gold/`: `.gitignore` keeps every folder of that name out of git.)

`lots/` holds invented stock lists for B4, served by the fake Infobip (`fake_infobip inbound --file NAME`) and used by `simulate --documents`: a 2-page PDF list (18 laptops, no header on page 2), a one-page company profile with no offers, and an Excel list (a title row, a header, 6 laptops, a total and a note). Made 18 Oct with a small script (a hand-written PDF in Courier, openpyxl for the sheet); names, numbers and prices are made up, the prices picked without looking at targets.

`chats/` holds invented WhatsApp exports in Android format. The Verma Laptop Point chat (16 Oct) states everything the price needs (DEC-032), so its offers get past the asks to the price comparison. It is more complete than NJT's traders usually are. Its prices were picked without looking at targets. Every name, number and price in them is made up, including "Sharma Laptops" and "Ravi (NJT Purchase)". None of it comes from NJT's chats or pricing sheet.
