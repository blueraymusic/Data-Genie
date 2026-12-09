"""Durable PostgreSQL confirmation intents and target-side receipts."""

from contextlib import contextmanager
from hashlib import sha256
import json
from uuid import UUID

from . import cloud_state, settings
from .connections.errors import ConnectionFailure


RECEIPT_SCHEMA = "_data_genie_recovery"
RECEIPTS = "_data_genie_recovery.execution_receipts"


def unresolved(message="The PostgreSQL change may have committed. Check its status in History before preparing it again."):
    return ConnectionFailure(message, "postgres_recovery_required", "check_history", 409)


class Execution:
    def __init__(self, repository, session, command, config):
        self.repository = repository
        # Session and confirmation identities survive restoration of a workspace
        # snapshot. A recycled numeric command ID cannot reuse an intent.
        identity = [session["session_id"], command["command_id"], command["confirmation_token"]]
        self.operation_id = str(UUID(bytes=sha256(json.dumps(identity).encode()).digest()[:16], version=4))
        target = [session["connection_id"], *(config[key] for key in ("host", "port", "dbname", "schema_name", "user"))]
        self.target = sha256(json.dumps(target).encode()).hexdigest()
        self.commit_started = False

    @contextmanager
    def _cursor(self, *, write=False):
        if not settings.public_url():
            with self.repository._connection(write=write) as connection:
                yield connection.cursor(), "postgres_execution_intents", "?", ""
            return
        # The workspace snapshot transaction is still open. This connection
        # commits only the intent table so workspace rollback cannot erase it.
        connection = cloud_state.connect()
        try:
            cursor = connection.cursor()
            cursor.execute("SET LOCK_TIMEOUT 5000")
            cursor.execute("""IF OBJECT_ID(N'dbo.data_genie_postgres_intents',N'U') IS NULL
                CREATE TABLE dbo.data_genie_postgres_intents (
                    operation_id char(36) NOT NULL PRIMARY KEY, target char(64) NOT NULL,
                    changes bigint NULL CHECK(changes>=-1))""")
            yield cursor, "dbo.data_genie_postgres_intents", "%s", " WITH (UPDLOCK,HOLDLOCK)" if write else ""
            connection.commit()
        finally:
            connection.close()

    def reserve(self):
        """Return true only to the caller who durably reserves execution."""
        with self._cursor(write=True) as (cursor, table, param, lock):
            row = self._select(cursor, table, param, lock)
            if row is not None:
                return False
            cursor.execute(f"INSERT INTO {table}(operation_id,target) VALUES({param},{param})",
                           (self.operation_id, self.target))
            return True

    def _select(self, cursor, table, param, lock):
        cursor.execute(f"SELECT target,changes FROM {table}{lock} WHERE operation_id={param}", (self.operation_id,))
        row = cursor.fetchone()
        if row is not None and row[0] != self.target:
            raise unresolved("The original PostgreSQL connection is required to check this change.")
        return row

    def outcome(self):
        with self._cursor() as (cursor, table, param, lock):
            row = self._select(cursor, table, param, lock)
            return (True, row[1]) if row is not None else (False, None)

    def record(self, changes):
        # -1 means the app knows that no commit was attempted. NULL means the
        # outcome requires evidence from the original target.
        with self._cursor(write=True) as (cursor, table, param, lock):
            row = self._select(cursor, table, param, lock)
            if row is None or (row[1] is not None and row[1] != changes):
                raise unresolved()
            if row[1] is None:
                cursor.execute(f"UPDATE {table} SET changes={param} WHERE operation_id={param}",
                               (changes, self.operation_id))

    def lock_target(self, connection):
        key = int.from_bytes(UUID(self.operation_id).bytes[:8], "big", signed=True)
        connection.execute("SELECT pg_catalog.pg_advisory_xact_lock(%s)", (key,))

    def receipt(self, connection):
        return connection.execute(f"SELECT changes FROM {RECEIPTS} WHERE operation_id=%s",
                                  (self.operation_id,)).fetchone()

    def insert_receipt(self, connection, changes):
        connection.execute(f"INSERT INTO {RECEIPTS}(operation_id,changes) VALUES(%s,%s)",
                           (self.operation_id, changes))
        stored = self.receipt(connection)
        if stored is None or stored["changes"] != changes or not has_receipts(connection, write=True):
            raise ValueError("The PostgreSQL receipt could not be verified. The change was rolled back.")


def has_receipts(connection, *, write=False):
    row = connection.execute("""
        SELECT c.relpersistence='p' AND c.relkind='r' AND NOT c.relrowsecurity
            AND pg_catalog.has_schema_privilege(n.oid,'USAGE')
            AND pg_catalog.has_table_privilege(c.oid,'SELECT')
            AND (NOT %s OR pg_catalog.has_table_privilege(c.oid,'INSERT')) AS supported,
            EXISTS(SELECT 1 FROM pg_catalog.pg_trigger t WHERE t.tgrelid=c.oid AND t.tgenabled<>'D')
                OR EXISTS(SELECT 1 FROM pg_catalog.pg_rewrite r WHERE r.ev_class=c.oid AND r.ev_enabled<>'D')
                AS has_side_effects
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=%s AND c.relname='execution_receipts'
    """, (write, RECEIPT_SCHEMA)).fetchone()
    if row is None or not row["supported"]:
        return False
    if row["has_side_effects"]:
        raise ValueError("The PostgreSQL receipt table must have no enabled triggers or rules.")
    return True
