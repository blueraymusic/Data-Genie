"""Workspace-local events with no SQL, user values, or error text."""

from datetime import datetime
import time

from . import cloud_state, settings


def local_enabled():
    return not settings.public_url() and settings.value("GENIE_CLOUD_STATE") != "azure_sql"


def hosted_enabled():
    return settings.hosted_feature("GENIE_HOSTED_OBSERVABILITY")


def enabled():
    return local_enabled() or hosted_enabled()


def can_record():
    return local_enabled() or (hosted_enabled() and cloud_state.can_record_optional_state())


def record(connection, workspace_id, key, source, event, resource, outcome, *, at=None, latency=None):
    local = local_enabled()
    if not local and not (hosted_enabled() and cloud_state.can_record_optional_state()):
        return
    now = int(time.time() * 1000) if at is None else at
    connection.execute("""
        INSERT INTO workspace_events(workspace_id,event_key,occurred_at,source,event,resource,outcome,latency)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(workspace_id,event_key) DO NOTHING
    """, (workspace_id, key, now, source, event, resource, outcome, latency))
    if not local:
        # Reserve a fixed amount of the hosted snapshot across every workspace.
        connection.execute("""
            DELETE FROM workspace_events WHERE event_id <= (
                SELECT event_id FROM workspace_events ORDER BY event_id DESC LIMIT 1 OFFSET 1000
            )
        """)
        return
    connection.execute("""
        DELETE FROM workspace_events WHERE event_id IN (
            SELECT event_id FROM workspace_events WHERE workspace_id=?
            ORDER BY occurred_at DESC,event_id DESC LIMIT -1 OFFSET 2000
        )
    """, (workspace_id,))


def command_event(connection, command, event, outcome, when=None, *, original=None):
    if not can_record():
        return
    scope = connection.execute("""
        SELECT wd.workspace_id,d.database_id,d.connection_id FROM sessions s
        JOIN workspace_databases wd USING(database_id) JOIN databases d USING(database_id)
        WHERE s.session_id=?
    """, (command["session_id"],)).fetchone()
    if not scope:
        return
    if original is not None and not connection.execute("""
        SELECT 1 FROM workspace_events WHERE workspace_id=? AND event_key=?
    """, (scope["workspace_id"], f"command:{original}:Confirmation rejected:Stale preview")).fetchone():
        return
    timestamp = datetime.fromisoformat(when) if when else None
    latency = None
    if timestamp and command["started_at"] and event in {"Database execution", "Confirmation rejected"}:
        latency = max(0, round((timestamp - datetime.fromisoformat(command["started_at"])).total_seconds() * 1000))
    source = "PostgreSQL" if scope["connection_id"] else "SQLite"
    record(connection, scope["workspace_id"], f'command:{command["command_id"]}:{event}:{outcome}',
           source, event, f'Database {scope["database_id"]}', outcome,
           at=int(timestamp.timestamp() * 1000) if timestamp else None, latency=latency)


def recovery_failure(repository, command):
    if can_record():
        with repository._connection(write=True) as connection:
            command_event(connection, command, "PostgreSQL recovery", "Unresolved")


def workspace_feed(repository, account_id, workspace_id):
    from .reports import REPORT_PRESENCE_SECONDS
    from .workspaces import WorkspaceStore

    if not enabled():
        raise PermissionError("Developer observability is disabled for this installation.")
    now = int(time.time() * 1000)
    with repository._connection() as connection:
        WorkspaceStore._membership(connection, account_id, workspace_id, owner=True)
        rows = connection.execute("""
            SELECT event_id AS id,occurred_at AS time,source,event,resource,outcome,latency
            FROM workspace_events WHERE workspace_id=? AND occurred_at>=?
            ORDER BY occurred_at DESC,event_id DESC
        """, (workspace_id, now - 7 * 24 * 60 * 60 * 1000)).fetchall()
        editing = connection.execute("""
            SELECT COUNT(DISTINCT e.account_id),COUNT(DISTINCT e.report_id)
            FROM report_live_editors e JOIN workspace_reports r USING(report_id)
            JOIN workspace_members m ON m.workspace_id=r.workspace_id AND m.account_id=e.account_id
            JOIN accounts a ON a.account_id=e.account_id
            WHERE r.workspace_id=? AND r.deleted_at IS NULL AND e.last_seen>=? AND a.password_hash!='!deleted'
            AND (m.role='owner' OR (m.role='member' AND e.account_id=r.author_id AND r.published=0))
        """, (workspace_id, now // 1000 - REPORT_PRESENCE_SECONDS)).fetchone()
        sessions = connection.execute("""
            SELECT COUNT(*) FROM sessions s JOIN workspace_databases wd USING(database_id)
            JOIN workspace_members m ON m.workspace_id=wd.workspace_id AND m.account_id=s.account_id
            WHERE wd.workspace_id=? AND s.ended_at IS NULL
        """, (workspace_id,)).fetchone()[0]
    return {"events": [dict(row) for row in rows], "end": now + 1,
            "active": {"editors": editing[0], "reports": editing[1], "sessions": sessions}}
