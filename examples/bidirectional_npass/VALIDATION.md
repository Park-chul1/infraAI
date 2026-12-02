# Git 통합 검증 기록

SEWR-23 · P07 · 2026-12-02(한국시간) · 합성 자료 전용

기준 앱 커밋: `b98d9ad0b9159678cec48f7dc77a0e036939cff6`. 환경: Python 3.12.16, SQLite 3.53.1. 참조 코드의 앱/API/UI 연동은 이 작업에 포함되지 않는다. 아래 결과는 외부 nPASS 설치본의 동작이나 현장 인수를 증명하지 않는다.

## 재현 명령과 실제 결과

[README의 명령](README.md)을 순서대로 실행한다. 참조 테스트의 작업 디렉터리는 `examples/bidirectional_npass`다.

| 검증 | 기대 | 실제 |
|---|---|---|
| 기존 앱 `python -m unittest discover -s tests -v` | 기존 동작 유지 | 52개 수집, 50개 통과, 2개 건너뜀, 실패/오류 0 |
| 참조 구현의 같은 명령 | 거리·병합·커버리지·증거·DB 무결성 검증 | 71개 통과, 건너뜀/실패/오류 0 |
| `python demo.py --output ./generated` | 합성 DB와 결과 JSON 재생성 | 생성 성공; `PRAGMA integrity_check=ok`, 외래키 위반 0 |
| 생성 JSON과 [기대값](fixtures/expected_demo_result.json)의 구조 비교 | 값 전체 일치 | 일치 |
| `python inspect_sqlite.py ./generated/synthetic_demo.db` | 행 내용 없이 구조 조사 | 테이블 20개, `row_content_exported=false`, `npass_compatibility=unverified` |
| 문서 상대 링크·작업 명세 JSON·변경 파일 검토 | 경로·작업 ID 일관성, 실자료 제외 | 누락 링크 0, P07/SEWR-23 연결, 소스·합성 JSON만 추가 |

건너뛴 기존 모델 시험은 `test_real_checkpoint_on_deterministic_frame`, `test_training_topk_multiple_labels_per_query_and_original_bounds`다. 실행 환경에서 선택적 모델 런타임이 충족되지 않아 건너뛰었다. 모델 관련 소스는 이번 변경 대상이 아니다.

## 시나리오별 기대값과 실제값

| 시나리오·입력 | 기대 및 확인한 실제값 | 증거 |
|---|---|---|
| L=100m, F=65m/R=55m 각각 중단 | 촬영 합집합 100m, 중복 20m. 두 주행 중단 사실 유지 | `CoverageTests.test_two_aborted_runs_cover_pipe`, 합성 결과 JSON |
| F60=60.00m, R40=40.10m | 표준거리 60.00/59.90m. 후보 제시 후 승인 시에만 같은 그룹. 관측 5개·결함 관측 4개·결함 그룹 3개 | `MergeTests.test_human_merge_preserves_both_originals`, `SchemaTests.test_two_run_evidence_survives_merge`, 합성 DB/JSON |
| 역주행 55m 중단 | 끝점 45m. 100/55 배율로 늘리는 보정 거부 | `DistanceTests.test_partial_run_never_stretched` |
| 완주 계기102m, 독립 길이100m, 승인된 보정 | 배율100/102, 역40.8m → 표준60m | `DistanceTests.test_reviewed_full_run_scale` |
| 길이100→102 새 판본 | 기존 역40m=60m 보존, 신판62m; 판본 혼합 병합은 검토 필요 | `DistanceTests.test_new_length_revision_does_not_mutate_old`, `MergeTests.test_mixed_coordinate_versions_review` |
| 중간15m 미촬영 / 양방향5m 시야불량 | 각각 미촬영15m / 촬영100m·판독가능95m. 같은 상태로 합치지 않음 | `CoverageTests.test_unfilmed_gap`, `test_unreadable_is_not_unfilmed` |
| F끝/R시작50±0.1m | 명목 촬영 완료지만 확실한 전체 판독 완료로 판정하지 않음 | `CoverageTests.test_touching_uncertain_boundaries_do_not_prove_complete` |
| 서로 다른 주행의 사진·영상 오연결 | 복합 FK로 거부. 동일 시각이라도 다른 영상은 별개 | `SchemaTests.test_cross_run_photo_link_rejected`, `test_cross_run_observation_evidence_link_rejected`, `test_same_timestamp_on_different_videos_allowed` |
| VFR/비영점 PTS와 영상 끝 경계 | 유리수 time_base 기준 위치 검증, 불일치/끝 바깥 거부 | `MediaTests` |

## 기존 인수 시나리오와의 관계

아래는 기존 인수시험을 참조해 검증한 **부분 속성**이다. 기존 시험 전체의 통과 상태를 바꾸지 않는다.

| 기존 시험 | 이번에 검증한 부분 | 남은 검증 |
|---|---|---|
| [DB03](../../docs/planning/database-operations.md) | 합성 양방향 커버리지, 촬영/판독불가 분리, 미확정 영점/길이 검토 | 원 시나리오 65/50m 재현, 최근 조사/완주 일자·CRS·앱 저장/표시까지 전체 인수 |
| [T07](../../docs/editor-acceptance.md) | 시계방향 순환 비교, 승인 전 두 원관측 보존 | 원시계 11~1 범위 UI 입력·표시, 시설별 코드 선택 제한 |
| [T09](../../docs/editor-acceptance.md) | 미확인 영점으로 자동 확정 금지, 연속결함을 점결함처럼 자동 병합하지 않음 | 연속결함 편집·종료 누락 사유·승인 양식 출력 |
| [G02](../../docs/piperepair-field-workflow.md) | 원거리 부호/문자열 보존, 검증된 변환판본 적용 | −13.9m/CDG 실제 대상 양식의 U열·집계 비고, 고객 셀 매핑과 납품 재현 |

## 인계

- SEWR-6: [매핑 CSV](../../docs/planning/bidirectional-npass-mapping.csv)의 미확정 nPASS 테이블/열을 허가된 빈 DB·제품 빌드·공식 필드와 대조한다.
- SEWR-11/13: [설계 §10](../../docs/planning/bidirectional-npass.md#10-기존-infraai-적용-순서와-완료-기준)의 기존 ID/JSON 판본 유지 원칙으로 앱 마이그레이션·검수 UI를 별도 구현한다.
- SEWR-17: 지원되는 공식 입력 경로와 대상 빌드가 확보되면 nPASS 재개방·보고서 출력·사진 연결까지 검증한다.
- 실제 고객자료의 열람·복제 범위와 원본 위치는 자료 담당자가 관리한다. Git의 합성 DB 생성기와 테스트를 실제 고객 fixture로 바꾸지 않는다.
