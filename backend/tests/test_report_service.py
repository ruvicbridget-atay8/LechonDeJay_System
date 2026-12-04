
from datetime import datetime, timedelta

import pytest

from app.services import report_service
from app.services.database_service import DatabaseError


def assert_error(expected_status, message, function, *args, **kwargs):
    with pytest.raises(DatabaseError) as exc:
        function(*args, **kwargs)

    assert exc.value.status == expected_status
    assert message in exc.value.message


@pytest.fixture
def mock_reports(monkeypatch):
    """Mock database calls while recording queries."""
    calls = []
    rows = [{"sample": "report data"}]

    def fake_fetch_one(query, params):
        calls.append(("one", query, params))
        if "FROM users" in query:
            return {
                "role": "Admin",
                "account_status": "Active",
            }
        return rows[0]

    def fake_fetch_all(query, params=None):
        calls.append(("all", query, params))
        return rows

    monkeypatch.setattr(report_service, "fetch_one", fake_fetch_one)
    monkeypatch.setattr(report_service, "fetch_all", fake_fetch_all)

    return calls


def report_query(calls):
    """Return the last report query, excluding the user check."""
    return calls[-1]


def test_valid_date_range():
    start, end = report_service._validate_date_range(
        "2026-11-01", "2026-11-18"
    )

    assert start == datetime(2026, 10, 31, 16)
    assert end == datetime(2026, 11, 18, 16)


@pytest.mark.parametrize("start,end,message", [
    ("invalid", "2026-11-18", "YYYY-MM-DD"),
    ("2026-11-19", "2026-11-18", "before start"),
    ("2026-11-01", "9999-12-31", "supported range"),
])
def test_invalid_date_ranges(start, end, message):
    assert_error(
        400, message,
        report_service._validate_date_range,
        start, end,
    )


@pytest.mark.parametrize("account", [
    None,
    {"role": "Cashier", "account_status": "Active"},
    {"role": "Admin", "account_status": "Deactivated"},
])
def test_reports_reject_unauthorized_users(monkeypatch, account):
    monkeypatch.setattr(
        report_service,
        "fetch_one",
        lambda query, params: account,
    )

    assert_error(
        403, "Active Admin",
        report_service._require_admin, 1,
    )


def test_active_admin_allowed(monkeypatch):
    monkeypatch.setattr(
        report_service,
        "fetch_one",
        lambda query, params: {
            "role": "Admin",
            "account_status": "Active",
        },
    )

    assert report_service._require_admin(1) is None


def test_sales_summary(mock_reports):
    result = report_service.get_sales_summary(
        1, "2026-11-01", "2026-11-18"
    )

    assert result == {"sample": "report data"}

    _, query, params = report_query(mock_reports)

    assert "COUNT(*) AS total_transactions" in query
    assert "status = 'Completed'" in query
    assert "status = 'Voided'" in query
    assert "status = 'Refunded'" in query
    assert "SUM(" in query
    assert "voided_amounts" in query
    assert "total_due - voided_total" in query
    assert "partial_voided_transactions" in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


def test_sales_pdf_transaction_report_is_period_scoped_without_multiplying_rows(mock_reports):
    report_service.get_sales_pdf_transaction_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)
    for column in (
        "t.order_number",
        "t.date_time",
        "staff.full_name AS processed_by",
        "pm.method_name AS payment_method",
        "t.subtotal AS gross_amount",
        "t.discount_amount",
        "t.voided_total AS voided_amount",
        "AS refunded_amount",
        "AS net_amount",
        "t.status",
    ):
        assert column in query
    assert "FROM transactions t" in query
    assert "JOIN users staff" in query
    assert "JOIN payment_methods pm" in query
    assert "transaction_items" not in query
    assert "approval_requests" not in query
    assert "WHERE t.date_time >= %s" in query
    assert "AND t.date_time < %s" in query
    assert "ORDER BY t.date_time ASC, t.transaction_id ASC" in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


def test_daily_sales(mock_reports):
    result = report_service.get_daily_sales(
        1, "2026-11-01", "2026-11-18"
    )

    assert result
    _, query, params = report_query(mock_reports)

    assert "voided_amounts" in query
    assert "total_due - voided_total" in query
    assert "refunded_amounts" in query
    assert "GROUP BY DATE(DATE_ADD(date_time, INTERVAL 8 HOUR))" in query
    assert params[1] == datetime(2026, 11, 18, 16)


def test_product_sales_report(mock_reports):
    report_service.get_product_sales_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "JOIN transactions t" in query
    assert "JOIN products p" in query
    assert "JOIN categories c" in query
    assert "c.category_name" in query
    assert "c.category_name," in query.split("FROM", 1)[0]
    assert "c.category_name" in query.split("GROUP BY", 1)[1]
    assert "t.status = 'Completed'" in query
    assert "ti.line_status = 'Active'" in query
    assert "SUM(ti.quantity - ti.voided_quantity)" in query
    assert "SUM(ti.voided_quantity)" in query
    assert "SUM(ti.voided_amount)" in query
    assert "ti.line_total - ti.voided_quantity * ti.unit_price" in query
    assert "gross_revenue DESC" in query
    assert len(params) == 2


def test_payment_method_report(mock_reports):
    report_service.get_payment_method_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "FROM payment_methods pm" in query
    assert "LEFT JOIN transactions t" in query
    assert "t.status = 'Completed'" in query
    assert "t.total_due - t.voided_total" in query
    assert "GROUP BY pm.payment_method_id" in query
    assert len(params) == 2


def test_cashier_sales_report(mock_reports):
    report_service.get_cashier_sales_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "u.role = 'Cashier'" in query
    assert "t.status = 'Completed'" in query
    assert "AS partial_void_transactions" in query
    assert "AS voided_transactions" in query
    assert "AS refunded_transactions" in query
    assert "AS gross_sales" in query
    assert "THEN t.total_due - t.voided_total ELSE 0" in query
    assert len(params) == 2


def test_inventory_report(mock_reports):
    result = report_service.get_inventory_report(1)

    assert result
    _, query, params = report_query(mock_reports)

    assert "p.current_stock <= p.reorder_level" in query
    assert "p.status <> 'Archived'" in query
    assert "p.product_type = 'Raw Material'" in query
    assert "JOIN categories c" in query
    assert params is None


def test_inventory_movement_history_is_scoped_and_date_filtered(mock_reports):
    report_service.get_inventory_movement_history(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)
    assert "p.product_type = 'Raw Material'" in query
    assert "sm.date_time >= %s" in query
    assert "sm.date_time < %s" in query
    assert "u.full_name AS staff_name" in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


def test_inventory_pdf_stock_position_includes_all_active_products(mock_reports):
    report_service.get_inventory_pdf_stock_position(1)

    _, query, params = report_query(mock_reports)
    assert "p.status <> 'Archived'" in query
    assert "p.current_stock <= p.reorder_level" in query
    assert "p.expiry_date" in query
    assert "p.product_type = 'Raw Material'" not in query
    assert params is None


def test_inventory_pdf_movements_include_reversal_references_and_period(mock_reports):
    report_service.get_inventory_pdf_movement_history(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)
    for column in (
        "sm.movement_id",
        "sm.transaction_id",
        "sm.line_no",
        "sm.approval_request_id",
        "sm.expiry_date",
        "u.full_name AS staff_name",
    ):
        assert column in query
    assert "p.product_type = 'Raw Material'" not in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


def test_inventory_pdf_fifo_batch_query_includes_source_and_current_balance(mock_reports):
    report_service.get_inventory_pdf_fifo_batches(1)

    _, query, params = report_query(mock_reports)
    assert "FROM stock_batches sb" in query
    assert "sb.quantity_received" in query
    assert "sb.quantity_remaining" in query
    assert "sb.expiry_date" in query
    assert "source.movement_id = sb.source_movement_id" in query
    assert "received_by.user_id = source.user_id" in query
    assert params is None


def test_stock_movement_report(mock_reports):
    report_service.get_stock_movement_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "FROM products p" in query
    assert "LEFT JOIN stock_movement sm" in query
    assert "'Stock In'" in query
    assert "'Stock Out'" in query
    assert "'Adjustment'" in query
    assert len(params) == 2


def test_shift_cash_report(mock_reports):
    report_service.get_shift_cash_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "FROM shifts s" in query
    assert "s.user_id" in query
    assert "AS transaction_count" in query
    assert "COUNT(*) AS transaction_count" in query
    assert "SUM(t.total_due - t.voided_total) AS cash_sales" in query
    assert "t.status = 'Completed'" in query
    assert "pm.method_name = 'Cash'" in query
    assert "DATE(DATE_ADD(t.date_time, INTERVAL 8 HOUR))" in query
    assert "shift_sales.local_shift_date = s.shift_date" in query
    assert "s.opening_cash" in query
    assert "AS cash_sales" in query
    assert "AS expected_cash" in query
    assert "AS cash_difference" in query
    assert "THEN 'Open'" in query
    assert "ELSE 'Closed'" in query
    assert len(params) == 4


def test_void_refund_report(mock_reports):
    report_service.get_void_refund_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "t.status IN ('Voided', 'Refunded')" in query
    assert "t.status = 'Completed' AND t.voided_total > 0" in query
    assert "'Partially Voided'" in query
    assert "GROUP_CONCAT" in query
    assert "t.voided_total" in query
    assert "AS net_amount" in query
    assert "AS voided_quantity" in query
    assert "AS approval_count" in query
    assert "AS last_approved_at" in query
    assert "t.void_refund_reason" in query
    assert "t.approved_by_user_id" in query
    assert "ar.reviewed_by_user_id" in query
    assert "t.date_time >= %s" in query
    assert len(params) == 2


def test_discount_exception_report(mock_reports):
    report_service.get_discount_exception_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "dt.discount_name AS discount_type" in query
    assert "t.discount_amount > 0" in query
    assert "t.status = 'Completed'" in query
    assert "staff.full_name AS processed_by" in query
    assert "t.transaction_id" in query
    assert "t.order_number" in query
    assert "t.date_time" in query
    assert "dt.discount_name AS discount_type" in query
    assert "t.total_due" in query
    assert "t.subtotal" in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


def test_pending_request_report_matches_transaction_or_request_date(mock_reports):
    report_service.get_pending_request_report(
        1, "2026-11-01", "2026-11-18"
    )

    _, query, params = report_query(mock_reports)

    assert "FROM approval_requests ar" in query
    assert "ar.status = 'Pending'" in query
    assert "t.date_time >= %s AND t.date_time < %s" in query
    assert "ar.requested_at >= %s AND ar.requested_at < %s" in query
    assert "requester.full_name AS requested_by" in query
    assert "ar.request_id" in query
    assert "t.transaction_id" in query
    assert "t.order_number" in query
    assert "ar.request_type" in query
    assert "ar.line_no" in query
    assert "ar.requested_quantity" in query
    assert "ar.reason" in query
    assert "ar.requested_at" in query
    assert params == (
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
        datetime(2026, 10, 31, 16),
        datetime(2026, 11, 18, 16),
    )


@pytest.mark.parametrize("function_name", [
    "get_sales_summary",
    "get_void_refund_report",
])
def test_dated_reports_reject_invalid_dates(mock_reports, function_name):
    function = getattr(report_service, function_name)

    assert_error(
        400, "YYYY-MM-DD",
        function,
        1, "bad-date", "2026-11-18",
    )


def test_report_queries_restrict_access(monkeypatch):
    monkeypatch.setattr(
        report_service,
        "fetch_one",
        lambda query, params: {
            "role": "Cashier",
            "account_status": "Active",
        },
    )

    assert_error(
        403, "Active Admin",
        report_service.get_sales_summary,
        1, "2026-11-01", "2026-11-18",
    )
