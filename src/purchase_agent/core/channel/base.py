"""What the live path needs from a WhatsApp provider (spec §11). One adapter per provider; nothing after the
adapter knows which provider it is.

Webhook kinds: "inbound" (a contact's message), "echo" (a message the business sent from the WhatsApp Business
app, under coexistence), "delivery" and "seen" (reports on messages we sent). The provider is set up to call
one URL per kind, so the kind is known even when a payload's shape isn't documented.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from purchase_agent.core.message import Message

KINDS = ("inbound", "echo", "delivery", "seen")


@dataclass
class Status:
    """A report on a message we sent: delivered, seen, failed..."""

    provider_message_id: str
    status: str
    at: str | None = None
    error: str | None = None


@dataclass
class Skipped:
    """An item in a webhook body that isn't ours to record, e.g. a message to another number on the account."""

    reason: str


@dataclass
class GroupEvent:
    """Something that happened to a group (Meta's Groups API): created with its invite link, a join request, a
    member added or removed, settings changed, suspended. Not a message: kept for the group setup, no record."""

    group_id: str
    type: str
    details: dict
    at: str | None = None


@dataclass
class Unreadable:
    """An item of a webhook body that couldn't be read; the others in the body are still used."""

    index: int
    error: str


class Channel(Protocol):
    name: str

    def parse(self, kind: str, payload: dict) -> list[Message | Status | Skipped | Unreadable]:
        """A webhook body, item by item: Messages (inbound, echo), Statuses (delivery, seen), or why an item
        was skipped or couldn't be read."""

    def send_text(self, to: str, text: str, client_id: str | None = None, reply_to: str | None = None) -> str:
        """Send free text inside the 24-hour window; returns the provider's message id. client_id, when given,
        becomes the message's id, so a resend is recognisable. reply_to: the inbound message it quotes, as a person
        replies on WhatsApp. Only njt/conversation.py's send() calls it, after the guardrails."""

    def send_template(self, to: str, name: str, language: str, placeholders: list[str],
                      client_id: str | None = None, sender: str | None = None) -> str:
        """Send an approved template; returns the provider's message id. Only after the guardrails. sender: another
        number on the account (alerts), else the business number."""

    def fetch_media(self, url: str) -> tuple[bytes, str | None]:
        """Download an inbound file: (content, content type)."""
