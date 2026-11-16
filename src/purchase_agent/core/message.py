"""The Message record shared by the offline (export) and live (webhook) paths. Spec §6.1.

Client-agnostic: the business's own people have sender_role "staff"; the other side is "trader".
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

SenderRole = Literal["trader", "staff", "agent", "system", "unknown"]
MsgType = Literal["text", "image", "document", "audio", "video", "sticker", "system", "other"]
AttachmentKind = Literal["photo", "pdf", "spreadsheet", "voice", "video", "other"]


class Message(BaseModel):
    message_id: str
    source: Literal["export", "live"]
    chat_id: str
    chat_name: str
    sender: str | None
    sender_phone: str | None = None
    sender_role: SenderRole
    direction: Literal["inbound", "outbound", "echo"] | None
    sent_at: datetime
    text: str
    msg_type: MsgType
    attachment_kind: AttachmentKind | None = None
    media_ref: str | None = None
    sender_id: str | None = None  # the provider's own id for the sender (Meta's business-scoped user id): in a group,
    # the one id Meta always gives (DEC-125)
    file_name: str | None = None  # a document's own name as the sender's app gave it ("Lot 654.xlsx"), when known
    forwarded: bool | None = None  # True when an export shows "[Forwarded]"; None when it can't tell
    reply_to: str | None = None
    edited: bool = False
    deleted: bool = False
    source_file: str | None = None
    line_no: int | None = None
