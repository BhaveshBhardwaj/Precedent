"""Decommission route — POST /services/{id}/decommission.

This is the novel beat: forget() as a user-facing feature.
When a service gets decommissioned, you forget() everything tied to it —
a real, defensible reason to prune a graph.
"""

from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Body, HTTPException
from app.db.models import DecommissionServiceRequest, IncidentPatternResponse
from app.db import sqlite
from app.cognee_client import decommission_and_forget

router = APIRouter(tags=["services"])


@router.post("/services/{pattern_id}/decommission", response_model=IncidentPatternResponse)
async def decommission_service(
    pattern_id: str,
    background_tasks: BackgroundTasks,
    body: Optional[DecommissionServiceRequest] = Body(default=None),
):
    """Decommission a service — the user has earned the right to forget.

    1. Marks the pattern as 'decommissioned' in SQLite (with optional resolution note)
    2. Calls Cognee forget() to clear the semantic memory
    3. The service moves from Timeline to Decommissioned Services
    """
    pattern = await sqlite.get_pattern(pattern_id)
    if not pattern:
        raise HTTPException(status_code=404, detail="Service/Pattern not found")

    if pattern["status"] == "decommissioned":
        raise HTTPException(status_code=400, detail="Service already decommissioned")

    resolution_note = body.label.strip() if body and body.label and body.label.strip() else None

    # Call Cognee forget() — even if this fails, the SQLite update drives the UI
    result = await sqlite.decommission_service(pattern_id, resolution_note=resolution_note)

    background_tasks.add_task(
        decommission_and_forget,
        user_id=pattern["user_id"],
        service=pattern["service"],
        pattern_id=pattern_id,
    )

    return IncidentPatternResponse(**result)


@router.post("/services/{pattern_id}/reactivate", response_model=IncidentPatternResponse)
async def reactivate_service(pattern_id: str):
    """Reactivate a decommissioned service pattern if a regression occurs."""
    pattern = await sqlite.get_pattern(pattern_id)
    if not pattern:
        raise HTTPException(status_code=404, detail="Service/Pattern not found")

    if pattern["status"] == "active":
        raise HTTPException(status_code=400, detail="Service is already active")

    result = await sqlite.reactivate_service(pattern_id)
    return IncidentPatternResponse(**result)


@router.get("/services", response_model=list[IncidentPatternResponse])
async def list_services(status: str = None):
    """Get all patterns, optionally filtered by status ('active' or 'decommissioned')."""
    patterns = await sqlite.get_patterns(status=status)
    return [IncidentPatternResponse(**p) for p in patterns]


@router.get("/services/{pattern_id}", response_model=IncidentPatternResponse)
async def get_service(pattern_id: str):
    """Get a single service pattern by ID."""
    pattern = await sqlite.get_pattern(pattern_id)
    if not pattern:
        raise HTTPException(status_code=404, detail="Service pattern not found")
    return IncidentPatternResponse(**pattern)


@router.get("/services/{pattern_id}/postmortem")
async def export_service_postmortem(pattern_id: str):
    """Generate a structured Markdown postmortem for all incidents in a service pattern."""
    pattern = await sqlite.get_pattern(pattern_id)
    if not pattern:
        raise HTTPException(status_code=404, detail="Service pattern not found")

    incidents = await sqlite.get_incidents_for_services(
        user_id=pattern["user_id"],
        services=[pattern["service"]],
    )

    lines = [
        f"# Postmortem: {pattern['label']}",
        "",
        f"- **Service:** `{pattern['service']}`",
        f"- **Status:** `{pattern['status']}`",
        f"- **Total Incidents:** {len(incidents)}",
    ]
    if pattern.get("decommissioned_at"):
        lines.append(f"- **Decommissioned At:** {pattern['decommissioned_at']}")
    if pattern.get("resolution_note"):
        lines.append(f"- **Architectural Fix:** {pattern['resolution_note']}")

    lines.extend(["", "## Incident Timeline", ""])
    if not incidents:
        lines.append("_No incidents recorded for this service._")
    else:
        for idx, inc in enumerate(incidents, start=1):
            sev = (inc.get("severity") or "unspecified").upper()
            lines.extend([
                f"### {idx}. {inc['created_at'][:10]} — {inc['symptom']}",
                f"- **Severity:** {sev}",
                f"- **Alert:** {inc['alert']}",
                f"- **Root Cause & Fix:** {inc.get('root_cause_and_fix') or '_Open loop — root cause not yet recorded._'}",
                "",
            ])

    filename = f"{pattern['service']}-postmortem.md"
    return {
        "service": pattern["service"],
        "filename": filename,
        "markdown": "\n".join(lines).rstrip() + "\n",
    }
