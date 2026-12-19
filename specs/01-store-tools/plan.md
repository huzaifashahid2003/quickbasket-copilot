# Plan: Store tools and privacy

- Spec: `specs/01-store-tools/spec.md`

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach

Keep personal-data pattern masking in `mask_pii(text)` and order, product, refund, and ticket behavior in `Store` in `copilot/store.py`.

Normalize order IDs before lookups, load the supplied order and product JSON as read-only inputs, and return only the contracted fields.

Use `store_today()` when `Store` receives no `today`; check refunds with plain Python before recording an issue.

Keep tickets, refunds, and their ID sequences on each `Store` instance, never in shared global state or persistent storage.

Write one pytest test per acceptance criterion before implementation; all tests use supplied fictional data and no model or network.

## 2. Files

| File | New or changed | What it does |
|---|---|---|
| `copilot/safety.py` | New | Defines the exact contract `mask_pii(text)` for R5 masking. |
| `copilot/store.py` | New | Defines `normalize_order_id(text)`, `Store(data_dir="data", today=None)`, and its contracted order, product, refund, and ticket methods. |
| `tests/test_store.py` | New | One separately named pytest test for each acceptance criterion in the feature spec. |
| `copilot/config.py` | Existing; no change | Provides the contracted `store_today()` default used when the Store date is omitted. |
| `data/orders.json`, `data/products.json` | Read only; no change | Supplied order, item quantity/price, and product name/category/price/stock records. |

## 3. Data

Read order and product records from the supplied JSON without modifying either file. Order item records supply SKU, quantity, and unit price; product records supply SKU, name, category, price, and stock status. Match item SKUs to product records to produce the contracted order item details.

Actual input example:

```json
{"order_id":"QB-1001","items":[{"sku":"F-102","qty":2,"price":260}]}
```

The matching supplied product record is `F-102`, `Fresh milk (1 litre)`, category `fresh`, price `260`, in stock. The returned order item line total is quantity multiplied by unit price. Each `Store` owns its ticket and refund lists and starts both empty; no state is written across program restarts.

Ticket records use `ticket_id`, `summary`, `category`, `priority`, and `order_id`. Refund records use `refund_id`, `order_id`, `sku`, `reason`, and `amount`, as specified by the public list methods.

## 4. Functions

| Function | Input | Output | Rules |
|---|---|---|---|
| `mask_pii(text)` | Text | Text with phone, CNIC, email, and card data replaced by their R5 labels; unrelated text is preserved. | R5 |
| `normalize_order_id(text)` | Text | Normalized `QB-1001` form, or `None`. | R1 |
| `Store(data_dir="data", today=None)` | Data folder and optional date; omitted date uses `store_today()`. | A Store with its own order/product data and initially empty ticket/refund state. | R2, R6, R18 |
| `store.get_order(order_id)` | Order ID in an accepted form. | Contracted order dictionary or `None`; phone field is masked per R3 and delivery note via `mask_pii(text)`. | R1–R5 |
| `store.find_products(query)` | Search text. | Up to five dictionaries containing `sku`, `name`, `category`, `price`, and `in_stock`; empty query returns an empty list. | R6 |
| `store.check_refund(order_id, sku, reason)` | Order ID, SKU, reason. | `{"eligible": bool, "amount": int, "message": str}`; amount is 0 when ineligible. | R7–R13 |
| `store.issue_refund(order_id, sku, reason)` | Order ID, SKU, reason. | Success: `{"ok": True, "refund_id": "RF-0001", "amount": int}`; refusal: `{"ok": False, "error": str}`. | R7–R14 |
| `store.create_ticket(summary, category, priority, order_id=None)` | Summary, category, priority, optional order ID. | Success: `{"ok": True, "ticket_id": "T-0001"}`; refusal: `{"ok": False, "error": str}`. | R15–R17 |
| `store.list_tickets()` | None. | This Store's ticket dictionaries with `ticket_id`, `summary`, `category`, `priority`, and `order_id`. | R17–R18 |
| `store.list_refunds()` | None. | This Store's refund dictionaries with `refund_id`, `order_id`, `sku`, `reason`, and `amount`. | R14, R18 |

Data flow: `get_order` and refund methods normalize the order ID before looking up the order. `get_order` combines order item quantities/prices with product names/categories, calculates line totals, formats the structured phone according to R3, and masks note text using `mask_pii(text)`. `find_products` compares the case-insensitive query with product names and SKUs and caps its result at five.

`check_refund` validates delivery status, SKU membership, normalized reason, category/reason matrix, delivery-date limit, and prior refund state in plain Python, then calculates the item-line amount without delivery fees. `issue_refund` repeats these checks and mutates the Store's refund list or ID sequence only on success. `create_ticket` validates summary length, category, priority, and any supplied order ID before storing a ticket. All mutable ticket/refund state and counters belong to the individual Store instance.

## 5. Screens

None. Feature 1 is plain Python store and privacy behavior and adds no user interface.

## 6. Test plan

Each row below is a separate test for exactly one acceptance criterion. All tests are in `tests/test_store.py`, use supplied data (and only the explicitly synthetic R5 strings), and make no AI/model or network calls.

| Test name | Checks criterion | Test file | Expected outcome |
|---|---|---|---|
| `test_R1a_normalizes_supported_order_id_forms` | R1-a | `tests/test_store.py` | All accepted spellings normalize to `QB-1001`. |
| `test_R1b_rejects_unsupported_order_id_forms` | R1-b | `tests/test_store.py` | Unsupported forms return `None`. |
| `test_R2a_returns_complete_order_details` | R2-a | `tests/test_store.py` | `QB-1001` matches every specified field and both item line totals. |
| `test_R2b_unknown_order_returns_none` | R2-b | `tests/test_store.py` | Unknown order lookup returns `None`. |
| `test_R3a_masks_order_phone` | R3-a | `tests/test_store.py` | `QB-1001` phone is `0300-*****67`, not the full number. |
| `test_R4a_masks_personal_data_in_delivery_note` | R4-a | `tests/test_store.py` | `QB-1018` note returns with its phone replaced by `[PHONE]`. |
| `test_R5a_masks_all_required_pii_types_and_preserves_text` | R5-a | `tests/test_store.py` | Each PII type receives its specified label; surrounding text, order ID, and price remain unchanged. |
| `test_R6a_searches_products_case_insensitively_by_name_or_sku` | R6-a | `tests/test_store.py` | Name and SKU searches return the specified actual products, prices, categories, and stock values. |
| `test_R6b_caps_results_and_returns_empty_for_empty_query` | R6-b | `tests/test_store.py` | Search for `a` returns at most five products; empty query returns `[]`. |
| `test_R7a_refuses_refund_for_undelivered_order` | R7-a | `tests/test_store.py` | `QB-1005` is ineligible with amount 0 and no refund-state mutation. |
| `test_R7b_allows_delivered_order` | R7-b | `tests/test_store.py` | Delivered `QB-1001` is not rejected on status and is eligible for the permitted in-window request. |
| `test_R8a_matches_sku_case_insensitively_and_requires_order_membership` | R8-a | `tests/test_store.py` | Lowercase `F-102` matches; absent `E-401` is ineligible without state change. |
| `test_R9a_normalizes_permitted_reason_variants` | R9-a | `tests/test_store.py` | `Wrong item` is accepted as `wrong_item`. |
| `test_R9b_refuses_unlisted_reason_without_state_change` | R9-b | `tests/test_store.py` | An unlisted reason is ineligible with amount 0; no record or ID is added and item state is unchanged. |
| `test_R10a_accepts_allowed_reason_category_pairs` | R10-a | `tests/test_store.py` | Every `yes` combination in the R10 matrix is eligible for the specified records. |
| `test_R10b_refuses_disallowed_reason_category_pairs_without_state_change` | R10-b | `tests/test_store.py` | Every `no` combination is ineligible with amount 0 and no state change. |
| `test_R11a_fresh_day_1_is_within_limit` | R11-a | `tests/test_store.py` | Fresh `QB-1001` item on day 1 remains within its limit. |
| `test_R11b_fresh_day_2_is_too_late` | R11-b | `tests/test_store.py` | Fresh `QB-1002` item on day 2 is ineligible with amount 0 and no state change. |
| `test_R11c_other_category_day_7_is_within_limit` | R11-c | `tests/test_store.py` | Electronics `QB-1003` item on day 7 remains within its limit. |
| `test_R11d_other_category_day_8_is_too_late` | R11-d | `tests/test_store.py` | Household `QB-1004` item on day 8 is ineligible with amount 0 and no state change. |
| `test_R11e_fresh_day_0_is_within_limit` | R11-e | `tests/test_store.py` | Fresh `QB-1014` item on day 0 is eligible for 540. |
| `test_R11f_other_category_day_6_is_within_limit` | R11-f | `tests/test_store.py` | Electronics `QB-1013` item on day 6 is eligible for 8900. |
| `test_R12a_refund_excludes_delivery_fee` | R12-a | `tests/test_store.py` | `QB-1001`/`F-102` refund amount is 520, not including the 150 delivery fee. |
| `test_R13a_item_line_can_be_refunded_only_once` | R13-a | `tests/test_store.py` | Second eligibility check is ineligible with amount 0; no additional record/ID is created and refunded state remains unchanged. |
| `test_R14a_issue_refund_rechecks_rules_and_refusals_do_not_consume_ids` | R14-a | `tests/test_store.py` | Each direct invalid issue is refused with unchanged records/states; next valid refund gets `RF-0001` for 520. |
| `test_R14b_duplicate_issue_preserves_refund_state_and_sequence` | R14-b | `tests/test_store.py` | Duplicate is refused without another record/ID; valid next line gets `RF-0002`. |
| `test_R15a_creates_ticket_with_existing_order` | R15-a | `tests/test_store.py` | Ticket with the actual summary and order `QB-1013` is accepted. |
| `test_R15b_refuses_invalid_summary_or_unknown_order` | R15-b | `tests/test_store.py` | Empty/overlong summary and unknown order are refused. |
| `test_R15c_accepts_one_character_summary` | R15-c | `tests/test_store.py` | One-character summary is accepted. |
| `test_R15d_accepts_200_character_summary` | R15-d | `tests/test_store.py` | 200-character summary is accepted. |
| `test_R15e_rejects_empty_summary` | R15-e | `tests/test_store.py` | Zero-character summary is refused. |
| `test_R15f_rejects_201_character_summary` | R15-f | `tests/test_store.py` | 201-character summary is refused. |
| `test_R16a_validates_all_ticket_categories_and_priorities` | R16-a | `tests/test_store.py` | All listed categories/priorities are accepted; unlisted values are refused. |
| `test_R17a_ticket_ids_increment_within_store` | R17-a | `tests/test_store.py` | Two sequential tickets receive `T-0001` and `T-0002`. |
| `test_R18a_each_store_starts_with_empty_state` | R18-a | `tests/test_store.py` | Each new Store returns empty ticket and refund lists. |
| `test_R18b_stores_do_not_share_tickets_or_refunds` | R18-b | `tests/test_store.py` | Ticket/refund activity in one Store leaves another Store empty. |

## 7. Risks

- PII matching could mask unrelated order IDs, prices, or ordinary words; R5-a verifies both labels and exact preservation of unrelated text.
- Refund category or date mistakes could authorize an invalid refund; the matrix and day 0/1/2/6/7/8 tests exercise these boundaries.
- Failed or repeated issue attempts could mutate records or skip IDs; R13-a, R14-a, and R14-b assert refund records, IDs, and item state.
- Shared mutable state could leak tickets or refunds between stores; R18-a and R18-b exercise separate Store instances.
- Data files are supplied inputs and must remain unchanged; review the final diff to ensure only the planned application and test files are added or changed.