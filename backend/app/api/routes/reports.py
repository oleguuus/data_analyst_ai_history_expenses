from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.llm_usage_log import LLMUsageLog
from app.models.report import Report
from app.models.user import User
from app.services.data_processor import process_bank_statement
from app.services.llm_service import generate_expense_story, generate_monthly_plan


ALLOWED_EXTENSIONS = (".csv", ".xls", ".xlsx")

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


class AnalyzeResponse(BaseModel):
    report_id: UUID
    status: str
    metrics_json: dict[str, Any]
    story_text: str
    recommendations_json: list[str]


class ReportDetailResponse(BaseModel):
    report_id: UUID
    file_name: str
    period: str
    status: str
    metrics_json: dict[str, Any]
    story_text: str | None
    recommendations_json: list[Any] | dict[str, Any] | None
    plan_text: str | None
    error_message: str | None


class PlanResponse(BaseModel):
    report_id: UUID
    plan_text: str
    cached: bool = Field(description="True when plan is returned from DB without new LLM call")


async def _get_user_or_404(session: AsyncSession, user_id: UUID) -> User:
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return user


async def _save_failed_report(
    session: AsyncSession,
    user_id: UUID,
    file_name: str,
    error_message: str,
    metrics_json: dict[str, Any] | None = None,
    period: str = "Unknown",
) -> Report:
    report = Report(
        user_id=user_id,
        file_name=file_name,
        period=period,
        status="failed",
        error_message=error_message,
        metrics_json=metrics_json or {},
        story_text=None,
        recommendations_json=None,
        plan_text=None,
    )
    session.add(report)
    await session.commit()
    await session.refresh(report)
    return report


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_report(
    file: UploadFile = File(...),
    user_id: UUID = Form(...),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyzeResponse:
    filename = file.filename or "statement.csv"
    lowered_filename = filename.lower()
    await _get_user_or_404(session=session, user_id=user_id)

    # Step 1: Validate file extension before processing.
    if not lowered_filename.endswith(ALLOWED_EXTENSIONS):
        raise HTTPException(status_code=400, detail="Поддерживаются только файлы .csv, .xls, .xlsx")

    # Step 2: Read uploaded file into bytes.
    file_bytes = await file.read()

    # Step 3: Run pandas aggregation and return 400 for business validation errors.
    try:
        aggregated_data = process_bank_statement(file_bytes=file_bytes, filename=filename)
    except ValueError as exc:
        await _save_failed_report(
            session=session,
            user_id=user_id,
            file_name=filename,
            error_message=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await _save_failed_report(
            session=session,
            user_id=user_id,
            file_name=filename,
            error_message=f"Ошибка обработки данных: {exc}",
        )
        raise HTTPException(status_code=500, detail="Ошибка обработки данных") from exc

    # Step 4: Generate expense story via LLM.
    try:
        llm_result = await generate_expense_story(aggregated_data)
    except Exception as exc:
        await _save_failed_report(
            session=session,
            user_id=user_id,
            file_name=filename,
            error_message=f"Ошибка LLM: {exc}",
            metrics_json=aggregated_data,
            period=str(aggregated_data.get("period", "Unknown")),
        )
        raise HTTPException(status_code=502, detail="Не удалось сгенерировать историю") from exc

    # Step 5 (Transaction 1): Save completed report with aggregated metrics and LLM output.
    report = Report(
        user_id=user_id,
        file_name=filename,
        period=str(aggregated_data.get("period", "Unknown")),
        status="completed",
        error_message=None,
        metrics_json=aggregated_data,
        story_text=llm_result.story,
        recommendations_json=llm_result.recommendations,
        plan_text=None,
    )
    session.add(report)
    await session.commit()
    await session.refresh(report)

    # Step 6 (Transaction 2): Save token usage and cost log for story generation.
    usage_log = LLMUsageLog(
        user_id=user_id,
        report_id=report.id,
        action_type="generate_story",
        model_name=llm_result.usage.model_name,
        prompt_tokens=llm_result.usage.prompt_tokens,
        completion_tokens=llm_result.usage.completion_tokens,
        total_cost=Decimal(str(llm_result.usage.total_cost)),
    )
    session.add(usage_log)
    await session.commit()

    # Step 7: Return report id, status and generated data for frontend rendering.
    return AnalyzeResponse(
        report_id=report.id,
        status=report.status,
        metrics_json=aggregated_data,
        story_text=llm_result.story,
        recommendations_json=llm_result.recommendations,
    )


@router.get("/{report_id}", response_model=ReportDetailResponse)
async def get_report(report_id: UUID, session: AsyncSession = Depends(get_db_session)) -> ReportDetailResponse:
    report = await session.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Отчет не найден")

    return ReportDetailResponse(
        report_id=report.id,
        file_name=report.file_name,
        period=report.period,
        status=report.status,
        metrics_json=report.metrics_json,
        story_text=report.story_text,
        recommendations_json=report.recommendations_json,
        plan_text=report.plan_text,
        error_message=report.error_message,
    )


@router.post("/{report_id}/plan", response_model=PlanResponse)
async def generate_plan_for_report(
    report_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> PlanResponse:
    report = await session.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Отчет не найден")

    # Return cached plan without repeated LLM call when plan already exists.
    if report.plan_text:
        return PlanResponse(report_id=report.id, plan_text=report.plan_text, cached=True)

    # Generate a new monthly plan from stored metrics.
    try:
        plan_result = await generate_monthly_plan(report.metrics_json)
    except Exception as exc:
        report.status = "failed"
        report.error_message = f"Ошибка LLM: {exc}"
        session.add(report)
        await session.commit()
        raise HTTPException(status_code=502, detail="Не удалось сгенерировать план") from exc

    # Save generated plan text into report.
    report.plan_text = plan_result.plan
    report.error_message = None
    session.add(report)
    await session.commit()

    # Save usage log for plan generation.
    usage_log = LLMUsageLog(
        user_id=report.user_id,
        report_id=report.id,
        action_type="generate_plan",
        model_name=plan_result.usage.model_name,
        prompt_tokens=plan_result.usage.prompt_tokens,
        completion_tokens=plan_result.usage.completion_tokens,
        total_cost=Decimal(str(plan_result.usage.total_cost)),
    )
    session.add(usage_log)
    await session.commit()

    return PlanResponse(report_id=report.id, plan_text=plan_result.plan, cached=False)