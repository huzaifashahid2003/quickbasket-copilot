# Plan: Support chat agent and logs

- Spec: specs/02-agent-logs/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Implement Feature 2 with LangChain 1.7.x `create_agent`, the existing fake-model test support, and the approved Feature 1 `Store` contract.
Create exactly five tools in `copilot/agent.py`, add the QuickBasket system prompt, use a LangGraph checkpointer for chat memory, and use custom and built-in AgentMiddleware hooks for input/output handling, tool interception, approval, limits, and logging.
Store JSONL events in `copilot/logs.py` and expose the terminal chat/log commands in `copilot/cli.py`.
Use `FakeChatModel` and `tmp_path` so tests never call a real model or network.
Every `issue_refund` call requires human/staff approval regardless of amount. G9 limits it to 2 calls per chat/thread and does not invent automatic approval.
The current working tree does not contain `copilot/store.py`. It is a Feature 1 prerequisite and must be integrated before Feature 2 implementation. This plan does not recreate or modify Store code.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/agent.py` | New | Defines `TOOL_NAMES`, exactly five tools, the system prompt, middleware, human approval, checkpointer integration, and `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")`. |
| `copilot/logs.py` | New | Implements `log_event(...)` and `summarize_logs(path)` with recursive R5 masking, JSONL writing, required fields, length limits, and exact summary counts. |
| `copilot/cli.py` | New | Implements `chat`, `logs`, and `logs --last 20`; creates/rotates `thread_id`, handles `new` and `exit`, and displays tool work before final replies. |
| `copilot/config.py` | Existing; no change | Provides `get_model()` and `store_today()`; `build_agent` receives the model rather than creating it. |
| `copilot/store.py` | Feature 1 dependency; absent now | Supplies the exact Store API. It must be present and Feature 1 tests must pass before implementation. Do not restore or implement it as part of this plan. |
| `tests/test_agent.py` | New | Fake-model tests for tools, system instructions, memory, middleware, approval, G9, and broken tools. |
| `tests/test_logs.py` | New | `tmp_path` tests for JSONL events, recursive masking, summaries, lengths, and CLI log presentation. |
| `tests/fakes.py` | Existing; no change unless a concrete test gap requires it | Supplies scripted offline chat/model behavior. |
| `data/policies.md` | Read-only | Supplies approved policy text for the system prompt. |
| `logs/copilot.jsonl` | Runtime output; not committed | Receives runtime JSONL events and must contain no PII or secrets. |

## 3. Data
Every `log_event` record contains `time`, `level`, `event`, and `thread_id` when associated with a chat.
`message_in` and `message_out` text is masked first and truncated to at most 500 characters. `guardrail_blocked.text` is masked first and truncated to at most 200 characters.
Nested dictionaries/lists are processed recursively. R5 replaces Pakistani phone numbers, CNICs, emails, and 16-digit cards; API keys and secrets are omitted. Unrelated text remains unchanged.
Tool events contain `tool`, masked `args`, `ok`, and `ms`. Approval events contain `tool`, `decision`, and `reason`.

`summarize_logs(path)` returns exactly:
```json
{"messages_in":0,"messages_out":0,"tool_calls":0,"tool_errors":0,"blocked":0,"refunds_approved":0,"refunds_rejected":0,"errors":0}
```

Only `approval` events for `issue_refund` count toward refund summaries:
- decision `approve` or `auto` increments `refunds_approved`;
- decision `reject` increments `refunds_rejected`;
- approvals for other tools or arbitrary decisions do not affect the two refund counters.

G9 state is stored in LangGraph agent state under the installed `ToolCallLimitMiddleware` state keys:
- `thread_tool_call_count`, persistent per checkpointer thread;
- `run_tool_call_count`, reset for each run.

Use:
```python
ToolCallLimitMiddleware(
    tool_name="issue_refund",
    thread_limit=2,
    exit_behavior="end",
)
```

Installed LangChain 1.7.0 source defines `ExitBehavior = Literal["continue", "error", "end"]`, so all three values are valid. Feature 2 must use `"end"` for G9: it stops the agent after the limit is exceeded, injects a limit ToolMessage for the blocked call and an explanatory AIMessage for the user, and does not raise an exception. `"continue"` would let the model continue after injecting an error ToolMessage. `"error"` raises `ToolCallLimitExceededError` and would require exception handling; it is not the preferred plain-chat behavior.

The middleware's `after_model` hook reads `thread_tool_call_count` and `run_tool_call_count`, then separates model-emitted calls into allowed and blocked calls. For `tool_name="issue_refund"`, count keys are `thread_tool_call_count["issue_refund"]` and `run_tool_call_count["issue_refund"]`. The count is checked when the model requests the tool call, after model output and before the tool handler executes.

Counting behavior is:
- register middleware in the order `[HumanInTheLoopMiddleware, ToolCallLimitMiddleware]`;
- the first allowed model request increments `thread_tool_call_count["issue_refund"]` to 1 in `after_model`, before HITL approval;
- staff approves and the tool executes: the counter remains 1;
- staff rejects: no Store `issue_refund` handler executes, but the counter remains 1;
- staff resumes the same thread after an interrupt: LangGraph replay/checkpointer state retains the counter; no new increment is added merely by resuming;
- the second allowed model request increments `thread_tool_call_count["issue_refund"]` to 2;
- the third model request: with a thread count of 2, `_would_exceed_limit` blocks it and it does not enter `wrap_tool_call` or `ToolNode`, so it does not execute or reach HITL approval.

With `"end"`, the third request is replaced by error/status messages and an explanatory AIMessage. It does not execute, does not call `Store.issue_refund`, and does not raise `ToolCallLimitExceededError`. The model/user receives a user-safe limit response and the chat does not crash. The checkpointer persists the thread count.

`run_count` does not replace or override the thread count. A resumed run keeps the thread count. `new` creates a fresh thread/checkpointer state and a zero counter. Separate thread IDs have separate state dictionaries.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `TOOL_NAMES` | No input | The exact five-tool list | R24 |
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | `BaseChatModel`, Store, optional checkpointer, log path | LangChain compiled agent | R24–R29, L1–L8 |
| `get_order` tool | `order_id: str` | Store order JSON/text or `"not found"` | R24, R25 |
| `find_products` tool | `query: str` | Up to five product records | R24, R25 |
| `check_refund` tool | `order_id: str`, `sku: str`, `reason: str` | Eligibility, amount, message | R24, R25 |
| `issue_refund` tool | `order_id: str`, `sku: str`, `reason: str` | Refund result/error; always staff-approved first | R24, R28, G8, G9, L6 |
| `create_ticket` tool | `summary: str`, `category: str`, `priority: str`, `order_id: str = None` | Ticket result/error | R24, R25, R28 |
| `log_event(path, event, level="INFO", **fields)` | Log path, event, level, fields | One JSONL object and the returned dict | L1–L4 |
| `summarize_logs(path)` | Log path | Exact eight-key dictionary | L7 |
| CLI `chat` | Terminal input | Threaded conversation | R26–R29 |
| CLI `logs` | Optional `--last 20` | Summary or recent lines | L8 |

## 5. Middleware lifecycle
LangChain 1.7.0 `create_agent` accepts `middleware` and `checkpointer`. `AgentMiddleware` provides:
- `before_agent(state, runtime)` once before the agent execution starts;
- `before_model(state, runtime)` before each model call;
- `wrap_model_call(request, handler)` around model execution;
- `after_model(state, runtime)` after a model response;
- `wrap_tool_call(request, handler)` around one tool execution;
- `after_agent(state, runtime)` after the agent execution completes.

Middleware does not have a single globally accurate execution list independent of the middleware type. `before_*`/`after_*` methods run at graph lifecycle points. `wrap_model_call` middleware is composed first-in-list as outermost. `wrap_tool_call` middleware is likewise composed first-in-list as outermost. Registration order is not a substitute for this lifecycle.

### Actual lifecycle in Feature 2
1. `before_agent` runs once when the invocation begins.
   - Generate/reuse the thread ID.
   - Initialize or read thread state.
   - Record chat/agent context where needed.
   - Do not log the customer's full PII; apply masking before `message_in`.

2. `before_model` runs before every model request.
   - Run currently applicable input checks.
   - Mask PII in incoming text and tool-related state fields.
   - Add the system prompt and approved policy context.
   - Record `message_in` once for the user input, not once for every model retry.

   `PIIMiddleware` can be used only for supported PII types. The project has additional R5 needs (Pakistani phone and CNIC) and recursive log secrecy, so the plan uses custom `AgentMiddleware`/`detector` logic where needed rather than pretending built-in only covers R5.

3. `wrap_model_call` may wrap model execution.
   - Model-call limit middleware, if enabled, counts model calls in the current run and must not replace G9's thread-level `issue_refund` count.
   - The handler executes the model.
   - Retries or fallback wrappers call the handler according to their own lifecycle.

4. `after_model` runs immediately after model output.
   - Perform output PII masking and prompt-leak/output checks applicable to Feature 2/Feature 3 integration.
   - Preserve Gemini thought/tool-call metadata; change text only.
   - `ToolCallLimitMiddleware` runs here and increments `thread_tool_call_count`/`run_tool_call_count` for matching tool calls that are allowed to proceed. Blocked calls are not added to the thread count, but the source tracks the attempted run behavior separately.
   - With `exit_behavior="end"`, a third `issue_refund` request is blocked in `after_model`; no HITL interrupt or tool handler executes for that call.
   - Tool-call limit state is persisted by the same checkpointer for resumed runs.

5. `wrap_tool_call` runs around each selected tool call.
   - `HumanInTheLoopMiddleware` is configured with `interrupt_on={"issue_refund": True}` or an equivalent `InterruptOnConfig`.
   - It creates a LangGraph interrupt before the tool handler executes. Approval decision, checkpointer, and resume command keep it stopped before Store mutation.
   - Middleware registration is `[HumanInTheLoopMiddleware, ToolCallLimitMiddleware]` so ToolCallLimit runs after the HITL/agent lifecycle in the tested runtime sequence and blocks the third call before HITL/tool execution.
   - Only `issue_refund` is interrupted. The other four tools execute without approval.
   - `ToolErrorMiddleware(on_error=...)` wraps the tool handler and converts only handled exceptions into a status-error `ToolMessage`. Graph control-flow exceptions propagate and cannot be converted.
   - Argument-validation errors are converted upstream by `ToolNode`, not passed to `ToolErrorMiddleware.on_error`.
   - The custom `on_error` must not leak exceptions or API keys and should return a safe text such as a tool type/apology result.

6. Tool execution handler runs.
   - The tool delegates to the existing Store method.
   - `issue_refund` is still rechecked in `Store.issue_refund`; human approval is not a substitute for R14 money enforcement.
   - A tool timer and return status are captured for `tool_call` logging.

7. `after_agent` runs after the agent loop completes or ends.
   - Record final completion/error state.
   - Log `message_out` for the final reply.
   - Do not stream the final text before applicable checks complete.

This plan does not implement G1–G4, G5–G7, or G9 model-call limits as full Feature 3 behavior unless those middleware integration points are part of approved Feature 2 scope. R27 integration must defer replies until currently applicable checks finish.

## 6. G8 and G9
G8:
- Configure `HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True})`.
- Require the LangGraph checkpointer passed to `create_agent`.
- Staff decisions do not use refund amount as a threshold.
- On approve, resume and execute `issue_refund`.
- On reject, do not execute `issue_refund` and log `approval` with `decision="reject"`.
- `auto` is a supported logged value only; this plan defines no automatic approval trigger.

G9:
- `ToolCallLimitMiddleware(tool_name="issue_refund", thread_limit=2, exit_behavior="end")` is the only counter for the issue-refund chat/thread limit.
- The count is persisted in checkpointer state and survives staff-resume runs in the same thread.
- Starting `new` creates a new thread ID and therefore fresh thread state/counter.
- Different thread IDs use separate counter entries.
- `run_count` is not used for the refund limit.
- An allowed model-requested call increments `thread_tool_call_count["issue_refund"]` in `after_model`, before later HITL approval or rejection.
- Staff rejection and staff approval do not decrement or increment the thread count again.
- Resume after an interrupt does not increment the same call again.
- The third model request is blocked in `after_model`; it does not execute, does not interrupt for approval, and does not raise `ToolCallLimitExceededError`.
- `"end"` injects error ToolMessages and a user-facing AI limit message, so the run stops safely without crashing.
- The counter is updated by middleware state reduction, not by a Python global or mutable process variable.

## 7. Screens
The terminal shows tool execution steps while the agent works and displays the final reply after agent and applicable checks finish.
`new` resets conversation and G9 thread state. `exit` stops the chat.
`logs` prints summary counts. `logs --last 20` prints at most 20 recent records.

## 8. Test plan
Every acceptance criterion below has one separately named test.

| Test name | Criterion | Test file |
|---|---|---|
| `test_R24a_exactly_five_tools` | R24-a | `tests/test_agent.py` |
| `test_R24b_tool_contract_inputs` | R24-b | `tests/test_agent.py` |
| `test_R24c_issue_refund_approval_only` | R24-c | `tests/test_agent.py` |
| `test_R25a_system_prompt_policies` | R25-a | `tests/test_agent.py` |
| `test_R25b_order_facts_use_get_order` | R25-b | `tests/test_agent.py` |
| `test_R25c_refund_requires_check_first` | R25-c | `tests/test_agent.py` |
| `test_R26a_same_thread_memory` | R26-a | `tests/test_agent.py` |
| `test_R26b_separate_thread_isolation` | R26-b | `tests/test_agent.py` |
| `test_R26c_new_thread_context` | R26-c | `tests/test_agent.py` |
| `test_R27a_tool_steps_before_reply` | R27-a | `tests/test_agent.py` |
| `test_R27b_reply_waits_for_agent_and_checks` | R27-b | `tests/test_agent.py` |
| `test_R27c_new_and_exit_commands` | R27-c | `tests/test_agent.py` |
| `test_R28a_broken_tool_continues_chat` | R28-a | `tests/test_agent.py` |
| `test_R28b_broken_refund_has_no_success_state` | R28-b | `tests/test_agent.py` |
| `test_R28c_broken_ticket_has_no_success_state` | R28-c | `tests/test_agent.py` |
| `test_R29a_model_from_environment` | R29-a | `tests/test_agent.py` |
| `test_R29b_fake_model_no_network` | R29-b | `tests/test_agent.py` |
| `test_G9_issue_refund_thread_limit_persists_across_runs` | G9 thread-limit behavior | `tests/test_agent.py` |
| `test_G9_new_thread_starts_fresh_refund_counter` | G9 new-thread behavior | `tests/test_agent.py` |
| `test_G9_different_threads_have_isolated_refund_counters` | G9 thread isolation | `tests/test_agent.py` |
| `test_L1a_one_event_per_json_line` | L1-a | `tests/test_logs.py` |
| `test_L1b_valid_json_lines` | L1-b | `tests/test_logs.py` |
| `test_L2a_required_log_fields` | L2-a | `tests/test_logs.py` |
| `test_L2b_iso_timestamp` | L2-b | `tests/test_logs.py` |
| `test_L3a_message_in_event` | L3-a | `tests/test_logs.py` |
| `test_L3b_message_out_event` | L3-b | `tests/test_logs.py` |
| `test_L3c_tool_call_event` | L3-c | `tests/test_logs.py` |
| `test_L3d_approval_event` | L3-d | `tests/test_logs.py` |
| `test_L3e_warning_events` | L3-e | `tests/test_logs.py` |
| `test_L3f_error_event` | L3-f | `tests/test_logs.py` |
| `test_L4a_recursive_r5_masking` | L4-a | `tests/test_logs.py` |
| `test_L4b_secrets_not_logged` | L4-b | `tests/test_logs.py` |
| `test_L4c_mask_before_length_limits` | L4-c | `tests/test_logs.py` |
| `test_L5a_successful_tool_log` | L5-a | `tests/test_logs.py` |
| `test_L5b_failed_tool_log` | L5-b | `tests/test_logs.py` |
| `test_L6a_approve_decision_log` | L6-a | `tests/test_logs.py` |
| `test_L6b_reject_decision_log` | L6-b | `tests/test_logs.py` |
| `test_L6c_auto_decision_log` | L6-c | `tests/test_logs.py` |
| `test_L7a_message_summary_counts` | L7-a | `tests/test_logs.py` |
| `test_L7b_tool_summary_counts` | L7-b | `tests/test_logs.py` |
| `test_L7c_blocked_summary_count` | L7-c | `tests/test_logs.py` |
| `test_L7d_refund_approval_summary` | L7-d | `tests/test_logs.py` |
| `test_L7e_error_summary_count` | L7-e | `tests/test_logs.py` |
| `test_L7f_missing_log_summary` | L7-f | `tests/test_logs.py` |
| `test_L8a_logs_summary_command` | L8-a | `tests/test_logs.py` |
| `test_L8b_logs_last_twenty_command` | L8-b | `tests/test_logs.py` |

Tests use `FakeChatModel`, fake Store responses where appropriate, and `tmp_path`; no test loads `.env`, calls `get_model()`, or connects to the network.

## 9. Risks
- Wrong middleware lifecycle assumptions can break approval or tool-error handling. Mitigation: verify installed signatures and test hooks, not registration order.
- PII can remain in nested data or secrets. Mitigation: recursively mask before limiting text and exclude keys/values that represent secrets.
- A refund could execute before approval or after exceeding G9. Mitigation: HITL wraps `issue_refund` and the thread tool-limit middleware blocks it before execution.
- A new thread could inherit G9 state. Mitigation: use unique thread IDs and a checkpointer-backed thread count.
- Tool exceptions could become crashes or leak details. Mitigation: use `ToolErrorMiddleware(on_error=...)` and safe exception text.
- Missing Store integration can block Feature 2. Mitigation: verify Feature 1 and do not reconstruct Store in this feature.
