from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from infraai.intake import import_packet, source_row
from infraai.store import ConflictError, Store


def row(table, row_id, values, parent=None):
    record = {"table": table, "row_id": row_id, "values": values}
    if parent is not None:
        record["parent"] = {"table": parent[0], "row_id": parent[1]}
    return record


def packet():
    return {"source_id": "survey", "version": "1", "filename": "survey.csv", "rows": [
        row("pipe", "001", {"material": "CL"}),
        row("pipe", "002", {"material": None}),
        row("observation", "o1", {"code": "JE", "CCTVID": ""}, ("pipe", "001")),
        row("observation", "o2", {"code": "IS", "CCTVID": ""}, ("pipe", "001")),
        row("photo", "f1", {"time_ms": 0}, ("observation", "o1")),
    ]}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "local.db"
        self.store = Store(self.db_path)
        self.addCleanup(self.store.close)
        self.store.create("A")
        self.store.create("B")

    def put(self, payload, project="A"):
        number = self.store.get(project)["revision"]
        return self.store.mutate(project, number, lambda state: import_packet(state, payload))

    def test_round_trip_isolation_locators_and_retry(self):
        original = packet()
        first = self.put(original)
        self.assertEqual(first["result"]["status"], "imported")
        self.assertEqual(first["revision"], 1)
        retried = self.put(original)
        self.assertEqual((retried["revision"], retried["result"]["status"]), (1, "unchanged"))
        self.assertEqual(first["result"]["sha256"], retried["result"]["sha256"])
        snap = first["state"]["sources"]["survey"]["versions"]["1"]
        self.assertIn({"table": "pipe", "row_id": "001", "child_count": 2}, snap["parent_counts"])
        locator = {"source_id": "survey", "version": "1", "table": "pipe", "row_id": "001"}
        self.assertEqual(source_row(first["state"], locator)["values"]["material"], "CL")
        self.assertEqual(self.store.get("B")["state"]["sources"], {})
        with self.assertRaises(ValueError):
            self.put(dict(original, project_id="A"), "B")
        original["rows"][0]["values"]["material"] = "PVC"
        self.put(original, "B")
        self.assertEqual(source_row(self.store.get("B")["state"], locator)["values"]["material"], "PVC")
        self.assertEqual(source_row(self.store.get("A")["state"], locator)["values"]["material"], "CL")

    def test_atomic_failure_persistence_and_corrected_source(self):
        original = packet()

        def interrupted(state):
            import_packet(state, original)
            raise RuntimeError("simulated interruption")
        with self.assertRaises(RuntimeError):
            self.store.mutate("A", 0, interrupted)
        self.assertEqual(self.store.get("A")["state"]["sources"], {})
        self.put(original)
        self.store.mutate("A", 1, lambda s: s["observations"].update(human_edit={"value": "JE"}))
        amended = deepcopy(original)
        amended["rows"][0]["values"]["material"] = "PVC"
        conflict = self.put(amended)
        self.assertEqual(conflict["result"]["issues"], [{"reason": "version_conflict"}])
        self.assertEqual(self.put(amended)["revision"], conflict["revision"])
        amended["version"] = "2"
        current = self.put(amended)
        versions = current["state"]["sources"]["survey"]["versions"]
        self.assertEqual(set(versions), {"1", "2"})
        self.assertEqual(versions["1"]["rows"][0]["values"]["material"], "CL")
        self.assertEqual(versions["2"]["rows"][0]["values"]["material"], "PVC")
        self.assertEqual(current["state"]["observations"], {"human_edit": {"value": "JE"}})
        previous = self.store.get("A", 1)
        self.assertEqual(set(previous["state"]["sources"]["survey"]["versions"]), {"1"})
        reopened = Store(self.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get("A"), {"revision": current["revision"], "state": current["state"]})

    def test_parent_issues_are_quarantined_without_changing_published_source(self):
        original = packet()
        self.put(original)
        for change, issue in [
            (lambda r: r[-1]["parent"].update(row_id="absent"), "missing_parent"),
            (lambda r: r[-1]["parent"].update(row_id="o2"), "parent_changed"),
            (lambda r: r.append(deepcopy(r[2])), "ambiguous_parent"),
            (lambda r: r.append(row("photo", "loop", {}, ("photo", "loop"))), "parent_cycle"),
        ]:
            with self.subTest(issue=issue):
                modified = deepcopy(original)
                modified["version"] = "2"
                change(modified["rows"])
                result = self.put(modified)
                issues = {i["reason"] for i in result["result"]["issues"]}
                self.assertIn(issue, issues)
                self.assertEqual(result["result"]["status"], "conflict")
                self.assertEqual(set(result["state"]["sources"]["survey"]["versions"]), {"1"})

    def test_two_writers_with_same_base_exactly_one_advances(self):
        second = Store(self.db_path)
        self.addCleanup(second.close)
        barrier = Barrier(2)

        def writer(store, value):
            barrier.wait()
            try:
                return store.mutate("A", 0, lambda s: s["assets"].update(x=value))["revision"]
            except ConflictError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(writer, self.store, 1), executor.submit(writer, second, 2)]
            self.assertCountEqual([f.result() for f in results], [1, "conflict"])
        self.assertEqual(self.store.get("A")["revision"], 1)
        self.assertEqual(self.store.get("A", 0)["state"]["assets"], {})


if __name__ == "__main__":
    unittest.main()
