import json
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii


_SECRET_KEYS = {
    "api_key",
    "apikey",
    "google_api_key",
    "gemini_api_key",
    "secret",
    "password",
    "passwd",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "auth",
    "client_secret",
    "cookie",
}


def _is_secret_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    normalized = key.casefold().replace("-", "_").replace(" ", "_")
    return normalized in _SECRET_KEYS or normalized.endswith("_api_key")


def _mask_recursive(value: Any) -> Any:
    if isinstance(value, str):
        return mask_pii(value)
    if isinstance(value, dict):
        masked: dict[Any, Any] = {}
        for key, nested_value in value.items():
            if _is_secret_key(key):
                continue
            masked[key] = _mask_recursive(nested_value)
        return masked
    if isinstance(value, list):
        return [_mask_recursive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_mask_recursive(item) for item in value)
    if isinstance(value, set):
        return [_mask_recursive(item) for item in value]
    return value


def _event_level(event: str, level: str) -> str:
    if event in {"guardrail_blocked", "prompt_leak_blocked", "chat_flagged"}:
        return "WARNING"
    if event == "error":
        return "ERROR"
    if level in {"INFO", "WARNING", "ERROR"}:
        return level
    return "INFO"


def log_event(
    path: str | Path,
    event: str,
    level: str = "INFO",
    **fields: Any,
) -> dict[str, Any]:
    masked_fields = _mask_recursive(fields)

    if event in {"message_in", "message_out"}:
        text = masked_fields.get("text")
        if isinstance(text, str):
            masked_fields["text"] = text[:500]
    elif event == "guardrail_blocked":
        text = masked_fields.get("text")
        if isinstance(text, str):
            masked_fields["text"] = text[:200]

    record: dict[str, Any] = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "level": _event_level(event, level),
        "event": event,
        **masked_fields,
    }

    log_path = Path(path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(record, ensure_ascii=False) + "\n")

    return record


def summarize_logs(path: str | Path) -> dict[str, int]:
    summary = {
        "messages_in": 0,
        "messages_out": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "blocked": 0,
        "refunds_approved": 0,
        "refunds_rejected": 0,
        "errors": 0,
    }

    log_path = Path(path)
    if not log_path.is_file():
        return summary

    with log_path.open("r", encoding="utf-8") as log_file:
        for line in log_file:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue

            event = record.get("event")
            level = record.get("level")

            if event == "message_in":
                summary["messages_in"] += 1
            elif event == "message_out":
                summary["messages_out"] += 1
            elif event == "tool_call":
                summary["tool_calls"] += 1
                if record.get("ok") is False:
                    summary["tool_errors"] += 1
            elif event in {"guardrail_blocked", "prompt_leak_blocked"}:
                summary["blocked"] += 1
            elif event == "approval" and record.get("tool") == "issue_refund":
                decision = record.get("decision")
                if decision in {"approve", "auto"}:
                    summary["refunds_approved"] += 1
                elif decision == "reject":
                    summary["refunds_rejected"] += 1
            if level == "ERROR":
                summary["errors"] += 1

    return summary
