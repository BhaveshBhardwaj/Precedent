"""Analytics route — GET /analytics/summary."""

from fastapi import APIRouter
from app.db.models import AnalyticsSummaryResponse
from app.db import sqlite

router = APIRouter(tags=["analytics"])


@router.get("/analytics/summary", response_model=AnalyticsSummaryResponse)
async def get_analytics_summary():
    """Return reliability, MTTR, and precedent deflection analytics."""
    summary = await sqlite.get_analytics_summary()
    return AnalyticsSummaryResponse(**summary)
