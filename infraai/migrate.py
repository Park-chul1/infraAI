"""Copy every project revision from a SQLite review file into PostgreSQL, then verify.

    python3 -m infraai.migrate ~/.local/share/infraai/review.sqlite3 postgresql://user:pw@host/db

Revisions are copied byte for byte (state_json text), so release snapshot hashes and the
history of every edit carry over. Projects that already exist in the target are refused
rather than merged; the SQLite file is only read.
"""
import argparse
import hashlib
from contextlib import closing
from pathlib import Path


def _digest(rows):
    h = hashlib.sha256()
    for project_id, revision, state in rows:
        h.update(f"{project_id}\0{revision}\0".encode() + state.encode() + b"\0")
    return h.hexdigest()


def migrate(sqlite_path, url):
    import sqlite3
    from .pgstore import PostgresStore

    source = Path(sqlite_path)
    if not source.is_file():
        raise ValueError(f"SQLite 파일이 없습니다: {source}")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT project_id, revision, state_json FROM project_revisions "
                          "ORDER BY project_id, revision").fetchall()
    projects = sorted({r[0] for r in rows})
    with closing(PostgresStore(url)) as target:
        with target._lock, target._connection().transaction(), target._db.cursor() as cur:
            cur.execute("SELECT DISTINCT project_id FROM project_revisions WHERE project_id = ANY(%s)", (projects,))
            existing = [r[0] for r in cur.fetchall()]
            if existing:
                raise ValueError("대상 DB에 이미 있는 사업은 덮어쓰지 않습니다: " + ", ".join(sorted(existing)))
            cur.executemany("INSERT INTO project_revisions (project_id, revision, state_json) VALUES (%s, %s, %s)",
                            rows)
        copied = [r for r in target.revisions() if r[0] in set(projects)]
    if _digest(copied) != _digest(rows):
        raise RuntimeError("이관 후 검증 해시가 다릅니다. 대상 DB를 확인하세요.")
    return {"projects": len(projects), "revisions": len(rows), "sha256": _digest(rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="SQLite review file → PostgreSQL")
    parser.add_argument("sqlite_path")
    parser.add_argument("url", help="postgresql://user:password@host:5432/dbname")
    args = parser.parse_args(argv)
    result = migrate(args.sqlite_path, args.url)
    print(f"사업 {result['projects']}개, 판본 {result['revisions']}개 이관 완료 · 검증 {result['sha256'][:12]}")


if __name__ == "__main__":
    main()
