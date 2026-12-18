"""Precedent route — POST /check-precedent.

This is the core "aha" moment of Precedent: before an engineer spends hours debugging,
we search their own history for the same symptom→alert→root_cause loop and 
interrupt them with their own past precedent.
"""

from fastapi import APIRouter
import uuid
from app.db.models import (
    ApplyPrecedentRequest,
    ApplyPrecedentResponse,
    CheckPrecedentRequest,
    PrecedentResponse,
    PrecedentStatsResponse,
)
from app.db import sqlite
from app.cognee_client import check_precedent

router = APIRouter(tags=["precedent"])


@router.post("/check-precedent", response_model=PrecedentResponse)
async def check_for_precedent(body: CheckPrecedentRequest):
    """Check if there is a known precedent for this alert.

    Called BEFORE saving the incident. If Cognee finds similar past
    incidents, returns a precedent payload with specific past instances and
    root causes — not a generic warning.

    The frontend shows this in the PrecedentModal.
    """
    result = await check_precedent(
        symptom=body.symptom,
        alert=body.alert,
        service=body.service,
    )

    return PrecedentResponse(**result)


@router.post("/precedents/apply", response_model=ApplyPrecedentResponse)
async def apply_precedent(body: ApplyPrecedentRequest):
    """Record that an engineer applied a surfaced precedent and avoided a duplicate investigation."""
    record = await sqlite.record_precedent_application(
        id=str(uuid.uuid4()),
        service=body.service,
        symptom=body.symptom,
        alert=body.alert,
        confidence=body.confidence,
        match_count=body.match_count,
        estimated_minutes_saved=body.estimated_minutes_saved,
    )
    return ApplyPrecedentResponse(**record)


@router.get("/precedents/stats", response_model=PrecedentStatsResponse)
async def get_precedent_stats():
    """Get aggregate deflection stats for applied precedents."""
    summary = await sqlite.get_precedent_applications_summary()
    return PrecedentStatsResponse(**summary)
