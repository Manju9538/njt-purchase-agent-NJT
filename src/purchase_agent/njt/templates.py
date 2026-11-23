"""NJT's WhatsApp templates on Meta (DEC-126): their review status, and submitting any the account lacks.

    uv run python -m purchase_agent.njt.templates --status    # read only: each template's status and category
    uv run python -m purchase_agent.njt.templates --submit    # submits the ones not on the account yet

The wording is docs/WHATSAPP_TEMPLATES.md's, word for word, and must stay so: a change there is a change here, and a
template already on the account is changed in WhatsApp Manager, not resubmitted. Meta's rules (templates/overview and
template-categorization, checked 16 Nov 2026): POST /{whatsapp-account-id}/message_templates with name, language,
category, parameter_format positional and components, sample values for each {{n}}; a body may not end with a
variable, and needs enough words for its variables; review takes up to 24 hours; Meta may move a template to
marketing, which the config records (pushes.categories). Uses channel.meta.waba_id and META_ACCESS_TOKEN.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from purchase_agent.config import get_secrets, get_settings

STOP = {"type": "FOOTER", "text": "Reply STOP to stop these messages"}
BUTTONS = {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": t}
                                          for t in ("Stock hai", "Stock nahi hai", "Stop messages")]}
LIST = "Dell/HP i5 8th/10th 50 pcs | HP 840 G5/G6 i5 40 pcs | +2 more, reply LIST"  # invented samples
SHEET = "https://docs.google.com/spreadsheets/d/example"
HEADER = {"type": "HEADER", "format": "TEXT", "text": "NewJaisa requirements"}
LINES = ("Dell Latitude 5490/5400 i5 8th 50 pcs", "HP EliteBook 840 G5/G6 i5 8th 40 pcs",  # invented samples
         "(Urgent) Lenovo ThinkPad T480 i5 8th 20 pcs", "HP ProBook 440 G8 i5 11th 30 pcs", "Dell/HP i5 10th 25 pcs",
         "Lenovo ThinkPad E14 i5 10th 15 pcs", "desktop Dell OptiPlex 7070 i5 9th 10 pcs")


def _body(text: str, *samples: str) -> dict:
    assert text.count("{{") == len(samples), text
    return {"type": "BODY", "text": text, "example": {"body_text": [list(samples)]}}


def _list(n: int) -> dict:
    """The requirement list one per line, numbered (18 Nov): a variable can't hold a line break or be sent
    empty, so the lines are the template's own and there is one template per list length, 1 to 7
    (pushes.max_requirements_per_push); one wording whatever the hour, {{2}} the time of day."""
    lines = "\n".join(f"{i}. {{{{{i + 2}}}}}" for i in range(1, n + 1))
    return _body("Hi {{1}} ji, {{2}}! Hamari requirements ye hain:\n\n" + lines + "\n\nAapke paas stock ho to model, "
                 "config, condition (Grade A ya as-is), qty aur rate yahin bhejiye. Poori list ke liye LIST likhiye.",
                 "Ramesh", "good morning", *LINES[:n])


def _intro_list(n: int) -> dict:
    """DEC-162: the same list, introducing NewJaisa first (NJT, 21 Nov): who is writing and what it buys."""
    lines = "\n".join(f"{i}. {{{{{i + 2}}}}}" for i in range(1, n + 1))
    return _body("Hi {{1}} ji, {{2}}! NewJaisa Technologies, Bangalore se: hum used laptops aur desktops bulk mein "
                 "khareedte hain. Hamari requirements ye hain:\n\n" + lines + "\n\nAapke paas stock ho to model, "
                 "config, condition (Grade A ya as-is), qty aur rate yahin bhejiye. Poori list ke liye LIST likhiye.",
                 "Ramesh", "good morning", *LINES[:n])


GROUP_STOP = {"type": "FOOTER", "text": "Reply STOP to stop requirement messages in this group"}


def _group_list(n: int) -> dict:
    """DEC-146: the list for a trader's group, text only: Meta sends no interactive message (quick-reply buttons) to
    a group. Its own words and footer, since Meta refuses a template whose body and footer repeat another's."""
    lines = "\n".join(f"{i}. {{{{{i + 2}}}}}" for i in range(1, n + 1))
    return _body("Namaste {{1}} ji, {{2}}! Is group ke liye NewJaisa ki requirements:\n\n" + lines + "\n\nStock ho to "
                 "model, config, condition (Grade A ya as-is), qty aur rate isi group mein bhejiye. Poori list chahiye "
                 "to LIST likhiye.", "Ramesh", "good morning", *LINES[:n])


TEMPLATES = {  # name: (the category asked for, components); Meta approved all six as marketing on 16 Nov 2026
    "njt_intro_requirements": ("MARKETING", [_body(
        "Namaste {{1}} ji! Ye NewJaisa ka naya purchase number hai, please save kar lijiye. Aaj ki requirements: {{2}}. "
        "Stock ho to model, config, condition (Grade A ya as-is), qty aur rate yahin bhejiye.", "Ramesh", LIST), STOP, BUTTONS]),
    "njt_daily_requirements": ("MARKETING", [_body(
        "Good morning {{1}} ji! Aaj ki requirements: {{2}}. Stock ho to model, config, condition (Grade A ya as-is), qty "
        "aur rate bhejiye. Aaj kuch units close karte hain!", "Ramesh", LIST), STOP, BUTTONS]),
    "njt_new_requirements": ("MARKETING", [_body(
        "Hi {{1}} ji, {{2}}! Nayi requirement: {{3}}. Stock ho to rate aur qty bhejiye, jaldi close karna hai.",
        "Ramesh", "good afternoon", "(Urgent) HP 840 G6 i5 8th 30 pcs | Lenovo T480 i5 8th 20 pcs"), STOP, BUTTONS]),
    "njt_offer_followup": ("UTILITY", [_body(
        "Hi {{1}}, about your {{2}}: our rate was Rs {{3}}/pc, subject to confirmation. Let us know if it works.",
        "Ramesh", "Dell 5490 i5 8th 8/256, 60 pcs", "16,500")]),
    "njt_buyer_alert": ("UTILITY", [_body(
        "NJT purchase agent: {{1}} need you. Open the sheet {{2}} to see them.",
        "3 escalations, 2 trader questions, 1 reply to approve or send", SHEET)]),
    "njt_daily_summary": ("UTILITY", [_body(
        "Good morning! NJT purchase agent summary for {{1}}: {{2}}. Open the sheet {{3}} to see the details.",
        "18 Oct", "42 offer items, 6 Winning, 3 Lost, 5 escalated, 81% handled by the agent", SHEET)]),
    **{f"njt_requirement_list_{n}": ("MARKETING", [HEADER, _list(n), STOP, BUTTONS]) for n in range(1, 8)},  # 18 Nov
    **{f"njt_requirement_intro_{n}": ("MARKETING", [HEADER, _intro_list(n), STOP, BUTTONS]) for n in range(1, 8)},  # DEC-162
    **{f"njt_group_list_{n}": ("MARKETING", [HEADER, _group_list(n), GROUP_STOP]) for n in range(1, 8)},  # DEC-146
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="NJT's WhatsApp templates on Meta: status, or submit the missing ones.")
    ap.add_argument("--submit", action="store_true", help="submit the templates the account doesn't have yet")
    ap.add_argument("--status", action="store_true", help="each template's review status and category (the default)")
    args = ap.parse_args()
    s, token = get_settings(), get_secrets().meta_access_token
    m = s.channel["meta"]
    if not (token and m.get("waba_id")):
        raise SystemExit("META_ACCESS_TOKEN and channel.meta.waba_id are needed")
    base = f"{m['graph_url'].rstrip('/')}/{m['api_version']}/{m['waba_id']}/message_templates"
    http = httpx.Client(timeout=30, headers={"Authorization": f"Bearer {token.get_secret_value()}"})
    listed = http.get(base, params={"fields": "name,status,category,previous_category,language", "limit": 200})
    if listed.status_code >= 400:
        raise SystemExit(f"Meta refused the listing ({listed.status_code}): {(listed.json().get('error') or {}).get('message')}")
    have = {t["name"]: t for t in listed.json().get("data", []) if t.get("language") == "en"}
    language = s.pushes.get("language", "en")
    for name, (category, components) in TEMPLATES.items():
        t = have.get(name)
        if t:
            moved = f" (asked {t['previous_category'].lower()})" if t.get("previous_category") else ""
            print(f"{name}: {t['status'].lower()}, {t['category'].lower()}{moved}")
        elif args.submit:
            r = http.post(base, json={"name": name, "language": language, "category": category,
                                      "parameter_format": "positional", "components": components})
            answer = r.json()
            print(f"{name}: submitted, {answer.get('status', '').lower()}" if r.status_code < 400 else
                  f"{name}: refused: {(answer.get('error') or {}).get('error_user_msg') or (answer.get('error') or {}).get('message')}")
        else:
            print(f"{name}: not on the account (--submit sends it)")


if __name__ == "__main__":
    main()
