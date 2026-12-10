"""Local opt-in compensation for an exact-key SQLite UPDATE of one scalar."""

import json
import math
from pathlib import Path
import re
import secrets
import time

from . import cloud_state, observability, preview_guard, settings
from .connections import CredentialVault
from .repository import _now
from .sql_tools import quote_identifier


_IDENTIFIER = r'(?:"(?:[^"]|"")*"|[a-z_][a-z0-9_]*)'
_LITERAL = r"(?:NULL|'(?:[^']|'')*'|[+-]?\d+(?:\.\d+)?)"
_UPDATE = re.compile(rf"UPDATE\s+({_IDENTIFIER})\s+SET\s+({_IDENTIFIER})\s*=\s*{_LITERAL}"
                     rf"\s+WHERE\s+({_IDENTIFIER})\s*=\s*(-?\d{{1,19}})\s*;?",
                     re.IGNORECASE | re.ASCII)
_MAX_VALUE_BYTES = 4096
_MAX_HOSTED_SNAPSHOT_BYTES = 8192
_RETENTION_SECONDS = 7 * 24 * 60 * 60


def enabled():
    return (observability.local_enabled() and settings.value("GENIE_LOCAL_SQLITE_UNDO") == "1"
            or settings.hosted_feature("GENIE_HOSTED_SQLITE_UNDO"))


def can_capture():
    return enabled() and (observability.local_enabled() or cloud_state.can_record_optional_state())


def permitted(access, path, directories):
    return enabled() and access and access["role"] == "owner" and any(
        Path(path).is_relative_to(directory.resolve()) for directory in directories)


def capture(connection, sql):
    match = _UPDATE.fullmatch(sql.strip())
    if not match:
        return None
    table, column, key_column = (name.strip('"').replace('""', '"') for name in match.groups()[:3])
    key = int(match[4])
    if not -(2**63) <= key < 2**63:
        return None
    tables = connection.execute("SELECT name,type FROM pragma_table_list WHERE schema='main' LIMIT 257").fetchall()
    if len(tables) > 256 or not any(row[0] == table and row[1] == "table" for row in tables):
        return None
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE", (table,)).fetchone():
        return None
    if connection.execute('SELECT 1 FROM pragma_index_list(?) WHERE "unique" AND origin!=\'pk\'', (table,)).fetchone():
        # An implicit ON CONFLICT REPLACE can delete a second row without counting it.
        return None
    for name, kind in tables:
        if kind != "table" or name.startswith("sqlite_"):
            continue
        for dependency in connection.execute("SELECT \"table\" FROM pragma_foreign_key_list(?)", (name,)):
            if name == table or dependency[0].lower() == table.lower():
                return None
    columns = connection.execute("SELECT name,type,pk,hidden FROM pragma_table_xinfo(?)", (table,)).fetchall()
    if any(row[3] for row in columns):
        return None
    primary = [row for row in columns if row[2]]
    if len(primary) != 1 or primary[0][0] != key_column or primary[0][1].upper() != "INTEGER":
        return None
    if column == key_column or column not in {row[0] for row in columns}:
        return None
    statement = (
        f"UPDATE {quote_identifier(table)} SET {quote_identifier(column)} = ? "
        f"WHERE {quote_identifier(key_column)} = ?"
    )
    row = connection.execute(f"SELECT {quote_identifier(column)} FROM {quote_identifier(table)} "
                             f"WHERE {quote_identifier(key_column)}=?", (key,)).fetchone()
    if row is None:
        return None
    before = row[0]
    if (type(before) not in (str, int, float, type(None)) or
            (type(before) is float and not math.isfinite(before)) or
            (type(before) is str and len(before.encode()) > _MAX_VALUE_BYTES)):
        return None
    return {"table": table, "statement": statement, "before": before, "key": key,
            "schema_version": connection.execute("PRAGMA schema_version").fetchone()[0]}


def save(repository, command_id, workspace_id, snapshot, guard):
    encrypted = CredentialVault(repository.path).encrypt({**snapshot, "guard": guard})
    hosted = not observability.local_enabled()
    if hosted and len(encrypted) > _MAX_HOSTED_SNAPSHOT_BYTES:
        return
    now = int(time.time())
    with repository._connection(write=True) as connection:
        connection.execute("DELETE FROM database_undo_snapshots WHERE expires_at<=?", (now,))
        if hosted and connection.execute(
                "SELECT 1 FROM database_undo_snapshots LIMIT 1 OFFSET 127").fetchone():
            return
        connection.execute("INSERT INTO database_undo_snapshots VALUES(?,?,?,?,NULL)",
                           (command_id, workspace_id, encrypted, now + _RETENTION_SECONDS))


def available(repository, workspace_id):
    with repository._connection() as connection:
        return {row[0] for row in connection.execute("""
            SELECT command_id FROM database_undo_snapshots
            WHERE workspace_id=? AND expires_at>? AND undo_command_id IS NULL
        """, (workspace_id, int(time.time())))}


def _snapshot(connection, command_id, workspace_id):
    row = connection.execute("""
        SELECT * FROM database_undo_snapshots WHERE command_id=? AND workspace_id=? AND expires_at>?
    """, (command_id, workspace_id, int(time.time()))).fetchone()
    if row is None:
        raise ValueError("This undo snapshot is unavailable or has expired.")
    return row


def verify(database, repository_db, original_id, snapshot, undo_id=0):
    later_write = repository_db.execute("""
        SELECT 1 FROM sql_commands c JOIN requests r USING(request_id) JOIN sessions s USING(session_id)
        JOIN command_targets t USING(command_id)
        JOIN sql_commands original ON original.command_id=?
        JOIN requests original_request ON original_request.request_id=original.request_id
        JOIN sessions original_session ON original_session.session_id=original_request.session_id
        WHERE s.database_id=original_session.database_id AND c.command_id!=original.command_id
          AND c.command_id!=?
          AND (c.status='running' OR (c.status='executed' AND c.completed_at>=original.completed_at))
          AND t.access_type!='read' AND t.table_name=? COLLATE NOCASE LIMIT 1
    """, (original_id, undo_id, snapshot["table"])).fetchone()
    targets = [{"table_name": snapshot["table"]}]
    if (later_write or preview_guard.sqlite_snapshot(database, targets) != snapshot["guard"] or
            database.execute("PRAGMA schema_version").fetchone()[0] != snapshot["schema_version"]):
        raise preview_guard.StalePreview("The database changed after the original update. Undo would overwrite later work.")


def prepare(repository, database, session_id, workspace_id, original_id):
    with repository._connection(write=True) as connection:
        original = repository._command(connection, original_id, session_id)
        if original["status"] != "executed" or original.get("undo_of"):
            raise ValueError("Choose a completed update with an undo snapshot.")
        row = _snapshot(connection, original_id, workspace_id)
        if row["undo_command_id"]:
            return repository._command(connection, row["undo_command_id"], session_id)
        snapshot = CredentialVault(repository.path).decrypt(row["encrypted"])
        verify(database, connection, original_id, snapshot)
        timestamp = _now()
        request_id = connection.execute("""INSERT INTO requests(session_id,request_text,submitted_at)
            VALUES(?,?,?)""", (session_id, f"Undo update from command {original_id}", timestamp)).lastrowid
        command_id = connection.execute("""INSERT INTO sql_commands(request_id,sql_text,summary,presentation_json,
            kind,operation,requires_confirmation,confirmation_token,created_at)
            VALUES(?,?,?,?,'DML','UPDATE',1,?,?)""",
            (request_id, snapshot["statement"], "Restore the previous value in one row.",
             json.dumps({"undo_of": original_id}), secrets.token_urlsafe(32), timestamp)).lastrowid
        connection.execute("INSERT INTO dml_commands(command_id,dml_operation) VALUES(?,'UPDATE')", (command_id,))
        connection.execute("""INSERT INTO command_targets(command_id,table_name,access_type)
            VALUES(?,?,'write')""", (command_id, snapshot["table"]))
        connection.execute("UPDATE database_undo_snapshots SET undo_command_id=? WHERE command_id=?",
                           (command_id, original_id))
        return repository._command(connection, command_id, session_id)


def apply(repository, database, command, workspace_id):
    database.execute("BEGIN IMMEDIATE")
    with repository._connection() as connection:
        row = _snapshot(connection, command["undo_of"], workspace_id)
        if row["undo_command_id"] != command["command_id"]:
            raise ValueError("This undo request is unavailable.")
        snapshot = CredentialVault(repository.path).decrypt(row["encrypted"])
        verify(database, connection, command["undo_of"], snapshot, command["command_id"])
    cursor = database.execute(snapshot["statement"], (snapshot["before"], snapshot["key"]))
    if cursor.rowcount != 1:
        raise ValueError("The original row was not available for restoration.")
