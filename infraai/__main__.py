import argparse
from contextlib import closing
from pathlib import Path

from .backup import backup_database
from .demo import ensure_demo
from .server import make_server
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="infraAI local CCTV review workbench")
    parser.add_argument("--db", type=Path, default=Path.home() / ".local/share/infraai/review.sqlite3")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--backup", type=Path, metavar="NEW_FILE",
                        help="create and verify a SQLite backup, then exit")
    args = parser.parse_args()
    if args.backup:
        print(backup_database(args.db, args.backup))
        return
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(Store(str(args.db))) as store:
        ensure_demo(store)
        with make_server(store, args.port) as server:
            print(f"infraAI  http://127.0.0.1:{server.server_port}  ({args.db})", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
