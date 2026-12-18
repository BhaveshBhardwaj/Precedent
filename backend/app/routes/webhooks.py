"""Webhook ingestion routes — POST /webhooks/alert."""

import uuid
from fastapi import APIRouter, BackgroundTasks, HTTPException
from app.db.models import AlertWebhookPayload, AlertWebhookResponse
from app.db import sqlite
from app.cognee_client import check_precedent, store_incident

router = APIRouter(tags=["webhooks"])


def _extract_alerts(payload: AlertWebhookPayload) -> list[dict]:
    """Normalize generic or Alertmanager-style webhook payloads into incident specs."""
    if payload.alerts:
        normalized = []
        for item in payload.alerts:
            labels = item.get("labels") or {}
            annotations = item.get("annotations") or {}
            service = labels.get("service") or item.get("service") or payload.service
            alert_name = labels.get("alertname") or item.get("alert") or payload.alert or "Webhook alert"
            symptom = (
                annotations.get("summary")
                or annotations.get("description")
                or item.get("symptom")
                or payload.symptom
                or f"Alert fired: {alert_name}"
            )
            severity = labels.get("severity") or item.get("severity") or payload.severity or "high"
            if service:
                normalized.append({
                    "service": service,
                    "alert": alert_name,
                    "symptom": symptom,
                    "severity": severity,
                })
        return normalized

    if payload.service and (payload.symptom or payload.alert):
        return [{
            "service": payload.service,
            "alert": payload.alert or "Webhook alert",
            "symptom": payload.symptom or f"Alert fired: {payload.alert}",
            "severity": payload.severity or "high",
        }]

    return []


@router.post("/webhooks/alert", response_model=AlertWebhookResponse)
async def ingest_alert_webhook(payload: AlertWebhookPayload, background_tasks: BackgroundTasks):
    """Ingest an external alert webhook, check precedent, and optionally log the incident."""
    items = _extract_alerts(payload)
    if not items:
        raise HTTPException(
            status_code=422,
            detail="Provide either (service + symptom/alert) or a non-empty Alertmanager 'alerts' list.",
        )

    results = []
    for item in items:
        precedent = await check_precedent(
            symptom=item["symptom"],
            alert=item["alert"],
            service=item["service"],
        )

        incident_record = None
        if payload.auto_log:
            incident_id = str(uuid.uuid4())
            incident_record = await sqlite.create_incident(
                id=incident_id,
                symptom=item["symptom"],
                alert=item["alert"],
                service=item["service"],
                severity=item["severity"],
            )
            patterns = await sqlite.get_patterns(status="active")
            service_pattern = next((p for p in patterns if p["service"] == item["service"]), None)
            if service_pattern:
                await sqlite.increment_pattern_count(service_pattern["id"])
            else:
                await sqlite.create_pattern(
                    id=str(uuid.uuid4()),
                    label=f"{item['service']} Precedents",
                    service=item["service"],
                    incident_count=1,
                    status="active",
                )

            background_tasks.add_task(
                store_incident,
                symptom=item["symptom"],
                alert=item["alert"],
                service=item["service"],
                created_at=incident_record["created_at"],
                severity=item["severity"],
            )

        results.append({
            "service": item["service"],
            "alert": item["alert"],
            "incident_id": incident_record["id"] if incident_record else None,
            "precedent": precedent,
        })

    return AlertWebhookResponse(ingested_count=len(results), results=results)
