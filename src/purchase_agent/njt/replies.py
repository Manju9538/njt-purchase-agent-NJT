"""The agent's reply templates (spec §10): fixed wording filled with structured fields. The LLM never writes an
outgoing message's price, and every price in one comes from `counter_prices`, never above the walk-away (Hard
rule 3). The wording is in docs/reply_templates.md.

Written the way NJT's buyers write on WhatsApp (DEC-056): short and plain, in English, or in Hinglish (Roman script)
when the trader writes Hinglish (`language`). A message about one item quotes the trader's own message and names
nothing; one covering several lists them. The common lines have two phrasings, taken in turn (`seed`), so a
trader doesn't read the same words every time. Hinglish uses "hum" forms ("batate hain"), so no gender is assumed.

- ask: one question per message; only a linked pair shares one (screen size + touch); one question covers
  every item that lacks the detail (DEC-034)
- grade_a_check: DEC-027's three checks for Grade A offers, one per message, after everything else
- counter: NJT's price per item, in the trader's own GST terms, "subject to confirmation"
- holding replies, after an acceptance or a decline: nothing that commits NJT, never a price
- acknowledge, not_needed: off by default (config `autonomy`)
"""

from __future__ import annotations

import math
import re

# Common Hindi words in Roman script. Two of them in a message of 3+ words make it Hinglish: 5.3% of traders' messages
# in NJT's exports (23 Oct); NJT's own buyers wrote English 98% of the time
_HINDI = frozenset("""hai hain nahi nhi nai kya kitna kitne kitni bhai bhaiya ji chahiye chaiye bhejo bhej karo kar
karna karke hoga hogi wala wale wali sab abhi mein mai aur ka ki ke ko se haan han theek thik accha acha achha kab kaha
kahan kaun kaunsa konsa batao bata dena milega chalega bol bolo dekh dekho kal aaj yaar humko hum aap apna apka aapka
mera tera lena lo diya dete denge sakte sakta raha rahe tha thoda thodi badhao badha kam zyada jyada bas sahi bhi
ye yeh wo woh vo na karoge karenge karunga kardo doge dunga loge lenge lunga milegi milenge chalo ruko rukiye bhejna
bhejiye dijiye kijiye bataiye boliye samjho samajh pata kuch koi kaisa kaise kyu kyun kyon tak agar lekin phir wapas
waise aise yaha yahan waha wahan mere mujhe humein unko usko isko iska uska unka""".split())


_WORD = re.compile(r"(?<![a-z0-9])[a-z]+(?![a-z0-9])")  # a word on its own: not the "h" of 8750H or the "th" of 8th


def language(texts: list[str]) -> str:
    """The trader's language, from their messages, oldest first: "hi" (Hinglish) when the newest one with 3+ words
    has two common Hindi words, else "en". A buyer answers in the language they were just written to."""
    for text in reversed(texts):
        words = _WORD.findall(text.lower())
        if len(words) >= 3:
            return "hi" if sum(w in _HINDI for w in words) >= 2 else "en"
    return "en"


def pick(options: dict[str, list[str]], lang: str, seed: int) -> str:
    texts = options.get(lang) or options["en"]
    return texts[seed % len(texts)]


QUESTIONS = {
    "price": {"en": ["What's your rate?", "What's the price?"], "hi": ["Rate kya hai?", "Aapka rate kya hai?"]},
    "device_type": {"en": ["Laptop or desktop?"], "hi": ["Laptop hai ya desktop?"]},
    "brand": {"en": ["Which brand?"], "hi": ["Kaunsa brand hai?"]},
    "cpu_tier": {"en": ["Which processor, i3, i5 or i7?"], "hi": ["Processor kaunsa hai, i3, i5 ya i7?"]},
    "cpu_gen": {"en": ["Which generation?", "Which gen?"], "hi": ["Kaunsi generation hai?"]},
    "ram_gb": {"en": ["How much RAM?"], "hi": ["RAM kitni hai?"]},
    "ram_type": {"en": ["DDR3, DDR4 or DDR5 RAM?"], "hi": ["RAM DDR3, DDR4 ya DDR5 hai?"]},
    "storage_gb": {"en": ["How much storage?"], "hi": ["Storage kitni hai?"]},
    "storage_type": {"en": ["SSD or HDD?"], "hi": ["SSD hai ya HDD?"]},
    "condition": {"en": ["Grade A or as-is?"], "hi": ["Grade A hai ya as-is?"]},
    "working": {"en": ["All pieces working?"], "hi": ["Saare pieces working hain?"]},
    "screen_in": {"en": ["What screen size?"], "hi": ["Screen size kya hai?"]},
    "touch": {"en": ["Touch or non-touch?"], "hi": ["Touch hai ya non-touch?"]},
    "screen_in+touch": {"en": ["Screen size? And touch or non-touch?"], "hi": ["Screen size kya hai? Touch hai ya non-touch?"]},
    "gpu_gb": {"en": ["Any graphics card? If yes, how many GB?"], "hi": ["Graphics card hai? Hai to kitne GB?"]},
    "price_kind": {"en": ["Is that rate per piece or for the whole lot?"], "hi": ["Ye rate per piece hai ya poore lot ka?"]},
    "gst_terms": {"en": ["Is that + GST, incl. GST or cash?", "Rate + GST, incl. GST or cash?"],
                  "hi": ["Rate + GST hai, GST ke saath, ya cash?"]},
    "qty": {"en": ["How many pcs?", "How many pieces do you have?"], "hi": ["Kitne pcs hain?"]},  # never blocks the offer
}
# The same question, worded for what the trader wrote (all the items asked about share it)
PRICE_MRP = {"en": ["That's the MRP. What's your rate?"], "hi": ["Ye MRP hai. Aapka rate kya hai?"]}
PRICE_HIDDEN = {"en": ["The price isn't clear. What's your rate?"], "hi": ["Rate clear nahi hai. Kitna hai?"]}
TWO_DRIVES = {"en": ["Which drive is the SSD and which the HDD?"], "hi": ["Kaunsi drive SSD hai aur kaunsi HDD?"]}
CHECKS = {  # DEC-027: asked of Grade A offers, one per message, last
    "paint": {"en": ["Any paint or body scratches?"], "hi": ["Body pe paint ya scratches hain?"]},
    "display": {"en": ["Any scratches or marks on the screen?"], "hi": ["Screen pe koi scratch ya mark hai?"]},
    "battery": {"en": ["Battery backup 2 hours or more (health 75%+)?"], "hi": ["Battery backup 2 hours ya zyada hai (health 75%+)?"]},
}
LIST_NAMED = 3  # a question names at most this many items of a stock list
YOUR_LIST = {"en": "(for the items in your list)", "hi": "(list ke items ke liye)"}
GST_WORDS = {"en": {"plus_gst": " + GST", "incl_gst": " incl. GST", "cash": " cash"},
             "hi": {"plus_gst": " + GST", "incl_gst": " GST ke saath", "cash": " cash"}}
CONDITIONS = {"grade_a": "Grade A", "as_is": "As Is"}  # in the item's name: a Grade A and an As Is item differ
COUNTER_ONE = {"en": ["Our rate for this is {price}, {confirmation}.", "We can offer {price} for this, {confirmation}."],
               "hi": ["Is pe humara rate {price} hai, {confirmation}."]}
COUNTER_AGAIN = {"en": ["Our rate stays at {price}, {confirmation}."], "hi": ["Humara rate {price} hi hai, {confirmation}."]}
COUNTER_MANY = {"en": ["Our rates, {confirmation}:"], "hi": ["Humare rates, {confirmation}:"]}
BEST_PRICE = {"en": ["What's your best price?", "What's the best you can do?"],  # DEC-046: never a price
              "hi": ["Aapka best rate kya hai?", "Best rate kya hoga?"]}
# Holding and closing replies (DEC-056): "sir" / "ji" here only, never in questions; nothing that commits NJT
ESCALATION_HOLD = {"en": ["Sure sir, will check and get back to you.", "Let me check with the team and get back to you, sir."],
                   "hi": ["Ji, check karke batate hain.", "Ji, team se check karke batate hain."]}
OFFER_HOLD = {"en": ["Noted sir, will check and get back to you."], "hi": ["Note kar liya ji, check karke batate hain."]}
LIST_HOLD = {"en": ["Got the list, thanks sir. Will check and get back to you."], "hi": ["List mil gayi ji, check karke batate hain."]}
ACCEPTED = {"en": ["Thanks sir, will get back to you shortly."], "hi": ["Thanks ji, thodi der mein batate hain."]}
DECLINED = {"en": ["No problem sir, do share if anything else comes up."], "hi": ["Koi baat nahi ji, aur kuch ho to bhejiye."]}
ACKNOWLEDGE = "Thanks, we have noted your offer and will get back to you."  # off, not built
NOT_NEEDED = "Thanks. We don't need {items} right now."  # off, not built


def label(record: dict) -> str:
    """The item as the trader described it: brand, model, processor, RAM/storage, screen (from the record's
    summary, without unknown parts or the graphics note). Never a price."""
    summary = (record.get("item") or "").split(" gpu ")[0].removesuffix(" dead")
    condition = CONDITIONS.get(record.get("condition") or "")
    words = [re.sub(r"^(i\d)-(\d+)$", r"\1 \2th", w) for w in summary.split() if "?" not in w]
    words = [w.replace("ryzen_", "Ryzen ").replace("_pro", " Pro") if w.startswith("ryzen_") else w for w in words]
    return " ".join(words + ([condition] if condition else [])) or "your item"


def about(text: str, records: list[dict], lang: str) -> str:
    """A question or request about these items: alone for one item (the message quotes the trader's own), the items
    listed below it for several; "for the items in your list" for more than LIST_NAMED items of a stock list sent as
    a file (B4), which a buyer sends (autonomy.document_items: suggest)."""
    labels = list(dict.fromkeys(label(r) for r in records))
    if len(labels) <= 1:
        return text
    if len(labels) > LIST_NAMED and all(r.get("attachment_kind") in ("pdf", "spreadsheet") for r in records):
        return f"{text}\n{YOUR_LIST.get(lang, YOUR_LIST['en'])}"
    return text + "".join(f"\n- {name}" for name in labels)


def _two_drives(record: dict) -> bool:
    return bool(re.search(r"\d(?: (?:ssd|nvme|hdd))? \+ \d", record.get("item") or ""))


def _all_flagged(records: list[dict], flag: str) -> bool:
    return bool(records) and all(flag in (r.get("flags") or "") for r in records)


def ask(field: str, records: list[dict], lang: str = "en", seed: int = 0) -> str:
    options = CHECKS.get(field) or QUESTIONS[field]
    if field == "price" and _all_flagged(records, "price_is_mrp"):
        options = PRICE_MRP
    elif field == "price" and _all_flagged(records, "price_hidden"):
        options = PRICE_HIDDEN
    elif field == "storage_type" and records and all(_two_drives(r) for r in records):
        options = TWO_DRIVES
    return about(pick(options, lang, seed), records, lang)


def best_price(records: list[dict], lang: str = "en", seed: int = 0) -> str:
    return about(pick(BEST_PRICE, lang, seed), records, lang)


def shorthand(price: float) -> str:
    """Trade shorthand: 17500 → 17.5k, 18000 → 18k, 9850 → 9,850."""
    p = int(price)
    return f"{p / 1000:g}k" if p % 100 == 0 else f"{p:,}"


def counter_prices(record: dict, gst_divisors: dict[str, float], opening_factor: float, tolerance_pct: float,
                   walk_away_factor: float | None) -> tuple[float, float] | None:
    """(counter, walk-away) per piece in the trader's GST terms, from the cash target the ratio compares with.
    The counter is rounded down to 100, so it never exceeds the walk-away. None without a target."""
    target = record.get("target_inr")
    if not target:
        return None
    divisor = gst_divisors.get(record.get("gst_terms") or "unknown", 1.0)
    walk_away = target * (walk_away_factor or 1 + tolerance_pct / 100) * divisor
    counter = math.floor(min(target * opening_factor * divisor, walk_away) / 100) * 100
    return counter, walk_away


def counter(lines: list[tuple[dict, float]], confirmation: str, lang: str = "en", seed: int = 0,
            again: bool = False) -> str:
    """NJT's price: one item in a sentence (the message quotes the trader's offer), several one line each, named.
    again: our earlier counter stands (every counter is at target, so the price is the same)."""
    words = GST_WORDS.get(lang, GST_WORDS["en"])

    def price(record: dict, value: float) -> str:
        return f"{shorthand(value)}/pc{words.get(record.get('gst_terms') or '', '')}"
    if len(lines) == 1:
        record, value = lines[0]
        return pick(COUNTER_AGAIN if again else COUNTER_ONE, lang, seed).format(price=price(record, value),
                                                                               confirmation=confirmation)
    body = "\n".join(f"{label(r)}: {price(r, v)}" for r, v in lines)
    return pick(COUNTER_MANY, lang, seed).format(confirmation=confirmation) + "\n" + body


# --- pushes (B3, spec §12): the templates' wording lives in Meta (docs/WHATSAPP_TEMPLATES.md); these previews are
# what the outbox and the Pushes tab record. The free-text replies below are sent inside the 24-hour window.
PUSH_PREVIEW = ("Hi {name}, NewJaisa is buying: {summary}. Please reply with model, config, condition "
                "(Grade A or As Is), quantity and your price.")
FOLLOW_UP_PREVIEW = "Hi {name}, checking again on our requirement: {summary}. Do you have stock? Reply with price and quantity."
REQUIREMENT_LIST = {"en": "We're buying these right now:\n{lines}\nSend model, config, condition (Grade A or as-is), qty and your rate.",
                    "hi": "Abhi humein ye chahiye:\n{lines}\nModel, config, condition (Grade A ya as-is), qty aur rate bhejiye."}
OPT_OUT = {"en": "Ok, no more requirement messages from us. You can still send offers here anytime.",
           "hi": "Theek hai, ab requirement messages nahi bhejenge. Offers kabhi bhi yahan bhej sakte hain."}


def requirement_list(lines: list[str], lang: str = "en") -> str:
    return REQUIREMENT_LIST.get(lang, REQUIREMENT_LIST["en"]).format(lines="\n".join(f"- {line}" for line in lines))
