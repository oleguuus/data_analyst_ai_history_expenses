from __future__ import annotations

import pytest

from app.services.data_processor import process_bank_statement


def test_process_bank_statement_detects_columns_and_anomalies() -> None:
    csv_data = """Transaction Date,Memo,Debit,Type
2026-03-01,Coffee Shop,-4.50,Food
2026-03-02,Salary,2000.00,Income
2026-03-03,Online Store A,-20.00,Shopping
2026-03-04,Online Store B,-22.00,Shopping
2026-03-05,Online Store C,-18.00,Shopping
2026-03-06,Online Store D,-21.00,Shopping
2026-03-06,Online Store E,-19.00,Shopping
2026-03-06,Online Store F,-20.00,Shopping
2026-03-06,Online Store G,-23.00,Shopping
2026-03-06,Online Store H,-17.00,Shopping
2026-03-06,Online Store I,-21.00,Shopping
2026-03-06,Online Store J,-22.00,Shopping
2026-03-06,Online Store K,-20.00,Shopping
2026-03-06,Online Store L,-19.00,Shopping
2026-03-06,Online Store M,-18.00,Shopping
2026-03-06,Online Store N,-21.00,Shopping
2026-03-07,Flagship Store,-500.00,Shopping
2026-03-08,Groceries,-35.00,Food
"""

    result = process_bank_statement(file_bytes=csv_data.encode("utf-8"), filename="statement.csv")

    expected_keys = {
        "period",
        "total_spent",
        "top_categories",
        "weekly_trend",
        "largest_purchases",
        "anomalies",
        "mom_category_deltas",
        "wow_category_deltas",
        "recurring_payments",
        "merchant_concentration",
        "spend_volatility",
        "budget_pressure",
        "refunds_summary",
        "fixed_vs_variable",
        "end_of_month_pressure",
        "forecast",
    }
    assert set(result.keys()) == expected_keys

    # Positive salary should be filtered out because expenses are mostly negative.
    assert result["total_spent"] == pytest.approx(820.5, rel=1e-3)
    assert result["period"] == "2026-03-01 to 2026-03-08"

    assert result["top_categories"][0]["name"] == "Shopping"
    assert result["top_categories"][0]["amount"] == pytest.approx(781.0, rel=1e-3)

    assert result["largest_purchases"][0]["description"] == "Flagship Store"
    assert result["largest_purchases"][0]["amount"] == pytest.approx(500.0, rel=1e-3)

    anomalies = result["anomalies"]
    assert len(anomalies) >= 1
    assert anomalies[0]["description"] == "Flagship Store"
    assert anomalies[0]["reason"] == "Higher than category mean + 2*std"
    assert "severity_score" in anomalies[0]
    assert "excess_amount" in anomalies[0]


def test_process_bank_statement_raises_for_more_than_5000_rows() -> None:
    lines = ["Transaction Date,Memo,Debit,Type"]
    for idx in range(5001):
        day = (idx % 28) + 1
        lines.append(f"2026-03-{day:02d},Purchase {idx},-1.00,Misc")

    content = "\n".join(lines).encode("utf-8")

    with pytest.raises(ValueError, match="Файл слишком большой. Максимум 5000 строк для MVP."):
        process_bank_statement(file_bytes=content, filename="huge_statement.csv")


def test_weekly_trend_does_not_contain_zero_weeks() -> None:
    csv_data = """Date,Description,Amount,Category
2026-01-01,Expense A,100.00,Food
2026-01-28,Expense B,50.00,Food
"""

    result = process_bank_statement(file_bytes=csv_data.encode("utf-8"), filename="statement.csv")

    assert len(result["weekly_trend"]) >= 1
    assert all(week_item["amount"] > 0 for week_item in result["weekly_trend"])
    assert all("top_category" in week_item for week_item in result["weekly_trend"])


def test_filter_transfer_categories_and_custom_exclusions() -> None:
    csv_data = """Date,Description,Amount,Category
2026-01-01,Transfer A,1000.00,Перевод с карты
2026-01-02,Coffee,200.00,Рестораны и кафе
2026-01-03,Taxi,300.00,Транспорт
"""

    result = process_bank_statement(
        file_bytes=csv_data.encode("utf-8"),
        filename="statement.csv",
        include_transfer_operations=False,
        exclude_categories=["Транспорт"],
        monthly_income=1000,
    )

    assert result["total_spent"] == pytest.approx(200.0, rel=1e-3)
    assert result["top_categories"][0]["name"] == "Рестораны и кафе"
    assert result["weekly_trend"][0]["top_category"] == "Рестораны и кафе"
    assert result["budget_pressure"]["monthly_income"] == 1000
    assert result["budget_pressure"]["spent_income_ratio_pct"] is not None
