"""Sync WhatsApp messages and Traders between njt-purchase-agent-NJT and NJT's ERP."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from purchase_agent.config import Settings, get_secrets

SYNC_METHOD_PREFIX = "/api/method/nj_features.purchase.agent_sync."
BOT_API_PREFIX = "/api/method/nj_features.purchase.bot_api."
_CURSOR_KEY = "last_erp_msg_rowid"


def _erp_client_config(s: Settings) -> tuple[dict[str, str] | None, str, float]:
    headers = _erp_headers()
    erp_cfg = s.erp_pricing if isinstance(s.erp_pricing, dict) else vars(s.erp_pricing)
    base_url = (erp_cfg.get("base_url") or "").strip().rstrip("/")
    timeout = float(erp_cfg.get("timeout_seconds") or 8)
    return headers, base_url, timeout


def _post_bot_api(
    s: Settings,
    method: str,
    data: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    headers, base_url, timeout = _erp_client_config(s)
    if not headers or not base_url:
        return {"ok": False, "skipped": True}
    url = f"{base_url}{BOT_API_PREFIX}{method}"
    with httpx.Client(timeout=timeout, transport=transport) as client:
        resp = client.post(url, data=data or {}, headers=headers)
        resp.raise_for_status()
        msg = resp.json().get("message")
        return msg if isinstance(msg, dict) else {"ok": True, "message": msg}


def get_bot_data_source(
    s: Settings,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Read Purchase Settings.bot_data_source from ERP; fallback safely to 'Sheets Only'."""
    try:
        ctrl = _post_bot_api(s, "get_controls", transport=transport)
        mode = str(ctrl.get("bot_data_source") or "").strip()
        if mode in ("Sheets Only", "Sheets + ERP Mirror", "ERP Primary"):
            return mode
    except Exception:
        pass
    return "Sheets Only"


def _erp_headers() -> dict[str, str] | None:
    key = get_secrets().erp_mcp_api_key
    if not key:
        return None
    val = key.get_secret_value()
    return {"X-Purchase-Agent-Key": val, "X-Bot-Key": val}


def _phone_from_chat_id(chat_id: str) -> str:
    digits = re.sub(r"\D", "", chat_id or "")
    return digits


def _get_conn(db_obj: Any):
    return getattr(db_obj, "db", None) or getattr(db_obj, "conn", None)


def push_messages_to_erp(
    s: Settings,
    db: Any,
    batch_size: int = 50,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, int]:
    """Push newly recorded WhatsApp messages from SQLite to ERP's Agent Activity Log."""
    headers = _erp_headers()
    erp_cfg = s.erp_pricing if isinstance(s.erp_pricing, dict) else vars(s.erp_pricing)
    base_url = (erp_cfg.get("base_url") or "").strip().rstrip("/")
    timeout = float(erp_cfg.get("timeout_seconds") or 8)
    conn = _get_conn(db)
    if not headers or not base_url or conn is None:
        return {"pushed": 0, "skipped": 0}

    conn.execute("CREATE TABLE IF NOT EXISTS erp_sync_state (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute("SELECT value FROM erp_sync_state WHERE key = ?", (_CURSOR_KEY,)).fetchone()
    last_rowid = int(row[0]) if row and row[0] else 0

    rows = conn.execute(
        """
        SELECT rowid, message_id, chat_id, sent_at, direction, body
        FROM messages
        WHERE rowid > ?
        ORDER BY rowid ASC
        LIMIT ?
        """,
        (last_rowid, batch_size),
    ).fetchall()
    if not rows:
        return {"pushed": 0, "skipped": 0}

    payload_msgs = []
    max_rowid = last_rowid
    for rowid, msg_id, chat_id, sent_at, direction, body_json in rows:
        max_rowid = max(max_rowid, int(rowid))
        if "@g.us" in (chat_id or ""):
            continue
        try:
            body = json.loads(body_json or "{}")
        except ValueError:
            body = {}
        text = (body.get("text") or "").strip()
        media_url = ""
        attachments = body.get("attachments") or []
        if attachments and isinstance(attachments, list):
            media_url = str(attachments[0].get("drive_url") or attachments[0].get("url") or "")
        if not text and not media_url:
            continue

        dir_norm = "Inbound" if str(direction or "").lower() in ("in", "inbound") else "Outbound"
        phone = str(body.get("from_number") or _phone_from_chat_id(chat_id))
        payload_msgs.append(
            {
                "external_id": msg_id,
                "phone": phone,
                "sender_name": body.get("sender_name") or "",
                "direction": dir_norm,
                "source": "trader" if dir_norm == "Inbound" else ("buyer" if body.get("is_echo") else "agent"),
                "message": text,
                "media_url": media_url,
                "timestamp": (sent_at or "").replace("T", " ")[:19],
            }
        )

    if payload_msgs:
        url = f"{base_url}{SYNC_METHOD_PREFIX}ingest_whatsapp_messages"
        with httpx.Client(timeout=timeout, transport=transport) as client:
            resp = client.post(url, data={"messages": json.dumps(payload_msgs)}, headers=headers)
            resp.raise_for_status()

    conn.execute(
        "INSERT OR REPLACE INTO erp_sync_state (key, value) VALUES (?, ?)",
        (_CURSOR_KEY, str(max_rowid)),
    )
    if getattr(conn, "in_transaction", False):
        conn.commit()
    return {"pushed": len(payload_msgs), "skipped": len(rows) - len(payload_msgs)}


def sync_traders_to_erp(
    s: Settings,
    traders: list[dict[str, Any]],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Push Traders tab flags (`agent_enabled`, `opted_in`, `auto_counter`, `lot_seller`, `language`) to ERP."""
    headers = _erp_headers()
    erp_cfg = s.erp_pricing if isinstance(s.erp_pricing, dict) else vars(s.erp_pricing)
    base_url = (erp_cfg.get("base_url") or "").strip().rstrip("/")
    timeout = float(erp_cfg.get("timeout_seconds") or 8)
    if not headers or not base_url or not traders:
        return {"ok": False, "updated": 0, "created": 0}

    url = f"{base_url}{SYNC_METHOD_PREFIX}sync_traders"
    with httpx.Client(timeout=timeout, transport=transport) as client:
        resp = client.post(url, data={"traders": json.dumps(traders)}, headers=headers)
        resp.raise_for_status()
        return resp.json().get("message") or {"ok": True}


def mirror_trader_groups_to_erp(
    s: Settings,
    groups: list[dict[str, Any]],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, int]:
    """Mirror Trader Groups rows to ERP Trader Group DocType."""
    headers, base_url, _ = _erp_client_config(s)
    if not headers or not base_url or not groups:
        return {"synced": 0, "errors": 0}
    synced = 0
    errors = 0
    for g in groups:
        gid = str(g.get("group_id") or "").strip()
        if not gid:
            continue
        item_groups = g.get("item_groups")
        if item_groups is None:
            igs = [k for k in ("laptop", "desktop", "mac", "chromebook", "aio") if str(g.get(k) or "").strip().lower() in ("1", "true", "yes")]
            item_groups = ", ".join(igs)
        payload = {
            "group_id": gid,
            "group_name": g.get("group_name") or gid,
            "trader_numbers": g.get("trader_numbers") or "",
            "njt_members": g.get("njt_members") or "",
            "invite_link": g.get("invite_link") or "",
            "members_joined": g.get("members_joined") or 0,
            "opted_in": 1 if str(g.get("opted_in") or "").strip().lower() in ("1", "true", "yes") else 0,
            "pilot": 1 if str(g.get("pilot") or "").strip().lower() in ("1", "true", "yes") else 0,
            "agent_enabled": 1 if str(g.get("agent_enabled") or "").strip().lower() in ("1", "true", "yes") else 0,
            "lot_seller": 1 if str(g.get("lot_seller") or "").strip().lower() in ("1", "true", "yes") else 0,
            "auto_counter": 1 if str(g.get("auto_counter") or "").strip().lower() in ("1", "true", "yes") else 0,
            "language": g.get("language") or "",
            "paused_until": g.get("paused_until") or "",
            "item_groups": item_groups,
            "notes": g.get("notes") or "",
        }
        try:
            _post_bot_api(s, "upsert_trader_group", data=payload, transport=transport)
            synced += 1
        except Exception:
            errors += 1
    return {"synced": synced, "errors": errors}


def mirror_records_to_erp(
    s: Settings,
    records: list[Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, int]:
    """Mirror parsed offer/lot Records to ERP Purchase Bid via bot_api.upsert_lot_bid."""
    headers, base_url, _ = _erp_client_config(s)
    if not headers or not base_url or not records:
        return {"synced": 0, "errors": 0}
    synced = 0
    errors = 0
    for rec in records:
        d = rec.model_dump() if hasattr(rec, "model_dump") else dict(rec)
        phone = _phone_from_chat_id(str(d.get("trader_phone") or d.get("chat_id") or ""))
        item = str(d.get("item") or d.get("config") or "").strip()
        if not phone or not item:
            continue
        gst_raw = str(d.get("gst_terms") or "").lower()
        billing_mode = "Cash" if any(k in gst_raw for k in ("non", "cash", "without")) else "GST"
        line = {
            "claimed_item": item,
            "claimed_config": str(d.get("config") or ""),
            "grade": str(d.get("condition") or "Either"),
            "qty": d.get("qty") or 1,
            "rate": d.get("their_price") or 0,
            "billing_mode": billing_mode,
            "floor": d.get("floor") or 0,
            "target": d.get("target") or d.get("target_price") or 0,
            "ceiling": d.get("ceiling") or 0,
        }
        payload = {
            "phone": phone,
            "billing_mode": billing_mode,
            "lines": json.dumps([line]),
            "source_message_id": d.get("message_id") or d.get("offer_id") or "",
            "offer_tags": d.get("flags") or "",
        }
        try:
            res = _post_bot_api(s, "upsert_lot_bid", data=payload, transport=transport)
            synced += 1
            bid_name = (res or {}).get("bid") if isinstance(res, dict) else None
            outcome = str(d.get("outcome") or "").strip().lower()
            if bid_name and outcome in ("winning", "won", "lost", "rejected"):
                mapped = "Approved" if outcome in ("winning", "won") else "Rejected"
                try:
                    _post_bot_api(
                        s,
                        "update_bid_outcome",
                        data={
                            "bid_name": bid_name,
                            "status": mapped,
                            "notes": str(d.get("reason") or ""),
                            "offer_tags": str(d.get("flags") or ""),
                        },
                        transport=transport,
                    )
                except Exception:
                    pass
        except Exception:
            errors += 1
    return {"synced": synced, "errors": errors}


def mirror_reviews_to_erp(
    s: Settings,
    reviews: list[dict[str, Any]],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, int]:
    """Mirror Approval / Question / Escalation items to ERP Agent Review."""
    headers, base_url, _ = _erp_client_config(s)
    if not headers or not base_url or not reviews:
        return {"synced": 0, "errors": 0}
    synced = 0
    errors = 0
    for r in reviews:
        payload = {
            "review_type": r.get("review_type") or "Approval",
            "phone_number": _phone_from_chat_id(str(r.get("phone_number") or r.get("trader_phone") or "")),
            "reason": r.get("reason") or "",
            "summary": r.get("summary") or "",
            "next_step": r.get("next_step") or "",
            "action": r.get("action") or "",
            "mode": r.get("mode") or "",
            "channel": r.get("channel") or "",
            "draft_text": r.get("draft_text") or "",
        }
        try:
            _post_bot_api(s, "create_review", data=payload, transport=transport)
            synced += 1
        except Exception:
            errors += 1
    return {"synced": synced, "errors": errors}


def fetch_erp_tabs(
    s: Settings,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Read Control, Traders, Trader Groups, Approve Replies, and FAQ from ERP for ERP Primary mode."""
    from purchase_agent.njt.decide import CONTROL, FAQ_TAB, LOTS, PENDING_REPLIES, TRADER_GROUPS_TAB

    ctrl = _post_bot_api(s, "get_controls", transport=transport) or {}
    traders_res = _post_bot_api(s, "get_traders", transport=transport) or {}
    groups_res = _post_bot_api(s, "get_trader_groups", data={"only_enabled": 0}, transport=transport) or {}
    approved_res = _post_bot_api(s, "fetch_approved", transport=transport) or {}
    faq_res = _post_bot_api(s, "get_faq", transport=transport) or {}

    sending = "true" if ctrl.get("agent_sending_enabled") else "false"
    approved_rows = []
    for r in (approved_res.get("approved") or []):
        approved_rows.append({
            "reply_id": r.get("name") or "",
            "chat_id": r.get("phone_number") or "",
            "text": r.get("text_to_send") or "",
            "approve": "true",
        })

    faq_rows = []
    for f in (faq_res.get("faqs") or []):
        faq_rows.append({
            "question": f.get("question") or "",
            "answer": f.get("answer") or "",
            "answer_hinglish": f.get("answer_hinglish") or "",
        })

    return {
        CONTROL.name: [{"sending_enabled": sending}],
        "Traders": list(traders_res.get("traders") or []),
        TRADER_GROUPS_TAB: list(groups_res.get("groups") or []),
        PENDING_REPLIES.name: approved_rows,
        FAQ_TAB: faq_rows,
        LOTS: [],
    }


def run_shadow_mirror(
    s: Settings,
    store: Any,
    records: list[Any] | None = None,
    traders: list[dict[str, Any]] | None = None,
    trader_groups: list[dict[str, Any]] | None = None,
    reviews: list[dict[str, Any]] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """
    Dynamic shadow-mode ERP mirror gated by Purchase Settings.bot_data_source.
    Never raises: failures are counted so live Google Sheets operations stay zero-risk.
    """
    mode = get_bot_data_source(s, transport=transport)
    if mode == "Sheets Only":
        return {"mode": mode, "skipped": True}

    out: dict[str, Any] = {"mode": mode, "skipped": False}
    try:
        out["messages"] = push_messages_to_erp(s, store, transport=transport)
    except Exception as e:
        out["messages_error"] = str(e)

    if traders:
        try:
            out["traders"] = sync_traders_to_erp(s, traders, transport=transport)
        except Exception as e:
            out["traders_error"] = str(e)

    if trader_groups:
        out["trader_groups"] = mirror_trader_groups_to_erp(s, trader_groups, transport=transport)

    if records:
        out["records"] = mirror_records_to_erp(s, records, transport=transport)

    if reviews:
        out["reviews"] = mirror_reviews_to_erp(s, reviews, transport=transport)

    return out
