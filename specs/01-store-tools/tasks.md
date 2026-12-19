# Tasks: Store tools and privacy

- Plan: `specs/01-store-tools/plan.md`

> Each task takes 30 minutes or less. Write tests before code. Tick [x] only when the check passes.

Precondition: Before test preparation or implementation begins, the spec, plan, and tasks must be reviewed and committed on the feature branch. Complete every test-preparation task before any implementation task. In future execution, review and commit each completed task as required by AGENTS.md; no commit is part of this planning work.

## 1. Test preparation and test cases

- [ ] TP-01 (R1–R2): Create `tests/test_store.py` and add separate tests for R1-a, R1-b, R2-a, and R2-b. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: four distinct tests use the specified actual order data and assert each criterion's exact normalization/lookup result. | Depends on: none
- [ ] TP-02 (R3–R5): Add separate tests for R3-a, R4-a, and R5-a. | Estimate: 20 min | Files: `tests/test_store.py` | Done when: three distinct tests assert phone formatting, note masking, all four R5 labels, synthetic CNIC/card inputs, and unchanged unrelated text. | Depends on: TP-01
- [ ] TP-03 (R6): Add separate tests for R6-a and R6-b. | Estimate: 15 min | Files: `tests/test_store.py` | Done when: two distinct tests assert case-insensitive name/SKU results, stock values, the five-result cap, and empty-query behavior. | Depends on: TP-02
- [ ] TP-04 (R7–R9): Add separate tests for R7-a, R7-b, R8-a, R9-a, and R9-b. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: five distinct tests assert delivery status, SKU membership/case, accepted reason normalization, and invalid-reason refusal. | Depends on: TP-03
- [ ] TP-05 (R10–R11): Add separate tests for R10-a, R10-b, R11-a, R11-b, and R11-c. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: five distinct tests assert the allowed/disallowed category matrix and fresh day 1/day 2 plus other-category day 7 outcomes. | Depends on: TP-04
- [ ] TP-06 (R11–R13): Add separate tests for R11-d, R11-e, R11-f, R12-a, and R13-a. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: five distinct tests assert other-category day 8/day 6, fresh day 0, the exact item-only amount, and repeated-line eligibility state. | Depends on: TP-05
- [ ] TP-07 (R14): Add separate tests for R14-a and R14-b. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: each criterion has its own test asserting direct rule rechecks, no mutation/ID consumption on refusal, and the specified next successful refund ID. | Depends on: TP-06
- [ ] TP-08 (R15): Add separate tests for R15-a through R15-f. | Estimate: 25 min | Files: `tests/test_store.py` | Done when: six distinct tests assert valid ticket creation, invalid summary/order refusal, and exact 1/200/0/201-character outcomes. | Depends on: TP-07
- [ ] TP-09 (R16–R18): Add separate tests for R16-a, R17-a, R18-a, and R18-b. | Estimate: 20 min | Files: `tests/test_store.py` | Done when: four distinct tests assert enum validation, ticket numbering, empty initial state, and isolation between two Store instances. | Depends on: TP-08

## 2. Implementation tasks

- [ ] IM-01 (R5): Implement the exact `mask_pii(text)` contract in `copilot/safety.py`, preserving text other than supported personal data. | Estimate: 25 min | Files: `copilot/safety.py` | Done when: the R5-a test passes for phone, CNIC, email, and card patterns without masking the order ID, price, or surrounding words. | Depends on: TP-09
- [ ] IM-02 (R1): Implement the exact `normalize_order_id(text)` contract in `copilot/store.py`. | Estimate: 20 min | Files: `copilot/store.py` | Done when: R1-a and R1-b pass for every accepted and rejected input shape. | Depends on: IM-01
- [ ] IM-03 (R2–R4, R18): Implement `Store(data_dir="data", today=None)` and `store.get_order(order_id)` using the supplied read-only JSON data and `store_today()` when no date is provided. | Estimate: 30 min | Files: `copilot/store.py` | Done when: R2-a/b, R3-a, and R4-a pass with the exact returned fields, line totals, partial phone format, note masking, and unknown-order result; each new Store starts with separate empty state. | Depends on: IM-02
- [ ] IM-04 (R6): Implement `store.find_products(query)` using case-insensitive name/SKU matching and the required result limit. | Estimate: 20 min | Files: `copilot/store.py` | Done when: R6-a and R6-b pass with exact product fields, stock values, maximum five results, and empty results for an empty query. | Depends on: IM-03
- [ ] IM-05 (R7–R13): Implement `store.check_refund(order_id, sku, reason)` with status, SKU, reason, category, date, and prior-refund checks in plain Python. | Estimate: 30 min | Files: `copilot/store.py` | Done when: every R7–R13 test passes, ineligible outcomes have amount 0, valid amounts exclude delivery fees, and eligibility checks do not mutate refund state. | Depends on: IM-04
- [ ] IM-06 (R14, R18): Implement `store.issue_refund(order_id, sku, reason)` and `store.list_refunds()`; recheck eligibility and only append a refund/advance its ID after success. | Estimate: 30 min | Files: `copilot/store.py` | Done when: R14-a/b pass with exact IDs and amounts, and refused issues create no record, consume no ID, or change item refund state. | Depends on: IM-05
- [ ] IM-07 (R15–R17, R18): Implement `store.create_ticket(summary, category, priority, order_id=None)` and `store.list_tickets()` with the specified validation and per-store sequence. | Estimate: 30 min | Files: `copilot/store.py` | Done when: R15-a–f, R16-a, and R17-a pass with the contracted success/refusal results and ticket IDs. | Depends on: IM-06
- [ ] IM-08 (R18): Verify and correct Store-owned mutable state so two Store instances never share tickets, refunds, or their ID sequences. | Estimate: 20 min | Files: `copilot/store.py` | Done when: R18-a/b pass using two instances and both public list methods. | Depends on: IM-07

## 3. Final verification

- [ ] FV-01 (R1–R18): Run `uv run pytest tests/test_store.py` and resolve any Feature 1 acceptance-test failures. | Estimate: 20 min | Files: `tests/test_store.py`, `copilot/safety.py`, `copilot/store.py` | Done when: every separate Feature 1 acceptance test passes. | Depends on: IM-08
- [ ] FV-02 (R1–R18): Run `uv run pytest` and review the complete diff, confirming supplied data and unrelated features are unchanged. | Estimate: 25 min | Files: `copilot/safety.py`, `copilot/store.py`, `tests/test_store.py` | Done when: the full suite passes, the diff contains only planned Feature 1 changes, and no supplied data file is modified. | Depends on: FV-01