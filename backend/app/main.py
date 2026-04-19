from fastapi import FastAPI, File, HTTPException, UploadFile

from app.core.config import settings
from app.services.data_processor import process_bank_statement


app = FastAPI(title=settings.app_name)


@app.get("/health", tags=["health"])
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/reports/preview", tags=["reports"])
async def preview_report(file: UploadFile = File(...)) -> dict:
    filename = file.filename or "statement.csv"

    try:
        content = await file.read()
        summary = process_bank_statement(file_bytes=content, filename=filename)
        return {
            "file_name": filename,
            "summary": summary,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
