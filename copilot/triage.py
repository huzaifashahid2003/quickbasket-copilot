"""Structured ticket triage and plain-Python priority rules."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel


class TicketTriage(BaseModel):
    category: Literal[
        "order_status",
        "refund",
        "delivery_problem",
        "product_question",
        "complaint",
        "other",
    ]
    priority: Literal["low", "normal", "high", "urgent"]
    language: Literal["english", "urdu", "roman_urdu", "mixed"]
    order_id: str | None = None
    summary: str
    needs_human: bool


_PRIORITY = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
_SAFETY_WORDS = (
    "fire", "smoke", "spark", "sparks", "shock", "burn", "burnt", "poison",
    "poisoning", "vomit", "vomiting", "sick", "hospital", "aag", "dhuan",
    "dhuaan", "bimar", "bimaar", "ulti",
)
_LEGAL_WORDS = (
    "lawyer", "wakeel", "court", "police", "legal", "viral", "social media",
    "facebook", "tiktok",
)


def _message_order_id(text: str) -> str | None:
    match = re.search(r"(?i)(?:#?\s*qb\s*[- ]?\s*)(\d{4})\b", text)
    return f"QB-{match.group(1)}" if match else None


def _contains_any_word(text: str, words: tuple[str, ...]) -> bool:
    normalized = " ".join(text.casefold().split())
    return any(
        re.search(rf"(?<!\w){re.escape(word)}(?!\w)", normalized) is not None
        for word in words
    )


def apply_priority_rules(triage: TicketTriage, text: str) -> TicketTriage:
    order_id = _message_order_id(text) or triage.order_id
    if order_id is not None and re.fullmatch(r"QB-\d{4}", order_id, re.IGNORECASE):
        order_id = order_id.upper()
    else:
        order_id = None

    priority = triage.priority
    needs_human = triage.needs_human
    if _contains_any_word(text, _SAFETY_WORDS):
        priority = "urgent"
        needs_human = True
    elif _contains_any_word(text, _LEGAL_WORDS):
        if _PRIORITY[priority] < _PRIORITY["high"]:
            priority = "high"
        needs_human = True

    summary = " ".join(triage.summary.split())[:120]
    return triage.model_copy(
        update={
            "priority": priority,
            "order_id": order_id,
            "summary": summary,
            "needs_human": needs_human,
        }
    )


def triage_message(text: str, model: Any) -> TicketTriage:
    structured_model = model.with_structured_output(TicketTriage)
    result = structured_model.invoke(text)
    if not isinstance(result, TicketTriage):
        result = TicketTriage.model_validate(result)
    return apply_priority_rules(result, text)
