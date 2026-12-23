# Plan: Feature 06 Tickets, Handover and Staff Desk

- Spec: specs/06-tickets-handover-staff-desk/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Implement the ticket desk and SQLite persistence first, using the configured `DB_PATH` and existing refund checks. Add the exact ticket status/reason contracts, then connect triage, handover and the `request_refund` outcomes to the desk. Finish with customer-safe ticket replies, privacy-safe event logging and the specified staff CLI commands; use the test suite's fake model and temporary SQLite files throughout.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/tickets.py` | New | Defines `REASONS`, `STATUSES`, `MOVES`, `detect_handover`, `TicketDesk`, `approve_refund_ticket`, and `reject_refund_ticket`. Owns ticket persistence, ticket retrieval, allowed status changes, replies, notes, duplicate reuse, and refund-ticket decisions. |
| `copilot/store.py` | Changed | Uses `Store(data_dir="data", today=None, db_path=None)` to persist refunds with SQLite when configured; retains `check_refund` and `issue_refund` as the authority for all R7–R13 checks, refund IDs, amounts and one-time item-line enforcement. |
| `copilot/triage.py` | Used/changed as required | Uses `TicketTriage`, `triage_message(text, model)`, and `apply_priority_rules(triage, text)` for R19–R23; ticket creation keeps the higher reason/triage priority and retains the documented reason default if triage fails. |
| `copilot/customer_agent.py` | Changed | Connects the existing `request_refund` and `create_ticket` tools to `Store` and `TicketDesk`; uses the authenticated customer context for ownership and customer ticket listing. |
| `copilot/api.py` | Changed | Uses `POST /api/chat` for handover and the T9 reply details, and `GET /api/tickets` for the customer-scoped ticket listing. No new endpoint is added for customer status changes or refund approval. |
| `copilot/logs.py` | Changed | Uses the existing `log_event(path, event, level="INFO", **fields)` contract for T12 events while retaining JSON Lines format and recursive PII masking. |
| `copilot/cli.py` | Changed | Adds only the approved staff commands for listing, opening, replying to, updating, approving and rejecting tickets. |
| `tests/test_tickets.py` | New | Holds one focused test per Feature 06 acceptance criterion; uses `TicketDesk(":memory:")`, temporary SQLite paths, existing fake model helpers, and FastAPI `TestClient` where the API boundary is under test. |

## 3. Data
Use the configured SQLite database path for the ticket desk and the store's persistent refunds. A ticket includes the T2 fields; refund tickets also include the approved refund details. Example (illustrative record shape using supplied data):

Example record: `ticket_id=T-0001`, `customer_id=C-103`, `order_id=QB-1003`, `category=refund`, `priority=high`, `status=open`, `reason=refund_review`, `summary="E-401 kettle is not working; refund review requested"`, `chat_summary="Customer reports a non-working kettle and requests a refund."`, a created time and updated time, `staff_reply=""`, `internal_note=""`, and refund details `{"sku":"E-401","amount":6500,"refund_reason":"not_working"}`. The example shows required record content; it does not prescribe timestamp column names or a new schema. C-103 owns QB-1003 and its E-401 electric kettle costs Rs 6,500. C-101's QB-1001 has two F-102 milk units at Rs 260 each, so the approved spoiled-item example is Rs 520 when every rule passes. Ticket summaries and staff replies follow the specified visibility rules; chat summaries are PII-masked and at most 500 characters.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `REASONS`, `STATUSES`, `MOVES` | Ticket reason/status values | Exact reason priorities and transition map | T3, T4 |
| `detect_handover(text)` | Customer message | `"safety"`, `"legal"`, `"asked_for_human"`, or `None`, in the specified precedence | T4, T5 |
| `TicketDesk(db_path=":memory:")` | SQLite path | Desk bound to its SQLite ticket records | T1, T2, X3 |
| `desk.create(customer_id, reason, summary, category="other", priority=None, order_id=None, chat_summary="", refund=None)` | Customer/reason/summary and optional category, priority, order, chat summary, refund details | `{"ok": True, "ticket_id", "status", "existing": bool}` or `{"ok": False, "error"}` | T2, T4, T6, T7, T8, X4 |
| `desk.get(ticket_id)` | Ticket number | Full T2 ticket dict or `None` | T2, T11 |
| `desk.for_customer(customer_id)` | Authenticated customer ID | Only `ticket_id`, `status`, `summary`, `order_id`, and `staff_reply` for that customer | T10, T13 |
| `desk.open_tickets()` | None | Tickets not resolved or closed, urgent first then oldest first | T11 |
| `desk.set_status(ticket_id, status)` | Ticket number and proposed status | `{"ok": True}` or `{"ok": False, "error"}` without an invalid state change | T3, T11, T13 |
| `desk.reply(ticket_id, text)` | Ticket number and staff reply | Saved staff reply; status becomes `waiting_on_customer` | T2, T11 |
| `desk.add_note(ticket_id, text)` | Ticket number and staff-only note | Note appended to existing ticket | T7, T10 |
| `triage_message(text, model)` / `apply_priority_rules(triage, text)` | Customer message and passed model / structured triage plus text | `TicketTriage` with the R19–R23 fields and priority rules applied | T6, X4 |
| `request_refund(order_id, sku, reason)` | Customer-owned order, SKU and refund reason | Paid result, refund-ticket result, or refusal as specified in Section 5 of the technical requirements | T8, X2, X3 |
| `approve_refund_ticket(desk, store, ticket_id)` | Desk, store and refund ticket ID | `{"ok": True, "refund_id", "amount"}` with resolved ticket, or `{"ok": False, "error"}` with no payment | T11, X2, X3 |
| `reject_refund_ticket(desk, ticket_id, reason)` | Desk, refund ticket ID and staff reason | Staff reply/reason saved and ticket resolved | T11 |
| `log_event(path, event, level="INFO", **fields)` | Existing log path, exact event name and event fields | One masked JSON Lines event | T12 |
| `POST /api/chat`, `GET /api/tickets` | Existing authenticated chat/list requests | T9 handover text and customer-scoped ticket response | T9, T10, T13 |
| Staff CLI commands | Exact invocations below | List/detail/reply/status/refund decision behavior | T3, T11, T13 |

Staff commands are `uv run python -m copilot.cli staff tickets`, `uv run python -m copilot.cli staff ticket T-0001`, `uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way"`, `uv run python -m copilot.cli staff status T-0001 resolved`, `uv run python -m copilot.cli staff approve T-0001`, and `uv run python -m copilot.cli staff reject T-0001 "reason"`.

Dependency order: the configured database and existing `Store.issue_refund` checks underpin `TicketDesk`; `desk.create` depends on the ticket reason/status defaults and triage output; `request_refund` uses the store checks and creates the desk refund ticket only for an eligible over-limit amount; staff approval calls `store.issue_refund` again; API handover/listing and staff CLI use the completed desk contracts; logging records their defined outcomes.

## 5. Screens
There is no new screen. The customer receives a chat reply with a reused or new ticket number, its status and the 24-hour reply statement, or sees the limited fields returned by `GET /api/tickets`. Staff use the terminal commands above; the list is urgent-first then oldest, ticket detail includes staff-only fields, and replies/status/refund decisions follow T3 and T11. No customer action can approve a refund or change status.

## 6. Test plan
Each row is one dedicated test for the matching acceptance criterion. Tests use `ScriptedChatModel` or existing fakes instead of live model/service calls; SQLite restart tests use a temporary `DB_PATH`. API-boundary checks use FastAPI `TestClient` with injected fakes.

| Test name | Checks criterion | Test file |
|---|---|---|
| `test_T1_a_ticket_and_refund_survive_database_reopen` | T1-a | `tests/test_tickets.py` |
| `test_T2_a_ticket_stores_required_fields_and_limits` | T2-a | `tests/test_tickets.py` |
| `test_T2_b_refund_ticket_stores_sku_and_amount` | T2-b | `tests/test_tickets.py` |
| `test_T3_a_allowed_status_transitions` | T3-a | `tests/test_tickets.py` |
| `test_T3_b_invalid_status_transition_keeps_status` | T3-b | `tests/test_tickets.py` |
| `test_T4_a_reason_sets_minimum_priority` | T4-a | `tests/test_tickets.py` |
| `test_T5_a_human_phrase_detects_handover` | T5-a | `tests/test_tickets.py` |
| `test_T6_a_triage_fields_and_safety_priority` | T6-a | `tests/test_tickets.py` |
| `test_T7_a_repeat_handover_reuses_ticket_and_adds_note` | T7-a | `tests/test_tickets.py` |
| `test_T7_b_different_issue_and_other_customer_do_not_reuse` | T7-b | `tests/test_tickets.py` |
| `test_T7_c_no_order_reuse_requires_customer_reason_and_same_issue` | T7-c | `tests/test_tickets.py` |
| `test_T8_a_spoiled_milk_is_paid_when_all_rules_pass` | T8-a | `tests/test_tickets.py` |
| `test_T8_b_ineligible_refund_creates_no_refund_or_ticket` | T8-b | `tests/test_tickets.py` |
| `test_T8_c_kettle_refund_waits_for_staff_approval` | T8-c | `tests/test_tickets.py` |
| `test_T9_a_handover_reply_has_ticket_status_and_reply_time` | T9-a | `tests/test_tickets.py` |
| `test_T10_a_customer_sees_only_own_allowed_ticket_fields` | T10-a | `tests/test_tickets.py` |
| `test_T11_a_staff_ticket_list_is_urgent_then_oldest` | T11-a | `tests/test_tickets.py` |
| `test_T11_b_staff_can_open_full_ticket_details` | T11-b | `tests/test_tickets.py` |
| `test_T11_c_staff_reply_moves_ticket_to_waiting` | T11-c | `tests/test_tickets.py` |
| `test_T11_d_staff_status_command_obeys_transition_map` | T11-d | `tests/test_tickets.py` |
| `test_T11_e_staff_approval_rechecks_and_pays_kettle_refund` | T11-e | `tests/test_tickets.py` |
| `test_T11_f_failed_staff_approval_pays_nothing` | T11-f | `tests/test_tickets.py` |
| `test_T11_g_staff_rejection_resolves_without_payment` | T11-g | `tests/test_tickets.py` |
| `test_T12_a_required_ticket_and_refund_events_are_logged` | T12-a | `tests/test_tickets.py` |
| `test_T12_b_ticket_events_mask_pii_and_exclude_credentials` | T12-b | `tests/test_tickets.py` |
| `test_T13_a_customer_cannot_decide_refunds_or_change_status` | T13-a | `tests/test_tickets.py` |
| `test_X2_a_customer_auto_and_staff_review_refund_threshold` | X2-a | `tests/test_tickets.py` |
| `test_X3_a_restart_preserves_refunds_and_prevents_second_issue` | X3-a | `tests/test_tickets.py` |
| `test_X4_a_all_customer_tickets_are_triaged_or_use_defaults` | X4-a | `tests/test_tickets.py` |

## 7. Risks
- T7 in the current Technical Requirements `desk.create` summary says to reuse by same customer and order (or customer and reason without an order) without the approved specification's same-issue qualifier. The approved spec requires separating a different issue for the same order. Planning and tests follow the approved spec; reconcile the technical contract before implementation rather than silently choosing the broader behavior.
- The approved spec does not define a precise comparison/normalization method for differently worded reports of the same issue. Use the available request and ticket details and do not add new fields or an elaborate matching algorithm; settle the exact paraphrase behavior before implementing beyond the explicit acceptance cases.
- SQLite can persist a ticket and refund inconsistently if a refund record and ticket update are not coordinated. Verify the refused/failed approval cases leave no payment and that retry/restart preserves the item-line once-only rule.
- Refund eligibility can change between request and staff approval. `approve_refund_ticket` must call `store.issue_refund` again and must not report success counts or payment when that call fails.
- Ticket summaries, chat summaries, replies and logs can expose PII or staff-only information. Validate masking, the `desk.for_customer` field allowlist and the defined log fields in focused tests.
