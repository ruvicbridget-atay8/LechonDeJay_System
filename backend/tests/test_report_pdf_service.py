from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re

import pytest

from app.services.report_pdf_service import (
    BODY_TEXT,
    LOGO_PATH,
    WHITE,
    _styles,
    _summary_table,
    _table,
    _format_value,
    _report_sections,
    create_report_pdf,
)


def test_report_logo_is_resolved_from_backend_assets():
    expected_logo = Path(__file__).resolve().parents[1] / "assets" / "logo.png"

    assert LOGO_PATH == expected_logo
    assert LOGO_PATH.is_file()


REPORTS = [
    (
        "sales",
        {
            "summary": {
                "total_transactions": 2,
                "completed_transactions": 2,
                "voided_transactions": 0,
                "refunded_transactions": 0,
                "partial_voided_transactions": 0,
                "gross_sales": Decimal("500.00"),
                "total_discounts": Decimal("25.00"),
                "voided_amounts": Decimal("10.00"),
                "refunded_amounts": Decimal("15.00"),
                "net_sales": Decimal("475.00"),
            },
            "daily_sales": [],
            "payment_methods": [],
        },
    ),
    (
        "product-performance",
        [
            {
                "sku": "MEAL-001",
                "name": "Lechon & Rice",
                "unit": "piece",
                "quantity_sold": Decimal("2.00"),
                "gross_revenue": Decimal("250.00"),
                "category_name": "Meals",
                "order_count": 1,
            }
        ],
    ),
    (
        "inventory",
        {
            "products": [
                {
                    "sku": "RM-001",
                    "name": "Raw Material",
                    "category_name": "Raw Materials",
                    "product_type": "Raw Material",
                    "unit": "kg",
                    "current_stock": Decimal("8.00"),
                    "reorder_level": Decimal("5.00"),
                    "status": "Available",
                    "expiry_date": None,
                },
                {
                    "sku": "FG-001",
                    "name": "Low Stock Product",
                    "category_name": "Meals",
                    "product_type": "Finished Good",
                    "unit": "piece",
                    "current_stock": Decimal("2.00"),
                    "reorder_level": Decimal("5.00"),
                    "status": "Available",
                    "expiry_date": None,
                },
                {
                    "sku": "FG-002",
                    "name": "Out of Stock Product",
                    "category_name": "Meals",
                    "product_type": "Finished Good",
                    "unit": "piece",
                    "current_stock": Decimal("0.00"),
                    "reorder_level": Decimal("5.00"),
                    "status": "Unavailable",
                    "expiry_date": None,
                },
            ],
            "stock_movements": [
                {
                    "movement_id": 41,
                    "date_time": datetime(2026, 11, 12, 12),
                    "sku": "RM-001",
                    "product_name": "Raw Material",
                    "unit": "kg",
                    "movement_type": "Stock In",
                    "quantity": Decimal("2.00"),
                    "reason": "Delivery",
                    "staff_name": "Test Admin",
                    "expiry_date": datetime(2027, 1, 1).date(),
                },
                {
                    "movement_id": 42,
                    "date_time": datetime(2026, 11, 13, 12),
                    "sku": "FG-001",
                    "product_name": "Low Stock Product",
                    "unit": "piece",
                    "movement_type": "Stock In",
                    "quantity": Decimal("1.00"),
                    "reason": "Void Reversal",
                    "transaction_id": 12,
                    "line_no": 2,
                    "approval_request_id": 17,
                    "staff_name": "Test Admin",
                },
                {
                    "movement_id": 43,
                    "date_time": datetime(2026, 11, 14, 12),
                    "sku": "FG-001",
                    "product_name": "Low Stock Product",
                    "unit": "piece",
                    "movement_type": "Stock Out",
                    "quantity": Decimal("1.00"),
                    "reason": "Sale",
                    "transaction_id": 12,
                    "line_no": 2,
                    "staff_name": "Test Cashier",
                },
                {
                    "movement_id": 44,
                    "date_time": datetime(2026, 11, 15, 12),
                    "sku": "FG-001",
                    "product_name": "Low Stock Product",
                    "unit": "piece",
                    "movement_type": "Adjustment",
                    "quantity": Decimal("-0.50"),
                    "reason": "Count Correction",
                    "staff_name": "Test Admin",
                },
            ],
            "stock_batches": [{
                "batch_id": 9,
                "sku": "RM-001",
                "product_name": "Raw Material",
                "product_type": "Raw Material",
                "received_at": datetime(2026, 11, 12, 12),
                "expiry_date": datetime(2027, 1, 1).date(),
                "quantity_received": Decimal("10.00"),
                "quantity_remaining": Decimal("8.00"),
                "source_movement_id": 41,
                "received_by": "Test Admin",
            }],
        },
    ),
    ("staff-cash", {"cashier_sales": [], "shift_cash": []}),
    (
        "exceptions",
        {
            "voids_refunds": [],
            "discount_exceptions": [],
            "pending_requests": [],
            "stock_movements": [],
        },
    ),
]


@pytest.mark.parametrize("report_type,data", REPORTS)
def test_each_report_type_generates_a_pdf(report_type, data):
    pdf = create_report_pdf(
        report_type,
        data,
        start_date="2026-11-01",
        end_date="2026-11-30",
        generated_at=datetime(
            2026, 12, 1, 22, 30, tzinfo=timezone(timedelta(hours=8))
        ),
    )

    assert pdf.startswith(b"%PDF-")
    assert pdf.endswith(b"%%EOF\n")
    assert len(pdf) > 1000
    assert b"/Subtype /Image" in pdf


def test_unsupported_report_type_is_rejected():
    with pytest.raises(ValueError, match="Unsupported report type"):
        create_report_pdf("unknown", {})


def test_pdf_datetime_values_are_formatted_in_philippines_time():
    assert _format_value(
        datetime(2026, 11, 1, 0, 0),
        "date",
    ) == "Nov 01, 2026 08:00 AM"
    assert _format_value(Decimal("55.813953"), "percent") == "55.81%"


def test_product_performance_pdf_contains_category_column():
    sections = _report_sections(
        "product-performance",
        [{
            "sku": "MEAL-001",
            "name": "Lechon Meal",
            "category_name": "Meals",
            "unit": "piece",
            "quantity_sold": 1,
            "voided_quantity": 1,
            "voided_amount": Decimal("25.00"),
            "gross_revenue": Decimal("125.00"),
            "order_count": 1,
        }],
    )
    product_columns = sections[1][2]

    assert ("Category", "category_name", "text", 1.5) in product_columns


def test_inventory_pdf_has_separate_mutually_exclusive_stock_tables():
    sections = _report_sections("inventory", {
        "products": [
            {"sku": "NORMAL", "current_stock": 6, "reorder_level": 5},
            {"sku": "LOW", "current_stock": 5, "reorder_level": 5},
            {"sku": "OUT", "current_stock": 0, "reorder_level": 5},
        ],
        "stock_movements": [
            {"movement_id": 1, "movement_type": "Stock In", "reason": "Delivery"},
            {"movement_id": 2, "movement_type": "Stock In", "reason": "Void Reversal"},
            {"movement_id": 3, "movement_type": "Stock Out", "reason": "Sale"},
            {"movement_id": 4, "movement_type": "Adjustment", "reason": "Count Correction"},
        ],
        "stock_batches": [],
    })

    section_by_title = {section[0]: section for section in sections}
    expected_titles = [
        "Inventory Summary",
        "Normal Stock Items",
        "Low Stock Items",
        "Out of Stock Items",
        "Stock In Transactions",
        "Stock Out Transactions",
        "Stock Restoration Transactions",
        "Stock Adjustments",
        "FIFO Stock Batch Details",
    ]
    assert [section[0] for section in sections] == expected_titles
    assert [len(section_by_title[title][1]) for title in expected_titles[1:4]] == [1, 1, 1]
    assert len(section_by_title["Stock In Transactions"][1]) == 1
    assert len(section_by_title["Stock Restoration Transactions"][1]) == 1
    assert len(section_by_title["Stock Out Transactions"][1]) == 1
    assert len(section_by_title["Stock Adjustments"][1]) == 1
    summary = section_by_title["Inventory Summary"][1]
    counts = {label: value for label, value, _ in summary}
    assert counts["Normal Stock Items"] == len(section_by_title["Normal Stock Items"][1])
    assert counts["Low Stock Items"] == len(section_by_title["Low Stock Items"][1])
    assert counts["Out of Stock Items"] == len(section_by_title["Out of Stock Items"][1])
    assert counts["Stock In Transactions (deliveries)"] == len(
        section_by_title["Stock In Transactions"][1]
    )
    assert counts["Stock Out Transactions"] == len(
        section_by_title["Stock Out Transactions"][1]
    )
    assert counts["Stock Restoration Transactions"] == len(
        section_by_title["Stock Restoration Transactions"][1]
    )
    assert counts["Stock Adjustments"] == len(section_by_title["Stock Adjustments"][1])
    assert counts["FIFO stock batches"] == len(section_by_title["FIFO Stock Batch Details"][1])
    assert sum(counts[label] for label in expected_titles[1:4]) == counts["Tracked products"]


def test_report_table_uses_white_body_rows_and_dark_text():
    sections = _report_sections(
        "product-performance",
        [{
            "sku": "MEAL-001",
            "name": "Lechon Meal",
            "category_name": "Meals",
            "unit": "piece",
            "quantity_sold": 1,
            "gross_revenue": Decimal("125.00"),
            "order_count": 1,
        }],
    )
    story = []
    _table(story, "Product Sales", sections[1][1], sections[1][2], _styles(), 500)
    table = story[1]
    backgrounds = [
        command
        for command in table._bkgrndcmds
        if command[0] == "BACKGROUND" and command[1][1] > 0
    ]

    assert backgrounds
    assert all(command[-1] == WHITE for command in backgrounds)
    assert _styles()["body_cell"].textColor == BODY_TEXT


def test_empty_table_keeps_headers_full_width_and_italic_message():
    story = []
    table = _table(
        story,
        "Empty section",
        [],
        [("Description", "description", "text", 2), ("Count", "count", "number", 1)],
        _styles(),
        500,
        "No entries.",
    )

    assert table.repeatRows == 1
    assert sum(table._colWidths) == pytest.approx(500)
    assert table._cellvalues[1][0].getPlainText() == "No entries."
    assert table._cellvalues[1][0].style.fontName == "Helvetica-Oblique"
    assert table._cellvalues[0][1].style.alignment != table._cellvalues[0][0].style.alignment
    assert table._cellvalues[1][1] == ""
    assert ("SPAN", (0, 1), (-1, 1)) in table._spanCmds


@pytest.mark.parametrize("report_type,data", REPORTS)
def test_all_report_tables_use_the_same_content_width(report_type, data):
    styles = _styles()
    sections = _report_sections(report_type, data)
    table_widths = []
    for section in sections:
        if len(section) == 2:
            summary_rows = section[1]
            table = _summary_table([], summary_rows, styles, 500)
        else:
            title, rows, columns = section[:3]
            table = _table([], title, rows, columns, styles, 500)
        table_widths.append(sum(table._colWidths))

    assert table_widths
    assert all(width == pytest.approx(500) for width in table_widths)


def test_sales_pdf_distinguishes_partial_void_subset_and_refunds():
    sections = _report_sections("sales", {"summary": {
        "completed_transactions": 2,
        "partial_voided_transactions": 1,
        "refunded_transactions": 1,
        "refunded_amounts": Decimal("25.00"),
    }})
    transaction_labels = [row[0] for row in sections[1][1]]

    assert "Fully completed transactions" in transaction_labels
    assert "Partially voided transactions" in transaction_labels
    assert "Fully voided transactions" in transaction_labels
    assert "Refunded transactions" in transaction_labels


def test_sales_pdf_reconciles_mixed_status_transaction_details():
    transactions = [
        {
            "order_number": "LDJ-101",
            "date_time": datetime(2026, 11, 1, 1),
            "processed_by": "Cashier One",
            "payment_method": "Cash",
            "gross_amount": Decimal("100.00"),
            "discount_amount": Decimal("10.00"),
            "voided_amount": Decimal("0.00"),
            "refunded_amount": Decimal("0.00"),
            "net_amount": Decimal("90.00"),
            "status": "Completed",
        },
        {
            "order_number": "LDJ-102",
            "date_time": datetime(2026, 11, 1, 2),
            "processed_by": "Cashier Two",
            "payment_method": "Card",
            "gross_amount": Decimal("200.00"),
            "discount_amount": Decimal("20.00"),
            "voided_amount": Decimal("30.00"),
            "refunded_amount": Decimal("0.00"),
            "net_amount": Decimal("150.00"),
            "status": "Completed",
        },
        {
            "order_number": "LDJ-103",
            "date_time": datetime(2026, 11, 1, 3),
            "processed_by": "Cashier One",
            "payment_method": "Cash",
            "gross_amount": Decimal("50.00"),
            "discount_amount": Decimal("0.00"),
            "voided_amount": Decimal("50.00"),
            "refunded_amount": Decimal("0.00"),
            "net_amount": Decimal("0.00"),
            "status": "Voided",
        },
        {
            "order_number": "LDJ-104",
            "date_time": datetime(2026, 11, 1, 4),
            "processed_by": "Cashier Two",
            "payment_method": "Card",
            "gross_amount": Decimal("80.00"),
            "discount_amount": Decimal("0.00"),
            "voided_amount": Decimal("20.00"),
            "refunded_amount": Decimal("60.00"),
            "net_amount": Decimal("0.00"),
            "status": "Refunded",
        },
    ]
    data = {
        "summary": {
            "total_transactions": 4,
            "completed_transactions": 2,
            "fully_completed_transactions": 1,
            "partial_voided_transactions": 1,
            "voided_transactions": 1,
            "refunded_transactions": 1,
            "gross_sales": Decimal("430.00"),
            "total_discounts": Decimal("30.00"),
            "voided_amounts": Decimal("100.00"),
            "refunded_amounts": Decimal("60.00"),
            "net_sales": Decimal("240.00"),
        },
        "daily_sales": [{
            "sale_date": datetime(2026, 11, 1).date(),
            "transaction_count": 4,
            "gross_sales": Decimal("430.00"),
            "discounts": Decimal("30.00"),
            "voided_amounts": Decimal("100.00"),
            "net_sales": Decimal("240.00"),
            "refunded_amounts": Decimal("60.00"),
        }],
        "payment_methods": [
            {"method_name": "Cash", "transaction_count": 1, "total_sales": Decimal("90.00")},
            {"method_name": "Card", "transaction_count": 1, "total_sales": Decimal("150.00")},
        ],
        "transactions": transactions,
    }

    sections = _report_sections("sales", data)
    sections_by_title = {section[0]: section for section in sections}
    financial = dict((label, value) for label, value, _ in sections_by_title["Financial Summary"][1])
    transaction_counts = dict(
        (label, value) for label, value, _ in sections_by_title["Transaction Summary"][1]
    )
    indicators = dict(
        (label, value) for label, value, _ in sections_by_title["Sales Performance Indicators"][1]
    )

    assert len(sections_by_title["Detailed Sales Transactions"][1]) == 4
    assert sum(
        value
        for label, value in transaction_counts.items()
        if label != "Total transactions"
    ) == transaction_counts["Total transactions"]
    assert transaction_counts == {
        "Total transactions": 4,
        "Fully completed transactions": 1,
        "Partially voided transactions": 1,
        "Fully voided transactions": 1,
        "Refunded transactions": 1,
    }
    assert financial["Gross sales (all transaction statuses)"] == sum(
        row["gross_amount"] for row in transactions
    )
    assert financial["Total discounts"] == sum(row["discount_amount"] for row in transactions)
    assert financial["Total voided amount"] == sum(row["voided_amount"] for row in transactions)
    assert financial["Total refunded amount"] == sum(row["refunded_amount"] for row in transactions)
    assert financial["Net sales"] == sum(row["net_amount"] for row in transactions)
    assert financial["Net sales"] == (
        financial["Gross sales (all transaction statuses)"]
        - financial["Total discounts"]
        - financial["Total voided amount"]
        - financial["Total refunded amount"]
    )
    assert indicators["Average net sale per completed transaction"] == Decimal("120.00")
    assert indicators["Net sales retention (net sales / gross sales)"] == (
        Decimal("240.00") / Decimal("430.00") * 100
    )
    assert "not calculated" in indicators["Profit margin"].lower()
    assert sections_by_title["Daily Sales"][1][0]["net_sales"] == financial["Net sales"]
    assert sum(row["total_sales"] for row in sections_by_title["Sales by Payment Method"][1]) == (
        financial["Net sales"]
    )
    assert [column[0] for column in sections_by_title["Detailed Sales Transactions"][2]] == [
        "Order #", "Date and Time (PHT)", "Processed By", "Payment Method",
        "Gross", "Discount", "Voided", "Refunded", "Net", "Status",
    ]

    pdf = create_report_pdf("sales", data, "2026-11-01", "2026-11-01")
    assert pdf.startswith(b"%PDF-")
    assert b"/Subtype /Image" in pdf


def test_sales_pdf_empty_dataset_handles_zero_denominators_and_empty_table():
    data = {
        "summary": {
            "total_transactions": 0,
            "completed_transactions": 0,
            "fully_completed_transactions": 0,
            "partial_voided_transactions": 0,
            "voided_transactions": 0,
            "refunded_transactions": 0,
            "gross_sales": Decimal("0.00"),
            "total_discounts": Decimal("0.00"),
            "voided_amounts": Decimal("0.00"),
            "refunded_amounts": Decimal("0.00"),
            "net_sales": Decimal("0.00"),
        },
        "daily_sales": [],
        "payment_methods": [],
        "transactions": [],
    }
    sections = _report_sections("sales", data)
    indicators = dict(
        (label, value)
        for label, value, _ in sections[2][1]
    )

    assert indicators["Average net sale per completed transaction"] == Decimal(0)
    assert indicators["Net sales retention (net sales / gross sales)"] == Decimal(0)
    assert sections[5][1] == []
    assert sections[5][3] == "No transactions for the selected period."
    pdf = create_report_pdf("sales", data, "2026-11-01", "2026-11-30")
    assert pdf.startswith(b"%PDF-")


def test_sales_pdf_paginates_large_transaction_details():
    transactions = [
        {
            "order_number": "LDJ-{}".format(index),
            "date_time": datetime(2026, 11, 1, 1),
            "processed_by": "Sample Cashier",
            "payment_method": "Cash",
            "gross_amount": Decimal("1.00"),
            "discount_amount": Decimal("0.00"),
            "voided_amount": Decimal("0.00"),
            "refunded_amount": Decimal("0.00"),
            "net_amount": Decimal("1.00"),
            "status": "Completed",
        }
        for index in range(1, 101)
    ]
    data = {
        "summary": {
            "total_transactions": 100,
            "completed_transactions": 100,
            "partial_voided_transactions": 0,
            "voided_transactions": 0,
            "refunded_transactions": 0,
            "gross_sales": Decimal("100.00"),
            "total_discounts": Decimal("0.00"),
            "voided_amounts": Decimal("0.00"),
            "refunded_amounts": Decimal("0.00"),
            "net_sales": Decimal("100.00"),
        },
        "daily_sales": [],
        "payment_methods": [],
        "transactions": transactions,
    }

    pdf = create_report_pdf("sales", data, "2026-11-01", "2026-11-30")
    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf))

    assert pdf.startswith(b"%PDF-")
    assert page_count >= 2
