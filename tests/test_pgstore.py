"""PostgreSQL store contract. Runs only when INFRAAI_TEST_PG points at a scratch database."""
import os
import threading
import unittest

from infraai.store import ConflictError

URL = os.environ.get("INFRAAI_TEST_PG")


@unittest.skipUnless(URL, "set INFRAAI_TEST_PG=postgresql://... to run against PostgreSQL")
class PostgresStoreTests(unittest.TestCase):
    def setUp(self):
        from infraai.pgstore import PostgresStore
        self.store = PostgresStore(URL)
        self.addCleanup(self.store.close)
        with self.store._db.cursor() as cur:
            cur.execute("DELETE FROM project_revisions")

    def test_same_contract_as_sqlite(self):
        created = self.store.create("p", {"project_info": {"project_name": "합성"}})
        self.assertEqual(created["revision"], 0)
        with self.assertRaises(ConflictError):
            self.store.create("p")
        out = self.store.mutate("p", 0, lambda s: s["assets"].update(A={"kind": "pipe"}) or "ok")
        self.assertEqual((out["revision"], out["result"]), (1, "ok"))
        self.assertEqual(self.store.mutate("p", 1, lambda s: None)["revision"], 1)  # no-op keeps revision
        with self.assertRaises(ConflictError):
            self.store.mutate("p", 0, lambda s: s["assets"].clear())
        self.assertEqual(self.store.get("p", 0)["state"]["assets"], {})
        self.assertEqual(self.store.get("p")["state"]["project_info"]["project_name"], "합성")
        with self.assertRaises(KeyError):
            self.store.get("missing")
        with self.assertRaises(ValueError):
            self.store.mutate("p", 1, lambda s: s.update(project_id="other"))
        self.assertEqual(self.store.get("p")["revision"], 1)  # failed callback rolled back

    def test_parallel_writers_get_conflicts_not_lost_updates(self):
        from infraai.pgstore import PostgresStore
        self.store.create("c")
        results = []

        def writer(n):
            other = PostgresStore(URL)
            try:
                other.mutate("c", 0, lambda s: s["assets"].update({f"A{n}": {}}))
                results.append("ok")
            except ConflictError:
                results.append("conflict")
            finally:
                other.close()

        threads = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(len(self.store.get("c")["state"]["assets"]), 1)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(URL, "set INFRAAI_TEST_PG=postgresql://... to run against PostgreSQL")
class MigrationTests(unittest.TestCase):
    def test_sqlite_history_copies_exactly_and_refuses_overwrite(self):
        import tempfile
        from pathlib import Path
        from infraai.migrate import migrate
        from infraai.pgstore import PostgresStore
        from infraai.store import Store
        from infraai.demo import ensure_demo

        pg = PostgresStore(URL)
        self.addCleanup(pg.close)
        with pg._db.cursor() as cur:
            cur.execute("DELETE FROM project_revisions")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.sqlite3"
            local = Store(str(path))
            ensure_demo(local)
            local.mutate("demo", local.get("demo")["revision"], lambda s: s.setdefault("project_info", {}).update(x="한글"))
            expected = local.revisions()
            local.close()
            result = migrate(path, URL)
            self.assertEqual(result["revisions"], len(expected))
            self.assertEqual(pg.revisions(), expected)
            self.assertEqual(pg.get("demo")["state"]["project_info"]["x"], "한글")
            with self.assertRaises(ValueError):
                migrate(path, URL)
