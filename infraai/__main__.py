import argparse
import os
import re
import socket
import sys
from contextlib import closing
from pathlib import Path

from .backup import backup_database
from .basemap import TileProxy, load_config
from .demo import ensure_demo
from .model_config import local_model
from .model_jobs import ModelJobs
from .server import make_server
from .pgstore import is_url, open_store


def _code_thresholds(text):
    result = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        code, sep, value = part.partition("=")
        if not sep or not code.strip():
            raise argparse.ArgumentTypeError(f"코드별 문턱값 형식 오류: {part!r} (예: LP=0.7)")
        try:
            result[code.strip()] = float(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"문턱값이 숫자가 아닙니다: {part!r}") from None
    return result


def _redact(target):
    """Never print a database password to the console."""
    return re.sub(r"://([^:/@]+):[^@]*@", r"://\1:***@", str(target))


def _lan_addresses():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))  # no packet is sent; picks the LAN interface
            return [probe.getsockname()[0]]
    except OSError:
        return []


def main():
    parser = argparse.ArgumentParser(description="infraAI local CCTV review workbench")
    parser.add_argument("--db", default=os.environ.get("INFRAAI_DATABASE_URL")
                        or str(Path.home() / ".local/share/infraai/review.sqlite3"),
                        help="SQLite file path, or postgresql://user:pw@host/db (env INFRAAI_DATABASE_URL)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address; 0.0.0.0 opens the workbench to the office network (needs --token)")
    parser.add_argument("--token", default=os.environ.get("INFRAAI_TOKEN"),
                        help="team access token for network use, 16+ chars (env INFRAAI_TOKEN)")
    parser.add_argument("--backup", type=Path, metavar="NEW_FILE",
                        help="create and verify a SQLite backup, then exit")
    parser.add_argument("--map-config", type=Path, default=None,
                        help="local JSON with vworld_key (default ~/.config/infraai/map.json; never commit it)")
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--checkpoint", type=Path, help="use verified local RunPod weights")
    models.add_argument("--no-model", action="store_true", help="open the manual review workbench")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--sample-fps", type=float, default=1.0,
                        help="source frames per second to analyze, 0 for every frame")
    parser.add_argument("--threshold", type=float, default=0.25, help="minimum detector score")
    parser.add_argument("--code-thresholds", type=_code_thresholds, default=None,
                        help='per-code minimum scores, e.g. LP=0.7,DS=0.5 (others use --threshold)')
    args = parser.parse_args()
    if args.backup:
        if is_url(args.db):
            parser.error("PostgreSQL은 pg_dump로 백업하세요: pg_dump -Fc -f backup.dump <URL>")
        print(backup_database(Path(args.db), args.backup))
        return
    config = {} if args.no_model else local_model()
    runtime = config.get("python")
    if runtime and os.path.abspath(sys.executable) != os.path.abspath(runtime):
        if not os.path.isfile(runtime):
            parser.error("설정된 모델 Python이 없습니다. model_config로 다시 지정하거나 --no-model을 사용하세요.")
        os.execv(runtime, [runtime, "-m", "infraai", *sys.argv[1:]])
    checkpoint = args.checkpoint or config.get("checkpoint")
    with closing(open_store(args.db)) as store:
        ensure_demo(store)
        with closing(ModelJobs(store, checkpoint, args.device, args.sample_fps, args.threshold,
                                     args.code_thresholds)) as jobs, \
                make_server(store, args.port, model_jobs=jobs, tiles=TileProxy(load_config(args.map_config)),
                            host=args.host, token=args.token) as server:
            where = _redact(args.db)
            print(f"infraAI  http://127.0.0.1:{server.server_port}  ({where})", flush=True)
            if args.host not in ("127.0.0.1", "localhost", "::1"):
                for address in _lan_addresses():
                    print(f"  사내 접속  http://{address}:{server.server_port}/login", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
