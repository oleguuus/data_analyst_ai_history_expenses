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
    assert anomalies[0]["reason"] == "3x higher than average in this category"


def test_process_bank_statement_raises_for_more_than_5000_rows() -> None:
    lines = ["Transaction Date,Memo,Debit,Type"]
    for idx in range(5001):
        day = (idx % 28) + 1
        lines.append(f"2026-03-{day:02d},Purchase {idx},-1.00,Misc")

    content = "\n".join(lines).encode("utf-8")

    with pytest.raises(ValueError, match="Файл слишком большой. Максимум 5000 строк для MVP."):
        process_bank_statement(file_bytes=content, filename="huge_statement.csv")
