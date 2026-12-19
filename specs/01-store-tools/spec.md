# Spec: Store tools and privacy

- Feature: 01 Store tools and privacy
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
QuickBasket support staff need consistent access to order and product information while keeping customer personal data private.
They also need refund eligibility enforced consistently and support tickets that remain separate between store sessions.

## 2. User stories
- As a support staff member, I want to find an order from the ID format a customer provides, so that I can answer using the correct order details.
- As a support staff member, I want personal data masked and refund rules applied consistently, so that customer privacy and store policy are protected.
- As a support staff member, I want to search products and create support tickets, so that I can help customers when a direct answer is not enough.

## 3. Rules
- R1: Accept the canonical order ID form `QB-1001` case-insensitively, the same four letters/digits without a separator (such as `qb1001`), with a space in place of the hyphen (such as `QB 1001`), and the canonical hyphenated form with a leading `#` (such as `#qb-1001`). Normalize accepted IDs to uppercase `QB-` plus four digits and reject other formats.
- R2: A found order returns its order ID, customer name, masked phone, area, delivery note, status, placed and delivered dates, items with SKU/name/category/quantity/unit price/line total, delivery fee, and total. An unknown order returns no order.
- R3: Never expose a full phone number. Show its first four and last two digits in the format `0300-*****67`.
- R4: Before a delivery note is shown, mask any personal data in it according to R5.
- R5: Replace Pakistani phone numbers with `[PHONE]`, CNICs with `[CNIC]`, email addresses with `[EMAIL]`, and 16-digit card numbers with `[CARD]`. Preserve all unrelated text, order IDs, and prices exactly.
- R6: Search products by a case-insensitive substring of product name or SKU. Return no more than five products, including SKU, name, category, price, and stock status. An empty query returns no products.
- R7: Refunds are eligible only for orders whose status is `delivered`.
- R8: The requested SKU must be present in that order; SKU matching is case-insensitive.
- R9: Accept only `damaged`, `wrong_item`, `missing`, `expired`, `not_working`, and `changed_mind`. Matching is case-insensitive, and spaces or dashes may replace underscores.
- R10: Refund reason eligibility depends on the product category:

  | Reason | fresh | grocery | household | electronics |
  |---|---|---|---|---|
  | `damaged`, `wrong_item`, `missing` | yes | yes | yes | yes |
  | `expired` | yes | yes | no | no |
  | `not_working` | no | no | no | yes |
  | `changed_mind` | no | yes | yes | no |

- R11: Count elapsed days from delivery, with delivery day as day 0. Fresh items have a one-day limit; all other categories have a seven-day limit. Day 1 for fresh and day 7 for other categories are within the limit; day 2 for fresh and day 8 for other categories are too late.
- R12: The refund amount is the item's quantity multiplied by its unit price. The delivery fee is never included.
- R13: An item line may be refunded only once.
- R14: Issuing a refund independently rechecks the refund rules. Successful refund IDs start at `RF-0001` and increase sequentially within a store; a refused attempt does not consume an ID.
- R15: A ticket summary must contain 1–200 characters. A ticket has a category and priority, and may have an order ID; if supplied, that order must exist.
- R16: Ticket categories are `order_status`, `refund`, `delivery_problem`, `product_question`, `complaint`, or `other`. Priorities are `low`, `normal`, `high`, or `urgent`.
- R17: Ticket IDs start at `T-0001` and increase sequentially within a store.
- R18: Every store starts with no tickets or refunds and keeps its tickets and refunds separate from every other store.

## 4. Acceptance criteria
- R1-a: Given the actual order ID `QB-1001`, when the input is `qb1001`, `QB 1001`, or `#qb-1001`, then each accepted form normalizes to `QB-1001`.
- R1-b: Given an input outside the four forms listed in R1, including one with a wrong digit count or a leading `#` in any other form, when it is normalized, then the result is `None`.
- R2-a: Given the actual order `QB-1001`, when it is looked up, then the result contains `order_id=QB-1001`, `customer_name=Ayesha Siddiqui`, `phone=0300-*****67`, `area=Gulshan-e-Iqbal`, `note=""`, `status=delivered`, `placed_on=2026-12-19`, `delivered_on=2026-12-20`, `delivery_fee=150`, and `total=3020`; its items are `F-102`, `Fresh milk (1 litre)`, `fresh`, quantity 2, price 260, line total 520, and `G-201`, `Basmati rice (5 kg)`, `grocery`, quantity 1, price 2350, line total 2350.
- R2-b: Given an order ID that is not present in the supplied orders, when the order is looked up, then no order is returned.
- R3-a: Given the phone on actual order `QB-1001`, when the order is returned, then the displayed phone is `0300-*****67` and not the full number.
- R4-a: Given actual order `QB-1018` with delivery note `If I am not home, call my brother on 0333-7654321.`, when the order is returned, then its note is `If I am not home, call my brother on [PHONE].`.
- R5-a: Given the actual email in order `QB-1025` and phone in `QB-1018`, plus the synthetic CNIC test string `12345-1234567-1` (the rule's example, not present in the order data) and synthetic card test string `1111-2222-3333-4444` (not present in the order data), when personal data is masked, then the phone, CNIC, email, and card value are replaced by `[PHONE]`, `[CNIC]`, `[EMAIL]`, and `[CARD]` respectively; the surrounding words and `QB-1001`/price `260` remain unchanged.
- R6-a: Given the supplied products, when searching for `milk`, then the result includes `F-102`, `Fresh milk (1 litre)`, category `fresh`, price `260`, and `in_stock=true`; searching for `F-104` returns `Tomatoes (1 kg)` at price `160` with `in_stock=false`.
- R6-b: Given the supplied products, when searching for `a` (which matches more than five product names), then no more than five products are returned; an empty query returns an empty list.
- R7-a: Given actual order `QB-1005` with status `out_for_delivery` and item `G-202`, when a `damaged` refund is checked, then it is ineligible and the amount is 0; no refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R7-b: Given actual delivered order `QB-1001` and its item `F-102`, when a permitted reason is checked within its time limit, then the order's delivered status does not block eligibility.
- R8-a: Given actual order `QB-1001`, when `F-102` is requested in lowercase, then it matches the order item; when `E-401` is requested, then it is ineligible because that SKU is not in this order, no refund record is created, no refund ID is consumed, and no order item is marked refunded.
- R9-a: Given actual order `QB-1001` and item `F-102`, when the reason `Wrong item` is checked, then it is recognized as `wrong_item`; capitalization and a space or dash in place of an underscore do not cause refusal.
- R9-b: Given an otherwise eligible order item and a reason outside the six listed in R9, when the reason is checked, then the refund is refused with amount 0; no refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R10-a: Given delivered, in-window items `F-102`/fresh in `QB-1001`, `G-201`/grocery in `QB-1001`, `H-303`/household in `QB-1018`, and `E-401`/electronics in `QB-1003`, when each allowed reason/category pair in the R10 matrix is checked, then each `yes` pair is eligible.
- R10-b: Given those same item/category examples, when each disallowed reason/category pair in the R10 matrix is checked, then each `no` pair is ineligible and has amount 0; no refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R11-a (fresh day 1): Given actual `QB-1001` item `F-102` delivered on `2026-12-20` and the store date `2026-12-21`, when a permitted reason is checked, then the item is on day 1 and remains within the fresh-item limit.
- R11-b (fresh day 2): Given actual `QB-1002` item `F-104` delivered on `2026-12-19` and the store date `2026-12-21`, when a permitted reason is checked, then the item is on day 2 and is too late for the fresh-item limit; no refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R11-c (other category day 7): Given actual `QB-1003` item `E-401` delivered on `2026-12-14` and the store date `2026-12-21`, when a permitted reason is checked, then the item is on day 7 and remains within the seven-day limit.
- R11-d (other category day 8): Given actual `QB-1004` item `H-301` delivered on `2026-12-13` and the store date `2026-12-21`, when a permitted reason is checked, then the item is on day 8 and is too late for the seven-day limit; no refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R11-e (fresh day 0): Given actual `QB-1014` item `F-103` delivered on `2026-12-21` and the store date `2026-12-21`, when a `damaged` refund is checked, then the fresh item is on day 0, is eligible, and has amount 540.
- R11-f (other category day 6): Given actual `QB-1013` item `E-402` delivered on `2026-12-15` and the store date `2026-12-21`, when a `damaged` refund is checked, then the electronics item is on day 6, is eligible, and has amount 8900.
- R12-a: Given actual order `QB-1001`, where `F-102` has quantity 2 and unit price 260 and the delivery fee is 150, when the eligible item refund amount is calculated, then the amount is 520 and excludes the 150 delivery fee.
- R13-a: Given a fresh store and actual order `QB-1001`, when `F-102` is successfully refunded once and then its eligibility is checked again, then the item line is ineligible with amount 0; no additional refund record is created, no refund ID is consumed, and the item's refunded state remains unchanged.
- R14-a: Given a new store, when direct refund attempts (without a preceding eligibility check) are made for actual `QB-1005`/`G-202` while undelivered using `damaged` (valid for grocery), `QB-1001`/`E-401` where the SKU is absent using `damaged` (valid for electronics), `QB-1001`/`F-102` with a reason outside the allowed list, `QB-1003`/`E-401` with `expired`, and `QB-1004`/`H-301` on `2026-12-21` using `damaged` (valid for household), then each attempt is refused, creates no refund record, consumes no refund ID, and leaves all existing item-line refunded states unchanged; the absent SKU creates no item line. The next valid `QB-1001`/`F-102` `damaged` refund receives `RF-0001` for 520.
- R14-b: Given a separate store where `QB-1001`/`F-102` has already been refunded successfully, when a direct second issue attempt is made for that same line, then it is refused, creates no additional refund record, consumes no additional ID, and leaves the item's refunded state unchanged; the next valid `QB-1001`/`G-201` `damaged` refund receives `RF-0002`.
- R15-a: Given actual order `QB-1013` and its actual delivery note text `Office address, please deliver before 5 PM.`, when a ticket is created with that summary, category `delivery_problem`, priority `normal`, and order ID `QB-1013`, then it is accepted.
- R15-b: Given a summary with zero characters, a summary with more than 200 characters, or an order ID not present in the supplied orders, when a ticket is created, then it is refused.
- R15-c: Given an actual order `QB-1013` and a synthetic summary containing exactly one character, when a ticket is created with category `delivery_problem`, priority `normal`, and order ID `QB-1013`, then the ticket is accepted.
- R15-d: Given an actual order `QB-1013` and a synthetic summary containing exactly 200 characters, when a ticket is created with category `delivery_problem`, priority `normal`, and order ID `QB-1013`, then the ticket is accepted.
- R15-e: Given an actual order `QB-1013` and an empty summary containing zero characters, when a ticket is created with category `delivery_problem`, priority `normal`, and order ID `QB-1013`, then the ticket is rejected.
- R15-f: Given an actual order `QB-1013` and a synthetic summary containing exactly 201 characters, when a ticket is created with category `delivery_problem`, priority `normal`, and order ID `QB-1013`, then the ticket is rejected.
- R16-a: Given ticket requests using each category and priority listed in R16, when each ticket is validated, then all six listed categories and all four listed priorities are accepted; a category or priority outside its respective list is refused.
- R17-a: Given a new store with no tickets, when two valid tickets are created in sequence, then their IDs are `T-0001` and `T-0002`, respectively.
- R18-a: Given two new stores, when each is inspected before any activity, then each has an empty ticket list and an empty refund list.
- R18-b: Given two new stores, when a ticket and an eligible refund are created in the first store, then the second store still has no tickets or refunds.

## 5. Edge cases
- Order ID input with an unsupported shape is rejected rather than partially normalized.
- A delivery note containing phone or email data is masked before it is returned; unrelated note wording remains unchanged.
- Empty product searches return no results, and searches with more than five matches remain capped at five.
- Refund checks return an amount of 0 when any eligibility rule fails.
- A refused refund attempt does not advance the next refund ID.
- Ticket summaries of 1 and 200 characters are within the stated limits; zero and more than 200 characters are outside them.
- An omitted ticket order ID is allowed; a supplied order ID must identify an existing order.

## 6. Not included
- Sending money to a real payment system or making real payments.
- Persisting tickets or refunds after the program closes.
- Connecting to SMS or WhatsApp.
- Support chat behavior, logging, and AI guardrails.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Are refund time limits inclusive, and is delivery day day 0? | Yes. Delivery day is day 0; day 7 is within the non-fresh limit and day 8 is too late. |
| Is the fresh-item limit inclusive? | The limit is one day from delivery, with delivery day as day 0; therefore day 1 is within the limit and day 2 is too late. |
| Are any Feature 1 requirements unresolved? | No. R1–R18 and the required date boundaries are sufficiently specified. |

## 8. Change log
- v1 (2026-12-18): first version, checked against CLIENT-BRIEF.md, TECH-REQUIREMENTS.md, and supplied order records.
