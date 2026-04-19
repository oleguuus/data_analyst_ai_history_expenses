from __future__ import annotations

import io
import re
from collections.abc import Iterable

import numpy as np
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
REFUND_KEYWORDS = {"refund", "chargeback", "возврат", "reversal"}
FIXED_COST_KEYWORDS = {
    "аренда",
    "rent",
    "internet",
    "интернет",
    "mobile",
    "связь",
    "subscription",
    "подпис",
    "utility",
    "коммун",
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


def _round2(value: float) -> float:
    return float(round(float(value), 2))


def _safe_pct(delta: float, base: float) -> float | None:
    if base == 0:
        return None
    return _round2((delta / base) * 100)


def _extract_merchant(description: str) -> str:
    text = str(description).casefold()
    text = re.sub(r"операция по карте.*$", "", text).strip()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "unknown"
    tokens = text.split(" ")
    return " ".join(tokens[:4])


def _is_refund(description: str) -> bool:
    text = str(description).casefold()
    return any(keyword in text for keyword in REFUND_KEYWORDS)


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
    monthly_income: float | None = None,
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
    normalized["Description"] = normalized["Description"].fillna("").astype(str)

    normalized = normalized.dropna(subset=["Date", "Amount"]).copy()

    if normalized.empty:
        raise ValueError("Не найдено валидных транзакций")

    normalized["is_refund"] = normalized["Description"].map(_is_refund)
    refunds_df = normalized[normalized["is_refund"]].copy()
    refunds_summary = {
        "count": int(len(refunds_df)),
        "total_amount": _round2(refunds_df["Amount"].abs().sum()) if len(refunds_df) else 0.0,
    }
    normalized = normalized[~normalized["is_refund"]].copy()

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

    expenses["Merchant"] = expenses["Description"].map(_extract_merchant)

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
    anomalies_df["severity_score"] = anomalies_df["Amount"] / anomalies_df["threshold"].replace(0, np.nan)
    anomalies_df["severity_score"] = anomalies_df["severity_score"].replace([np.inf, -np.inf], np.nan).fillna(0)
    anomalies_df["excess_amount"] = anomalies_df["Amount"] - anomalies_df["threshold"]

    anomalies = [
        {
            "date": row["Date"].date().isoformat(),
            "description": str(row["Description"]),
            "category": str(row["Category"]),
            "amount": _round2(row["Amount"]),
            "severity_score": _round2(row["severity_score"]),
            "excess_amount": _round2(row["excess_amount"]),
            "reason": "Higher than category mean + 2*std",
        }
        for _, row in anomalies_df.iterrows()
    ]

    monthly_totals = (
        expenses.set_index("Date")
        .resample("MS")["Amount"]
        .sum()
        .reset_index()
        .sort_values("Date")
    )
    weekly_totals = (
        expenses.set_index("Date")
        .resample("W-MON")["Amount"]
        .sum()
        .reset_index()
        .sort_values("Date")
    )

    mom_category_deltas: list[dict] = []
    wow_category_deltas: list[dict] = []

    monthly_by_cat = (
        expenses.groupby([pd.Grouper(key="Date", freq="MS"), "Category"], as_index=False)["Amount"]
        .sum()
        .sort_values("Date")
    )
    if monthly_totals["Date"].nunique() >= 2:
        last_month = monthly_totals["Date"].max()
        prev_month = monthly_totals["Date"].nlargest(2).iloc[-1]
        curr = monthly_by_cat[monthly_by_cat["Date"] == last_month][["Category", "Amount"]].rename(
            columns={"Amount": "current_amount"}
        )
        prev = monthly_by_cat[monthly_by_cat["Date"] == prev_month][["Category", "Amount"]].rename(
            columns={"Amount": "previous_amount"}
        )
        delta_df = curr.merge(prev, on="Category", how="outer").fillna(0)
        delta_df["delta_abs"] = delta_df["current_amount"] - delta_df["previous_amount"]
        delta_df = delta_df.sort_values("delta_abs", ascending=False)
        mom_category_deltas = [
            {
                "category": str(row["Category"]),
                "current_month": last_month.date().isoformat(),
                "previous_month": prev_month.date().isoformat(),
                "current_amount": _round2(row["current_amount"]),
                "previous_amount": _round2(row["previous_amount"]),
                "delta_abs": _round2(row["delta_abs"]),
                "delta_pct": _safe_pct(row["delta_abs"], row["previous_amount"]),
            }
            for _, row in delta_df.iterrows()
        ]

    weekly_by_cat = (
        expenses.groupby([pd.Grouper(key="Date", freq="W-MON"), "Category"], as_index=False)["Amount"]
        .sum()
        .sort_values("Date")
    )
    if weekly_totals["Date"].nunique() >= 2:
        last_week = weekly_totals["Date"].max()
        prev_week = weekly_totals["Date"].nlargest(2).iloc[-1]
        curr_w = weekly_by_cat[weekly_by_cat["Date"] == last_week][["Category", "Amount"]].rename(
            columns={"Amount": "current_amount"}
        )
        prev_w = weekly_by_cat[weekly_by_cat["Date"] == prev_week][["Category", "Amount"]].rename(
            columns={"Amount": "previous_amount"}
        )
        wow_df = curr_w.merge(prev_w, on="Category", how="outer").fillna(0)
        wow_df["delta_abs"] = wow_df["current_amount"] - wow_df["previous_amount"]
        wow_df = wow_df.sort_values("delta_abs", ascending=False)
        wow_category_deltas = [
            {
                "category": str(row["Category"]),
                "current_week": last_week.date().isoformat(),
                "previous_week": prev_week.date().isoformat(),
                "current_amount": _round2(row["current_amount"]),
                "previous_amount": _round2(row["previous_amount"]),
                "delta_abs": _round2(row["delta_abs"]),
                "delta_pct": _safe_pct(row["delta_abs"], row["previous_amount"]),
            }
            for _, row in wow_df.iterrows()
        ]

    recurring_payments: list[dict] = []
    recurring_candidates = expenses.groupby(["Merchant", "Category"]).agg(
        occurrences=("Amount", "count"),
        avg_amount=("Amount", "mean"),
        amount_std=("Amount", "std"),
    )
    recurring_candidates = recurring_candidates[recurring_candidates["occurrences"] >= 3].reset_index()
    for _, row in recurring_candidates.iterrows():
        subset = expenses[(expenses["Merchant"] == row["Merchant"]) & (expenses["Category"] == row["Category"])].copy()
        subset = subset.sort_values("Date")
        diffs = subset["Date"].diff().dropna().dt.days
        if diffs.empty:
            continue
        median_days = float(diffs.median())
        if 24 <= median_days <= 37:
            recurring_payments.append(
                {
                    "merchant": str(row["Merchant"]),
                    "category": str(row["Category"]),
                    "occurrences": int(row["occurrences"]),
                    "avg_amount": _round2(row["avg_amount"]),
                    "periodicity_days": _round2(median_days),
                    "last_date": subset["Date"].max().date().isoformat(),
                }
            )

    merchant_df = (
        expenses.groupby("Merchant", as_index=False)["Amount"]
        .sum()
        .sort_values("Amount", ascending=False)
    )
    merchant_df["share_pct"] = merchant_df["Amount"] / total_spent * 100
    top_merchants = [
        {
            "name": str(row["Merchant"]),
            "amount": _round2(row["Amount"]),
            "share_pct": _round2(row["share_pct"]),
        }
        for _, row in merchant_df.head(10).iterrows()
    ]
    merchant_concentration = {
        "top_merchants": top_merchants,
        "top3_share_pct": _round2(merchant_df.head(3)["share_pct"].sum()) if not merchant_df.empty else 0.0,
        "top5_share_pct": _round2(merchant_df.head(5)["share_pct"].sum()) if not merchant_df.empty else 0.0,
    }

    weekly_std = float(weekly_totals["Amount"].std()) if len(weekly_totals) > 1 else 0.0
    weekly_mean = float(weekly_totals["Amount"].mean()) if not weekly_totals.empty else 0.0
    volatility_by_category_df = (
        expenses.groupby([pd.Grouper(key="Date", freq="W-MON"), "Category"], as_index=False)["Amount"]
        .sum()
        .groupby("Category", as_index=False)["Amount"]
        .agg(["mean", "std"])
        .reset_index()
    )
    volatility_by_category = []
    for _, row in volatility_by_category_df.iterrows():
        mean_val = float(row["mean"])
        std_val = float(row["std"]) if pd.notna(row["std"]) else 0.0
        volatility_by_category.append(
            {
                "category": str(row["Category"]),
                "weekly_mean": _round2(mean_val),
                "weekly_std": _round2(std_val),
                "cv": _round2(std_val / mean_val) if mean_val else None,
            }
        )
    spend_volatility = {
        "weekly_mean": _round2(weekly_mean),
        "weekly_std": _round2(weekly_std),
        "weekly_cv": _round2(weekly_std / weekly_mean) if weekly_mean else None,
        "by_category": volatility_by_category,
    }

    budget_pressure = {
        "monthly_income": monthly_income,
        "avg_monthly_spent": None,
        "spent_income_ratio_pct": None,
        "by_category_ratio_pct": [],
    }
    if monthly_income and monthly_income > 0:
        months_in_period = max(1, monthly_totals["Date"].nunique())
        avg_monthly_spent = float(total_spent / months_in_period)
        budget_pressure["avg_monthly_spent"] = _round2(avg_monthly_spent)
        budget_pressure["spent_income_ratio_pct"] = _round2((avg_monthly_spent / monthly_income) * 100)
        budget_pressure["by_category_ratio_pct"] = [
            {
                "category": item["name"],
                "income_ratio_pct": _round2((item["amount"] / months_in_period / monthly_income) * 100),
            }
            for item in top_categories
        ]

    cat_lower = expenses["Category"].astype(str).str.casefold()
    fixed_mask = cat_lower.map(lambda x: any(keyword in x for keyword in FIXED_COST_KEYWORDS))
    fixed_spent = float(expenses[fixed_mask]["Amount"].sum())
    variable_spent = float(expenses[~fixed_mask]["Amount"].sum())
    fixed_vs_variable = {
        "fixed_spent": _round2(fixed_spent),
        "variable_spent": _round2(variable_spent),
        "fixed_share_pct": _round2((fixed_spent / total_spent) * 100) if total_spent else 0.0,
        "variable_share_pct": _round2((variable_spent / total_spent) * 100) if total_spent else 0.0,
    }

    month_period = expenses["Date"].dt.to_period("M")
    month_total = expenses.groupby(month_period)["Amount"].sum()
    month_end_cutoff = expenses["Date"] + pd.offsets.MonthEnd(0) - pd.Timedelta(days=6)
    is_last_week = expenses["Date"] >= month_end_cutoff
    last_week_total = expenses[is_last_week].groupby(expenses[is_last_week]["Date"].dt.to_period("M"))["Amount"].sum()
    pressure_df = pd.DataFrame({"month_total": month_total, "last_week_total": last_week_total}).fillna(0)
    pressure_df["last_week_share_pct"] = np.where(
        pressure_df["month_total"] > 0,
        pressure_df["last_week_total"] / pressure_df["month_total"] * 100,
        0,
    )
    end_of_month_pressure = {
        "avg_last_week_share_pct": _round2(float(pressure_df["last_week_share_pct"].mean())) if not pressure_df.empty else 0.0,
        "months_over_40pct": [
            str(index)
            for index, value in pressure_df["last_week_share_pct"].items()
            if float(value) >= 40.0
        ],
    }

    forecast = {
        "next_month_spent": None,
        "confidence": "low",
        "confidence_score": 0.0,
    }
    if len(monthly_totals) >= 2:
        y = monthly_totals["Amount"].to_numpy(dtype=float)
        x = np.arange(len(y), dtype=float)
        slope, intercept = np.polyfit(x, y, 1)
        next_value = slope * len(y) + intercept
        residuals = y - (slope * x + intercept)
        residual_std = float(np.std(residuals)) if len(residuals) > 1 else 0.0
        mean_y = float(np.mean(y)) if len(y) else 0.0
        cv = residual_std / mean_y if mean_y else 1.0
        confidence_score = max(0.0, min(1.0, 1.0 - cv))
        confidence = "high" if confidence_score >= 0.75 else "medium" if confidence_score >= 0.45 else "low"
        forecast = {
            "next_month_spent": _round2(max(0.0, float(next_value))),
            "confidence": confidence,
            "confidence_score": _round2(confidence_score),
        }

    return {
        "period": f"{period_start} to {period_end}",
        "total_spent": total_spent,
        "top_categories": top_categories,
        "weekly_trend": weekly_trend,
        "largest_purchases": largest_purchases,
        "anomalies": anomalies,
        "mom_category_deltas": mom_category_deltas,
        "wow_category_deltas": wow_category_deltas,
        "recurring_payments": recurring_payments,
        "merchant_concentration": merchant_concentration,
        "spend_volatility": spend_volatility,
        "budget_pressure": budget_pressure,
        "refunds_summary": refunds_summary,
        "fixed_vs_variable": fixed_vs_variable,
        "end_of_month_pressure": end_of_month_pressure,
        "forecast": forecast,
    }
