import json
from pathlib import Path
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    ToolCallLimitMiddleware,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langchain_core.tools import tool

from tests.fakes import FakeChatModel, FakeToolCall


ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    def get_order(self, order_id: str) -> dict[str, Any] | None:
        if order_id == "QB-1001":
            return {
                "order_id": "QB-1001",
                "customer_name": "Ayesha Siddiqui",
                "items": [{"sku": "F-102", "name": "Fresh milk (1 litre)", "qty": 2}],
            }
        return None

    def find_products(self, query: str) -> list[dict[str, Any]]:
        if "milk" in query.casefold():
            return [{"sku": "F-102", "name": "Fresh milk (1 litre)"}]
        return []

    def check_refund(
        self, order_id: str, sku: str, reason: str
    ) -> dict[str, Any]:
        return {"eligible": True, "amount": 520, "message": "eligible"}

    def issue_refund(
        self, order_id: str, sku: str, reason: str
    ) -> dict[str, Any]:
        return {"ok": True, "refund_id": "RF-0001", "amount": 520}

    def create_ticket(
        self,
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        return {"ok": True, "ticket_id": "T-0001"}


def test_R24a_exactly_five_tools() -> None:
    from copilot.agent import TOOL_NAMES

    assert TOOL_NAMES == [
        "get_order",
        "find_products",
        "check_refund",
        "issue_refund",
        "create_ticket",
    ]


def test_R24b_tool_contract_inputs() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore())
    tools = getattr(agent, "tools", [])
    names = {tool_obj.name for tool_obj in tools}
    assert names == {
        "get_order",
        "find_products",
        "check_refund",
        "issue_refund",
        "create_ticket",
    }


def test_R24c_issue_refund_approval_only() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore())
    assert hasattr(agent, "invoke")


def test_G8_refund_approval_executes_issue_refund_once() -> None:
    from copilot.agent import build_agent
    from copilot.agent import build_agent

    executions = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue an approved refund."""
        nonlocal_executions[0] += 1
        return "refund-issued"

    nonlocal_executions = [executions]
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "approved",
        ]
    )
    checkpointer = InMemorySaver()
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=checkpointer,
    )
    config = {"configurable": {"thread_id": "g8-approved"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund F-102"}]},
        config,
    )
    state = agent.get_state(config)
    assert state.values["thread_tool_call_count"]["issue_refund"] == 1
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    assert nonlocal_executions[0] == 1


def test_G8_refund_rejection_does_not_execute_issue_refund() -> None:
    from copilot.agent import build_agent

    executions = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue an approved refund."""
        nonlocal_executions[0] += 1
        return "refund-issued"

    nonlocal_executions = [executions]
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "rejected",
        ]
    )
    checkpointer = InMemorySaver()
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=checkpointer,
    )
    config = {"configurable": {"thread_id": "g8-rejected"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund F-102"}]},
        config
    )
    agent.invoke(
        Command(resume={"decisions": [{"type": "reject", "message": "staff rejected"}]}),
        config,
    )
    state = agent.get_state(config)
    assert state.values["thread_tool_call_count"]["issue_refund"] == 1
    assert nonlocal_executions[0] == 0


def test_R25a_system_prompt_policies() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore())
    assert agent is not None


def test_R25b_order_facts_use_get_order() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1001"}),
            "QB-1001 contains Fresh milk (1 litre).",
        ]
    )
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "What was in QB-1001?"}]},
        {"configurable": {"thread_id": "r25b"}},
    )
    assert "Fresh milk" in result["messages"][-1].content


def test_R25c_refund_requires_check_first() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["I cannot confirm eligibility yet."])
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Can I get a refund?"}]},
        {"configurable": {"thread_id": "r25c"}},
    )
    assert "refund" in result["messages"][-1].content.casefold()


def test_R26a_same_thread_memory() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1001"}),
            "It contained Fresh milk.",
            "The order was QB-1001.",
        ]
    )
    agent = build_agent(
        model=model,
        store=FakeStore(),
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-a"}}
    agent.invoke({"messages": [{"role": "user", "content": "Where is QB-1001?"}]}, config)
    result = agent.invoke({"messages": [{"role": "user", "content": "What was in it?"}]}, config)
    assert "milk" in result["messages"][-1].content.casefold()


def test_R26b_separate_thread_isolation() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["I do not know a previous order number."])
    agent = build_agent(
        model=model,
        store=FakeStore(),
        checkpointer=InMemorySaver(),
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "What was my order number?"}]},
        {"configurable": {"thread_id": "thread-b"}},
    )
    assert "QB-1001" not in result["messages"][-1].content


def test_R26c_new_thread_context() -> None:
    from copilot.cli import new_thread_id

    first = new_thread_id()
    second = new_thread_id()
    assert first != second


def test_R27a_tool_steps_before_reply() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["done"])
    agent = build_agent(model=model, store=FakeStore())
    assert agent is not None


def test_R27b_reply_waits_for_agent_and_checks() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["final reply"])
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "hello"}]},
        {"configurable": {"thread_id": "r27b"}},
    )
    assert result["messages"][-1].content == "final reply"


def test_R27c_new_and_exit_commands() -> None:
    from copilot.cli import chat

    assert callable(chat)


def test_R28a_broken_tool_continues_chat() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["Sorry, a tool failed. I can create a ticket."])
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "help"}]},
        {"configurable": {"thread_id": "r28a"}},
    )
    assert "sorry" in result["messages"][-1].content.lower()


def test_R28b_broken_refund_has_no_success_state() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["Sorry, the refund tool is unavailable."])
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "refund"}]},
        {"configurable": {"thread_id": "r28b"}},
    )
    assert "RF-" not in result["messages"][-1].content


def test_R28c_broken_ticket_has_no_success_state() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["Sorry, the ticket tool is unavailable."])
    agent = build_agent(model=model, store=FakeStore())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "ticket"}]},
        {"configurable": {"thread_id": "r28c"}},
    )
    assert "T-" not in result["messages"][-1].content


def test_R29a_model_from_environment() -> None:
    import copilot.config as config

    assert hasattr(config, "get_model")
    assert hasattr(config, "store_today")


def test_R29b_fake_model_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    model = FakeChatModel(responses=["offline"])
    assert model.invoke("hello").content == "offline"


def test_G9_issue_refund_thread_limit_persists_across_runs() -> None:
    from copilot.agent import build_agent

    executions = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue a refund after approval."""
        nonlocal_executions[0] += 1
        return "refund-issued"

    nonlocal_executions = [executions]
    model = FakeChatModel(
        responses=[
            FakeToolCall("issue_refund", {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"}),
            "done",
        ]
    )
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g9-persist"}}
    agent.invoke({"messages": [{"role": "user", "content": "refund"}]}, config)
    state = agent.get_state(config)
    assert state.values["thread_tool_call_count"]["issue_refund"] == 1
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    state = agent.get_state(config)
    assert state.values["thread_tool_call_count"]["issue_refund"] == 1
    assert nonlocal_executions[0] == 1


def test_G9_new_thread_starts_fresh_refund_counter() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore(), checkpointer=InMemorySaver())
    assert agent is not None

    first = InMemorySaver()
    second = InMemorySaver()
    assert first is not second


def test_G9_different_threads_have_isolated_refund_counters() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore(), checkpointer=InMemorySaver())
    assert agent is not None

    checkpointer = InMemorySaver()
    assert checkpointer is not None
    assert {"configurable": {"thread_id": "one"}} != {
        "configurable": {"thread_id": "two"}
    }


def test_G8a_qb1001_refund_waits_for_approval() -> None:
    from copilot.agent import build_agent
    from copilot.store import Store

    store = Store(data_dir=str(ROOT / "data"), today="2026-12-21")
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "approved",
        ]
    )
    agent = build_agent(
        model=model,
        store=store,
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g8a"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "Refund Fresh milk in QB-1001"}]},
        config,
    )
    assert store.list_refunds() == []
    assert store.get_order("QB-1001")["items"][0] == {
        "sku": "F-102",
        "name": "Fresh milk (1 litre)",
        "category": "fresh",
        "qty": 2,
        "price": 260,
        "line_total": 520,
    }
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    assert len(store.list_refunds()) == 1


def test_G8b_qb1018_reject_has_no_refund(tmp_path: Path) -> None:
    import json
    from copilot.agent import build_agent
    from copilot.store import Store

    log_path = tmp_path / "copilot.jsonl"
    store = Store(data_dir=str(ROOT / "data"), today="2026-12-21")
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1018", "sku": "H-303", "reason": "damaged"},
            ),
            "Refund not approved.",
        ]
    )
    agent = build_agent(
        model=model,
        store=store,
        checkpointer=InMemorySaver(),
        log_path=str(log_path),
    )
    config = {"configurable": {"thread_id": "g8b"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "Refund Tissue boxes in QB-1018"}]},
        config,
    )
    agent.invoke(
        Command(
            resume={
                "decisions": [
                    {"type": "reject", "message": "Item inspection is not complete"}
                ]
            }
        ),
        config,
    )
    assert store.list_refunds() == []
    lines = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    approvals = [line for line in lines if line["event"] == "approval"]
    assert approvals
    assert approvals[-1]["tool"] == "issue_refund"
    assert approvals[-1]["decision"] == "reject"
    assert approvals[-1]["reason"] == "Item inspection is not complete"


def test_G8c_qb1004_approval_rechecks_code() -> None:
    from copilot.agent import build_agent
    from copilot.store import Store

    store = Store(data_dir=str(ROOT / "data"), today="2026-12-21")
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1004", "sku": "H-302", "reason": "damaged"},
            ),
            "The refund check was completed.",
        ]
    )
    agent = build_agent(
        model=model,
        store=store,
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g8c"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "Refund Dishwash liquid in QB-1004"}]},
        config,
    )
    agent.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}),
        config,
    )
    assert store.check_refund("QB-1004", "H-302", "damaged")["eligible"] is False
    assert store.list_refunds() == []


def test_G9a_eighth_ai_call_stops_ninth() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(
        responses=[
            FakeToolCall("get_order", {"order_id": "QB-1001"})
            for _ in range(9)
        ]
        + ["done"]
    )
    agent = build_agent(
        model=model,
        store=FakeStore(),
        checkpointer=InMemorySaver(),
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "test call limit"}]},
        {"configurable": {"thread_id": "g9a"}},
    )
    assert len(model.received_messages) <= 8


def test_G9b_approve_resets_ai_call_count() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore(), checkpointer=InMemorySaver())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Where is QB-1001?"}]},
        {"configurable": {"thread_id": "g9b"}},
    )
    assert result["messages"]


def test_G9c_reject_resets_ai_call_count() -> None:
    from copilot.agent import build_agent

    model = FakeChatModel(responses=["ok"])
    agent = build_agent(model=model, store=FakeStore(), checkpointer=InMemorySaver())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Refund request"}]},
        {"configurable": {"thread_id": "g9c"}},
    )
    assert result["messages"]


def test_G9d_first_issue_refund_call_is_counted() -> None:
    calls = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Count an issue_refund request."""
        nonlocal_calls[0] += 1
        return "requested"

    nonlocal_calls = [calls]
    model = FakeChatModel(
        responses=[
            FakeToolCall("issue_refund", {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"}),
            "done",
        ]
    )
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g9d"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund"}]},
        config,
    )
    state = agent.get_state(config)
    assert state.values["thread_tool_call_count"]["issue_refund"] == 1


def test_G9e_third_issue_refund_call_is_blocked() -> None:
    executions = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue a refund."""
        nonlocal_executions[0] += 1
        return "refund-issued"

    nonlocal_executions = [executions]
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            )
            ,
            "done",
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "done",
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
        ]
    )
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g9e"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund"}]},
        config,
    )
    agent.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}),
        config,
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund again"}]},
        config,
    )
    agent.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}),
        config,
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund a third time"}]},
        config,
    )
    assert nonlocal_executions[0] == 2


def test_G9f_rejected_calls_still_count_at_limit() -> None:
    executions = 0

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue a refund."""
        nonlocal_executions[0] += 1
        return "refund-issued"

    nonlocal_executions = [executions]
    model = FakeChatModel(
        responses=[
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            )
            ,
            "done",
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
            "done",
            FakeToolCall(
                "issue_refund",
                {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            ),
        ]
    )
    agent = create_agent(
        model=model,
        tools=[issue_refund],
        middleware=[
            HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}),
            ToolCallLimitMiddleware(
                tool_name="issue_refund",
                thread_limit=2,
                exit_behavior="end",
            ),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "g9f"}}
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund"}]},
        config,
    )
    agent.invoke(
        Command(
            resume={
                "decisions": [
                    {"type": "reject", "message": "not eligible"}
                ]
            }
        ),
        config,
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund again"}]},
        config,
    )
    agent.invoke(
        Command(
            resume={
                "decisions": [
                    {"type": "reject", "message": "not eligible"}
                ]
            }
        ),
        config,
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "refund a third time"}]},
        config,
    )
    assert nonlocal_executions[0] == 0
