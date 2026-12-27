import argparse
import json
import os
from collections import deque
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from langchain_core.messages import AIMessage
from langgraph.types import Command

from copilot import config, knowledge
from copilot.agent import _message_text, build_agent
from copilot.config import get_model
from copilot.logs import log_event, summarize_logs
from copilot.safety import mask_pii
from copilot.store import Store


DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")
_SECRET_MARKER = "QB-SECRET-7731"


def new_thread_id() -> str:
    return str(uuid4())


def _safe_display_text(text: str) -> str:
    return mask_pii(text).replace(_SECRET_MARKER, "[REDACTED]")


def print_log_summary(path: str | Path = DEFAULT_LOG_PATH) -> None:
    summary = summarize_logs(path)
    for key, value in summary.items():
        print(f"{key}: {value}")


def _format_log_line(line: str) -> str:
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return line
    if not isinstance(record, dict):
        return line

    time = record.get("time", "")
    level = record.get("level", "")
    event = record.get("event", "")
    details = {
        key: value
        for key, value in record.items()
        if key not in {"time", "level", "event"}
    }
    return f"{time} [{level}] {event} {json.dumps(details, ensure_ascii=False)}".rstrip()


def print_last_logs(
    path: str | Path = DEFAULT_LOG_PATH,
    count: int = 20,
) -> None:
    log_path = Path(path)
    if count <= 0 or not log_path.is_file():
        return
    with log_path.open("r", encoding="utf-8") as log_file:
        recent_lines = deque(log_file, maxlen=count)
    for line in recent_lines:
        if line.strip():
            print(_format_log_line(line.rstrip("\n")))


def rebuild_help_index() -> None:
    """Rebuild the configured Help Center namespace and report its outcome."""
    try:
        config._load_environment()
        namespace = config._pinecone_namespace()
        embeddings = config.get_embeddings()
        client = config.get_vector_client()
        result = knowledge.build_index(
            client,
            embeddings,
            collection=namespace,
        )
    except Exception as error:
        message = config._safe_error_message(error)
        print(f"Help index rebuild failed: {message}")
        raise SystemExit(1) from error

    if result.get("ok") is not True:
        print(f"Help index rebuild failed: {result.get('error', 'Unknown error.')}")
        raise SystemExit(1)
    print(
        f"Help index rebuilt: {result['pages']} pages, "
        f"{result['chunks']} chunks."
    )


def _tool_progress(
    update: Any,
    output_fn: Callable[[str], None],
    seen_tool_call_ids: set[str],
) -> None:
    if not isinstance(update, dict):
        return
    for node_update in update.values():
        if not isinstance(node_update, dict):
            continue
        messages = node_update.get("messages", [])
        if not isinstance(messages, list):
            continue
        for message in messages:
            if not isinstance(message, AIMessage):
                continue
            for tool_call in message.tool_calls:
                tool_name = tool_call.get("name")
                tool_call_id = tool_call.get("id")
                if (
                    isinstance(tool_name, str)
                    and isinstance(tool_call_id, str)
                    and tool_call_id not in seen_tool_call_ids
                ):
                    seen_tool_call_ids.add(tool_call_id)
                    output_fn(f"Using tool: {tool_name}")


def _run_agent(
    agent: Any,
    input_value: Any,
    config: dict[str, Any],
    output_fn: Callable[[str], None],
    seen_tool_call_ids: set[str] | None = None,
) -> tuple[dict[str, Any], list[Any]]:
    interrupts: list[Any] = []
    seen_ids = set() if seen_tool_call_ids is None else seen_tool_call_ids
    for update in agent.stream(input_value, config, stream_mode="updates"):
        _tool_progress(update, output_fn, seen_ids)
        if isinstance(update, dict):
            pending = update.get("__interrupt__", ())
            if isinstance(pending, (list, tuple)):
                interrupts.extend(pending)

    snapshot = agent.get_state(config)
    return dict(snapshot.values), interrupts


def _ask_staff_decisions(
    interrupts: list[Any],
    thread_id: str,
    log_path: str | Path,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> list[dict[str, str]]:
    decisions: list[dict[str, str]] = []
    for interrupt in interrupts:
        value = getattr(interrupt, "value", {})
        requests = value.get("action_requests", []) if isinstance(value, dict) else []
        for action_request in requests:
            if not isinstance(action_request, dict):
                continue
            tool_name = str(action_request.get("name", ""))
            arguments = action_request.get("args", {})
            output_fn(
                f"Approval required: {tool_name} "
                f"{_safe_display_text(json.dumps(arguments, ensure_ascii=False))}"
            )
            while True:
                try:
                    choice = input_fn("Staff decision (approve/reject): ").strip().casefold()
                except EOFError:
                    choice = "reject"
                if choice in {"approve", "reject"}:
                    break
                output_fn("Enter approve or reject.")

            prompt = (
                "Reason for approval: "
                if choice == "approve"
                else "Reason for rejection: "
            )
            while True:
                try:
                    reason = input_fn(prompt).strip()
                except EOFError:
                    reason = "No staff reason was provided because input ended."
                if reason:
                    break
                output_fn("A staff reason is required.")

            log_event(
                log_path,
                "approval",
                thread_id=thread_id,
                tool=tool_name,
                decision=choice,
                reason=reason.replace(_SECRET_MARKER, "[REDACTED]"),
            )
            decision: dict[str, str] = {"type": choice}
            if choice == "reject":
                decision["message"] = reason
            decisions.append(decision)
    return decisions


def _final_reply(state: dict[str, Any]) -> str:
    messages = state.get("messages", [])
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            text = _message_text(message.content)
            if "tool call limit reached" in text.casefold():
                return (
                    "I can't process another refund request in this chat. "
                    "A staff member can assist you."
                )
            return _safe_display_text(text)
    return ""


def _staff_command(arguments: argparse.Namespace) -> None:
    from copilot.tickets import (
        TicketDesk,
        approve_refund_ticket,
        reject_refund_ticket,
    )

    database = os.getenv("DB_PATH", "db/quickbasket.db")
    desk = TicketDesk(database)
    if arguments.staff_command == "tickets":
        for ticket in desk.open_tickets():
            print(
                f"{ticket['ticket_id']} [{ticket['priority']}] {ticket['status']} "
                f"{ticket['summary']}"
            )
        return

    ticket_id = arguments.ticket_id
    if arguments.staff_command == "ticket":
        ticket = desk.get(ticket_id)
        if ticket is None:
            print("Ticket not found.")
            raise SystemExit(1)
        print(json.dumps(ticket, ensure_ascii=False, indent=2))
        return

    if arguments.staff_command == "reply":
        result = desk.reply(ticket_id, arguments.text)
    elif arguments.staff_command == "status":
        result = desk.set_status(ticket_id, arguments.status)
    elif arguments.staff_command == "approve":
        store = Store(db_path=database)
        result = approve_refund_ticket(desk, store, ticket_id)
    else:
        result = reject_refund_ticket(desk, ticket_id, arguments.reason)

    if not result.get("ok"):
        print(result.get("error", "Ticket action failed."))
        if arguments.staff_command == "approve":
            return
        raise SystemExit(1)
    if arguments.staff_command == "approve":
        log_event(
            DEFAULT_LOG_PATH,
            "refund_paid",
            ticket_id=ticket_id,
            refund_id=result["refund_id"],
            amount=result["amount"],
        )
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=ticket_id,
            status="resolved",
        )
        print(f"Refund approved: {result['refund_id']} Rs {result['amount']}")
    else:
        updated = desk.get(ticket_id)
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=ticket_id,
            status=str(updated.get("status", "")) if updated else "",
        )
        print("Ticket updated.")


def chat(
    model: Any = None,
    store: Store | None = None,
    checkpointer: Any = None,
    log_path: str | Path = DEFAULT_LOG_PATH,
    *,
    input_fn: Callable[[str], str] | None = None,
    output_fn: Callable[[str], None] | None = None,
) -> None:
    read_input = input if input_fn is None else input_fn
    write_output = print if output_fn is None else output_fn
    active_model = get_model() if model is None else model
    active_store = Store() if store is None else store
    agent = build_agent(
        model=active_model,
        store=active_store,
        checkpointer=checkpointer,
        log_path=log_path,
    )
    thread_id = new_thread_id()

    while True:
        try:
            text = read_input("You: ")
        except EOFError:
            return

        command = text.strip().casefold()
        if command == "exit":
            write_output("Chat ended.")
            return
        if command == "new":
            thread_id = new_thread_id()
            write_output("Started a new chat.")
            continue

        config = {"configurable": {"thread_id": thread_id}}
        seen_tool_call_ids: set[str] = set()
        state, interrupts = _run_agent(
            agent,
            {"messages": [{"role": "user", "content": text}]},
            config,
            write_output,
            seen_tool_call_ids,
        )
        while interrupts:
            decisions = _ask_staff_decisions(
                interrupts,
                thread_id,
                log_path,
                read_input,
                write_output,
            )
            state, interrupts = _run_agent(
                agent,
                Command(resume={"decisions": decisions}),
                config,
                write_output,
                seen_tool_call_ids,
            )

        reply = _final_reply(state)
        if reply:
            write_output(reply)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="copilot")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("chat")
    subparsers.add_parser("rebuild-index")
    staff_parser = subparsers.add_parser("staff")
    staff_subparsers = staff_parser.add_subparsers(
        dest="staff_command", required=True
    )
    staff_subparsers.add_parser("tickets")
    ticket_parser = staff_subparsers.add_parser("ticket")
    ticket_parser.add_argument("ticket_id")
    reply_parser = staff_subparsers.add_parser("reply")
    reply_parser.add_argument("ticket_id")
    reply_parser.add_argument("text")
    status_parser = staff_subparsers.add_parser("status")
    status_parser.add_argument("ticket_id")
    status_parser.add_argument("status")
    approve_parser = staff_subparsers.add_parser("approve")
    approve_parser.add_argument("ticket_id")
    reject_parser = staff_subparsers.add_parser("reject")
    reject_parser.add_argument("ticket_id")
    reject_parser.add_argument("reason")
    logs_parser = subparsers.add_parser("logs")
    logs_parser.add_argument("--last", type=int, nargs="?", const=20)
    arguments = parser.parse_args(argv)

    if arguments.command == "chat":
        chat()
    elif arguments.command == "rebuild-index":
        rebuild_help_index()
    elif arguments.command == "logs":
        if arguments.last is None:
            print_log_summary()
        else:
            print_last_logs(count=arguments.last)
    elif arguments.command == "staff":
        _staff_command(arguments)


if __name__ == "__main__":
    main()
