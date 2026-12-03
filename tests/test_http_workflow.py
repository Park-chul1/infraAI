import hashlib
import io
import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from zipfile import ZipFile

from infraai.backup import backup_database
from infraai.demo import ensure_demo
from infraai.server import make_server
from infraai.store import Store


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "state.sqlite3"
        self.store = Store(self.db)
        self.addCleanup(self.store.close)
        ensure_demo(self.store)
        self.server = make_server(self.store, 0)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=None, headers=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            client.request(method, path, json.dumps(data) if data is not None else None,
                           headers={"Content-Type": "application/json", **(headers or {})})
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def test_report_workflow_endpoints(self):
        base = "/api/projects/demo"
        revision = json.loads(self.request("GET", base)[1])["revision"]

        def action(name, payload):
            nonlocal revision
            status, body = self.request("POST", base+"/actions/"+name,
                                        {"expected_revision": revision, "payload": payload})
            self.assertEqual(status, 200, body[:1000])
            revision = json.loads(body)["revision"]

        action("save_project_info", {"project_name": "합성 사업", "client": "합성 발주처",
                                     "period_start": "2026-11-01"})
        action("save_code_labels", {"labels": {"CL": {"label": "균열길이", "facility": "관로"}}})
        action("decide_candidate", {"id": "proposal-1", "decision": "reject", "actor": "판독자"})
        action("save_observation", {"id": "o1", "run_id": "run-forward", "actor": "판독자", "code": "CL",
                                    "grade": "중", "unit_id": "1", "structure_score": 28,
                                    "evidence": [{"media_id": "media-demo", "time_ms": 2200, "export_allowed": True}]})
        status, body = self.request("GET", base+"/validation")
        self.assertEqual(status, 200)
        messages = [i["message"] for i in json.loads(body)["issues"]]
        self.assertTrue(any("주행거리" in m for m in messages), messages)
        status, body = self.request("GET", base+"/grade-proposal")
        proposal = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual([u["structure_grade"] for u in proposal["scored_units"]], [3])
        action("mark_reviewed", {"run_id": "run-forward", "media_id": "media-demo",
                                 "start_ms": 0, "end_ms": 6000, "actor": "판독자"})
        units = [{k: v for k, v in u.items() if k not in ("structure_score", "operation_score")}
                 for u in proposal["scored_units"]]
        action("submit_review", {"id": "r1", "actor": "판독자", "scoring_profile": proposal["scoring_profile"],
                                 "scored_units": units})
        action("decide_review", {"id": "r1", "actor": "검수자", "role": "reviewer", "decision": "approve"})
        status, html = self.request("GET", base+"/releases/r1/survey-report")
        self.assertEqual(status, 200, html[:300])
        self.assertIn("합성 사업", html.decode())
        status, data = self.request("GET", base+"/releases/r1/export")
        with ZipFile(io.BytesIO(data)) as z:
            self.assertIn("assets.geojson", z.namelist())
            self.assertIn("survey-report.html", z.namelist())

    def test_demo_review_to_portable_export_and_restore(self):
        base = "/api/projects/demo"
        project = json.loads(self.request("GET", base)[1])
        revision = project["revision"]

        def action(name, payload):
            nonlocal revision
            status, body = self.request("POST", base+"/actions/"+name,
                                        {"expected_revision": revision, "payload": payload})
            self.assertEqual(status, 200, body[:1000])
            revision = json.loads(body)["revision"]

        action("decide_candidate", {"id": "proposal-1", "decision": "reject", "actor": "판독자"})
        action("save_observation", {"id": "manual-1", "run_id": "run-forward", "actor": "판독자",
                                    "code": "CL", "evidence": [{"media_id": "media-demo", "time_ms": 2200,
                                                              "frame": 22, "export_allowed": True}]})
        action("mark_reviewed", {"run_id": "run-forward", "media_id": "media-demo",
                                 "start_ms": 0, "end_ms": 6000, "actor": "판독자"})
        action("submit_review", {"id": "release-1", "actor": "판독자"})
        export = base + "/releases/release-1/export"
        self.assertNotEqual(self.request("GET", export)[0], 200)
        action("decide_review", {"id": "release-1", "actor": "검수자", "role": "reviewer", "decision": "approve"})
        status, data = self.request("GET", export)
        self.assertEqual(status, 200, data[:300])
        with ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read("summary.json"))["observation_count"], 1)
            videos = [name for name in z.namelist() if name.endswith(".webm")]
            self.assertEqual(len(videos), 1)
            self.assertEqual(hashlib.sha256(z.read(videos[0])).hexdigest(),
                             project["state"]["runs"]["run-forward"]["media"][0]["sha256"])
        copy = backup_database(self.db, Path(self.temp.name) / "restored.sqlite3")
        with self.assertRaises(ValueError):
            backup_database(self.db, copy)
        restored = Store(copy)
        try:
            before = restored.get("demo")
            ensure_demo(restored)
            self.assertEqual(before, restored.get("demo"))
            self.assertEqual(before, self.store.get("demo"))
            self.assertEqual(before["state"]["releases"]["release-1"]["status"], "approved")
        finally:
            restored.close()

    def test_register_run_is_atomic_and_idempotent(self):
        base = "/api/projects/demo"
        project = self.store.get("demo")
        revision = project["revision"]
        asset = next(iter(project["state"]["assets"]))
        meta = {"id": "m1", "filename": "synthetic.webm", "sha256": "a" * 64}
        manifest = {"source_id": "camera-pack", "version": "1", "rows": [
            {"table": "media", "row_id": "m1", "values": meta}]}
        ref = {"source_id": "camera-pack", "version": "1", "table": "media", "row_id": "m1"}
        run = {"id": "r2", "asset_id": "missing", "media": [{**meta, "source": ref}]}

        def request():
            return self.request("POST", base+"/actions/register_run", {
                "expected_revision": revision, "payload": {"manifest": manifest, "run": run}})

        self.assertEqual(request()[0], 400)
        self.assertEqual(self.store.get("demo"), project)
        run["asset_id"] = asset
        run["media"][0]["export_allowed"] = True
        self.assertEqual(request()[0], 400)
        self.assertEqual(self.store.get("demo"), project)
        del run["media"][0]["export_allowed"]
        code, body = request()
        self.assertEqual(code, 200, body)
        saved = json.loads(body)
        self.assertEqual(saved["result"]["status"], "imported")
        revision = saved["revision"]
        code, body = request()
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["result"]["status"], "unchanged")
        self.assertEqual(json.loads(body)["revision"], revision)

    def test_model_routes_are_project_scoped_and_require_local_origin(self):
        status, body = self.request("GET", "/api/model")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["available"])
        route = "/api/projects/demo/runs/run-forward/media/media-demo/inference"
        self.assertEqual(self.request("POST", route, {})[0], 415)
        self.assertEqual(self.request("POST", route, {},
                         {"Content-Type": "application/octet-stream", "Origin": "https://example.invalid"})[0], 403)
        self.assertEqual(self.request("POST", route, {}, {"Content-Type": "application/octet-stream"})[0], 503)
        self.assertEqual(self.request("GET", "/api/projects/demo/inference/missing")[0], 404)

    def test_mapping_preview_preserves_source_and_revision(self):
        base = "/api/projects/demo/actions/"
        revision = self.store.get("demo")["revision"]
        status, body = self.request("POST", base + "save_mapping", {
            "expected_revision": revision,
            "payload": {"id": "register", "version": "v1", "columns": {"관로번호": "asset_id"}},
        })
        self.assertEqual(status, 200, body)
        saved = json.loads(body)
        status, body = self.request("POST", base + "map_source_row", {
            "expected_revision": saved["revision"],
            "payload": {"id": "register", "version": "v1", "values": {"관로번호": "0007"}},
        })
        self.assertEqual(status, 200, body)
        preview = json.loads(body)
        self.assertEqual(preview["result"]["fields"]["asset_id"]["mapped_value"], "0007")
        self.assertEqual(preview["revision"], saved["revision"])

    def test_http_entrypoints_and_stale_write(self):
        for path in ("/", "/static/app.js", "/static/style.css", "/static/workbench.css", "/static/report.js", "/static/triage.js", "/intake", "/static/intake.js", "/static/mapping.js"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        self.assertEqual(self.request("GET", "/demo-video.webm", headers={"Range":"bytes=2-9"})[0], 206)
        self.assertEqual(self.request("POST", "/api/projects", {"id":"B"},
                                      {"Origin":"http://example.invalid"})[0], 403)
        self.assertEqual(self.request("POST", "/api/projects", {"id":"B"})[0], 201)
        self.assertEqual(self.request("POST", "/api/projects", {"id":"B"})[0], 409)
        self.assertEqual(self.request("POST", "/api/projects", {"id": "B/01"})[0], 201)
        self.assertEqual(self.request("GET", "/api/projects/B%2F01")[0], 200)
        state = json.loads(self.request("GET", "/api/projects/B")[1])["state"]
        self.assertEqual(state["assets"], {})
        self.assertEqual(self.request("POST", "/api/projects/demo/actions/save_asset",
                         {"expected_revision":0,"payload":{"id":"other"}})[0],409)
