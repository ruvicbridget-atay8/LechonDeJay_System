from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html import escape
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import CondPageBreak, Image, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


PHILIPPINES_TIME = timezone(timedelta(hours=8), "PHT")
NAVY = colors.HexColor("#8F1D1D")
BLUE = colors.HexColor("#B42318")
GRID = colors.HexColor("#D0D5DD")
MUTED = colors.HexColor("#667085")
BODY_TEXT = colors.HexColor("#252525")
WHITE = colors.white
TABLE_PADDING = 5
SECTION_SPACING = 5
LOGO_PATH = next(
    (
        path
        for path in (
            Path(__file__).resolve().parents[2] / "assets" / "logo.png",
            Path(__file__).resolve().parents[2] / "frontend" / "assets" / "logo.png",
            Path(__file__).resolve().parents[3] / "frontend" / "assets" / "logo.png",
        )
        if path.is_file()
    ),
    None,
)
if LOGO_PATH is None:
    raise FileNotFoundError("Required Lechon De Jay report logo is missing.")

REPORT_TITLES = {
    "sales": "Sales Report",
    "product-performance": "Product Performance Report",
    "inventory": "Inventory Report",
    "staff-cash": "Staff and Cash Report",
    "exceptions": "Exceptions Report",
}


def _decimal(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _format_value(value, kind):
    if value is None:
        return "--"
    if kind == "money":
        amount = _decimal(value)
        return f"PHP {amount:,.2f}" if amount is not None else escape(str(value))
    if kind == "percent":
        amount = _decimal(value)
        return f"{amount:,.2f}%" if amount is not None else escape(str(value))
    if kind == "number":
        amount = _decimal(value)
        if amount is None:
            return escape(str(value))
        formatted = f"{amount:,.2f}"
        return formatted.rstrip("0").rstrip(".")
    if kind == "date":
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            value = value.astimezone(PHILIPPINES_TIME)
            return value.strftime("%b %d, %Y %I:%M %p")
        if isinstance(value, date):
            return value.strftime("%b %d, %Y")
    if kind == "flag":
        return "Reorder" if bool(value) else "OK"
    return escape(str(value))


def _styles():
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle(
            "ReportBrand",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=BLUE,
            spaceAfter=4,
        ),
        "title": ParagraphStyle(
            "ReportTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=24,
            textColor=NAVY,
            alignment=TA_LEFT,
            spaceAfter=8,
        ),
        "metadata": ParagraphStyle(
            "ReportMetadata",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=11,
            textColor=MUTED,
        ),
        "section": ParagraphStyle(
            "ReportSection",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            textColor=NAVY,
            spaceBefore=10,
            spaceAfter=5,
            keepWithNext=True,
        ),
        "header_cell": ParagraphStyle(
            "ReportHeaderCell",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7,
            leading=8,
            textColor=WHITE,
            wordWrap="CJK",
        ),
        "header_right": ParagraphStyle(
            "ReportHeaderRight",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7,
            leading=8,
            textColor=WHITE,
            alignment=TA_RIGHT,
            wordWrap="CJK",
        ),
        "body_cell": ParagraphStyle(
            "ReportBodyCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=9,
            textColor=BODY_TEXT,
            wordWrap="CJK",
        ),
        "body_right": ParagraphStyle(
            "ReportBodyRight",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=9,
            textColor=BODY_TEXT,
            alignment=TA_RIGHT,
            wordWrap="CJK",
        ),
        "empty_cell": ParagraphStyle(
            "ReportEmptyCell",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8,
            leading=10,
            textColor=MUTED,
            wordWrap="CJK",
        ),
    }


def _table(
    story,
    title,
    rows,
    columns,
    styles,
    available_width,
    empty_message="No records for the selected period.",
):
    story.append(Paragraph(escape(title), styles["section"]))
    numeric_kinds = {"money", "number", "percent"}
    data = [[
        Paragraph(
            escape(label),
            styles["header_right"] if kind in numeric_kinds else styles["header_cell"],
        )
        for label, _, kind, _ in columns
    ]]

    if rows:
        for row in rows:
            data.append([
                Paragraph(
                    _format_value(row.get(key), kind),
                    styles["body_right"] if kind in numeric_kinds else styles["body_cell"],
                )
                for _, key, kind, _ in columns
            ])
    else:
        data.append([
            Paragraph(escape(empty_message), styles["empty_cell"])
        ] + [""] * (len(columns) - 1))

    total_weight = sum(weight for _, _, _, weight in columns)
    widths = [
        available_width * weight / total_weight
        for _, _, _, weight in columns
    ]
    table = LongTable(
        data,
        colWidths=widths,
        repeatRows=1,
        hAlign="LEFT",
        splitByRow=1,
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("RIGHTPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("TOPPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("BOTTOMPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("BACKGROUND", (0, 1), (-1, -1), WHITE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, BLUE),
        ("GRID", (0, 0), (-1, -1), 0.35, GRID),
    ]
    if not rows:
        table_style.extend([
            ("SPAN", (0, 1), (-1, 1)),
            ("BACKGROUND", (0, 1), (-1, 1), WHITE),
        ])
    table.setStyle(TableStyle(table_style))
    story.extend([table, Spacer(1, SECTION_SPACING)])
    return table


def _summary_table(story, rows, styles, available_width):
    data = [
        [
            Paragraph("Measure", styles["header_cell"]),
            Paragraph("Result", styles["header_right"]),
        ]
    ]
    for label, value, kind in rows:
        data.append([
            Paragraph(escape(label), styles["body_cell"]),
            Paragraph(
                _format_value(value, kind),
                styles["body_right"] if kind in {"money", "number", "percent"} else styles["body_cell"],
            ),
        ])
    table = Table(
        data,
        colWidths=[available_width * 0.52, available_width * 0.48],
        hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("GRID", (0, 0), (-1, -1), 0.35, GRID),
        ("BACKGROUND", (0, 1), (-1, -1), WHITE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, BLUE),
        ("TEXTCOLOR", (0, 1), (-1, -1), BODY_TEXT),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("RIGHTPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("TOPPADDING", (0, 0), (-1, -1), TABLE_PADDING),
        ("BOTTOMPADDING", (0, 0), (-1, -1), TABLE_PADDING),
    ]))
    story.extend([table, Spacer(1, SECTION_SPACING)])
    return table


def _inventory_report_sections(data):
    if isinstance(data, dict):
        products = list(data.get("products") or [])
        movements = list(data.get("stock_movements") or [])
        batches = list(data.get("stock_batches") or [])
    else:
        products = list(data) if isinstance(data, list) else []
        movements = []
        batches = []

    normal_stock = []
    low_stock = []
    out_of_stock = []
    for product in products:
        current_stock = _decimal(product.get("current_stock"))
        reorder_level = _decimal(product.get("reorder_level"))
        if current_stock is None or reorder_level is None:
            raise ValueError("Inventory items require stock and reorder-level values.")
        if current_stock <= 0:
            out_of_stock.append(product)
        elif current_stock <= reorder_level:
            low_stock.append(product)
        else:
            normal_stock.append(product)

    def movement_rows(movement_type, reason=None):
        selected = [
            row for row in movements
            if row.get("movement_type") == movement_type
            and (reason is None or row.get("reason") == reason)
        ]
        result = []
        for movement in selected:
            row = dict(movement)
            references = []
            if row.get("movement_id") is not None:
                references.append(f"Movement {row['movement_id']}")
            if row.get("transaction_id") is not None:
                line = f", line {row['line_no']}" if row.get("line_no") is not None else ""
                references.append(f"Transaction {row['transaction_id']}{line}")
            if row.get("approval_request_id") is not None:
                references.append(f"Approval {row['approval_request_id']}")
            row["reference"] = "; ".join(references) or "--"
            result.append(row)
        return result

    stock_in = movement_rows("Stock In")
    restorations = [
        row for row in stock_in
        if row.get("reason") == "Void Reversal"
    ]
    deliveries = [
        row for row in stock_in
        if row.get("reason") != "Void Reversal"
    ]
    stock_out = movement_rows("Stock Out")
    adjustments = movement_rows("Adjustment")

    batch_rows = []
    for batch in batches:
        row = dict(batch)
        received = _decimal(row.get("quantity_received"))
        remaining = _decimal(row.get("quantity_remaining"))
        if received is None or remaining is None:
            raise ValueError("FIFO batches require received and remaining quantities.")
        row["quantity_used"] = received - remaining
        row["source_reference"] = (
            f"Movement {row['source_movement_id']}"
            if row.get("source_movement_id") is not None
            else "Opening stock"
        )
        batch_rows.append(row)

    summary = [
        ("Current balance basis", "Non-archived products at report generation.", "text"),
        ("Movement history basis", "Events in the selected reporting period.", "text"),
        ("Tracked products", len(products), "number"),
        ("Normal Stock Items", len(normal_stock), "number"),
        ("Low Stock Items", len(low_stock), "number"),
        ("Out of Stock Items", len(out_of_stock), "number"),
        ("Stock In Transactions (deliveries)", len(deliveries), "number"),
        ("Stock Out Transactions", len(stock_out), "number"),
        ("Stock Restoration Transactions", len(restorations), "number"),
        ("Stock Adjustments", len(adjustments), "number"),
        ("FIFO stock batches", len(batch_rows), "number"),
    ]
    stock_columns = [
        ("SKU", "sku", "text", 0.8),
        ("Product", "name", "text", 1.8),
        ("Category", "category_name", "text", 1.2),
        ("Product Type", "product_type", "text", 1.1),
        ("On Hand", "current_stock", "number", 0.8),
        ("Reorder Level", "reorder_level", "number", 0.9),
        ("Unit", "unit", "text", 0.6),
        ("Expiry", "expiry_date", "date", 1.0),
        ("Status", "status", "text", 0.8),
    ]
    movement_columns = [
        ("Date and Time", "date_time", "date", 1.4),
        ("Reference", "reference", "text", 1.4),
        ("SKU", "sku", "text", 0.8),
        ("Product", "product_name", "text", 1.7),
        ("Type", "product_type", "text", 1.0),
        ("Quantity", "quantity", "number", 0.8),
        ("Unit", "unit", "text", 0.6),
        ("Reason", "reason", "text", 1.1),
        ("Expiry", "expiry_date", "date", 1.0),
        ("Staff", "staff_name", "text", 1.2),
    ]
    return [
        ("Inventory Summary", summary),
        (
            "Normal Stock Items",
            normal_stock,
            stock_columns,
            "No normal stock items.",
        ),
        ("Low Stock Items", low_stock, stock_columns, "No low stock items."),
        (
            "Out of Stock Items",
            out_of_stock,
            stock_columns,
            "No out of stock items.",
        ),
        (
            "Stock In Transactions",
            deliveries,
            movement_columns,
            "No stock-in transactions for the selected period.",
        ),
        (
            "Stock Out Transactions",
            stock_out,
            movement_columns,
            "No stock-out transactions for the selected period.",
        ),
        (
            "Stock Restoration Transactions",
            restorations,
            movement_columns,
            "No approved void restorations for the selected period.",
        ),
        (
            "Stock Adjustments",
            adjustments,
            movement_columns,
            "No stock adjustments for the selected period.",
        ),
        (
            "FIFO Stock Batch Details",
            batch_rows,
            [
                ("Batch", "batch_id", "number", 0.6),
                ("SKU", "sku", "text", 0.7),
                ("Product", "product_name", "text", 1.4),
                ("Type", "product_type", "text", 0.9),
                ("Received", "received_at", "date", 1.2),
                ("Expiry", "expiry_date", "date", 1.0),
                ("Received Qty", "quantity_received", "number", 0.9),
                ("Net Used", "quantity_used", "number", 0.8),
                ("Remaining", "quantity_remaining", "number", 0.9),
                ("Source", "source_reference", "text", 1.1),
                ("Received By", "received_by", "text", 1.1),
            ],
            "No FIFO stock batches.",
        ),
    ]


def _report_sections(report_type, data):
    if report_type == "sales":
        summary = data.get("summary") or {}
        gross_sales = _decimal(summary.get("gross_sales")) or Decimal(0)
        net_sales = _decimal(summary.get("net_sales")) or Decimal(0)
        completed_transactions = (
            _decimal(summary.get("completed_transactions")) or Decimal(0)
        )
        partial_voided_transactions = (
            _decimal(summary.get("partial_voided_transactions")) or Decimal(0)
        )
        fully_completed_transactions = summary.get("fully_completed_transactions")
        if fully_completed_transactions is None:
            fully_completed_transactions = max(
                Decimal(0),
                completed_transactions - partial_voided_transactions,
            )
        net_sales_retention = (
            net_sales / gross_sales * 100 if gross_sales else Decimal(0)
        )
        return [
            (
                "Financial Summary",
                [
                    ("Gross sales (all transaction statuses)", summary.get("gross_sales"), "money"),
                    ("Total discounts", summary.get("total_discounts"), "money"),
                    ("Total voided amount", summary.get("voided_amounts"), "money"),
                    ("Total refunded amount", summary.get("refunded_amounts"), "money"),
                    ("Net sales", summary.get("net_sales"), "money"),
                ],
            ),
            (
                "Transaction Summary",
                [
                    ("Total transactions", summary.get("total_transactions"), "number"),
                    ("Fully completed transactions", fully_completed_transactions, "number"),
                    ("Partially voided transactions", partial_voided_transactions, "number"),
                    ("Fully voided transactions", summary.get("voided_transactions"), "number"),
                    ("Refunded transactions", summary.get("refunded_transactions"), "number"),
                ],
            ),
            (
                "Sales Performance Indicators",
                [
                    (
                        "Average net sale per completed transaction",
                        net_sales / completed_transactions
                        if completed_transactions
                        else Decimal(0),
                        "money",
                    ),
                    ("Net sales retention (net sales / gross sales)", net_sales_retention, "percent"),
                    (
                        "Profit margin",
                        "Not calculated; cost data is not included.",
                        "text",
                    ),
                ],
            ),
            (
                "Daily Sales",
                data.get("daily_sales", []),
                [
                    ("Date", "sale_date", "date", 1.2),
                    ("Transactions (all statuses)", "transaction_count", "number", 0.9),
                    ("Gross Sales", "gross_sales", "money", 1.1),
                    ("Discounts", "discounts", "money", 1.1),
                    ("Voided Amount", "voided_amounts", "money", 1.1),
                    ("Net Sales (completed)", "net_sales", "money", 1.1),
                    ("Refunded Amount", "refunded_amounts", "money", 1.1),
                ],
            ),
            (
                "Sales by Payment Method",
                data.get("payment_methods", []),
                [
                    ("Payment Method", "method_name", "text", 2),
                    ("Completed Transactions", "transaction_count", "number", 1.2),
                    ("Net Sales (Completed)", "total_sales", "money", 1.4),
                ],
            ),
            (
                "Detailed Sales Transactions",
                data.get("transactions", []),
                [
                    ("Order #", "order_number", "text", 0.9),
                    ("Date and Time (PHT)", "date_time", "date", 1.5),
                    ("Processed By", "processed_by", "text", 1.3),
                    ("Payment Method", "payment_method", "text", 1.1),
                    ("Gross", "gross_amount", "money", 0.9),
                    ("Discount", "discount_amount", "money", 0.9),
                    ("Voided", "voided_amount", "money", 0.9),
                    ("Refunded", "refunded_amount", "money", 0.9),
                    ("Net", "net_amount", "money", 0.9),
                    ("Status", "status", "text", 1),
                ],
                "No transactions for the selected period.",
            ),
        ]
    if report_type == "product-performance":
        products = data if isinstance(data, list) else []
        units_sold = sum((_decimal(row.get("quantity_sold")) or Decimal(0) for row in products), Decimal(0))
        units_voided = sum((_decimal(row.get("voided_quantity")) or Decimal(0) for row in products), Decimal(0))
        revenue = sum((_decimal(row.get("gross_revenue")) or Decimal(0) for row in products), Decimal(0))
        voided_amount = sum((_decimal(row.get("voided_amount")) or Decimal(0) for row in products), Decimal(0))
        return [
            (
                "Performance Summary",
                [
                    ("Products sold", len(products), "number"),
                    ("Units sold after partial voids", units_sold, "number"),
                    ("Units voided on completed sales", units_voided, "number"),
                    ("Product-line revenue after voided units, before discounts", revenue, "money"),
                    ("Approved void amount", voided_amount, "money"),
                ],
            ),
            (
                "Product Sales",
                products,
                [
                    ("SKU", "sku", "text", 1),
                    ("Product", "name", "text", 2.6),
                    ("Category", "category_name", "text", 1.5),
                    ("Unit", "unit", "text", 0.8),
                    ("Units Sold", "quantity_sold", "number", 1),
                    ("Units Voided", "voided_quantity", "number", 1),
                    ("Gross Revenue", "gross_revenue", "money", 1.4),
                    ("Void Amount", "voided_amount", "money", 1.2),
                    ("Orders", "order_count", "number", 0.8),
                ],
            ),
        ]
    if report_type == "inventory":
        return _inventory_report_sections(data)
    if report_type == "staff-cash":
        return [
            (
                "Cashier Sales",
                data.get("cashier_sales", []),
                [
                    ("Cashier", "full_name", "text", 1.7),
                    ("Completed", "transaction_count", "number", 0.8),
                    ("Partial Voids", "partial_void_transactions", "number", 0.9),
                    ("Full Voids", "voided_transactions", "number", 0.8),
                    ("Refunds", "refunded_transactions", "number", 0.8),
                    ("Gross Sales", "gross_sales", "money", 1),
                    ("Discounts", "discounts", "money", 0.9),
                    ("Partial Void Amount", "partial_void_amount", "money", 1),
                    ("Full Void Amount", "voided_amount", "money", 1),
                    ("Refunded Amount", "refunded_amount", "money", 1),
                    ("Net Sales", "net_sales", "money", 1),
                ],
                "No cashier transactions for the selected period.",
            ),
            (
                "Shift Cash Reconciliation",
                data.get("shift_cash", []),
                [
                    ("Shift #", "shift_id", "number", 0.7),
                    ("Shift Date", "shift_date", "date", 1),
                    ("Cashier", "cashier_name", "text", 1.8),
                    ("Transactions", "transaction_count", "number", 0.8),
                    ("Opening Cash", "opening_cash", "money", 1),
                    ("Cash Sales", "cash_sales", "money", 1),
                    ("Expected", "expected_cash", "money", 1),
                    ("Counted", "actual_cash", "money", 1),
                    ("Difference", "cash_difference", "money", 1),
                    ("Status", "shift_status", "text", 0.8),
                ],
                "No shifts for the selected period.",
            ),
        ]
    if report_type == "exceptions":
        return [
            (
                "Voids and Refunds",
                data.get("voids_refunds", []),
                [
                    ("Order #", "order_number", "text", 0.9),
                    ("Date", "date_time", "date", 1.1),
                    ("Status", "status", "text", 0.8),
                    ("Original Total", "total_due", "money", 1),
                    ("Voided Qty", "voided_quantity", "number", 0.8),
                    ("Voided", "voided_total", "money", 0.9),
                    ("Refunded", "refunded_amount", "money", 0.9),
                    ("Net", "net_amount", "money", 0.9),
                    ("Reason", "void_refund_reason", "text", 2),
                    ("Cashier", "processed_by", "text", 1.1),
                    ("Approved By", "approved_by", "text", 1.1),
                    ("Approvals", "approval_count", "number", 0.7),
                    ("Last Approved", "last_approved_at", "date", 1.2),
                ],
                "No voids, partial voids, or refunds for the selected period.",
            ),
            (
                "Discount Transactions",
                data.get("discount_exceptions", []),
                [
                    ("Order #", "order_number", "text", 0.9),
                    ("Date", "date_time", "date", 1.1),
                    ("Discount", "discount_type", "text", 1),
                    ("Subtotal", "subtotal", "money", 1),
                    ("Discount Amount", "discount_amount", "money", 1.2),
                    ("Total Due", "total_due", "money", 1),
                    ("Cashier", "processed_by", "text", 1.5),
                ],
                "No discounted transactions for the selected period.",
            ),
            (
                "Pending Approval Requests",
                data.get("pending_requests", []),
                [
                    ("Request #", "request_id", "number", 0.7),
                    ("Order #", "order_number", "text", 0.9),
                    ("Request", "request_type", "text", 0.8),
                    ("Line", "line_no", "number", 0.5),
                    ("Qty", "requested_quantity", "number", 0.6),
                    ("Requested By", "requested_by", "text", 1.2),
                    ("Reason", "reason", "text", 2),
                    ("Requested At", "requested_at", "date", 1.2),
                ],
                "No pending approval requests for the selected period.",
            ),
            (
                "Stock Movement Summary",
                data.get("stock_movements", []),
                [
                    ("SKU", "sku", "text", 0.8),
                    ("Product", "name", "text", 1.7),
                    ("Unit", "unit", "text", 0.7),
                    ("Stock In", "stock_in", "number", 1),
                    ("Stock Out", "stock_out", "number", 1),
                    ("Adjustment", "net_adjustment", "number", 1),
                ],
                "No stock movements for the selected period.",
            ),
        ]
    raise ValueError("Unsupported report type.")


class _NumberedCanvas(Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        page_count = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.saveState()
            self.setFont("Helvetica", 7)
            self.setFillColor(MUTED)
            self.drawRightString(
                self._pagesize[0] - 15 * mm,
                9 * mm,
                f"Page {self._pageNumber} of {page_count}",
            )
            self.restoreState()
            Canvas.showPage(self)
        Canvas.save(self)


def create_report_pdf(report_type, data, start_date=None, end_date=None, generated_at=None):
    title = REPORT_TITLES.get(report_type)
    if title is None:
        raise ValueError("Unsupported report type.")

    generated_at = generated_at or datetime.now(PHILIPPINES_TIME)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=PHILIPPINES_TIME)
    else:
        generated_at = generated_at.astimezone(PHILIPPINES_TIME)

    buffer = BytesIO()
    page_size = landscape(A4)
    margin = 15 * mm
    document = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=13 * mm,
        bottomMargin=20 * mm,
        title=title,
        author="Lechon De Jay",
        subject=f"{title} generated by the Lechon De Jay system",
    )
    styles = _styles()
    available_width = page_size[0] - 2 * margin
    logo = Image(str(LOGO_PATH), width=18 * mm, height=18 * mm)
    header = [
        logo,
        [
            Paragraph("LECHON DE JAY  |  MANAGEMENT REPORT", styles["brand"]),
            Paragraph(escape(title), styles["title"]),
        ],
    ]
    story = [
        Table(
            [header],
            colWidths=[20 * mm, available_width - 20 * mm],
            hAlign="LEFT",
            style=TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]),
        ),
        Paragraph(
            "Generated: "
            + escape(generated_at.strftime("%B %d, %Y at %I:%M %p PHT")),
            styles["metadata"],
        ),
    ]
    if start_date is not None and end_date is not None:
        story.append(
            Paragraph(
                f"Reporting period: {escape(str(start_date))} to {escape(str(end_date))}",
                styles["metadata"],
            )
        )
    else:
        story.append(
            Paragraph("Reporting period: Current inventory position", styles["metadata"])
        )
    story.append(Spacer(1, 10))

    for section in _report_sections(report_type, data):
        story.append(CondPageBreak(48))
        if len(section) == 2:
            section_title, summary_rows = section
            story.append(Paragraph(escape(section_title), styles["section"]))
            _summary_table(story, summary_rows, styles, available_width)
        else:
            section_title, rows, columns = section[:3]
            empty_message = (
                section[3]
                if len(section) > 3
                else "No records for the selected period."
            )
            _table(
                story,
                section_title,
                rows,
                columns,
                styles,
                available_width,
                empty_message,
            )

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(GRID)
        canvas.setLineWidth(0.5)
        canvas.line(margin, 14 * mm, page_size[0] - margin, 14 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, 9 * mm, "Lechon De Jay | Internal Report")
        canvas.restoreState()

    document.build(
        story,
        onFirstPage=draw_footer,
        onLaterPages=draw_footer,
        canvasmaker=_NumberedCanvas,
    )
    return buffer.getvalue()
