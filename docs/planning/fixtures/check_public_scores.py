"""Reproduce two published sewer condition examples without network access."""
import argparse
from bisect import bisect_right
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path


FIXTURES = Path(__file__).with_name("public-score-examples.json")


def verify_source(path, expected):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"{path}: PDF SHA-256 불일치")


def verify_hoengseong_rows(case):
    report = FIXTURES.parent.parent / "reference-case.md"
    rows = [
        [field.strip() for field in line.strip("|").split("|")]
        for line in report.read_text(encoding="utf-8").splitlines()
        if line.startswith(("| H1.", "| H2."))
    ]
    if len({row[0] for row in rows}) != 13 or len(rows) != 13:
        raise ValueError("횡성 예시: 원행 13개 식별자 불일치")
    if Counter(row[2] for row in rows) != {"상태": 5, "구조": 5, "운영": 3}:
        raise ValueError("횡성 예시: 상태 또는 결함 행 개수 불일치")
    if [row[3] for row in rows if row[1] == "-5.0"] != ["IE", "JD", "JE"]:
        raise ValueError("횡성 예시: 역주행 -5 m의 세 행 불일치")
    if any(row[5] != "—" for row in rows if row[2] == "상태"):
        raise ValueError("횡성 예시: 상태 점수 공란 불일치")
    for segment in case["segments"]:
        prefix = f"H{segment['number']}."
        for label, category in (("구조", "structure"), ("운영", "operation")):
            points = [[int(row[5])] for row in rows if row[0].startswith(prefix) and row[2] == label]
            if points != segment[category]["score_groups"]:
                raise ValueError(f"횡성 {prefix} {label}: 전사 행별 점수 불일치")


def verify_scores(name, case):
    segments = case["segments"]
    numbers = [segment["number"] for segment in segments]
    expected_count = {"manual_202601": 4, "hoengseong_kcs2017": 2}[name]
    if numbers != list(range(1, expected_count + 1)):
        raise ValueError(f"{name}: 본 순번 또는 행 수 불일치")

    for category in ("structure", "operation"):
        grades = []
        for segment in segments:
            cell = segment[category]
            location = (name, segment["number"], category)
            totals = [sum(group) for group in cell["score_groups"]]
            if totals:
                score = max(totals)
            elif location == ("manual_202601", 4, "operation"):
                # 표 6.5 본 4는 운영 결함이 기입되지 않았고 소계 0이 인쇄돼 있다.
                score = 0
            else:
                raise ValueError(f"{location}: 점수 근거 미입력")
            if score != cell["printed_score"]:
                raise ValueError(f"{location}: 계산 {score}, 지면 {cell['printed_score']}")
            grade = cell["printed_grade"]
            if name == "manual_202601":
                calculated_grade = bisect_right(case["grade_minimum_scores"], score)
                if grade != calculated_grade:
                    raise ValueError(f"{location}: 계산 등급 {calculated_grade}, 지면 {grade}")
            grades.append(grade)
        average = Decimal(sum(grades)) / len(grades)
        expected = Decimal(case["printed_section_grades"][category])
        if average != expected:
            raise ValueError(f"{name} {category}: 계산 {average}, 지면 {expected}")
        print(f"{name} {category}: {grades} → {average:.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manual-pdf", type=Path, help="2026.1 개정전문 원본")
    parser.add_argument("--tender-pdf", type=Path, help="횡성군 공고 첨부 3 PDF")
    args = parser.parse_args()
    cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
    for name, path in (("manual_202601", args.manual_pdf),
                       ("hoengseong_kcs2017", args.tender_pdf)):
        case = cases[name]
        if path is not None:
            verify_source(path, case["sha256"])
            print(f"{name}: PDF SHA-256 일치")
        if name == "hoengseong_kcs2017":
            verify_hoengseong_rows(case)
        verify_scores(name, case)


if __name__ == "__main__":
    main()
