from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.db import get_db
from backend.app.routers import ask as ask_router
from backend.app.routers import budgets as budgets_router
from backend.app.routers import costs as costs_router
from backend.app.routers import imports as imports_router
from backend.app.routers import ownership as ownership_router
from backend.app.schemas import HealthResponse

app = FastAPI(title="Mini Nimbill API", version="0.1.0")
app.include_router(imports_router.router)
app.include_router(ownership_router.router)
app.include_router(costs_router.router)
app.include_router(budgets_router.router)
app.include_router(ask_router.router)


@app.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Verify API and database connectivity."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        ) from exc
    return HealthResponse(status="ok", database="ok")
