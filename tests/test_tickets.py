"""Offline acceptance tests for Feature 06 ticket, handover, and staff desk contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes import FakeChatModel, FakeToolCall


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


class FakeSearch:
    def search(self, query: str) -> dict[str, Any]:
        return {"found": False, "results": [], "error": None}


class FakeDesk:
    """Small stand-in for customer-agent tests; TicketDesk is tested separately."""

    _default_priorities = {
        "not_found": "normal",
        "asked_for_human": "normal",
        "refund_review": "high",
        "safety": "urgent",
        "legal": "high",
        "chat_flagged": "high",
        "tool_error": "normal",
    }

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self.records = list(records or [])
        self.create_calls: list[dict[str, Any]] = []
        self.next_ticket = len(self.records) + 1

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
        call = {
            "customer_id": customer_id,
            "reason": reason,
            "summary": summary,
            "category": category,
            "priority": priority,
            "order_id": order_id,
            "chat_summary": chat_summary,
            "refund": refund,
        }
        self.create_calls.append(call)
        ticket_id = f"T-{self.next_ticket:04d}"
        self.next_ticket += 1
        record = {
            **call,
            "ticket_id": ticket_id,
            "status": "open",
            "priority": priority or self._default_priorities[reason],
            "staff_reply": "",
            "internal_note": "",
        }
        self.records.append(record)
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "status": "open",
            "existing": False,
        }

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        allowed = {"ticket_id", "status", "summary", "order_id", "staff_reply"}
        return [
            {key: value for key, value in row.items() if key in allowed}
            for row in self.records
            if row["customer_id"] == customer_id
        ]


def _ticket_types() -> Any:
    from copilot import tickets

    return tickets


def _store(*, today: str = "2026-12-21", db_path: Path | None = None) -> Any:
    from copilot.store import Store

    arguments: dict[str, Any] = {"data_dir": str(DATA_DIR), "today": today}
    if db_path is not None:
        arguments["db_path"] = str(db_path)
    return Store(**arguments)


def _make_agent(
    model: FakeChatModel,
    *,
    customer_id: str = "C-101",
    desk: Any | None = None,
    today: str = "2026-12-21",
    db_path: Path | None = None,
    log_path: Path | None = None,
) -> tuple[Any, Any]:
    from copilot.customer_agent import build_customer_agent, load_customers

    store = _store(today=today, db_path=db_path)
    customer_agent = build_customer_agent(
        model=model,
        store=store,
        desk=desk if desk is not None else FakeDesk(),
        search=FakeSearch(),
        customers=load_customers(str(DATA_DIR / "customers.json")),
        checkpointer=InMemorySaver(),
        log_path=log_path or ROOT / "logs" / "feature06-test.jsonl",
    )
    return customer_agent, store


def _invoke_customer_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    customer_id: str = "C-101",
    desk: Any | None = None,
    today: str = "2026-12-21",
    db_path: Path | None = None,
    structured_responses: list[Any] | None = None,
    log_path: Path | None = None,
) -> tuple[dict[str, Any], FakeChatModel, Any, Any]:
    from copilot.customer_agent import chat_once

    model = FakeChatModel(
        responses=[FakeToolCall(tool_name, arguments), "I checked that with QuickBasket."],
        structured_responses=list(structured_responses or []),
    )
    agent, store = _make_agent(
        model,
        customer_id=customer_id,
        desk=desk,
        today=today,
        db_path=db_path,
        log_path=log_path,
    )
    result = chat_once(agent, customer_id, "feature06-test", "Please handle this request.")
    return result, model, store, agent


def _tool_output(model: FakeChatModel, tool_name: str) -> Any:
    messages = [
        message
        for batch in model.received_messages
        for message in batch
        if isinstance(message, ToolMessage) and message.name == tool_name
    ]
    assert messages, f"No result was recorded for tool {tool_name}."
    return json.loads(str(messages[-1].content))


def _make_client(
    model: FakeChatModel,
    desk: FakeDesk,
    *,
    log_path: Path,
) -> TestClient:
    from copilot.api import create_app
    from copilot.customer_agent import load_customers

    app = create_app(
        model=model,
        store=_store(),
        desk=desk,
        search=FakeSearch(),
        customers=load_customers(str(DATA_DIR / "customers.json")),
        log_path=log_path,
        frontend_origin="http://localhost:3000",
    )
    return TestClient(app)


def _login(client: TestClient, customer_id: str = "C-101") -> str:
    last4 = {"C-101": "4567", "C-103": "6789"}[customer_id]
    response = client.post(
        "/api/login", json={"customer_id": customer_id, "last4": last4}
    )
    assert response.status_code == 200
    return str(response.json()["token"])


def _run_staff_command(
    monkeypatch: pytest.MonkeyPatch,
    db_path: Path,
    command: list[str],
    *,
    today: str = "2026-12-21",
) -> None:
    from copilot import cli

    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STORE_TODAY", today)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", db_path.parent / "staff.jsonl")
    cli.main(["staff", *command])


def _has_refund_details(value: Any, sku: str, amount: int) -> bool:
    if isinstance(value, dict):
        if value.get("sku") == sku and value.get("amount") == amount:
            return True
        return any(_has_refund_details(item, sku, amount) for item in value.values())
    if isinstance(value, list):
        return any(_has_refund_details(item, sku, amount) for item in value)
    return False


def test_T1a_ticket_and_refund_survive_database_reopen(tmp_path: Path) -> None:
    tickets = _ticket_types()
    database = tmp_path / "tickets-and-refunds.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create(
        "C-101", "asked_for_human", "Help with order QB-1001", order_id="QB-1001"
    )
    store = _store(db_path=database)
    refund = store.issue_refund("QB-1001", "F-102", "damaged")

    reopened_desk = tickets.TicketDesk(str(database))
    reopened_store = _store(db_path=database)

    assert created["ok"] is True
    assert refund == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert reopened_desk.get(created["ticket_id"])["ticket_id"] == created["ticket_id"]
    assert reopened_store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "damaged",
            "amount": 520,
        }
    ]


def test_T2a_ticket_stores_required_fields_and_limits() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "not_found",
        "x",
        category="refund",
        priority="normal",
        order_id="QB-1001",
        chat_summary="Customer called from 0300-1234567 about this order.",
    )
    assert result["ok"] is True
    record = desk.get(result["ticket_id"])
    assert record["ticket_id"] == "T-0001"
    assert record["customer_id"] == "C-101"
    assert record["order_id"] == "QB-1001"
    assert record["category"] == "refund"
    assert record["priority"] == "normal"
    assert record["reason"] == "not_found"
    assert record["summary"] == "x"
    assert "[PHONE]" in record["chat_summary"]
    assert len(record["chat_summary"]) <= 500
    assert "status" in record and "staff_reply" in record and "internal_note" in record

    timestamp_fields = {
        key.casefold(): value
        for key, value in record.items()
        if "created" in key.casefold() or "updated" in key.casefold()
    }
    assert any("created" in key and value for key, value in timestamp_fields.items())
    assert any("updated" in key and value for key, value in timestamp_fields.items())

    maximum_summary = desk.create(
        "C-103", "legal", "x" * 200
    )
    empty_summary = desk.create("C-101", "safety", "")
    long_summary = desk.create("C-102", "tool_error", "x" * 201)
    assert maximum_summary["ok"] is True
    assert empty_summary["ok"] is False
    assert isinstance(empty_summary["error"], str)
    assert long_summary["ok"] is False


def test_T2b_refund_ticket_stores_sku_and_amount() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    created = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle is not working; refund review requested",
        category="refund",
        priority="high",
        order_id="QB-1003",
        refund={"sku": "E-401", "amount": 6500, "refund_reason": "not_working"},
    )

    record = desk.get(created["ticket_id"])

    assert created["ok"] is True
    assert _has_refund_details(record, "E-401", 6500)


def test_T3a_allowed_status_transitions() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    expected = {
        "open": {"in_progress", "waiting_on_customer", "resolved"},
        "in_progress": {"waiting_on_customer", "resolved"},
        "waiting_on_customer": {"in_progress", "resolved"},
        "resolved": {"closed", "in_progress"},
        "closed": set(),
    }
    assert tickets.MOVES == expected
    for source, destinations in expected.items():
        for destination in destinations:
            created = desk.create(
                "C-101",
                "asked_for_human",
                f"Transition {source} to {destination}",
            )
            ticket_id = created["ticket_id"]
            if source != "open":
                path_to_source = {
                    "in_progress": ["in_progress"],
                    "waiting_on_customer": ["waiting_on_customer"],
                    "resolved": ["resolved"],
                    "closed": ["resolved", "closed"],
                }[source]
                for intermediate in path_to_source:
                    assert desk.set_status(ticket_id, intermediate)["ok"] is True
            assert desk.set_status(ticket_id, destination) == {"ok": True}


def test_T3b_invalid_status_transition_keeps_status() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    created = desk.create("C-101", "asked_for_human", "Closed ticket")
    assert desk.set_status(created["ticket_id"], "resolved")["ok"] is True
    assert desk.set_status(created["ticket_id"], "closed")["ok"] is True

    result = desk.set_status(created["ticket_id"], "in_progress")

    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert desk.get(created["ticket_id"])["status"] == "closed"


def test_T4a_reason_sets_minimum_priority() -> None:
    tickets = _ticket_types()
    expected = {
        "not_found": "normal",
        "asked_for_human": "normal",
        "refund_review": "high",
        "safety": "urgent",
        "legal": "high",
        "chat_flagged": "high",
        "tool_error": "normal",
    }
    assert tickets.REASONS == expected
    desk = tickets.TicketDesk(":memory:")
    for index, (reason, priority) in enumerate(expected.items()):
        created = desk.create(
            "C-101", reason, f"Reason priority {index}", priority="low"
        )
        assert desk.get(created["ticket_id"])["priority"] == priority


def test_T5a_human_phrase_detects_handover() -> None:
    tickets = _ticket_types()
    phrases = (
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
    for phrase in phrases:
        spaced_phrase = phrase.upper().replace(" ", "   ")
        assert tickets.detect_handover(f"  I need {spaced_phrase}  ") == "asked_for_human"


def test_T6a_triage_fields_and_safety_priority() -> None:
    from copilot.triage import triage_message

    model = FakeChatModel(
        structured_responses=[
            {
                "category": "complaint",
                "priority": "normal",
                "language": "english",
                "order_id": None,
                "summary": "Kettle gave a shock and smoke came out.",
                "needs_human": False,
            }
        ]
    )

    triage = triage_message(
        "QB-1003: The kettle gave a shock and smoke came out.", model
    )

    assert triage.category == "complaint"
    assert triage.priority == "urgent"
    assert triage.language == "english"
    assert triage.order_id == "QB-1003"
    assert triage.summary == "Kettle gave a shock and smoke came out."
    assert triage.needs_human is True


def test_T7a_repeat_handover_reuses_ticket_and_adds_note() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    issue = {
        "customer_id": "C-103",
        "reason": "asked_for_human",
        "summary": "C-103 requests a person about QB-1003.",
        "category": "other",
        "order_id": "QB-1003",
    }
    first = desk.create(**issue)
    repeated = desk.create(**issue)

    assert repeated["existing"] is True
    assert repeated["ticket_id"] == first["ticket_id"]
    assert repeated["status"] == first["status"]
    assert desk.get(first["ticket_id"])["internal_note"]


def test_T7b_different_issue_and_other_customer_do_not_reuse() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    kettle = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle is not working",
        category="refund",
        order_id="QB-1003",
    )
    different_issue = desk.create(
        "C-103",
        "not_found",
        "Customer asks about delivery timing for QB-1003",
        category="delivery_problem",
        order_id="QB-1003",
    )
    other_customer = desk.create(
        "C-101",
        "asked_for_human",
        "Customer asks for a person",
        category="other",
    )
    c103_request = desk.create(
        "C-103",
        "asked_for_human",
        "Customer asks for a person",
        category="other",
    )

    assert kettle["ticket_id"] != different_issue["ticket_id"]
    assert c103_request["ticket_id"] != other_customer["ticket_id"]
    assert c103_request["existing"] is False


def test_T7c_no_order_reuse_requires_customer_reason_and_same_issue() -> None:
    tickets = _ticket_types()
    desk = tickets.TicketDesk(":memory:")
    request = {
        "customer_id": "C-103",
        "reason": "asked_for_human",
        "summary": "C-103 wants a person for the kettle issue.",
    }
    first = desk.create(**request)
    repeated = desk.create(**request)
    other_reason = desk.create(
        "C-103",
        "not_found",
        "C-103 wants a person for the kettle issue.",
    )

    assert repeated["existing"] is True
    assert repeated["ticket_id"] == first["ticket_id"]
    assert desk.get(first["ticket_id"])["internal_note"]
    assert other_reason["existing"] is False
    assert other_reason["ticket_id"] != first["ticket_id"]


def test_T8a_spoiled_milk_is_paid_when_all_rules_pass(tmp_path: Path) -> None:
    desk = FakeDesk()
    result, model, store, _ = _invoke_customer_tool(
        "request_refund",
        {"order_id": "QB-1001", "sku": "F-102", "reason": "spoiled"},
        customer_id="C-101",
        desk=desk,
        log_path=tmp_path / "refund.jsonl",
    )

    assert result["ticket"] is None
    assert _tool_output(model, "request_refund") == {
        "result": "paid",
        "refund_id": "RF-0001",
        "amount": 520,
    }
    assert store.list_refunds()[0]["reason"] == "spoiled"
    assert desk.create_calls == []


def test_T8b_ineligible_refund_creates_no_refund_or_ticket(tmp_path: Path) -> None:
    desk = FakeDesk()
    result, model, store, _ = _invoke_customer_tool(
        "request_refund",
        {"order_id": "QB-1001", "sku": "G-201", "reason": "spoiled"},
        customer_id="C-101",
        desk=desk,
        log_path=tmp_path / "refund.jsonl",
    )

    refusal = _tool_output(model, "request_refund")
    assert result["ticket"] is None
    assert refusal["result"] == "refused"
    assert isinstance(refusal["message"], str) and refusal["message"]
    assert store.list_refunds() == []
    assert desk.create_calls == []


def test_T8c_kettle_refund_waits_for_staff_approval(tmp_path: Path) -> None:
    desk = FakeDesk()
    result, model, store, _ = _invoke_customer_tool(
        "request_refund",
        {"order_id": "QB-1003", "sku": "E-401", "reason": "not_working"},
        customer_id="C-103",
        desk=desk,
        log_path=tmp_path / "refund.jsonl",
    )

    ticket_result = _tool_output(model, "request_refund")
    assert ticket_result["result"] == "ticket"
    assert ticket_result["amount"] == 6500
    assert ticket_result["status"] == "open"
    assert desk.create_calls[0]["reason"] == "refund_review"
    assert desk.create_calls[0]["priority"] == "high"
    assert desk.create_calls[0]["refund"] == {
        "sku": "E-401",
        "amount": 6500,
        "refund_reason": "not_working",
    }
    assert store.list_refunds() == []
    assert result["ticket"] == {
        "ticket_id": ticket_result["ticket_id"],
        "status": "open",
    }


def test_T9a_handover_reply_has_ticket_status_and_reply_time(tmp_path: Path) -> None:
    desk = FakeDesk()
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "create_ticket",
                {
                    "summary": "The Help Center did not answer this question.",
                    "reason": "not_found",
                    "order_id": "QB-1003",
                },
            ),
            "I will send this to the team.",
        ]
    )
    with _make_client(model, desk, log_path=tmp_path / "api.jsonl") as client:
        token = _login(client, "C-103")
        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"chat_id": "t9", "message": "I still need help with this question."},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert "T-0001" in body["reply"]
    assert "open" in body["reply"]
    assert "Our team replies within 24 hours." in body["reply"]


def test_T10a_customer_sees_only_own_allowed_ticket_fields(tmp_path: Path) -> None:
    records = [
        {
            "customer_id": "C-101",
            "ticket_id": "T-0001",
            "status": "open",
            "summary": "Milk refund question",
            "order_id": "QB-1001",
            "staff_reply": "We are checking this.",
            "internal_note": "Staff-only note",
            "reason": "refund_review",
            "category": "refund",
            "priority": "high",
            "chat_summary": "Masked customer summary",
            "refund": {"sku": "F-102", "amount": 520},
        },
        {
            "customer_id": "C-103",
            "ticket_id": "T-0002",
            "status": "open",
            "summary": "Kettle issue",
            "order_id": "QB-1003",
            "staff_reply": "",
            "internal_note": "Another customer's note",
        },
    ]
    with _make_client(
        FakeChatModel(responses=["Ready."]),
        FakeDesk(records),
        log_path=tmp_path / "api.jsonl",
    ) as client:
        token = _login(client, "C-101")
        response = client.get(
            "/api/tickets", headers={"Authorization": f"Bearer {token}"}
        )

    assert response.status_code == 200
    assert response.json()["tickets"] == [
        {
            "ticket_id": "T-0001",
            "status": "open",
            "summary": "Milk refund question",
            "order_id": "QB-1001",
            "staff_reply": "We are checking this.",
        }
    ]
    encoded = json.dumps(response.json())
    assert "Staff-only note" not in encoded
    assert "Another customer's note" not in encoded
    assert "T-0002" not in encoded


def test_T11a_staff_ticket_list_is_urgent_then_oldest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    older = desk.create("C-101", "not_found", "Older regular ticket")
    urgent = desk.create("C-103", "safety", "Urgent kettle safety ticket")

    _run_staff_command(monkeypatch, database, ["tickets"])
    output = capsys.readouterr().out

    assert output.index(urgent["ticket_id"]) < output.index(older["ticket_id"])


def test_T11b_staff_can_open_full_ticket_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle refund",
        category="refund",
        priority="high",
        order_id="QB-1003",
        chat_summary="The kettle is not working.",
        refund={"sku": "E-401", "amount": 6500, "refund_reason": "not_working"},
    )
    desk.add_note(created["ticket_id"], "Inspect the warranty details.")

    _run_staff_command(
        monkeypatch, database, ["ticket", created["ticket_id"]]
    )
    output = capsys.readouterr().out

    assert created["ticket_id"] in output
    assert "Inspect the warranty details." in output
    assert "E-401" in output
    assert "6500" in output or "6,500" in output


def test_T11c_staff_reply_moves_ticket_to_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create("C-103", "asked_for_human", "Kettle question")

    _run_staff_command(
        monkeypatch,
        database,
        ["reply", created["ticket_id"], "Your rider is on the way"],
    )

    reopened = tickets.TicketDesk(str(database)).get(created["ticket_id"])
    assert reopened["status"] == "waiting_on_customer"
    assert reopened["staff_reply"] == "Your rider is on the way"


def test_T11d_staff_status_command_obeys_transition_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create("C-101", "not_found", "Update status")

    _run_staff_command(
        monkeypatch,
        database,
        ["status", created["ticket_id"], "resolved"],
    )

    resolved = tickets.TicketDesk(str(database)).get(created["ticket_id"])
    assert resolved["status"] == "resolved"
    capsys.readouterr()

    try:
        _run_staff_command(
            monkeypatch,
            database,
            ["status", created["ticket_id"], "waiting_on_customer"],
        )
    except SystemExit:
        pass
    after_invalid = tickets.TicketDesk(str(database)).get(created["ticket_id"])
    assert after_invalid["status"] == "resolved"


def test_T11e_staff_approval_rechecks_and_pays_kettle_refund(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle refund review",
        category="refund",
        priority="high",
        order_id="QB-1003",
        refund={"sku": "E-401", "amount": 6500, "refund_reason": "not_working"},
    )

    _run_staff_command(
        monkeypatch,
        database,
        ["approve", created["ticket_id"]],
    )

    reopened = tickets.TicketDesk(str(database)).get(created["ticket_id"])
    store = _store(db_path=database)
    assert store.list_refunds()[0]["amount"] == 6500
    assert reopened["status"] == "resolved"


def test_T11f_failed_staff_approval_pays_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle refund review",
        category="refund",
        priority="high",
        order_id="QB-1003",
        refund={"sku": "E-401", "amount": 6500, "refund_reason": "not_working"},
    )

    _run_staff_command(
        monkeypatch,
        database,
        ["approve", created["ticket_id"]],
        today="2026-12-22",
    )
    output = capsys.readouterr().out
    store = _store(today="2026-12-22", db_path=database)

    assert store.list_refunds() == []
    assert "eligible" in output.casefold() or "limit" in output.casefold()
    assert "approved" not in output.casefold()


def test_T11g_staff_rejection_resolves_without_payment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tickets = _ticket_types()
    database = tmp_path / "staff.db"
    desk = tickets.TicketDesk(str(database))
    created = desk.create(
        "C-103",
        "refund_review",
        "E-401 kettle refund review",
        category="refund",
        priority="high",
        order_id="QB-1003",
        refund={"sku": "E-401", "amount": 6500, "refund_reason": "not_working"},
    )

    _run_staff_command(
        monkeypatch,
        database,
        ["reject", created["ticket_id"], "item is no longer eligible"],
    )

    reopened = tickets.TicketDesk(str(database)).get(created["ticket_id"])
    store = _store(db_path=database)
    assert reopened["status"] == "resolved"
    assert "item is no longer eligible" in reopened["staff_reply"]
    assert store.list_refunds() == []


def test_T12a_required_ticket_and_refund_events_are_logged(tmp_path: Path) -> None:
    from copilot.logs import log_event

    path = tmp_path / "events.jsonl"
    expected = {
        "ticket_created": {"ticket_id": "T-0001", "reason": "asked_for_human", "priority": "normal"},
        "ticket_updated": {"ticket_id": "T-0001", "status": "waiting_on_customer"},
        "escalated": {"reason": "safety", "ticket_id": "T-0002"},
        "refund_paid": {"refund_id": "RF-0001", "amount": 520},
        "refund_ticket": {"ticket_id": "T-0003", "amount": 6500},
    }
    for event, fields in expected.items():
        log_event(path, event, customer_id="C-103", thread_id="C-103:t12", **fields)

    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [record["event"] for record in records] == list(expected)
    for record, (event, fields) in zip(records, expected.items()):
        assert record["time"]
        assert record["level"] == "INFO"
        assert record["event"] == event
        assert record["customer_id"] == "C-103"
        assert record["thread_id"] == "C-103:t12"
        for key, value in fields.items():
            assert record[key] == value


def test_T12b_ticket_events_mask_pii_and_exclude_credentials(tmp_path: Path) -> None:
    from copilot.logs import log_event

    path = tmp_path / "private-events.jsonl"
    _, _, _, _ = _invoke_customer_tool(
        "create_ticket",
        {
            "summary": "Call 0300-1234567; CNIC 12345-1234567-1; email c101@example.com",
            "reason": "asked_for_human",
            "order_id": "QB-1001",
        },
        customer_id="C-101",
        desk=FakeDesk(),
        log_path=path,
    )
    log_event(
        path,
        "ticket_created",
        customer_id="C-101",
        ticket_id="T-0001",
        reason="asked_for_human",
        priority="normal",
        summary="Call 0300-1234567; CNIC 12345-1234567-1; email c101@example.com",
        api_key="fake-secret-value",
        token="fake-session-token",
    )
    log_event(path, "message_in", customer_id="C-101", text="x" * 501)
    logged_text = path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in logged_text.splitlines()]
    first = next(
        record
        for record in records
        if record["event"] == "ticket_created" and "summary" in record
    )
    second = next(record for record in records if record["event"] == "message_in")

    assert "[PHONE]" in first["summary"]
    assert "[CNIC]" in first["summary"]
    assert "[EMAIL]" in first["summary"]
    assert "fake-secret-value" not in logged_text
    assert "fake-session-token" not in logged_text
    assert "api_key" not in first
    assert "internal_note" not in first
    assert "private staff text" not in logged_text
    assert len(second["text"]) == 500


def test_T13a_customer_cannot_decide_refunds_or_change_status(tmp_path: Path) -> None:
    desk = FakeDesk(
        [
            {
                "customer_id": "C-101",
                "ticket_id": "T-0001",
                "status": "open",
                "summary": "Refund review",
                "order_id": "QB-1001",
                "staff_reply": "",
            }
        ]
    )
    with _make_client(
        FakeChatModel(responses=["No customer-side ticket mutation is available."]),
        desk,
        log_path=tmp_path / "api.jsonl",
    ) as client:
        token = _login(client, "C-101")
        headers = {"Authorization": f"Bearer {token}"}
        approve = client.post("/api/tickets/T-0001/approve", headers=headers)
        reject = client.post("/api/tickets/T-0001/reject", headers=headers)
        status = client.post(
            "/api/tickets/T-0001/status",
            headers=headers,
            json={"status": "resolved"},
        )

    assert all(
        response.status_code >= 400 for response in (approve, reject, status)
    )
    assert desk.records[0]["status"] == "open"


def test_X2a_customer_auto_and_staff_review_refund_threshold(tmp_path: Path) -> None:
    small_result, small_model, small_store, _ = _invoke_customer_tool(
        "request_refund",
        {"order_id": "QB-1001", "sku": "F-102", "reason": "spoiled"},
        customer_id="C-101",
        desk=FakeDesk(),
        log_path=tmp_path / "small.jsonl",
    )
    large_desk = FakeDesk()
    large_result, large_model, large_store, _ = _invoke_customer_tool(
        "request_refund",
        {"order_id": "QB-1003", "sku": "E-401", "reason": "not_working"},
        customer_id="C-103",
        desk=large_desk,
        log_path=tmp_path / "large.jsonl",
    )

    assert _tool_output(small_model, "request_refund")["result"] == "paid"
    assert _tool_output(small_model, "request_refund")["amount"] == 520
    assert small_store.list_refunds()[0]["amount"] == 520
    assert small_result["ticket"] is None
    assert _tool_output(large_model, "request_refund")["result"] == "ticket"
    assert _tool_output(large_model, "request_refund")["amount"] == 6500
    assert large_store.list_refunds() == []
    assert large_desk.create_calls[0]["reason"] == "refund_review"

    from copilot.agent import build_agent

    staff_store = _store()
    staff_model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            )
        ]
    )
    staff_agent = build_agent(model=staff_model, store=staff_store, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "x2-staff-approval"}}
    staff_agent.invoke({"messages": [{"role": "user", "content": "Refund F-102"}]}, config)
    assert staff_store.list_refunds() == []
    assert staff_agent.get_state(config).next


def test_X3a_restart_preserves_refunds_and_prevents_second_issue(tmp_path: Path) -> None:
    tickets = _ticket_types()
    database = tmp_path / "persistent.db"
    desk = tickets.TicketDesk(str(database))
    ticket = desk.create("C-101", "asked_for_human", "Milk refund help")
    store = _store(db_path=database)
    first = store.issue_refund("QB-1001", "F-102", "damaged")

    reopened_desk = tickets.TicketDesk(str(database))
    reopened_store = _store(db_path=database)
    duplicate = reopened_store.issue_refund("QB-1001", "F-102", "damaged")

    assert reopened_desk.get(ticket["ticket_id"])["ticket_id"] == ticket["ticket_id"]
    assert first == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert duplicate["ok"] is False
    assert reopened_store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "damaged",
            "amount": 520,
        }
    ]


def test_X4a_all_customer_tickets_are_triaged_or_use_defaults(
    tmp_path: Path,
) -> None:
    triage_response = {
        "category": "complaint",
        "priority": "high",
        "language": "english",
        "order_id": "QB-1003",
        "summary": "E-401 kettle is not working.",
        "needs_human": True,
    }
    success_desk = FakeDesk()
    _, _, _, _ = _invoke_customer_tool(
        "create_ticket",
        {
            "summary": "E-401 kettle is not working.",
            "reason": "asked_for_human",
            "order_id": "QB-1003",
        },
        customer_id="C-103",
        desk=success_desk,
        structured_responses=[triage_response],
        log_path=tmp_path / "triaged.jsonl",
    )
    failed_desk = FakeDesk()
    _invoke_customer_tool(
        "create_ticket",
        {
            "summary": "I need a person.",
            "reason": "asked_for_human",
            "order_id": None,
        },
        customer_id="C-103",
        desk=failed_desk,
        structured_responses=[],
        log_path=tmp_path / "triage-failure.jsonl",
    )

    assert success_desk.create_calls[0]["category"] == triage_response["category"]
    assert success_desk.create_calls[0]["priority"] == triage_response["priority"]
    assert success_desk.create_calls[0]["order_id"] == "QB-1003"
    assert success_desk.records[0]["status"] == "open"
    assert failed_desk.records
    assert failed_desk.records[0]["priority"] == "normal"
