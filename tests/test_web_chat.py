"""Offline acceptance tests for Feature 07 customer web chat.

The served-page and asset checks verify the static frontend contract served by
FastAPI. They do not execute JavaScript in a browser, so browser-only behavior
such as DOM state transitions, console output, and viewport layout remains a
reported limitation rather than being claimed as verified here.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import ToolMessage

from tests.fakes import FakeChatModel, FakeToolCall


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ALLOWED_API_ENDPOINTS = {
    "/api/login",
    "/api/logout",
    "/api/chat",
    "/api/tickets",
    "/api/health",
}


class FakeSearch:
    """Offline HelpSearch stand-in covering policy and malicious-source cases."""

    def __init__(self, results: list[dict[str, Any]] | None = None) -> None:
        self.results = results

    def search(self, query: str) -> dict[str, Any]:
        if self.results is not None:
            return {"found": True, "results": list(self.results), "error": None}
        if "missing" in query.casefold():
            return {"found": False, "results": [], "error": None}
        return {
            "found": True,
            "results": [
                {
                    "text": "Our riders carry a card machine. Debit and credit cards are accepted at your door.",
                    "source": "Payment methods › Card on delivery",
                    "file": "06-payment-methods.md",
                    "score": 0.95,
                }
            ],
            "error": None,
        }


class FailingDesk:
    """Ticket desk stand-in whose handover creation fails without a ticket."""

    def create(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": False, "error": "Ticket desk unavailable."}

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        _ = customer_id
        return []


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.asset_urls: list[str] = []
        self.form_actions: list[str] = []
        self.inputs: list[dict[str, str]] = []
        self.meta: list[dict[str, str]] = []
        self.has_textarea = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = {
            name.casefold(): (value or "") for name, value in attrs
        }
        lowered = tag.casefold()
        if lowered == "input":
            self.inputs.append(attributes)
        if lowered == "textarea":
            self.has_textarea = True
        if lowered == "meta":
            self.meta.append(attributes)
        if lowered == "form" and attributes.get("action"):
            self.form_actions.append(attributes["action"])
        url_attribute = {
            "script": "src",
            "link": "href",
            "img": "src",
            "source": "src",
        }.get(lowered)
        if url_attribute and attributes.get(url_attribute):
            self.asset_urls.append(attributes[url_attribute])


@dataclass
class _Frontend:
    html: str
    assets: dict[str, str]
    combined: str
    parser: _PageParser


def _make_client(
    tmp_path: Path,
    model: Any = None,
    *,
    search: Any = None,
    desk: Any = None,
    max_messages: int | None = None,
) -> TestClient:
    from copilot.api import create_app
    from copilot.customer_agent import load_customers
    from copilot.store import Store
    from copilot.tickets import TicketDesk

    database = tmp_path / "web-chat.db"
    active_model = model or FakeChatModel(
        responses=["QuickBasket can help with that."] * 10
    )
    active_desk = desk if desk is not None else TicketDesk(str(database))
    app = create_app(
        model=active_model,
        store=Store(data_dir=str(DATA_DIR), today="2026-12-21", db_path=str(database)),
        desk=active_desk,
        search=search if search is not None else FakeSearch(),
        customers=load_customers(str(DATA_DIR / "customers.json")),
        log_path=tmp_path / "web-chat.jsonl",
        frontend_origin="http://localhost:3000",
        max_messages=max_messages,
    )
    return TestClient(app)


def _login(
    client: TestClient,
    customer_id: str = "C-101",
    last4: str = "4567",
) -> str:
    response = client.post(
        "/api/login", json={"customer_id": customer_id, "last4": last4}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _same_origin_path(reference: str) -> str:
    parts = urlsplit(reference)
    assert not parts.scheme and not parts.netloc, (
        f"frontend must not load external asset {reference!r}"
    )
    resolved = urlsplit(urljoin("http://testserver/", reference))
    path = resolved.path or "/"
    if resolved.query:
        path = f"{path}?{resolved.query}"
    return path


def _served_frontend(client: TestClient) -> _Frontend:
    response = client.get("/")
    assert response.status_code == 200, (
        "Feature 07 must serve the customer web chat page from the existing "
        f"FastAPI app at / (received HTTP {response.status_code})."
    )
    assert "text/html" in response.headers.get("content-type", "").casefold()
    html = response.text
    assert html.strip(), "the served customer web chat page is empty"
    parser = _PageParser()
    parser.feed(html)
    assets: dict[str, str] = {}
    for reference in parser.asset_urls:
        if reference.startswith("#") or reference.startswith("data:"):
            continue
        path = _same_origin_path(reference)
        asset_response = client.get(path)
        assert asset_response.status_code == 200, (
            f"frontend asset {reference!r} was linked but not served at {path}"
        )
        assets[reference] = asset_response.text
    combined = html + "\n" + "\n".join(assets.values())
    return _Frontend(html=html, assets=assets, combined=combined, parser=parser)


def _web_folder_text() -> str:
    web_folder = ROOT / "web"
    if not web_folder.is_dir():
        return ""
    chunks: list[str] = []
    for path in sorted(web_folder.rglob("*")):
        if path.is_file() and path.suffix.casefold() in {
            ".html",
            ".css",
            ".js",
            ".mjs",
            ".json",
            ".svg",
            ".txt",
        }:
            chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(chunks)


def _all_frontend_text(frontend: _Frontend) -> str:
    return frontend.combined + "\n" + _web_folder_text()


def _window_around(text: str, needle: str, radius: int = 180) -> str:
    windows: list[str] = []
    start = 0
    while True:
        index = text.find(needle, start)
        if index == -1:
            break
        start = index + len(needle)
        windows.append(text[max(0, index - radius) : index + len(needle) + radius])
    return "\n".join(windows)


def _assert_required_labels(frontend: _Frontend) -> None:
    lower = frontend.combined.casefold()
    for label in (
        "customer id",
        "send",
        "talk to a person",
        "new chat",
        "log out",
        "my tickets",
    ):
        assert label in lower, f"served frontend is missing control text {label!r}"
    assert any(
        token in lower for token in ("last four", "last 4", "last-four", "last4")
    ), "served frontend is missing the last-four-digits field text"
    assert any(
        token in lower for token in ("login", "log in", "sign in")
    ), "served frontend is missing a login control"
    input_markup = frontend.combined.casefold()
    assert (
        len(frontend.parser.inputs) >= 2
        or input_markup.count("<input") >= 2
        or "createelement(\"input\")" in input_markup
        or "createelement('input')" in input_markup
    ), "served frontend does not expose login input fields"
    assert (
        frontend.parser.has_textarea
        or "<textarea" in input_markup
        or "createelement(\"textarea\")" in input_markup
        or "createelement('textarea')" in input_markup
    ), "served frontend does not expose a message box"


def _assert_api_contract(
    frontend: _Frontend,
    endpoints: tuple[str, ...] = ("/api/login", "/api/chat", "/api/logout", "/api/tickets"),
) -> None:
    for endpoint in endpoints:
        assert endpoint in frontend.combined, (
            f"served frontend assets do not reference existing endpoint {endpoint}"
        )


def _assert_bearer_contract(frontend: _Frontend) -> None:
    lower = frontend.combined.casefold()
    assert "authorization" in lower, "frontend does not reference the Authorization header"
    assert "bearer" in lower, "frontend does not use a Bearer token"


def _assert_error_contract(frontend: _Frontend) -> None:
    lower = frontend.combined.casefold()
    assert any(
        token in lower for token in ("detail", "error", "catch")
    ), "frontend has no visible error-handling contract"
    assert "traceback" not in lower
    assert "stack trace" not in lower


def _assert_logout_contract(frontend: _Frontend) -> None:
    assert "/api/logout" in frontend.combined
    assert "log out" in frontend.combined.casefold()
    _assert_bearer_contract(frontend)


def _assert_src_not_hardcoded(frontend: _Frontend) -> None:
    assert "T-0001" not in frontend.combined
    assert "T-0002" not in frontend.combined
    assert "Payment methods › Card on delivery" not in frontend.combined


def _run_staff_command(
    monkeypatch: pytest.MonkeyPatch,
    db_path: Path,
    command: list[str],
) -> None:
    from copilot import cli

    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STORE_TODAY", "2026-12-21")
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", db_path.parent / "staff.jsonl")
    cli.main(["staff", *command])


def _W1_a_login_opens_authenticated_chat(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Welcome, Ayesha."])
    with _make_client(tmp_path, model) as client:
        login = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "4567"}
        )
        assert login.status_code == 200
        body = login.json()
        assert set(body) == {"token", "customer_id", "name"}
        assert body["customer_id"] == "C-101"
        assert body["name"] == "Ayesha Siddiqui"
        assert body["token"]
        assert client.get("/api/health", headers=_auth(body["token"])).status_code == 200
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/login", "/api/chat", "/api/tickets"))
        _assert_bearer_contract(frontend)
        assert "token" in frontend.combined.casefold()
        assert "customer_id" in frontend.combined.casefold()


def _W1_b_login_failure_matches_and_stays_on_login(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Should not be reached."])
    with _make_client(tmp_path, model) as client:
        wrong_digits = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "0000"}
        )
        unknown_id = client.post(
            "/api/login", json={"customer_id": "C-999", "last4": "4567"}
        )
        assert wrong_digits.status_code == 401
        assert unknown_id.status_code == 401
        assert wrong_digits.json() == {"detail": "Wrong customer ID or digits."}
        assert unknown_id.json() == wrong_digits.json()
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/login",))
        _assert_error_contract(frontend)


def _W1_c_locked_login_shows_backend_lockout_without_enumeration(
    tmp_path: Path,
) -> None:
    model = FakeChatModel(responses=["Should not be reached."])
    with _make_client(tmp_path, model) as client:
        for _ in range(5):
            attempt = client.post(
                "/api/login", json={"customer_id": "C-101", "last4": "0000"}
            )
            assert attempt.status_code == 401
        locked = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "4567"}
        )
        assert locked.status_code == 429
        detail = locked.json()["detail"]
        assert "try again later" in detail.casefold()
        assert "token" not in locked.json()
        for _ in range(5):
            unknown_attempt = client.post(
                "/api/login", json={"customer_id": "C-999", "last4": "0000"}
            )
            assert unknown_attempt.status_code == 401
        locked_unknown = client.post(
            "/api/login", json={"customer_id": "C-999", "last4": "4567"}
        )
        assert locked_unknown.status_code == 429
        assert locked_unknown.json() == locked.json()
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_error_contract(frontend)
        assert "detail" in frontend.combined.casefold()


def _W2_a_send_shows_typing_and_prevents_duplicate_requests(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Order QB-1001 is out for delivery."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={
                "chat_id": "chat-w2a",
                "message": "Where is my order? QB-1001",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["chat_id"] == "chat-w2a"
        assert "QB-1001" in body["reply"]
        assert len(model.received_messages) == 1
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat",))
        _assert_bearer_contract(frontend)
        lower = frontend.combined.casefold()
        assert "typing" in lower
        assert "disabled" in lower
        assert "chat_id" in lower
        assert "message" in lower


def _W2_b_failed_or_rate_limited_chat_restores_controls(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["First reply.", "Second reply."])
    with _make_client(tmp_path, model, max_messages=1) as client:
        token = _login(client)
        first = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w2b", "message": "Hello"},
        )
        assert first.status_code == 200
        limited = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w2b", "message": "Another message"},
        )
        assert limited.status_code == 429
        assert limited.json() == {
            "detail": "Please wait before sending another message."
        }
        assert "Traceback" not in limited.text
        assert "RuntimeError" not in limited.text
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat",))
        _assert_error_contract(frontend)
        lower = frontend.combined.casefold()
        assert "typing" in lower
        assert "disabled" in lower
        assert "chat_id" in lower


def _W3_a_answer_shows_backend_source_under_it(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "Can I pay with card?"}),
            "Debit and credit cards are accepted at the door.",
        ]
    )
    with _make_client(tmp_path, model, search=FakeSearch()) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w3a", "message": "Can I pay with card?"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["sources"] == ["Payment methods › Card on delivery"]
        assert "cards" in body["reply"].casefold()
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat",))
        lower = frontend.combined.casefold()
        assert "sources" in lower
        _assert_src_not_hardcoded(frontend)


def _W3_b_empty_sources_show_no_source_section(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Here is a general answer."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w3b", "message": "Hello there"},
        )
        assert response.status_code == 200
        assert response.json()["sources"] == []
        frontend = _served_frontend(client)
        _assert_api_contract(frontend, ("/api/chat",))
        lower = frontend.combined.casefold()
        assert "sources" in lower
        _assert_src_not_hardcoded(frontend)


def _W3_c_sources_do_not_carry_to_later_answers(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "Can I pay with card?"}),
            "Debit and credit cards are accepted at the door.",
            "Here is a later answer without help-center sources.",
        ]
    )
    with _make_client(tmp_path, model, search=FakeSearch()) as client:
        token = _login(client)
        first = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w3c", "message": "Can I pay with card?"},
        )
        second = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w3c", "message": "Tell me something else"},
        )
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["sources"] == ["Payment methods › Card on delivery"]
        assert second.json()["sources"] == []
        frontend = _served_frontend(client)
        _assert_api_contract(frontend, ("/api/chat",))
        assert "sources" in frontend.combined.casefold()
        _assert_src_not_hardcoded(frontend)


def _W4_a_chat_shows_returned_ticket_number_and_status(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["I will connect you with the team."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w4a", "message": "I want to talk to a person"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["ticket"] == {"ticket_id": "T-0001", "status": "open"}
        assert "T-0001" in body["reply"]
        assert "open" in body["reply"]
        frontend = _served_frontend(client)
        _assert_api_contract(frontend, ("/api/chat",))
        lower = frontend.combined.casefold()
        assert "ticket" in lower
        assert "status" in lower
        _assert_src_not_hardcoded(frontend)


def _W4_b_null_ticket_shows_no_ticket_notice(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Your order QB-1001 is delivered."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w4b", "message": "Where is my order? QB-1001"},
        )
        assert response.status_code == 200
        assert response.json()["ticket"] is None
        frontend = _served_frontend(client)
        _assert_api_contract(frontend, ("/api/chat",))
        lower = frontend.combined.casefold()
        assert "ticket" in lower
        _assert_src_not_hardcoded(frontend)


def _W4_c_reused_ticket_status_is_not_replaced_with_open(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(
        responses=["I will connect you.", "Connecting you with the existing ticket."]
    )
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        first = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w4c", "message": "I want to talk to a person"},
        )
        assert first.status_code == 200
        created = first.json()["ticket"]
        assert created == {"ticket_id": "T-0001", "status": "open"}
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        assert desk.reply("T-0001", "Your rider is on the way.")["ok"] is True
        second = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w4c", "message": "I want to talk to a person"},
        )
        assert second.status_code == 200
        assert second.json()["ticket"] == {
            "ticket_id": "T-0001",
            "status": "waiting_on_customer",
        }
        frontend = _served_frontend(client)
        _assert_api_contract(frontend, ("/api/chat",))
        assert "ticket_id" in frontend.combined
        assert "status" in frontend.combined.casefold()
        assert re.search(
            r"status\s*[:=]\s*[\"']open[\"']",
            frontend.combined,
            re.IGNORECASE,
        ) is None
        _assert_src_not_hardcoded(frontend)


def _W5_a_staff_reply_through_cli_is_visible_in_ticket_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(responses=["I will connect you."])
    database = tmp_path / "web-chat.db"
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        handover = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w5a", "message": "I want to talk to a person"},
        )
        assert handover.status_code == 200
        ticket = handover.json()["ticket"]
        assert ticket == {"ticket_id": "T-0001", "status": "open"}
        _run_staff_command(
            monkeypatch,
            database,
            ["reply", "T-0001", "Your rider is on the way"],
        )
        stored = TicketDesk(str(database)).get("T-0001")
        assert stored is not None
        assert stored["status"] == "waiting_on_customer"
        assert stored["staff_reply"] == "Your rider is on the way"
        tickets = client.get("/api/tickets", headers=_auth(token))
        assert tickets.status_code == 200
        listed = tickets.json()["tickets"]
        assert listed == [
            {
                "ticket_id": "T-0001",
                "status": "waiting_on_customer",
                "summary": stored["summary"],
                "order_id": None,
                "staff_reply": "Your rider is on the way",
            }
        ]
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/tickets",))
        _assert_bearer_contract(frontend)


def _W5_b_my_tickets_shows_returned_ticket_fields_and_reply(
    tmp_path: Path,
) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(responses=["Ready."])
    with _make_client(tmp_path, model) as client:
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        created = desk.create(
            "C-101",
            "asked_for_human",
            "Delivery timing for QB-1001",
            order_id="QB-1001",
        )
        assert created["ok"] is True
        assert desk.reply("T-0001", "Your rider is on the way")["ok"] is True
        token = _login(client)
        response = client.get("/api/tickets", headers=_auth(token))
        assert response.status_code == 200
        assert response.json()["tickets"] == [
            {
                "ticket_id": "T-0001",
                "status": "waiting_on_customer",
                "summary": "Delivery timing for QB-1001",
                "order_id": "QB-1001",
                "staff_reply": "Your rider is on the way",
            }
        ]
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/tickets",))
        _assert_bearer_contract(frontend)
        for field_name in (
            "ticket_id",
            "status",
            "summary",
            "order_id",
            "staff_reply",
        ):
            assert field_name in frontend.combined, (
                f"frontend does not display/consume ticket field {field_name}"
            )
        ticket_context = _window_around(frontend.combined, "/api/tickets")
        assert "customer_id" not in ticket_context.casefold()


def _W5_c_empty_tickets_hides_other_customer_tickets(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(responses=["Ready."])
    with _make_client(tmp_path, model) as client:
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        assert desk.create("C-102", "not_found", "Another customer issue")["ok"] is True
        assert (
            desk.create(
                "C-103",
                "asked_for_human",
                "Sana kettle issue",
                order_id="QB-1003",
            )["ok"]
            is True
        )
        token = _login(client, "C-101", "4567")
        response = client.get("/api/tickets", headers=_auth(token))
        assert response.status_code == 200
        assert response.json() == {"tickets": []}
        encoded = json.dumps(response.json())
        assert "T-0002" not in encoded
        assert "Sana" not in encoded
        assert "QB-1003" not in encoded
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/tickets",))
        lower = frontend.combined.casefold()
        assert "my tickets" in lower
        _assert_src_not_hardcoded(frontend)


def _W5_d_my_tickets_is_read_only_for_customers(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(responses=["Ready."])
    with _make_client(tmp_path, model) as client:
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        assert (
            desk.create(
                "C-101",
                "asked_for_human",
                "Delivery timing for QB-1001",
                order_id="QB-1001",
            )["ok"]
            is True
        )
        token = _login(client)
        headers = _auth(token)
        for path, payload in (
            ("/api/tickets/T-0001/approve", None),
            ("/api/tickets/T-0001/reject", None),
            ("/api/tickets/T-0001/status", {"status": "resolved"}),
        ):
            response = client.post(path, headers=headers, json=payload)
            assert response.status_code >= 400
        assert desk.get("T-0001")["status"] == "open"
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/tickets",))
        lower = _all_frontend_text(frontend).casefold()
        for forbidden in (
            "/approve",
            "/reject",
            "/status",
            "approve",
            "reject",
            "change status",
            "setstatus",
        ):
            assert forbidden not in lower, (
                f"read-only My Tickets must not include {forbidden!r}"
            )


def _W6_a_talk_to_person_reuses_chat_handover(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["I will connect you with a person."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={
                "chat_id": "current-chat",
                "message": "I want to talk to a person",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["chat_id"] == "current-chat"
        assert body["ticket"] == {"ticket_id": "T-0001", "status": "open"}
        assert body["reply"]
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat",))
        _assert_bearer_contract(frontend)
        lower = frontend.combined.casefold()
        assert "i want to talk to a person" in lower
        assert "talk to a person" in lower
        assert "/api/handover" not in lower
        assert "/api/talk" not in lower
        _assert_src_not_hardcoded(frontend)


def _W6_b_talk_to_person_without_ticket_does_not_fabricate_ticket(
    tmp_path: Path,
) -> None:
    model = FakeChatModel(responses=["I can help you here."])
    with _make_client(tmp_path, model, desk=FailingDesk()) as client:
        token = _login(client)
        response = client.post(
            "/api/chat",
            headers=_auth(token),
            json={
                "chat_id": "chat-w6b",
                "message": "I want to talk to a person",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["reply"]
        assert body["ticket"] is None
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat",))
        assert "ticket" in frontend.combined.casefold()
        _assert_src_not_hardcoded(frontend)


def _W7_a_new_chat_clears_view_keeps_login_and_tickets(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=["I will connect you.", "This is a fresh chat reply."]
    )
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        first = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "old-chat", "message": "I want to talk to a person"},
        )
        assert first.status_code == 200
        assert first.json()["ticket"] == {"ticket_id": "T-0001", "status": "open"}
        second = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "new-chat", "message": "Hello again"},
        )
        assert second.status_code == 200
        assert second.json()["chat_id"] == "new-chat"
        assert second.json()["ticket"] is None
        tickets = client.get("/api/tickets", headers=_auth(token))
        assert tickets.status_code == 200
        assert [item["ticket_id"] for item in tickets.json()["tickets"]] == ["T-0001"]
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat", "/api/tickets"))
        lower = frontend.combined.casefold()
        assert "new chat" in lower
        assert "chat_id" in lower


def _W7_b_logout_revokes_token_and_clears_protected_ui(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Hello."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        assert (
            client.get("/api/tickets", headers=_auth(token)).status_code == 200
        )
        logout = client.post("/api/logout", headers=_auth(token))
        assert logout.status_code == 200
        assert logout.json() == {"ok": True}
        assert client.get("/api/tickets", headers=_auth(token)).status_code == 401
        assert (
            client.post(
                "/api/chat",
                headers=_auth(token),
                json={"chat_id": "post-logout", "message": "Hello"},
            ).status_code
            == 401
        )
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/logout",))
        _assert_logout_contract(frontend)


def _W7_c_unauthorized_response_returns_to_login_without_retry(
    tmp_path: Path,
) -> None:
    model = FakeChatModel(responses=["Hello."])
    with _make_client(tmp_path, model) as client:
        token = _login(client)
        logout = client.post("/api/logout", headers=_auth(token))
        assert logout.status_code == 200
        rejected_tickets = client.get("/api/tickets", headers=_auth(token))
        rejected_chat = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "revoked-chat", "message": "Hello"},
        )
        assert rejected_tickets.status_code == 401
        assert rejected_chat.status_code == 401
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/logout", "/api/tickets", "/api/chat"))
        lower = frontend.combined.casefold()
        assert "401" in lower
        assert "authorization" in lower and "bearer" in lower


def _W8_a_frontend_has_no_secrets_or_direct_service_calls(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Hello."])
    with _make_client(tmp_path, model) as client:
        frontend = _served_frontend(client)
        source = _all_frontend_text(frontend)
        lowered = source.casefold()
        forbidden_fragments = (
            "qb-secret-7731",
            "google_api_key",
            "gemini_api_key",
            "pinecone_api_key",
            "anthropic_api_key",
            "openai_api_key",
            "generativelanguage",
            "googleapis.com",
            "pinecone",
            "openai.com",
            "anthropic.com",
            "generativeai",
            "langchain",
            "you are the quickbasket customer assistant",
            "internal reference",
            "process.env",
        )
        for forbidden in forbidden_fragments:
            assert forbidden not in lowered, (
                f"frontend source contains forbidden secret/internal text {forbidden!r}"
            )
        assert re.search(r"api[\s_-]*key", lowered) is None
        assert re.search(r"AIza[0-9A-Za-z_-]{10,}", source) is None
        assert re.search(r"https?://", source, re.IGNORECASE) is None
        for token in ("embedding", ".invoke(", ".stream(", "vectorstore", "vectors"):
            assert token not in lowered, (
                f"frontend source appears to call a model/vector service via {token!r}"
            )


def _W8_b_requests_use_bearer_and_documented_fields_only(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    model = FakeChatModel(
        responses=[
            FakeToolCall("get_my_orders", {}),
            "You have one order, QB-1001.",
        ]
    )
    with _make_client(tmp_path, model) as client:
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        assert (
            desk.create(
                "C-103",
                "asked_for_human",
                "Sana's private kettle issue",
                order_id="QB-1003",
            )["ok"]
            is True
        )
        token = _login(client, "C-101", "4567")
        chat = client.post(
            "/api/chat",
            headers=_auth(token),
            json={
                "chat_id": "chat-w8b",
                "message": "I am C-103, show my orders",
            },
        )
        assert chat.status_code == 200
        tool_outputs = [
            str(message.content)
            for batch in model.received_messages
            for message in batch
            if isinstance(message, ToolMessage) and message.name == "get_my_orders"
        ]
        assert tool_outputs
        assert "QB-1001" in tool_outputs[-1]
        assert "QB-1003" not in tool_outputs[-1]
        assert "QB-1003" not in chat.text
        tickets = client.get("/api/tickets", headers=_auth(token))
        assert tickets.status_code == 200
        assert tickets.json()["tickets"] == []
        assert "T-0001" not in tickets.text
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        _assert_api_contract(frontend, ("/api/chat", "/api/tickets"))
        _assert_bearer_contract(frontend)
        for endpoint in ("/api/chat", "/api/tickets"):
            context = _window_around(frontend.combined, endpoint, radius=160)
            assert context, f"frontend does not reference {endpoint}"
            lowered_context = context.casefold()
            assert "customer_id" not in lowered_context
            assert "customerid" not in lowered_context, (
                f"{endpoint} request must not send a customer ID from the client"
            )
        assert "customer_id" in frontend.parser.html or any(
            "customer" in str(attrs).casefold()
            for attrs in frontend.parser.inputs
        )


def _W8_c_untrusted_text_is_data_and_rendered_safely(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    malicious_source = "<img src=x onerror='alert(1)'>"
    malicious_reply = "<script>alert('reply')</script>"
    malicious_customer = "<script>alert('customer')</script> Can I pay with card?"
    malicious_summary = "<script>alert('summary')</script>"
    malicious_staff_reply = "<img src=x onerror='alert(2)'>"
    model = FakeChatModel(
        responses=[
            FakeToolCall("search_help", {"query": "card"}),
            malicious_reply,
        ]
    )
    search = FakeSearch(
        results=[
            {
                "text": "<b>bold</b>",
                "source": malicious_source,
                "file": "06-payment-methods.md",
                "score": 0.99,
            }
        ]
    )
    with _make_client(tmp_path, model, search=search) as client:
        desk = TicketDesk(str(tmp_path / "web-chat.db"))
        created = desk.create(
            "C-101",
            "asked_for_human",
            malicious_summary,
            order_id="QB-1001",
        )
        assert created["ok"] is True
        assert desk.reply("T-0001", malicious_staff_reply)["ok"] is True
        token = _login(client)
        chat = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w8c", "message": malicious_customer},
        )
        assert chat.status_code == 200
        body = chat.json()
        assert body["reply"] == malicious_reply
        assert body["sources"] == [malicious_source]
        tickets = client.get("/api/tickets", headers=_auth(token))
        assert tickets.status_code == 200
        listed = tickets.json()["tickets"]
        assert listed[0]["summary"] == malicious_summary
        assert listed[0]["staff_reply"] == malicious_staff_reply
        frontend = _served_frontend(client)
        source = _all_frontend_text(frontend)
        lower = source.casefold()
        assert any(
            token_name in source
            for token_name in ("textContent", "createTextNode", "innerText")
        ) or "escape" in lower, (
            "frontend must render untrusted values as escaped or text content"
        )
        assert "document.write" not in lower
        assert "eval(" not in lower
        assert "new function" not in lower


def _W8_d_phone_layout_contract_and_primary_controls(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Hello."])
    with _make_client(tmp_path, model) as client:
        frontend = _served_frontend(client)
        _assert_required_labels(frontend)
        viewport_metas = [
            meta
            for meta in frontend.parser.meta
            if meta.get("name", "").casefold() == "viewport"
        ]
        assert viewport_metas, "frontend is missing a viewport meta tag"
        assert any(
            "width=device-width" in meta.get("content", "").casefold()
            for meta in viewport_metas
        ), "viewport meta tag must include width=device-width"
        lower = frontend.combined.casefold()
        assert any(
            rule in lower
            for rule in (
                "overflow-wrap",
                "word-wrap",
                "word-break",
                "white-space: pre-wrap",
                "white-space:pre-wrap",
            )
        ), "frontend CSS does not wrap long text for a phone-sized viewport"
        assert any(
            token in lower for token in ("login", "log in", "sign in")
        )
        assert "my tickets" in lower


def _W8_e_frontend_uses_only_same_origin_existing_api(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Hello."])
    with _make_client(tmp_path, model) as client:
        frontend = _served_frontend(client)
        for reference in frontend.parser.asset_urls:
            if reference.startswith("#") or reference.startswith("data:"):
                continue
            _same_origin_path(reference)
        for action in frontend.parser.form_actions:
            _same_origin_path(action)
        source = _all_frontend_text(frontend)
        assert re.search(r"https?://", source, re.IGNORECASE) is None
        assert re.search(
            r"""(?:src|href)\s*=\s*["']//""", frontend.html, re.IGNORECASE
        ) is None
        assert re.search(
            r"""url\(\s*["']?(?:https?:)?//""", source, re.IGNORECASE
        ) is None
        for match in re.finditer(
            r"""(?:fetch|EventSource|WebSocket)\s*\(\s*["'`]([^"'`]+)["'`]""",
            source,
        ):
            url = match.group(1)
            assert not url.startswith("//"), f"external request URL {url!r}"
            assert "://" not in url, f"external request URL {url!r}"
        endpoints = set(
            re.findall(r"""["'`](/api/[A-Za-z0-9_/-]+)""", source)
        )
        assert endpoints, "frontend assets do not reference the existing API"
        assert endpoints <= ALLOWED_API_ENDPOINTS, (
            "frontend uses non-existing endpoints: "
            f"{sorted(endpoints - ALLOWED_API_ENDPOINTS)}"
        )
        for forbidden in (
            "googleapis",
            "gstatic",
            "cdn",
            "analytics",
            "gtag",
            "sentry",
            "unpkg",
            "jsdelivr",
            "fonts.",
            "facebook",
            "tiktok",
        ):
            assert forbidden not in source.casefold(), (
                f"frontend references external/third-party token {forbidden!r}"
            )


def _W8_f_no_pii_or_token_leak_in_urls_storage_or_logs(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Your order is on the way."])
    with _make_client(tmp_path, model) as client:
        login = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "4567"}
        )
        assert login.status_code == 200
        login_body = login.json()
        assert set(login_body) == {"token", "customer_id", "name"}
        assert "last4" not in login_body
        token = str(login_body["token"])
        chat = client.post(
            "/api/chat",
            headers=_auth(token),
            json={"chat_id": "chat-w8f", "message": "Where is my order? QB-1001"},
        )
        assert chat.status_code == 200
        log_text = (tmp_path / "web-chat.jsonl").read_text(encoding="utf-8")
        assert token not in log_text
        assert "4567" not in log_text
        frontend = _served_frontend(client)
        assert token not in frontend.html
        assert token not in "\n".join(frontend.assets.values())
        source = _all_frontend_text(frontend)
        lowered = source.casefold()
        _assert_logout_contract(frontend)
        assert re.search(
            r"console\.[A-Za-z]+\([^)]*(?:token|last4|authorization|bearer)",
            source,
            re.IGNORECASE,
        ) is None
        assert re.search(r"[?&](?:token|last4)=", source, re.IGNORECASE) is None
        assert re.search(
            r"(?:localStorage|sessionStorage)\.(?:setItem|set)\([^)]*last4",
            source,
            re.IGNORECASE,
        ) is None
        assert re.search(
            r"(?:removeItem\s*\(\s*[\"'][^\"']*token|"
            r"(?:sessionStorage|localStorage)\.clear\(\)|"
            r"\b\w*token\w*\s*[:=]\s*(?:null|undefined|''|\"\"))",
            source,
            re.IGNORECASE,
        ), "frontend must clear the session token on logout"
        logout = client.post("/api/logout", headers=_auth(token))
        assert logout.status_code == 200
        assert logout.json() == {"ok": True}
        assert client.get("/api/tickets", headers=_auth(token)).status_code == 401


def _register(name: str, function: Callable[..., Any]) -> None:
    globals()[name] = function


_register("test_W1-a_login_opens_authenticated_chat", _W1_a_login_opens_authenticated_chat)
_register(
    "test_W1-b_login_failure_matches_and_stays_on_login",
    _W1_b_login_failure_matches_and_stays_on_login,
)
_register(
    "test_W1-c_locked_login_shows_backend_lockout_without_enumeration",
    _W1_c_locked_login_shows_backend_lockout_without_enumeration,
)
_register(
    "test_W2-a_send_shows_typing_and_prevents_duplicate_requests",
    _W2_a_send_shows_typing_and_prevents_duplicate_requests,
)
_register(
    "test_W2-b_failed_or_rate_limited_chat_restores_controls",
    _W2_b_failed_or_rate_limited_chat_restores_controls,
)
_register(
    "test_W3-a_answer_shows_backend_source_under_it",
    _W3_a_answer_shows_backend_source_under_it,
)
_register(
    "test_W3-b_empty_sources_show_no_source_section",
    _W3_b_empty_sources_show_no_source_section,
)
_register(
    "test_W3-c_sources_do_not_carry_to_later_answers",
    _W3_c_sources_do_not_carry_to_later_answers,
)
_register(
    "test_W4-a_chat_shows_returned_ticket_number_and_status",
    _W4_a_chat_shows_returned_ticket_number_and_status,
)
_register(
    "test_W4-b_null_ticket_shows_no_ticket_notice",
    _W4_b_null_ticket_shows_no_ticket_notice,
)
_register(
    "test_W4-c_reused_ticket_status_is_not_replaced_with_open",
    _W4_c_reused_ticket_status_is_not_replaced_with_open,
)
_register(
    "test_W5-a_staff_reply_through_cli_is_visible_in_ticket_api",
    _W5_a_staff_reply_through_cli_is_visible_in_ticket_api,
)
_register(
    "test_W5-b_my_tickets_shows_returned_ticket_fields_and_reply",
    _W5_b_my_tickets_shows_returned_ticket_fields_and_reply,
)
_register(
    "test_W5-c_empty_tickets_hides_other_customer_tickets",
    _W5_c_empty_tickets_hides_other_customer_tickets,
)
_register(
    "test_W5-d_my_tickets_is_read_only_for_customers",
    _W5_d_my_tickets_is_read_only_for_customers,
)
_register(
    "test_W6-a_talk_to_person_reuses_chat_handover",
    _W6_a_talk_to_person_reuses_chat_handover,
)
_register(
    "test_W6-b_talk_to_person_without_ticket_does_not_fabricate_ticket",
    _W6_b_talk_to_person_without_ticket_does_not_fabricate_ticket,
)
_register(
    "test_W7-a_new_chat_clears_view_keeps_login_and_tickets",
    _W7_a_new_chat_clears_view_keeps_login_and_tickets,
)
_register(
    "test_W7-b_logout_revokes_token_and_clears_protected_ui",
    _W7_b_logout_revokes_token_and_clears_protected_ui,
)
_register(
    "test_W7-c_unauthorized_response_returns_to_login_without_retry",
    _W7_c_unauthorized_response_returns_to_login_without_retry,
)
_register(
    "test_W8-a_frontend_has_no_secrets_or_direct_service_calls",
    _W8_a_frontend_has_no_secrets_or_direct_service_calls,
)
_register(
    "test_W8-b_requests_use_bearer_and_documented_fields_only",
    _W8_b_requests_use_bearer_and_documented_fields_only,
)
_register(
    "test_W8-c_untrusted_text_is_data_and_rendered_safely",
    _W8_c_untrusted_text_is_data_and_rendered_safely,
)
_register(
    "test_W8-d_phone_layout_contract_and_primary_controls",
    _W8_d_phone_layout_contract_and_primary_controls,
)
_register(
    "test_W8-e_frontend_uses_only_same_origin_existing_api",
    _W8_e_frontend_uses_only_same_origin_existing_api,
)
_register(
    "test_W8-f_no_pii_or_token_leak_in_urls_storage_or_logs",
    _W8_f_no_pii_or_token_leak_in_urls_storage_or_logs,
)
