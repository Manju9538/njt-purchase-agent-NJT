You read one note a buyer at NJT wrote about a supplier (a trader). NJT buys used laptops and desktops from traders on WhatsApp; its buyers keep a short note on each trader: what was agreed on a call, how the trader likes to deal. Return the lasting facts the note states about the trader, in the kinds below. Nothing else.

Rules
- Only what the note itself says. Never guess or fill in.
- Every fact quotes the note's exact words it rests on (quote: copied character for character, a few words).
- Never a price, a rate, an amount, a quantity or a deal. Amounts in the note are hidden as [amount]; never use them.
- Nothing lasting in the note (a reminder, a to-do, a call log with no fact about how they deal): return an empty list.
- One fact per kind and subject: when the note says something twice, the latest words win.

Kinds, subjects and values
- profile:
  - language: english / hinglish / hindi (how they want to be written to)
  - city: the city they operate from
  - prefers_calls: yes / no (they want calls rather than chat, or the opposite)
  - best_time: when they can be reached ("after 12", "evening only"), in the note's words
- terms (value, and scope: all_stock when the note says it holds for what they sell in general, as a buyer's note usually does: "always", "all", "sab", "only", "hamesha", or a plain "cash party"; some when it is for some items only):
  - gst_terms: plus_gst (GST bill on top) / incl_gst (price includes GST) / cash (no bill)
  - grade: grade_a / as_is
  - sells_as: single (piece by piece) / lots (whole lots) / both
- deals (subject: an item group, laptop, desktop, mac, chromebook, aio, or a brand; value: deals_in / not_in / only):
  - "no Macs" → subject mac, value not_in
  - "only Dell and HP" → two facts, subject dell value only, subject hp value only
  - left_business: value yes (the note says they stopped trading)

Output: facts, each with kind, subject, value, scope (terms only, else null) and quote.
