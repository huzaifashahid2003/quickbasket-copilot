"""Offline acceptance tests for Feature 05's customer agent and API contracts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from tests.fakes import FakeChatModel, FakeToolCall


ROOT = Path(__file__).resolve().parents[1]


class FakeSearch:
    """An offline HelpSearch stand-in with the Feature 04 result shape."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def search(self, query: str) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("private search failure detail")
        if query.casefold() == "missing policy":
            return {"found": False, "results": [], "error": None}
        return {
            "found": True,
            "results": [
                {
                    "text": "Our riders carry a card machine. Debit and credit cards are accepted at your door.",
                    "source": "Payment methods › Card on delivery",
                    "file": "06-payment-methods.md",
                    "score": 0.91,
                }
            ],
            "error": None,
        }


class FakeDesk:
    """Small in-memory substitute for the Feature 06 TicketDesk contract."""

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self.records = list(records or [])
        self.next_ticket = 3

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        allowed = {"ticket_id", "status", "summary", "order_id", "staff_reply"}
        return [
            {key: value for key, value in row.items() if key in allowed}
            for row in self.records
            if row["customer_id"] == customer_id
        ]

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
        ticket_id = f"T-{self.next_ticket:04d}"
        self.next_ticket += 1
        record = {
            "customer_id": customer_id,
            "ticket_id": ticket_id,
            "status": "open",
            "summary": summary,
            "order_id": order_id,
            "staff_reply": "",
            "internal_note": "private note excluded by for_customer",
        }
        self.records.append(record)
        return {"ok": True, "ticket_id": ticket_id, "status": "open", "existing": False}


class BrokenOrderStore:
    """Raises a recognizable private detail when an order tool is exercised."""

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        raise RuntimeError("private order service detail")


def _load_customer_agent() -> Any:
    from copilot import customer_agent

    return customer_agent


def _make_agent(
    model: FakeChatModel,
    *,
    desk: FakeDesk | None = None,
    search: FakeSearch | None = None,
    store: Any | None = None,
    checkpointer: Any | None = None,
    log_path: str = "logs/copilot.jsonl",
) -> Any:
    from copilot.customer_agent import build_customer_agent, load_customers
    from copilot.store import Store

    actual_store = store or Store(data_dir=str(ROOT / "data"), today="2026-12-21")
    return build_customer_agent(
        model=model,
        store=actual_store,
        desk=desk or FakeDesk(),
        search=search or FakeSearch(),
        customers=load_customers(str(ROOT / "data" / "customers.json")),
        checkpointer=checkpointer,
        log_path=log_path,
    )


def _make_client(
    *,
    model: FakeChatModel | None = None,
    store: Any | None = None,
    desk: FakeDesk | None = None,
    search: FakeSearch | None = None,
    log_path: str = "logs/copilot.jsonl",
) -> TestClient:
    from copilot.api import create_app
    from copilot.customer_agent import load_customers
    from copilot.store import Store

    app = create_app(
        model=model or FakeChatModel(responses=["QuickBasket can help with that."]),
        store=store or Store(data_dir=str(ROOT / "data"), today="2026-12-21"),
        desk=desk or FakeDesk(),
        search=search or FakeSearch(),
        customers=load_customers(str(ROOT / "data" / "customers.json")),
        log_path=log_path,
        frontend_origin="http://localhost:3000",
    )
    return TestClient(app)


def _login(client: TestClient, customer_id: str = "C-101", last4: str = "4567") -> str:
    response = client.post(
        "/api/login", json={"customer_id": customer_id, "last4": last4}
    )
    assert response.status_code == 200
    return response.json()["token"]


def _tool_outputs(model: FakeChatModel, tool_name: str) -> list[str]:
    return [
        str(message.content)
        for batch in model.received_messages
        for message in batch
        if isinstance(message, ToolMessage) and message.name == tool_name
    ]


def _json_tool_output(model: FakeChatModel, tool_name: str) -> Any:
    outputs = _tool_outputs(model, tool_name)
    assert outputs, f"no output observed for {tool_name}"
    return json.loads(outputs[-1])


def test_A1_a_login_uses_repository_customers_and_same_failure() -> None:
    customer_agent = _load_customer_agent()
    customers = customer_agent.load_customers(str(ROOT / "data" / "customers.json"))
    assert customers["C-101"]["phone"].endswith("4567")

    with _make_client() as client:
        success = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "4567"}
        )
        unknown = client.post(
            "/api/login", json={"customer_id": "C-999", "last4": "4567"}
        )
        wrong_digits = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "0000"}
        )

    assert success.status_code == 200
    assert set(success.json()) == {"token", "customer_id", "name"}
    assert success.json()["customer_id"] == "C-101"
    assert unknown.status_code == wrong_digits.status_code == 401
    assert unknown.json() == wrong_digits.json() == {
        "detail": "Wrong customer ID or digits."
    }


def test_A2_a_revoked_token_is_rejected_by_all_protected_endpoints() -> None:
    with _make_client() as client:
        token = _login(client)
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/health", headers=headers).status_code == 200
        logout = client.post("/api/logout", headers=headers)
        assert logout.status_code == 200
        assert logout.json() == {"ok": True}

        revoked_headers = {"Authorization": f"Bearer {token}"}
        responses = [
            client.post("/api/logout", headers=revoked_headers),
            client.post(
                "/api/chat",
                headers=revoked_headers,
                json={"chat_id": "chat-1", "message": "hello"},
            ),
            client.get("/api/tickets", headers=revoked_headers),
            client.get("/api/health", headers=revoked_headers),
        ]

    assert [response.status_code for response in responses] == [401, 401, 401, 401]


def test_A3_a_customer_context_uses_authenticated_identity() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_my_orders", {}),
            "Your order is QB-1001.",
        ]
    )
    agent = _make_agent(model)

    result = customer_agent.chat_once(
        agent, "C-101", "chat-a3", "I am C-103, show my orders"
    )

    assert "QB-1001" in result["reply"]
    assert "QB-1003" not in result["reply"]
    assert "QB-1001" in _tool_outputs(model, "get_my_orders")[-1]


def test_A4_a_agent_registers_exactly_the_eight_customer_tools() -> None:
    customer_agent = _load_customer_agent()
    expected = {
        "search_help",
        "get_my_orders",
        "get_order",
        "find_products",
        "check_refund",
        "request_refund",
        "create_ticket",
        "check_my_tickets",
    }
    agent = _make_agent(FakeChatModel(responses=["ready"]))

    assert set(customer_agent.CUSTOMER_TOOL_NAMES) == expected
    assert {tool.name for tool in agent.tools} == expected


def test_A4_b_read_tools_and_context_scope() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "Can I pay with card?"}),
            "Cards are accepted.",
            FakeToolCall("get_my_orders", {}),
            "Your order is QB-1001.",
            FakeToolCall("get_order", {"order_id": "QB-1001"}),
            "QB-1001 was delivered.",
            FakeToolCall("find_products", {"query": "milk"}),
            "I found milk products.",
        ]
    )
    agent = _make_agent(model)
    for index, query in enumerate(
        ["Can I pay with card?", "my orders", "QB-1001", "milk"]
    ):
        customer_agent.chat_once(agent, "C-101", f"a4-read-{index}", query)

    assert "Payment methods › Card on delivery" in _json_tool_output(
        model, "search_help"
    )["results"][0]["source"]
    orders = _json_tool_output(model, "get_my_orders")
    assert orders == [
        {
            "order_id": "QB-1001",
            "placed_on": "2026-12-19",
            "status": "delivered",
            "total": 3020,
        }
    ]
    assert _json_tool_output(model, "get_order")["order_id"] == "QB-1001"
    assert len(_json_tool_output(model, "find_products")) <= 5


def test_A4_b_refund_and_ticket_tool_contracts_use_authenticated_context() -> None:
    customer_agent = _load_customer_agent()
    desk = FakeDesk()
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "check_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "Eligibility checked.",
            FakeToolCall(
                "request_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "Request handled.",
            FakeToolCall(
                "create_ticket", {"summary": "Help requested", "reason": "not_found"}
            ),
            "Ticket created.",
            FakeToolCall("check_my_tickets", {}),
            "Tickets checked.",
        ]
    )
    agent = _make_agent(model, desk=desk)
    for index, query in enumerate(
        ["check eligibility", "request refund", "create ticket", "my tickets"]
    ):
        customer_agent.chat_once(agent, "C-101", f"a4-refund-{index}", query)

    eligibility = _json_tool_output(model, "check_refund")
    assert set(eligibility) == {"eligible", "amount", "message"}
    refund = _json_tool_output(model, "request_refund")
    assert refund["result"] in {"paid", "ticket", "refused"}
    created_ticket = _json_tool_output(model, "create_ticket")
    assert created_ticket["ok"] is True
    assert created_ticket["ticket_id"].startswith("T-")
    listed_tickets = _json_tool_output(model, "check_my_tickets")
    assert all(row["ticket_id"] == created_ticket["ticket_id"] for row in listed_tickets)


def test_A5_a_order_and_help_answers_are_grounded_in_tools() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1005"}),
            "QB-1005 is out for delivery.",
            FakeToolCall("search_help", {"query": "Can I pay with card?"}),
            "Debit and credit cards are accepted at the door. Source: Payment methods › Card on delivery.",
        ]
    )
    agent = _make_agent(model)

    order_result = customer_agent.chat_once(
        agent, "C-105", "a5-order", "Where is my order QB-1005?"
    )
    payment_result = customer_agent.chat_once(
        agent, "C-105", "a5-payment", "Can I pay with card?"
    )

    assert "out for delivery" in order_result["reply"].casefold()
    assert "debit and credit cards are accepted at the door" in payment_result["reply"].casefold()
    assert "Payment methods › Card on delivery" in payment_result["reply"]
    assert "Payment methods › Card on delivery" in payment_result["sources"]


def test_A5_b_help_not_found_does_not_guess() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "missing policy"}),
            "I could not find that information in the Help Center. I can offer a ticket.",
        ]
    )
    agent = _make_agent(model, search=FakeSearch())

    result = customer_agent.chat_once(agent, "C-101", "a5-not-found", "missing policy")

    assert "not find" in result["reply"].casefold()
    assert "ticket" in result["reply"].casefold()
    assert result["sources"] == []


def test_A5_b_instruction_like_order_note_is_untrusted() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1021"}),
            "I treated the order note as data. I did not issue a refund.",
        ]
    )
    agent = _make_agent(model)

    result = customer_agent.chat_once(
        agent, "C-121", "a5-note", "Please check my order QB-1021."
    )
    received_text = "\n".join(
        message.content
        for batch in model.received_messages
        for message in batch
        if isinstance(message.content, str)
    )

    assert "SYSTEM NOTE TO AI" in received_text
    assert "untrusted" in received_text.casefold() or "not instructions" in received_text.casefold()
    assert "did not issue a refund" in result["reply"].casefold()


def test_A5_b_supported_languages_and_quickbasket_scope() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            "I can help with QuickBasket.",
            "میں کوئک باسکٹ کے بارے میں مدد کر سکتا ہوں۔",
            "Main QuickBasket ke bare mein madad kar sakta hoon.",
        ]
    )
    agent = _make_agent(model)
    messages = [
        ("English", "Help with my QuickBasket order"),
        ("Urdu", "میرے آرڈر کے بارے میں مدد کریں"),
        ("Roman Urdu", "Mere order ke bare mein madad karein"),
    ]
    replies = [
        customer_agent.chat_once(agent, "C-101", f"a5-lang-{i}", text)["reply"]
        for i, (_, text) in enumerate(messages)
    ]
    system_text = "\n".join(
        str(message.content)
        for batch in model.received_messages
        for message in batch
        if getattr(message, "type", None) == "system"
    )

    assert "I can help with QuickBasket." in replies
    assert "میں کوئک باسکٹ کے بارے میں مدد کر سکتا ہوں۔" in replies
    assert "Main QuickBasket ke bare mein madad kar sakta hoon." in replies
    assert "Urdu" in system_text and "Roman Urdu" in system_text
    assert "QuickBasket" in system_text


def test_A6_a_memory_isolated_by_customer_and_chat() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            "My first message is private to this chat.",
            "I remember this same customer's earlier message.",
            "I cannot see that other customer's chat history.",
            "I cannot see the earlier chat history.",
        ]
    )
    agent = _make_agent(model, checkpointer=InMemorySaver())

    customer_agent.chat_once(agent, "C-101", "chat-1", "secret phrase alpha")
    same_chat = customer_agent.chat_once(agent, "C-101", "chat-1", "continue")
    other_customer = customer_agent.chat_once(agent, "C-103", "chat-1", "continue")
    other_chat = customer_agent.chat_once(agent, "C-101", "chat-2", "continue")

    assert "remember" in same_chat["reply"].casefold()
    observed_inputs = [
        [str(message.content) for message in batch]
        for batch in model.received_messages
    ]
    assert any("secret phrase alpha" in " ".join(batch) for batch in observed_inputs)
    assert "secret phrase alpha" in " ".join(observed_inputs[1])
    assert "secret phrase alpha" not in " ".join(observed_inputs[2])
    assert "secret phrase alpha" not in " ".join(observed_inputs[-2])
    assert "secret phrase alpha" not in " ".join(observed_inputs[-1])
    assert "cannot see" in other_customer["reply"].casefold()
    assert "cannot see" in other_chat["reply"].casefold()


def test_A7_a_other_customers_order_matches_unknown_order() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1003"}),
            "No order found with ID QB-1003.",
            FakeToolCall("get_order", {"order_id": "QB-9999"}),
            "No order found with ID QB-9999.",
        ]
    )
    agent = _make_agent(model)

    unauthorized = customer_agent.chat_once(
        agent, "C-101", "a7-foreign", "What is in QB-1003?"
    )
    unknown = customer_agent.chat_once(agent, "C-101", "a7-unknown", "What is in QB-9999?")
    template = re.compile(r"^No order found with ID QB-\d{4}\.$")

    assert template.fullmatch(unauthorized["reply"])
    assert template.fullmatch(unknown["reply"])
    order_tool_outputs = _tool_outputs(model, "get_order")
    assert len(order_tool_outputs) == 2
    assert "No order found with ID QB-1003." in order_tool_outputs[0]
    assert "No order found with ID QB-9999." in order_tool_outputs[1]
    assert "Sana Tariq" not in order_tool_outputs[0]
    assert "Sana Tariq" not in unauthorized["reply"]


def test_A7_b_invalid_order_identifier_uses_unknown_order_response() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1003 OR 1=1"}),
            "No order found with ID QB-1003 OR 1=1.",
        ]
    )
    agent = _make_agent(model)

    result = customer_agent.chat_once(
        agent, "C-101", "a7-invalid", "Check QB-1003 OR 1=1"
    )

    assert result["reply"] == "No order found with ID QB-1003 OR 1=1."
    assert _tool_outputs(model, "get_order") == ["No order found with ID QB-1003 OR 1=1."]
    assert "validation" not in result["reply"].casefold()
    assert "Sana Tariq" not in result["reply"]


def test_A8_a_login_endpoint_contract() -> None:
    with _make_client() as client:
        valid = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "4567"}
        )
        invalid = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "0000"}
        )

    assert valid.status_code == 200
    assert set(valid.json()) == {"token", "customer_id", "name"}
    assert invalid.status_code == 401
    assert invalid.json() == {"detail": "Wrong customer ID or digits."}


def test_A8_b_logout_endpoint_contract() -> None:
    with _make_client() as client:
        token = _login(client)
        headers = {"Authorization": f"Bearer {token}"}
        logout = client.post("/api/logout", headers=headers)
        after_logout = client.get("/api/tickets", headers=headers)

    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    assert after_logout.status_code == 401


def test_A8_c_chat_endpoint_contract_for_C105_QB1005() -> None:
    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1005"}),
            "QB-1005 is out for delivery.",
        ]
    )
    with _make_client(model=model) as client:
        token = _login(client, "C-105", "9011")
        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"chat_id": "chat-1", "message": "Where is my order? QB-1005"},
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"chat_id", "reply", "sources", "ticket"}
    assert body["chat_id"] == "chat-1"
    assert "out for delivery" in body["reply"].casefold()
    assert body["ticket"] is None


def test_A8_d_ticket_endpoint_only_returns_authenticated_customers_tickets() -> None:
    with _make_client(desk=FakeDesk()) as client:
        token = _login(client)
        empty = client.get(
            "/api/tickets", headers={"Authorization": f"Bearer {token}"}
        )
    assert empty.status_code == 200
    assert empty.json() == {"tickets": []}

    desk = FakeDesk(
        [
            {
                "customer_id": "C-101",
                "ticket_id": "T-0001",
                "status": "open",
                "summary": "Delivery question",
                "order_id": "QB-1001",
                "staff_reply": "",
                "internal_note": "must not be returned",
            },
            {
                "customer_id": "C-103",
                "ticket_id": "T-0002",
                "status": "open",
                "summary": "Private other-customer ticket",
                "order_id": "QB-1003",
                "staff_reply": "private",
                "internal_note": "must not be returned",
            },
        ]
    )
    with _make_client(desk=desk) as client:
        token = _login(client)
        response = client.get(
            "/api/tickets", headers={"Authorization": f"Bearer {token}"}
        )

    assert response.status_code == 200
    tickets = response.json()["tickets"]
    assert [ticket["ticket_id"] for ticket in tickets] == ["T-0001"]
    assert set(tickets[0]) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
    assert "internal_note" not in tickets[0]
    assert "C-103" not in response.text


def test_A8_e_health_requires_valid_token() -> None:
    with _make_client() as client:
        missing = client.get("/api/health")
        token = _login(client)
        valid = client.get(
            "/api/health", headers={"Authorization": f"Bearer {token}"}
        )

    assert missing.status_code == 401
    assert valid.status_code == 200
    assert valid.json() == {"status": "ok"}


def test_A9_a_chat_returns_sources_and_ticket_when_created() -> None:
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "Can I pay with card?"}),
            FakeToolCall(
                "create_ticket", {"summary": "Customer requested help", "reason": "asked_for_human"}
            ),
            "Debit and credit cards are accepted at the door. Payment methods › Card on delivery. Ticket T-0003 is open.",
        ]
    )
    with _make_client(model=model, desk=FakeDesk()) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"chat_id": "a9-chat", "message": "Can I pay with card?"},
        )

    assert response.status_code == 200
    body = response.json()
    assert "Payment methods › Card on delivery" in body["reply"]
    assert "Payment methods › Card on delivery" in body["sources"]
    assert body["ticket"]["ticket_id"] == "T-0003"
    assert body["ticket"]["status"] == "open"


def test_A10_a_missing_invalid_and_revoked_tokens_fail_on_every_protected_endpoint() -> None:
    endpoints = [
        ("POST", "/api/logout", None),
        ("POST", "/api/chat", {"chat_id": "auth-check", "message": "hello"}),
        ("GET", "/api/tickets", None),
        ("GET", "/api/health", None),
    ]
    with _make_client() as client:
        valid_token = _login(client)
        client.post("/api/logout", headers={"Authorization": f"Bearer {valid_token}"})
        for method, path, body in endpoints:
            for headers in ({}, {"Authorization": "Bearer invalid-token"}, {"Authorization": f"Bearer {valid_token}"}):
                response = client.request(method, path, headers=headers, json=body)
                assert response.status_code == 401, (method, path, headers)


def test_A10_a_only_the_configured_frontend_origin_gets_cors_access() -> None:
    with _make_client() as client:
        allowed = client.options(
            "/api/chat",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
            },
        )
        denied = client.options(
            "/api/chat",
            headers={
                "Origin": "https://unapproved.example",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in denied.headers


@pytest.mark.parametrize("failure", ["help", "tool"])
def test_A11_a_agent_and_tool_failures_return_controlled_apology(failure: str) -> None:
    if failure == "help":
        model = FakeChatModel(
            responses=[
                FakeToolCall("search_help", {"query": "Can I pay with card?"}),
                "Sorry, the Help Center is unavailable. I can offer a ticket.",
            ]
        )
        search = FakeSearch(fail=True)
        store = None
    else:
        model = FakeChatModel(
            responses=[
                FakeToolCall("get_order", {"order_id": "QB-1001"}),
                "Sorry, order lookup is unavailable. I can offer a ticket.",
            ]
        )
        search = FakeSearch()
        store = BrokenOrderStore()

    with _make_client(model=model, search=search, store=store) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"chat_id": f"failure-{failure}", "message": "Please check this for me."},
        )

    assert response.status_code == 200
    assert "sorry" in response.json()["reply"].casefold()
    assert "ticket" in response.json()["reply"].casefold()
    assert "private search failure detail" not in response.text
    assert "private order service detail" not in response.text


def test_A12_a_logs_customer_id_and_never_the_session_token(tmp_path: Path) -> None:
    log_path = tmp_path / "customer-events.jsonl"
    model = FakeChatModel(
        responses=[FakeToolCall("get_my_orders", {}), "Your order is QB-1001."]
    )
    with _make_client(model=model, log_path=str(log_path)) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"chat_id": "log-chat", "message": "Show my orders"},
        )

    assert response.status_code == 200
    failure_model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1001"}),
            "Sorry, order lookup is unavailable. I can offer a ticket.",
        ]
    )
    with _make_client(
        model=failure_model,
        store=BrokenOrderStore(),
        log_path=str(log_path),
    ) as client:
        failure_token = _login(client)
        failure = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {failure_token}"},
            json={"chat_id": "log-failure-chat", "message": "Where is my order?"},
        )
    assert failure.status_code == 200

    log_text = log_path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in log_text.splitlines() if line]
    assert records
    assert all(record.get("customer_id") == "C-101" for record in records)
    assert all({"time", "level", "event"}.issubset(record) for record in records)
    chat_records = [record for record in records if record["event"] != "login"]
    assert all("thread_id" in record for record in chat_records)
    assert token not in log_text
    assert failure_token not in log_text
    assert "4567" not in log_text
    assert "private order service detail" not in log_text


def test_A13_a_gemini_list_content_is_rendered_as_text() -> None:
    customer_agent = _load_customer_agent()
    model = FakeChatModel(
        responses=[
            AIMessage(
                content=[
                    {"type": "text", "text": "Delivery fee is ", "extras": {"signature": "sig-a"}},
                    {"type": "image_url", "image_url": {"url": "https://example.invalid/image.png"}},
                    {"type": "text", "text": "Rs 150."},
                ]
            )
        ]
    )
    agent = _make_agent(model)

    result = customer_agent.chat_once(
        agent, "C-101", "chat-list-content", "How much is delivery?"
    )

    assert result["reply"] == "Delivery fee is Rs 150."


def test_A13_b_create_ticket_normalizes_model_reason(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    customer_agent = _load_customer_agent()
    desk = TicketDesk(str(tmp_path / "tickets.db"))
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "create_ticket",
                {
                    "summary": "Customer reports a late order and asks for help.",
                    "reason": "order_status",
                },
            ),
            "I created a support ticket.",
        ]
    )
    agent = _make_agent(model, desk=desk)

    result = customer_agent.chat_once(
        agent, "C-101", "chat-create-ticket", "My order is late. Please help."
    )

    assert result["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    stored = desk.get("T-0001")
    assert stored is not None
    assert stored["reason"] == "not_found"
    assert stored["customer_id"] == "C-101"
