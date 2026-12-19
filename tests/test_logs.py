import json
from pathlib import Path
from typing import Any

import pytest

from copilot.safety import mask_pii


def test_L1a_one_event_per_json_line(tmp_path: Path) -> None:
    from copilot.logs import log_event

    path = tmp_path / "copilot.jsonl"
    log_event(path, "message_in", thread_id="thread-1", text="hello")
    log_event(path, "message_out", thread_id="thread-1", text="hi")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_L1b_valid_json_lines(tmp_path: Path) -> None:
    from copilot.logs import log_event

    path = tmp_path / "copilot.jsonl"
    log_event(path, "message_in", thread_id="thread-1", text="hello")
    log_event(path, "error", thread_id="thread-1", where="tool", error="failed")
    for line in path.read_text(encoding="utf-8").splitlines():
        assert isinstance(json.loads(line), dict)


def test_L2a_required_log_fields(tmp_path: Path) -> None:
    from copilot.logs import log_event

    path = tmp_path / "copilot.jsonl"
    record = log_event(path, "message_in", thread_id="thread-1", text="hello")
    assert {"time", "level", "event", "thread_id"} <= record.keys()


def test_L2b_iso_timestamp(tmp_path: Path) -> None:
    from copilot.logs import log_event
    from datetime import datetime

    record = log_event(
        tmp_path / "copilot.jsonl",
        "message_in",
        thread_id="thread-1",
        text="hello",
    )
    datetime.fromisoformat(record["time"])


def test_L3a_message_in_event(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "message_in",
        thread_id="thread-1",
        text="My number is 0300-1234567",
        chars=24,
    )
    assert record["level"] == "INFO"
    assert record["event"] == "message_in"
    assert "[PHONE]" in record["text"]


def test_L3b_message_out_event(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "message_out",
        thread_id="thread-1",
        text="Your number is 0300-1234567",
    )
    assert record["level"] == "INFO"
    assert record["event"] == "message_out"
    assert "[PHONE]" in record["text"]


def test_L3c_tool_call_event(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "tool_call",
        thread_id="thread-1",
        tool="get_order",
        args={"order_id": "QB-1001"},
        ok=True,
        ms=12,
    )
    assert record["level"] == "INFO"
    assert record["tool"] == "get_order"
    assert record["ok"] is True
    assert record["ms"] == 12


def test_L3d_approval_event(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "approval",
        thread_id="thread-1",
        tool="issue_refund",
        decision="approve",
        reason="staff approved",
    )
    assert record["level"] == "INFO"
    assert record["decision"] == "approve"
    assert record["reason"] == "staff approved"


def test_L3e_warning_events(tmp_path: Path) -> None:
    from copilot.logs import log_event

    guardrail = log_event(
        tmp_path / "copilot.jsonl",
        "guardrail_blocked",
        level="WARNING",
        thread_id="thread-1",
        rule="jailbreak",
        text="blocked",
    )
    leak = log_event(
        tmp_path / "copilot.jsonl",
        "prompt_leak_blocked",
        level="WARNING",
        thread_id="thread-1",
    )
    flagged = log_event(
        tmp_path / "copilot.jsonl",
        "chat_flagged",
        level="WARNING",
        thread_id="thread-1",
        ticket_id="T-0001",
    )
    assert guardrail["level"] == "WARNING"
    assert leak["level"] == "WARNING"
    assert flagged["level"] == "WARNING"


def test_L3f_error_event(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "error",
        thread_id="thread-1",
        where="issue_refund",
        error="tool failed",
    )
    assert record["level"] == "ERROR"
    assert record["where"] == "issue_refund"


def test_L4a_recursive_r5_masking(tmp_path: Path) -> None:
    from copilot.logs import log_event

    nested: dict[str, Any] = {
        "phone": "0300-1234567",
        "contact": {"email": "a@example.com", "cnic": "12345-1234567-1"},
        "cards": ["1111-2222-3333-4444"],
        "words": ["Keep QB-1001", "price 260"],
    }
    record = log_event(
        tmp_path / "copilot.jsonl",
        "tool_call",
        thread_id="thread-1",
        tool="get_order",
        args=nested,
        ok=True,
        ms=1,
    )
    serialized = json.dumps(record)
    assert "[PHONE]" in serialized
    assert "[EMAIL]" in serialized
    assert "[CNIC]" in serialized
    assert "[CARD]" in serialized
    assert "0300-1234567" not in serialized
    assert "QB-1001" in serialized
    assert "260" in serialized


def test_L4b_secrets_not_logged(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "tool_call",
        thread_id="thread-1",
        tool="get_order",
        args={
            "api_key": "secret-api-key",
            "nested": {"password": "secret-password"},
        },
        ok=True,
        ms=1,
    )
    serialized = json.dumps(record)
    assert "secret-api-key" not in serialized
    assert "secret-password" not in serialized


def test_L4c_mask_before_length_limits(tmp_path: Path) -> None:
    from copilot.logs import log_event

    message = ("0300-1234567 " + "x" * 600)
    record = log_event(
        tmp_path / "copilot.jsonl",
        "message_in",
        thread_id="thread-1",
        text=message,
        chars=len(message),
    )
    assert len(record["text"]) <= 500
    assert "[PHONE]" in record["text"]

    guardrail = log_event(
        tmp_path / "copilot.jsonl",
        "guardrail_blocked",
        level="WARNING",
        thread_id="thread-1",
        rule="jailbreak",
        text="0300-1234567 " + "x" * 300,
    )
    assert len(guardrail["text"]) <= 200
    assert "[PHONE]" in guardrail["text"]


def test_L5a_successful_tool_log(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "tool_call",
        thread_id="thread-1",
        tool="get_order",
        args={"order_id": "QB-1001"},
        ok=True,
        ms=5,
    )
    assert record["ok"] is True
    assert record["ms"] == 5
    assert record["args"]["order_id"] == "QB-1001"


def test_L5b_failed_tool_log(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "tool_call",
        thread_id="thread-1",
        tool="get_order",
        args={"order_id": "QB-1001"},
        ok=False,
        ms=7,
    )
    assert record["ok"] is False
    assert record["ms"] == 7


def test_L6a_approve_decision_log(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "approval",
        thread_id="thread-1",
        tool="issue_refund",
        decision="approve",
        reason="staff approved",
    )
    assert record["decision"] == "approve"


def test_L6b_reject_decision_log(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "approval",
        thread_id="thread-1",
        tool="issue_refund",
        decision="reject",
        reason="staff rejected",
    )
    assert record["decision"] == "reject"


def test_L6c_auto_decision_log(tmp_path: Path) -> None:
    from copilot.logs import log_event

    record = log_event(
        tmp_path / "copilot.jsonl",
        "approval",
        thread_id="thread-1",
        tool="issue_refund",
        decision="auto",
        reason="supported decision value",
    )
    assert record["decision"] == "auto"


def test_L7a_message_summary_counts(tmp_path: Path) -> None:
    from copilot.logs import log_event, summarize_logs

    path = tmp_path / "copilot.jsonl"
    for _ in range(2):
        log_event(path, "message_in", thread_id="thread-1", text="hello")
        log_event(path, "message_out", thread_id="thread-1", text="hi")
    summary = summarize_logs(path)
    assert summary["messages_in"] == 2
    assert summary["messages_out"] == 2


def test_L7b_tool_summary_counts(tmp_path: Path) -> None:
    from copilot.logs import log_event, summarize_logs

    path = tmp_path / "copilot.jsonl"
    for ok in (True, False, False):
        log_event(
            path,
            "tool_call",
            thread_id="thread-1",
            tool="get_order",
            args={},
            ok=ok,
            ms=1,
        )
    summary = summarize_logs(path)
    assert summary["tool_calls"] == 3
    assert summary["tool_errors"] == 2


def test_L7c_blocked_summary_count(tmp_path: Path) -> None:
    from copilot.logs import log_event, summarize_logs

    path = tmp_path / "copilot.jsonl"
    log_event(path, "guardrail_blocked", level="WARNING", thread_id="thread-1", rule="jailbreak", text="blocked")
    log_event(path, "prompt_leak_blocked", level="WARNING", thread_id="thread-1")
    assert summarize_logs(path)["blocked"] == 2


def test_L7d_refund_approval_summary(tmp_path: Path) -> None:
    from copilot.logs import log_event, summarize_logs

    path = tmp_path / "copilot.jsonl"
    for decision in ("approve", "reject", "auto", "auto"):
        log_event(
            path,
            "approval",
            thread_id="thread-1",
            tool="issue_refund",
            decision=decision,
            reason="test",
        )
    summary = summarize_logs(path)
    assert summary["refunds_approved"] == 3
    assert summary["refunds_rejected"] == 1


def test_L7e_error_summary_count(tmp_path: Path) -> None:
    from copilot.logs import log_event, summarize_logs

    path = tmp_path / "copilot.jsonl"
    for index in range(2):
        log_event(path, "error", thread_id="thread-1", where="tool", error=str(index))
    assert summarize_logs(path)["errors"] == 2


def test_L7f_missing_log_summary(tmp_path: Path) -> None:
    from copilot.logs import summarize_logs

    summary = summarize_logs(tmp_path / "missing.jsonl")
    assert summary == {
        "messages_in": 0,
        "messages_out": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "blocked": 0,
        "refunds_approved": 0,
        "refunds_rejected": 0,
        "errors": 0,
    }


def test_L8a_logs_summary_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import pytest

    from copilot.cli import print_log_summary

    path = tmp_path / "copilot.jsonl"
    print_log_summary(path)
    output = capsys.readouterr().out
    assert "messages_in" in output
    assert "refunds_approved" in output


def test_L8b_logs_last_twenty_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import pytest

    from copilot.cli import print_last_logs
    from copilot.logs import log_event

    path = tmp_path / "copilot.jsonl"
    for index in range(25):
        log_event(
            path,
            "message_in",
            thread_id="thread-1",
            text=f"message {index}",
        )
    print_last_logs(path, 20)
    output = capsys.readouterr().out
    assert "message 24" in output
    assert "message 4" not in output
