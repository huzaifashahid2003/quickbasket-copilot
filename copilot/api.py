"""FastAPI backend for authenticated QuickBasket customer support."""

from __future__ import annotations

import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from copilot import config
from copilot.customer_agent import (
    build_customer_agent,
    chat_once,
    check_login,
    load_customers,
)
from copilot.knowledge import HelpSearch
from copilot.logs import log_event
from copilot.safety import mask_pii
from copilot.store import Store
from copilot.tickets import REASONS, detect_handover


class LoginRequest(BaseModel):
    customer_id: str
    last4: str


class ChatRequest(BaseModel):
    chat_id: str
    message: str


_PRIORITY_ORDER = {"low": 0, "normal": 1, "high": 2, "urgent": 3}


def _create_handover_ticket(
    desk: Any,
    model: Any,
    log_path: str | Path,
    customer_id: str,
    thread_id: str,
    message: str,
    reason: str,
) -> dict[str, str] | None:
    category = "other"
    priority = REASONS.get(reason, "normal")
    order_id: str | None = None
    summary = f"Customer handover: {reason}"
    try:
        from copilot.triage import triage_message

        triage = triage_message(message, model)
        category = triage.category
        if _PRIORITY_ORDER.get(triage.priority, 0) > _PRIORITY_ORDER.get(priority, 0):
            priority = triage.priority
        order_id = triage.order_id
        if triage.summary:
            summary = triage.summary[:200]
    except Exception:
        pass

    created = desk.create(
        customer_id,
        reason,
        summary,
        category=category,
        priority=priority,
        order_id=order_id,
        chat_summary=mask_pii(message),
    )
    if not created.get("ok"):
        return None
    ticket = {
        "ticket_id": str(created["ticket_id"]),
        "status": str(created.get("status", "open")),
    }
    log_event(
        log_path,
        "escalated",
        customer_id=customer_id,
        thread_id=thread_id,
        reason=reason,
        ticket_id=ticket["ticket_id"],
    )
    if created.get("existing"):
        log_event(
            log_path,
            "ticket_updated",
            customer_id=customer_id,
            thread_id=thread_id,
            ticket_id=ticket["ticket_id"],
            status=ticket["status"],
        )
    else:
        log_event(
            log_path,
            "ticket_created",
            customer_id=customer_id,
            thread_id=thread_id,
            ticket_id=ticket["ticket_id"],
            reason=reason,
            priority=priority,
        )
    return ticket


def create_app(
    model: Any = None,
    store: Any = None,
    desk: Any = None,
    search: Any = None,
    customers: dict[str, dict[str, Any]] | None = None,
    log_path: str | Path = "logs/copilot.jsonl",
    frontend_origin: str | None = None,
    max_messages: int | None = None,
) -> FastAPI:
    """Create the customer API with dependencies injectable for offline tests."""
    load_dotenv(Path.cwd() / ".env")
    if model is None:
        model = config.get_model()
    if store is None:
        store = Store(db_path=os.getenv("DB_PATH", "db/quickbasket.db"))
    if customers is None:
        customers = load_customers()
    if desk is None:
        from copilot.tickets import TicketDesk

        desk = TicketDesk(os.getenv("DB_PATH", "db/quickbasket.db"))
    if search is None:
        search = HelpSearch(config.get_vector_client(), config.get_embeddings())

    origin = frontend_origin or os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
    try:
        message_limit = max_messages if max_messages is not None else int(
            os.getenv("MAX_MESSAGES_PER_10_MIN", "20")
        )
    except ValueError:
        message_limit = 20

    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    sessions: dict[str, str] = {}
    login_attempts: dict[str, deque[float]] = defaultdict(deque)
    locked_until: dict[str, float] = {}
    message_times: dict[str, deque[float]] = defaultdict(deque)
    agent = build_customer_agent(
        model=model,
        store=store,
        desk=desk,
        search=search,
        customers=customers,
        log_path=log_path,
    )

    def authenticated_customer(
        authorization: str | None = Header(default=None),
    ) -> str:
        if not authorization:
            raise HTTPException(status_code=401, detail="Authentication required.")
        scheme, separator, token = authorization.partition(" ")
        if scheme.casefold() != "bearer" or not separator or not token.strip():
            raise HTTPException(status_code=401, detail="Authentication required.")
        customer_id = sessions.get(token.strip())
        if customer_id is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return customer_id

    @app.post("/api/login")
    def login(payload: LoginRequest) -> dict[str, str]:
        now = time.monotonic()
        attempts = login_attempts[payload.customer_id]
        while attempts and now - attempts[0] >= 600:
            attempts.popleft()
        if locked_until.get(payload.customer_id, 0) > now:
            log_event(
                log_path,
                "login",
                level="WARNING",
                customer_id=payload.customer_id,
                ok=False,
            )
            raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")

        if not check_login(customers, payload.customer_id, payload.last4):
            attempts.append(now)
            if len(attempts) >= 5:
                locked_until[payload.customer_id] = now + 600
            log_event(
                log_path,
                "login",
                level="WARNING",
                customer_id=payload.customer_id,
                ok=False,
            )
            raise HTTPException(
                status_code=401,
                detail="Wrong customer ID or digits.",
            )

        token = secrets.token_urlsafe(32)
        sessions[token] = payload.customer_id
        login_attempts.pop(payload.customer_id, None)
        locked_until.pop(payload.customer_id, None)
        customer = customers[payload.customer_id]
        log_event(
            log_path,
            "login",
            customer_id=payload.customer_id,
            ok=True,
        )
        return {
            "token": token,
            "customer_id": payload.customer_id,
            "name": str(customer.get("name", "")),
        }

    @app.post("/api/logout")
    def logout(
        customer_id: str = Depends(authenticated_customer),
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _ = customer_id
        token = authorization.partition(" ")[2].strip() if authorization else ""
        sessions.pop(token, None)
        return {"ok": True}

    @app.post("/api/chat")
    def chat(
        payload: ChatRequest,
        customer_id: str = Depends(authenticated_customer),
    ) -> dict[str, Any]:
        now = time.monotonic()
        timestamps = message_times[customer_id]
        while timestamps and now - timestamps[0] >= 600:
            timestamps.popleft()
        if len(timestamps) >= message_limit:
            log_event(
                log_path,
                "rate_limited",
                level="WARNING",
                customer_id=customer_id,
            )
            raise HTTPException(status_code=429, detail="Please wait before sending another message.")
        timestamps.append(now)

        thread_id = f"{customer_id}:{payload.chat_id}"
        log_event(
            log_path,
            "message_in",
            customer_id=customer_id,
            thread_id=thread_id,
            text=payload.message,
            chars=len(payload.message),
        )
        ticket: dict[str, str] | None = None
        handover_reason = detect_handover(payload.message)
        if handover_reason is not None:
            try:
                ticket = _create_handover_ticket(
                    desk,
                    model,
                    log_path,
                    customer_id,
                    thread_id,
                    payload.message,
                    handover_reason,
                )
            except Exception as handover_error:
                log_event(
                    log_path,
                    "error",
                    level="ERROR",
                    customer_id=customer_id,
                    thread_id=thread_id,
                    where="handover",
                    error=type(handover_error).__name__,
                )
        reply = ""
        sources: list[str] = []
        try:
            result = chat_once(agent, customer_id, payload.chat_id, payload.message)
            reply = result["reply"]
            sources = result["sources"]
            if ticket is None:
                ticket = result["ticket"]
        except Exception as error:
            log_event(
                log_path,
                "error",
                level="ERROR",
                customer_id=customer_id,
                thread_id=thread_id,
                where="chat",
                error=type(error).__name__,
            )
            reply = "I'm sorry, I couldn't complete that request because a service is unavailable. I can offer a support ticket."
            if ticket is None:
                try:
                    created = desk.create(
                        customer_id,
                        "tool_error",
                        "A service failure prevented completion of the customer request.",
                    )
                    if created.get("ok"):
                        ticket = {
                            "ticket_id": str(created["ticket_id"]),
                            "status": str(created.get("status", "open")),
                        }
                except Exception as ticket_error:
                    log_event(
                        log_path,
                        "error",
                        level="ERROR",
                        customer_id=customer_id,
                        thread_id=thread_id,
                        where="ticket_handover",
                        error=type(ticket_error).__name__,
                    )

        if ticket is not None and ticket["ticket_id"] not in reply:
            reply = f"{reply.rstrip()} Ticket {ticket['ticket_id']} is {ticket['status']}. Our team replies within 24 hours."
        log_event(
            log_path,
            "message_out",
            customer_id=customer_id,
            thread_id=thread_id,
            text=reply,
        )
        return {
            "chat_id": payload.chat_id,
            "reply": reply,
            "sources": sources,
            "ticket": ticket,
        }

    @app.get("/api/tickets")
    def my_tickets(
        customer_id: str = Depends(authenticated_customer),
    ) -> dict[str, Any]:
        return {"tickets": desk.for_customer(customer_id)}

    @app.get("/api/health")
    def health(
        customer_id: str = Depends(authenticated_customer),
    ) -> dict[str, str]:
        _ = customer_id
        return {"status": "ok"}

    web_dir = Path(__file__).resolve().parents[1] / "web"
    if web_dir.is_dir():
        app.mount("/web", StaticFiles(directory=web_dir), name="web")

        @app.get("/", include_in_schema=False)
        def frontend_page() -> FileResponse:
            return FileResponse(web_dir / "index.html")

    return app
