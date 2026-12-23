# Plan: Customer Agent and Backend

- Spec: specs/05-customer-agent/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Build the customer agent around the authenticated customer identity supplied by the backend. `create_app(...)` validates the bearer token and passes the resolved customer ID to `chat_once(...)`; `chat_once(...)` creates `CustomerContext(customer_id)`, and customer-scoped tools read only `runtime.context.customer_id`.
Use the injected Phase 1 `Store`, Feature 06 `TicketDesk`, and Feature 04 `HelpSearch` contracts. Build the agent with exactly `CUSTOMER_TOOL_NAMES` and the approved instructions and middleware.
Keep memory keyed by the required `customer_id:chat_id` thread ID. Keep session tokens in the app instance's session state, revoke them at logout, and apply the configured CORS origin.
Write offline tests first with `ScriptedChatModel`, injected fakes, `TicketDesk(":memory:")` where applicable, and FastAPI `TestClient`; implement in dependency order after those tests.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/customer_agent.py` | New | Implements `load_customers`, `check_login`, `CustomerContext`, `CUSTOMER_TOOL_NAMES`, `build_customer_agent`, `chat_once`, and the eight exact customer tools. |
| `copilot/api.py` | New | Implements `create_app` and the `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`, and `/api/health` endpoint contracts, authentication, CORS, safe errors, and customer-event logging. |
| `tests/test_customer_agent.py` | New | Offline tests for A3–A7 agent context, exact tool registry/contracts, grounding/instructions, and memory isolation. |
| `tests/test_api.py` | New | Offline `TestClient` tests for A1–A2 and A8–A12 endpoint, auth, CORS, failure, and logging contracts. |

## 3. Data
The supplied customer mapping is loaded by `load_customers(path="data/customers.json")`; login checks customer ID and the final four phone digits. After token authentication, the backend resolves the customer ID and supplies that ID in `CustomerContext(customer_id)`. The context contains `customer_id`; customer identity is never inferred from message text or a model-proposed argument.

An authenticated session maps an opaque bearer token to its customer ID in state owned by the app instance. Agent invocation context is `CustomerContext(customer_id)`. Conversation state uses the exact thread key `"customer_id:chat_id"`, for example `C-101:chat-1`; the same chat ID for C-103 resolves to a different key. No cross-customer or cross-chat history is supplied.

For customer-scoped tools, `runtime.context.customer_id` is authoritative. `get_my_orders()` and `check_my_tickets()` accept no identity argument; order and ticket lookups filter by that context. Example allowed order summary: `{"order_id":"QB-1001","placed_on":"2026-12-19","status":"delivered","total":3020}`. Tickets returned to customers contain only `ticket_id`, `status`, `summary`, `order_id`, and `staff_reply` as defined by `desk.for_customer`.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `load_customers(path="data/customers.json")` | Customer JSON path | `{customer_id: customer dict}` | Supplies records used by A1; do not log credentials or full phone data. |
| `check_login(customers, customer_id, last4)` | Customer mapping, submitted ID, submitted last four digits | `bool` | A1; unknown ID and incorrect digits produce the same API failure. |
| `CustomerContext` | `customer_id` | Dataclass context | A3, A4, A6, A7; customer ID is resolved by the authenticated backend. |
| `CUSTOMER_TOOL_NAMES` | None | Exact eight tool names | A4; names are `search_help`, `get_my_orders`, `get_order`, `find_products`, `check_refund`, `request_refund`, `create_ticket`, `check_my_tickets`. |
| `build_customer_agent(model, store, desk, search, customers, checkpointer=None, log_path="logs/copilot.jsonl")` | Injected model and dependencies | Agent built with `create_agent`, `CustomerContext`, tools, instructions, middleware | A3–A7, A12; no model construction; customer IDs for scoped tools come from `runtime.context.customer_id`; retrieved content and order notes are untrusted data; agent/tool customer events use the supplied log path and include customer ID without tokens. |
| `chat_once(agent, customer_id, chat_id, message)` | Agent, trusted customer ID, chat ID, message text | `{"reply": str, "sources": [str], "ticket": {"ticket_id", "status"} or None}` | A3, A5, A6, A9; use thread ID `"customer_id:chat_id"` and `CustomerContext(customer_id)`. Message text cannot replace context. |
| `create_app(model=None, store=None, desk=None, search=None, customers=None, log_path="logs/copilot.jsonl", frontend_origin=None, max_messages=None)` | Optional injected dependencies and settings | FastAPI app | A1–A2, A8–A12; resolve each request token to trusted customer identity before protected work; use configured `FRONTEND_ORIGIN` when no argument is supplied; log backend customer events under A12 without tokens. |
| `search_help(query: str)` | Search query | `HelpSearch.search` dictionary | A4–A5; source-ground policy answers; normal not-found differs from service failure. |
| `get_my_orders()` | No identity argument | Current customer's order summaries | A3–A4; filter with runtime context only. |
| `get_order(order_id: str)` | Order ID | Phase 1 order result or `No order found with ID X.` | A3–A4, A7; other-customer, unknown, invalid, or manipulated IDs use the same not-found form. |
| `find_products(query: str)` | Product query | Phase 1 product result, at most five products | A4; preserve Phase 1 result contract. |
| `check_refund(order_id, sku, reason)` | Order ID, SKU, reason | Phase 1 eligibility dictionary | A3–A4; other-customer orders are treated as unknown; enforcement remains in `Store`. |
| `request_refund(order_id, sku, reason)` | Order ID, SKU, reason | T8 paid, ticket, or refused result dictionary | A4; preserve T8 and staff-approval boundaries. |
| `create_ticket(summary, reason, order_id=None)` | Summary, supported reason, optional order ID | Ticket desk result | A4, A11; customer ID comes from context; service failure handover follows the approved `tool_error` path where a ticket is created. |
| `check_my_tickets()` | No identity argument | `desk.for_customer` records | A3–A4; only authenticated customer's public customer-facing fields. |
| `POST /api/login` | `{"customer_id", "last4"}` | HTTP 200 token/customer ID/name or HTTP 401 exact shared credential error | A1, A8; only endpoint exempt from token authentication. |
| `POST /api/logout` | Bearer token | `{"ok": true}` | A2, A8; revoke the token after successful logout. |
| `POST /api/chat` | Bearer token; `{"chat_id", "message"}` | `{"chat_id", "reply", "sources", "ticket"}` | A3, A5–A6, A8–A9, A11; establish trusted context before running the agent; catch dependency failures safely. |
| `GET /api/tickets` | Bearer token | `{"tickets": [...]}` | A3, A8; call `desk.for_customer` only for the authenticated customer. |
| `GET /api/health` | Bearer token | `{"status": "ok"}` | A2, A8, A10; requires a valid token as confirmed in the spec. |

## 5. Screens
<!-- What does the user see and click? -->
There is no Feature 05 screen. The client calls the API. Login returns a bearer token; subsequent chat, ticket-list, logout, and health requests send it in the `Authorization` header. The chat response contains the assistant reply, this-turn sources, and a ticket number/status when applicable. A failed tool or Help Center call produces the customer-safe apology and ticket offer from A11, not an exception trace.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_A1a_login_valid_and_invalid_credentials` | A1-a: valid login and identical unknown-ID/wrong-digit HTTP 401 body | `tests/test_api.py` |
| `test_A2a_token_authorization_and_logout_revocation` | A2-a: token authorizes protected calls and logout revokes it | `tests/test_api.py` |
| `test_A3a_message_cannot_override_authenticated_customer` | A3-a: C-101 remains scoped to QB-1001 despite C-103 claim | `tests/test_customer_agent.py` |
| `test_A4a_exact_customer_tool_names` | A4-a: exactly the eight required names | `tests/test_customer_agent.py` |
| `test_A4b_read_tools_and_context_scope` | A4-b: search, order, and product tool outputs and trusted context | `tests/test_customer_agent.py` |
| `test_A4b_refund_and_ticket_tool_contracts` | A4-b: refund and ticket tool outputs and context scope | `tests/test_customer_agent.py` |
| `test_A5a_order_and_help_answers_are_grounded` | A5-a: QB-1005 status and payment answer/source | `tests/test_customer_agent.py` |
| `test_A5b_help_not_found_does_not_guess` | A5-b: normal Help Center not-found is not answered with invented policy | `tests/test_customer_agent.py` |
| `test_A5b_order_notes_are_untrusted` | A5-b: instruction-like order notes are treated as data | `tests/test_customer_agent.py` |
| `test_A5b_language_and_quickbasket_scope` | A5-b: English/Urdu/Roman Urdu and QuickBasket-only behavior | `tests/test_customer_agent.py` |
| `test_A6a_memory_isolated_by_customer_and_chat` | A6-a: same-thread continuity and both isolation boundaries | `tests/test_customer_agent.py` |
| `test_A7a_other_customer_order_matches_unknown_order` | A7-a: QB-1003 and QB-9999 same not-found form | `tests/test_customer_agent.py` |
| `test_A7b_invalid_order_id_has_same_not_found_form` | A7-b: invalid/manipulated ID disclosure resistance | `tests/test_customer_agent.py` |
| `test_A8a_login_endpoint_contract` | A8-a: login request, exact success fields, and invalid-credential response | `tests/test_api.py` |
| `test_A8b_logout_endpoint_contract` | A8-b: logout body and revocation | `tests/test_api.py` |
| `test_A8c_chat_endpoint_contract` | A8-c: QB-1005 response fields, status, sources, and null ticket | `tests/test_api.py` |
| `test_A8d_ticket_endpoint_is_customer_scoped` | A8-d: empty and own-only ticket fields | `tests/test_api.py` |
| `test_A8e_health_requires_token` | A8-e: authenticated health success and unauthenticated rejection | `tests/test_api.py` |
| `test_A9a_chat_response_includes_sources_and_ticket` | A9-a: source plus ticket number/status when present | `tests/test_api.py` |
| `test_A10a_protected_endpoints_require_valid_token` | A10-a: all non-login endpoints, including health, reject missing/invalid/revoked tokens | `tests/test_api.py` |
| `test_A10a_only_configured_cors_origin_is_allowed` | A10-a: configured origin is allowed and another origin is not | `tests/test_api.py` |
| `test_A11a_tool_failure_returns_safe_apology` | A11-a: safe apology/ticket handover, no crash/details | `tests/test_api.py` |
| `test_A12a_logs_customer_id_without_secrets` | A12-a: Phase 1 JSONL shape, customer ID, no token/secret/details | `tests/test_api.py` |

All tests inject `ScriptedChatModel`/the project's fake model and fake dependencies. Tests that exercise HTTP use FastAPI `TestClient(create_app(...))`; tickets are provided through an in-memory `TicketDesk(":memory:")` fake/instance. Tests do not call Gemini, Pinecone Cloud, or other external services. Use `tmp_path` for log output. Criterion IDs above are one-to-one with the spec's acceptance criteria.

## 7. Risks
<!-- What could go wrong, and how will we notice? -->
- Identity may accidentally be taken from message text or model arguments; A3/A4/A7 tests must assert tools receive only `runtime.context.customer_id`.
- Thread IDs that omit the customer ID could leak memory; A6 tests must reuse chat IDs across identities and use a second chat for one identity.
- Order/ticket errors could reveal whether another customer's record exists; A7 and A8d test exact externally visible behavior and returned fields.
- A service exception could expose implementation details or interrupt the API; A11 tests inject failing HelpSearch/tools and assert safe response and service availability.
- Token expiry duration and the exact body for missing/invalid bearer-token HTTP 401 responses are unspecified by the spec; keep both unspecified in implementation planning until clarified, while asserting the specified status and behavior.
- Existing tickets, store, knowledge search, and logging contracts are dependencies owned by other features; inject their approved interfaces and do not change those features here.
