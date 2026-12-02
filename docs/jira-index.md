# Jira 작업 대응표

칸반 보드에서 세 에픽 아래의 티켓을 확인할 수 있다. 작업을 배정할 때는 Jira 키와 문서 작업 ID를 함께 전달한다. [SEWR 보드](https://hanyang-team-ldzgset2.atlassian.net/jira/software/projects/SEWR/boards/2)

| 작업 ID | Jira 티켓 | 담당 역할 | 선행 티켓 |
|---|---|---|---|
| P01 | [SEWR-4 · 협력업체 실자료의 인수 목록과 접근 조건 기록](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-4) | 자료 담당 | 즉시 시작 |
| P02 | [SEWR-5 · 정부 원본 89개 필드와 제품 추가 열의 사전 작성](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-5) | 데이터 분석 | 즉시 시작 |
| P03 | [SEWR-6 · 협력업체의 입력 열과 제출 셀을 사업별로 매핑](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-6) | 데이터 분석·판독자 | SEWR-4 · SEWR-5 |
| P04 | [SEWR-7 · 실사 한 건으로 수기 납품 기준본 구축](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-7) | 검수 담당 | SEWR-6 |
| P05 | [SEWR-8 · 기능별 인수 기준과 첫 구현 범위 확정](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-8) | 제품 담당·판독자·검수자 | SEWR-6 · SEWR-7 |
| P06 | [SEWR-19 · 하수관로 DB 구조·인수·운영 및 복구 계획 수립](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-19) | 데이터 아키텍트·운영 검수 | 공개 자료로 설계, SEWR-8에서 고객 조건 확인 |
| P07 | [SEWR-23 · 정·역주행 및 nPASS 참조 설계·검증 코드 통합](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-23) | 데이터 아키텍트·코드 검수 | SEWR-19 기준선; SEWR-11/13·17에 후속 인계 |
| D01 | [SEWR-9 · 사업·원본 등록과 재반입 처리](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-9) | 데이터 엔지니어 | SEWR-8 |
| D02 | [SEWR-10 · 관로·맨홀 대장과 사업별 매핑 이력 구현](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-10) | 데이터 엔지니어 | SEWR-9 |
| D03 | [SEWR-11 · 정·역주행 거리와 실제 조사범위 산출](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-11) | 도메인 엔지니어 | SEWR-10 |
| D04 | [SEWR-12 · 전체 영상 재생과 후보 없는 수동 판독](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-12) | 판독 화면 담당 | SEWR-9 |
| D05 | [SEWR-13 · 관측·증거·연속결함과 동일 결함 연결](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-13) | 판독 기능 담당 | SEWR-11 · SEWR-12 |
| D06 | [SEWR-14 · AI 후보의 채택·수정·기각·보류](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-14) | AI 연계 담당 | SEWR-13 |
| D07 | [SEWR-15 · 검수 반려·재촬영·조건부 승인 이력](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-15) | 검수 흐름 담당 | SEWR-11 · SEWR-13 · SEWR-14 |
| D08 | [SEWR-16 · 승인 관측의 본별·맨홀 간·사업 집계](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-16) | 집계 담당 | SEWR-15 |
| D09 | [SEWR-17 · 발주처 양식 출력과 증거 참조 검증](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-17) | 납품 담당 | SEWR-16 |
| V01 | [SEWR-18 · 협력업체 실사로 누락·판독시간·납품 재현성 검증](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-18) | 독립 검수·현장 판독자 | SEWR-17 |

| 에픽 | 범위 |
|---|---|
| [SEWR-1](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-1) | 열 사전과 납품 기준 확정 |
| [SEWR-2](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-2) | 사람이 판독·검수하는 프로토타입 |
| [SEWR-3](https://hanyang-team-ldzgset2.atlassian.net/browse/SEWR-3) | 협력업체 현장 실증 |
