# Concurrency and recovery

## Hosted scratch storage

The Azure SQL snapshot remains authoritative. Hosted workers use a local OS lock on the existing scratch ownership marker with a ten-second acquisition timeout. The lock spans the SQL state transaction, filesystem work and rollback cleanup. App Service containers with separate local filesystems continue to coordinate through the Azure SQL state row. Request-scoped copies would currently require changing how persisted database paths and the repository root are resolved, and would copy the workspace on every request.

The cache's clean marker is local and excluded from the snapshot. A request removes it before restoring or changing files and recreates it after Azure SQL acknowledges the commit. After a process dies, the OS releases the local lock. The next holder reloads from Azure SQL if the clean marker is missing, even when the cached and persisted revisions match. Restore checks archive limits, paths and entry checksums before replacing files. Reloading can be repeated after another interruption. For an unknown commit outcome, the next request reads the authoritative revision and payload. It never replays the original operation.

This fixes the shared scratch rollback race within one host and preserves the existing scratch ownership checks. Most hosted requests still queue on the Azure SQL state row. The configured Gunicorn worker count stays at one. The [Step 9 local benchmark](benchmarks/step-9-report.md) compares one, two and four workers with disposable fixtures. Azure-specific performance requires separate validation.

## Stale previews

The repository stores up to 2,000 recent rejection events. Each contains the rejected command ID, database ID, account ID when available, affected table names, timestamp, preview age, reason and the latest recorded write touching those targets when one exists. An external writer may have no matching command in Data Genie history.

The dashboard counts later commands with identical SQL when the same signed-in account prepared them after the rejection and executed them against the same database. The match records the command ID and completion time. Different SQL, anonymous local sessions and unexecuted commands leave the event unlinked. A repeat of identical SQL may be unrelated to the original rejection.

An operator with authorized repository access can inspect counts using SQLite. The database ID is part of the grouping because different connections can have tables with the same name.

```sql
SELECT database_id, resource.value AS table_name, COUNT(*) AS rejections,
       COUNT(exact_retry_at) AS matching_subsequent_commands
FROM stale_preview_events, json_each(resources_json) AS resource
GROUP BY database_id, resource.value
ORDER BY rejections DESC;
```

## Report lifecycle

Delete and move check for other authorized active editors in the same repository write transaction as the lifecycle change. A conflicting action returns HTTP 409. Editors receive notice through the normal poll and can keep editing. Presence expires after 15 seconds. An offline client's unsubmitted keystrokes can only be kept in that client.

Deletion hides the report, its PDF and its live draft. The reviewed snapshot and server-held working draft remain in the repository. The person who deleted it can restore it if they still have the same permissions. Restore preserves publication and increments the version. Move still makes the destination draft private and carries the server-held working text. Account and whole-workspace deletion continue to apply their separate data-removal rules.

## PostgreSQL commit and history

The PostgreSQL connector verifies the preview and executes the statement under one transaction. It commits before the workbench advances dependent preview guards and writes final repository history. Earlier versions could mark a committed write as failed if History could not be saved. The website now offers **Check execution status** in History for eligible commands in the active session.

1. Confirmation reserves a durable intent, identified by a UUID derived from the approved command and confirmation identity. The intent binds to the saved connection and target. Hosted deployments commit it independently in `dbo.data_genie_postgres_intents` in the existing Azure SQL database. Local deployments use the repository. An existing intent can only be reconciled. It does not authorize dispatching the SQL again.
2. PostgreSQL writes a receipt keyed by operation UUID in the same transaction as the verified mutation if the target has the protected receipt table. A transaction-scoped advisory lock coordinates receipt reads and writes for that operation. The receipt contains the UUID and affected row count. An acknowledged commit also records that count independently in the intent store. See [PostgreSQL advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html#ADVISORY-LOCKS).
3. Reconciliation checks the approved token and current access, then uses either the independent acknowledgement or the original target's receipt to repair History without changing user data. It invalidates later write previews in that request when their post-write guard cannot be confirmed. A prior known failure before commit is recorded separately from an unknown outcome. If there is no commit evidence, the app leaves the outcome unresolved and never replays the command. Recovery does not reconstruct previously returned row values.

For an isolated staging target, its database administrator can provision the receipt table. Replace `data_genie_app` with the dedicated login used for that connection. Provision it in the same PostgreSQL database as the target tables. The app's normal schema selector excludes the recovery schema. Keep the schema owned by a trusted administrator who is separate from the app login.

```sql
CREATE SCHEMA _data_genie_recovery;
CREATE TABLE _data_genie_recovery.execution_receipts (
    operation_id uuid PRIMARY KEY,
    changes bigint NOT NULL CHECK (changes >= 0)
);
REVOKE ALL ON SCHEMA _data_genie_recovery FROM PUBLIC;
GRANT USAGE ON SCHEMA _data_genie_recovery TO data_genie_app;
GRANT SELECT, INSERT ON _data_genie_recovery.execution_receipts TO data_genie_app;
```

Connections without receipt permissions retain normal confirmed-write support. If the app dies after the target commit and before recording the independent acknowledgement, they have no automatic proof of the outcome. Keep intent and receipt records for any outstanding history. Existing interrupted commands from before this feature have no execution intent. Separate PostgreSQL and workspace backups must preserve their respective evidence.

### Administrator reconciliation

1. Find the original command in History and use **Check execution status** from its active, authorized session. Record the environment, connection identity, command reference and time through the existing incident process.
2. Treat an acknowledged commit or a matching receipt on the original target as **committed**. Reconcile through History and verify the result there. Treat a recorded pre-commit abort as **not committed** and prepare a fresh preview if the user still wants the change.
3. Treat unavailable evidence or an absent receipt as **unresolved**. Preserve the intent, workspace snapshot and target records. An administrator can investigate the target's audited transactions through the connection owner. Keep the operation unresolved until there is reliable evidence. Recovery issues status reads and never dispatches the original change.

Receipt-enabled targets need a trusted owner, a persistent receipt table with no enabled triggers or rules, and the application privileges shown above. A failed or unverifiable receipt insert aborts the same PostgreSQL transaction as the modification.

## Step 8 — Controlled Azure live-environment validation

The existing Web App and Azure SQL database serve live traffic and contain working data. Treat them as the live environment during validation. Start with read-only inventory and backup verification. Approval for a deployment, migration, receipt provisioning, or configuration change is separate from approval to inspect the environment. Worker interruptions, fault injection, and destructive recovery exercises belong in disposable fixtures.

## Migration rollback review

The repository migrations add report lifecycle and revision columns and create history and recovery tables. Existing reviewed and working reports are covered by a migration preservation test. A pre-upgrade build can read the additive schema, but its report visibility rules allow it to list reports that the current build hides with `deleted_at`. Older confirmation code also has no knowledge of the independent PostgreSQL intent table. A binary downgrade can therefore expose deleted reports or offer an unresolved write for execution again.

### Application rollback

Before an approved staging migration, pause writes to the isolated app and record its bundle revision. Capture a consistent copy of the workspace and a separate copy of the durable intent table. Keep the PostgreSQL target and receipts available at their corresponding checkpoints. Verify the copies by restoring them into disposable, isolated storage. Check database integrity, foreign keys, existing history and report drafts before resuming writes.

If a staging migration fails before writes resume, keep the app out of service while restoring the pre-change bundle and workspace from the same checkpoint. If new writes or deletes have occurred, retain the post-change data and execution evidence. Prefer a forward fix that respects the current visibility and confirmation rules. Restoring Data Genie's history cannot reverse a commit on a separate PostgreSQL server. Resolve every uncertain execution before considering a revert, and keep the current app stopped if it cannot safely resume.

### Schema rollback

Treat a downgrade of the application bundle and a schema reversal as independent decisions once the upgrade accepts writes. Review the compatibility of the old binary with current storage first. An additive migration can often stay in place. A schema reversal requires an isolated rehearsal and an approved plan for any fields or records it removes.

### Data recovery

Restore data only from a verified checkpoint with an approved recovery scope. Compare the restored workspace with the retained PostgreSQL receipts and intents before reopening writes. Reconcile independent commits through History.

### Forward-compatible remediation

Patch the current release while retaining the post-upgrade schema, records and receipts. Recheck report visibility, unknown execution outcomes and confirmation guards before resuming writes.

## Workspace observability

The signed-in workspace reads the feed through the existing workspace owner check. Historical events are scoped to the workspace that owned the operation when it was recorded. Older records without this provenance are excluded. The feed shows up to seven days of events and omits SQL, row values, report bodies and raw errors. A matching command records an exact execution match without inferring why a person ran it.

Report presence and open database sessions appear separately from historical events. An open database session is a session with no recorded end time. Local storage holds up to 2,000 events per workspace. Azure SQL snapshot hosting can opt in with `GENIE_HOSTED_OBSERVABILITY=1`. It keeps up to 1,000 events across the installation and pauses event capture when less than 4 MiB of snapshot capacity remains. The standalone synthetic demonstration is available in Vite development mode.

## SQLite WAL evaluation

The local fixture starts in rollback journal mode and switches a temporary managed database to WAL. An open reader keeps its original snapshot while another connection commits. SQLite's backup API copies the committed change. A passive checkpoint leaves the pinned page in the WAL. A truncate checkpoint completes after the reader ends. The hosted archive code also restores a quiescent database with a committed WAL sidecar, passes `integrity_check` and can return the restored database to rollback journal mode.

The local crash test also restores a committed WAL after the writer exits without closing its connection. Its uncommitted write is absent from the recovered database. The archive tests have no writer or checkpoint running during the copy. The hosted adapter archives files individually. Copying an active main file and WAL independently can capture different points in time. Before a rollout, establish that every writer and checkpoint participates in the snapshot boundary, or create stable copies with SQLite's backup API under the hosted request lock. Test restore of repository history and managed databases together using the deployed SQLite version and Azure filesystem. Keep existing and externally managed files on their configured journal mode unless explicitly migrated. See [SQLite WAL and checkpoints](https://www.sqlite.org/wal.html).
