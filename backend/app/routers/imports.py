"""Import API routes for uploading billing CSVs and viewing import history."""

from __future__ import annotations

import hashlib
import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters import get_adapter
from backend.app.adapters.base import MissingColumnsError
from backend.app.db import get_db
from backend.app.models import CostRecord, ImportRecord
from backend.app.schemas import BadRowSchema, ImportHistoryItem, ImportUploadResponse
from backend.app.services.ownership import build_lookup_tables, resolve_team_id

router = APIRouter(prefix="/api/imports", tags=["imports"])


@router.post("", response_model=ImportUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_import(
    provider: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> ImportUploadResponse:
    """Parse and import a billing CSV for the specified provider."""
    try:
        adapter = get_adapter(provider)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    file_hash = hashlib.sha256(raw_bytes).hexdigest()

    existing = db.execute(
        select(ImportRecord).where(
            ImportRecord.provider == adapter.provider,
            ImportRecord.file_hash == file_hash,
        )
    ).scalar_one_or_none()

    if existing is not None:
        return ImportUploadResponse(
            id=existing.id,
            provider=existing.provider,
            filename=existing.filename,
            file_hash=existing.file_hash,
            rows_loaded=0,
            rows_rejected=0,
            duplicate=True,
            bad_rows=[],
            created_at=existing.created_at,
        )

    try:
        result = adapter.parse(io.BytesIO(raw_bytes))
    except MissingColumnsError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be UTF-8 encoded CSV.",
        ) from exc

    import_record = ImportRecord(
        provider=adapter.provider,
        filename=file.filename or f"{adapter.provider}.csv",
        file_hash=file_hash,
        rows_loaded=len(result.records),
        rows_rejected=len(result.bad_rows),
    )
    db.add(import_record)
    db.flush()

    if result.records:
        rules_by_provider, teams_by_name = build_lookup_tables(db)
        cost_rows = [
            CostRecord(
                import_id=import_record.id,
                provider=row.provider,
                service_name=row.service_name,
                service_category=row.service_category,
                sub_account=row.sub_account,
                resource_id=row.resource_id,
                charge_date=row.charge_date,
                usage_quantity=row.usage_quantity,
                usage_unit=row.usage_unit,
                billed_cost=row.billed_cost,
                currency=row.currency,
                tags=row.tags,
                team_id=resolve_team_id(
                    provider=row.provider,
                    resource_id=row.resource_id,
                    sub_account=row.sub_account,
                    tags=row.tags,
                    rules_by_provider=rules_by_provider,
                    teams_by_name=teams_by_name,
                ),
            )
            for row in result.records
        ]
        db.add_all(cost_rows)

    db.commit()
    db.refresh(import_record)

    return ImportUploadResponse(
        id=import_record.id,
        provider=import_record.provider,
        filename=import_record.filename,
        file_hash=import_record.file_hash,
        rows_loaded=import_record.rows_loaded,
        rows_rejected=import_record.rows_rejected,
        duplicate=False,
        bad_rows=[
            BadRowSchema(row_number=b.row_number, reason=b.reason) for b in result.bad_rows
        ],
        created_at=import_record.created_at,
    )


@router.get("", response_model=list[ImportHistoryItem])
def list_imports(db: Session = Depends(get_db)) -> list[ImportHistoryItem]:
    """Return all past CSV imports ordered newest first."""
    stmt = select(ImportRecord).order_by(
        ImportRecord.created_at.desc(), ImportRecord.id.desc()
    )
    records = db.execute(stmt).scalars().all()
    return [ImportHistoryItem.model_validate(r) for r in records]
