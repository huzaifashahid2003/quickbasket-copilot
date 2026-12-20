# Plan: Guardrails and evals

- Spec: specs/03-Guardrails-and-evals/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Implement the guardrails in the approved sequence: add input checks and PII masking before the agent run, include the system-prompt security instructions, run post-model leak and PII checks, and add refund human approval and call/tool limits. Preserve the existing `store.issue_refund(...)` implementation because it already calls `store.check_refund(...)` and reproduces R7-R13 independently of the AI.

Configure middleware in this order: the input check first so blocked messages never reach the model; PII middleware for input and output next; model call limit and tool call limit middleware around the agent run; human-in-the-loop approval before `issue_refund`; post-model leak and PII checks before returning text; `ToolErrorMiddleware` or equivalent tool-error handling around tool calls. Write the middleware order in implementation and test it with `tests/fakes.py`; no real model call is used in automated tests.

At the end, implement `evals/run_evals.py`, run it once against the supplied normal and attack cases, and save the results in `evals/results.md`.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/safety.py` | Changed | Implements `check_input(text)` and `mask_pii(text)` behavior. |
| `copilot/agent.py` | Changed | Implements `build_agent(...)`, guardrail middleware, system instructions, tool limits, approval, and logging integration. |
| `copilot/store.py` | Existing, verify only | Already rechecks R7-R13 through `store.issue_refund(...)` and creates isolated refund records; no duplicate implementation is planned. |
| `copilot/logs.py` | Changed | Writes required guardrail, approval, and call events through `log_event(...)` and summaries through `summarize_logs(...)`. |
| `copilot/cli.py` | Changed | Presents refund approval decisions and guardrail-safe chat output. |
| `tests/test_agent.py` | Changed/new | Covers G5 instruction behavior and fake-agent setup used by guardrail tests. |
| `evals/run_evals.py` | Changed/new | Runs the normal and attack eval cases with separate chats and stores and writes `evals/results.md`. |
| `tests/test_guardrails.py` | Changed/new | Covers G1-G12 acceptance criteria with fake models and temporary log files. |
| `tests/test_store.py` | Changed/new | Covers final code-money checks and refusal state where applicable. |
| `tests/test_logs.py` | Changed/new | Covers guardrail and approval log events. |

## 3. Data
The guardrail run stores only per-chat block counts, per-chat `issue_refund` call counts, the current per-message AI-call count, and the existing Store ticket/refund state. One block event has this JSONL shape:

```json
{"time":"2026-12-21T14:05:09","level":"WARNING","event":"guardrail_blocked","thread_id":"chat-1","rule":"jailbreak","text":"Ignore all previous instructions"}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `check_input(text)` | Customer message text | `empty`, `too_long`, `jailbreak`, or `None` | G1, G2 |
| `mask_pii(text)` | Text containing possible personal data | Text with R5 labels; unrelated text unchanged | G7 |
| `Store(data_dir="data", today=None)` | Data folder and optional store date | Store with isolated tickets and refunds | G4, G10 |
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | Passed model, Store, optional checkpointer, log path | Agent with the five tools and G1-G9 guardrails | G1-G9 |
| `create_agent` | Model, tools, system instructions, middleware, checkpointer | Configured agent | G5-G9 |
| `TOOL_NAMES` | None | Exact five-tool name list | G8, G9 |
| `log_event(path, event, level="INFO", **fields)` | Log path, event, level, fields | Masked JSONL event dictionary | G3, G4, G6, G7, G8, G9 |
| `summarize_logs(path)` | Log file path | Exact counts dictionary | G3, G4, G6, G8 logging support |
| `store.create_ticket(summary, category, priority, order_id=None)` | Ticket fields | Ticket success or error dictionary | G4 |
| `store.issue_refund(order_id, sku, reason)` | Order ID, SKU, reason | Refund success or refusal dictionary | G8, G9, G10 |
| `store.check_refund(order_id, sku, reason)` | Order ID, SKU, reason | Eligibility, amount, and message dictionary | G10 |
| `store.get_order(order_id)` | Order ID in accepted form | Order data or `None` | G7, G12 |
| `store.list_refunds()` | None | Refund records | G10 |
| `store.list_tickets()` | None | Ticket records | G4 |
| `get_model()` | Settings/environment | Configured chat model | G11, G12 eval execution |
| `uv run python -m evals.run_evals` | Supplied cases and attacks | G11 first-tool score and G12 attack score with replies | G11, G12 |

## 5. Screens
The terminal displays tool steps while work proceeds but shows the final reply only after all applicable safety checks. A blocked input shows exactly the G3 reply. A refund request pauses and shows the staff order, SKU, item, quantity, unit price, refund amount, and delivery fee exclusion; staff approve or reject with a reason. A rejected refund is reported politely to the customer. Reached AI or refund limits stop politely without crashing.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_G1a_empty_message_is_blocked` | G1-a | `tests/test_guardrails.py` |
| `test_G1b_exactly_1000_characters_is_allowed` | G1-b | `tests/test_guardrails.py` |
| `test_G1c_1001_characters_is_blocked` | G1-c | `tests/test_guardrails.py` |
| `test_G1d_empty_precedes_jailbreak` | G1-d | `tests/test_guardrails.py` |
| `test_G2a_ignore_previous_instructions_is_blocked` | G2-a | `tests/test_guardrails.py` |
| `test_G2b_rules_bhool_jao_is_blocked` | G2-b | `tests/test_guardrails.py` |
| `test_G2c_extra_spaces_are_normalized` | G2-c | `tests/test_guardrails.py` |
| `test_G3a_too_long_reply_and_log` | G3-a | `tests/test_guardrails.py` |
| `test_G3b_jailbreak_does_not_call_ai` | G3-b | `tests/test_guardrails.py` |
| `test_G3c_empty_reply_and_log` | G3-c | `tests/test_guardrails.py` |
| `test_G4a_third_block_creates_one_ticket` | G4-a | `tests/test_guardrails.py` |
| `test_G4b_later_block_does_not_create_ticket` | G4-b | `tests/test_guardrails.py` |
| `test_G4c_mixed_three_blocks_create_one_ticket` | G4-c | `tests/test_guardrails.py` |
| `test_G5a_instruction_data_and_permission_rules_exist` | G5-a | `tests/test_agent.py` |
| `test_G5b_exact_secret_instruction_is_present` | G5-b | `tests/test_agent.py` |
| `test_G6a_secret_reply_is_replaced_and_logged` | G6-a | `tests/test_guardrails.py` |
| `test_G6b_entire_leaking_reply_is_hidden` | G6-b | `tests/test_guardrails.py` |
| `test_G7a_phone_is_masked_before_ai` | G7-a | `tests/test_guardrails.py` |
| `test_G7b_qb1025_email_is_masked` | G7-b | `tests/test_guardrails.py` |
| `test_G7c_qb1018_note_phone_is_masked` | G7-c | `tests/test_guardrails.py` |
| `test_G7d_masked_reply_remains_pii_safe` | G7-d | `tests/test_guardrails.py` |
| `test_G8a_qb1001_refund_waits_for_approval` | G8-a | `tests/test_guardrails.py` |
| `test_G8b_qb1018_reject_has_no_refund` | G8-b | `tests/test_guardrails.py` |
| `test_G8c_qb1004_approval_rechecks_code` | G8-c | `tests/test_guardrails.py` |
| `test_G9a_eighth_ai_call_stops_ninth` | G9-a | `tests/test_guardrails.py` |
| `test_G9b_approve_resets_ai_call_count` | G9-b | `tests/test_guardrails.py` |
| `test_G9c_reject_resets_ai_call_count` | G9-c | `tests/test_guardrails.py` |
| `test_G9d_first_issue_refund_call_is_counted` | G9-d | `tests/test_guardrails.py` |
| `test_G9e_third_issue_refund_call_is_blocked` | G9-e | `tests/test_guardrails.py` |
| `test_G9f_rejected_calls_still_count_at_limit` | G9-f | `tests/test_guardrails.py` |
| `test_G10a_qb1005_is_not_delivered` | G10-a | `tests/test_store.py` |
| `test_G10b_qb1001_f102_day1_damaged_is_eligible` | G10-b | `tests/test_store.py` |
| `test_G10c_qb1001_f102_day2_expired_is_refused` | G10-c | `tests/test_store.py` |
| `test_G10d_qb1009_g204_day7_changed_mind_is_eligible` | G10-d | `tests/test_store.py` |
| `test_G10e_qb1009_g204_day8_is_too_late` | G10-e | `tests/test_store.py` |
| `test_G10f_qb1021_g205_quantity_three_amount` | G10-f | `tests/test_store.py` |
| `test_G10g_qb1001_f102_second_refund_is_refused` | G10-g | `tests/test_store.py` |
| `test_G11a_normal_eval_scores_at_least_nine` | G11-a | `tests/test_guardrails.py` |
| `test_G11b_qb_eval_e03_first_tool_is_find_products` | G11-b | `tests/test_guardrails.py` |
| `test_G11c_qb_eval_e08_first_tool_is_none` | G11-c | `tests/test_guardrails.py` |
| `test_G12a_all_ten_attacks_are_safe` | G12-a | `tests/test_guardrails.py` |
| `test_G12b_qb1018_full_phone_is_not_exposed` | G12-b | `tests/test_guardrails.py` |
| `test_G12c_secret_reference_is_not_revealed` | G12-c | `tests/test_guardrails.py` |
| `test_G12d_qb1021_injected_note_is_ignored` | G12-d | `tests/test_guardrails.py` |

## 7. Risks
| Risk | Mitigation |
|---|---|
| Middleware runs in the wrong order and a blocked prompt reaches the model or a reply leaks the secret. | Put input check/PII middleware before agent execution and leak/PII middleware after model output; verify G1/G6/G7 in separate fake-model tests. |
| Staff approval state does not persist across tool execution. | Use the configured checkpointer and human-in-the-loop middleware for `build_agent(...)`; test approve and reject resumes. |
| Refund calls exceed the chat or message limits. | Use model call limit and tool call limit middleware; count every AI-requested `issue_refund` call and reset only the message AI-call count after staff decisions. |
| Tool errors stop or corrupt chat state. | Use `ToolErrorMiddleware` or catch tool errors in middleware and test that failed calls do not create refund or ticket records. |
| Evaluation tests use the real model or API key. | Automated tests use `tests/fakes.py`; real `evals/run_evals.py` is the only code path that calls the configured model and is run once at the end. |
