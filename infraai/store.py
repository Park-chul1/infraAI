"""Project-scoped, revisioned JSON persistence for the local review prototype."""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from threading import RLock


class ConflictError(ValueError):
    """A project's persisted revision differs from the caller's revision."""


def _encode(state):
    return json.dumps(state, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _project_key(project_id):
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a nonblank string")
    return project_id


def new_state(project_id, initial=None):
    state = {"project_id": project_id, "assets": {}, "runs": {},
             "observations": {}, "candidates": {}, "releases": {}, "sources": {}}
    if initial:
        state.update({k: v for k, v in initial.items() if k != "project_id"})
    return state


class Store:
    """Each mutation appends one atomic snapshot, keeping every prior revision."""

    def __init__(self, db_path):
        self._lock = RLock()
        self._db = sqlite3.connect(db_path, isolation_level=None,
                                   check_same_thread=False, timeout=15)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS project_revisions (
                project_id TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision >= 0),
                state_json TEXT NOT NULL,
                PRIMARY KEY (project_id, revision)
            ) WITHOUT ROWID
        """)

    def close(self):
        with self._lock:
            self._db.close()

    @contextmanager
    def _write(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def create(self, project_id, initial=None):
        project_id = _project_key(project_id)
        state = new_state(project_id, initial)
        with self._write():
            try:
                self._db.execute("INSERT INTO project_revisions VALUES (?, 0, ?)",
                                 (project_id, _encode(state)))
            except sqlite3.IntegrityError as exc:
                raise ConflictError("project already exists") from exc
        return {"revision": 0, "state": state}

    def _snapshot(self, project_id, revision=None):
        project_id = _project_key(project_id)
        if revision is None:
            row = self._db.execute(
                "SELECT revision, state_json FROM project_revisions "
                "WHERE project_id = ? ORDER BY revision DESC LIMIT 1", (project_id,)
            ).fetchone()
        else:
            if type(revision) is not int or revision < 0:
                raise ValueError("revision must be a nonnegative integer")
            row = self._db.execute(
                "SELECT revision, state_json FROM project_revisions "
                "WHERE project_id = ? AND revision = ?", (project_id, revision)
            ).fetchone()
        if row is None:
            raise KeyError("project or revision not found")
        return row

    def get(self, project_id, revision=None):
        with self._lock:
            number, content = self._snapshot(project_id, revision)
        return {"revision": number, "state": json.loads(content)}

    def revisions(self):
        """(project_id, revision, state_json) in order, for migration and verification."""
        with self._lock:
            return self._db.execute("SELECT project_id, revision, state_json FROM project_revisions "
                                    "ORDER BY project_id, revision").fetchall()

    def mutate(self, project_id, expected_revision, callback):
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a nonnegative integer")
        with self._write():
            revision, before = self._snapshot(project_id)
            if revision != expected_revision:
                raise ConflictError(f"expected revision {expected_revision}, current revision {revision}")
            state = json.loads(before)
            result = callback(state)
            if state.get("project_id") != project_id:
                raise ValueError("project_id is immutable")
            after = _encode(state)
            if after != before:
                revision += 1
                self._db.execute("INSERT INTO project_revisions VALUES (?, ?, ?)",
                                 (project_id, revision, after))
        return {"revision": revision, "state": state, "result": result}
