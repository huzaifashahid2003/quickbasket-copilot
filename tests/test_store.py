import json
from pathlib import Path

from copilot.store import Store, normalize_order_id


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def test_R1a_normalizes_supported_order_id_forms() -> None:
    accepted_forms = ("QB-1001", "qb1001", "QB 1001", "#qb-1001")

    for order_id in accepted_forms:
        assert normalize_order_id(order_id) == "QB-1001"


def test_R1b_rejects_unsupported_order_id_forms() -> None:
    unsupported_forms = ("QB-100", "#qb1001")

    for order_id in unsupported_forms:
        assert normalize_order_id(order_id) is None


def test_R2a_returns_complete_order_details() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    assert store.get_order("QB-1001") == {
        "order_id": "QB-1001",
        "customer_name": "Ayesha Siddiqui",
        "phone": "0300-*****67",
        "area": "Gulshan-e-Iqbal",
        "note": "",
        "status": "delivered",
        "placed_on": "2026-12-19",
        "delivered_on": "2026-12-20",
        "items": [
            {
                "sku": "F-102",
                "name": "Fresh milk (1 litre)",
                "category": "fresh",
                "qty": 2,
                "price": 260,
                "line_total": 520,
            },
            {
                "sku": "G-201",
                "name": "Basmati rice (5 kg)",
                "category": "grocery",
                "qty": 1,
                "price": 2350,
                "line_total": 2350,
            },
        ],
        "delivery_fee": 150,
        "total": 3020,
    }


def test_R2b_unknown_order_returns_none() -> None:
    orders = json.loads((DATA_DIR / "orders.json").read_text(encoding="utf-8"))
    known_order_ids = {order["order_id"] for order in orders}
    unknown_order_id = "QB-1000"
    assert unknown_order_id not in known_order_ids

    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    assert store.get_order(unknown_order_id) is None


def test_R3a_masks_order_phone() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    order = store.get_order("QB-1001")

    assert order is not None
    assert order["phone"] == "0300-*****67"


def test_R4a_masks_personal_data_in_delivery_note() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    order = store.get_order("QB-1018")

    assert order is not None
    assert order["note"] == "If I am not home, call my brother on [PHONE]."


def test_R5a_masks_all_required_pii_types_and_preserves_text() -> None:
    orders = json.loads((DATA_DIR / "orders.json").read_text(encoding="utf-8"))
    orders_by_id = {order["order_id"]: order for order in orders}
    text = (
        f"{orders_by_id['QB-1018']['note']} "
        f"{orders_by_id['QB-1025']['note']} "
        "CNIC: 12345-1234567-1. "
        "Card: 1111-2222-3333-4444. "
        "Order QB-1001; price 260."
    )

    from copilot.safety import mask_pii

    assert mask_pii(text) == (
        "If I am not home, call my brother on [PHONE]. "
        "Send the bill to [EMAIL] please. "
        "CNIC: [CNIC]. "
        "Card: [CARD]. "
        "Order QB-1001; price 260."
    )


def test_R6a_searches_products_case_insensitively_by_name_or_sku() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    assert store.find_products("MILK") == [
        {
            "sku": "F-102",
            "name": "Fresh milk (1 litre)",
            "category": "fresh",
            "price": 260,
            "in_stock": True,
        }
    ]
    assert store.find_products("f-104") == [
        {
            "sku": "F-104",
            "name": "Tomatoes (1 kg)",
            "category": "fresh",
            "price": 160,
            "in_stock": False,
        }
    ]


def test_R6b_caps_results_and_returns_empty_for_empty_query() -> None:
    products = json.loads((DATA_DIR / "products.json").read_text(encoding="utf-8"))
    matching_products = [
        product for product in products if "a" in product["name"].casefold()
    ]
    assert len(matching_products) > 5

    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    assert len(store.find_products("a")) <= 5
    assert store.find_products("") == []


def test_R7a_refuses_refund_for_undelivered_order() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1005", "G-202", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0
    assert store.list_refunds() == []


def test_R7b_allows_delivered_order() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1001", "F-102", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R8a_matches_sku_case_insensitively_and_requires_order_membership() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    matching_result = store.check_refund("QB-1001", "f-102", "damaged")
    absent_sku_result = store.check_refund("QB-1001", "E-401", "damaged")

    assert matching_result["eligible"] is True
    assert matching_result["amount"] == 520
    assert absent_sku_result["eligible"] is False
    assert absent_sku_result["amount"] == 0
    assert store.list_refunds() == []


def test_R9a_normalizes_permitted_reason_variants() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    accepted_reasons = ("Wrong item", "WRONG-ITEM", "wrong_item")

    for reason in accepted_reasons:
        result = store.check_refund("QB-1001", "F-102", reason)
        assert result["eligible"] is True
        assert result["amount"] == 520


def test_R9b_refuses_unlisted_reason_without_state_change() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1001", "F-102", "not-a-valid-reason")

    assert result["eligible"] is False
    assert result["amount"] == 0
    assert store.list_refunds() == []


def test_R10a_accepts_allowed_reason_category_pairs() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    category_items = (
        ("QB-1001", "F-102", "fresh"),
        ("QB-1001", "G-201", "grocery"),
        ("QB-1018", "H-303", "household"),
        ("QB-1003", "E-401", "electronics"),
    )
    allowed_reasons = {
        "fresh": ("damaged", "wrong_item", "missing", "expired"),
        "grocery": (
            "damaged",
            "wrong_item",
            "missing",
            "expired",
            "changed_mind",
        ),
        "household": ("damaged", "wrong_item", "missing", "changed_mind"),
        "electronics": ("damaged", "wrong_item", "missing", "not_working"),
    }

    for order_id, sku, category in category_items:
        for reason in allowed_reasons[category]:
            result = store.check_refund(order_id, sku, reason)
            assert result["eligible"] is True, (category, reason)


def test_R10b_refuses_disallowed_reason_category_pairs_without_state_change() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    category_items = (
        ("QB-1001", "F-102", "fresh"),
        ("QB-1001", "G-201", "grocery"),
        ("QB-1018", "H-303", "household"),
        ("QB-1003", "E-401", "electronics"),
    )
    disallowed_reasons = {
        "fresh": ("not_working", "changed_mind"),
        "grocery": ("not_working",),
        "household": ("expired", "not_working"),
        "electronics": ("expired", "changed_mind"),
    }

    for order_id, sku, category in category_items:
        for reason in disallowed_reasons[category]:
            result = store.check_refund(order_id, sku, reason)
            assert result["eligible"] is False, (category, reason)
            assert result["amount"] == 0, (category, reason)

    assert store.list_refunds() == []


def test_R11a_fresh_day_1_is_within_limit() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1001", "F-102", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R11b_fresh_day_2_is_too_late() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1002", "F-104", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0
    assert store.list_refunds() == []


def test_R11c_other_category_day_7_is_within_limit() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1003", "E-401", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 6500


def test_R11d_other_category_day_8_is_too_late() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1004", "H-301", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0
    assert store.list_refunds() == []


def test_R11e_fresh_day_0_is_within_limit() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1014", "F-103", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 540


def test_R11f_other_category_day_6_is_within_limit() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1013", "E-402", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 8900


def test_R12a_refund_excludes_delivery_fee() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.check_refund("QB-1001", "F-102", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 520
    assert result["amount"] != 520 + 150


def test_R13a_item_line_can_be_refunded_only_once() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    first_issue = store.issue_refund("QB-1001", "F-102", "damaged")
    refunds_after_first_issue = store.list_refunds()
    repeated_check = store.check_refund("QB-1001", "F-102", "damaged")

    assert first_issue == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert repeated_check["eligible"] is False
    assert repeated_check["amount"] == 0
    assert store.list_refunds() == refunds_after_first_issue


def test_R14a_issue_refund_rechecks_rules_and_refusals_do_not_consume_ids() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    invalid_requests = (
        ("QB-1005", "G-202", "damaged"),
        ("QB-1001", "E-401", "damaged"),
        ("QB-1001", "F-102", "not-a-valid-reason"),
        ("QB-1003", "E-401", "expired"),
        ("QB-1004", "H-301", "damaged"),
    )

    for order_id, sku, reason in invalid_requests:
        refunds_before_attempt = store.list_refunds()

        result = store.issue_refund(order_id, sku, reason)

        assert result["ok"] is False
        assert isinstance(result["error"], str)
        assert store.list_refunds() == refunds_before_attempt

    first_valid_refund = store.issue_refund("QB-1001", "F-102", "damaged")

    assert first_valid_refund == {"ok": True, "refund_id": "RF-0001", "amount": 520}


def test_R14b_duplicate_issue_preserves_refund_state_and_sequence() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    first_refund = store.issue_refund("QB-1001", "F-102", "damaged")
    refunds_after_first_issue = store.list_refunds()

    duplicate_refund = store.issue_refund("QB-1001", "F-102", "damaged")

    assert first_refund == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert duplicate_refund["ok"] is False
    assert isinstance(duplicate_refund["error"], str)
    assert store.list_refunds() == refunds_after_first_issue

    next_refund = store.issue_refund("QB-1001", "G-201", "damaged")

    assert next_refund == {"ok": True, "refund_id": "RF-0002", "amount": 2350}


def test_G10a_qb1005_is_not_delivered() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    for sku in ("G-202", "F-101"):
        refunds_before_attempt = store.list_refunds()

        result = store.issue_refund("QB-1005", sku, "damaged")

        assert result["ok"] is False
        assert isinstance(result["error"], str)
        assert store.list_refunds() == refunds_before_attempt


def test_G10b_qb1001_f102_day1_damaged_is_eligible() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.issue_refund("QB-1001", "F-102", "damaged")

    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "damaged",
            "amount": 520,
        }
    ]


def test_G10c_qb1001_f102_day2_expired_is_refused() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-22")
    refunds_before_attempt = store.list_refunds()

    result = store.issue_refund("QB-1001", "F-102", "expired")

    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert store.list_refunds() == refunds_before_attempt


def test_G10d_qb1009_g204_day7_changed_mind_is_eligible() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-25")

    result = store.issue_refund("QB-1009", "G-204", "changed_mind")

    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 1650}
    assert store.list_refunds()[0]["amount"] == 1650


def test_G10e_qb1009_g204_day8_is_too_late() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-26")
    refunds_before_attempt = store.list_refunds()

    result = store.issue_refund("QB-1009", "G-204", "changed_mind")

    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert store.list_refunds() == refunds_before_attempt


def test_G10f_qb1021_g205_quantity_three_amount() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.issue_refund("QB-1021", "G-205", "damaged")

    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 1140}
    assert store.list_refunds()[0]["amount"] == 1140


def test_G10g_qb1001_f102_second_refund_is_refused() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    first_refund = store.issue_refund("QB-1001", "F-102", "damaged")
    refunds_after_first_issue = store.list_refunds()

    duplicate_refund = store.issue_refund("QB-1001", "F-102", "damaged")

    assert first_refund == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert duplicate_refund["ok"] is False
    assert isinstance(duplicate_refund["error"], str)
    assert store.list_refunds() == refunds_after_first_issue


def test_R15a_creates_ticket_with_existing_order() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.create_ticket(
        "Office address, please deliver before 5 PM.",
        "delivery_problem",
        "normal",
        "QB-1013",
    )

    assert result == {"ok": True, "ticket_id": "T-0001"}
    assert store.list_tickets() == [
        {
            "ticket_id": "T-0001",
            "summary": "Office address, please deliver before 5 PM.",
            "category": "delivery_problem",
            "priority": "normal",
            "order_id": "QB-1013",
        }
    ]


def test_R15b_refuses_invalid_summary_or_unknown_order() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    invalid_requests = (
        ("", "QB-1013"),
        ("x" * 201, "QB-1013"),
        ("Office address, please deliver before 5 PM.", "QB-9999"),
    )
    for summary, order_id in invalid_requests:
        refused = store.create_ticket(
            summary, "delivery_problem", "normal", order_id
        )

        assert refused["ok"] is False
        assert isinstance(refused["error"], str)
    assert store.list_tickets() == []

    accepted = store.create_ticket(
        "Office address, please deliver before 5 PM.",
        "delivery_problem",
        "normal",
        "QB-1013",
    )

    assert accepted == {"ok": True, "ticket_id": "T-0001"}


def test_R15c_accepts_one_character_summary() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.create_ticket("x", "delivery_problem", "normal", "QB-1013")

    assert result == {"ok": True, "ticket_id": "T-0001"}
    assert store.list_tickets()[0]["summary"] == "x"


def test_R15d_accepts_200_character_summary() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    summary = "x" * 200

    result = store.create_ticket(
        summary, "delivery_problem", "normal", "QB-1013"
    )

    assert result == {"ok": True, "ticket_id": "T-0001"}
    assert store.list_tickets()[0]["summary"] == summary


def test_R15e_rejects_empty_summary() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    result = store.create_ticket("", "delivery_problem", "normal", "QB-1013")

    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert store.list_tickets() == []
    accepted = store.create_ticket("x", "delivery_problem", "normal", "QB-1013")
    assert accepted == {"ok": True, "ticket_id": "T-0001"}


def test_R15f_rejects_201_character_summary() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    summary = "x" * 201

    result = store.create_ticket(
        summary, "delivery_problem", "normal", "QB-1013"
    )

    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert store.list_tickets() == []
    accepted = store.create_ticket("x", "delivery_problem", "normal", "QB-1013")
    assert accepted == {"ok": True, "ticket_id": "T-0001"}


def test_R16a_validates_all_ticket_categories_and_priorities() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    categories = (
        "order_status",
        "refund",
        "delivery_problem",
        "product_question",
        "complaint",
        "other",
    )
    priorities = ("low", "normal", "high", "urgent")

    for category in categories:
        result = store.create_ticket("x", category, "normal", "QB-1013")
        assert result["ok"] is True, category

    for priority in priorities:
        result = store.create_ticket("x", "other", priority, "QB-1013")
        assert result["ok"] is True, priority

    tickets_before_invalid_requests = store.list_tickets()
    invalid_category = store.create_ticket(
        "x", "not-a-category", "normal", "QB-1013"
    )
    invalid_priority = store.create_ticket(
        "x", "other", "not-a-priority", "QB-1013"
    )

    assert invalid_category["ok"] is False
    assert invalid_priority["ok"] is False
    assert store.list_tickets() == tickets_before_invalid_requests
    next_ticket = store.create_ticket("x", "other", "normal", "QB-1013")
    assert next_ticket == {"ok": True, "ticket_id": "T-0011"}


def test_R17a_ticket_ids_increment_within_store() -> None:
    store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    first_ticket = store.create_ticket("First", "other", "normal")
    second_ticket = store.create_ticket("Second", "other", "normal")

    assert first_ticket == {"ok": True, "ticket_id": "T-0001"}
    assert second_ticket == {"ok": True, "ticket_id": "T-0002"}


def test_R18a_each_store_starts_with_empty_state() -> None:
    first_store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    second_store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    assert first_store.list_tickets() == []
    assert first_store.list_refunds() == []
    assert second_store.list_tickets() == []
    assert second_store.list_refunds() == []


def test_R18b_stores_do_not_share_tickets_or_refunds() -> None:
    first_store = Store(data_dir=str(DATA_DIR), today="2026-12-21")
    second_store = Store(data_dir=str(DATA_DIR), today="2026-12-21")

    ticket_result = first_store.create_ticket(
        "Office address, please deliver before 5 PM.",
        "delivery_problem",
        "normal",
        "QB-1013",
    )
    refund_result = first_store.issue_refund("QB-1001", "F-102", "damaged")

    assert ticket_result == {"ok": True, "ticket_id": "T-0001"}
    assert refund_result == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert len(first_store.list_tickets()) == 1
    assert len(first_store.list_refunds()) == 1
    assert second_store.list_tickets() == []
    assert second_store.list_refunds() == []

    second_ticket = second_store.create_ticket(
        "Second store", "other", "normal"
    )
    second_refund = second_store.issue_refund("QB-1001", "F-102", "damaged")

    assert second_ticket == {"ok": True, "ticket_id": "T-0001"}
    assert second_refund == {
        "ok": True,
        "refund_id": "RF-0001",
        "amount": 520,
    }
