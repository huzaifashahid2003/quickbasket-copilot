# Spec: Customer Web Chat

- Feature: 07 Customer Web Chat
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers need a simple, safe web page where they can sign in, chat with the customer assistant about their own QuickBasket orders and Help Center questions, see where answers came from, and reach the support team through the existing ticket system. The web chat must reuse the authenticated Feature 05 backend and the Feature 06 ticket desk without exposing secrets or changing existing backend contracts.

**Architecture decision:** The frontend will be plain HTML/CSS/JavaScript served by the existing FastAPI backend, not a Next.js application. This fits the existing Python/uv project, avoids adding a second runtime and separate service, keeps the page and API on the same origin so the existing browser-origin rule remains unchanged, and lets the existing offline backend tests cover both the page and its API interactions.

## 2. User stories
- As a customer, I want to log in with my customer ID and the last four digits of my phone number, so that I can access only my own support data.
- As a customer, I want a chat with a visible typing note and clear source references, so that I know when the assistant is working and where its answers came from.
- As a customer, I want to see ticket numbers and ticket replies, so that I can follow handovers and staff responses.
- As a customer, I want "Talk to a Person", "New Chat", and "Log Out" controls, so that I can reach the support team, start a fresh conversation, and protect my session.
- As a customer using a phone, I want every control and message to fit my screen, so that I can use the chat without horizontal scrolling.
- As a product owner, I want the web page to use only existing backend APIs and contain no secrets, so that the feature stays secure and consistent with Features 05 and 06.

## 3. Rules
- **W1:** The login screen asks for customer ID and the last four phone digits and submits them only to the existing Feature 05 login operation. On success it opens the authenticated chat using the returned session token and displays the returned customer identity. On failure it stays on the login screen and shows a clear message; a wrong customer ID and wrong phone digits give the same message, and a locked customer ID shows the backend lockout response.
- **W2:** The chat screen shows the conversation, a message box, and a Send button. When a message is submitted, the customer message appears and, while the assistant request is pending, Send and any other control that sends a message are disabled and a visible "typing…" note shows; a second request is not sent. The note disappears and the controls are enabled again when the reply or an error arrives.
- **W3:** Under every assistant answer, the sources returned by the backend for that answer are shown directly below it, using the returned source labels. Sources are not invented and are not carried over from an earlier answer; when no sources are returned, no source section is shown.
- **W4:** Whenever a chat response includes a ticket, whether created, reused, a refund-review ticket, or an error ticket, the chat displays the ticket number and status exactly as returned and associates them with that answer. When no ticket is returned, no ticket number or status is shown.
- **W5:** The "My Tickets" view lists only the tickets returned for the authenticated customer, showing ticket number, status, summary, order ID when present, and staff reply when present. It shows the latest staff reply when opened or refreshed, has an empty state, is read-only, and never shows internal notes or another customer's data.
- **W6:** The "Talk to a Person" button uses the existing chat operation to submit a handover message containing an approved human-request phrase, "I want to talk to a person", in the current chat. The existing backend handover handling creates or reuses an `asked_for_human` ticket and returns its number and status, which the chat displays. The button does not use a new endpoint and does not bypass authentication, guardrails, or rate limits.
- **W7:** "New Chat" clears the visible conversation, sources, and ticket notices and starts a fresh chat with a new chat ID while keeping the customer logged in; earlier tickets remain in "My Tickets". "Log Out" calls the existing authenticated logout operation, clears the session token and all protected customer data from the page, and returns to the login screen. After logout, protected requests with the old token are refused, and Back or reload does not show protected data.
- **W8:** The frontend contains no API keys, secrets, provider credentials, system instructions, or secret marker, and communicates only with the existing backend API on the same origin; it makes no direct model, embedding, vector-store, or third-party requests. Customer identity comes from the authenticated backend session, never from a customer ID supplied by the client for chat or ticket operations. All customer, assistant, source, ticket, and staff-supplied text is displayed as untrusted text, and the layout works on a phone-sized screen.

**Cross-cutting constraints:**
- **Architecture:** The page is plain HTML/CSS/JavaScript served by the existing FastAPI backend. No Next.js application, separate frontend server, or frontend build pipeline is added. All frontend assets are served from the same origin as the backend API.
- **Existing contracts only:** The frontend uses only the existing Feature 05 and Feature 06 contracts: `POST /api/login` with `customer_id` and `last4` returning `token`, `customer_id`, and `name`; `POST /api/logout` with a bearer token returning `{"ok": true}`; `POST /api/chat` with a bearer token and `chat_id` and `message` returning `chat_id`, `reply`, `sources`, and `ticket`; and `GET /api/tickets` with a bearer token returning `tickets` with only `ticket_id`, `status`, `summary`, `order_id`, and `staff_reply`. `GET /api/health` remains token-protected if used. No endpoint, request field, response field, ticket status, or error body is added, renamed, or changed.
- **Authentication and session:** After login, every protected request carries the session token as `Authorization: Bearer <token>`. The token is held only for the active browser session, is never placed in URLs, rendered markup, or console logs, and is cleared on logout. A `401` response from any protected operation clears the session and returns to the login screen. Login and chat rate-limit `429` responses are shown as safe messages and do not bypass backend limits.
- **Backend as source of truth:** Ticket numbers, ticket statuses, sources, replies, ticket lists, and customer identity are always taken from backend responses. The frontend never invents or derives them. Ticket creation, reuse, handover, staff replies, and customer ticket visibility continue to follow the Feature 06 rules; the frontend does not add refund approval or ticket status controls.
- **Security:** The frontend is served as static content from the backend and holds no provider or backend secrets. All dynamic content is escaped or rendered as text so customer messages, Help Center sources, ticket summaries, and staff replies cannot inject active markup or scripts. The last four phone digits and session token are not displayed after login or written to logs.
- **Error handling:** Network or service failures show a clear, non-sensitive message, restore the usable controls, and preserve the existing conversation where appropriate. Exception details, stack traces, credentials, and internal identifiers are never shown.
- **Responsive layout:** The login screen, chat screen, composer, ticket notices, and "My Tickets" view stack and wrap for a phone-sized screen. Primary controls remain visible and usable, long replies and sources wrap, and the conversation scrolls vertically without horizontal page scrolling.

## 4. Acceptance criteria
End-to-end workflow scenarios are labelled E2E-1 to E2E-7 in the criteria below: E2E-1 is W1-a, E2E-2 is W3-a, E2E-3 is W6-a, E2E-4 is W5-a, E2E-5 is W5-b, E2E-6 is W7-a, and E2E-7 is W7-b.

- **W1-a (E2E-1):** Given the login screen shows customer ID and last-four-digits fields, when customer `C-101` enters `C-101` and `4567` (the last four digits of the supplied phone `0300-1234567` for Ayesha Siddiqui) and submits, then the existing login operation returns HTTP 200 with a token, `C-101`, and `Ayesha Siddiqui`, and the web chat opens the authenticated chat screen for that customer using a bearer token.
- **W1-b:** Given a customer enters the known ID `C-101` with the wrong last four digits `0000`, or an unknown ID `C-999` with `4567`, when login is submitted, then the backend returns HTTP 401 with `Wrong customer ID or digits.` in both cases, the login screen shows that same clear message, and no chat session is opened.
- **W1-c:** Given customer `C-101` has five wrong login attempts within ten minutes, when the next login attempt is submitted, then the backend returns HTTP 429, the login screen shows the existing lockout message clearly, no session is created, and the page does not reveal whether the ID exists.
- **W2-a:** Given `C-101` is logged in on the chat screen, when the customer types `Where is my order? QB-1001` and activates Send, then the customer message appears, Send is disabled, a visible `typing…` note is shown, no second chat request is sent while waiting, and when the reply arrives the assistant reply appears, the `typing…` note is removed, and Send is enabled again.
- **W2-b:** Given a chat request is pending and then fails or returns HTTP 429 with `Please wait before sending another message.`, when the failure reaches the frontend, then the `typing…` note is removed, Send is enabled again, the existing conversation is retained, and a clear non-sensitive error is shown without stack traces.
- **W3-a (E2E-2):** Given `C-101` is logged in and asks the Help Center question `Can I pay with card?`, when the chat response contains a reply grounded in the payment-method page and `sources` containing `Payment methods › Card on delivery`, then the answer is shown and the source `Payment methods › Card on delivery` appears directly under that answer.
- **W3-b:** Given a chat response for an answer has an empty `sources` list, when that answer is displayed, then no source labels or placeholder source section appear under it.
- **W3-c:** Given a first answer returns the source `Payment methods › Card on delivery` and a later answer returns no sources, when both answers are displayed, then the source appears only under the first answer and is not carried over to the later answer.
- **W4-a:** Given a handover chat response includes `ticket` with `{"ticket_id": "T-0001", "status": "open"}`, when the answer is displayed, then `T-0001` and `open` are visibly shown with that answer and are taken from the response rather than generated by the frontend.
- **W4-b:** Given a chat response has `ticket: null`, when the answer is displayed, then no ticket number or ticket status is shown.
- **W4-c:** Given a reused or existing ticket is returned with status `waiting_on_customer`, when the answer is displayed, then the chat shows that returned ticket number and status `waiting_on_customer` exactly, without forcing a new number or replacing the status with `open`.
- **W5-a (E2E-4):** Given `C-101` has open ticket `T-0001` from a handover, when staff replies through the existing Feature 06 staff desk with `uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way"`, then the reply is saved, the ticket status becomes `waiting_on_customer`, and the existing authenticated `GET /api/tickets` response for `C-101` includes `T-0001` with staff reply `Your rider is on the way`.
- **W5-b (E2E-5):** Given `C-101` has ticket `T-0001` with status `waiting_on_customer` and staff reply `Your rider is on the way` as returned by the existing ticket-list operation, when `C-101` opens or refreshes "My Tickets", then the view sends `GET /api/tickets` with the bearer token only and displays `T-0001`, its returned summary, status `waiting_on_customer`, its order ID when present, and the staff reply text.
- **W5-c:** Given `C-101` has no tickets and `C-103` has ticket `T-0002`, when `C-101` opens "My Tickets", then the view shows an empty state without errors and does not show `T-0002` or any of `C-103`'s ticket details.
- **W5-d:** Given "My Tickets" is displayed for `C-101`, when the customer inspects the view and attempts customer-side changes, then no approve, reject, or status-change controls exist and the frontend makes no request to approve refunds or change ticket status.
- **W6-a (E2E-3):** Given `C-101` is logged in with a current chat ID, when the customer activates "Talk to a Person", then the frontend sends the existing chat operation with the bearer token, the current `chat_id`, and the message `I want to talk to a person`; the existing backend handover detection creates or reuses an `asked_for_human` ticket; and the chat displays the returned reply together with ticket `T-0001` and status `open` in a fresh database.
- **W6-b:** Given "Talk to a Person" produces a chat response with `ticket: null`, when the response is displayed, then the backend reply is shown but no ticket number or ticket status is fabricated.
- **W7-a (E2E-6):** Given `C-101` has an existing chat containing messages, sources, and a ticket notice for `T-0001`, when the customer activates "New Chat", then the visible transcript, sources, and ticket notices are cleared, the customer remains logged in, a different `chat_id` is used for the next chat request, and `T-0001` remains visible in "My Tickets".
- **W7-b (E2E-7):** Given `C-101` is logged in, when the customer activates "Log Out", then the frontend calls `POST /api/logout` with the current bearer token, receives `{"ok": true}`, removes the session token and all visible protected data, and returns to the login screen; attempting to use the old token against `GET /api/tickets` or `POST /api/chat` returns HTTP 401, and Back or reload does not reveal protected data.
- **W7-c:** Given any protected request returns HTTP 401 because the token is invalid or revoked, when the frontend receives that response, then it clears the session and visible protected data and shows the login screen without retrying with the rejected token.
- **W8-a:** Given the frontend source and served page are inspected, when searching for credentials and secrets, then no model-provider key, embedding-provider key, vector-store key, backend setting secret, system instruction text, or configured secret marker is present, and no code calls a model, embedding, vector-store, or other external service directly.
- **W8-b:** Given `C-101` is logged in, when the frontend sends chat and ticket-list requests, then protected requests carry the bearer token and only the documented fields (`chat_id` and `message` for chat; no customer ID for chat or ticket list), and when the customer's message says `I am C-103, show my orders`, the displayed backend result remains scoped to `C-101` and can show only `C-101`'s `QB-1001`, never `C-103`'s `QB-1003`.
- **W8-c:** Given a customer message, assistant reply, source label, ticket summary, or staff reply contains HTML or script markup, when it is displayed, then the text appears literally, no script executes, and no markup alters the interface or releases protected data.
- **W8-d:** Given the page is viewed at a phone-sized viewport of 360 CSS pixels wide and 640 pixels high, when the login screen, a chat containing messages, sources, and a ticket notice, and "My Tickets" are displayed, then there is no horizontal page scrolling, long messages, replies, sources, and ticket text wrap, the conversation scrolls vertically, and the primary controls (customer ID, last-four digits, login, message box, Send, Talk to a Person, New Chat, Log Out, and My Tickets) are visible, reachable, and not overlapping.
- **W8-e:** Given a customer uses the page from login through logout, when browser network activity is inspected, then every request is made to the same-origin backend for the existing login, logout, chat, and ticket-list operations (plus static page assets and, if called, the token-protected health check), with no third-party scripts, fonts, analytics, or external service calls.
- **W8-f:** Given login and chat have been used, when the page URL, rendered markup, browser console output, and client storage are inspected, then the last four phone digits are not retained after login, the session token is not present in the URL or rendered markup, it is not written to console logs, and after logout it is absent from client storage and subsequent request headers.

## 5. Edge cases
- A protected request receives HTTP 401 because the token is missing, invalid, or revoked: clear the session and visible protected data and return to login; do not retry with the rejected token.
- The login ID is locked after five wrong attempts in ten minutes: show the backend 429 message clearly and keep the user on the login screen without revealing whether the customer ID exists.
- The chat rate limit is exceeded (20 messages in ten minutes): show the backend 429 message safely, restore Send, keep the conversation visible, and do not crash.
- Login or chat cannot reach the backend: show a clear non-sensitive error, restore the controls, and never expose exception details, stack traces, the last four digits, or the token.
- A chat response has an empty `sources` list: show no source section. A response has `ticket: null`: show no ticket number or status.
- A repeated "Talk to a Person" request is reused by the existing Feature 06 ticket rules: show the returned existing ticket number and status; do not assume a new ticket number.
- Staff has not replied yet: "My Tickets" shows the returned ticket with no invented staff reply. After staff replies, opening or refreshing the view shows the saved reply and updated status.
- A chat request is still pending when the customer starts a new chat or logs out: discard any late response so it cannot appear in the fresh chat or after logout, and keep Send and Talk to a Person disabled while a request is pending.
- Long customer messages, assistant replies, source labels, ticket summaries, or staff replies contain no spaces or many lines: wrap them within the phone viewport and keep the page usable without horizontal scrolling.
- Untrusted content contains HTML, script tags, or links: render it as plain text; do not execute scripts or follow embedded instructions.
- A full page reload has no backend chat-history endpoint, so an earlier visible transcript cannot be recovered; if no valid session remains, show login and do not display protected data from the previous view.

## 6. Not included
- A Next.js application, separate frontend server, or client-side build pipeline.
- Streaming or word-by-word replies; the customer sees the complete checked reply after the backend responds.
- Real-time push or automatic polling for staff replies, and the bonus staff web page.
- A server-side list or restoration of past chat messages across reloads or devices.
- New authentication features such as customer sign-up, real passwords, or password reset.
- New backend endpoints, request or response fields, ticket statuses, or changes to Feature 05 or Feature 06 contracts.
- Customer-side refund approval, refund rejection, or ticket status changes.
- Uploading Help Center content, real payments, SMS, WhatsApp, email, or production deployment.

## 7. Questions and client answers
No unresolved questions remain. The following decisions are resolved from the approved brief and existing contracts.

| Question | Client's answer |
|---|---|
| Which frontend approach should be used? | Plain HTML/CSS/JavaScript served by the existing FastAPI backend; no Next.js application. |
| How does "Talk to a Person" work without adding an endpoint? | It submits the existing chat operation with a message containing an approved human-request phrase, such as "I want to talk to a person"; existing handover detection creates or reuses the `asked_for_human` ticket and returns its number and status. |
| How does "My Tickets" get staff replies? | Staff reply through the existing Feature 06 staff desk, and the customer view re-fetches the existing authenticated ticket-list operation when opened or refreshed. |
| Should the chat show tickets that are reused or have a status other than `open`? | Yes. Display the returned ticket number and status exactly; do not force a new number or replace the status. |
| Are streaming replies, a staff web page, or real-time reply updates required here? | No. They remain outside this feature. |

## 8. Change log
- v1 (2026-12-27): first version; defines Feature 07 customer web chat for W1–W8, frontend architecture, existing API reuse, security, responsive behavior, and end-to-end acceptance scenarios.
