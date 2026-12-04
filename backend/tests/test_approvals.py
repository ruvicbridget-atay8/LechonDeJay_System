import sys
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch

import pytest
import mysql.connector
from flask import Flask

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.routes.approvals import approvals_bp
from app.services import approval_service
from app.services.approval_service import ApprovalError


class FakeCursor:
    def __init__(self, rows=(), all_rows=(), lastrowid=51):
        self.rows = iter(rows)
        self.all_rows = iter(all_rows)
        self.lastrowid = lastrowid
        self.executed = []

    def execute(self, query, params=None):
        self.executed.append((query, params))
        if query.lstrip().startswith("INSERT INTO approval_requests"):
            self.lastrowid += 1

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return next(self.all_rows, [])

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.rolled_back = False

    def start_transaction(self):
        pass

    def cursor(self, **_kwargs):
        return self.fake_cursor

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="approval-tests-only")
    app.register_blueprint(approvals_bp)
    return app.test_client()


def logged_in(client, role="Cashier", user_id=2):
    with client.session_transaction() as session:
        session["user_id"] = user_id
    return patch(
        "app.services.auth_service._get_account",
        return_value={
            "user_id": user_id,
            "username": "testuser",
            "full_name": "Test User",
            "role": role,
            "account_status": "Active",
        },
    )


def use_cursor(monkeypatch, cursor):
    monkeypatch.setattr(
        approval_service, "_connection_call", lambda callback: callback(cursor)
    )


def test_cashier_submits_a_line_void_request(client):
    payload = {
        "transaction_id": 11,
        "line_no": 3,
        "requested_quantity": 1,
        "request_type": "Void",
        "reason": "Customer cancelled item",
    }
    with logged_in(client), patch(
        "app.routes.approvals.create_request",
        return_value={"request_id": 6, "line_no": 3, "status": "Pending"},
    ) as service:
        response = client.post("/approvals/requests", json=payload)

    assert response.status_code == 201
    assert response.json["data"]["line_no"] == 3
    service.assert_called_once_with(
        11, 2, "Void", "Customer cancelled item", line_no=3,
        requested_quantity=1,
    )


def test_cashier_whole_order_void_creates_one_order_scoped_request(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            None,
        ],
        all_rows=[[{"line_no": 2}, {"line_no": 4}]],
    )
    use_cursor(monkeypatch, cursor)

    result = approval_service.create_request(11, 2, "Void", "Cancel order")

    assert result["scope"] == "Order"
    assert result["line_no"] is None
    assert result["status"] == "Pending"
    request_inserts = [
        params
        for query, params in cursor.executed
        if query.lstrip().startswith("INSERT INTO approval_requests")
    ]
    assert len(request_inserts) == 1
    assert request_inserts[0][2] is None


def test_cashier_line_item_void_request_is_scoped_to_that_item(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            {
                "line_status": "Active",
                "quantity": "3.00",
                "voided_quantity": "0.00",
            },
            None,
        ]
    )
    use_cursor(monkeypatch, cursor)

    result = approval_service.create_request(
        11, 2, "Void", "Remove side", line_no=4
    )

    assert result["scope"] == "Line Item"
    assert result["line_no"] == 4
    insert = next(
        params
        for query, params in cursor.executed
        if query.lstrip().startswith("INSERT INTO approval_requests")
    )
    assert insert[2] == 4
    assert insert[3] == Decimal("3.00")


def test_cashier_can_request_a_partial_line_quantity(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            {
                "line_status": "Active",
                "quantity": "3.00",
                "voided_quantity": "0.50",
            },
            None,
        ]
    )
    use_cursor(monkeypatch, cursor)

    result = approval_service.create_request(
        11,
        2,
        "Void",
        "Remove one portion",
        line_no=4,
        requested_quantity="1.25",
    )

    insert = next(
        params
        for query, params in cursor.executed
        if query.lstrip().startswith("INSERT INTO approval_requests")
    )
    assert result["requested_quantity"] == "1.25"
    assert insert[3] == Decimal("1.25")


def test_cashier_cannot_request_more_than_the_remaining_quantity(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            {
                "line_status": "Active",
                "quantity": "2.00",
                "voided_quantity": "0.50",
            },
        ]
    )
    use_cursor(monkeypatch, cursor)

    with pytest.raises(ApprovalError, match="exceeds the quantity remaining") as error:
        approval_service.create_request(
            11,
            2,
            "Void",
            "Remove too much",
            line_no=4,
            requested_quantity="2.00",
        )

    assert error.value.status == 409
    assert not any(
        query.lstrip().startswith("INSERT INTO approval_requests")
        for query, _ in cursor.executed
    )


def test_cashier_cannot_duplicate_a_pending_line_void_request(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            {
                "line_status": "Active",
                "quantity": "3.00",
                "voided_quantity": "0.00",
            },
            {"request_id": 6},
        ]
    )
    use_cursor(monkeypatch, cursor)

    with pytest.raises(ApprovalError, match="already pending") as error:
        approval_service.create_request(
            11, 2, "Void", "Remove side", line_no=4
        )

    assert error.value.status == 409
    duplicate_check = next(
        (query, params)
        for query, params in cursor.executed
        if "AND (line_no IS NULL OR line_no=%s)" in query
    )
    assert duplicate_check[1] == (11, 4)
    assert not any(
        query.lstrip().startswith("INSERT INTO approval_requests")
        for query, _ in cursor.executed
    )


def test_cashier_cannot_request_an_already_voided_line(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            {"line_status": "Voided"},
        ]
    )
    use_cursor(monkeypatch, cursor)

    with pytest.raises(ApprovalError, match="Only Active line items") as error:
        approval_service.create_request(
            11, 2, "Void", "Remove side", line_no=4
        )

    assert error.value.status == 409
    assert not any(
        query.lstrip().startswith("INSERT INTO approval_requests")
        for query, _ in cursor.executed
    )


def test_cashier_refund_request_remains_transaction_scoped(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Cashier", "account_status": "Active"},
            {"status": "Completed", "processed_by_user_id": 2},
            None,
        ]
    )
    use_cursor(monkeypatch, cursor)

    result = approval_service.create_request(11, 2, "Refund", "Refund order")

    assert result["status"] == "Pending"
    insert = next(
        params
        for query, params in cursor.executed
        if query.lstrip().startswith("INSERT INTO approval_requests")
    )
    assert insert[2] is None


def test_admin_pending_request_list_includes_selected_line_context(monkeypatch):
    cursor = FakeCursor(
        rows=[{"role": "Admin", "account_status": "Active"}],
        all_rows=[[
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": 3,
                "product_name": "Curly Fries Platter",
                "quantity": "1.00",
                "voided_total": "0.00",
            }
        ]],
    )
    use_cursor(monkeypatch, cursor)

    requests = approval_service.list_requests(1, "Pending")

    assert requests[0]["product_name"] == "Curly Fries Platter"
    assert requests[0]["line_no"] == 3
    query = cursor.executed[1][0]
    assert "t.voided_total" in query
    assert "line_item.line_status" in query
    assert "line_item.void_reason" in query
    assert "ar.requested_quantity" in query


def test_admin_approval_voids_and_reverses_only_the_requested_line_item(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {
                "status": "Completed",
                "total_due": "546.30",
                "subtotal": "607.00",
                "discount_amount": "60.70",
                "voided_total": "0.00",
            },
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": 3,
                "request_type": "Void",
                "reason": "Customer cancelled item",
                "status": "Pending",
                "requested_quantity": "1.00",
            },
            {
                "product_id": 15,
                "quantity": "2.00",
                "voided_quantity": "0.00",
                "voided_amount": "0.00",
                "line_total": "358.00",
                "line_status": "Active",
            },
            {"active_addons": 0},
            {
                "subtotal": "607.00",
                "discount_amount": "60.70",
                "total_due": "546.30",
                "voided_total": "0.00",
            },
        ]
    )
    movements = []
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *args, **kwargs: movements.append((args, kwargs)),
    )

    result = approval_service.decide_request(52, 1, "Approve")

    assert result == {
        "request_id": 52,
        "status": "Approved",
        "transaction_id": 11,
        "line_no": 3,
        "scope": "Line Item",
        "approved_amount": "161.10",
    }
    line_update = next(
        (query, params)
        for query, params in cursor.executed
        if query.lstrip().startswith("UPDATE transaction_items")
    )
    assert line_update[1] == (
        Decimal("1.00"),
        Decimal("161.10"),
        "Active",
        None,
        None,
        11,
        3,
    )
    assert movements[0][0][1:] == (
        15,
        1,
        "Stock In",
        Decimal("1.00"),
        "Void Reversal",
    )
    assert movements[0][1] == {
        "transaction_id": 11,
        "line_no": 3,
        "approval_request_id": 52,
    }


def test_admin_reject_does_not_change_item_or_stock(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {
                "status": "Completed",
                "total_due": "607.00",
                "voided_total": "0.00",
            },
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": 3,
                "request_type": "Void",
                "reason": "Customer cancelled item",
                "status": "Pending",
            },
        ]
    )
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *_args, **_kwargs: pytest.fail("Rejected requests must not reverse stock"),
    )

    result = approval_service.decide_request(52, 1, "Cancel")

    assert result["status"] == "Cancelled"
    assert not any(
        query.lstrip().startswith("UPDATE transaction_items")
        for query, _ in cursor.executed
    )


def test_admin_cannot_approve_a_line_that_is_already_voided(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {"status": "Completed"},
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": 3,
                "request_type": "Void",
                "reason": "Customer cancelled item",
                "status": "Pending",
            },
            {"product_id": 15, "quantity": "2.00", "line_status": "Voided"},
        ]
    )
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *_args, **_kwargs: pytest.fail(
            "An already-voided item must not be restored twice"
        ),
    )

    with pytest.raises(ApprovalError, match="Only Active line items") as error:
        approval_service.decide_request(52, 1, "Approve")

    assert error.value.status == 409
    assert not any(
        query.lstrip().startswith("UPDATE transaction_items")
        for query, _ in cursor.executed
    )


def test_admin_refund_remains_transaction_scoped_without_stock_changes(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {
                "status": "Completed",
                "total_due": "607.00",
                "voided_total": "0.00",
            },
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": None,
                "request_type": "Refund",
                "reason": "Customer refund",
                "status": "Pending",
            },
        ]
    )
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *_args, **_kwargs: pytest.fail(
            "A refund must not restore inventory automatically"
        ),
    )

    result = approval_service.decide_request(52, 1, "Approve")

    assert result["status"] == "Approved"
    assert result["scope"] == "Order"
    transaction_update = next(
        (query, params)
        for query, params in cursor.executed
        if query.lstrip().startswith("UPDATE transactions")
    )
    assert "status='Refunded'" in transaction_update[0]
    assert transaction_update[1] == ("Customer refund", 1, 11)
    assert not any(
        query.lstrip().startswith("UPDATE transaction_items")
        for query, _ in cursor.executed
    )


def test_admin_rejects_whole_order_void_without_voiding_item_lines(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {"status": "Completed"},
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": None,
                "request_type": "Void",
                "reason": "Cancel order",
                "status": "Pending",
            },
        ]
    )
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *_args, **_kwargs: pytest.fail("Rejected order must not reverse stock"),
    )

    result = approval_service.decide_request(52, 1, "Cancel")

    assert result["status"] == "Cancelled"
    assert result["scope"] == "Order"
    assert not any(
        query.lstrip().startswith("UPDATE transaction_items")
        for query, _ in cursor.executed
    )


def test_main_line_item_cannot_be_approved_before_active_addons(monkeypatch):
    cursor = FakeCursor(
        rows=[
            {"role": "Admin", "account_status": "Active"},
            {"transaction_id": 11},
            {"status": "Completed"},
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": 1,
                "request_type": "Void",
                "reason": "Cancel order",
                "status": "Pending",
            },
            {
                "product_id": 15,
                "quantity": "2.00",
                "voided_quantity": "0.00",
                "voided_amount": "0.00",
                "line_total": "200.00",
                "line_status": "Active",
            },
            {"active_addons": 1},
        ]
    )
    use_cursor(monkeypatch, cursor)

    with pytest.raises(ApprovalError, match="add-on line items") as error:
        approval_service.decide_request(52, 1, "Approve")

    assert error.value.status == 409
    assert not any(
        query.lstrip().startswith("UPDATE transaction_items")
        for query, _ in cursor.executed
    )


def test_trigger_errors_are_translated_to_approval_errors(monkeypatch):
    connection = FakeConnection(FakeCursor())
    monkeypatch.setattr(approval_service, "get_connection", lambda: connection)

    def fail_with_trigger_error(_cursor):
        raise mysql.connector.Error(
            msg="Whole-order voids must be processed through an approved void request.",
            errno=1644,
        )

    with pytest.raises(ApprovalError, match="Whole-order voids must be processed"):
        approval_service._connection_call(fail_with_trigger_error)

    assert connection.rolled_back


def test_admin_direct_void_approves_one_order_request_and_voids_each_item(monkeypatch):
    admin = {"role": "Admin", "account_status": "Active"}
    cursor = FakeCursor(
        rows=[
            admin,
            {"status": "Completed"},
            None,
            admin,
            {"transaction_id": 11},
            {
                "status": "Completed",
                "total_due": "500.00",
                "subtotal": "500.00",
                "discount_amount": "0.00",
                "voided_total": "0.00",
            },
            {
                "request_id": 52,
                "transaction_id": 11,
                "line_no": None,
                "request_type": "Void",
                "reason": "Cancel order",
                "status": "Pending",
            },
            {
                "product_id": 15,
                "quantity": "1.00",
                "voided_quantity": "0.00",
                "voided_amount": "0.00",
                "line_total": "300.00",
                "line_status": "Active",
            },
            {"active_addons": 0},
            {"active_other_lines": 1},
            {
                "subtotal": "500.00",
                "discount_amount": "0.00",
                "total_due": "500.00",
                "voided_total": "0.00",
            },
            {"total_due": "500.00", "voided_total": "300.00"},
            {
                "product_id": 16,
                "quantity": "1.00",
                "voided_quantity": "0.00",
                "voided_amount": "0.00",
                "line_total": "200.00",
                "line_status": "Active",
            },
            {"active_addons": 0},
            {
                "subtotal": "500.00",
                "discount_amount": "0.00",
                "total_due": "500.00",
                "voided_total": "300.00",
            },
        ],
        all_rows=[[{"line_no": 2}, {"line_no": 1}]],
    )
    movements = []
    use_cursor(monkeypatch, cursor)
    monkeypatch.setattr(
        approval_service,
        "insert_movement",
        lambda *args, **kwargs: movements.append((args, kwargs)),
    )

    result = approval_service.direct_void_refund(11, 1, "Void", "Cancel order")

    assert result["transaction"]["status"] == "Voided"
    assert result["request"]["scope"] == "Order"
    assert result["request"]["line_no"] is None
    assert len(movements) == 2


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            {"transaction_id": 11, "request_type": "Exchange", "reason": "Test"},
            "request_type must be Void or Refund.",
        ),
        (
            {"transaction_id": 11, "request_type": "Void"},
            "A reason of 1-255 characters is required.",
        ),
        (
            {"transaction_id": "11", "request_type": "Void", "reason": "Test"},
            "transaction_id must be a positive integer.",
        ),
    ],
)
def test_admin_direct_void_refund_validates_payload(client, payload, message):
    with logged_in(client, "Admin", 1), patch(
        "app.services.approval_service._connection_call",
        side_effect=AssertionError("Invalid input must not start a transaction."),
    ):
        response = client.post("/approvals/direct", json=payload)

    assert response.status_code == 400
    assert response.json == {"success": False, "message": message}


@pytest.mark.parametrize(
    "decision,endpoint,expected_status",
    [("Approve", "approve", "Approved"), ("Cancel", "cancel", "Cancelled")],
)
def test_admin_reviews_request(client, decision, endpoint, expected_status):
    result = {"request_id": 6, "status": expected_status, "transaction_id": 11}
    with logged_in(client, "Admin", 1), patch(
        "app.routes.approvals.decide_request", return_value=result
    ) as service:
        response = client.post(f"/approvals/requests/6/{endpoint}")
    assert response.status_code == 200
    assert response.json == {"success": True, "data": result}
    service.assert_called_once_with(6, 1, decision)


def test_cashier_cannot_use_admin_endpoints(client):
    with logged_in(client, "Cashier", 2):
        for method, url in (
            ("get", "/approvals/requests"),
            ("post", "/approvals/direct"),
            ("post", "/approvals/requests/6/approve"),
            ("post", "/approvals/requests/6/cancel"),
        ):
            response = getattr(client, method)(url)
            assert response.status_code == 403
            assert response.json["success"] is False


def test_unauthenticated_users_rejected(client):
    for method, url in (
        ("post", "/approvals/requests"),
        ("post", "/approvals/direct"),
        ("get", "/approvals/requests"),
        ("post", "/approvals/requests/6/approve"),
        ("post", "/approvals/requests/6/cancel"),
    ):
        response = getattr(client, method)(url)
        assert response.status_code == 401
        assert response.json["success"] is False
