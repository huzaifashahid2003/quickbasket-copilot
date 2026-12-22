import json
from pathlib import Path
from typing import Callable

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

import ui
from copilot.agent import build_agent
from copilot.store import Store
from tests.fakes import FakeChatModel


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


class DeferredRoot:
    def __init__(self) -> None:
        self.callbacks: list[Callable[[], None]] = []

    def after(self, _delay: int, callback: Callable[[], None]) -> None:
        self.callbacks.append(callback)


def _make_ui() -> tuple[ui.QuickBasketUI, list[tuple[str, str]]]:
    app = object.__new__(ui.QuickBasketUI)
    app.root = DeferredRoot()
    app.agent = object()
    app.thread_id = "ui-test-thread"
    displayed: list[tuple[str, str]] = []
    app._append_message = lambda sender, text: displayed.append((sender, text))
    app._refresh_log_summary = lambda: None
    app._set_busy = lambda _busy: None
    return app, displayed


def test_process_message_surfaces_worker_exception_after_callback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app, displayed = _make_ui()

    def fail_agent(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("model connection failed")

    monkeypatch.setattr(ui, "_run_agent", fail_agent)
    monkeypatch.setattr(ui, "DEFAULT_LOG_PATH", tmp_path / "copilot.jsonl")

    app._process_message("hello")

    assert len(app.root.callbacks) == 1
    app.root.callbacks[0]()

    assert displayed == [
        (
            "assistant",
            "I couldn't get a response from the model. Please check the connection and try again.",
        )
    ]
    error_event = json.loads(
        (tmp_path / "copilot.jsonl").read_text(encoding="utf-8")
    )
    assert error_event["event"] == "error"
    assert error_event["where"] == "ui"
    assert error_event["error"] == "RuntimeError"


def test_finish_reply_shows_fallback_for_empty_agent_reply() -> None:
    app, displayed = _make_ui()

    app._finish_reply("")

    assert displayed == [
        ("assistant", "I couldn't generate a reply. Please try again.")
    ]


def test_process_message_renders_fake_agent_reply(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app, displayed = _make_ui()
    monkeypatch.setattr(ui, "DEFAULT_LOG_PATH", tmp_path / "copilot.jsonl")
    app.agent = build_agent(
        model=FakeChatModel(
            responses=[
                AIMessage(
                    content=[
                        {
                            "type": "text",
                            "text": "Your order is on its way.",
                        }
                    ]
                )
            ]
        ),
        store=Store(data_dir=str(DATA_DIR), today="2026-12-21"),
        checkpointer=InMemorySaver(),
        log_path=tmp_path / "copilot.jsonl",
    )

    app._process_message("Where is my order?")

    assert len(app.root.callbacks) == 1
    app.root.callbacks[0]()

    assert displayed == [("assistant", "Your order is on its way.")]
