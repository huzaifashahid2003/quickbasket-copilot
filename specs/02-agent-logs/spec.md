# Spec: Support chat agent and logs

- Feature: 02 Support chat agent and logs
- Status: Draft
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
QuickBasket support staff need a terminal chat copilot that uses the approved Store tools to answer order, product, refund, and ticket questions.
Every chat must keep its own conversation context and produce privacy-safe, structured JSON Lines logs that let staff review activity and counts.

## 2. User stories
- As a support staff member, I want the copilot to use QuickBasket tools rather than guess, so that answers are based on real store data.
- As a support staff member, I want one chat to remember earlier messages, so that I can ask follow-up questions without repeating order or product details.
- As a support staff member, I want separate chats to have independent memory and state, so that customer context is never carried into another conversation.
- As an operations reviewer, I want a complete masked log of messages, tools, approvals, and errors, so that I can audit and summarize chat activity.

## 3. Rules
- R24: The copilot exposes exactly five tools: `get_order`, `find_products`, `check_refund`, `issue_refund`, and `create_ticket`. Tool inputs and outputs follow their contracts in `TECH-REQUIREMENTS.md`. `issue_refund` requires staff approval; the other four tools do not.
- R25: The copilot system instructions include the policies in `data/policies.md` and require it to use tools for order facts, never invent order facts, check refund eligibility before promising a refund, reply in English, Urdu, or Roman Urdu, discuss only QuickBasket, and create a ticket when it cannot solve a problem.
- R26: Conversation memory belongs to one chat/thread. A follow-up message can use earlier messages from the same thread, but a new thread starts with no earlier conversation or Store chat memory.
- R27: Staff use the terminal chat command. While work is in progress, the terminal shows tool execution steps; the final reply is shown only after the agent run and currently applicable safety checks have completed. Feature 3 defines the complete G1–G10 safety-check set, while Feature 2 integrates the required checks without implementing the complete Feature 3 scope. The `new` command starts a fresh chat and `exit` ends the chat.
- R28: If a tool raises an error, the copilot apologizes, offers or creates a support ticket according to the failure context, and keeps the chat running. The tool failure must not crash the terminal chat or create a successful refund, ticket, or other mutation unless a tool call actually succeeds.
- R29: The model name comes only from settings and the API key is never present in source code or logs. Automated tests use fake models and never make a real AI-model call.
- L1: Runtime events are written to `logs/copilot.jsonl`, one JSON object per line, in JSON Lines format.
- L2: Every log line includes an ISO `time`, a `level` of `INFO`, `WARNING`, or `ERROR`, an `event` name, and the associated chat `thread_id`.
- L3: The supported events are `message_in`, `message_out`, `tool_call`, `approval`, `guardrail_blocked`, `prompt_leak_blocked`, `chat_flagged`, and `error`, with the levels and extra fields defined in `TECH-REQUIREMENTS.md`.
- L4: Personal data in every log line is masked recursively according to R5, including strings inside nested dictionaries and lists. API keys and secrets are never logged. PII masking is applied before message text is limited to 500 characters and before `guardrail_blocked.text` is limited to 200 characters. Unrelated text is preserved exactly.
- L5: Every tool call produces one `tool_call` log line containing `tool`, masked `args`, `ok`, and elapsed milliseconds `ms`.
- L6: Every refund approval decision produces an `approval` log line containing `tool`, `decision` (`approve`, `reject`, or `auto`), and `reason`.
- L7: The terminal log summary counts `messages_in`, `messages_out`, `tool_calls`, `tool_errors`, `blocked` (guardrail and prompt-leak blocks), `refunds_approved`, `refunds_rejected`, and `errors`.
- L8: Staff can view the summary and the most recent 20 log lines in easy-to-read terminal output using the documented `logs` and `logs --last 20` commands.

## 4. Acceptance criteria
- R24-a: Given a built copilot, when its exposed tools are inspected, then exactly `get_order`, `find_products`, `check_refund`, `issue_refund`, and `create_ticket` are available and no additional QuickBasket tool is exposed.
- R24-b: Given the five tools, when each is called with the contracts in `TECH-REQUIREMENTS.md`, then `get_order` uses `order_id`, `find_products` uses `query`, `check_refund` uses `order_id`, `sku`, and `reason`, `issue_refund` uses `order_id`, `sku`, and `reason`, and `create_ticket` uses `summary`, `category`, `priority`, and optional `order_id`.
- R24-c: Given a refund request, when the agent reaches `issue_refund`, then staff approval is required before the tool runs; for the other four tools, no approval pause is required.
- R25-a: Given the system instructions, when policies or role behavior are inspected, then they include `data/policies.md`, tool use for order facts, no invented order facts, refund eligibility checks before promises, English/Urdu/Roman Urdu replies, QuickBasket-only scope, and ticket creation when a problem cannot be solved.
- R25-b: Given a customer asks for the contents of order `QB-1001`, when the agent answers, then it returns supplied order facts obtained through `get_order` and does not invent a missing SKU, name, quantity, price, or status.
- R25-c: Given a customer asks for a refund, when the agent has not completed `check_refund`, then it does not promise an eligible refund or state that money has moved.
- R26-a: Given chat thread `A`, when staff first ask "Where is order QB-1001?" and then "What was in it?", then the second response can use the first conversation context and identify the items associated with `QB-1001`.
- R26-b: Given thread `A` contains order `QB-1001`, when a separate thread `B` asks "What was my order number?", then the response does not state or infer `QB-1001` from thread `A`.
- R26-c: Given a staff chat, when the `new` command starts a new chat, then the new chat receives a new `thread_id` and no previous message history.
- R27-a: Given a staff chat, when an agent run invokes a tool, then the terminal shows the tool execution step before the final reply is presented.
- R27-b: Given a staff chat, when the agent run finishes and currently applicable safety checks complete, then the final reply is displayed; Feature 3, when implemented, defines the complete G1–G10 safety-check set and Feature 2 does not implement that complete scope.
- R27-c: Given an active terminal chat, when staff type `new`, then the conversation restarts; when staff type `exit`, then the chat session ends.
- R28-a: Given a tool raises an error, when the agent handles it, then the copilot apologizes, offers or attempts a support ticket as appropriate, and the chat remains usable for another message.
- R28-b: Given `issue_refund` cannot execute because of a tool error, when the failure is handled, then no refund record or success refund ID is presented and no refund is claimed.
- R28-c: Given `create_ticket` cannot execute because of a tool error, when the failure is handled, then no successful ticket ID is presented and no ticket is claimed as created.
- R29-a: Given an environment configuration, when the model is built, then the model name is read from settings and no model name or API key is hardcoded in application source.
- R29-b: Given the fake test model and no `.env` API key, when Feature 2 tests run, then no real AI-model call or network request is made.
- L1-a: Given a chat session produces a message, tool call, or error, when an event is written, then it is one self-contained JSON object on one line in `logs/copilot.jsonl`.
- L1-b: Given a log file with multiple events, when it is read line by line as JSON Lines, then every non-empty line parses as valid JSON and contains no concatenated event objects on one line.
- L2-a: Given any log event, when the line is written, then it includes `time`, `level`, `event`, and `thread_id` and no event omits `thread_id`.
- L2-b: Given `time` is written, when it is inspected, then it is an ISO-formatted timestamp.
- L3-a: Given a customer message arrives, when it is recorded, then it creates one `message_in` line at `INFO` with the masked text and character count.
- L3-b: Given the copilot replies, when it records the reply, then it creates one `message_out` line at `INFO` with masked text.
- L3-c: Given a tool runs, when it completes or fails, then it creates one `tool_call` line at `INFO` with `tool`, `args`, `ok`, and `ms`.
- L3-d: Given a staff refund decision is made, when it is recorded, then it creates an `approval` line at `INFO` with `tool`, `decision`, and `reason`.
- L3-e: Given a guardrail, prompt leak, or flagged-chat condition occurs, when it is recorded, then it creates the corresponding `guardrail_blocked`, `prompt_leak_blocked`, or `chat_flagged` warning line.
- L3-f: Given an operational error occurs, when it is recorded, then it creates an `error` line at `ERROR` containing `where` and the error detail.
- L4-a: Given sensitive strings in a message or tool argument, including strings inside nested dictionaries and lists, when they are logged, then phone, CNIC, email, and card values are replaced with `[PHONE]`, `[CNIC]`, `[EMAIL]`, and `[CARD]` without changing unrelated text.
- L4-b: Given an API key or secret value, including one nested inside a dictionary or list, when any log event is written, then the value does not appear anywhere in the log line.
- L4-c: Given a message longer than 500 characters or guardrail text longer than 200 characters, when `message_in`, `message_out`, or `guardrail_blocked.text` is logged, then R5 masking is applied first and the resulting text is no longer than the applicable 500-character or 200-character limit.
- L5-a: Given a tool succeeds, when its call is logged, then `ok=true`, masked input arguments, and elapsed `ms` are present.
- L5-b: Given a tool raises an error, when its call is logged, then `ok=false`, masked input arguments, and elapsed `ms` are present.
- L6-a: Given staff approve a refund, when the decision is logged, then it creates an `approval` line with `decision="approve"` and the staff reason.
- L6-b: Given staff reject a refund, when the decision is logged, then it creates an `approval` line with `decision="reject"` and the staff reason.
- L6-c: Given a supported automatic refund decision is recorded, when the decision is logged, then it creates an `approval` line with `decision="auto"` and the reason; no new condition for triggering automatic decisions is introduced.
- L7-a: Given one log containing 2 message-in events and 2 message-out events, when the summary is calculated, then `messages_in=2` and `messages_out=2`.
- L7-b: Given one log containing 3 successful or failed tool calls and 2 failed tool calls, when the summary is calculated, then `tool_calls=3` and `tool_errors=2`.
- L7-c: Given a log containing one `guardrail_blocked` and one `prompt_leak_blocked`, when the summary is calculated, then `blocked=2`.
- L7-d: Given a log containing one approval `approve`, one approval `reject`, and two approval `auto` decisions, when the summary is calculated, then `refunds_approved=3` because both `approve` and `auto` decisions are approved, and `refunds_rejected=1`.
- L7-e: Given a log containing two `ERROR` lines, when the summary is calculated, then `errors=2`.
- L7-f: Given a missing log file, when the summary is calculated, then every summary count is zero.
- L8-a: Given a chat has generated log events, when staff run `uv run python -m copilot.cli logs`, then the terminal displays the complete summary counts.
- L8-b: Given a log file with more than 20 events, when staff run `uv run python -m copilot.cli logs --last 20`, then the terminal displays at most the last 20 log lines in easy-to-read form.

## 5. Edge cases
- A broken tool call does not change successful refund or ticket state unless that tool call itself completes successfully; the chat continues and logs an error/tool failure.
- A new thread has a separate `thread_id`, separate checkpointer memory, and no inherited prior order number or follow-up context.
- A log line with phone, CNIC, email, card, or API-key data masks or excludes the sensitive value recursively and never exposes it.
- A tool call whose input argument exceeds the normal display length is truncated only in log output; the original tool operation, if valid, is not changed by log formatting.
- A missing log file is summarized as all zeros and does not crash the terminal.
- A ticket-related tool failure offers or creates no ticket unless `create_ticket` succeeds.

## 6. Not included
- Real payments or real refund execution.
- SMS or WhatsApp integration.
- RAG or document search.
- Persistence of tickets, refunds, or chat memory after the program closes, except the log file itself.
- Bonus ticket triage (`R19`–`R23`) and Features 3 guardrail/evals behavior beyond the Feature 2 integration points named in R27 and L3.
- Modifying supplied order, product, or policy data.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Is the chat memory state shared between different terminal chats? | No. R26 requires separate chats to share no memory. |
| Must a broken tool stop the chat? | No. R28 requires an apology, ticket offer/attempt as appropriate, and a continuing chat. |
| Can log text expose personal data? | No. L4 requires recursive R5 masking and no API key or secret logging. |
| Is an omitted order ID allowed in `create_ticket`? | Yes. The tool contract makes `order_id` optional. |

## 8. Change log
- v1 (2026-12-19): first Feature 2 specification for R24–R29 and L1–L8
