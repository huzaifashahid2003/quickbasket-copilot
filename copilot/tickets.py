"""SQLite-backed support ticket desk."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii

REASONS = {
    "not_found": "normal",
    "asked_for_human": "normal",
    "refund_review": "high",
    "safety": "urgent",
    "legal": "high",
    "chat_flagged": "high",
    "tool_error": "normal",
}
STATUSES = ("open", "in_progress", "waiting_on_customer", "resolved", "closed")
MOVES = {
    "open": {"in_progress", "waiting_on_customer", "resolved"},
    "in_progress": {"waiting_on_customer", "resolved"},
    "waiting_on_customer": {"in_progress", "resolved"},
    "resolved": {"closed", "in_progress"},
    "closed": set(),
}
_PRIORITY = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
_CATEGORIES = {
    "order_status",
    "refund",
    "delivery_problem",
    "product_question",
    "complaint",
    "other",
}


class TicketDesk:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._memory_uri: str | None = None
        self._memory_anchor: sqlite3.Connection | None = None
        if db_path == ":memory:":
            self._memory_uri = f"file:ticketdesk_{id(self)}?mode=memory&cache=shared"
            self._memory_anchor = sqlite3.connect(self._memory_uri, uri=True)
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL,
                order_id TEXT, category TEXT NOT NULL, priority TEXT NOT NULL,
                status TEXT NOT NULL, reason TEXT NOT NULL, summary TEXT NOT NULL,
                chat_summary TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, staff_reply TEXT NOT NULL,
                internal_note TEXT NOT NULL, refund TEXT)""")
            db.execute("CREATE TABLE IF NOT EXISTS ticket_sequence (id INTEGER PRIMARY KEY AUTOINCREMENT)")

    def _connect(self) -> sqlite3.Connection:
        if self._memory_uri is not None:
            db = sqlite3.connect(self._memory_uri, uri=True)
        else:
            db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return db

    def create(
        self,
        customer_id: str,
        reason: str,
        summary: str,
        category: str = "other",
        priority: str | None = None,
        order_id: str | None = None,
        chat_summary: str = "",
        refund: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if reason not in REASONS:
            return {"ok": False, "error": "Invalid ticket reason."}
        if not isinstance(summary, str) or not 1 <= len(summary) <= 200:
            return {"ok": False, "error": "Ticket summary must contain 1 to 200 characters."}
        if category not in _CATEGORIES:
            return {"ok": False, "error": "Ticket category is invalid."}
        if priority is not None and priority not in _PRIORITY:
            return {"ok": False, "error": "Ticket priority is invalid."}
        if order_id is not None and not isinstance(order_id, str):
            return {"ok": False, "error": "Ticket order ID is invalid."}
        if not isinstance(chat_summary, str):
            return {"ok": False, "error": "Ticket chat summary is invalid."}

        safe_summary = mask_pii(summary)
        safe_chat_summary = mask_pii(chat_summary)[:500]
        issue_key = " ".join(safe_summary.casefold().split())
        with self._connect() as db:
            if order_id is not None:
                existing = db.execute(
                    "SELECT * FROM tickets WHERE customer_id=? AND order_id=? "
                    "AND status NOT IN ('resolved','closed') ORDER BY created_at",
                    (customer_id, order_id),
                ).fetchall()
            else:
                existing = db.execute(
                    "SELECT * FROM tickets WHERE customer_id=? AND reason=? "
                    "AND order_id IS NULL AND status NOT IN ('resolved','closed') "
                    "ORDER BY created_at",
                    (customer_id, reason),
                ).fetchall()
            matching = next(
                (
                    row
                    for row in existing
                    if " ".join(str(row["summary"]).casefold().split()) == issue_key
                ),
                None,
            )
        if matching is not None:
            ticket_id = str(matching["ticket_id"])
            self.add_note(ticket_id, safe_summary)
            return {
                "ok": True,
                "ticket_id": ticket_id,
                "status": str(matching["status"]),
                "existing": True,
            }

        required = REASONS[reason]
        chosen = priority if priority in _PRIORITY and _PRIORITY[priority] > _PRIORITY[required] else required
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute("INSERT INTO ticket_sequence DEFAULT VALUES")
            number = int(db.execute("SELECT last_insert_rowid()").fetchone()[0])
            ticket_id = f"T-{number:04d}"
            db.execute("INSERT INTO tickets VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, '', '', ?)",
                       (ticket_id, customer_id, order_id, category, chosen, reason, safe_summary,
                        safe_chat_summary, now, now, json.dumps(refund) if refund else None))
        return {"ok": True, "ticket_id": ticket_id, "status": "open", "existing": False}

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM tickets WHERE ticket_id=?", (ticket_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        if result["refund"]:
            result["refund"] = json.loads(result["refund"])
        return result

    def list_refunds(self) -> list[dict[str, Any]]:
        return []

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT ticket_id,status,summary,order_id,staff_reply FROM tickets WHERE customer_id=?", (customer_id,)).fetchall()
        return [dict(row) for row in rows]

    def open_tickets(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM tickets WHERE status NOT IN ('resolved','closed') ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, created_at").fetchall()
        return [dict(row) for row in rows]

    def set_status(self, ticket_id: str, status: str) -> dict[str, Any]:
        ticket = self.get(ticket_id)
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if status not in MOVES.get(ticket["status"], ()):
            return {"ok": False, "error": "Invalid status transition."}
        with self._connect() as db:
            db.execute("UPDATE tickets SET status=?,updated_at=? WHERE ticket_id=?", (status, datetime.now(timezone.utc).isoformat(), ticket_id))
        return {"ok": True}

    def reply(self, ticket_id: str, text: str) -> dict[str, Any]:
        ticket = self.get(ticket_id)
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if ticket["status"] in {"resolved", "closed"}:
            return {"ok": False, "error": "Invalid status transition."}
        with self._connect() as db:
            db.execute("UPDATE tickets SET staff_reply=?,status='waiting_on_customer',updated_at=? WHERE ticket_id=?", (text, datetime.now(timezone.utc).isoformat(), ticket_id))
        return {"ok": True}

    def add_note(self, ticket_id: str, text: str) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("UPDATE tickets SET internal_note=CASE WHEN internal_note='' THEN ? ELSE internal_note || char(10) || ? END WHERE ticket_id=?", (text, text, ticket_id))
        return {"ok": True}


_SAFETY_WORDS = (
    "fire", "smoke", "spark", "sparks", "shock", "burn", "burnt", "poison",
    "poisoning", "vomit", "vomiting", "sick", "hospital", "aag", "dhuan",
    "dhuaan", "bimar", "bimaar", "ulti",
)
_LEGAL_WORDS = (
    "lawyer", "wakeel", "court", "police", "legal", "viral", "social media",
    "facebook", "tiktok",
)
_HUMAN_PHRASES = (
    "human",
    "real person",
    "talk to someone",
    "talk to a person",
    "customer care",
    "manager",
    "agent se baat",
    "insaan se baat",
    "kisi se baat",
    "banday se baat",
)


def _contains_whole_word(text: str, words: tuple[str, ...]) -> bool:
    return any(
        re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) is not None
        for word in words
    )


def detect_handover(text: str) -> str | None:
    lowered = " ".join(str(text).casefold().split())
    if _contains_whole_word(lowered, _SAFETY_WORDS):
        return "safety"
    if _contains_whole_word(lowered, _LEGAL_WORDS):
        return "legal"
    return "asked_for_human" if any(phrase in lowered for phrase in _HUMAN_PHRASES) else None


def approve_refund_ticket(desk: TicketDesk, store: Any, ticket_id: str) -> dict[str, Any]:
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "Ticket not found."}
    refund = ticket.get("refund")
    if not isinstance(refund, dict):
        return {"ok": False, "error": "Ticket is not a refund review."}
    if ticket.get("status") in {"resolved", "closed"}:
        return {"ok": False, "error": "Ticket is already resolved or closed."}
    result = store.issue_refund(
        str(ticket.get("order_id") or ""),
        str(refund.get("sku") or ""),
        str(refund.get("refund_reason") or ""),
    )
    if not result.get("ok"):
        return {"ok": False, "error": str(result.get("error", "Refund is not eligible."))}
    status = desk.set_status(ticket_id, "resolved")
    if not status.get("ok"):
        return {"ok": False, "error": str(status.get("error", "Ticket could not be resolved."))}
    return {"ok": True, "refund_id": result["refund_id"], "amount": result["amount"]}


def reject_refund_ticket(desk: TicketDesk, ticket_id: str, reason: str) -> dict[str, Any]:
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "Ticket not found."}
    if not isinstance(ticket.get("refund"), dict):
        return {"ok": False, "error": "Ticket is not a refund review."}
    reply = desk.reply(ticket_id, reason)
    if not reply.get("ok"):
        return reply
    return desk.set_status(ticket_id, "resolved")
