"""Logical backup: dump the database to a restorable artifact (wave7, criterion 8).

The SuperAdmin backup story has no in-app runner by design (status stays
read-only): the operator dumps with this script, restores into an EMPTY
database with the documented command, and records the drill
(BACKUP_LAST_DRILL_* — see docs/runbooks/logical-backup-drill.md).

Usage
-----
SQLite (development / single-tenant installs)::

    cd backend && python -m scripts.backup_logical --out /var/backups/karmathy/karmathy-20261130.sql

PostgreSQL (production)::

    cd backend && python -m scripts.backup_logical --out /var/backups/karmathy/karmathy-20261130.dump

The script picks the dumper from DATABASE_URL: ``sqlite3`` databases are
dumped with the stdlib ``iterdump`` (no external tools); anything else
uses ``pg_dump --format=custom`` when it is on PATH. The artifact path,
its SHA-256 and the migration head at dump time are printed — record the
head next to the archive (``<artifact>.head.txt``) so a restore can be
verified against the chain.

Restore (into an EMPTY database — never over a live one)::

    # SQLite: the file must not exist; sqlite3 creates it from the dump.
    rm -f /tmp/drill-restore.db
    sqlite3 /tmp/drill-restore.db < /var/backups/karmathy/karmathy-20261130.sql

    # PostgreSQL: drop/create the scratch database, then
    pg_restore --clean --if-exists \\
        -d "$DRILL_DATABASE_URL" /var/backups/karmathy/karmathy-20261130.dump

After the restore, bring the scratch database to head and prove it opens::

    cd backend && DATABASE_URL="sqlite:////tmp/drill-restore.db" python -m scripts.migrate upgrade
    cd backend && DATABASE_URL="sqlite:////tmp/drill-restore.db" python -m scripts.migrate status

Exit codes: 0 dumped, 1 configuration/tooling problem, 2 dump failure.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _database_url() -> str:
    url = os.environ.get("ALEMBIC_DATABASE_URL") or os.environ.get("DATABASE_URL") or ""
    return url.strip()


def _sqlite_path(url: str) -> Path | None:
    """The filesystem path for a ``sqlite:///`` URL, else None."""
    if not url.startswith("sqlite:"):
        return None
    rest = url[len("sqlite:") :]
    if rest.startswith("///"):
        # sqlite:////abs/path (four slashes) -> /abs/path;
        # sqlite:///rel/path (three slashes) -> rel/path.
        rest = rest[3:]
    elif rest.startswith("/"):
        rest = rest.lstrip("/")
    if rest in ("", ":memory:"):
        return None
    return Path(rest)


def _dump_sqlite(db_path: Path, out: Path) -> None:
    if not db_path.exists():
        raise SystemExit(f"error: SQLite database not found: {db_path}")
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        with out.open("w", encoding="utf-8") as fh:
            fh.write(f"-- karmathy logical backup (sqlite iterdump)\n")
            fh.write(f"-- source: {db_path}\n")
            for line in src.iterdump():
                fh.write(f"{line}\n")
    finally:
        src.close()


def _dump_postgres(url: str, out: Path) -> None:
    pg_dump = shutil.which("pg_dump")
    if pg_dump is None:
        raise SystemExit(
            "error: pg_dump is not on PATH; install the PostgreSQL client "
            "tools on the machine that runs the backup."
        )
    env = dict(os.environ)
    # pg_dump reads the connection from DATABASE_URL-style libpq input via
    # --dbname; credentials stay in the environment, never in the repo.
    proc = subprocess.run(
        [pg_dump, "--format=custom", "--file", str(out), "--dbname", url],
        capture_output=True,
        text=True,
        env=env,
    )
    if proc.returncode != 0:
        raise SystemExit(f"error: pg_dump failed: {(proc.stderr or '')[-2000:]}")


def _migration_head() -> str:
    try:
        from app.core.migrations import head_revision

        return head_revision() or "unknown"
    except Exception:  # noqa: BLE001 — head reporting must not fail a backup
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="Artifact path to write.")
    args = parser.parse_args(argv)

    url = _database_url()
    if not url:
        print("error: set DATABASE_URL (or ALEMBIC_DATABASE_URL) first.", file=sys.stderr)
        return 1
    out = Path(args.out)
    if out.exists():
        print(f"error: refusing to overwrite existing artifact: {out}", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)

    parsed = urlparse(url)
    sqlite_path = _sqlite_path(url)
    try:
        if sqlite_path is not None:
            _dump_sqlite(sqlite_path, out)
        elif parsed.scheme.startswith("postgres"):
            _dump_postgres(url, out)
        else:
            print(
                f"error: no logical dumper for scheme {parsed.scheme!r} "
                "(sqlite + postgresql supported).",
                file=sys.stderr,
            )
            return 1
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2

    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    head = _migration_head()
    print(f"artifact: {out}")
    print(f"bytes: {out.stat().st_size}")
    print(f"sha256: {digest}")
    print(f"head: {head}")
    print("record the head next to the archive: `<artifact>.head.txt`")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
