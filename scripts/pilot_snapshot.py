"""Export a Compose PostgreSQL database and optionally verify it in a temporary database."""

import argparse
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="policyguard-ops")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-restore", action="store_true")
    args = parser.parse_args()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output = args.output or Path(f".local/backups/{stamp}-{uuid4().hex[:8]}.dump")
    output.parent.mkdir(parents=True, exist_ok=True)
    compose = ["docker", "compose", "-p", args.project, "exec", "-T", "db"]

    # The container supplies its own database name and user.
    dump = [*compose, "sh", "-c",
            'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom']
    created = False
    try:
        with output.open("xb") as stream:
            created = True
            subprocess.run(dump, stdout=stream, check=True)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise
    print(f"Snapshot written to {output}")
    if not args.verify_restore:
        return

    temporary_db = f"lexguard_restore_{uuid4().hex}"
    create = [*compose, "sh", "-c", 'exec createdb -U "$POSTGRES_USER" "$1"', "sh", temporary_db]
    restore = [*compose, "sh", "-c",
               'exec pg_restore -U "$POSTGRES_USER" -d "$1" --no-owner --no-privileges --exit-on-error',
               "sh", temporary_db]
    drop = [*compose, "sh", "-c", 'exec dropdb -U "$POSTGRES_USER" "$1"', "sh", temporary_db]
    subprocess.run(create, check=True)
    try:
        with output.open("rb") as stream:
            subprocess.run(restore, stdin=stream, check=True)
        check = [*compose, "sh", "-c",
                 'exec psql -U "$POSTGRES_USER" -d "$1" -Atc "SELECT version_num FROM alembic_version"',
                 "sh", temporary_db]
        revision = subprocess.run(check, check=True, capture_output=True, text=True).stdout.strip()
        if not revision:
            raise RuntimeError("Restored database has no migration revision")
        print(f"Restore verified in a temporary database at revision {revision}")
    finally:
        subprocess.run(drop, check=True)


if __name__ == "__main__":
    main()
