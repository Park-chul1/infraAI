from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from infraai.demo import ensure_demo
from infraai.server import make_server
from infraai.store import Store

TOKEN = "team-token-0123456789"


class LanAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(str(Path(self.temp.name) / "s.sqlite3"))
        self.addCleanup(self.store.close)
        ensure_demo(self.store)
        self.server = make_server(self.store, 0, token=TOKEN)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, headers=None, host=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            h = dict(headers or {})
            if host:
                h["Host"] = host
            client.request("GET", path, headers=h)
            r = client.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            client.close()

    def test_token_required_everywhere(self):
        self.assertEqual(self.get("/api/projects/demo")[0], 401)
        status, headers, _ = self.get("/")
        self.assertEqual((status, headers["Location"]), (303, "/login"))
        self.assertEqual(self.get("/login")[0], 200)
        self.assertEqual(self.get("/login?token=wrong")[0], 401)
        self.assertEqual(self.get("/api/projects/demo", {"X-InfraAI-Token": TOKEN})[0], 200)
        self.assertEqual(self.get("/api/projects/demo", {"Authorization": "Bearer " + TOKEN})[0], 200)

    def test_login_sets_cookie_that_opens_the_workbench(self):
        status, headers, _ = self.get("/login?token=" + TOKEN)
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.get("/", {"Cookie": cookie.split(";")[0]})[0], 200)

    def test_lan_host_name_is_accepted_only_with_the_token(self):
        port = self.server.server_port
        self.assertEqual(self.get("/api/projects/demo", {"X-InfraAI-Token": TOKEN}, host=f"192.168.0.5:{port}")[0], 200)
        self.assertEqual(self.get("/api/projects/demo", host=f"192.168.0.5:{port}")[0], 401)

    def test_network_bind_without_token_is_refused(self):
        with self.assertRaises(ValueError):
            make_server(self.store, 0, host="0.0.0.0")
        with self.assertRaises(ValueError):
            make_server(self.store, 0, token="short")

    def test_loopback_without_token_is_unchanged(self):
        plain = make_server(self.store, 0)
        self.addCleanup(plain.server_close)
        self.assertIsNone(plain.token)


if __name__ == "__main__":
    unittest.main()
