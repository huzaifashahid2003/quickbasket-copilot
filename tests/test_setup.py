import json
from pathlib import Path
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from copilot import config
from tests.fakes import FakeChatModel, FakeToolCall


ROOT = Path(__file__).resolve().parents[1]


def test_setup_data_files_contain_expected_records() -> None:
    orders = json.loads((ROOT / "data" / "orders.json").read_text(encoding="utf-8"))
    products = json.loads((ROOT / "data" / "products.json").read_text(encoding="utf-8"))

    assert len(orders) == 25
    assert len(products) == 20


def test_setup_fake_model_calls_a_tool_in_agent() -> None:
    calls: list[str] = []

    @tool
    def record_message(message: str) -> str:
        """Record a test message and return it."""
        calls.append(message)
        return message

    model = FakeChatModel(
        responses=[
            FakeToolCall(name="record_message", args={"message": "hello"}),
            "The tool returned hello.",
        ]
    )
    agent = create_agent(model=model, tools=[record_message])

    result: dict[str, Any] = agent.invoke(
        {"messages": [{"role": "user", "content": "Please record hello."}]}
    )

    assert calls == ["hello"]
    assert result["messages"][-1].content == "The tool returned hello."
    assert len(model.received_messages) == 2
    assert model.received_messages[0][-1].content == "Please record hello."


def test_setup_settings_are_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class StubModel:
        pass

    stub_model = StubModel()
    model_options: dict[str, Any] = {}

    def make_model(model: str, **kwargs: Any) -> StubModel:
        model_options.update(model=model, **kwargs)
        return stub_model

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("STORE_TODAY", raising=False)
    monkeypatch.delenv("REQUESTS_PER_MINUTE", raising=False)
    (tmp_path / ".env").write_text(
        "GOOGLE_API_KEY=test-key\n"
        "MODEL=google_genai:test-model\n"
        "STORE_TODAY=2026-12-21\n"
        "REQUESTS_PER_MINUTE=6\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "init_chat_model", make_model)

    model = config.get_model()

    assert model is stub_model
    assert model_options["model"] == "google_genai:test-model"
    assert model_options["retries"] == 3
    assert model_options["rate_limiter"].requests_per_second == 0.1
    assert "temperature" not in model_options
    assert config.store_today() == "2026-12-21"


def test_setup_fake_model_returns_structured_output() -> None:
    class SetupResult(BaseModel):
        status: str

    model = FakeChatModel(structured_responses=[{"status": "ready"}])
    structured_model = model.with_structured_output(SetupResult)

    result = structured_model.invoke([HumanMessage(content="Classify this message.")])

    assert result == SetupResult(status="ready")
    assert len(model.received_messages) == 1


def test_setup_get_model_requires_api_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("MODEL", "google_genai:test-model")

    with pytest.raises(ValueError, match="GOOGLE_API_KEY is missing"):
        config.get_model()


def test_setup_get_model_requires_model_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.delenv("MODEL", raising=False)

    with pytest.raises(ValueError, match="MODEL is missing"):
        config.get_model()
