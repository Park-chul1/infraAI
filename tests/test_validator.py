import unittest

from infraai.validator import validate_coding


def state(**observations):
    return {"assets": {"P": {"kind": "pipe", "length_m": 20}},
            "runs": {"r": {"id": "r", "asset_id": "P", "reference_length_m": 20}},
            "code_labels": {}, "observations": observations}


EV = [{"media_id": "m", "time_ms": 0}]


class ValidatorTests(unittest.TestCase):
    def messages(self, result, obs_id):
        return [i["message"] for i in result["issues"] if i["observation_id"] == obs_id]

    def test_clean_row_has_no_issues(self):
        result = validate_coding(state(a={"id": "a", "run_id": "r", "code": "CL", "grade": "중", "distance_m": 3.0,
                                          "clock_from": 3, "unit_id": "1", "evidence": EV}))
        self.assertEqual(result["issues"], [])

    def test_missing_fields_and_out_of_range(self):
        result = validate_coding(state(b={"id": "b", "run_id": "r", "code": "XX", "distance_m": 25, "evidence": []}))
        text = " ".join(self.messages(result, "b"))
        for word in ("코드표", "연장", "근거", "등급이 없습니다", "시계방향", "본 번호"):
            self.assertIn(word, text)
        self.assertEqual(result["counts"]["error"], 3)

    def test_status_rows_skip_defect_checks_and_duplicates_are_flagged(self):
        result = validate_coding(state(
            s={"id": "s", "run_id": "r", "code": "곡관", "category": "status", "distance_m": 4, "evidence": EV},
            c1={"id": "c1", "run_id": "r", "code": "BK", "grade": "대", "distance_m": 5.0, "clock_from": 6,
                "unit_id": "1", "evidence": EV},
            c2={"id": "c2", "run_id": "r", "code": "BK", "grade": "대", "distance_m": 5.2, "clock_from": 6,
                "unit_id": "1", "evidence": EV}))
        self.assertEqual(self.messages(result, "s"), [])
        self.assertTrue(any("중복" in m for m in self.messages(result, "c2")))


if __name__ == "__main__":
    unittest.main()
