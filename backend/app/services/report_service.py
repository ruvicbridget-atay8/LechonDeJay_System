from datetime import date, datetime, time, timedelta, timezone

from app.services.database_service import (
    DatabaseError,
    fetch_all,
    fetch_one,
)

PHILIPPINES_TIME = timezone(timedelta(hours=8), "PHT")


def _validate_date_range(start_date, end_date):
    """Validate inclusive Philippines dates and return UTC query bounds."""
    try:
        start = date.fromisoformat(str(start_date))
        end = date.fromisoformat(str(end_date))
    except (ValueError, TypeError):
        raise DatabaseError(
            "Dates must use YYYY-MM-DD.",
            400,
        )

    if end < start:
        raise DatabaseError(
            "End date cannot be before start date.",
            400,
        )

    if end == date.max:
        raise DatabaseError(
            "End date is outside the supported range.",
            400,
        )

    start_local = datetime.combine(start, time.min, tzinfo=PHILIPPINES_TIME)
    end_local = datetime.combine(end + timedelta(days=1), time.min, tzinfo=PHILIPPINES_TIME)
    return (
        start_local.astimezone(timezone.utc).replace(tzinfo=None),
        end_local.astimezone(timezone.utc).replace(tzinfo=None),
    )


def _require_admin(user_id):
    """Reports are restricted to Active Admin accounts."""
    user = fetch_one(
        """
        SELECT role, account_status
        FROM users
        WHERE user_id = %s
        """,
        (user_id,),
    )

    if user is None or user["role"] != "Admin" or user["account_status"] != "Active":
        raise DatabaseError(
            "Only an Active Admin can access reports.",
            403,
        )


def get_sales_summary(admin_user_id, start_date, end_date):
    """Summarize completed sales and void/refund counts."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_one(
        """
        SELECT
            COUNT(*) AS total_transactions,
            COALESCE(SUM(
                CASE WHEN status = 'Completed'
                     THEN 1 ELSE 0 END
            ), 0) AS completed_transactions,
            COALESCE(SUM(
                CASE WHEN status = 'Voided'
                     THEN 1 ELSE 0 END
            ), 0) AS voided_transactions,
            COALESCE(SUM(
                CASE WHEN status = 'Refunded'
                     THEN 1 ELSE 0 END
            ), 0) AS refunded_transactions,
            COALESCE(SUM(
                CASE WHEN status = 'Completed' AND voided_total > 0
                     THEN 1 ELSE 0 END
            ), 0) AS partial_voided_transactions,
            COALESCE(SUM(subtotal), 0) AS gross_sales,
            COALESCE(SUM(
                discount_amount
            ), 0) AS total_discounts,
            COALESCE(SUM(voided_total), 0) AS voided_amounts,
            COALESCE(SUM(
                CASE WHEN status = 'Refunded'
                     THEN total_due - voided_total ELSE 0 END
            ), 0) AS refunded_amounts,
            COALESCE(SUM(
                CASE WHEN status = 'Completed'
                     THEN total_due - voided_total ELSE 0 END
            ), 0) AS net_sales
        FROM transactions
        WHERE date_time >= %s
          AND date_time < %s
        """,
        (start, end),
    )


def get_sales_pdf_transaction_report(admin_user_id, start_date, end_date):
    """Return one row per transaction for the downloadable Sales Report."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            t.transaction_id,
            t.order_number,
            t.date_time,
            staff.full_name AS processed_by,
            pm.method_name AS payment_method,
            t.subtotal AS gross_amount,
            t.discount_amount,
            t.voided_total AS voided_amount,
            CASE
                WHEN t.status = 'Refunded'
                THEN t.total_due - t.voided_total
                ELSE 0
            END AS refunded_amount,
            CASE
                WHEN t.status = 'Completed'
                THEN t.total_due - t.voided_total
                ELSE 0
            END AS net_amount,
            t.status
        FROM transactions t
        JOIN users staff
            ON staff.user_id = t.processed_by_user_id
        JOIN payment_methods pm
            ON pm.payment_method_id = t.payment_method_id
        WHERE t.date_time >= %s
          AND t.date_time < %s
        ORDER BY t.date_time ASC, t.transaction_id ASC
        """,
        (start, end),
    )


def get_daily_sales(admin_user_id, start_date, end_date):
    """Return daily completed sales totals."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            DATE(DATE_ADD(date_time, INTERVAL 8 HOUR)) AS sale_date,
            COUNT(*) AS transaction_count,
            COALESCE(SUM(subtotal), 0) AS gross_sales,
            COALESCE(SUM(discount_amount), 0) AS discounts,
            COALESCE(SUM(voided_total), 0) AS voided_amounts,
            COALESCE(SUM(
                CASE WHEN status = 'Completed'
                     THEN total_due - voided_total ELSE 0 END
            ), 0) AS net_sales,
            COALESCE(SUM(
                CASE WHEN status = 'Refunded'
                     THEN total_due - voided_total ELSE 0 END
            ), 0) AS refunded_amounts
        FROM transactions
        WHERE date_time >= %s
          AND date_time < %s
        GROUP BY DATE(DATE_ADD(date_time, INTERVAL 8 HOUR))
        ORDER BY sale_date ASC
        """,
        (start, end),
    )


def get_product_sales_report(
    admin_user_id,
    start_date,
    end_date,
):
    """Rank products by completed sales revenue."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            p.product_id,
            p.sku,
            p.name,
            c.category_name,
            p.unit,
            COALESCE(SUM(ti.quantity - ti.voided_quantity), 0) AS quantity_sold,
            COALESCE(SUM(ti.voided_quantity), 0) AS voided_quantity,
            COALESCE(SUM(ti.voided_amount), 0) AS voided_amount,
            COALESCE(
                SUM(ti.line_total - ti.voided_quantity * ti.unit_price),
                0
            ) AS gross_revenue,
            COUNT(DISTINCT ti.transaction_id) AS order_count
        FROM transaction_items ti
        JOIN transactions t
            ON t.transaction_id = ti.transaction_id
        JOIN products p
            ON p.product_id = ti.product_id
        JOIN categories c
            ON c.category_id = p.category_id
        WHERE t.status = 'Completed'
          AND ti.line_status = 'Active'
          AND ti.quantity > ti.voided_quantity
          AND t.date_time >= %s
          AND t.date_time < %s
        GROUP BY
            p.product_id,
            p.sku,
            p.name,
            c.category_name,
            p.unit,
            c.category_name
        ORDER BY gross_revenue DESC, p.name ASC
        """,
        (start, end),
    )


def get_payment_method_report(
    admin_user_id,
    start_date,
    end_date,
):
    """Summarize completed sales by payment method."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            pm.payment_method_id,
            pm.method_name,
            COUNT(t.transaction_id) AS transaction_count,
            COALESCE(SUM(t.total_due - t.voided_total), 0) AS total_sales
        FROM payment_methods pm
        LEFT JOIN transactions t
            ON t.payment_method_id = pm.payment_method_id
           AND t.status = 'Completed'
           AND t.date_time >= %s
           AND t.date_time < %s
        GROUP BY pm.payment_method_id, pm.method_name
        ORDER BY pm.method_name
        """,
        (start, end),
    )


def get_cashier_sales_report(
    admin_user_id,
    start_date,
    end_date,
):
    """Summarize completed transactions per cashier."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            u.user_id,
            u.full_name,
            u.role,
            COUNT(CASE WHEN t.status = 'Completed' THEN t.transaction_id END)
                AS transaction_count,
            COALESCE(SUM(
                CASE WHEN t.status = 'Completed'
                     THEN t.subtotal ELSE 0 END
            ), 0) AS gross_sales,
            COALESCE(SUM(
                CASE WHEN t.status = 'Completed'
                     THEN t.discount_amount ELSE 0 END
            ), 0) AS discounts,
            COALESCE(SUM(
                CASE WHEN t.status = 'Completed' AND t.voided_total > 0
                     THEN 1 ELSE 0 END
            ), 0) AS partial_void_transactions,
            COALESCE(SUM(
                CASE WHEN t.status = 'Completed'
                     THEN t.voided_total ELSE 0 END
            ), 0) AS partial_void_amount,
            COALESCE(SUM(
                CASE WHEN t.status = 'Voided' THEN 1 ELSE 0 END
            ), 0) AS voided_transactions,
            COALESCE(SUM(
                CASE WHEN t.status = 'Voided'
                     THEN t.voided_total ELSE 0 END
            ), 0) AS voided_amount,
            COALESCE(SUM(
                CASE WHEN t.status = 'Refunded' THEN 1 ELSE 0 END
            ), 0) AS refunded_transactions,
            COALESCE(SUM(
                CASE WHEN t.status = 'Refunded'
                     THEN t.total_due - t.voided_total ELSE 0 END
            ), 0) AS refunded_amount,
            COALESCE(SUM(
                CASE WHEN t.status = 'Completed'
                     THEN t.total_due - t.voided_total ELSE 0 END
            ), 0) AS net_sales
        FROM users u
        LEFT JOIN transactions t
            ON t.processed_by_user_id = u.user_id
           AND t.date_time >= %s
           AND t.date_time < %s
        WHERE u.role = 'Cashier'
        GROUP BY u.user_id, u.full_name, u.role
        ORDER BY net_sales DESC, u.full_name ASC
        """,
        (start, end),
    )


def get_inventory_report(admin_user_id):
    """Show current stock levels and reorder alerts."""
    _require_admin(admin_user_id)

    return fetch_all("""
        SELECT
            p.product_id,
            p.sku,
            p.name,
            c.category_name,
            p.product_type,
            p.unit,
            p.current_stock,
            p.reorder_level,
            p.status,
            CASE
                WHEN p.current_stock <= p.reorder_level
                THEN 1 ELSE 0
            END AS is_low_stock
        FROM products p
        JOIN categories c
            ON c.category_id = p.category_id
        WHERE p.status <> 'Archived'
          AND p.product_type = 'Raw Material'
        ORDER BY
            is_low_stock DESC,
            p.name ASC
        """)


def get_inventory_movement_history(admin_user_id, start_date, end_date):
    """Return raw-material stock movements for an inclusive local date range."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            sm.movement_id,
            sm.date_time,
            p.sku,
            p.name AS product_name,
            p.unit,
            sm.movement_type,
            sm.quantity,
            sm.reason,
            u.full_name AS staff_name
        FROM stock_movement sm
        JOIN products p ON p.product_id = sm.product_id
        JOIN users u ON u.user_id = sm.user_id
        WHERE p.product_type = 'Raw Material'
          AND sm.date_time >= %s
          AND sm.date_time < %s
        ORDER BY sm.date_time DESC, sm.movement_id DESC
        """,
        (start, end),
    )


def get_inventory_pdf_stock_position(admin_user_id):
    """Return current stock balances for every non-archived product."""
    _require_admin(admin_user_id)

    return fetch_all("""
        SELECT
            p.product_id,
            p.sku,
            p.name,
            c.category_name,
            p.product_type,
            p.unit,
            p.current_stock,
            p.reorder_level,
            p.status,
            p.expiry_date,
            CASE
                WHEN p.current_stock <= p.reorder_level
                THEN 1 ELSE 0
            END AS is_low_stock
        FROM products p
        JOIN categories c ON c.category_id = p.category_id
        WHERE p.status <> 'Archived'
        ORDER BY p.name ASC, p.product_id ASC
    """)


def get_inventory_pdf_movement_history(admin_user_id, start_date, end_date):
    """Return all stock movements in the selected Philippines date range."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            sm.movement_id,
            sm.date_time,
            p.sku,
            p.name AS product_name,
            c.category_name,
            p.product_type,
            p.unit,
            sm.movement_type,
            sm.quantity,
            sm.reason,
            sm.transaction_id,
            sm.line_no,
            sm.approval_request_id,
            sm.expiry_date,
            u.full_name AS staff_name
        FROM stock_movement sm
        JOIN products p ON p.product_id = sm.product_id
        JOIN categories c ON c.category_id = p.category_id
        JOIN users u ON u.user_id = sm.user_id
        WHERE sm.date_time >= %s
          AND sm.date_time < %s
        ORDER BY sm.date_time DESC, sm.movement_id DESC
        """,
        (start, end),
    )


def get_inventory_pdf_fifo_batches(admin_user_id):
    """Return FIFO lot balances and their source movement/staff details."""
    _require_admin(admin_user_id)

    return fetch_all("""
        SELECT
            sb.batch_id,
            sb.product_id,
            p.sku,
            p.name AS product_name,
            c.category_name,
            p.product_type,
            p.unit,
            sb.source_movement_id,
            sb.received_at,
            sb.quantity_received,
            sb.quantity_remaining,
            sb.expiry_date,
            source.reason AS source_reason,
            received_by.full_name AS received_by
        FROM stock_batches sb
        JOIN products p ON p.product_id = sb.product_id
        JOIN categories c ON c.category_id = p.category_id
        LEFT JOIN stock_movement source
            ON source.movement_id = sb.source_movement_id
        LEFT JOIN users received_by
            ON received_by.user_id = source.user_id
        WHERE p.status <> 'Archived'
        ORDER BY p.name ASC, sb.received_at ASC, sb.batch_id ASC
    """)


def get_stock_movement_report(
    admin_user_id,
    start_date,
    end_date,
):
    """Summarize stock movement quantities by type."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            p.product_id,
            p.sku,
            p.name,
            p.unit,
            COALESCE(SUM(
                CASE WHEN sm.movement_type = 'Stock In'
                     THEN sm.quantity ELSE 0 END
            ), 0) AS stock_in,
            COALESCE(SUM(
                CASE WHEN sm.movement_type = 'Stock Out'
                     THEN sm.quantity ELSE 0 END
            ), 0) AS stock_out,
            COALESCE(SUM(
                CASE WHEN sm.movement_type = 'Adjustment'
                     THEN sm.quantity ELSE 0 END
            ), 0) AS net_adjustment
        FROM products p
        LEFT JOIN stock_movement sm
            ON sm.product_id = p.product_id
           AND sm.date_time >= %s
           AND sm.date_time < %s
        GROUP BY p.product_id, p.sku, p.name, p.unit
        ORDER BY p.name ASC
        """,
        (start, end),
    )


def get_shift_cash_report(
    admin_user_id,
    start_date,
    end_date,
):
    """Show opening cash, sales and cash differences."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            s.shift_id,
            s.user_id,
            s.shift_date,
            u.full_name AS cashier_name,
            COALESCE(shift_sales.transaction_count, 0) AS transaction_count,
            s.opening_cash,
            CASE
                WHEN s.actual_cash IS NULL
                THEN COALESCE(shift_sales.cash_sales, 0)
                ELSE s.cash_sales
            END AS cash_sales,
            CASE
                WHEN s.actual_cash IS NULL
                THEN s.opening_cash + COALESCE(shift_sales.cash_sales, 0)
                ELSE s.expected_cash
            END AS expected_cash,
            s.actual_cash,
            CASE
                WHEN s.actual_cash IS NULL THEN NULL
                ELSE s.cash_difference
            END AS cash_difference,
            CASE
                WHEN s.actual_cash IS NULL
                THEN 'Open'
                ELSE 'Closed'
            END AS shift_status
        FROM shifts s
        JOIN users u ON u.user_id = s.user_id
        LEFT JOIN (
            SELECT
                t.processed_by_user_id AS user_id,
                DATE(DATE_ADD(t.date_time, INTERVAL 8 HOUR)) AS local_shift_date,
                COUNT(*) AS transaction_count,
                SUM(t.total_due - t.voided_total) AS cash_sales
            FROM transactions t
            JOIN payment_methods pm
                ON pm.payment_method_id = t.payment_method_id
            WHERE t.status = 'Completed'
              AND pm.method_name = 'Cash'
              AND t.date_time >= %s
              AND t.date_time < %s
            GROUP BY t.processed_by_user_id,
                     DATE(DATE_ADD(t.date_time, INTERVAL 8 HOUR))
        ) shift_sales
          ON shift_sales.user_id = s.user_id
         AND shift_sales.local_shift_date = s.shift_date
        WHERE s.shift_date >= DATE_ADD(%s, INTERVAL 8 HOUR)
          AND s.shift_date < DATE_ADD(%s, INTERVAL 8 HOUR)
        ORDER BY s.shift_date DESC, s.shift_id DESC
        """,
        (start, end, start, end),
    )


def get_void_refund_report(
    admin_user_id,
    start_date,
    end_date,
):
    """
    Show voided and refunded transactions.

    Dates refer to the original transaction date,
    not the approval date.
    """
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            t.transaction_id,
            t.order_number,
            t.date_time,
            CASE
                WHEN t.status = 'Completed' AND t.voided_total > 0
                THEN 'Partially Voided'
                ELSE t.status
            END AS status,
            t.total_due,
            t.voided_total,
            CASE
                WHEN t.status = 'Completed'
                THEN t.total_due - t.voided_total
                ELSE 0
            END AS net_amount,
            CASE
                WHEN t.status = 'Refunded'
                THEN t.total_due - t.voided_total
                ELSE 0
            END AS refunded_amount,
            (
                SELECT COALESCE(SUM(ti.voided_quantity), 0)
                FROM transaction_items ti
                WHERE ti.transaction_id = t.transaction_id
            ) AS voided_quantity,
            COALESCE(
                t.void_refund_reason,
                (
                    SELECT GROUP_CONCAT(
                        CONCAT(
                            p.name, ' x',
                            COALESCE(ar.requested_quantity, ti.quantity),
                            ': ', ar.reason
                        )
                        ORDER BY ar.requested_at, ti.line_no
                        SEPARATOR '; '
                    )
                    FROM approval_requests ar
                    JOIN transaction_items ti
                      ON ti.transaction_id = ar.transaction_id
                     AND (ar.line_no IS NULL OR ar.line_no = ti.line_no)
                    JOIN products p ON p.product_id = ti.product_id
                    WHERE ar.transaction_id = t.transaction_id
                      AND ar.request_type = 'Void'
                      AND ar.status = 'Approved'
                ),
                (
                    SELECT GROUP_CONCAT(
                        CONCAT(p.name, ' x', ti.quantity, ': ', ti.void_reason)
                        SEPARATOR '; '
                    )
                    FROM transaction_items ti
                    JOIN products p ON p.product_id = ti.product_id
                    WHERE ti.transaction_id = t.transaction_id
                      AND ti.line_status = 'Voided'
                )
            ) AS void_refund_reason,
            staff.full_name AS processed_by,
            COALESCE(
                approver.full_name,
                (
                    SELECT GROUP_CONCAT(
                        DISTINCT reviewer.full_name
                        ORDER BY reviewer.full_name
                        SEPARATOR ', '
                    )
                    FROM approval_requests ar
                    JOIN users reviewer
                      ON reviewer.user_id = ar.reviewed_by_user_id
                    WHERE ar.transaction_id = t.transaction_id
                      AND ar.status = 'Approved'
                )
            ) AS approved_by,
            (
                SELECT COUNT(*)
                FROM approval_requests ar
                WHERE ar.transaction_id = t.transaction_id
                  AND ar.status = 'Approved'
            ) AS approval_count,
            (
                SELECT MAX(ar.reviewed_at)
                FROM approval_requests ar
                WHERE ar.transaction_id = t.transaction_id
                  AND ar.status = 'Approved'
            ) AS last_approved_at
        FROM transactions t
        JOIN users staff
            ON staff.user_id = t.processed_by_user_id
        LEFT JOIN users approver
        ON approver.user_id = COALESCE(
            t.approved_by_user_id,
            (
                SELECT ar.reviewed_by_user_id
                FROM approval_requests ar
                WHERE ar.transaction_id = t.transaction_id
                  AND ar.status = 'Approved'
                ORDER BY ar.reviewed_at DESC, ar.request_id DESC
                LIMIT 1
            )
        )
        WHERE (
                t.status IN ('Voided', 'Refunded')
                OR (t.status = 'Completed' AND t.voided_total > 0)
              )
          AND t.date_time >= %s
          AND t.date_time < %s
        ORDER BY t.date_time DESC, t.transaction_id DESC
        """,
        (start, end),
    )


def get_discount_exception_report(
    admin_user_id,
    start_date,
    end_date,
):
    """List completed transactions with discounts for the date range."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            t.transaction_id,
            t.order_number,
            t.date_time,
            dt.discount_name AS discount_type,
            t.subtotal,
            t.discount_amount,
            t.total_due,
            staff.full_name AS processed_by
        FROM transactions t
        JOIN discount_types dt
            ON dt.discount_type_id = t.discount_type_id
        JOIN users staff
            ON staff.user_id = t.processed_by_user_id
        WHERE t.status = 'Completed'
          AND t.discount_amount > 0
          AND t.date_time >= %s
          AND t.date_time < %s
        ORDER BY t.date_time DESC, t.transaction_id DESC
        """,
        (start, end),
    )


def get_pending_request_report(
    admin_user_id,
    start_date,
    end_date,
):
    """List pending approval requests by transaction or request date."""
    _require_admin(admin_user_id)
    start, end = _validate_date_range(start_date, end_date)

    return fetch_all(
        """
        SELECT
            ar.request_id,
            t.transaction_id,
            t.order_number,
            ar.request_type,
            ar.line_no,
            ar.requested_quantity,
            ar.reason,
            requester.full_name AS requested_by,
            ar.requested_at
        FROM approval_requests ar
        JOIN transactions t
            ON t.transaction_id = ar.transaction_id
        JOIN users requester
            ON requester.user_id = ar.requested_by_user_id
        WHERE ar.status = 'Pending'
          AND (
                (t.date_time >= %s AND t.date_time < %s)
                OR (ar.requested_at >= %s AND ar.requested_at < %s)
          )
        ORDER BY ar.requested_at DESC, ar.request_id DESC
        """,
        (start, end, start, end),
    )
