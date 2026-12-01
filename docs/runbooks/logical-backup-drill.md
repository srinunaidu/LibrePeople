# Logical backup + proven restore drill (LibrePeople)

Wave7 hire lane, criterion 8. The SuperAdmin backup story has **no
in-app backup runner** by design: `GET /admin/status` is read-only and
reports what the operator arranged (plus the last proven drill). The
operator dumps with `backend/scripts/backup_logical.py`, restores into
an **empty** database with the exact commands below, and records the
drill (`BACKUP_LAST_DRILL_*`) so the status endpoint and the Backup &
Restore screen can prove it.

## 0. Prerequisites

| Step | Needs |
|---|---|
| dump (sqlite) | Python stdlib only (`sqlite3.iterdump`); `DATABASE_URL` pointing at the source |
| dump (postgres) | `pg_dump` on the machine that runs the script; connection via `DATABASE_URL=postgresql://…` |
| restore (sqlite) | `sqlite3` CLI; a target path that does **not** exist yet |
| restore (postgres) | `pg_restore` + an empty scratch database (never the live one) |
| verify | `python -m scripts.migrate status` on the restored database |

## 1. Dump (logical backup)

```sh
cd backend
python -m scripts.backup_logical --out /var/backups/karmathy/karmathy-<timestamp>.sql    # sqlite
python -m scripts.backup_logical --out /var/backups/karmathy/karmathy-<timestamp>.dump   # postgres (pg_dump custom format)
```

The script prints the artifact path, byte size, SHA-256 and the migration
head at dump time. Write the head next to the archive:

```sh
echo "<head-from-above>" > /var/backups/karmathy/karmathy-<timestamp>.sql.head.txt
```

## 2. Restore into an EMPTY database (the drill)

Never over a live database. The target must not exist (sqlite creates it)
or must be a freshly dropped/created scratch database (postgres).

```sh
# SQLite: the file must not exist; sqlite3 creates it from the dump.
rm -f /tmp/drill-restore.db
sqlite3 /tmp/drill-restore.db < /var/backups/karmathy/karmathy-<timestamp>.sql

# PostgreSQL: drop/create the scratch database, then restore into it.
pg_restore --clean --if-exists \
  -d "$DRILL_DATABASE_URL" /var/backups/karmathy/karmathy-<timestamp>.dump
```

## 3. Verify the restore

```sh
cd backend
DATABASE_URL="sqlite:////tmp/drill-restore.db" python -m scripts.migrate status
```

The restored database must report `current == head` (the migration chain
head, `0059_termination_last_day` at the time of writing), and row counts
/ spot checks must match the source (e.g. the seeded operator account,
document counts).

## 4. Record the drill

Set the deployment's drill record (environment / deployment config — the
same surface as the other `BACKUP_*` reporting values):

```sh
BACKUP_LAST_DRILL_AT="<UTC ISO-8601 of the drill>"
BACKUP_LAST_DRILL_TARGET="sqlite:////tmp/drill-restore.db"   # the disposable target
BACKUP_LAST_DRILL_RESULT="restore-ok"
```

`GET /api/v1/admin/status` then surfaces
`backup.last_drill = {at, target, result}`, and the Backup & Restore
screen (`/admin/backup`, SuperAdmin only) proves it. An unrecorded drill
is reported as `null` — never invented. No settings values are rendered
anywhere in that flow (FN-02).

## 5. Last proven drill (evidence)

- **When (UTC):** 2026-11-30 (drill run during wave7 implementation)
- **Source:** fresh sqlite database migrated to head via
  `python -m scripts.migrate upgrade` (`current == head ==
  0059_termination_last_day`, 121 tables), plus one seeded operator row
- **Dump:** `python -m scripts.backup_logical --out
  /tmp/wave7-backup/karmathy-20261130.sql` →
  82,158 bytes,
  `sha256:a78ae3c37b05a8a5660b2f686513c5f0e098d1e93d51040442ed4e727cd2b465`,
  head `0059_termination_last_day`
- **Restore:** `rm -f /tmp/wave7-drill-restore.db &&
  sqlite3 /tmp/wave7-drill-restore.db <
  /tmp/wave7-backup/karmathy-20261130.sql` → exit 0
- **Verify:** restored database opens, seeded `drill_op` operator row
  present, `python -m scripts.migrate status` reports
  `current == head == 0059_termination_last_day`
- **Result:** `restore-ok`
- **Target recorded as:** `sqlite:////tmp/wave7-drill-restore.db`
  (disposable; removed after the drill)

## 6. Notes

- Storage durability is a separate concern (criterion 5): the document
  bytes live under `STORAGE_BACKEND`/`LOCAL_STORAGE_DIR`. A database-only
  restore does not move stored files; the durable-filesystem (or object
  storage) outlives the database restore by design. Never claim the
  default `/tmp/karmathy-storage` as durable — see
  `docs/runbooks/local-deploy.md` and `.env.example`.
- PostgreSQL production restores follow the same shape with
  `scripts/db_backup.sh` / `scripts/db_restore.sh`
  (see `docs/runbooks/db-backup-restore.md`); this runbook's sqlite drill
  proves the procedure, not the production archive.
