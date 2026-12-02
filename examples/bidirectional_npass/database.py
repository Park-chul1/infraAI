"""Schema initialization and append-only safety for the reference package."""
from pathlib import Path
import sqlite3

APPEND_ONLY = (
    'source_record', 'coordinate_frame', 'inspection', 'run', 'run_leg',
    'distance_transform', 'observation', 'normalized_observation', 'coverage_span',
    'media', 'evidence', 'observation_evidence', 'merge_decision', 'report_snapshot',
    'field_mapping', 'merge_set', 'defect_group', 'defect_member',
)


def connect(path=':memory:'):
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(db):
    if not db.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise ValueError('foreign_keys must be enabled before schema initialization')
    db.executescript(Path(__file__).with_name('schema.sql').read_text())
    db.commit()


def insert(db, table, **row):
    """Internal fixture helper, not a SQL endpoint for untrusted table/field names."""
    if table not in APPEND_ONLY + ('project', 'pipe'):
        raise ValueError('unknown table')
    allowed = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
    if not row or set(row) - allowed:
        raise ValueError('unknown column')
    names = ','.join(row)
    placeholders = ','.join('?' for _ in row)
    db.execute(f'INSERT INTO {table} ({names}) VALUES ({placeholders})', tuple(row.values()))
