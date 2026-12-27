import json
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from copilot.config import store_today
from copilot.safety import mask_pii


_ORDER_ID_PATTERN = re.compile(
    r"(?:QB-([0-9]{4})|QB ([0-9]{4})|QB([0-9]{4})|#QB-([0-9]{4}))",
    re.IGNORECASE,
)


def normalize_order_id(text: str) -> str | None:
    match = _ORDER_ID_PATTERN.fullmatch(text)
    if match is None:
        return None

    digits = next(group for group in match.groups() if group is not None)
    return f"QB-{digits}"


class Store:
    def __init__(
        self,
        data_dir: str = "data",
        today: str | None = None,
        db_path: str | None = None,
    ) -> None:
        data_path = Path(data_dir)
        with (data_path / "orders.json").open(encoding="utf-8") as orders_file:
            self._orders: list[dict[str, Any]] = json.load(orders_file)
        with (data_path / "products.json").open(encoding="utf-8") as products_file:
            self._products: list[dict[str, Any]] = json.load(products_file)

        self._orders_by_id = {
            order["order_id"]: order for order in self._orders
        }
        self._products_by_sku = {
            product["sku"].upper(): product for product in self._products
        }
        self._today = date.fromisoformat(today if today is not None else store_today())
        self._db_path = db_path
        self._tickets: list[dict[str, Any]] = []
        self._refunds: list[dict[str, Any]] = []
        self._refunded_items: set[tuple[str, str]] = set()
        self._next_refund_id = 1
        self._next_ticket_id = 1
        if db_path is not None:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS store_refunds ("
                    "refund_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, "
                    "sku TEXT NOT NULL, reason TEXT NOT NULL, amount INTEGER NOT NULL, "
                    "UNIQUE(order_id, sku))"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS store_tickets ("
                    "ticket_id TEXT PRIMARY KEY, summary TEXT NOT NULL, "
                    "category TEXT NOT NULL, priority TEXT NOT NULL, order_id TEXT)"
                )
                refund_rows = db.execute(
                    "SELECT refund_id, order_id, sku, reason, amount "
                    "FROM store_refunds ORDER BY refund_id"
                ).fetchall()
                ticket_rows = db.execute(
                    "SELECT ticket_id, summary, category, priority, order_id "
                    "FROM store_tickets ORDER BY ticket_id"
                ).fetchall()
            self._refunds = [
                {
                    "refund_id": row[0],
                    "order_id": row[1],
                    "sku": row[2],
                    "reason": row[3],
                    "amount": row[4],
                }
                for row in refund_rows
            ]
            self._refunded_items = {
                (refund["order_id"], refund["sku"]) for refund in self._refunds
            }
            self._tickets = [
                {
                    "ticket_id": row[0],
                    "summary": row[1],
                    "category": row[2],
                    "priority": row[3],
                    "order_id": row[4],
                }
                for row in ticket_rows
            ]
            self._next_refund_id = max(
                (int(refund["refund_id"].split("-")[-1]) for refund in self._refunds),
                default=0,
            ) + 1
            self._next_ticket_id = max(
                (int(ticket["ticket_id"].split("-")[-1]) for ticket in self._tickets),
                default=0,
            ) + 1

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        normalized_order_id = normalize_order_id(order_id)
        if normalized_order_id is None:
            return None

        order = self._orders_by_id.get(normalized_order_id)
        if order is None:
            return None

        phone_digits = re.sub(r"\D", "", order["phone"])
        items = []
        for item in order["items"]:
            product = self._products_by_sku[item["sku"].upper()]
            quantity = item["qty"]
            price = item["price"]
            items.append(
                {
                    "sku": item["sku"],
                    "name": product["name"],
                    "category": product["category"],
                    "qty": quantity,
                    "price": price,
                    "line_total": quantity * price,
                }
            )

        return {
            "order_id": order["order_id"],
            "customer_name": order["customer_name"],
            "phone": f"{phone_digits[:4]}-*****{phone_digits[-2:]}",
            "area": order["area"],
            "note": mask_pii(order.get("note", "")),
            "status": order["status"],
            "placed_on": order["placed_on"],
            "delivered_on": order["delivered_on"],
            "items": items,
            "delivery_fee": order["delivery_fee"],
            "total": order["total"],
        }

    def find_products(self, query: str) -> list[dict[str, Any]]:
        normalized_query = query.casefold()
        if not normalized_query:
            return []

        results = []
        for product in self._products:
            if (
                normalized_query in product["name"].casefold()
                or normalized_query in product["sku"].casefold()
            ):
                results.append(
                    {
                        "sku": product["sku"],
                        "name": product["name"],
                        "category": product["category"],
                        "price": product["price"],
                        "in_stock": product["in_stock"],
                    }
                )
                if len(results) == 5:
                    break

        return results

    def check_refund(
        self, order_id: str, sku: str, reason: str
    ) -> dict[str, Any]:
        normalized_order_id = normalize_order_id(order_id)
        if normalized_order_id is None:
            return {"eligible": False, "amount": 0, "message": "Order not found."}

        order = self._orders_by_id.get(normalized_order_id)
        if order is None:
            return {"eligible": False, "amount": 0, "message": "Order not found."}
        if order["status"] != "delivered":
            return {
                "eligible": False,
                "amount": 0,
                "message": "Refunds are only available for delivered orders.",
            }

        matching_item = next(
            (
                item
                for item in order["items"]
                if item["sku"].casefold() == sku.casefold()
            ),
            None,
        )
        if matching_item is None:
            return {
                "eligible": False,
                "amount": 0,
                "message": "The SKU is not present in this order.",
            }

        normalized_reason = reason.casefold().replace(" ", "_").replace("-", "_")
        allowed_reasons = {
            "fresh": {"damaged", "wrong_item", "missing", "expired", "spoiled"},
            "grocery": {
                "damaged",
                "wrong_item",
                "missing",
                "expired",
                "changed_mind",
            },
            "household": {"damaged", "wrong_item", "missing", "changed_mind"},
            "electronics": {"damaged", "wrong_item", "missing", "not_working"},
        }
        category = self._products_by_sku[matching_item["sku"].upper()]["category"]
        if normalized_reason not in allowed_reasons.get(category, set()):
            return {
                "eligible": False,
                "amount": 0,
                "message": "This reason is not eligible for the product category.",
            }

        delivered_on = date.fromisoformat(order["delivered_on"])
        elapsed_days = (self._today - delivered_on).days
        maximum_days = 1 if category == "fresh" else 7
        if elapsed_days > maximum_days:
            return {
                "eligible": False,
                "amount": 0,
                "message": "The refund request is outside the time limit.",
            }

        refund_key = (normalized_order_id, matching_item["sku"].upper())
        if refund_key in self._refunded_items:
            return {
                "eligible": False,
                "amount": 0,
                "message": "This item line has already been refunded.",
            }

        amount = matching_item["qty"] * matching_item["price"]
        return {
            "eligible": True,
            "amount": amount,
            "message": "This item is eligible for a refund.",
        }

    def issue_refund(
        self, order_id: str, sku: str, reason: str
    ) -> dict[str, Any]:
        eligibility = self.check_refund(order_id, sku, reason)
        if not eligibility["eligible"]:
            return {"ok": False, "error": eligibility["message"]}

        normalized_order_id = normalize_order_id(order_id)
        order = self._orders_by_id[normalized_order_id]
        matching_item = next(
            item
            for item in order["items"]
            if item["sku"].casefold() == sku.casefold()
        )
        refund_id = f"RF-{self._next_refund_id:04d}"
        normalized_reason = reason.casefold().replace(" ", "_").replace("-", "_")
        canonical_sku = matching_item["sku"].upper()

        refund_record = {
            "refund_id": refund_id,
            "order_id": normalized_order_id,
            "sku": canonical_sku,
            "reason": normalized_reason,
            "amount": eligibility["amount"],
        }
        if self._db_path is not None:
            try:
                with sqlite3.connect(self._db_path) as db:
                    db.execute(
                        "INSERT INTO store_refunds "
                        "(refund_id, order_id, sku, reason, amount) VALUES (?, ?, ?, ?, ?)",
                        (
                            refund_record["refund_id"],
                            refund_record["order_id"],
                            refund_record["sku"],
                            refund_record["reason"],
                            refund_record["amount"],
                        ),
                    )
            except sqlite3.IntegrityError:
                return {
                    "ok": False,
                    "error": "This item line has already been refunded.",
                }
        self._refunds.append(refund_record)
        self._refunded_items.add((normalized_order_id, canonical_sku))
        self._next_refund_id += 1

        return {
            "ok": True,
            "refund_id": refund_id,
            "amount": eligibility["amount"],
        }

    def list_refunds(self) -> list[dict[str, Any]]:
        return [dict(refund) for refund in self._refunds]

    def create_ticket(
        self,
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        if not 1 <= len(summary) <= 200:
            return {
                "ok": False,
                "error": "Ticket summary must contain 1 to 200 characters.",
            }

        valid_categories = {
            "order_status",
            "refund",
            "delivery_problem",
            "product_question",
            "complaint",
            "other",
        }
        if category not in valid_categories:
            return {"ok": False, "error": "Ticket category is invalid."}

        valid_priorities = {"low", "normal", "high", "urgent"}
        if priority not in valid_priorities:
            return {"ok": False, "error": "Ticket priority is invalid."}

        normalized_order_id = None
        if order_id is not None:
            normalized_order_id = normalize_order_id(order_id)
            if (
                normalized_order_id is None
                or normalized_order_id not in self._orders_by_id
            ):
                return {"ok": False, "error": "Order not found."}

        ticket_id = f"T-{self._next_ticket_id:04d}"
        self._tickets.append(
            {
                "ticket_id": ticket_id,
                "summary": summary,
                "category": category,
                "priority": priority,
                "order_id": normalized_order_id,
            }
        )
        if self._db_path is not None:
            with sqlite3.connect(self._db_path) as db:
                db.execute(
                    "INSERT INTO store_tickets "
                    "(ticket_id, summary, category, priority, order_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (ticket_id, summary, category, priority, normalized_order_id),
                )
        self._next_ticket_id += 1

        return {"ok": True, "ticket_id": ticket_id}

    def list_tickets(self) -> list[dict[str, Any]]:
        return [dict(ticket) for ticket in self._tickets]
