# Procurement storage policy — Drive first
Google Drive is the sole authoritative persistent data store. The CURRENT.json pointer selects a verified immutable snapshot. All workers must pull the pointed snapshot into a new temporary directory before modifying data. Never treat a stale PC database as canonical. GitHub stores source code, workflows and handoff documentation, not raw operational datasets.

## Batch lifecycle
1. Read CURRENT.json and record the starting snapshot.
2. Pull into a fresh temporary workspace with g2b_drive_store.py pull. Verify SHA-256, exact file set and SQLite integrity.
3. Run collection, import and analysis against that workspace. Keep only one publishing writer. Parallel workers can create isolated outputs but do not publish independently.
4. Publish with --base set to the starting snapshot. Upload a new immutable snapshot; verify all files and the manifest; advance CURRENT.json only after validation. A stale starting snapshot must be reconciled, not overwritten.
5. Read back CURRENT.json. Once successful, delete only this batch's disposable temporary workspace, not preexisting user data. No scheduled or permanent TH PC data backups.
6. If upload/verification fails, do not advance CURRENT.json. Keep failed work temporarily for retry, and report the failure.

Use an authorized rclone Drive remote; configure the target folder privately via G2B_DRIVE_FOLDER_ID. Never upload API secrets, credentials, private keys, or transfer inboxes. Existing local files are not deleted by this change. Cloud snapshots are retained in Drive for recovery. The current implementation assumes one publisher; the prepublish check is not a distributed atomic lock. No concurrent publishers until a lock or equivalent orchestration has been implemented.

Commands:
- python g2b_drive_store.py current
- python g2b_drive_store.py pull --work <new-temporary-directory>
- python g2b_drive_store.py publish --work <temporary-directory> --base <starting-snapshot>
- python g2b_drive_store.py self-test

A batch is complete only when the Drive publication has passed verification. The local PC is an execution environment, not a backup destination.
