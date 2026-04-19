from __future__ import annotations

import io
from collections.abc import Iterable

import pandas as pd


DATE_CANDIDATES = ["date", "transaction date", "post date", "дата", "posting date"]
AMOUNT_CANDIDATES = ["amount", "сумма", "debit", "value", "transaction amount"]
DESCRIPTION_CANDIDATES = ["description", "memo", "payee", "описание", "name", "details"]
CATEGORY_CANDIDATES = ["category", "категория", "type", "group"]
DEFAULT_TRANSFER_CATEGORIES = {
    "перевод с карты",
    "перевод сбп",
    "внутренний перевод",
    "перевод",
    "переводы",
}


def _normalize_column_name(value: str) -> str:
    return " ".join(str(value).strip().lower().split())


def _find_column(columns: Iterable[str], candidates: list[str]) -> str | None:
    normalized = {_normalize_column_name(col): col for col in columns}

    for candidate in candidates:
        if candidate in normalized:
            return normalized[candidate]

    for candidate in candidates:
        for normalized_name, original_name in normalized.items():
            if candidate in normalized_name:
                return original_name

    return None


def _parse_amount_series(series: pd.Series) -> pd.Series:
    cleaned = (
        series.astype(str)
        .str.replace(r"[^\d,.-]", "", regex=True)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _read_statement_df(file_bytes: bytes, filename: str) -> pd.DataFrame:
    stream = io.BytesIO(file_bytes)
    lowered = filename.lower()

    if lowered.endswith(".csv"):
        # sep=None lets pandas detect ',' or ';' for most real-world bank exports.
        return pd.read_csv(stream, sep=None, engine="python")

    if lowered.endswith(".xls") or lowered.endswith(".xlsx"):
        return pd.read_excel(stream)

    raise ValueError("Поддерживаются только CSV и Excel файлы")


def process_bank_statement(
    file_bytes: bytes,
    filename: str,
    include_transfer_operations: bool = True,
    exclude_categories: list[str] | None = None,
) -> dict:
    df = _read_statement_df(file_bytes=file_bytes, filename=filename)

    date_col = _find_column(df.columns, DATE_CANDIDATES)
    amount_col = _find_column(df.columns, AMOUNT_CANDIDATES)
    description_col = _find_column(df.columns, DESCRIPTION_CANDIDATES)
    category_col = _find_column(df.columns, CATEGORY_CANDIDATES)

    if not date_col or not amount_col or not description_col:
        raise ValueError("Не удалось распознать обязательные колонки: Date, Amount, Description")

    normalized = pd.DataFrame(
        {
            "Date": df[date_col],
            "Amount": df[amount_col],
            "Description": df[description_col],
            "Category": df[category_col] if category_col else "Uncategorized",
        }
    ).copy()

    normalized["Category"] = normalized["Category"].fillna("Uncategorized").replace("", "Uncategorized")
    normalized["Date"] = pd.to_datetime(normalized["Date"], errors="coerce")
    normalized["Amount"] = _parse_amount_series(normalized["Amount"])

    normalized = normalized.dropna(subset=["Date", "Amount"]).copy()

    if normalized.empty:
        raise ValueError("Не найдено валидных транзакций")

    negatives_count = int((normalized["Amount"] < 0).sum())
    positives_count = int((normalized["Amount"] > 0).sum())

    # If negatives dominate, statement is likely signed as expenses<0 and income>0.
    if negatives_count > positives_count:
        expenses = normalized[normalized["Amount"] < 0].copy()
        expenses.loc[:, "Amount"] = expenses["Amount"].abs()
    else:
        expenses = normalized[normalized["Amount"] > 0].copy()

    if expenses.empty:
        raise ValueError("Не найдено валидных транзакций")

    categories_to_exclude: set[str] = set()
    if not include_transfer_operations:
        categories_to_exclude.update(DEFAULT_TRANSFER_CATEGORIES)
    if exclude_categories:
        categories_to_exclude.update({category.strip().casefold() for category in exclude_categories if category.strip()})

    if categories_to_exclude:
        category_casefold = expenses["Category"].astype(str).str.casefold()
        expenses = expenses[~category_casefold.isin(categories_to_exclude)].copy()

    if expenses.empty:
        raise ValueError("Не найдено валидных транзакций после фильтрации категорий")

    if len(expenses) > 5000:
        raise ValueError("Файл слишком большой. Максимум 5000 строк для MVP.")

    total_spent = float(round(expenses["Amount"].sum(), 2))
    period_start = expenses["Date"].min().date().isoformat()
    period_end = expenses["Date"].max().date().isoformat()

    by_category = (
        expenses.groupby("Category", dropna=False, as_index=False)["Amount"]
        .sum()
        .sort_values("Amount", ascending=False)
    )
    top_categories_df = by_category.head(10).copy()
    top_categories_df["percentage"] = (top_categories_df["Amount"] / total_spent * 100).fillna(0)
    top_categories = [
        {
            "name": str(row["Category"]),
            "amount": float(round(row["Amount"], 2)),
            "percentage": float(round(row["percentage"], 2)),
        }
        for _, row in top_categories_df.iterrows()
    ]

    weekly_df = (
        expenses.groupby(pd.Grouper(key="Date", freq="W-MON"))["Amount"]
        .sum()
        .reset_index()
        .sort_values("Date")
    )
    weekly_df = weekly_df[weekly_df["Amount"] > 0].copy()

    weekly_category_df = (
        expenses.groupby([pd.Grouper(key="Date", freq="W-MON"), "Category"], as_index=False)["Amount"]
        .sum()
        .sort_values(["Date", "Amount"], ascending=[True, False])
    )
    weekly_top_category_df = weekly_category_df.drop_duplicates(subset=["Date"], keep="first").rename(
        columns={"Category": "top_category", "Amount": "top_category_amount"}
    )
    weekly_df = weekly_df.merge(
        weekly_top_category_df[["Date", "top_category", "top_category_amount"]],
        on="Date",
        how="left",
    )

    weekly_trend = [
        {
            "week": row["Date"].date().isoformat(),
            "amount": float(round(row["Amount"], 2)),
            "top_category": str(row["top_category"]) if pd.notna(row["top_category"]) else "Uncategorized",
        }
        for _, row in weekly_df.iterrows()
    ]

    largest_df = expenses.sort_values("Amount", ascending=False).head(5).copy()
    largest_purchases = [
        {
            "date": row["Date"].date().isoformat(),
            "description": str(row["Description"]),
            "category": str(row["Category"]),
            "amount": float(round(row["Amount"], 2)),
        }
        for _, row in largest_df.iterrows()
    ]

    category_stats = expenses.groupby("Category")["Amount"].agg(["mean", "std"]).rename(
        columns={"mean": "cat_mean", "std": "cat_std"}
    )
    anomalies_df = expenses.join(category_stats, on="Category")
    anomalies_df["cat_std"] = anomalies_df["cat_std"].fillna(0)
    # Keep anomaly rule deterministic and compact for downstream LLM prompting.
    anomalies_df["threshold"] = anomalies_df["cat_mean"] + (2 * anomalies_df["cat_std"])
    anomalies_df = anomalies_df[
        (anomalies_df["Amount"] > 50) & (anomalies_df["Amount"] > anomalies_df["threshold"])
    ].copy()
    anomalies_df = anomalies_df.sort_values("Amount", ascending=False)

    anomalies = [
        {
            "date": row["Date"].date().isoformat(),
            "description": str(row["Description"]),
            "category": str(row["Category"]),
            "amount": float(round(row["Amount"], 2)),
            "reason": "Higher than category mean + 2*std",
        }
        for _, row in anomalies_df.iterrows()
    ]

    return {
        "period": f"{period_start} to {period_end}",
        "total_spent": total_spent,
        "top_categories": top_categories,
        "weekly_trend": weekly_trend,
        "largest_purchases": largest_purchases,
        "anomalies": anomalies,
    }
