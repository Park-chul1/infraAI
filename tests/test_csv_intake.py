import base64
from copy import deepcopy
import hashlib
import unittest

from infraai.csv_intake import MAX_BYTES, import_csv_packet
from infraai.intake import source_row


def csv_file(raw, encoding="utf-8-sig", **changes):
    return {"filename": "시설대장.csv", "source_id": "시설원장", "version": "01", "table": "관로",
            "encoding": encoding, "file_base64": base64.b64encode(raw).decode("ascii"), **changes}


class CsvIntakeTest(unittest.TestCase):
    def setUp(self):
        self.state = {"project_id": "A", "sources": {}}

    def test_preserves_source_rows_and_binary_checksum(self):
        content = '시설번호,재질,비고,미확인\r\n00010,흄관,"쉼표,\r\n두 줄",\r\n00010, PVC ,"따옴표""문자",\r\n'
        for encoding in ("utf-8-sig", "cp949"):
            with self.subTest(encoding=encoding):
                raw = content.encode(encoding)
                payload = csv_file(raw, encoding, version=encoding)
                result = import_csv_packet(self.state, payload)
                self.assertEqual((result["status"], result["row_count"]), ("imported", 2))
                version = self.state["sources"]["시설원장"]["versions"][encoding]
                self.assertEqual(version["original_sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(version["headers"], ["시설번호", "재질", "비고", "미확인"])
                locator = {"source_id": "시설원장", "version": encoding, "table": "관로", "row_id": "1"}
                self.assertEqual(source_row(self.state, locator)["values"], {
                    "시설번호": "00010", "재질": "흄관", "비고": "쉼표,\r\n두 줄", "미확인": ""
                })
                self.assertEqual(source_row(self.state, dict(locator, row_id="2"))["values"]["재질"], " PVC ")
                self.assertEqual(import_csv_packet(self.state, payload)["status"], "unchanged")
                changed = csv_file(raw.replace(b"00010", b"00011"), encoding, version=encoding)
                self.assertEqual(import_csv_packet(self.state, changed)["status"], "conflict")
                self.assertEqual(version["rows"][0]["values"]["시설번호"], "00010")

    def test_structural_and_encoding_errors_leave_sources_intact(self):
        for raw in (b"A,A\n1,2", b"A,\n1,2", b"A,B\n1,2,3", b"A,B\n1", b'A,B\n1,"unclosed',
                    b"A,B\n", b"A,B\n\n", b"\x00name\n1", "관번\n001".encode("cp949"),
                    b"x" * (MAX_BYTES + 1)):
            before = deepcopy(self.state)
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                import_csv_packet(self.state, csv_file(raw))
            self.assertEqual(self.state, before)
        for metadata in ({"encoding": []}, {"encoding": "automatic"}, {"table": ""},
                         {"file_base64": "%%"}, {"project_id": "B"}):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                import_csv_packet(self.state, csv_file(b"A\n1", **metadata))
        self.assertEqual(self.state["sources"], {})

    def test_bounds_on_expanded_table(self):
        rows = [b",".join([b"0"] * 8)] * 8000
        header = b",".join(str(i).encode() + b"X" * 255 for i in range(8))
        raw = b"\n".join([header, *rows])
        self.assertLess(len(raw), MAX_BYTES)
        with self.assertRaisesRegex(ValueError, "크기 제한"):
            import_csv_packet(self.state, csv_file(raw))
        self.assertEqual(self.state["sources"], {})
