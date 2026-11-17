"""WhatsApp alerts for NJT's buyers (DEC-049). The sheet stays the record; an alert only says that something needs a
person, with the sheet's link: a digest at most every alerts.every_minutes when there is new work (escalations,
traders' questions in Trader Questions, drafts waiting for a buyer, new Winning offers), and a summary of the day before,
once a day. Templates (business-initiated messages), counts only: never a price, a trader's name or a message.

Who gets them, alerts.sender → alerts.recipients, one of:
- the purchase number to each buyer's own WhatsApp;
- a second number on NJT's WhatsApp account to the purchase number itself, so alerts land in the WhatsApp Business app
  the buyers already use with traders (coexistence). The purchase number can't message itself: Meta's error 131021,
  "Sender and recipient phone number is the same". The jobs ignore what that second number sends and the buyers'
  replies to it: neither is a trader's message.
Every send passes guardrails.alert_problems (kill switch, the recipient list, Hard rule 1's allowlist while live
sending is off), outside alerts.quiet_hours, and is recorded before it goes, under its own id.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

import httpx

from purchase_agent.config import Settings, get_secrets
from purchase_agent.core.channel.base import Channel
from purchase_agent.core.store import Store
from purchase_agent.njt import guardrails


def _clock(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def quiet(now: datetime, hours: list[str] | None) -> bool:
    """Inside alerts.quiet_hours [start, end], which may run past midnight."""
    if not hours:
        return False
    start, end, t = _clock(hours[0]), _clock(hours[1]), now.time()
    return start <= t < end if start < end else t >= start or t < end


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class Alerts:
    def __init__(self, s: Settings, store: Store, channel: Channel) -> None:
        self.s, self.store, self.ch = s, store, channel
        self.a = s.alerts if hasattr(s, "alerts") else {}
        self.counts: dict[str, int] = {}

    @property
    def sender(self) -> str:
        """The number alerts come from: alerts.sender, else the purchase number."""
        return guardrails._digits(self.a.get("sender") or self.s.channel["number"])

    def _count(self, what: str) -> None:
        self.counts[what] = self.counts.get(what, 0) + 1

    def tick(self, now: datetime, sheet_switch: bool) -> None:
        """Each run: the digest when it's due and there's new work, the daily summary once its time has come."""
        if not self.a.get("enabled") or quiet(now, self.a.get("quiet_hours")):
            return
        self._approvals(now, sheet_switch)
        self._digest(now, sheet_switch)
        self._summary(now, sheet_switch)

    def _approvals(self, now: datetime, sheet_switch: bool) -> None:
        """DEC-068: a reply waiting for a buyer's approval holds a trader up, so it is alerted in the
        run it appears, not in the next digest; with the digest's template, counts only."""
        if not self.a.get("approvals_at_once", True):
            return
        waiting = self.store.approvals_waiting()
        if waiting and self._send("approval", self.a["templates"]["digest"],
                                  [_plural(len(waiting), "reply to approve", "replies to approve"), self._link()],
                                  now, sheet_switch):
            self.store.mark_alerted([("drafts", key) for key in waiting])  # the digest doesn't name them again

    def _digest(self, now: datetime, sheet_switch: bool) -> None:
        last = self.store.last_alert("digest")
        if last and now - datetime.fromisoformat(last) < timedelta(minutes=self.a["every_minutes"]):
            return
        new = self.store.new_work()  # what no alert has named yet
        words = {"escalations": ("escalation", "escalations"), "questions": ("trader question", "trader questions"),
                 "drafts": ("reply to approve or send", "replies to approve or send"),
                 "winning": ("new Winning offer to confirm", "new Winning offers to confirm"),
                 "lots": ("new lot to quote", "new lots to quote"),
                 "lot_notes": ("message about a lot", "messages about lots")}
        shown = [_plural(len(new[k]), *w) for k, w in words.items() if new[k]]
        if shown and self._send("digest", self.a["templates"]["digest"], [", ".join(shown), self._link()], now, sheet_switch):
            self.store.mark_alerted([(k, key) for k in words for key in new[k]])

    def _summary(self, now: datetime, sheet_switch: bool) -> None:
        at = _clock(self.a.get("daily_summary_at") or "09:00")
        if now.time() < at:
            return
        day = (now - timedelta(days=1)).date()
        last = self.store.last_alert("summary")
        if last and datetime.fromisoformat(last).date() == now.date():
            return
        start = datetime.combine(day, time(0), now.tzinfo)
        end = (start + timedelta(days=1)).isoformat()
        c = self.store.day_numbers(start.isoformat(), end)
        split = self.store.autonomy_counts(start.isoformat(), end)
        total = split["agent"] + split["person"]
        if not (any(c.values()) or total):  # a day with nothing in it: no summary
            return
        line = (f"{_plural(c['offers'], 'offer item', 'offer items')}, {c['winning']} Winning, {c['lost']} Lost, "
                f"{c['escalated']} escalated" + (f", {split['agent'] / total:.0%} handled by the agent" if total else ""))
        self._send("summary", self.a["templates"]["summary"], [f"{day:%d %b}", line, self._link()], now, sheet_switch)

    def _link(self) -> str:
        sheet = self.s.outputs.get("google_sheet_id")
        return f"https://docs.google.com/spreadsheets/d/{sheet}" if sheet else "the purchase sheet"

    def _send(self, kind: str, template: str, placeholders: list[str], now: datetime, sheet_switch: bool) -> int:
        """The alert to every recipient; how many it reached."""
        category = (self.s.pushes.get("categories") or {}).get(template)
        sent = 0
        for recipient in self.a.get("recipients") or []:
            alert_id = f"alert-{kind}-{now:%Y%m%d%H%M}-{guardrails._digits(recipient)[-4:]}"
            row = {"alert_id": alert_id, "kind": kind, "recipient": guardrails._digits(recipient), "template": template,
                   "text": " | ".join(placeholders), "created_at": now.isoformat(), "status": "sending",
                   "category": category, "cost_inr": (self.s.pushes.get("rates_inr") or {}).get(category)}
            if not self.store.add_alert(row):
                continue  # this alert was already made: a run that stopped half-way
            problems = guardrails.alert_problems(recipient, self.a.get("recipients") or [], self._switches(sheet_switch))
            if problems:
                self.store.update_alert(alert_id, status="blocked", detail="; ".join(problems)[:300])
                self._count("alerts blocked")
                continue
            try:
                provider_id = self.ch.send_template(recipient, template, self.a.get("language", "en"), placeholders,
                                                    client_id=alert_id, sender=self.sender)
            except httpx.HTTPStatusError as e:
                self.store.update_alert(alert_id, status="failed", detail=f"WhatsApp refused it: {e.response.status_code}")
                self._count("alerts failed")
                continue
            except Exception as e:  # no answer: it may have gone; never resent blindly
                self.store.update_alert(alert_id, status="unconfirmed", detail=type(e).__name__)
                self._count("alerts unconfirmed")
                continue
            self.store.update_alert(alert_id, status="sent", provider_message_id=provider_id)
            self._count(f"alerts sent ({kind})")
            sent += 1
        return sent

    def _switches(self, sheet_switch: bool) -> guardrails.AlertContext:
        c, secrets = self.s.channel, get_secrets()
        return guardrails.AlertContext(kill_env=secrets.agent_sending_enabled, kill_sheet=sheet_switch,
                                       live_sending=bool(c["live_sending"]),
                                       allowed=guardrails.test_numbers(c, getattr(secrets, "allowed_test_recipients", None)))
