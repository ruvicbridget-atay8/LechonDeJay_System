from datetime import datetime, timedelta, timezone
from io import BytesIO
from flask import Blueprint, jsonify, request, send_file, session
from app.services import DatabaseError, role_required
from app.services import report_pdf_service, report_service

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")
PHILIPPINES_TIME = timezone(timedelta(hours=8), "PHT")


def respond(data):
    return jsonify({"success": True, "data": data}), 200


def date_filters():
    today = datetime.now(PHILIPPINES_TIME).date().isoformat()
    return (
        request.args.get("start_date", today),
        request.args.get("end_date", today),
    )


def _report_data(report_type, user_id, start_date=None, end_date=None):
    if report_type == "sales":
        return {
            "summary": report_service.get_sales_summary(
                user_id, start_date, end_date
            ),
            "daily_sales": report_service.get_daily_sales(
                user_id, start_date, end_date
            ),
            "payment_methods": report_service.get_payment_method_report(
                user_id, start_date, end_date
            ),
            "transactions": report_service.get_sales_pdf_transaction_report(
                user_id, start_date, end_date
            ),
        }
    if report_type == "product-performance":
        return report_service.get_product_sales_report(
            user_id, start_date, end_date
        )
    if report_type == "inventory":
        return {
            "products": report_service.get_inventory_pdf_stock_position(user_id),
            "stock_movements": report_service.get_inventory_pdf_movement_history(
                user_id, start_date, end_date
            ),
            "stock_batches": report_service.get_inventory_pdf_fifo_batches(user_id),
        }
    if report_type == "staff-cash":
        return {
            "cashier_sales": report_service.get_cashier_sales_report(
                user_id, start_date, end_date
            ),
            "shift_cash": report_service.get_shift_cash_report(
                user_id, start_date, end_date
            ),
        }
    if report_type == "exceptions":
        return {
            "voids_refunds": report_service.get_void_refund_report(
                user_id, start_date, end_date
            ),
            "discount_exceptions": report_service.get_discount_exception_report(
                user_id, start_date, end_date
            ),
            "pending_requests": report_service.get_pending_request_report(
                user_id, start_date, end_date
            ),
            "stock_movements": report_service.get_stock_movement_report(
                user_id, start_date, end_date
            ),
        }
    return None


@reports_bp.route("/sales", methods=["GET"])
@role_required("Admin")
def sales_report():
    try:
        start_date, end_date = date_filters()
        user_id = session["user_id"]

        return respond(
            {
                "summary": report_service.get_sales_summary(
                    user_id, start_date, end_date
                ),
                "daily_sales": report_service.get_daily_sales(
                    user_id, start_date, end_date
                ),
                "payment_methods": report_service.get_payment_method_report(
                    user_id, start_date, end_date
                ),
            }
        )
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status


@reports_bp.route("/product-performance", methods=["GET"])
@role_required("Admin")
def product_performance_report():
    try:
        start_date, end_date = date_filters()
        data = report_service.get_product_sales_report(
            session["user_id"], start_date, end_date
        )
        return respond(data)
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status


@reports_bp.route("/inventory", methods=["GET"])
@role_required("Admin")
def inventory_report():
    try:
        data = report_service.get_inventory_report(session["user_id"])
        return respond(data)
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status


@reports_bp.route("/staff-cash", methods=["GET"])
@role_required("Admin")
def staff_cash_report():
    try:
        start_date, end_date = date_filters()
        user_id = session["user_id"]

        return respond(
            {
                "cashier_sales": report_service.get_cashier_sales_report(
                    user_id, start_date, end_date
                ),
                "shift_cash": report_service.get_shift_cash_report(
                    user_id, start_date, end_date
                ),
            }
        )
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status


@reports_bp.route("/exceptions", methods=["GET"])
@role_required("Admin")
def exceptions_report():
    try:
        start_date, end_date = date_filters()
        user_id = session["user_id"]

        return respond(
            {
                "voids_refunds": report_service.get_void_refund_report(
                    user_id, start_date, end_date
                ),
                "discount_exceptions": report_service.get_discount_exception_report(
                    user_id, start_date, end_date
                ),
                "pending_requests": report_service.get_pending_request_report(
                    user_id, start_date, end_date
                ),
                "stock_movements": report_service.get_stock_movement_report(
                    user_id, start_date, end_date
                ),
            }
        )
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status


@reports_bp.route("/<report_type>/pdf", methods=["GET"])
@role_required("Admin")
def generated_report_pdf(report_type):
    supported_reports = {
        "sales",
        "product-performance",
        "inventory",
        "staff-cash",
        "exceptions",
    }
    if report_type not in supported_reports:
        return jsonify({"success": False, "message": "Report type not found."}), 404

    try:
        start_date, end_date = date_filters()

        data = _report_data(
            report_type,
            session["user_id"],
            start_date,
            end_date,
        )
        pdf = report_pdf_service.create_report_pdf(
            report_type,
            data,
            start_date=start_date,
            end_date=end_date,
        )
        filename = f"{report_type}-report-{start_date}-to-{end_date}.pdf"
        return send_file(
            BytesIO(pdf),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
        )
    except DatabaseError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status
