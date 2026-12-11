# Report version history and database undo

The report version workflow and limited SQLite undo use the existing reviewed confirmation path.

## Report version history

Store reviewed checkpoints by report ID and version. Each saved checkpoint captures the title, body, charts, timestamp and author when known. For legacy reports, show the current reviewed document and preserve it before the next content save. A live editing session continues to use its working document and operation log.

Create a checkpoint in the same repository transaction as a save that changes reviewed content or a restore. Compare a prior version side by side with the current reviewed version. Restore creates a new version using the current publication state. It requires the current reviewed version and live revision. If someone is editing or the server holds an unreviewed draft, restore waits for the editor to resolve the draft. A restore marker detects edits queued before the restoration so their text can be recovered locally.

Open version history from the existing report reader. Use the report overlay for the version list, comparison and restoration controls so readers keep their workspace context and familiar close and focus behavior.

The repository retains every saved checkpoint for the life of the report. Restoring a checkpoint appends a version and preserves its source and all intervening versions. Historical content requires current permission to edit that report. Checkpoints follow the report when it moves, and permanent deletion removes its checkpoints. The reader requires confirmation before restoring.

## Database undo and recovery previews

Use `GENIE_LOCAL_SQLITE_UNDO=1` locally or `GENIE_HOSTED_SQLITE_UNDO=1` on Azure SQL snapshot hosting. Undo supports workspace-owner UPDATE statements on managed SQLite files when one literal assignment targets one row by its integer primary key. The encrypted snapshot holds one previous scalar value, a row key, a schema version and the post-update digest. Triggers, foreign key dependencies, additional unique indexes, unsupported statements and large snapshots are ineligible. Snapshots are eligible for seven days and expired snapshots are removed on the next capture. Hosting pauses new capture at 128 active snapshots or when less than 4 MiB of archive capacity remains. Hosted snapshots are limited to 8 KiB each. The authoritative archive commits the data and repository together and requires the same encryption key after recovery.

Capture the snapshot while holding the same transaction and locks used to verify and apply the original change. For PostgreSQL, add undo only after receipt support can be required for the target and snapshot durability can be demonstrated across the same commit boundary. An unresolved or failed original command cannot be undone.

Undo is a new pending change and needs the current permission and confirmation token. Preview and confirmation verify the affected table and schema. A write with an unrecorded outcome or a later recorded write to the same table blocks undo, including a write that restored the same values. Out-of-band edits are detected through their effect on the stored digests. It restores the scalar through a bound parameter. History records the original command reference and a separate confirmation without copying the previous value into SQL text. An executed undo returns its stored result on repeat confirmation. A crash between the SQLite commit and the History write leaves the request unresolved and prevents replay.

Start an undo preview from the original command in History. Use the existing command review and confirmation components for the proposed change, including their pending-state controls and destructive-action warnings.

DELETE, INSERT, PostgreSQL and schema changes require separate recovery designs and explicit approval before execution support. Dropping a table or column requires backup and restore validation with retained schema, dependencies and constraints.
