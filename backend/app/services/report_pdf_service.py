from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html import escape
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


PHILIPPINES_TIME = timezone(timedelta(hours=8), "PHT")
NAVY = colors.HexColor("#183153")
BLUE = colors.HexColor("#24527A")
PALE_BLUE = colors.HexColor("#EEF4FA")
PALE_AMBER = colors.HexColor("#FFF3D6")
GRID = colors.HexColor("#D7E0EA")
MUTED = colors.HexColor("#667085")
WHITE = colors.white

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
    if kind == "number":
        amount = _decimal(value)
        if amount is None:
            return escape(str(value))
        formatted = f"{amount:,.2f}"
        return formatted.rstrip("0").rstrip(".")
    if kind == "date":
        if isinstance(value, datetime):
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
        ),
        "body_cell": ParagraphStyle(
            "ReportBodyCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=9,
            textColor=NAVY,
        ),
        "empty_cell": ParagraphStyle(
            "ReportEmptyCell",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8,
            leading=10,
            textColor=MUTED,
        ),
    }


def _table(story, title, rows, columns, styles, available_width):
    story.append(Paragraph(escape(title), styles["section"]))
    data = [[Paragraph(escape(label), styles["header_cell"]) for label, _, _, _ in columns]]
    row_indices = []

    if rows:
        for row in rows:
            row_indices.append(len(data))
            data.append([
                Paragraph(_format_value(row.get(key), kind), styles["body_cell"])
                for _, key, kind, _ in columns
            ])
    else:
        data.append([
            Paragraph("No records for the selected period.", styles["empty_cell"])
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
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, BLUE),
        ("GRID", (0, 1), (-1, -1), 0.35, GRID),
    ]
    for column_index, (_, _, kind, _) in enumerate(columns):
        if kind in {"money", "number"}:
            table_style.append(
                ("ALIGN", (column_index, 1), (column_index, -1), "RIGHT")
            )
    if not rows:
        table_style.extend([
            ("SPAN", (0, 1), (-1, 1)),
            ("BACKGROUND", (0, 1), (-1, 1), PALE_BLUE),
        ])
    else:
        for row_index, row in zip(row_indices, rows):
            background = (
                PALE_AMBER
                if row.get("is_low_stock")
                else (WHITE if row_index % 2 else PALE_BLUE)
            )
            table_style.append(
                ("BACKGROUND", (0, row_index), (-1, row_index), background)
            )
    table.setStyle(TableStyle(table_style))
    story.extend([table, Spacer(1, 5)])


def _summary_table(story, rows, styles, available_width):
    data = [
        [
            Paragraph("Measure", styles["header_cell"]),
            Paragraph("Result", styles["header_cell"]),
        ]
    ]
    for label, value, kind in rows:
        data.append([
            Paragraph(escape(label), styles["body_cell"]),
            Paragraph(_format_value(value, kind), styles["body_cell"]),
        ])
    table = Table(data, colWidths=[available_width * 0.52, available_width * 0.48])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("GRID", (0, 1), (-1, -1), 0.35, GRID),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PALE_BLUE]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([table, Spacer(1, 6)])


def _report_sections(report_type, data):
    if report_type == "sales":
        summary = data.get("summary") or {}
        return [
            (
                "Sales Overview",
                [
                    ("All transactions", summary.get("total_transactions"), "number"),
                    ("Completed", summary.get("completed_transactions"), "number"),
                    ("Voided", summary.get("voided_transactions"), "number"),
                    ("Refunded", summary.get("refunded_transactions"), "number"),
                    ("Gross sales", summary.get("gross_sales"), "money"),
                    ("Discounts", summary.get("total_discounts"), "money"),
                    ("Net sales", summary.get("net_sales"), "money"),
                ],
            ),
            (
                "Daily Sales",
                data.get("daily_sales", []),
                [
                    ("Date", "sale_date", "date", 1.2),
                    ("Transactions", "transaction_count", "number", 0.8),
                    ("Gross Sales", "gross_sales", "money", 1.1),
                    ("Discounts", "discounts", "money", 1.1),
                    ("Net Sales", "net_sales", "money", 1.1),
                ],
            ),
            (
                "Sales by Payment Method",
                data.get("payment_methods", []),
                [
                    ("Payment Method", "method_name", "text", 2),
                    ("Transactions", "transaction_count", "number", 1),
                    ("Total Sales", "total_sales", "money", 1.4),
                ],
            ),
        ]
    if report_type == "product-performance":
        products = data if isinstance(data, list) else []
        units_sold = sum((_decimal(row.get("quantity_sold")) or Decimal(0) for row in products), Decimal(0))
        revenue = sum((_decimal(row.get("gross_revenue")) or Decimal(0) for row in products), Decimal(0))
        return [
            (
                "Performance Summary",
                [
                    ("Products sold", len(products), "number"),
                    ("Units sold", units_sold, "number"),
                    ("Gross revenue", revenue, "money"),
                ],
            ),
            (
                "Product Sales",
                products,
                [
                    ("SKU", "sku", "text", 1),
                    ("Product", "name", "text", 2.6),
                    ("Unit", "unit", "text", 0.8),
                    ("Qty Sold", "quantity_sold", "number", 1),
                    ("Gross Revenue", "gross_revenue", "money", 1.4),
                    ("Orders", "order_count", "number", 0.8),
                ],
            ),
        ]
    if report_type == "inventory":
        products = data if isinstance(data, list) else []
        low_stock = sum(1 for row in products if row.get("is_low_stock"))
        out_of_stock = sum(
            1 for row in products if (_decimal(row.get("current_stock")) or Decimal(0)) <= 0
        )
        return [
            (
                "Inventory Summary",
                [
                    ("Active products", len(products), "number"),
                    ("At or below reorder level", low_stock, "number"),
                    ("Out of stock", out_of_stock, "number"),
                ],
            ),
            (
                "Current Stock Position",
                products,
                [
                    ("SKU", "sku", "text", 0.9),
                    ("Product", "name", "text", 2.1),
                    ("Category", "category_name", "text", 1.2),
                    ("Type", "product_type", "text", 1.1),
                    ("Unit", "unit", "text", 0.7),
                    ("On Hand", "current_stock", "number", 0.9),
                    ("Reorder At", "reorder_level", "number", 0.9),
                    ("Status", "status", "text", 0.9),
                    ("Alert", "is_low_stock", "flag", 0.9),
                ],
            ),
        ]
    if report_type == "staff-cash":
        return [
            (
                "Cashier Sales",
                data.get("cashier_sales", []),
                [
                    ("Cashier", "full_name", "text", 2),
                    ("Transactions", "transaction_count", "number", 1),
                    ("Net Sales", "net_sales", "money", 1.3),
                ],
            ),
            (
                "Shift Cash Reconciliation",
                data.get("shift_cash", []),
                [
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
                    ("Total", "total_due", "money", 1),
                    ("Reason", "void_refund_reason", "text", 2),
                    ("Cashier", "processed_by", "text", 1.1),
                    ("Approved By", "approved_by", "text", 1.1),
                ],
            ),
            (
                "Discount Transactions",
                data.get("discount_exceptions", []),
                [
                    ("Order #", "order_number", "text", 0.9),
                    ("Date", "date_time", "date", 1.1),
                    ("Discount", "discount_type", "text", 1),
                    ("Discount Amount", "discount_amount", "money", 1.2),
                    ("Total Due", "total_due", "money", 1),
                    ("Cashier", "processed_by", "text", 1.5),
                ],
            ),
            (
                "Pending Approval Requests",
                data.get("pending_requests", []),
                [
                    ("Order #", "order_number", "text", 0.9),
                    ("Request", "request_type", "text", 0.8),
                    ("Requested By", "requested_by", "text", 1.2),
                    ("Reason", "reason", "text", 2),
                    ("Requested At", "requested_at", "date", 1.2),
                ],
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
            ),
        ]
    raise ValueError("Unsupported report type.")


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
    story = [
        Paragraph("LECHON DE JAY  |  MANAGEMENT REPORT", styles["brand"]),
        Paragraph(escape(title), styles["title"]),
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

    available_width = page_size[0] - 2 * margin
    for section in _report_sections(report_type, data):
        if len(section) == 2:
            section_title, summary_rows = section
            story.append(Paragraph(escape(section_title), styles["section"]))
            _summary_table(story, summary_rows, styles, available_width)
        else:
            section_title, rows, columns = section
            _table(story, section_title, rows, columns, styles, available_width)

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(GRID)
        canvas.setLineWidth(0.5)
        canvas.line(margin, 14 * mm, page_size[0] - margin, 14 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, 9 * mm, "Lechon De Jay | Internal Report")
        canvas.drawRightString(
            page_size[0] - margin,
            9 * mm,
            f"Page {doc.page}",
        )
        canvas.restoreState()

    document.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()
