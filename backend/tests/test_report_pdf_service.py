from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.report_pdf_service import create_report_pdf


REPORTS = [
    (
        "sales",
        {
            "summary": {
                "total_transactions": 2,
                "completed_transactions": 2,
                "voided_transactions": 0,
                "refunded_transactions": 0,
                "gross_sales": Decimal("500.00"),
                "total_discounts": Decimal("25.00"),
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
                "order_count": 1,
            }
        ],
    ),
    (
        "inventory",
        [
            {
                "sku": "MEAL-001",
                "name": "Lechon Meal",
                "category_name": "Meals",
                "product_type": "Finished Good",
                "unit": "piece",
                "current_stock": Decimal("2.00"),
                "reorder_level": Decimal("5.00"),
                "status": "Available",
                "is_low_stock": 1,
            }
        ],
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


def test_unsupported_report_type_is_rejected():
    with pytest.raises(ValueError, match="Unsupported report type"):
        create_report_pdf("unknown", {})
