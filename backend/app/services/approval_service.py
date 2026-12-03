import mysql.connector
from decimal import Decimal, ROUND_HALF_UP

from app.services.database_service import DatabaseError, get_connection
from app.services.database_service import translate_error
from app.services.inventory_service import insert_movement, quantity_decimal


class ApprovalError(DatabaseError):
    def __init__(self, message, status=400):
        super().__init__(message, status)


def _positive_integer(value, field):
    if type(value) is not int or value <= 0:
        raise ApprovalError(f"{field} must be a positive integer.")
    return value


def _connection_call(callback):
    conn = get_connection()
    cursor = None
    try:
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)
        result = callback(cursor)
        conn.commit()
        return result
    except mysql.connector.Error as err:
        conn.rollback()
        error = translate_error(err)
        raise ApprovalError(error.message, error.status) from err
    except Exception:
        conn.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


def _require_active(cursor, user_id, role=None):
    cursor.execute(
        "SELECT role, account_status FROM users WHERE user_id=%s", (user_id,)
    )
    user = cursor.fetchone()
    if (
        not user
        or user["account_status"] != "Active"
        or (role and user["role"] != role)
    ):
        raise ApprovalError("Active authorized user required.", 403)


def _validate_request_fields(request_type, reason):
    if request_type not in ("Void", "Refund"):
        raise ApprovalError("request_type must be Void or Refund.")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
        raise ApprovalError("A reason of 1-255 characters is required.")
    return reason.strip()


def _request_row(
    cursor, transaction_id, requester_id, request_type, reason, line_no,
    requested_quantity=None,
):
    cursor.execute(
        """
        INSERT INTO approval_requests (
            transaction_id, requested_by_user_id, line_no, requested_quantity,
            request_type, reason
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            transaction_id, requester_id, line_no, requested_quantity,
            request_type, reason,
        ),
    )
    return {
        "request_id": cursor.lastrowid,
        "transaction_id": transaction_id,
        "line_no": line_no,
        "requested_quantity": (
            str(requested_quantity) if requested_quantity is not None else None
        ),
        "request_type": request_type,
        "scope": (
            "Line Item"
            if request_type == "Void" and line_no is not None
            else "Order"
        ),
        "status": "Pending",
    }


def create_request(
    transaction_id, requester_id, request_type, reason, line_no=None,
    requested_quantity=None,
):
    transaction_id = _positive_integer(transaction_id, "transaction_id")
    requester_id = _positive_integer(requester_id, "requester_id")
    reason = _validate_request_fields(request_type, reason)
    if line_no is not None:
        line_no = _positive_integer(line_no, "line_no")
    if request_type == "Refund" and line_no is not None:
        raise ApprovalError("Refund requests apply to the whole transaction.")
    if requested_quantity is not None:
        if request_type != "Void" or line_no is None:
            raise ApprovalError(
                "A requested quantity is only valid for an individual-item void."
            )
        try:
            requested_quantity = quantity_decimal(requested_quantity)
        except DatabaseError as err:
            raise ApprovalError(err.message, err.status) from err
        if requested_quantity <= 0:
            raise ApprovalError("Requested quantity must be above 0.")
    line_quantity_to_void = requested_quantity

    def work(c):
        _require_active(c, requester_id, "Cashier")
        c.execute(
            """
            SELECT status, processed_by_user_id
            FROM transactions
            WHERE transaction_id=%s
            FOR UPDATE
            """,
            (transaction_id,),
        )
        transaction = c.fetchone()
        if not transaction:
            raise ApprovalError("Transaction not found.", 404)
        if transaction["status"] != "Completed":
            raise ApprovalError("Only Completed transactions can be requested.", 409)
        if transaction["processed_by_user_id"] != requester_id:
            raise ApprovalError(
                "Cashier may request changes only to their own transactions.", 403
            )

        if request_type == "Refund":
            c.execute(
                """
                SELECT request_id
                FROM approval_requests
                WHERE transaction_id=%s AND status='Pending'
                FOR UPDATE
                """,
                (transaction_id,),
            )
            if c.fetchone():
                raise ApprovalError(
                    "A request is already pending for this transaction.", 409
                )
            row = _request_row(
                c, transaction_id, requester_id, request_type, reason, None
            )
            return row

        if line_no is None:
            c.execute(
                """
                SELECT line_no
                FROM transaction_items
                WHERE transaction_id=%s AND line_status='Active'
                ORDER BY line_no
                FOR UPDATE
                """,
                (transaction_id,),
            )
            lines = c.fetchall()
            if not lines:
                raise ApprovalError("No active line items can be voided.", 409)
            c.execute(
                """
                SELECT request_id
                FROM approval_requests
                WHERE transaction_id=%s AND status='Pending'
                FOR UPDATE
                """,
                (transaction_id,),
            )
            if c.fetchone():
                raise ApprovalError(
                    "A request is already pending for this transaction.", 409
                )
            return _request_row(
                c, transaction_id, requester_id, request_type, reason, None
            )

        c.execute(
            """
            SELECT line_status, quantity, voided_quantity
            FROM transaction_items
            WHERE transaction_id=%s AND line_no=%s
            FOR UPDATE
            """,
            (transaction_id, line_no),
        )
        line = c.fetchone()
        if not line:
            raise ApprovalError("Transaction line item not found.", 404)
        if line["line_status"] != "Active":
            raise ApprovalError("Only Active line items can be requested.", 409)
        available_quantity = Decimal(str(line["quantity"])) - Decimal(
            str(line.get("voided_quantity") or 0)
        )
        if available_quantity <= 0:
            raise ApprovalError("This line item has no quantity left to void.", 409)
        quantity_to_void = line_quantity_to_void
        if quantity_to_void is None:
            quantity_to_void = available_quantity
        if quantity_to_void > available_quantity:
            raise ApprovalError(
                "Requested quantity exceeds the quantity remaining on this item.",
                409,
            )

        c.execute(
            """
            SELECT request_id
            FROM approval_requests
            WHERE transaction_id=%s AND status='Pending'
              AND (line_no IS NULL OR line_no=%s)
            FOR UPDATE
            """,
            (transaction_id, line_no),
        )
        if c.fetchone():
            raise ApprovalError(
                "A request is already pending for this order or line item.", 409
            )
        return _request_row(
            c, transaction_id, requester_id, request_type, reason, line_no,
            quantity_to_void,
        )

    return _connection_call(work)


def _rounded_money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _line_void_amount(c, transaction_id, line, quantity, amount_override=None):
    c.execute(
        """
        SELECT subtotal, discount_amount, total_due, voided_total
        FROM transactions
        WHERE transaction_id=%s
        FOR UPDATE
        """,
        (transaction_id,),
    )
    transaction = c.fetchone()
    if not transaction:
        raise ApprovalError("Transaction not found.", 404)

    if amount_override is not None:
        amount = Decimal(str(amount_override))
    else:
        original_quantity = Decimal(str(line["quantity"]))
        cumulative_quantity = Decimal(str(line["voided_quantity"] or 0)) + quantity
        cumulative_gross = (
            Decimal(str(line["line_total"]))
            * cumulative_quantity
            / original_quantity
        )
        subtotal = Decimal(str(transaction["subtotal"]))
        discount = Decimal(str(transaction["discount_amount"]))
        cumulative_net = (
            cumulative_gross
            if subtotal == 0
            else cumulative_gross * (subtotal - discount) / subtotal
        )
        amount = _rounded_money(cumulative_net) - Decimal(
            str(line["voided_amount"] or 0)
        )
        amount = min(
            amount,
            Decimal(str(transaction["total_due"]))
            - Decimal(str(transaction["voided_total"])),
        )

    if amount < 0:
        raise ApprovalError("The calculated void amount is invalid.", 409)
    return _rounded_money(amount)


def _void_line(
    c, transaction_id, line_no, admin_id, reason, request_id,
    requested_quantity=None, amount_override=None,
):
    c.execute(
        """
        SELECT ti.product_id, ti.quantity, ti.voided_quantity, ti.voided_amount,
               ti.line_total, ti.line_status
        FROM transaction_items ti
        WHERE ti.transaction_id=%s AND ti.line_no=%s
        FOR UPDATE
        """,
        (transaction_id, line_no),
    )
    line = c.fetchone()
    if not line:
        raise ApprovalError("Transaction line item not found.", 404)
    if line["line_status"] != "Active":
        raise ApprovalError("Only Active line items can be voided.", 409)

    original_quantity = Decimal(str(line["quantity"]))
    already_voided = Decimal(str(line["voided_quantity"] or 0))
    remaining_quantity = original_quantity - already_voided
    quantity = (
        remaining_quantity
        if requested_quantity is None
        else Decimal(str(requested_quantity))
    )
    if quantity <= 0 or quantity > remaining_quantity:
        raise ApprovalError(
            "Requested quantity exceeds the quantity remaining on this item.",
            409,
        )

    c.execute(
        """
        SELECT COUNT(*) AS active_addons
        FROM transaction_items
        WHERE transaction_id=%s AND parent_line_no=%s AND line_status='Active'
        """,
        (transaction_id, line_no),
    )
    active_addons = c.fetchone()["active_addons"]
    if active_addons:
        raise ApprovalError(
            "The add-on line items must be voided before the main line item.",
            409,
        )

    new_voided_quantity = already_voided + quantity
    is_fully_voided = new_voided_quantity == original_quantity
    if amount_override is None and is_fully_voided:
        c.execute(
            """
            SELECT COUNT(*) AS active_other_lines
            FROM transaction_items
            WHERE transaction_id=%s
              AND line_no<>%s
              AND line_status='Active'
            """,
            (transaction_id, line_no),
        )
        if c.fetchone()["active_other_lines"] == 0:
            c.execute(
                """
                SELECT total_due, voided_total
                FROM transactions
                WHERE transaction_id=%s
                FOR UPDATE
                """,
                (transaction_id,),
            )
            transaction = c.fetchone()
            amount_override = (
                Decimal(str(transaction["total_due"]))
                - Decimal(str(transaction["voided_total"]))
            )

    amount = _line_void_amount(
        c, transaction_id, line, quantity, amount_override
    )

    c.execute(
        "SET @lc_line_void=1, @lc_void_amount=%s",
        (amount,),
    )
    try:
        c.execute(
            """
            UPDATE transaction_items
            SET voided_quantity=%s,
                voided_amount=voided_amount + %s,
                line_status=%s,
                void_reason=%s,
                voided_by_user_id=%s
            WHERE transaction_id=%s AND line_no=%s
            """,
            (
                new_voided_quantity,
                amount,
                "Voided" if is_fully_voided else "Active",
                reason if is_fully_voided else None,
                admin_id if is_fully_voided else None,
                transaction_id,
                line_no,
            ),
        )
        insert_movement(
            c,
            line["product_id"],
            admin_id,
            "Stock In",
            quantity,
            "Void Reversal",
            transaction_id=transaction_id,
            line_no=line_no,
            approval_request_id=request_id,
        )
    finally:
        c.execute("SET @lc_line_void=0, @lc_void_amount=0")
    return amount


def _void_order(c, transaction_id, admin_id, reason, request_id):
    c.execute(
        """
        SELECT line_no
        FROM transaction_items
        WHERE transaction_id=%s AND line_status='Active'
        ORDER BY line_no DESC
        FOR UPDATE
        """,
        (transaction_id,),
    )
    lines = c.fetchall()
    if not lines:
        raise ApprovalError("No active line items can be voided.", 409)

    approved_amount = Decimal("0.00")
    for index, line in enumerate(lines):
        amount_override = None
        if index == len(lines) - 1:
            c.execute(
                """
                SELECT total_due, voided_total
                FROM transactions
                WHERE transaction_id=%s
                FOR UPDATE
                """,
                (transaction_id,),
            )
            transaction = c.fetchone()
            amount_override = (
                Decimal(str(transaction["total_due"]))
                - Decimal(str(transaction["voided_total"]))
            )
        approved_amount += _void_line(
            c,
            transaction_id,
            line["line_no"],
            admin_id,
            reason,
            request_id,
            amount_override=amount_override,
        )
    return approved_amount


def direct_void_refund(transaction_id, admin_id, request_type, reason):
    transaction_id = _positive_integer(transaction_id, "transaction_id")
    admin_id = _positive_integer(admin_id, "admin_id")
    reason = _validate_request_fields(request_type, reason)

    def work(c):
        _require_active(c, admin_id, "Admin")
        c.execute(
            "SELECT status FROM transactions WHERE transaction_id=%s FOR UPDATE",
            (transaction_id,),
        )
        transaction = c.fetchone()
        if not transaction:
            raise ApprovalError("Transaction not found.", 404)
        if transaction["status"] != "Completed":
            raise ApprovalError(
                "Only Completed transactions can be voided or refunded.", 409
            )

        c.execute(
            """
            SELECT request_id FROM approval_requests
            WHERE transaction_id=%s AND status='Pending'
            FOR UPDATE
            """,
            (transaction_id,),
        )
        if c.fetchone():
            raise ApprovalError(
                "A request is already pending for this transaction.", 409
            )

        if request_type == "Refund":
            row = _request_row(
                c, transaction_id, admin_id, request_type, reason, None
            )
            decision = _apply_decision(c, row["request_id"], admin_id, "Approve")
            return {
                "message": "Transaction refunded successfully.",
                "request": {
                    **row,
                    "status": decision["status"],
                    "reviewed_by_user_id": admin_id,
                    "approved_amount": decision["approved_amount"],
                },
                "transaction": {
                    "transaction_id": transaction_id,
                    "status": "Refunded",
                },
            }

        row = _request_row(c, transaction_id, admin_id, "Void", reason, None)
        decision = _apply_decision(c, row["request_id"], admin_id, "Approve")
        return {
            "message": "Transaction voided successfully.",
            "request": {
                **row,
                "status": decision["status"],
                "reviewed_by_user_id": admin_id,
                "approved_amount": decision["approved_amount"],
            },
            "transaction": {
                "transaction_id": transaction_id,
                "status": "Voided",
            },
        }

    return _connection_call(work)


def list_requests(admin_id, status=None):
    admin_id = _positive_integer(admin_id, "admin_id")
    if status is not None and status not in ("Pending", "Approved", "Cancelled"):
        raise ApprovalError("Invalid status filter.")

    def work(c):
        _require_active(c, admin_id, "Admin")
        sql = """
            SELECT ar.request_id, ar.transaction_id, t.order_number,
                   ar.line_no, ti.product_id, p.name AS product_name,
                   ar.requested_quantity, ar.approved_amount,
                   ti.quantity, ti.voided_quantity, ti.voided_amount,
                   ti.is_addon, ti.parent_line_no,
                   ar.requested_by_user_id, ar.request_type, ar.reason,
                   t.date_time, t.order_type, t.amount, t.subtotal,
                   t.discount_amount, t.total_due, t.voided_total,
                   requester.full_name AS requester_name,
                   processor.full_name AS processed_by_name,
                   pm.method_name AS payment_method_name,
                   COALESCE((
                     SELECT JSON_ARRAYAGG(
                       JSON_OBJECT(
                         'line_no', line_item.line_no,
                         'sku', line_product.sku,
                         'product_name', line_product.name,
                         'quantity', line_item.quantity,
                         'voided_quantity', line_item.voided_quantity,
                         'voided_amount', line_item.voided_amount,
                         'unit_price', line_item.unit_price,
                         'line_total', line_item.line_total,
                         'line_status', line_item.line_status,
                         'void_reason', line_item.void_reason
                       )
                     )
                     FROM transaction_items line_item
                     JOIN products line_product
                       ON line_product.product_id=line_item.product_id
                     WHERE line_item.transaction_id=ar.transaction_id
                   ), JSON_ARRAY()) AS items,
                   CASE
                     WHEN ar.request_type='Void' AND ar.line_no IS NOT NULL
                       THEN 'Line Item'
                     ELSE 'Order'
                   END AS scope,
                   ar.status, ar.reviewed_by_user_id, ar.requested_at,
                   ar.reviewed_at
            FROM approval_requests ar
            JOIN transactions t ON t.transaction_id=ar.transaction_id
            JOIN users requester
              ON requester.user_id=ar.requested_by_user_id
            JOIN users processor
              ON processor.user_id=t.processed_by_user_id
            JOIN payment_methods pm
              ON pm.payment_method_id=t.payment_method_id
            LEFT JOIN transaction_items ti
              ON ti.transaction_id=ar.transaction_id AND ti.line_no=ar.line_no
            LEFT JOIN products p ON p.product_id=ti.product_id
        """
        if status:
            sql += " WHERE ar.status=%s"
        sql += " ORDER BY ar.requested_at DESC, ar.request_id DESC"
        c.execute(sql, (status,) if status else ())
        return c.fetchall()

    return _connection_call(work)


def _apply_decision(c, request_id, admin_id, decision):
    _require_active(c, admin_id, "Admin")
    c.execute(
        "SELECT transaction_id FROM approval_requests WHERE request_id=%s",
        (request_id,),
    )
    request_ref = c.fetchone()
    if not request_ref:
        raise ApprovalError("Request not found.", 404)
    c.execute(
        "SELECT * FROM transactions WHERE transaction_id=%s FOR UPDATE",
        (request_ref["transaction_id"],),
    )
    transaction = c.fetchone()
    c.execute(
        "SELECT * FROM approval_requests WHERE request_id=%s FOR UPDATE",
        (request_id,),
    )
    req = c.fetchone()
    if not req:
        raise ApprovalError("Request not found.", 404)
    if req["status"] != "Pending":
        raise ApprovalError("Request has already been reviewed.", 409)
    if not transaction or transaction["status"] != "Completed":
        raise ApprovalError("Transaction is no longer Completed.", 409)

    approved_amount = None
    if decision == "Approve":
        if req["request_type"] == "Void":
            if req["line_no"] is None:
                approved_amount = _void_order(
                    c,
                    req["transaction_id"],
                    admin_id,
                    req["reason"],
                    request_id,
                )
            else:
                approved_amount = _void_line(
                    c,
                    req["transaction_id"],
                    req["line_no"],
                    admin_id,
                    req["reason"],
                    request_id,
                    requested_quantity=(
                        Decimal(str(req["requested_quantity"]))
                        if req.get("requested_quantity") is not None
                        else None
                    ),
                )
        else:
            approved_amount = (
                Decimal(str(transaction["total_due"]))
                - Decimal(str(transaction["voided_total"] or 0))
            )
            c.execute(
                """
                UPDATE transactions
                SET status='Refunded', void_refund_reason=%s,
                    approved_by_user_id=%s
                WHERE transaction_id=%s
                """,
                (req["reason"], admin_id, req["transaction_id"]),
            )

    final_status = "Approved" if decision == "Approve" else "Cancelled"
    c.execute(
        """
        UPDATE approval_requests
        SET status=%s, approved_amount=%s,
            reviewed_by_user_id=%s, reviewed_at=NOW()
        WHERE request_id=%s
        """,
        (final_status, approved_amount, admin_id, request_id),
    )
    return {
        "request_id": request_id,
        "status": final_status,
        "transaction_id": req["transaction_id"],
        "line_no": req["line_no"],
        "approved_amount": (
            str(approved_amount) if approved_amount is not None else None
        ),
        "scope": (
            "Line Item"
            if req["request_type"] == "Void" and req["line_no"] is not None
            else "Order"
        ),
    }


def decide_request(request_id, admin_id, decision):
    request_id = _positive_integer(request_id, "request_id")
    admin_id = _positive_integer(admin_id, "admin_id")
    if decision not in ("Approve", "Cancel"):
        raise ApprovalError("Decision must be Approve or Cancel.")

    return _connection_call(
        lambda c: _apply_decision(c, request_id, admin_id, decision)
    )
