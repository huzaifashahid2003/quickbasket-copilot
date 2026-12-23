# Spec: Tickets, Handover and Staff Desk

- Feature: 06 Tickets, Handover and Staff Desk
- Status: Draft
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers need safe, consistent handover when the assistant cannot resolve an issue, and staff need a reliable desk for working those tickets. Ticket and refund records must persist, preserve customer privacy, and follow the existing refund and triage rules.

## 2. User stories
- As a customer, I want unresolved issues handed to the support team, so that I can receive help without repeating my issue.
- As a customer, I want eligible small refunds handled promptly and larger refunds reviewed by staff, so that refunds follow the store's rules.
- As a staff member, I want to find, reply to, update, and decide refund tickets, so that customer issues can be resolved consistently.
- As a staff member, I want tickets and refunds to survive a restart, so that records and refund eligibility remain reliable.

## 3. Rules
- T1: Save tickets and refunds in the SQLite database file selected by `DB_PATH`; reopening the application with that same file must load the saved records.
- T2: Store each ticket's number, customer ID, optional order ID, R16 category and priority, status, reason, 1–200 character summary, PII-hidden chat summary of at most 500 characters, created and updated times, staff reply, and internal note. Refund tickets also store the SKU and amount.
- T3: Allow only these status transitions: `open` to `in_progress`, `waiting_on_customer`, or `resolved`; `in_progress` to `waiting_on_customer` or `resolved`; `waiting_on_customer` to `in_progress` or `resolved`; `resolved` to `closed` or `in_progress`; `closed` to no status.
- T4: Use only the defined ticket reasons and default priorities: `not_found` normal; `asked_for_human` normal; `refund_review` high; `safety` urgent; `legal` high; `chat_flagged` high; `tool_error` normal.
- T5: Recognize a human request when the message contains `human`, `real person`, `talk to someone`, `talk to a person`, `customer care`, `manager`, `agent se baat`, `insaan se baat`, `kisi se baat`, or `banday se baat`, ignoring case and extra spaces.
- T6: Triage each new ticket for category, priority, language, order ID, one-line summary, and whether a human is needed. Keep the higher priority from the ticket reason and triage.
- T7: For a customer and order, consider an existing open ticket for reuse only when the new request is the same issue. Without an order, consider an existing open ticket only when customer and reason match and it is the same issue. A different issue gets a separate ticket even when the customer and order match. Reuse adds a note and returns the existing ticket number. Never reuse another customer's ticket.
- T8: `request_refund` checks all refund rules R7–R13 on the authenticated customer's own order. A failed check is refused without creating a refund or ticket. An eligible refund of Rs 1,000 or less is paid automatically and recorded with an R14 refund number. An eligible refund over Rs 1,000 is not paid yet and creates a `refund_review` ticket for staff approval.
- T9: When a ticket is created or reused for a handover, tell the customer the ticket number and status and that the team replies within 24 hours.
- T10: Customers can see only their own ticket number, status, summary, and staff reply. Internal notes and other customers' tickets or details are staff-only.
- T11: Staff can use `uv run python -m copilot.cli staff tickets`, `uv run python -m copilot.cli staff ticket T-0001`, `uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way"`, `uv run python -m copilot.cli staff status T-0001 resolved`, `uv run python -m copilot.cli staff approve T-0001`, and `uv run python -m copilot.cli staff reject T-0001 "reason"` to list open tickets (urgent first, then oldest), open a ticket's full details, reply, change status under T3, and approve or reject refund tickets with a reason. Approval rechecks all refund rules before payment; if eligibility has expired or otherwise fails, do not pay and show the reason. A successful approval pays and resolves the ticket; rejection records the staff reply/reason and resolves it.
- T12: Log `ticket_created` with `ticket_id`, `reason`, and `priority`; `ticket_updated` with `ticket_id` and `status`; `escalated` with `reason` and `ticket_id`; `refund_paid` with `refund_id` and `amount`; and `refund_ticket` with `ticket_id` and `amount`.
- T13: Customers cannot approve or reject refunds and cannot change ticket status.
- X2: In the customer assistant, automatically pay an eligible refund only when its amount is Rs 1,000 or less. A larger eligible refund waits in a ticket for staff approval. The staff copilot still requires staff approval for every refund.
- X3: Ticket and refund records persist after the backend stops and restarts using the same database file. The same item line cannot be refunded again after restart.
- X4: Every new customer ticket is triaged under R19–R23. If triage fails, keep the ticket using the reason's default priority rather than losing the ticket.

## 4. Acceptance criteria
- T1-a: Given a ticket and refund are saved with the configured `DB_PATH`, when the backend is stopped and started again with that same database file, then both records can still be retrieved with their saved IDs and details.
- T2-a: Given a new ticket for C-101 and QB-1001, when it is created with category `refund`, priority `normal`, reason `not_found`, a 1–200 character summary, and a PII-hidden chat summary no longer than 500 characters, then the ticket contains the required customer/order/category/priority/status/reason/summary/chat-summary/timestamp/reply/note fields and a ticket number in the `T-0001` sequence format.
- T2-b: Given C-103's refund ticket for item E-401 in QB-1003, when the ticket is opened by staff, then its refund details include SKU `E-401` and amount Rs 6,500.
- T3-a: Given a ticket in each status, when staff requests a transition listed in T3, then every listed transition succeeds, including `resolved` to `in_progress` and `closed` having no outgoing transition.
- T3-b: Given a ticket is `closed`, when staff requests `in_progress`, then the transition is rejected with the documented error result and the ticket remains `closed`; the same rejection and unchanged status apply to any transition not listed in T3.
- T4-a: Given a handover reason is `safety`, `legal`, `refund_review`, `asked_for_human`, `not_found`, `chat_flagged`, or `tool_error`, when a ticket is created, then its reason is preserved and its minimum priority is respectively urgent, high, high, normal, normal, high, or normal.
- T5-a: Given C-103 says `I want to talk to a real person`, when the message is checked for handover, then it matches `asked_for_human` despite case or extra spaces in the supported phrase and leads to a normal-priority handover ticket.
- T6-a: Given a new customer message contains order `QB-1003` and the kettle safety complaint `The kettle gave a shock and smoke came out`, when the ticket is triaged, then the triage result includes an R16 category, valid priority, supported language, normalized order ID `QB-1003`, one-line summary, and human-needed decision; its final priority is urgent because the higher of safety and triage priority is kept.
- T7-a: Given C-103 has an unresolved `asked_for_human` ticket for the same issue, when C-103 repeats `I want to talk to a real person`, then the same ticket number and status are returned and a note is added to that ticket.
- T7-b: Given C-103 has an open ticket about E-401 not working on QB-1003, when C-103 reports a clearly different complaint about QB-1003, then a separate ticket is created; when another customer has an open ticket for QB-1003, then C-103's request never reuses that other customer's ticket.
- T7-c: Given C-103 has an open ticket without an order, when C-103 submits a same-issue request with the same reason, then the ticket is reused and noted; when the reason differs or the complaint is clearly a different issue, then a separate ticket is created.
- T8-a: Given C-101's QB-1001 is delivered and contains two F-102 fresh-milk units at Rs 260 each, and the line has not already been refunded, when C-101 says `The milk was spoiled, refund please` on 2026-12-21, then `spoiled` is treated as its own allowed fresh-product reason, all other R7–R13 checks pass, and Rs 520 is automatically recorded as paid with an R14 refund number; no delivery fee is included.
- T8-b: Given a refund request fails any applicable R7–R13 check, when `request_refund` handles it, then it returns a refusal with the reason and creates neither a paid refund nor a refund ticket.
- T8-c: Given C-103's delivered QB-1003 contains one E-401 electric kettle at Rs 6,500, delivered 2026-12-14, and the item has not already been refunded, when C-103 says `My kettle is not working` on 2026-12-21, then the electronics `not_working` request passes the seven-day limit on day 7, no refund is paid, and a high-priority `refund_review` ticket is created with SKU E-401 and amount Rs 6,500.
- T9-a: Given C-103's handover ticket is T-0001 with status `open`, when the assistant reports the handover, then the reply contains `T-0001`, `open`, and `Our team replies within 24 hours.`
- T10-a: Given C-101 has a ticket with an internal note and C-103 has a different ticket, when C-101 lists tickets, then C-101 sees only their own ticket number, status, summary, order ID, and staff reply; category, priority, reason, chat summary, timestamps, internal notes, refund details, and C-103's ticket or details remain unavailable to the customer.
- T11-a: Given T-0001 and urgent T-0002 are both open, with T-0001 older, when staff runs `uv run python -m copilot.cli staff tickets`, then T-0002 is listed before T-0001.
- T11-b: Given T-0001 is open, when staff runs `uv run python -m copilot.cli staff ticket T-0001`, then all ticket details in T2, including staff-only notes and refund details when present, are displayed.
- T11-c: Given T-0001 is open, when staff runs `uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way"`, then the reply is saved and status changes to `waiting_on_customer`.
- T11-d: Given T-0001 is in a status where T3 permits `resolved`, when staff runs `uv run python -m copilot.cli staff status T-0001 resolved`, then the status changes to `resolved`; if T3 does not permit the requested change, the command returns an error and the saved status is unchanged.
- T11-e: Given C-103's E-401 refund ticket remains eligible, when staff runs `uv run python -m copilot.cli staff approve T-0001`, then eligibility is checked again, the refund is recorded paid for Rs 6,500, and the ticket becomes `resolved`.
- T11-f: Given any R7–R13 rule fails at approval time, when staff runs `uv run python -m copilot.cli staff approve T-0001`, then the command reports the eligibility reason, pays nothing, and does not report approval success.
- T11-g: Given a refund ticket T-0001 is not approved, when staff runs `uv run python -m copilot.cli staff reject T-0001 "item is no longer eligible"`, then the reason is saved as a staff reply and the ticket becomes `resolved` without a payment.
- T12-a: Given a ticket is created, updated, escalated, paid by refund approval, or created for refund review, when the corresponding event occurs, then JSON Lines logs contain `ticket_created` (`ticket_id`, `reason`, `priority`), `ticket_updated` (`ticket_id`, `status`), `escalated` (`reason`, `ticket_id`), `refund_paid` (`refund_id`, `amount`), or `refund_ticket` (`ticket_id`, `amount`) respectively, plus the required time, level, event, and chat/thread fields where applicable and `customer_id` on customer lines.
- T12-b: Given a customer message or staff decision contains personal data, when any ticket/refund event is logged, then personal data in any logged text or nested field is masked using R5 labels, message text is limited to 500 characters, internal note text is not included in the required event fields, and no authentication token, API key, or credential is logged.
- T13-a: Given a customer is authenticated and has an open ticket, when the customer attempts to approve/reject its refund or change its status, then no refund decision or status change is performed; only staff desk actions can make those changes.
- X2-a: Given C-101's eligible F-102 refund is Rs 520 and C-103's eligible E-401 refund is Rs 6,500, when the customer assistant processes them, then the Rs 520 request is paid automatically and the Rs 6,500 request becomes an unpaid staff-review ticket; the staff copilot continues to require staff approval for every refund.
- X3-a: Given an item line has a paid refund and its ticket/refund records are stored, when a new backend process opens the same database file after restart and the same item is requested again, then the saved ticket/refund remain available and R13 rejects a second refund for that item line without issuing another refund number.
- X4-a: Given any new customer ticket is created from a handover, refund review, or other supported reason, when ticket creation completes, then triage supplies category, priority, language, order ID, summary, and needs-human decision and the higher of triage/reason priorities is used; if triage fails, the ticket still exists with the reason's default priority.

## 5. Edge cases
- A status transition not allowed by T3 is refused, returns an error, and leaves the saved status unchanged.
- Repeating a refund request for an item line refunded before a restart is refused under R13; a refused attempt does not consume an R14 refund number.
- A valid refund request for a fresh F-102 line must use the separately allowed `spoiled` reason; `spoiled` is not treated as `expired` and is refused for grocery, household, and electronics.
- A safety term such as `shock` or `smoke` makes the ticket urgent even if the triage model proposes a lower priority.
- Same customer/order alone is insufficient to merge clearly different complaints; same customer/reason without an order is also insufficient when the issue is clearly different. Tickets belonging to another customer are never candidates for reuse.
- A triage failure must not drop a ticket; use the ticket reason's default priority.
- A staff approval after a refund eligibility window has expired must fail without payment, retain the ticket for staff visibility, and show the eligibility reason.

## 6. Not included
- Real payment processing; refund records represent the project's simulated refund outcome only.
- SMS, WhatsApp, email, or customer-facing staff web desk.
- New customer sign-up, password reset, or other authentication changes.
- Priority-based reply-time targets beyond the T9 statement that the team replies within 24 hours.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| How does T7 decide whether two differently worded requests concern the same issue? | Use the available issue information, including the customer request and the ticket's reason, summary, category, and order context. Do not add an elaborate matching algorithm or new database fields. The exact comparison/normalization behavior for paraphrases remains an implementation detail to resolve without changing the approved matching outcomes. |

## 8. Change log
- v1 (2026-12-23): Feature 06 specification drafted against the approved Phase 2 rules and T7 clarification.
