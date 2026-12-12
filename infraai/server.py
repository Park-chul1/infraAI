"""HTTP API and browser workbench: loopback by default, LAN with a team token."""

import json
import logging
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import CookieError, SimpleCookie
import hmac
from urllib.parse import parse_qs, unquote, urlsplit

from .basemap import TileProxy
from .assets import asset_summary, coverage, map_source_row, save_asset, save_mapping, save_run, save_run_report
from .csv_intake import import_csv_packet
from .geo import release_geojson
from .public_data import CATALOG, LICENSES, import_gis_assets
from .exports import export_release, summarize_release
from .survey_report import render_release, render_section_draft
from .validator import validate_coding
from .grading import propose_unit_grades
from .phases import derive_state
from .pointcloud import import_scan
from .intake import import_packet, register_run
from .review import ACTIONS as REVIEW_ACTIONS
from .risk import ACTIONS as RISK_ACTIONS, grid as risk_grid, risk_report
from .store import ConflictError

STATIC = Path(__file__).with_name("static")
ACTIONS = {
    **REVIEW_ACTIONS,
    **RISK_ACTIONS,
    "import_packet": import_packet,
    "import_csv_packet": import_csv_packet,
    "import_gis_assets": import_gis_assets,
    "register_run": register_run,
    "save_asset": save_asset,
    "save_run": save_run,
    "save_run_report": save_run_report,
    "save_mapping": save_mapping,
    "map_source_row": map_source_row,
    "import_scan": import_scan,
}
MAX_REQUEST = 8 * 1024 * 1024


class Workbench(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        logging.debug(format, *args)

    def _reply(self, status, data, content_type, attachment=False, extra=None, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; media-src 'self' blob:; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
        if attachment:
            self.send_header("Content-Disposition", 'attachment; filename="infraai-release.zip"')
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, result, status=200):
        self._reply(status, json.dumps(result, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8")

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("application/json required")
        size = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= size <= MAX_REQUEST:
            raise ValueError("request size out of range")
        body = json.loads(self.rfile.read(size), parse_constant=self._invalid_number)
        if not isinstance(body, dict):
            raise ValueError("JSON object required")
        return body

    @staticmethod
    def _invalid_number(token):
        raise ValueError("invalid JSON number")

    def _video(self):
        data = (STATIC / "demo-video.webm").read_bytes()
        header = self.headers.get("Range")
        if not header:
            return self._reply(200, data, "video/webm", extra={"Accept-Ranges": "bytes"})
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
        if match and any(match.groups()):
            left, right = match.groups()
            start = int(left) if left else max(0, len(data) - int(right))
            end = min(int(right), len(data)-1) if left and right else len(data)-1
            if 0 <= start <= end < len(data):
                return self._reply(206, data[start:end+1], "video/webm", extra={
                    "Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{len(data)}"})
        self._reply(416, b"", "video/webm", extra={"Content-Range": f"bytes */{len(data)}"})

    def _authorized(self):
        token = self.server.token
        if not token:
            return True
        offered = self.headers.get("X-InfraAI-Token") or ""
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            offered = auth[7:]
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            pass
        if not offered and "infraai_token" in cookies:
            offered = cookies["infraai_token"].value
        return hmac.compare_digest(offered.encode(), token.encode())

    def _login(self):
        """Team-token sign-in for LAN use: sets an HttpOnly cookie, then back to the workbench."""
        query = parse_qs(urlsplit(self.path).query)
        offered = (query.get("token") or [""])[0]
        if offered and hmac.compare_digest(offered.encode(), self.server.token.encode()):
            return self._reply(303, b"", "text/plain", extra={
                "Location": "/", "Set-Cookie": f"infraai_token={self.server.token}; Path=/; HttpOnly; SameSite=Strict"})
        message = "<p style='color:#b42318'>접속 토큰이 맞지 않습니다.</p>" if offered else ""
        page = ("<!doctype html><meta charset='utf-8'><title>infraAI 접속</title>"
                "<body style='font-family:sans-serif;max-width:360px;margin:15vh auto'>"
                "<h1 style='font-size:20px'>infraAI 판독 서버</h1>" + message +
                "<form method='get' action='/login'><label>접속 토큰<br><input name='token' type='password' "
                "autofocus style='width:100%;padding:6px'></label><p><button>접속</button></p></form>")
        return self._reply(401 if offered else 200, page.encode(), "text/html; charset=utf-8")

    def _dispatch(self):
        host = self.headers.get("Host", "")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if self.server.token:
            # LAN mode: any host name or IP of this PC, but every request needs the team token,
            # so a page on another site (or a rebinding DNS name) has no credential to send.
            allowed.add(host)
        origin = self.headers.get("Origin")
        if host not in allowed or (self.command == "POST" and origin not in (None, "http://"+host, "https://"+host)):
            return self._json({"error": "local origin required"}, 403)
        path = urlsplit(self.path).path
        if self.server.token and path == "/login":
            return self._login()
        if not self._authorized():
            if self.command == "GET" and not path.startswith("/api/"):
                return self._reply(303, b"", "text/plain", extra={"Location": "/login"})
            return self._json({"error": "접속 토큰이 필요합니다."}, 401)
        parts = [unquote(part) for part in path.strip("/").split("/")]
        if self.command == "POST":
            if (len(parts) == 8 and parts[:2] == ["api", "projects"]
                    and parts[3] == "runs" and parts[5] == "media" and parts[7] == "inference"):
                if self.headers.get_content_type() != "application/octet-stream":
                    return self._json({"error": "영상 바이너리 파일을 전송하세요."}, 415)
                jobs = self.server.model_jobs
                if jobs is None:
                    return self._json({"error": "추론 모델이 구성되지 않았습니다."}, 503)
                size = int(self.headers.get("Content-Length", "-1"))
                if size <= 0:
                    return self._json({"error": "영상 파일 길이가 필요합니다."}, 400)
                info = jobs.info()
                if not info["available"]:
                    return self._json({"error": info["reason"]}, 503)
                if size > info["max_upload_bytes"]:
                    return self._json({"error": "분석할 영상이 업로드 상한을 넘었습니다."}, 413)
                job = jobs.submit(parts[2], parts[4], parts[6], self.rfile, size)
                return self._json(job, 202)
            body = self._body()
            if parts == ["api", "projects"]:
                copy = body.get("copy_from")
                if copy is None:
                    return self._json(self.server.store.create(body["id"]), 201)
                if not isinstance(copy, dict):
                    raise ValueError("copy_from must be an object")
                source = self.server.store.get(copy["project"])
                initial = derive_state(source["state"], source["revision"], copy.get("phase", "보수후"),
                                       copy.get("release"))
                return self._json(self.server.store.create(body["id"], initial), 201)
            if len(parts) == 5 and parts[:2] == ["api", "projects"] and parts[3] == "actions":
                handler = ACTIONS[parts[4]]
                revision = body["expected_revision"]
                payload = body["payload"]
                if type(revision) is not int or not isinstance(payload, dict):
                    raise ValueError("expected_revision and payload required")
                return self._json(self.server.store.mutate(parts[2], revision, lambda state: handler(state, payload)))
        elif path == "/api/model":
            jobs = self.server.model_jobs
            info = jobs.info() if jobs is not None else {
                "available": False, "reason": "추론 모델이 구성되지 않았습니다.",
                "model_version": None, "sample_fps": None, "threshold": None,
            }
            return self._json(info)
        elif len(parts) == 5 and parts[:2] == ["api", "projects"] and parts[3] == "inference":
            if self.server.model_jobs is None:
                return self._json({"error": "추론 작업을 찾을 수 없습니다."}, 404)
            return self._json(self.server.model_jobs.get(parts[2], parts[4]))
        elif path == "/api/basemap":
            return self._json(self.server.tiles.providers())
        elif path == "/api/public-catalog":
            return self._json({"sources": CATALOG, "licenses": LICENSES})
        elif len(parts) == 5 and parts[0] == "tiles":
            z, x, y = (int(p.split(".")[0]) for p in parts[2:5])
            status, content_type, data = self.server.tiles.tile(parts[1], z, x, y)
            if status != 200:
                return self._json({"error": data.decode()}, status)
            return self._reply(200, data, content_type, cache="private, max-age=86400")
        elif path == "/demo-video.webm":
            return self._video()
        elif path in ("/", "/intake", "/static/index.html", "/static/style.css", "/static/workbench.css", "/static/app.js", "/static/report.js", "/static/triage.js",
                      "/static/intake.html", "/static/intake.js", "/static/intake.css", "/static/mapping.js",
                      "/map", "/static/map.html", "/static/map.js", "/static/map.css"):
            name = {"/": "index.html", "/intake": "intake.html", "/map": "map.html"}.get(path, parts[-1])
            return self._reply(200, (STATIC / name).read_bytes(), mimetypes.guess_type(name)[0]+"; charset=utf-8")
        elif len(parts) >= 3 and parts[:2] == ["api", "projects"]:
            project = self.server.store.get(parts[2])
            if len(parts) == 3:
                return self._json(project)
            if len(parts) == 6 and parts[3] == "releases":
                if parts[5] == "export":
                    return self._reply(200, export_release(project["state"], parts[4]), "application/zip", attachment=True)
                if parts[5] == "summary":
                    return self._json(summarize_release(project["state"], parts[4]))
                if parts[5] == "survey-report":
                    return self._reply(200, render_release(project["state"], parts[4]), "text/html; charset=utf-8")
            if len(parts) == 4 and parts[3] == "map":
                return self._json(project_map(project["state"]))
            if len(parts) == 4 and parts[3] in ("sinkhole-risk", "sinkhole-grid"):
                query = {k: v[-1] for k, v in parse_qs(urlsplit(self.path).query).items()}
                model, as_of = query.get("model") or None, query.get("as_of") or None
                if parts[3] == "sinkhole-risk":
                    return self._json(risk_report(project["state"], as_of, model))
                return self._json(risk_grid(project["state"], float(query.get("cell_m", 100)), as_of, model))
            if len(parts) == 4 and parts[3] == "validation":
                return self._json(validate_coding(project["state"]))
            if len(parts) == 4 and parts[3] == "grade-proposal":
                return self._json(propose_unit_grades(project["state"]))
            if len(parts) == 6 and parts[3] == "assets":
                if parts[5] == "summary":
                    return self._json(asset_summary(project["state"], parts[4]))
                inspection = parse_qs(urlsplit(self.path).query).get("inspection", [None])[0]
                if parts[5] == "coverage":
                    return self._json(coverage(project["state"], parts[4], inspection))
                if parts[5] == "survey-report":
                    html = render_section_draft(project["state"], parts[4], inspection, project.get("revision"))
                    return self._reply(200, html, "text/html; charset=utf-8")
        return self._json({"error": "경로를 찾을 수 없습니다."}, 404)

    def _handle(self):
        try:
            self._dispatch()
        except ConflictError as error:
            self._json({"error": str(error)}, HTTPStatus.CONFLICT)
        except KeyError as error:
            self._json({"error": f"Unknown or missing key: {error}"}, HTTPStatus.NOT_FOUND)
        except (TypeError, ValueError, OverflowError, UnicodeError) as error:
            self._json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except (ConnectionResetError, BrokenPipeError):
            return
        except Exception:
            logging.exception("Workbench request failed")
            self._json({"error": "Internal server error"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    do_GET = do_HEAD = do_POST = _handle


def project_map(state):
    """All placeable register assets of the project plus the sources that must be credited."""
    collection = release_geojson({"assets": state.get("assets", {})})
    credits = {}
    for source_id, source in state.get("sources", {}).items():
        latest = source.get("versions", {}).get(source.get("latest_version"), {})
        provenance = latest.get("provenance")
        if provenance:
            credits[source_id] = {"provider": provenance.get("provider"), "license": provenance.get("license_label"),
                                  "crs": provenance.get("crs"), "url": provenance.get("url"),
                                  "version": source.get("latest_version")}
    for feature in collection["features"]:
        asset = state["assets"].get(feature["properties"]["asset_id"], {})
        source = asset.get("source") or {}
        feature["properties"].update(source_id=source.get("source_id"), node_source=asset.get("node_source"),
                                     installed_on=asset.get("installed_on"))
    return {**collection, "credits": credits}


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def make_server(store, port, model_jobs=None, tiles=None, host="127.0.0.1", token=None):
    if host not in LOOPBACK and not token:
        raise ValueError("루프백 밖으로 열 때는 접속 토큰(--token 또는 INFRAAI_TOKEN)이 필요합니다.")
    if token is not None and len(token) < 16:
        raise ValueError("접속 토큰은 16자 이상이어야 합니다.")
    server = ThreadingHTTPServer((host, port), Workbench)
    server.token = token
    server.store = store
    server.model_jobs = model_jobs
    server.tiles = tiles or TileProxy()
    return server
