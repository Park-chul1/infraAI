"""PostgreSQL backend with the same contract as store.Store.

Same table shape as the SQLite store (one append-only row per project revision), so the
review, export and model code does not change and a SQLite file can be copied over
revision by revision (`python3 -m infraai.migrate`). Concurrency across processes is
handled with a per-project advisory transaction lock; the optimistic expected_revision
check stays the same, so two browsers editing one project still get 409 instead of a
silent overwrite.

Requires `psycopg` 3 (`pip install "psycopg[binary]"`). Only imported when --db is a
postgresql:// URL, so the local SQLite prototype keeps its stdlib-only install.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from threading import RLock

from .store import ConflictError, _encode, _project_key, new_state

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_revisions (
    project_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0),
    state_json TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, revision)
)
"""


class PostgresStore:
    def __init__(self, url):
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - depends on install
            raise RuntimeError('PostgreSQL 연결에는 psycopg가 필요합니다: pip install "psycopg[binary]"') from exc
        self._psycopg = psycopg
        self._url = url
        self._lock = RLock()
        self._db = psycopg.connect(url, autocommit=True)
        with self._db.cursor() as cur:
            cur.execute(SCHEMA)

    def close(self):
        with self._lock:
            self._db.close()

    def _connection(self):
        if self._db.closed or self._db.broken:
            self._db = self._psycopg.connect(self._url, autocommit=True)
        return self._db

    @contextmanager
    def _write(self, project_id):
        with self._lock:
            db = self._connection()
            with db.transaction(), db.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (project_id,))
                yield cur

    def create(self, project_id, initial=None):
        project_id = _project_key(project_id)
        state = new_state(project_id, initial)
        with self._write(project_id) as cur:
            cur.execute("SELECT 1 FROM project_revisions WHERE project_id = %s LIMIT 1", (project_id,))
            if cur.fetchone():
                raise ConflictError("project already exists")
            cur.execute("INSERT INTO project_revisions (project_id, revision, state_json) VALUES (%s, 0, %s)",
                        (project_id, _encode(state)))
        return {"revision": 0, "state": state}

    def _snapshot(self, cur, project_id, revision=None):
        project_id = _project_key(project_id)
        if revision is None:
            cur.execute("SELECT revision, state_json FROM project_revisions WHERE project_id = %s "
                        "ORDER BY revision DESC LIMIT 1", (project_id,))
        else:
            if type(revision) is not int or revision < 0:
                raise ValueError("revision must be a nonnegative integer")
            cur.execute("SELECT revision, state_json FROM project_revisions WHERE project_id = %s AND revision = %s",
                        (project_id, revision))
        row = cur.fetchone()
        if row is None:
            raise KeyError("project or revision not found")
        return row

    def get(self, project_id, revision=None):
        with self._lock, self._connection().cursor() as cur:
            number, content = self._snapshot(cur, project_id, revision)
        return {"revision": number, "state": json.loads(content)}

    def mutate(self, project_id, expected_revision, callback):
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a nonnegative integer")
        project_id = _project_key(project_id)
        with self._write(project_id) as cur:
            revision, before = self._snapshot(cur, project_id)
            if revision != expected_revision:
                raise ConflictError(f"expected revision {expected_revision}, current revision {revision}")
            state = json.loads(before)
            result = callback(state)
            if state.get("project_id") != project_id:
                raise ValueError("project_id is immutable")
            after = _encode(state)
            if after != before:
                revision += 1
                cur.execute("INSERT INTO project_revisions (project_id, revision, state_json) VALUES (%s, %s, %s)",
                            (project_id, revision, after))
        return {"revision": revision, "state": state, "result": result}

    def revisions(self):
        """(project_id, revision, state_json) in order, for migration and verification."""
        with self._lock, self._connection().cursor() as cur:
            cur.execute("SELECT project_id, revision, state_json FROM project_revisions ORDER BY project_id, revision")
            return cur.fetchall()


def is_url(target):
    return isinstance(target, str) and target.startswith(("postgresql://", "postgres://"))


def open_store(target):
    """--db value → store. A postgresql:// URL selects PostgreSQL, anything else is a SQLite path."""
    if is_url(str(target)):
        return PostgresStore(str(target))
    from pathlib import Path
    from .store import Store
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    return Store(str(target))
