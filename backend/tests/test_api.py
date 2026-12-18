"""Backend API tests for Precedent."""

import os
import sys
import types
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Create an isolated TestClient backed by a temporary SQLite database."""
    db_file = tmp_path / "test_precedent.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PRECEDENT_RECALL_SOURCE", "app_state")
    monkeypatch.setenv("PRECEDENT_GRAPH_SOURCE", "app_state")

    # Provide a lightweight stub for cognee so tests run fast without LLM/vector stores
    if "cognee" not in sys.modules:
        stub = types.ModuleType("cognee")

        class _SearchType:
            GRAPH_COMPLETION = "GRAPH_COMPLETION"

        async def _noop(*args, **kwargs):
            return None

        stub.SearchType = _SearchType
        stub.remember = _noop
        stub.recall = _noop
        stub.improve = _noop
        stub.forget = _noop
        sys.modules["cognee"] = stub

    from app.db import sqlite as sqlite_mod
    sqlite_mod.DB_PATH = str(db_file)

    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


def test_incident_lifecycle_search_and_delete(client):
    res = client.post(
        "/incidents",
        json={
            "symptom": "Redis pool exhausted on login",
            "alert": "cache-service CPU > 90%",
            "service": "cache-service",
            "severity": "critical",
        },
    )
    assert res.status_code == 200
    incident = res.json()

    # Search and filter
    listed = client.get("/incidents", params={"q": "Redis", "severity": "critical"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    # Close the loop with a root cause
    patched = client.patch(
        f"/incidents/{incident['id']}/root_cause",
        json={"root_cause_and_fix": "Bumped max pool size and added idle timeout"},
    )
    assert patched.status_code == 200
    assert patched.json()["root_cause_and_fix"] is not None

    # Precedent check should now match
    check = client.post(
        "/check-precedent",
        json={
            "symptom": "Redis timeout on login",
            "alert": "cache-service CPU > 90%",
            "service": "cache-service",
        },
    )
    assert check.status_code == 200
    assert check.json()["precedent_found"] is True

    # Delete incident
    deleted = client.delete(f"/incidents/{incident['id']}")
    assert deleted.status_code == 200
    assert client.get("/incidents").json() == []


def test_precedent_application_and_analytics(client):
    apply_res = client.post(
        "/precedents/apply",
        json={
            "symptom": "High latency on /login",
            "alert": "auth-service p99 > 5s",
            "service": "auth-service",
            "confidence": "recurring",
            "match_count": 3,
            "estimated_minutes_saved": 45,
        },
    )
    assert apply_res.status_code == 200

    stats = client.get("/precedents/stats")
    assert stats.status_code == 200
    assert stats.json()["total_applied"] == 1
    assert stats.json()["total_minutes_saved"] == 45

    analytics = client.get("/analytics/summary")
    assert analytics.status_code == 200
    assert analytics.json()["total_deflections"] == 1


def test_decommission_note_reactivate_and_postmortem(client):
    for i in range(2):
        client.post(
            "/incidents",
            json={
                "symptom": f"Token expired early #{i}",
                "alert": "auth-service 401 spike",
                "service": "auth-service",
                "severity": "high",
            },
        )

    services = client.get("/services", params={"status": "active"}).json()
    assert len(services) == 1
    pattern_id = services[0]["id"]

    decom = client.post(
        f"/services/{pattern_id}/decommission",
        json={"label": "Migrated JWT signing to rotating JWKS"},
    )
    assert decom.status_code == 200
    assert decom.json()["status"] == "decommissioned"
    assert decom.json()["resolution_note"] == "Migrated JWT signing to rotating JWKS"

    postmortem = client.get(f"/services/{pattern_id}/postmortem")
    assert postmortem.status_code == 200
    assert "Migrated JWT signing to rotating JWKS" in postmortem.json()["markdown"]

    reopened = client.post(f"/services/{pattern_id}/reactivate")
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "active"


def test_webhook_alert_ingestion(client):
    # Seed one resolved incident first
    inc = client.post(
        "/incidents",
        json={
            "symptom": "Stripe checkout double charge",
            "alert": "payment-gateway 5xx > 5%",
            "service": "payment-gateway",
            "severity": "critical",
        },
    ).json()
    client.patch(
        f"/incidents/{inc['id']}/root_cause",
        json={"root_cause_and_fix": "Added idempotency keys on retries"},
    )

    webhook_res = client.post(
        "/webhooks/alert",
        json={
            "alerts": [
                {
                    "labels": {
                        "service": "payment-gateway",
                        "alertname": "PaymentGateway5xx",
                        "severity": "critical",
                    },
                    "annotations": {
                        "summary": "Stripe checkout 5xx spike",
                    },
                }
            ]
        },
    )
    assert webhook_res.status_code == 200
    body = webhook_res.json()
    assert body["ingested_count"] == 1
    assert body["results"][0]["precedent"]["precedent_found"] is True
