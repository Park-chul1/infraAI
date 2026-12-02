"""Inspect a permitted SQLite copy read-only. No table rows/photos are exported.

The result is structural evidence, NOT proof that an external program accepts it.
No Access parser and no proprietary nPASS exporter are supplied.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def inspect(path):
    path=Path(path).resolve(strict=True)
    with path.open('rb') as f:
        if f.read(16) != b'SQLite format 3\x00':
            raise ValueError('not a plain SQLite 3 database; encrypted/Access formats require their own reader')
    # Snapshot/copy all sidecars consistently before use if the application uses WAL.
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        tables=[]
        for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            # Parameterized table-valued PRAGMAs avoid interpolating external names.
            columns=[dict(zip(('cid','name','type','notnull','pk','hidden'),r)) for r in db.execute(
                'SELECT cid,name,type,"notnull",pk,hidden FROM pragma_table_xinfo(?)',(name,))]
            fks=[list(r) for r in db.execute('SELECT * FROM pragma_foreign_key_list(?)',(name,))]
            tables.append({'name':name,'columns':columns,'foreign_keys':fks})
        shape=json.dumps(tables,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        return {'format':'sqlite3','user_version':db.execute('PRAGMA user_version').fetchone()[0],
                'application_id':db.execute('PRAGMA application_id').fetchone()[0],
                'structural_fingerprint_sha256':hashlib.sha256(shape.encode()).hexdigest(),
                'fingerprint_scope':'table names, column types/nullability/PK/hidden, foreign keys; excludes defaults, indexes, triggers and rows',
                'tables':tables,'row_content_exported':False,'npass_compatibility':'unverified'}
    finally: db.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database',help='Permitted closed copy or consistent SQLite backup')
    args=parser.parse_args()
    print(json.dumps(inspect(args.database),ensure_ascii=False,indent=2))
