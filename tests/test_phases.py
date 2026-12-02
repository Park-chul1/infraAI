import tempfile
import unittest
from pathlib import Path

from infraai.phases import derive_state
from infraai.store import Store


def source():
    return {"project_id": "before", "project_info": {"project_name": "사업"},
            "assets": {"P": {"id": "P", "kind": "pipe", "length_m": 20}}, "sources": {"s": {}},
            "runs": {"r": {}}, "observations": {"o": {}}, "candidates": {"c": {}},
            "releases": {"v1": {"status": "approved", "assets": {"P": {"id": "P", "length_m": 19}}},
                         "v0": {"status": "returned"}}}


class PhaseTests(unittest.TestCase):
    def test_copies_register_side_only(self):
        state = derive_state(source(), 7, "보수후")
        self.assertEqual(set(state), {"assets", "sources", "project_info", "derived_from"})
        self.assertEqual(state["derived_from"], {"project_id": "before", "revision": 7, "release_id": None,
                                                 "phase": "보수후"})

    def test_copy_from_approved_release_snapshot(self):
        self.assertEqual(derive_state(source(), 1, "재조사", "v1")["assets"]["P"]["length_m"], 19)
        for bad in ("v0", "missing"):
            with self.assertRaises(ValueError):
                derive_state(source(), 1, "재조사", bad)
        with self.assertRaises(ValueError):
            derive_state(source(), 1, "기타")

    def test_store_creates_derived_project_without_touching_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            try:
                store.create("before")
                created = store.create("after", derive_state(source(), 0, "보수후"))
                self.assertEqual(created["state"]["project_id"], "after")
                self.assertEqual(store.get("after")["state"]["runs"], {})
                self.assertEqual(store.get("before")["revision"], 0)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
