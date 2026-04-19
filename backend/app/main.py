from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.reports import router as reports_router
from app.core.config import settings
from app.core.database import get_db_session
from app.models.report import Report
from app.models.user import User
from app.services.data_processor import process_bank_statement


app = FastAPI(title=settings.app_name)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(reports_router)


async def _get_or_create_default_user(session: AsyncSession) -> User:
    stmt = select(User).order_by(User.created_at.asc()).limit(1)
    existing = await session.scalar(stmt)
    if existing:
        return existing

    user = User(email="demo@local.dev", name="Demo User")
    session.add(user)
    await session.flush()
    return user


@app.get("/health", tags=["health"])
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/reports/preview", tags=["reports"])
async def preview_report(
    file: UploadFile = File(...),
    include_transfer_operations: bool = Query(True),
    exclude_categories: str | None = Query(None, description="Comma-separated category names to exclude"),
    monthly_income: float | None = Query(None, gt=0),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    filename = file.filename or "statement.csv"
    user = await _get_or_create_default_user(session)

    try:
        content = await file.read()
        excluded = [item.strip() for item in (exclude_categories or "").split(",") if item.strip()]
        summary = process_bank_statement(
            file_bytes=content,
            filename=filename,
            include_transfer_operations=include_transfer_operations,
            exclude_categories=excluded,
            monthly_income=monthly_income,
        )

        report = Report(
            user_id=user.id,
            file_name=filename,
            period=str(summary.get("period", "Unknown")),
            status="completed",
            error_message=None,
            metrics_json=summary,
            story_text=None,
            recommendations_json=None,
            plan_text=None,
        )
        session.add(report)
        await session.commit()

        return {
            "report_id": str(report.id),
            "file_name": filename,
            "status": report.status,
            "include_transfer_operations": include_transfer_operations,
            "exclude_categories": excluded,
            "monthly_income": monthly_income,
            "summary": summary,
        }
    except ValueError as exc:
        report = Report(
            user_id=user.id,
            file_name=filename,
            period="Unknown",
            status="failed",
            error_message=str(exc),
            metrics_json={},
            story_text=None,
            recommendations_json=None,
            plan_text=None,
        )
        session.add(report)
        await session.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        report = Report(
            user_id=user.id,
            file_name=filename,
            period="Unknown",
            status="failed",
            error_message="Internal processing error",
            metrics_json={},
            story_text=None,
            recommendations_json=None,
            plan_text=None,
        )
        session.add(report)
        await session.commit()
        raise HTTPException(status_code=500, detail="Internal server error") from exc
