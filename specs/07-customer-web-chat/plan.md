# Plan: Customer Web Chat

- Spec: specs/07-customer-web-chat/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Serve a plain HTML/CSS/JavaScript application from the existing FastAPI app so the page and all API calls share one origin and no new endpoint or backend contract is introduced. Keep the Feature 05 session flow and Feature 06 ticket/handover behavior unchanged and consume only their documented responses. Build a small browser state machine with an in-memory bearer token, a generated current chat ID, request-generation guards for late replies, and DOM text rendering for every untrusted value. Add a responsive, single-column phone layout with wrapping and vertical conversation scrolling. Verify the frontend contract with the already written offline tests and verify the real browser workflow against the local backend using fake/offline model dependencies where practical.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/api.py` | Changed | Serves `web/index.html` at `/` and static frontend files under `/web/`; leaves all `/api/*` routes, authentication, CORS, rate limits, and response contracts unchanged. |
| `web/index.html` | New | Login view, authenticated chat view, My Tickets view, required labels, and phone viewport metadata. |
| `web/styles.css` | New | Same-origin responsive styling for a 360x640 viewport, wrapping long text, vertical conversation scrolling, visible controls, and hidden views. |
| `web/app.js` | New | In-memory login/logout/session handling, chat submission and typing state, source/ticket rendering, Talk to a Person, New Chat, My Tickets refresh, 401 handling, safe errors, and generation guards. |
| `tests/test_web_chat.py` | Existing | Offline acceptance tests for W1-a through W8-f, including the served-page and asset contract; no test weakening. |
| `specs/07-customer-web-chat/tasks.md` | Changed | Task checklist for implementation and final verification. |

## 3. Data
No new persisted data or backend fields are added. Browser state exists only in page memory while the page is open:

```text
sessionToken = "<bearer token from /api/login or null>"
customerIdentity = {"customer_id": "C-101", "name": "Ayesha Siddiqui"} or null
currentChatId = "<generated chat ID>"
pending = false
viewEpoch = 0
requestSeq = 0
tickets = []
```

The last four phone digits are read from the login input only for the login request and cleared after the attempt; they are never rendered or stored. The token is placed only in `Authorization: Bearer <token>` headers for protected requests and cleared from memory on logout or any protected `401`. A new chat receives a newly generated client-side `chat_id`. Ticket numbers, statuses, replies, sources, and identity values are always copied from backend responses.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `GET /` in `copilot/api.py` | Browser page request | `web/index.html` response | W8; public static content, no API contract change. |
| Static `/web` mount in `copilot/api.py` | Asset path | CSS/JS asset response | W8-e; same-origin assets only. |
| `showLogin()` / `showChat()` / `showTickets()` in `web/app.js` | View state | Visible view and controls | W1, W5, W7; one view visible at a time, protected views hidden on logout/401. |
| `login(event)` | Login form values | Authenticated chat or login error | W1; POST `/api/login` with `customer_id` and `last4`, display returned identity, clear `last4`, show exact shared 401 error or backend 429 message. |
| `logout()` | None | Login view | W7, W8-f; POST `/api/logout` with bearer token, clear token/identity/transcript/tickets, invalidate pending requests, return to login. |
| `handleUnauthorized()` | `401` response | Login view | W7-c; clear the session and protected data without retrying the rejected token. |
| `sendChat(message)` | Message text | Customer/assistant messages | W2, W3, W4, W6, W8; append customer message, disable sending controls, show `typing…`, send only `/api/chat` with bearer token and `chat_id`/`message`, discard late responses after view change/logout, restore controls on completion/error. |
| `appendAssistantAnswer(payload)` | Backend chat response | Answer bubble with optional sources and ticket | W3, W4, W8-c; render reply as text, render only that response's returned sources under the answer, show returned ticket number/status only when present. |
| `talkToPerson()` | None | Chat request and rendered result | W6; submit `I want to talk to a person` through `sendChat` using the current chat, with no new endpoint. |
| `newChat()` | None | Fresh empty conversation | W7; clear transcript/sources/ticket notices, keep login, generate a different `chat_id`, leave existing tickets in My Tickets. |
| `openTickets()` / `refreshTickets()` | None | Read-only ticket list or empty state | W5; GET `/api/tickets` with bearer only, render returned fields via text nodes, show empty state, never send customer ID or expose mutation controls. |
| `apiFetch(path, options)` | Existing API path and request options | Fetch response or safe error | W2, W7, W8; adds bearer header when a token exists, handles 401 centrally, never retries with a rejected token, never logs credentials. |
| `safeErrorMessage(response)` | Failed response | Safe display text | W1, W2; use known backend `detail` text for 401/429 or a generic service message, never exception text or stack traces. |

## 5. Screens
- **Login:** Customer ID field, last-four-digits field, Log In button, and an accessible error/status line. Successful login switches to the chat view and shows the returned name/customer ID. Failure stays on login with the backend-safe message.
- **Chat:** Header with returned identity, My Tickets and Log Out buttons; scrollable conversation; visible typing note while waiting; message textarea, Send button, Talk to a Person button, New Chat button, and safe error line. Each assistant answer contains its reply and, directly below, only its returned sources and returned ticket notice when present.
- **My Tickets:** Read-only list fetched/refreshed from the backend showing ticket number, status, summary, order ID when present, and staff reply when present, with an empty state and a Back to Chat control. No refund or status controls exist.
- At 360x640 the header wraps, the conversation scrolls vertically, long unbroken text wraps, and all primary controls stay visible and reachable without horizontal page scrolling.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_W1-a_login_opens_authenticated_chat` | W1-a | `tests/test_web_chat.py` |
| `test_W1-b_login_failure_matches_and_stays_on_login` | W1-b | `tests/test_web_chat.py` |
| `test_W1-c_locked_login_shows_backend_lockout_without_enumeration` | W1-c | `tests/test_web_chat.py` |
| `test_W2-a_send_shows_typing_and_prevents_duplicate_requests` | W2-a | `tests/test_web_chat.py` |
| `test_W2-b_failed_or_rate_limited_chat_restores_controls` | W2-b | `tests/test_web_chat.py` |
| `test_W3-a_answer_shows_backend_source_under_it` | W3-a | `tests/test_web_chat.py` |
| `test_W3-b_empty_sources_show_no_source_section` | W3-b | `tests/test_web_chat.py` |
| `test_W3-c_sources_do_not_carry_to_later_answers` | W3-c | `tests/test_web_chat.py` |
| `test_W4-a_chat_shows_returned_ticket_number_and_status` | W4-a | `tests/test_web_chat.py` |
| `test_W4-b_null_ticket_shows_no_ticket_notice` | W4-b | `tests/test_web_chat.py` |
| `test_W4-c_reused_ticket_status_is_not_replaced_with_open` | W4-c | `tests/test_web_chat.py` |
| `test_W5-a_staff_reply_through_cli_is_visible_in_ticket_api` | W5-a | `tests/test_web_chat.py` |
| `test_W5-b_my_tickets_shows_returned_ticket_fields_and_reply` | W5-b | `tests/test_web_chat.py` |
| `test_W5-c_empty_tickets_hides_other_customer_tickets` | W5-c | `tests/test_web_chat.py` |
| `test_W5-d_my_tickets_is_read_only_for_customers` | W5-d | `tests/test_web_chat.py` |
| `test_W6-a_talk_to_person_reuses_chat_handover` | W6-a | `tests/test_web_chat.py` |
| `test_W6-b_talk_to_person_without_ticket_does_not_fabricate_ticket` | W6-b | `tests/test_web_chat.py` |
| `test_W7-a_new_chat_clears_view_keeps_login_and_tickets` | W7-a | `tests/test_web_chat.py` |
| `test_W7-b_logout_revokes_token_and_clears_protected_ui` | W7-b | `tests/test_web_chat.py` |
| `test_W7-c_unauthorized_response_returns_to_login_without_retry` | W7-c | `tests/test_web_chat.py` |
| `test_W8-a_frontend_has_no_secrets_or_direct_service_calls` | W8-a | `tests/test_web_chat.py` |
| `test_W8-b_requests_use_bearer_and_documented_fields_only` | W8-b | `tests/test_web_chat.py` |
| `test_W8-c_untrusted_text_is_data_and_rendered_safely` | W8-c | `tests/test_web_chat.py` |
| `test_W8-d_phone_layout_contract_and_primary_controls` | W8-d | `tests/test_web_chat.py` |
| `test_W8-e_frontend_uses_only_same_origin_existing_api` | W8-e | `tests/test_web_chat.py` |
| `test_W8-f_no_pii_or_token_leak_in_urls_storage_or_logs` | W8-f | `tests/test_web_chat.py` |

Run focused `tests/test_web_chat.py` checks after each frontend task and the full `uv run pytest` suite after each task and at completion. Offline tests never use a real model or external service. Browser verification starts the local backend with offline injected dependencies when possible and checks login, chat, sources, ticket creation/handover, staff reply visibility, My Tickets, New Chat, Logout, phone layout, storage, and network/source inspection.

## 7. Risks
- The existing test helpers inspect raw frontend source, so comments, text, or CSS must not contain forbidden secret strings, hardcoded ticket/source samples, external URLs, or forbidden action words. Review the combined source before committing.
- A late chat response after New Chat or logout could leak into the wrong view. Generation counters and session checks must discard stale responses without leaving controls permanently disabled.
- Rendering dynamic values with HTML APIs could enable script injection. Use only DOM nodes and `textContent`; never inject markup.
- Protected request helpers could accidentally send a customer ID or leak the token into URLs, storage, markup, or console output. Keep customer ID only in the login body and token only in request headers.
- The browser layout must be checked at 360x640 in a real browser; CSS alone does not prove there is no overlap or horizontal scroll.
- Serving static files must not alter existing Feature 05/06 API behavior or authentication; only add public page/asset routes.
