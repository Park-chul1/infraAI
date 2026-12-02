# 정·역주행 통합 참조 구현

SEWR-23 · P07 · 2026-12-02 · Python 3.10+ · 외부 Python 의존성 없음

[설계서](../../docs/planning/bidirectional-npass.md)와 [매핑 후보](../../docs/planning/bidirectional-npass-mapping.csv)를 검증하는 독립 예제다. 운영 중인 `infraai` 모듈의 저장소·API·UI와 연결되지 않았다. 실제 nPASS 물리 스키마와 DB 환입 호환성은 미확인이다.

| 파일 | 역할 |
|---|---|
| [schema.sql](schema.sql) | 관로·회차·주행·변환·원관측·정규화·결함 그룹·증거·매핑 관계 |
| [chainage.py](chainage.py) | 거리 변환·오차·커버리지·중복 후보·승인 병합·영상 PTS 검증 |
| [database.py](database.py) | 외래키를 활성화하는 SQLite 연결·초기화 및 합성 자료 입력 |
| [demo.py](demo.py) | 가상 100m 관로의 DB·결과 JSON 생성 |
| [tests](tests) | 표준 unittest 검증 |
| [inspect_sqlite.py](inspect_sqlite.py) | 허가된 SQLite 사본의 구조만 읽기 전용 조사; 행 데이터 미출력 |
| [고정 기대값](fixtures/expected_demo_result.json) | 두 중단 주행의 거리·후보·승인 결함·촬영범위 결과 |
| [검증 기록](VALIDATION.md) | 실행 환경, 인수 기준별 결과, 미검증 범위 |

저장소 루트에서 다음과 같이 실행한다. 참조 테스트는 루트의 앱 테스트와 별도로 실행해야 한다.

```bash
python -m unittest discover -s tests -v
cd examples/bidirectional_npass
python -m unittest discover -s tests -v
python demo.py --output ./generated
python inspect_sqlite.py ./generated/synthetic_demo.db
python -c "import json; from pathlib import Path; assert json.loads(Path('generated/demo_result.json').read_text()) == json.loads(Path('fixtures/expected_demo_result.json').read_text())"
```

`demo.py`는 기존 DB를 덮어쓰지 않는다. 재실행할 때 새 출력 폴더를 지정한다. 기본 안내의 `generated/`와 이 예제의 `*.db` 파일은 Git에서 제외한다. 모든 SQLite 연결은 `PRAGMA foreign_keys=ON`이 필요하다.

가상 관로 100m에서 정주행 65m·역주행 55m를 각각 중단해도 합집합은 100m, 중복은 20m다. 원본 관측 5개 중 결함 관측 4개를 검수해 결함 3개로 묶으며, 두 방향의 원거리·영상·사진 참조를 유지한다. 미디어 객체와 해시는 합성 placeholder이며 실제 파일이 존재한다는 의미가 아니다.

실제 보고서·영상·사진·연락처·메일 링크는 포함하지 않는다. nPASS 제품에 이 DB를 직접 입력하는 기능은 제공하지 않는다. 앱 연동은 SEWR-11/13, 실제 필드 대조는 SEWR-6, 수신 프로그램 호환 검증은 SEWR-17에서 이어간다.
