"""SQLite database layer for app state (incidents, patterns).

Cognee owns the semantic/graph memory. SQLite backs the UI list views
and is NOT the source of truth for pattern detection.
"""

import aiosqlite
import os
from typing import Optional, List
from datetime import datetime, timezone

DB_PATH = os.environ.get("DATABASE_URL", "sqlite:///./precedent.db").replace("sqlite:///", "")
if not DB_PATH or DB_PATH == "./precedent.db":
    DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "precedent.db")


async def get_db() -> aiosqlite.Connection:
    """Get a database connection."""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


async def init_db():
    """Initialize the database schema."""
    db = await get_db()
    try:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL DEFAULT 'demo_user',
                symptom TEXT NOT NULL,
                alert TEXT NOT NULL,
                service TEXT NOT NULL,
                severity TEXT,
                created_at TEXT NOT NULL,
                root_cause_and_fix TEXT,
                root_cause_logged_at TEXT
            );

            CREATE TABLE IF NOT EXISTS patterns (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL DEFAULT 'demo_user',
                label TEXT NOT NULL,
                service TEXT NOT NULL,
                incident_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'active',
                streak_started_at TEXT,
                decommissioned_at TEXT,
                resolution_note TEXT
            );

            CREATE TABLE IF NOT EXISTS precedent_applications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL DEFAULT 'demo_user',
                service TEXT NOT NULL,
                symptom TEXT NOT NULL,
                alert TEXT NOT NULL,
                confidence TEXT NOT NULL DEFAULT 'emerging',
                match_count INTEGER DEFAULT 1,
                estimated_minutes_saved INTEGER DEFAULT 30,
                applied_at TEXT NOT NULL
            );
        """)
        try:
            await db.execute("ALTER TABLE patterns ADD COLUMN resolution_note TEXT")
        except Exception:
            pass
        await db.commit()
    finally:
        await db.close()


# ── Incident CRUD ──────────────────────────────────────────────────────────────

async def create_incident(
    id: str,
    symptom: str,
    alert: str,
    service: str,
    severity: Optional[str] = None,
    user_id: str = "demo_user",
) -> dict:
    """Insert a new incident and return it."""
    created_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        await db.execute(
            """INSERT INTO incidents (id, user_id, symptom, alert, service, severity, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (id, user_id, symptom, alert, service, severity, created_at),
        )
        await db.commit()
        return {
            "id": id,
            "user_id": user_id,
            "symptom": symptom,
            "alert": alert,
            "service": service,
            "severity": severity,
            "created_at": created_at,
            "root_cause_and_fix": None,
            "root_cause_logged_at": None,
        }
    finally:
        await db.close()


async def create_incident_with_timestamp(
    id: str,
    symptom: str,
    alert: str,
    service: str,
    created_at: str,
    severity: Optional[str] = None,
    root_cause_and_fix: Optional[str] = None,
    root_cause_logged_at: Optional[str] = None,
    user_id: str = "demo_user",
) -> dict:
    """Insert a backdated incident (used by seed script)."""
    db = await get_db()
    try:
        await db.execute(
            """INSERT OR REPLACE INTO incidents
               (id, user_id, symptom, alert, service, severity, created_at, root_cause_and_fix, root_cause_logged_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (id, user_id, symptom, alert, service, severity, created_at, root_cause_and_fix, root_cause_logged_at),
        )
        await db.commit()
        return {
            "id": id,
            "user_id": user_id,
            "symptom": symptom,
            "alert": alert,
            "service": service,
            "severity": severity,
            "created_at": created_at,
            "root_cause_and_fix": root_cause_and_fix,
            "root_cause_logged_at": root_cause_logged_at,
        }
    finally:
        await db.close()


async def get_incidents(user_id: str = "demo_user", include_decommissioned: bool = False) -> List[dict]:
    """Get all incidents for a user, newest first."""
    db = await get_db()
    try:
        if include_decommissioned:
            cursor = await db.execute(
                """SELECT id, user_id, symptom, alert, service, severity,
                          created_at, root_cause_and_fix, root_cause_logged_at
                   FROM incidents WHERE user_id = ? ORDER BY created_at DESC""",
                (user_id,),
            )
        else:
            cursor = await db.execute(
                """SELECT i.id, i.user_id, i.symptom, i.alert, i.service, i.severity,
                          i.created_at, i.root_cause_and_fix, i.root_cause_logged_at
                   FROM incidents i
                   WHERE i.user_id = ?
                     AND EXISTS (
                        SELECT 1 FROM patterns p
                        WHERE p.user_id = i.user_id
                          AND p.service = i.service
                          AND p.status = 'active'
                     )
                   ORDER BY i.created_at DESC""",
                (user_id,),
            )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        await db.close()


async def get_incidents_for_services(user_id: str = "demo_user", services: Optional[List[str]] = None) -> List[dict]:
    """Get incidents scoped to the provided services."""
    if not services:
        return []

    placeholders = ",".join("?" for _ in services)
    db = await get_db()
    try:
        cursor = await db.execute(
            """SELECT id, user_id, symptom, alert, service, severity,
                      created_at, root_cause_and_fix, root_cause_logged_at
               FROM incidents
               WHERE user_id = ? AND service IN ({})
               ORDER BY created_at DESC""".format(placeholders),
            (user_id, *services),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        await db.close()


async def get_incident(incident_id: str) -> Optional[dict]:
    """Get a single incident by ID."""
    db = await get_db()
    try:
        cursor = await db.execute(
            """SELECT id, user_id, symptom, alert, service, severity,
                      created_at, root_cause_and_fix, root_cause_logged_at
               FROM incidents WHERE id = ?""",
            (incident_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def update_root_cause(incident_id: str, root_cause_and_fix: str) -> Optional[dict]:
    """Update the root cause of an incident."""
    root_cause_logged_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        await db.execute(
            "UPDATE incidents SET root_cause_and_fix = ?, root_cause_logged_at = ? WHERE id = ?",
            (root_cause_and_fix, root_cause_logged_at, incident_id),
        )
        await db.commit()
        return await get_incident(incident_id)
    finally:
        await db.close()


async def delete_incident(incident_id: str) -> Optional[dict]:
    """Delete an incident and update its active service pattern count."""
    db = await get_db()
    try:
        cursor = await db.execute(
            """SELECT id, user_id, symptom, alert, service, severity,
                      created_at, root_cause_and_fix, root_cause_logged_at
               FROM incidents WHERE id = ?""",
            (incident_id,),
        )
        row = await cursor.fetchone()
        if not row:
            return None
        incident = dict(row)

        await db.execute("DELETE FROM incidents WHERE id = ?", (incident_id,))
        await db.execute(
            """UPDATE patterns
               SET incident_count = MAX(incident_count - 1, 0)
               WHERE user_id = ? AND service = ? AND status = 'active'""",
            (incident["user_id"], incident["service"]),
        )
        await db.execute(
            """DELETE FROM patterns
               WHERE user_id = ? AND service = ? AND status = 'active' AND incident_count <= 0""",
            (incident["user_id"], incident["service"]),
        )
        await db.commit()
        return incident
    finally:
        await db.close()


async def get_incident_count(user_id: str = "demo_user") -> int:
    """Get total incident count for a user."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT COUNT(*) as count FROM incidents WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return row["count"] if row else 0
    finally:
        await db.close()


# ── Pattern CRUD ────────────────────────────────────────────────────────────

async def create_pattern(
    id: str,
    label: str,
    service: str,
    incident_count: int = 0,
    user_id: str = "demo_user",
    status: str = "active",
    streak_started_at: Optional[str] = None,
) -> dict:
    """Create a new pattern."""
    if streak_started_at is None:
        streak_started_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        await db.execute(
            """INSERT OR REPLACE INTO patterns (id, user_id, label, service, incident_count, status, streak_started_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (id, user_id, label, service, incident_count, status, streak_started_at),
        )
        await db.commit()
        return {
            "id": id,
            "user_id": user_id,
            "label": label,
            "service": service,
            "incident_count": incident_count,
            "status": "active",
            "streak_started_at": streak_started_at,
            "decommissioned_at": None,
        }
    finally:
        await db.close()


async def get_patterns(user_id: str = "demo_user", status: Optional[str] = None) -> List[dict]:
    """Get patterns for a user, optionally filtered by status."""
    db = await get_db()
    try:
        if status:
            cursor = await db.execute(
                "SELECT * FROM patterns WHERE user_id = ? AND status = ? ORDER BY incident_count DESC",
                (user_id, status),
            )
        else:
            cursor = await db.execute(
                "SELECT * FROM patterns WHERE user_id = ? ORDER BY incident_count DESC",
                (user_id,),
            )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        await db.close()


async def get_pattern(pattern_id: str) -> Optional[dict]:
    """Get a single pattern by ID."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM patterns WHERE id = ?", (pattern_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None
    finally:
        await db.close()


async def decommission_service(pattern_id: str, resolution_note: Optional[str] = None) -> Optional[dict]:
    """Mark a service pattern as decommissioned."""
    decommissioned_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT user_id, service, incident_count FROM patterns WHERE id = ?",
            (pattern_id,),
        )
        pattern = await cursor.fetchone()
        if not pattern:
            return None

        cursor = await db.execute(
            """SELECT id, incident_count FROM patterns
               WHERE user_id = ? AND service = ? AND status = 'decommissioned'
               ORDER BY incident_count DESC LIMIT 1""",
            (pattern["user_id"], pattern["service"]),
        )
        existing_decommissioned = await cursor.fetchone()

        if existing_decommissioned:
            await db.execute(
                """UPDATE patterns
                   SET incident_count = MAX(incident_count, ?),
                       decommissioned_at = COALESCE(decommissioned_at, ?),
                       resolution_note = COALESCE(?, resolution_note)
                   WHERE id = ?""",
                (pattern["incident_count"], decommissioned_at, resolution_note, existing_decommissioned["id"]),
            )
            await db.execute(
                """DELETE FROM patterns
                   WHERE user_id = ? AND service = ? AND status = 'active'""",
                (pattern["user_id"], pattern["service"]),
            )
            await db.commit()
            return await get_pattern(existing_decommissioned["id"])

        await db.execute(
            """UPDATE patterns
               SET status = 'decommissioned',
                   decommissioned_at = ?,
                   resolution_note = COALESCE(?, resolution_note)
               WHERE user_id = ? AND service = ? AND status = 'active'""",
            (decommissioned_at, resolution_note, pattern["user_id"], pattern["service"]),
        )
        await db.commit()
        return await get_pattern(pattern_id)
    finally:
        await db.close()


async def reactivate_service(pattern_id: str) -> Optional[dict]:
    """Reactivate a previously decommissioned service pattern if a regression occurs."""
    restarted_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        pattern = await get_pattern(pattern_id)
        if not pattern:
            return None

        await db.execute(
            """UPDATE patterns
               SET status = 'active',
                   decommissioned_at = NULL,
                   streak_started_at = ?
               WHERE id = ?""",
            (restarted_at, pattern_id),
        )
        await db.commit()
        return await get_pattern(pattern_id)
    finally:
        await db.close()


async def increment_pattern_count(pattern_id: str) -> None:
    """Increment the incident count for a pattern."""
    db = await get_db()
    try:
        await db.execute(
            "UPDATE patterns SET incident_count = incident_count + 1 WHERE id = ?",
            (pattern_id,),
        )
        await db.commit()
    finally:
        await db.close()


# ── Precedent Application CRUD ──────────────────────────────────────────────

async def record_precedent_application(
    id: str,
    service: str,
    symptom: str,
    alert: str,
    confidence: str = "emerging",
    match_count: int = 1,
    estimated_minutes_saved: int = 30,
    user_id: str = "demo_user",
) -> dict:
    """Record that an engineer applied a surfaced precedent instead of opening a duplicate investigation."""
    applied_at = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        await db.execute(
            """INSERT INTO precedent_applications
               (id, user_id, service, symptom, alert, confidence, match_count, estimated_minutes_saved, applied_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (id, user_id, service, symptom, alert, confidence, match_count, estimated_minutes_saved, applied_at),
        )
        await db.commit()
        return {
            "id": id,
            "user_id": user_id,
            "service": service,
            "symptom": symptom,
            "alert": alert,
            "confidence": confidence,
            "match_count": match_count,
            "estimated_minutes_saved": estimated_minutes_saved,
            "applied_at": applied_at,
        }
    finally:
        await db.close()


async def get_precedent_applications_summary(user_id: str = "demo_user") -> dict:
    """Return aggregate deflection stats for applied precedents."""
    db = await get_db()
    try:
        cursor = await db.execute(
            """SELECT COUNT(*) as total_applied,
                      COALESCE(SUM(estimated_minutes_saved), 0) as total_minutes_saved
               FROM precedent_applications
               WHERE user_id = ?""",
            (user_id,),
        )
        totals = await cursor.fetchone()

        by_service_cursor = await db.execute(
            """SELECT service,
                      COUNT(*) as count,
                      COALESCE(SUM(estimated_minutes_saved), 0) as minutes_saved
               FROM precedent_applications
               WHERE user_id = ?
               GROUP BY service
               ORDER BY count DESC""",
            (user_id,),
        )
        by_service = [dict(row) for row in await by_service_cursor.fetchall()]

        return {
            "total_applied": totals["total_applied"] if totals else 0,
            "total_minutes_saved": totals["total_minutes_saved"] if totals else 0,
            "by_service": by_service,
        }
    finally:
        await db.close()


async def get_analytics_summary(user_id: str = "demo_user") -> dict:
    """Compute reliability, MTTR, and deflection analytics across all incidents and patterns."""
    incidents = await get_incidents(user_id=user_id, include_decommissioned=True)
    patterns = await get_patterns(user_id=user_id)
    deflections = await get_precedent_applications_summary(user_id=user_id)

    total_incidents = len(incidents)
    resolved_incidents = [i for i in incidents if i.get("root_cause_and_fix")]
    open_loops = total_incidents - len(resolved_incidents)

    mttr_minutes_list: List[float] = []
    severity_counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unspecified": 0}
    service_stats: dict[str, dict] = {}

    for inc in incidents:
        sev = (inc.get("severity") or "unspecified").lower()
        if sev not in severity_counts:
            severity_counts[sev] = 0
        severity_counts[sev] += 1

        srv = inc["service"]
        if srv not in service_stats:
            service_stats[srv] = {"service": srv, "total": 0, "open": 0, "resolved": 0}
        service_stats[srv]["total"] += 1
        if inc.get("root_cause_and_fix"):
            service_stats[srv]["resolved"] += 1
        else:
            service_stats[srv]["open"] += 1

        if inc.get("created_at") and inc.get("root_cause_logged_at"):
            try:
                started = datetime.fromisoformat(inc["created_at"].replace("Z", "+00:00"))
                finished = datetime.fromisoformat(inc["root_cause_logged_at"].replace("Z", "+00:00"))
                diff_mins = max((finished - started).total_seconds() / 60.0, 0.0)
                mttr_minutes_list.append(diff_mins)
            except Exception:
                pass

    avg_mttr_minutes = round(sum(mttr_minutes_list) / len(mttr_minutes_list), 1) if mttr_minutes_list else 0.0
    closed_loop_rate = round((len(resolved_incidents) / total_incidents) * 100, 1) if total_incidents else 0.0

    active_patterns = sum(1 for p in patterns if p["status"] == "active")
    decommissioned_patterns = sum(1 for p in patterns if p["status"] == "decommissioned")

    top_services = sorted(service_stats.values(), key=lambda x: x["total"], reverse=True)

    return {
        "total_incidents": total_incidents,
        "resolved_incidents": len(resolved_incidents),
        "open_loops": open_loops,
        "closed_loop_rate": closed_loop_rate,
        "avg_mttr_minutes": avg_mttr_minutes,
        "active_patterns": active_patterns,
        "decommissioned_patterns": decommissioned_patterns,
        "total_deflections": deflections["total_applied"],
        "total_minutes_saved": deflections["total_minutes_saved"],
        "severity_breakdown": severity_counts,
        "top_services": top_services,
    }
