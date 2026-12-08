# InfraAI 설계 문서 목록

설계와 실행 가능한 검증 자료는 이 저장소에서 함께 버전 관리한다. 현재 담당자·진행 상태·작업 결정은 [SEWR Jira 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2)에 기록한다. 변경 커밋과 PR은 [Jira 대응표](../jira-index.md)의 티켓을 연결한다.

| 확인할 내용 | 관리 문서 | 상태·적용 범위 |
|---|---|---|
| 전체 개발 순서·역할·인수 조건 | [개발 계획](../development-plan.md) · [작업 명세](../work-items.json) | 기획 및 구현 범위; 최신 상태는 Jira |
| 고객별 DB 운영·자산/조사/증거 관계·복구 | [DB 운영계획](database-operations.md) | 전체 운영 설계; 배포 완료나 고객 SLA 확정을 뜻하지 않음 |
| 정·역주행 통합·거리 판본·병합·nPASS 호환 준비 | [설계서](bidirectional-npass.md) · [매핑 후보 CSV](bidirectional-npass-mapping.csv) | 2026-12-02 독립 참조 설계; nPASS 물리 필드는 미확인 |
| 위 설계를 실행해 검산 | [SQL·Python·테스트](../../examples/bidirectional_npass/README.md) · [검증 결과](../../examples/bidirectional_npass/VALIDATION.md) | 합성 검증; 운영 앱/API/UI 연동은 후속 작업 |
| 자료 수령·사용 조건·원본 추적 | [인수표](source-register.md) | 고객 실자료와 참고자료를 분리 |
| 원천 열·코드·제출 셀 | [필드 사전](field-dictionary.csv) · [고객 매핑](client-mapping.csv) · [필드 검증](field-validation.md) | 정부 원문·전사·제품 확장·고객 미확정을 문서별 근거로 구분 |
| 정부 기준·국내 과업·공개 DB | [기준 판본](public-reference-profile.md) · [발주 근거](public-evidence.md) · [조사 DB](public-inspection-dataset.md) | 각 문서의 확인 시점과 관할 적용 조건 참조 |
| 점수·범위 결정과 수기 기준본 | [검산 사례](reference-case.md) · [착수 판단표](scope-decision.md) | 합성 통과와 실사 인수를 분리 |
| 판독·저장·납품 인수시험 | [편집기 시험](../editor-acceptance.md) · [납품 시험](../piperepair-field-workflow.md) | UI·실제 양식 시험은 참조 알고리즘 단위 시험과 별도 |
| 공개 하수관로 자료·이용허락·위성 배경지도·GIS 반입 | [공개 자료와 위치 지도](public-sewer-data.md) · [합성 반입 예시](../../examples/public_gis/README.md) | 2026-12-03 조사; 관로 단위 자료는 발주처 제공 필요 |
| 싱크홀(도로함몰) 위험: 관로 대장 + CCTV 결함 지수, 함몰 이력 학습, 격자 핫스팟 | [싱크홀 위험 예측](sinkhole-risk.md) · [합성 예시](../../examples/sinkhole_risk/README.md) | 2026-12-03 구현; 가중치는 초기값, 실제 함몰 이력으로 검증 필요 |
| 강점·약점·상용화 허들과 다음 우선순위 | [상용화 준비도 점검](commercial-readiness.md) | 2026-12-02 점검; 실사 검증 전 판단 |
| 현재 실행되는 프로그램 | [로컬 프로토타입](../local-prototype.md) · [infraai](../../infraai) | JSON 판본을 SQLite에 저장하는 현재 앱; 새 참조 SQL로 교체하지 않음 |

설계를 바꿀 때는 관련 매핑·합성 기대값·테스트를 같은 PR에서 검토한다. 고객 DB, 실제 CCTV와 보고서, 메일 원문은 Git에 넣지 않고 익명 근거 ID만 남긴다. 참고 패키지를 별도 정본으로 계속 편집하지 않고 이 목록에서 연결된 Git 문서를 갱신한다.
