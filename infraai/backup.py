"""Create a consistent backup of a live local review database."""

import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing


def backup_database(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if not source.is_file():
        raise ValueError("Review database does not exist")
    if destination.exists():
        raise ValueError("Choose a new backup filename")
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        copy = Path(directory) / "backup.sqlite3"
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as db:
            db.execute("SELECT revision FROM project_revisions LIMIT 1").fetchone()
            with closing(sqlite3.connect(copy)) as target:
                db.backup(target)
                target.execute("PRAGMA journal_mode=DELETE").fetchone()
                if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Backup failed integrity check")
        os.link(copy, destination)
    return destination
